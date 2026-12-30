"""Secure content-addressed document storage (local disk or S3/Cloudflare R2) with magic-byte verification and optional Fernet encryption at rest."""

from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Protocol

from cryptography.fernet import Fernet

from app.config import get_settings

logger = logging.getLogger("spendguard.storage")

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
_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,511}$")


class StorageError(ValueError):
    """Raised on invalid file type, oversized upload, missing credentials, or path traversal."""


def sanitize_filename(name: str) -> str:
    base = Path(name).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base)[:180]
    return cleaned or "document"


def _sanitize_ext(ext: str) -> str:
    return ext if ext.startswith(".") and len(ext) <= 6 and ext[1:].isalnum() else ".bin"


def _validate_storage_key(storage_key: str) -> str:
    if (
        not storage_key
        or "\x00" in storage_key
        or storage_key.startswith("/")
        or ".." in storage_key.split("/")
        or not _SAFE_KEY_RE.match(storage_key)
    ):
        raise StorageError("Invalid storage key path.")
    return storage_key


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
    def delete_user_directory(self, user_id: uuid.UUID) -> None: ...
    def exists(self, storage_key: str) -> bool: ...
    def check_health(self) -> bool: ...


class LocalEncryptedStorage:
    """Path-traversal-safe local object storage with optional Fernet encryption at rest."""

    def __init__(self, root: Path | None = None, encryption_key: str = "") -> None:
        settings = get_settings()
        self.root = (root or settings.storage_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        key = encryption_key or settings.storage_encryption_key
        self._fernet = Fernet(key.encode("utf-8")) if key else None

    def _resolve_safe(self, storage_key: str) -> Path:
        validated = _validate_storage_key(storage_key)
        candidate = (self.root / validated).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise StorageError("Invalid storage key path.") from exc
        return candidate

    def save(self, user_id: uuid.UUID, data: bytes, ext: str) -> str:
        key = f"{user_id.hex}/{uuid.uuid4().hex}{_sanitize_ext(ext)}"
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
        user_dir = self._resolve_safe(user_id.hex)
        if user_dir.exists() and user_dir.is_dir():
            shutil.rmtree(user_dir, ignore_errors=True)

    def exists(self, storage_key: str) -> bool:
        try:
            return self._resolve_safe(storage_key).exists()
        except StorageError:
            return False

    def check_health(self) -> bool:
        return self.root.exists() and os.access(self.root, os.W_OK)


class S3EncryptedStorage:
    """S3-compatible object storage (Cloudflare R2, AWS S3, MinIO) with optional Fernet encryption."""

    def __init__(
        self,
        *,
        bucket: str = "",
        endpoint_url: str = "",
        region: str = "",
        access_key_id: str = "",
        secret_access_key: str = "",
        key_prefix: str = "",
        sse: str = "",
        encryption_key: str = "",
        client: Any | None = None,
    ) -> None:
        settings = get_settings()
        self.bucket = (bucket or settings.s3_bucket).strip()
        self.endpoint_url = (endpoint_url or settings.s3_endpoint_url).strip() or None
        self.region = (region or settings.s3_region or "auto").strip()
        self.key_prefix = (key_prefix or settings.s3_key_prefix).strip().strip("/")
        self.sse = (sse or settings.s3_sse).strip()
        key = encryption_key or settings.storage_encryption_key
        self._fernet = Fernet(key.encode("utf-8")) if key else None

        if not self.bucket:
            raise StorageError("S3_BUCKET is required when STORAGE_BACKEND=s3.")

        if client is not None:
            self._client = client
        else:
            ak = (access_key_id or settings.s3_access_key_id).strip()
            sk = (secret_access_key or settings.s3_secret_access_key).strip()
            if not ak or not sk:
                raise StorageError(
                    "S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY are required when STORAGE_BACKEND=s3."
                )
            import boto3
            from botocore.config import Config as BotoConfig

            self._client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                region_name=self.region,
                aws_access_key_id=ak,
                aws_secret_access_key=sk,
                config=BotoConfig(
                    signature_version="s3v4",
                    connect_timeout=5,
                    read_timeout=20,
                    retries={"max_attempts": 3, "mode": "standard"},
                ),
            )

    def _object_key(self, storage_key: str) -> str:
        safe_key = _validate_storage_key(storage_key)
        return f"{self.key_prefix}/{safe_key}" if self.key_prefix else safe_key

    def save(self, user_id: uuid.UUID, data: bytes, ext: str) -> str:
        key = f"{user_id.hex}/{uuid.uuid4().hex}{_sanitize_ext(ext)}"
        obj_key = self._object_key(key)
        payload = self._fernet.encrypt(data) if self._fernet else data
        put_kwargs: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": obj_key,
            "Body": payload,
            "ContentType": "application/octet-stream",
            "Metadata": {"encrypted": "fernet" if self._fernet else "none"},
        }
        if self.sse:
            put_kwargs["ServerSideEncryption"] = self.sse
        self._client.put_object(**put_kwargs)
        return key

    def read(self, storage_key: str) -> bytes:
        obj_key = self._object_key(storage_key)
        try:
            resp = self._client.get_object(Bucket=self.bucket, Key=obj_key)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in ("NoSuchKey", "404", "NotFound"):
                raise FileNotFoundError(f"Stored document missing: {storage_key}") from exc
            raise
        body = resp["Body"]
        raw = body.read() if hasattr(body, "read") else bytes(body)
        return self._fernet.decrypt(raw) if self._fernet else raw

    def delete(self, storage_key: str) -> None:
        obj_key = self._object_key(storage_key)
        self._client.delete_object(Bucket=self.bucket, Key=obj_key)

    def delete_user_directory(self, user_id: uuid.UUID) -> None:
        prefix = f"{self._object_key(user_id.hex)}/"
        keys: list[str] = []
        token: str | None = None
        while True:
            list_kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix, "MaxKeys": 1000}
            if token:
                list_kwargs["ContinuationToken"] = token
            resp = self._client.list_objects_v2(**list_kwargs)
            keys.extend(obj["Key"] for obj in resp.get("Contents") or [] if "Key" in obj)
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        for i in range(0, len(keys), 1000):
            batch = [{"Key": k} for k in keys[i : i + 1000]]
            self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": batch, "Quiet": True})

    def exists(self, storage_key: str) -> bool:
        try:
            obj_key = self._object_key(storage_key)
            self._client.head_object(Bucket=self.bucket, Key=obj_key)
            return True
        except StorageError:
            return False
        except Exception:
            return False

    def check_health(self) -> bool:
        try:
            self._client.head_bucket(Bucket=self.bucket)
            return True
        except Exception:
            logger.warning("S3/R2 storage health check failed for bucket=%s", self.bucket)
            return False


_storage_instance: StorageBackend | None = None


def reset_storage() -> None:
    """Reset singleton storage backend (used by tests when switching settings)."""
    global _storage_instance
    _storage_instance = None


def get_storage() -> StorageBackend:
    global _storage_instance
    if _storage_instance is None:
        settings = get_settings()
        if settings.storage_backend == "s3":
            _storage_instance = S3EncryptedStorage()
        else:
            _storage_instance = LocalEncryptedStorage()
    return _storage_instance
