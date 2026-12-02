"""S3-compatible storage abstraction with a local filesystem implementation."""
import asyncio
import re
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.exceptions import BadRequestError

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_\-.]{0,200}$")
ALLOWED_IMAGE_TYPES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n", "image/webp": b"RIFF"}
MAX_IMAGE_BYTES = 3 * 1024 * 1024


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> str: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


def _check_key(key: str) -> str:
    if not _KEY_RE.match(key) or ".." in key:
        raise BadRequestError("Invalid storage key")
    return key


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        p = (self.root / _check_key(key)).resolve()
        if self.root not in p.parents:
            raise BadRequestError("Invalid storage key")
        return p

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        p = self._path(key)

        def _w() -> None:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        await asyncio.to_thread(_w)
        return key

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(lambda: self._path(key).unlink(missing_ok=True))


class S3Storage:
    """Uses boto3 lazily (install `boto3` to enable). Works with AWS S3, MinIO, R2, etc."""

    def __init__(self) -> None:
        import boto3  # noqa: PLC0415
        s = get_settings()
        self.bucket = s.storage_bucket
        self.client = boto3.client(
            "s3", endpoint_url=s.storage_endpoint or None,
            aws_access_key_id=s.storage_access_key, aws_secret_access_key=s.storage_secret_key,
        )

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        await asyncio.to_thread(self.client.put_object, Bucket=self.bucket, Key=_check_key(key), Body=data, ContentType=content_type)
        return key

    async def get(self, key: str) -> bytes:
        obj = await asyncio.to_thread(self.client.get_object, Bucket=self.bucket, Key=_check_key(key))
        return obj["Body"].read()

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=_check_key(key))


def validate_image(data: bytes, content_type: str) -> None:
    magic = ALLOWED_IMAGE_TYPES.get(content_type)
    if magic is None or not data.startswith(magic):
        raise BadRequestError("Unsupported or mismatching image type (allowed: JPEG, PNG, WebP)")
    if len(data) > MAX_IMAGE_BYTES:
        raise BadRequestError("Image too large (max 3 MB)")


def get_storage() -> Storage:
    s = get_settings()
    return S3Storage() if s.storage_provider == "s3" else LocalStorage(s.storage_local_path)
