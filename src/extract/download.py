"""Download the selected public-source workbooks into the local raw-data area."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import tempfile
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from boto3.exceptions import Boto3Error
from botocore.exceptions import BotoCoreError
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.object_storage import (
    ObjectStorageError,
    create_s3_client,
    s3_bucket_name,
)


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "raw"
CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class Dataset:
    dataset_id: str
    name: str
    publisher: str
    source_release: str
    source_url: str
    source_page_url: str
    filename: str


DATASETS = {
    "home-office-asylum": Dataset(
        dataset_id="home-office-asylum",
        name="Asylum claims and initial decisions detailed datasets",
        publisher="Home Office",
        source_release="Year ending September 2026",
        source_url=(
            "https://assets.publishing.service.gov.uk/media/"
            "6afd7a71f24e0dfc46aa7f73/"
            "asylum-claims-datasets-sep-2026.xlsx"
        ),
        source_page_url=(
            "https://www.gov.uk/government/statistical-data-sets/"
            "immigration-system-statistics-data-tables"
        ),
        filename="asylum-claims-datasets-sep-2026.xlsx",
    ),
    "ons-population": Dataset(
        dataset_id="ons-population",
        name="Estimates of the population for the UK and constituent countries",
        publisher="Office for National Statistics",
        source_release="Mid-2025 edition",
        source_url=(
            "https://www.ons.gov.uk/file?uri="
            "/peoplepopulationandcommunity/populationandmigration/"
            "populationestimates/datasets/"
            "populationestimatesforukenglandandwalesscotlandandnorthernireland/"
            "mid2025/mye25tablesuk.xlsx"
        ),
        source_page_url=(
            "https://www.ons.gov.uk/peoplepopulationandcommunity/"
            "populationandmigration/populationestimates/datasets/"
            "populationestimatesforukenglandandwalesscotlandandnorthernireland"
        ),
        filename="mye25tablesuk.xlsx",
    ),
}


class ExtractionError(Exception):
    """Raised when a source workbook cannot be safely downloaded and recorded."""


def _build_session() -> requests.Session:
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        status=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {"User-Agent": "uk-immigration-etl-platform/0.1"}
    )
    return session


def _validate_xlsx(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as workbook:
            required_members = {"[Content_Types].xml", "xl/workbook.xml"}
            if not required_members.issubset(workbook.namelist()):
                raise ExtractionError(
                    f"Downloaded file is not a valid Excel workbook: {path.name}"
                )
            corrupt_member = workbook.testzip()
            if corrupt_member is not None:
                raise ExtractionError(
                    f"Excel workbook contains a corrupt member: {corrupt_member}"
                )
    except zipfile.BadZipFile as exc:
        raise ExtractionError(
            f"Downloaded file is not a valid Excel workbook: {path.name}"
        ) from exc


def _write_metadata(path: Path, metadata: dict[str, Any]) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(metadata, temporary_file, indent=2, sort_keys=True)
            temporary_file.write("\n")
        os.replace(temporary_path, path)
    except OSError as exc:
        raise ExtractionError(
            f"Could not write extraction metadata to {path}: {exc}"
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def upload_to_bronze(local_file_path: Path, object_name: str) -> None:
    """Upload a local extraction artifact to the configured bronze bucket."""
    try:
        s3_client = create_s3_client()
        bucket = s3_bucket_name("bronze")
        s3_client.upload_file(str(local_file_path), bucket, object_name)
    except ObjectStorageError as exc:
        raise ExtractionError(str(exc)) from exc
    except (Boto3Error, BotoCoreError) as exc:
        raise ExtractionError(
            f"Could not upload {local_file_path.name} to s3://{bucket}/{object_name}: "
            f"{exc}"
        ) from exc

    LOGGER.info(
        "Uploaded %s to s3://%s/%s",
        local_file_path,
        bucket,
        object_name,
    )


def download_dataset(
    dataset_id: str,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    session: requests.Session | None = None,
) -> tuple[Path, Path]:
    """Download one configured workbook and return its data and metadata paths."""
    try:
        dataset = DATASETS[dataset_id]
    except KeyError as exc:
        raise ExtractionError(f"Unknown dataset: {dataset_id}") from exc

    output_dir = Path(output_dir)
    output_path = output_dir / dataset.filename
    metadata_path = output_dir / f"{dataset.filename}.metadata.json"
    temporary_path: Path | None = None
    owns_session = session is None
    http_session = session or _build_session()

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with http_session.get(
            dataset.source_url,
            stream=True,
            timeout=(10, 60),
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type")
            etag = response.headers.get("ETag")
            last_modified = response.headers.get("Last-Modified")
            status_code = response.status_code
            digest = hashlib.sha256()
            size_bytes = 0

            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=output_dir,
                prefix=f".{dataset.filename}.",
                suffix=".part",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        temporary_file.write(chunk)
                        digest.update(chunk)
                        size_bytes += len(chunk)

        if size_bytes == 0:
            raise ExtractionError(f"Downloaded an empty file for {dataset_id}")
        _validate_xlsx(temporary_path)

        metadata = {
            **asdict(dataset),
            "retrieved_at_utc": datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "file_size_bytes": size_bytes,
            "sha256": digest.hexdigest(),
            "content_type": content_type,
            "etag": etag,
            "last_modified": last_modified,
            "http_status": status_code,
        }
        os.replace(temporary_path, output_path)
        temporary_path = None
        _write_metadata(metadata_path, metadata)
        LOGGER.info(
            "Downloaded %s to %s (%s bytes, sha256=%s)",
            dataset_id,
            output_path,
            size_bytes,
            metadata["sha256"],
        )
        prefix = "home_office" if dataset.publisher == "Home Office" else "ons"
        upload_to_bronze(output_path, f"{prefix}/{output_path.name}")
        upload_to_bronze(metadata_path, f"{prefix}/{metadata_path.name}")
        return output_path, metadata_path
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else None
        detail = f"HTTP {status}" if status is not None else str(exc)
        raise ExtractionError(
            f"Could not download {dataset_id} from its configured source: {detail}"
        ) from exc
    except OSError as exc:
        raise ExtractionError(
            f"Could not save the {dataset_id} download: {exc}"
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        if owns_session:
            http_session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download the configured Home Office and ONS source workbooks."
    )
    parser.add_argument(
        "datasets",
        nargs="*",
        choices=[*DATASETS, "all"],
        default=["all"],
        help="Dataset IDs to download, or 'all' (default).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Raw-data output directory (default: {DEFAULT_OUTPUT_DIR}).",
    )
    args = parser.parse_args(argv)
    selected_ids = list(DATASETS) if "all" in args.datasets else args.datasets
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        for dataset_id in selected_ids:
            download_dataset(dataset_id, output_dir=args.output_dir)
    except ExtractionError as exc:
        LOGGER.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
