import json
import mimetypes
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from pydantic import BaseModel

from ..config import settings


@lru_cache
def _client() -> Any:
    return boto3.client("s3", region_name=settings.AWS_REGION, config=Config(signature_version="s3v4"))


def check_bucket() -> bool:
    _client().head_bucket(Bucket=settings.S3_BUCKET_NAME)
    return True


def upload_file(file_path: str | Path, s3_key: str, content_type: str | None = None) -> str:
    mime = content_type or mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
    _client().upload_file(str(file_path), settings.S3_BUCKET_NAME, s3_key, ExtraArgs={"ContentType": mime})
    return f"s3://{settings.S3_BUCKET_NAME}/{s3_key}"


def upload_bytes(data: bytes, s3_key: str, content_type: str = "application/octet-stream") -> str:
    _client().put_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key, Body=data, ContentType=content_type)
    return f"s3://{settings.S3_BUCKET_NAME}/{s3_key}"


def upload_json(data: BaseModel | dict[str, Any] | list[Any], s3_key: str) -> str:
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="json")
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return upload_bytes(encoded, s3_key, "application/json")


def download_json(s3_key: str) -> Any:
    return download_version(s3_key)[0]


def download_version(s3_key: str) -> tuple[Any, str]:
    response = _client().get_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key)
    with closing(response["Body"]) as body:
        return json.load(body), response.get("ETag", "")


def replace_json(data: BaseModel, s3_key: str, etag: str) -> None:
    _client().put_object(
        Bucket=settings.S3_BUCKET_NAME, Key=s3_key, IfMatch=etag,
        Body=data.model_dump_json().encode("utf-8"), ContentType="application/json",
    )


def download_file(s3_key: str, path: Path) -> None:
    _client().download_file(settings.S3_BUCKET_NAME, s3_key, str(path))


def generate_presigned_url(s3_key: str) -> str:
    return _client().generate_presigned_url(
        "get_object", Params={"Bucket": settings.S3_BUCKET_NAME, "Key": s3_key}, ExpiresIn=3600
    )
