"""Shared S3-compatible object storage configuration."""

from __future__ import annotations

import os

import boto3
from boto3.exceptions import Boto3Error
from botocore.client import BaseClient, Config
from botocore.exceptions import BotoCoreError


class ObjectStorageError(Exception):
    """Raised when S3-compatible storage is not configured correctly."""


def s3_endpoint_url() -> str:
    return os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")


def s3_credentials() -> tuple[str, str]:
    access_key = os.environ.get("MINIO_ROOT_USER")
    secret_key = os.environ.get("MINIO_ROOT_PASSWORD")
    if not access_key or not secret_key:
        raise ObjectStorageError(
            "MinIO credentials are required; set MINIO_ROOT_USER and "
            "MINIO_ROOT_PASSWORD."
        )
    return access_key, secret_key


def s3_bucket_name(layer: str) -> str:
    if layer not in {"bronze", "silver"}:
        raise ValueError(f"Unknown object storage layer: {layer}")
    return os.environ.get(f"S3_BUCKET_{layer.upper()}", layer)


def create_s3_client() -> BaseClient:
    access_key, secret_key = s3_credentials()
    try:
        return boto3.client(
            "s3",
            endpoint_url=s3_endpoint_url(),
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1",
        )
    except (Boto3Error, BotoCoreError) as exc:
        raise ObjectStorageError("Could not configure the S3 client.") from exc
