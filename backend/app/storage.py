"""Secure content-addressed document storage with magic-byte verification and optional Fernet encryption at rest."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet

from app.config import get_settings

ALLOWED_MIME_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/tiff": ".tiff",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "message/rfc822": ".eml",
}

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class StorageError(ValueError):
    """Raised on invalid file type, oversized upload, or path traversal."""


def sanitize_filename(name: str) -> str:
    base = Path(name).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base)[:180]
    return cleaned or "document"


def detect_mime_from_bytes(data: bytes, filename: str = "") -> str:
    """Detect real MIME type from magic bytes — never trust client Content-Type headers."""
    if not data:
        raise StorageError("Uploaded file is empty.")
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"

    # Text / Email invoices (validate UTF-8/ASCII decodable, reject obvious binary)
    sample = data[:4096]
    if b"\x00" in sample:
        raise StorageError("Unsupported or potentially dangerous binary file format.")
    try:
        decoded = sample.decode("utf-8")
    except UnicodeDecodeError:
        try:
            decoded = sample.decode("latin-1")
        except Exception as exc:
            raise StorageError("Unsupported file encoding.") from exc

    lower_name = filename.lower()
    if lower_name.endswith(".eml") or (
        "From:" in decoded and "Subject:" in decoded and ("Date:" in decoded or "To:" in decoded)
    ):
        return "message/rfc822"
    if lower_name.endswith((".txt", ".csv", ".inv")) or all(
        ch.isprintable() or ch in "\r\n\t" for ch in decoded[:512]
    ):
        return "text/plain"

    raise StorageError("Unsupported file type. Allowed: JPG, PNG, WEBP, TIFF, PDF, TXT, EML.")


class StorageBackend(Protocol):
    def save(self, user_id: uuid.UUID, data: bytes, ext: str) -> str: ...
    def read(self, storage_key: str) -> bytes: ...
    def delete(self, storage_key: str) -> None: ...
    def exists(self, storage_key: str) -> bool: ...


class LocalEncryptedStorage:
    """Path-traversal-safe local object storage with optional Fernet encryption at rest."""

    def __init__(self, root: Path | None = None, encryption_key: str = "") -> None:
        settings = get_settings()
        self.root = (root or settings.storage_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        key = encryption_key or settings.storage_encryption_key
        self._fernet = Fernet(key.encode("utf-8")) if key else None

    def _resolve_safe(self, storage_key: str) -> Path:
        candidate = (self.root / storage_key).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise StorageError("Invalid storage key path.") from exc
        return candidate

    def save(self, user_id: uuid.UUID, data: bytes, ext: str) -> str:
        safe_ext = ext if ext.startswith(".") and len(ext) <= 6 and ext[1:].isalnum() else ".bin"
        key = f"{user_id.hex}/{uuid.uuid4().hex}{safe_ext}"
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self._fernet.encrypt(data) if self._fernet else data
        # Restrictive permissions: owner read/write only
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
        except Exception:
            if target.exists():
                target.unlink(missing_ok=True)
            raise
        return key

    def read(self, storage_key: str) -> bytes:
        target = self._resolve_safe(storage_key)
        if not target.exists():
            raise FileNotFoundError(f"Stored document missing: {storage_key}")
        raw = target.read_bytes()
        return self._fernet.decrypt(raw) if self._fernet else raw

    def delete(self, storage_key: str) -> None:
        target = self._resolve_safe(storage_key)
        if target.exists():
            target.unlink(missing_ok=True)

    def delete_user_directory(self, user_id: uuid.UUID) -> None:
        import shutil

        user_dir = self._resolve_safe(user_id.hex)
        if user_dir.exists() and user_dir.is_dir():
            shutil.rmtree(user_dir, ignore_errors=True)

    def exists(self, storage_key: str) -> bool:
        try:
            return self._resolve_safe(storage_key).exists()
        except StorageError:
            return False


_storage_instance: LocalEncryptedStorage | None = None


def get_storage() -> LocalEncryptedStorage:
    global _storage_instance
    if _storage_instance is None:
        _storage_instance = LocalEncryptedStorage()
    return _storage_instance
