#!/usr/bin/env python3
"""Safely encrypt existing SpendGuard local receipt blobs with Fernet.

Run with the API and worker stopped, after taking and verifying a storage backup.
The default mode is a dry run. Pass --apply to atomically encrypt plaintext files.
The script is idempotent when rerun with the same STORAGE_ENCRYPTION_KEY.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def migrate_storage(root: Path, key: str, *, apply: bool = False) -> tuple[int, int]:
    """Return (encrypted_or_would_encrypt, already_encrypted); abort on likely key mismatch."""
    root = root.expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Storage root does not exist or is not a directory: {root}")

    fernet = Fernet(key.encode("utf-8"))
    to_encrypt: list[Path] = []
    skipped_count = 0

    # Pass 1: validate all files before modifying anything so a key mismatch never
    # leaves storage partially encrypted.
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        # Do not follow a file whose resolved path escapes the configured storage root.
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Storage path escapes configured root: {path}")

        raw = path.read_bytes()
        try:
            fernet.decrypt(raw)
            skipped_count += 1
            continue
        except InvalidToken as exc:
            # Fernet tokens have a stable URL-safe base64 prefix. If a token cannot be
            # decrypted, assume the key is wrong (or the file is damaged); never re-wrap it.
            if raw.startswith(b"gAAAA"):
                raise ValueError(
                    f"Could not decrypt an existing Fernet-looking file; check the key: {path}"
                ) from exc

        to_encrypt.append(path)

    if apply:
        # Pass 2: atomically encrypt validated plaintext files.
        for path in to_encrypt:
            payload = fernet.encrypt(path.read_bytes())
            fd, temp_name = tempfile.mkstemp(prefix=".spendguard-encrypt-", dir=path.parent)
            fd_owned = True
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "wb") as handle:
                    fd_owned = False
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, path)
                os.chmod(path, 0o600)
            except Exception:
                if fd_owned:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                Path(temp_name).unlink(missing_ok=True)
                raise

    return len(to_encrypt), skipped_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("STORAGE_LOCAL_PATH", "./storage")),
        help="SpendGuard local storage root (defaults to STORAGE_LOCAL_PATH or ./storage)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually encrypt files. Without this flag, only report what would change.",
    )
    args = parser.parse_args()

    key = os.environ.get("STORAGE_ENCRYPTION_KEY", "")
    if not key:
        parser.error("Set STORAGE_ENCRYPTION_KEY in the environment; do not pass secrets as CLI arguments.")

    try:
        changed, skipped = migrate_storage(args.root, key, apply=args.apply)
    except Exception as exc:
        parser.exit(2, f"Migration stopped safely: {type(exc).__name__}: {exc}\n")

    action = "Encrypted" if args.apply else "Would encrypt"
    print(f"{action}: {changed} file(s); already encrypted: {skipped} file(s).")
    if not args.apply:
        print("Dry run only. Stop API/workers, verify a backup, then rerun with --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
