"""S3 bytes backend for the files primitive.

When ``RYA_FILES_S3_BUCKET`` is set, file BYTES live in S3 and only metadata
stays in the store (rya_files / .rya/files). Same files API, same ctx.files -
handlers never know the difference. Large uploads can bypass the API entirely
via presigned PUT URLs (POST /files/presign -> browser PUTs to S3 -> POST
/files/{id}/confirm fires file.uploaded).
"""

from __future__ import annotations

import os
from typing import Optional


def bucket() -> Optional[str]:
    return os.environ.get("RYA_FILES_S3_BUCKET") or None


def _client():
    import boto3
    region = (os.environ.get("RYA_BEDROCK_REGION") or os.environ.get("AWS_REGION")
              or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1")
    return boto3.client("s3", region_name=region)


def key_for(file_id: str) -> str:
    return f"files/{file_id}"


def put_bytes(file_id: str, content: bytes, content_type: str) -> None:
    _client().put_object(Bucket=bucket(), Key=key_for(file_id), Body=content,
                         ContentType=content_type)


def get_bytes(file_id: str) -> Optional[bytes]:
    try:
        return _client().get_object(Bucket=bucket(), Key=key_for(file_id))["Body"].read()
    except Exception:
        return None


def head(file_id: str) -> Optional[dict]:
    try:
        h = _client().head_object(Bucket=bucket(), Key=key_for(file_id))
        return {"size": h["ContentLength"], "contentType": h.get("ContentType")}
    except Exception:
        return None


def presign_put(file_id: str, content_type: str, expires: int = 900) -> str:
    return _client().generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket(), "Key": key_for(file_id), "ContentType": content_type},
        ExpiresIn=expires)


def presign_get(file_id: str, content_type: str = None, filename: str = None,
                expires: int = 900) -> str:
    """Presigned GET so a browser can pull a large document straight from S3
    instead of shuttling tens of megabytes through the API task. The response
    headers are pinned here because the object may have been PUT with a generic
    content type: inline disposition keeps PDFs rendering in the tab."""
    params = {"Bucket": bucket(), "Key": key_for(file_id)}
    if content_type:
        params["ResponseContentType"] = content_type
    if filename:
        safe = str(filename).replace('"', "").replace("\n", " ")
        params["ResponseContentDisposition"] = f'inline; filename="{safe}"'
    return _client().generate_presigned_url("get_object", Params=params,
                                            ExpiresIn=expires)

