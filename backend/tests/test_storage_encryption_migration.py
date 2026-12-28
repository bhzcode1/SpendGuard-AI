from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import cryptography.fernet
import pytest

import app.config

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "encrypt_storage_at_rest.py"


def _run(root: pathlib.Path, key: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["STORAGE_ENCRYPTION_KEY"] = key
    env["STORAGE_LOCAL_PATH"] = str(root)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def test_storage_migration_dry_run_and_apply_are_idempotent(tmp_path: pathlib.Path):
    key = cryptography.fernet.Fernet.generate_key().decode()
    original = b"private receipt content\nTotal: 1250.00\n"
    blob = tmp_path / "user" / "receipt.pdf"
    blob.parent.mkdir()
    blob.write_bytes(original)

    dry_run = _run(tmp_path, key)
    assert dry_run.returncode == 0, dry_run.stderr
    assert "Would encrypt: 1 file(s)" in dry_run.stdout
    assert blob.read_bytes() == original

    applied = _run(tmp_path, key, "--apply")
    assert applied.returncode == 0, applied.stderr
    assert "Encrypted: 1 file(s)" in applied.stdout
    assert blob.read_bytes() != original
    assert (blob.stat().st_mode & 0o777) == 0o600
    assert cryptography.fernet.Fernet(key.encode()).decrypt(blob.read_bytes()) == original

    repeated = _run(tmp_path, key, "--apply")
    assert repeated.returncode == 0, repeated.stderr
    assert "Encrypted: 0 file(s); already encrypted: 1 file(s)" in repeated.stdout


def test_storage_migration_refuses_wrong_key_without_modifying_file(tmp_path: pathlib.Path):
    correct_key = cryptography.fernet.Fernet.generate_key().decode()
    wrong_key = cryptography.fernet.Fernet.generate_key().decode()
    plaintext = tmp_path / "a_plain.pdf"
    plaintext.write_bytes(b"plaintext receipt")
    encrypted = tmp_path / "b_encrypted.pdf"
    encrypted.write_bytes(cryptography.fernet.Fernet(correct_key.encode()).encrypt(b"receipt"))
    encrypted_before = encrypted.read_bytes()

    result = _run(tmp_path, wrong_key, "--apply")
    assert result.returncode == 2
    assert "check the key" in result.stderr
    assert plaintext.read_bytes() == b"plaintext receipt"
    assert encrypted.read_bytes() == encrypted_before


def test_storage_migration_requires_key(tmp_path: pathlib.Path):
    env = os.environ.copy()
    env.pop("STORAGE_ENCRYPTION_KEY", None)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 2
    assert "Set STORAGE_ENCRYPTION_KEY" in result.stderr


def test_staging_and_production_require_storage_encryption_key():
    for environment in ("staging", "production"):
        with pytest.raises(ValueError, match="STORAGE_ENCRYPTION_KEY is required"):
            app.config.Settings(
                environment=environment,
                secret_key="s" * 64,
                database_url="postgresql+asyncpg://spendguard:strong-password@db:5432/spendguard",
                cors_origins="https://app.example.com",
                storage_encryption_key="",
            )


def test_development_keeps_optional_storage_encryption():
    settings = app.config.Settings(environment="development", storage_encryption_key="")
    assert settings.storage_encryption_key == ""


def test_unimplemented_s3_storage_backend_fails_closed():
    with pytest.raises(ValueError, match="STORAGE_BACKEND='s3' is not implemented yet"):
        app.config.Settings(storage_backend="s3")
