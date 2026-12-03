"""Validate downloaded source workbooks and their extraction metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from src.extract.download import (
    DATASETS,
    DEFAULT_OUTPUT_DIR,
    ExtractionError,
    _validate_xlsx,
)


LOGGER = logging.getLogger(__name__)


class ValidationError(Exception):
    """Raised when a downloaded source file or its metadata is invalid."""


def validate_dataset(dataset_id: str, input_dir: Path) -> Path:
    try:
        dataset = DATASETS[dataset_id]
    except KeyError as exc:
        raise ValidationError(f"Unknown dataset: {dataset_id}") from exc

    input_dir = Path(input_dir)
    workbook_path = input_dir / dataset.filename
    metadata_path = input_dir / f"{dataset.filename}.metadata.json"
    if not workbook_path.is_file():
        raise ValidationError(f"Missing source workbook: {workbook_path}")
    if not metadata_path.is_file():
        raise ValidationError(f"Missing extraction metadata: {metadata_path}")

    try:
        metadata: Any = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValidationError(
            f"Could not read extraction metadata {metadata_path}: {exc}"
        ) from exc
    if not isinstance(metadata, dict):
        raise ValidationError(
            f"Extraction metadata must be a JSON object: {metadata_path}"
        )

    try:
        actual_sha256 = hashlib.sha256(workbook_path.read_bytes()).hexdigest()
    except OSError as exc:
        raise ValidationError(
            f"Could not read source workbook {workbook_path}: {exc}"
        ) from exc
    if metadata.get("dataset_id") != dataset_id:
        raise ValidationError(
            f"Metadata dataset_id does not match {dataset_id}: {metadata_path}"
        )
    if metadata.get("source_url") != dataset.source_url:
        raise ValidationError(
            f"Metadata source_url does not match the configured source: {metadata_path}"
        )
    if metadata.get("sha256") != actual_sha256:
        raise ValidationError(
            f"Workbook checksum does not match extraction metadata: {workbook_path}"
        )
    try:
        _validate_xlsx(workbook_path)
    except ExtractionError as exc:
        raise ValidationError(str(exc)) from exc
    except OSError as exc:
        raise ValidationError(
            f"Could not inspect source workbook {workbook_path}: {exc}"
        ) from exc

    LOGGER.info(
        "Validated %s workbook and extraction metadata (sha256=%s)",
        dataset_id,
        actual_sha256,
    )
    return workbook_path


def validate_raw_data(input_dir: Path = DEFAULT_OUTPUT_DIR) -> list[Path]:
    return [validate_dataset(dataset_id, input_dir) for dataset_id in DATASETS]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate downloaded workbook files and extraction metadata."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Raw-data directory (default: {DEFAULT_OUTPUT_DIR}).",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        validate_raw_data(args.input_dir)
    except ValidationError as exc:
        LOGGER.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
