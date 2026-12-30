"""Unit tests for Cloudflare R2 / S3-compatible encrypted object storage."""

from __future__ import annotations

import io
import uuid

import pytest
from cryptography.fernet import Fernet

from app.storage import LocalEncryptedStorage, S3EncryptedStorage, StorageError


class _FakeClientError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class _FakeS3Client:
    """Minimal in-memory S3/R2 stub supporting pagination, head, get, put, delete."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}
        self.sse: dict[str, str | None] = {}
        self.healthy = True

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, Metadata=None, ServerSideEncryption=None, **_kwargs):
        self.objects[f"{Bucket}/{Key}"] = Body
        self.metadata[f"{Bucket}/{Key}"] = dict(Metadata or {})
        self.sse[f"{Bucket}/{Key}"] = ServerSideEncryption

    def get_object(self, *, Bucket: str, Key: str):
        full = f"{Bucket}/{Key}"
        if full not in self.objects:
            raise _FakeClientError("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[full])}

    def head_object(self, *, Bucket: str, Key: str):
        if f"{Bucket}/{Key}" not in self.objects:
            raise _FakeClientError("404")
        return {}

    def head_bucket(self, *, Bucket: str):
        if not self.healthy:
            raise _FakeClientError("AccessDenied")
        return {}

    def delete_object(self, *, Bucket: str, Key: str):
        self.objects.pop(f"{Bucket}/{Key}", None)

    def list_objects_v2(self, *, Bucket: str, Prefix: str, MaxKeys: int = 1000, ContinuationToken: str | None = None):
        full_prefix = f"{Bucket}/{Prefix}"
        matched = sorted(k[len(Bucket) + 1 :] for k in self.objects if k.startswith(full_prefix))
        # Force 2-item pagination so multi-page deletion loop is thoroughly exercised
        start = int(ContinuationToken or "0")
        page_size = min(MaxKeys, 2)
        chunk = matched[start : start + page_size]
        truncated = (start + page_size) < len(matched)
        resp = {
            "Contents": [{"Key": k} for k in chunk],
            "IsTruncated": truncated,
        }
        if truncated:
            resp["NextContinuationToken"] = str(start + page_size)
        return resp

    def delete_objects(self, *, Bucket: str, Delete: dict):
        for entry in Delete.get("Objects", []):
            self.objects.pop(f"{Bucket}/{entry['Key']}", None)


def test_r2_storage_encrypted_round_trip_and_sse():
    fake = _FakeS3Client()
    fernet_key = Fernet.generate_key().decode("utf-8")
    store = S3EncryptedStorage(
        bucket="spendguard-prod",
        endpoint_url="https://acct.r2.cloudflarestorage.com",
        region="auto",
        key_prefix="receipts",
        sse="AES256",
        encryption_key=fernet_key,
        client=fake,
    )
    uid = uuid.uuid4()
    plaintext = b"%PDF-1.4\nSecret tax invoice content\nTotal: 12345.00"
    key = store.save(uid, plaintext, ".pdf")
    assert key.startswith(f"{uid.hex}/") and key.endswith(".pdf")

    # Verify stored bytes in R2 are ciphertext (never plaintext!)
    stored_raw = fake.objects[f"spendguard-prod/receipts/{key}"]
    assert plaintext not in stored_raw
    assert b"Secret tax invoice" not in stored_raw
    assert fake.metadata[f"spendguard-prod/receipts/{key}"]["encrypted"] == "fernet"
    assert fake.sse[f"spendguard-prod/receipts/{key}"] == "AES256"

    assert store.exists(key) is True
    assert store.read(key) == plaintext

    store.delete(key)
    assert store.exists(key) is False
    with pytest.raises(FileNotFoundError):
        store.read(key)


def test_r2_storage_paginated_gdpr_user_deletion():
    fake = _FakeS3Client()
    store = S3EncryptedStorage(bucket="bkt", key_prefix="v1", client=fake)
    u1, u2 = uuid.uuid4(), uuid.uuid4()

    # Save 5 objects for u1 (spans 3 pages in stub) and 1 for u2
    u1_keys = [store.save(u1, f"doc-{i}".encode(), ".txt") for i in range(5)]
    u2_key = store.save(u2, b"keep-me", ".txt")

    store.delete_user_directory(u1)
    for k in u1_keys:
        assert not store.exists(k)
    assert store.exists(u2_key)
    assert store.read(u2_key) == b"keep-me"


def test_r2_storage_validation_and_health():
    fake = _FakeS3Client()
    store = S3EncryptedStorage(bucket="bkt", key_prefix="receipts", client=fake)

    with pytest.raises(StorageError):
        store.read("../other-user/secret.pdf")
    with pytest.raises(StorageError):
        store.read("/etc/passwd")
    assert store.exists("../traversal.pdf") is False

    assert store.check_health() is True
    fake.healthy = False
    assert store.check_health() is False

    with pytest.raises(StorageError):
        S3EncryptedStorage(bucket="", access_key_id="", secret_access_key="")


def test_local_storage_health_check_and_encryption(tmp_path):
    fernet_key = Fernet.generate_key().decode("utf-8")
    store = LocalEncryptedStorage(root=tmp_path, encryption_key=fernet_key)
    assert store.check_health() is True
    uid = uuid.uuid4()
    key = store.save(uid, b"private-receipt-bytes", ".txt")
    raw_on_disk = (tmp_path / key).read_bytes()
    assert b"private-receipt-bytes" not in raw_on_disk
    assert store.read(key) == b"private-receipt-bytes"
    store.delete_user_directory(uid)
    assert not store.exists(key)
