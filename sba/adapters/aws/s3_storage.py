"""StorageAdapter over S3 (STACK-LOCAL §4.1, AWS-MIGRATION §2, §3.4). Mirrors `FsStorage` exactly:

- `raw/...` and `derived/...` keys live in the private raw bucket under the same key;
- `pub/...` keys live in the public bucket (CloudFront origin) with `pub/` stripped, so `pub/voice/x.mp3` is served at
  `/voice/x.mp3`;
- the same key rules (`FsStorage.check_key`); a missing key raises `KeyError`; `exists` is False for a bad key;
  `list` returns full keys (with `pub/`), sorted;
- `presign_put` returns `{"url", "headers": {"Content-Type"}, "expires_in"}`: a SigV4 presigned PUT on the regional
  endpoint (the phone PUTs the chunk straight to S3, never through Lambda);
- `public_url` is `$SBA_PUBLIC_BASE/<key without pub/>` (the CloudFront https base) when set, else a same-origin path.
"""
from __future__ import annotations

from sba.adapters.local.fs_storage import FsStorage


def _is_missing(err) -> bool:
    code = str(err.response.get("Error", {}).get("Code", ""))
    return code in ("NoSuchKey", "404", "NotFound")


class S3Storage:
    def __init__(self, raw_bucket: str, public_bucket: str, region: str | None = None, public_base: str = "",
                 client=None):
        if not raw_bucket or not public_bucket:
            raise ValueError("S3Storage needs both buckets (SBA_BUCKET_RAW, SBA_BUCKET_PUBLIC)")
        self.raw_bucket = raw_bucket
        self.public_bucket = public_bucket
        self.public_base = (public_base or "").rstrip("/")
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client("s3", region_name=region,
                                  config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
        self.s3 = client

    check_key = staticmethod(FsStorage.check_key)

    def locate(self, key: str) -> tuple[str, str]:
        """(bucket, object key) for a storage key."""
        self.check_key(key)
        if key.startswith("pub/"):
            return self.public_bucket, key[4:]
        return self.raw_bucket, key

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        bucket, k = self.locate(key)
        self.s3.put_object(Bucket=bucket, Key=k, Body=data, ContentType=content_type)

    def get_bytes(self, key: str) -> bytes:
        from botocore.exceptions import ClientError

        bucket, k = self.locate(key)
        try:
            return self.s3.get_object(Bucket=bucket, Key=k)["Body"].read()
        except ClientError as e:
            if _is_missing(e):
                raise KeyError(key) from None
            raise

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            bucket, k = self.locate(key)
        except ValueError:
            return False
        try:
            self.s3.head_object(Bucket=bucket, Key=k)
            return True
        except ClientError as e:
            if _is_missing(e):
                return False
            raise

    def list(self, prefix: str) -> list[str]:
        """Every key starting with `prefix` (a key prefix, not necessarily a directory), sorted."""
        if prefix.startswith("pub/"):
            bucket, strip = self.public_bucket, "pub/"
        elif prefix.startswith(("raw/", "derived/")):
            bucket, strip = self.raw_bucket, ""
        else:
            raise ValueError(f"bad storage prefix: {prefix!r}")
        out = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix[len(strip):]):
            for obj in page.get("Contents") or []:
                k = strip + obj["Key"]
                if strip == "" and not k.startswith(("raw/", "derived/")):
                    continue  # anything else in the raw bucket is not a storage key
                out.append(k)
        return sorted(out)

    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> dict:
        bucket, k = self.locate(key)
        url = self.s3.generate_presigned_url("put_object", ExpiresIn=int(expires_s), HttpMethod="PUT",
                                             Params={"Bucket": bucket, "Key": k, "ContentType": content_type})
        return {"url": url, "headers": {"Content-Type": content_type}, "expires_in": expires_s}

    def public_url(self, key: str) -> str:
        self.check_key(key)
        if not key.startswith("pub/"):
            raise ValueError(f"not a public key: {key}")
        return f"{self.public_base}/{key[4:]}"
