"""Standardise and validate source workbooks into warehouse-ready Parquet facts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
from boto3.exceptions import Boto3Error
from botocore.exceptions import BotoCoreError
from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from src.object_storage import (
    ObjectStorageError,
    create_s3_client,
    s3_bucket_name,
    s3_credentials,
    s3_endpoint_url,
)


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HOME_OFFICE_FILE = (
    PROJECT_ROOT / "data" / "raw" / "asylum-claims-datasets-sep-2026.xlsx"
)
DEFAULT_ONS_FILE = PROJECT_ROOT / "data" / "raw" / "mye25tablesuk.xlsx"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"
MYE2_SHEETS = (
    ("MYE2 - Persons", "Persons"),
    ("MYE2 - Females", "Females"),
    ("MYE2 - Males", "Males"),
)
ONS_RELEASE = "Mid-2025"


class TransformationError(Exception):
    """Raised when source data fails transformation or validation."""


@dataclass(frozen=True)
class SheetExport:
    path: Path
    headers: tuple[Any, ...]


HOME_OFFICE_TABLES = {
    "Data_Asy_D01": {
        "fact": "fact_asylum_claims",
        "min_year": 2001,
        "columns": (
            ("nationality", 2),
            ("region", 3),
            ("age", 4),
            ("sex", 5),
            ("applicant_type", 6),
            ("uasc", 7),
            ("location_of_claim", 8),
        ),
        "measure": ("claims", 9),
        "grain": (
            "year",
            "quarter",
            "nationality",
            "region",
            "age",
            "sex",
            "applicant_type",
            "uasc",
            "location_of_claim",
        ),
    },
    "Data_Asy_D01a": {
        "fact": "fact_asylum_prior_route",
        "min_year": 2018,
        "columns": (
            ("nationality", 2),
            ("region", 3),
            ("route_prior_to_claim_group", 4),
            ("route_prior_to_claim", 5),
            ("route_prior_to_claim_subgroup", 6),
        ),
        "measure": ("claims", 7),
        "grain": (
            "year",
            "quarter",
            "nationality",
            "region",
            "route_prior_to_claim_group",
            "route_prior_to_claim",
            "route_prior_to_claim_subgroup",
        ),
    },
    "Data_Asy_D02": {
        "fact": "fact_asylum_decisions",
        "min_year": 2001,
        "columns": (
            ("nationality", 2),
            ("region", 3),
            ("case_outcome_group", 4),
            ("case_outcome", 5),
            ("age", 6),
            ("sex", 7),
            ("applicant_type", 8),
            ("uasc", 9),
        ),
        "measure": ("decisions", 10),
        "grain": (
            "year",
            "quarter",
            "nationality",
            "region",
            "case_outcome_group",
            "case_outcome",
            "age",
            "sex",
            "applicant_type",
            "uasc",
        ),
    },
}


def normalize_header(value: Any) -> str:
    """Convert a source header to a stable comparison key."""
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def export_worksheet_to_csv(
    workbook_path: Path,
    sheet_name: str,
    header_row: int,
    output_path: Path,
) -> SheetExport:
    """Stream a worksheet's data rows to CSV for Spark's distributed CSV reader."""
    workbook_path = Path(workbook_path)
    output_path = Path(output_path)
    try:
        workbook = openpyxl.load_workbook(
            workbook_path,
            read_only=True,
            data_only=True,
        )
    except (
        OSError,
        openpyxl.utils.exceptions.InvalidFileException,
        zipfile.BadZipFile,
    ) as exc:
        raise TransformationError(
            f"Could not open source workbook {workbook_path}: {exc}"
        ) from exc

    try:
        if sheet_name not in workbook.sheetnames:
            raise TransformationError(
                f"Worksheet {sheet_name!r} is missing from {workbook_path.name}"
            )
        worksheet = workbook[sheet_name]
        try:
            header_values = next(
                worksheet.iter_rows(
                    min_row=header_row,
                    max_row=header_row,
                    values_only=True,
                )
            )
        except StopIteration as exc:
            raise TransformationError(
                f"Worksheet {sheet_name!r} has no header at row {header_row}"
            ) from exc

        width = max(
            (index + 1 for index, value in enumerate(header_values) if value is not None),
            default=0,
        )
        if width == 0:
            raise TransformationError(
                f"Worksheet {sheet_name!r} has an empty header row"
            )
        headers = tuple(header_values[:width])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8", newline="") as csv_file:
            writer = csv.writer(csv_file, lineterminator="\n")
            for row in worksheet.iter_rows(
                min_row=header_row + 1,
                max_col=width,
                values_only=True,
            ):
                if not any(value is not None and str(value).strip() for value in row):
                    continue
                writer.writerow(["" if value is None else value for value in row])
        return SheetExport(path=output_path, headers=headers)
    finally:
        workbook.close()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_bronze_workbooks(output_dir: Path) -> tuple[Path, Path]:
    """Download the configured source workbooks and sidecars from bronze."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    bucket = s3_bucket_name("bronze")
    try:
        s3_client = create_s3_client()
    except ObjectStorageError as exc:
        raise TransformationError(str(exc)) from exc

    sources = (
        ("home_office", DEFAULT_HOME_OFFICE_FILE.name),
        ("ons", DEFAULT_ONS_FILE.name),
    )
    downloaded_paths = []
    for prefix, filename in sources:
        workbook_path = output_dir / filename
        metadata_path = workbook_path.with_name(f"{filename}.metadata.json")
        for path in (workbook_path, metadata_path):
            object_name = f"{prefix}/{path.name}"
            try:
                s3_client.download_file(bucket, object_name, str(path))
            except (Boto3Error, BotoCoreError, OSError) as exc:
                raise TransformationError(
                    f"Could not download s3://{bucket}/{object_name}: {exc}"
                ) from exc
        downloaded_paths.append(workbook_path)

    return downloaded_paths[0], downloaded_paths[1]


def load_source_metadata(workbook_path: Path, expected_dataset_id: str) -> dict[str, Any]:
    workbook_path = Path(workbook_path)
    metadata_path = workbook_path.with_name(
        f"{workbook_path.name}.metadata.json"
    )
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TransformationError(
            f"Could not read extraction metadata {metadata_path}: {exc}"
        ) from exc

    required_fields = (
        "dataset_id",
        "filename",
        "publisher",
        "source_release",
        "retrieved_at_utc",
        "sha256",
    )
    missing = [field for field in required_fields if not metadata.get(field)]
    if missing:
        raise TransformationError(
            f"Extraction metadata {metadata_path.name} is missing: "
            + ", ".join(missing)
        )
    if metadata["dataset_id"] != expected_dataset_id:
        raise TransformationError(
            f"{workbook_path.name} metadata identifies dataset "
            f"{metadata['dataset_id']!r}, expected {expected_dataset_id!r}"
        )
    if metadata["filename"] != workbook_path.name:
        raise TransformationError(
            f"Extraction metadata filename does not match {workbook_path.name}"
        )
    actual_hash = _file_sha256(workbook_path)
    if actual_hash != metadata["sha256"]:
        raise TransformationError(
            f"Source workbook checksum does not match its extraction metadata: "
            f"{workbook_path.name}"
        )
    return metadata


def _spark_csv(spark: SparkSession, export: SheetExport) -> DataFrame:
    schema = StructType(
        [
            StructField(f"_c{index}", StringType(), True)
            for index in range(len(export.headers))
        ]
    )
    return (
        spark.read.schema(schema)
        .option("header", "false")
        .option("mode", "FAILFAST")
        .option("multiLine", "true")
        .csv(str(export.path.resolve()))
    )


def _text(index: int) -> F.Column:
    value = F.trim(F.col(f"_c{index}"))
    return F.when(value.isNull() | (value == ""), F.lit(None).cast("string")).otherwise(
        value
    )


def _number(index: int, sql_type: str = "BIGINT") -> F.Column:
    return F.expr(f"try_cast(`_c{index}` AS {sql_type})")


def _add_lineage(
    frame: DataFrame,
    metadata: dict[str, Any],
    sheet_name: str,
) -> DataFrame:
    fields = {
        "source_dataset_id": metadata["dataset_id"],
        "source_publisher": metadata["publisher"],
        "source_file": metadata["filename"],
        "source_sheet": sheet_name,
        "source_release": metadata["source_release"],
        "source_url": metadata["source_url"],
        "source_page_url": metadata["source_page_url"],
        "source_retrieved_at_utc": metadata["retrieved_at_utc"],
        "source_sha256": metadata["sha256"],
    }
    for column, value in fields.items():
        frame = frame.withColumn(column, F.lit(value))
    return frame


def _fail_if_rows(
    frame: DataFrame,
    condition: F.Column,
    message: str,
    sample_columns: list[str] | None = None,
) -> None:
    bad = frame.filter(condition)
    bad_count = bad.count()
    if bad_count:
        sample_frame = bad.select(*(sample_columns or bad.columns)).limit(3)
        sample = [row.asDict(recursive=True) for row in sample_frame.collect()]
        raise TransformationError(f"{message}: {bad_count} invalid row(s); sample={sample}")


def _assert_nonempty(frame: DataFrame, name: str) -> None:
    row_count = frame.count()
    if row_count == 0:
        raise TransformationError(f"{name} contains no data rows")


def _assert_required(frame: DataFrame, columns: tuple[str, ...], name: str) -> None:
    condition = None
    for column in columns:
        test = F.col(column).isNull()
        condition = test if condition is None else condition | test
    _fail_if_rows(
        frame,
        condition,
        f"{name} has null required fields",
        list(columns),
    )


def _assert_nonnegative(frame: DataFrame, columns: tuple[str, ...], name: str) -> None:
    condition = None
    for column in columns:
        test = F.col(column).isNotNull() & (F.col(column) < 0)
        condition = test if condition is None else condition | test
    _fail_if_rows(frame, condition, f"{name} has negative count values", list(columns))


def _assert_unique(frame: DataFrame, grain: tuple[str, ...], name: str) -> None:
    duplicates = (
        frame.groupBy(*grain)
        .count()
        .filter(F.col("count") > 1)
    )
    duplicate_count = duplicates.count()
    if duplicate_count:
        sample = [row.asDict() for row in duplicates.limit(3).collect()]
        raise TransformationError(
            f"{name} is not unique at its documented grain: "
            f"{duplicate_count} duplicate key(s); sample={sample}"
        )


def _assert_numeric_parse(
    frame: DataFrame,
    raw_column: str,
    parsed_value: Column,
    name: str,
    allow_no_data: bool = False,
) -> None:
    raw_value = F.trim(F.col(raw_column))
    condition = raw_value.isNotNull() & parsed_value.isNull()
    if allow_no_data:
        condition = condition & (F.lower(raw_value) != "no data")
    _fail_if_rows(
        frame,
        condition,
        f"{name} contains a non-numeric measure",
        [raw_column],
    )


def _clean_ons_base(frame: DataFrame) -> DataFrame:
    return frame.select(
        _text(0).alias("geography_code"),
        _text(1).alias("geography_name"),
        _text(2).alias("geography_type"),
    )


def _validate_fact(
    frame: DataFrame,
    name: str,
    required: tuple[str, ...],
    grain: tuple[str, ...],
) -> None:
    _assert_nonempty(frame, name)
    _assert_required(frame, required, name)
    _assert_unique(frame, grain, name)


def _transform_home_office(
    frame: DataFrame,
    sheet_name: str,
    export: SheetExport,
    metadata: dict[str, Any],
) -> tuple[str, DataFrame, DataFrame | None]:
    spec = HOME_OFFICE_TABLES[sheet_name]
    _validate_header(
        export,
        (
            "year",
            "quarter",
            *(column for column, _ in spec["columns"]),
            spec["measure"][0],
        ),
        sheet_name,
    )
    year = _number(0, "INT")
    quarter_text = _text(1)
    quarter_year_text = F.regexp_extract(quarter_text, r"^(\d{4})\s+Q([1-4])$", 1)
    quarter_number_text = F.regexp_extract(
        quarter_text,
        r"^\d{4}\s+Q([1-4])$",
        1,
    )
    output = frame.select(
        year.alias("year"),
        F.regexp_extract(quarter_text, r"^\d{4}\s+Q([1-4])$", 1)
        .cast("int")
        .alias("quarter"),
        *[
            _text(index).alias(column)
            for column, index in spec["columns"]
        ],
        _number(spec["measure"][1], "BIGINT").alias(spec["measure"][0]),
    )
    output = output.withColumn(
        "period_label",
        F.concat(
            F.col("year").cast("string"),
            F.lit(" Q"),
            F.col("quarter").cast("string"),
        ),
    )

    _assert_nonempty(output, sheet_name)
    _fail_if_rows(
        frame,
        year.isNull()
        | (year < spec["min_year"])
        | (year > 2026)
        | (quarter_year_text == "")
        | (quarter_number_text == "")
        | (year != quarter_year_text.cast("int")),
        f"{sheet_name} has an invalid or inconsistent year/quarter",
        ["_c0", "_c1"],
    )
    _assert_numeric_parse(
        frame,
        f"_c{spec['measure'][1]}",
        _number(spec["measure"][1], "BIGINT"),
        sheet_name,
    )
    _assert_required(
        output,
        (
            "year",
            "quarter",
            "period_label",
            *(column for column, _ in spec["columns"]),
            spec["measure"][0],
        ),
        sheet_name,
    )
    _assert_nonnegative(output, (spec["measure"][0],), sheet_name)
    if sheet_name == "Data_Asy_D01":
        duplicate_keys = (
            output.groupBy(*spec["grain"])
            .count()
            .filter(F.col("count") > 1)
            .select(*spec["grain"])
        )
        rejected = (
            output.join(duplicate_keys, list(spec["grain"]), "left_semi")
            .withColumn(
                "rejection_reason",
                F.lit("duplicate source records at documented fact grain"),
            )
        )
        output = output.join(duplicate_keys, list(spec["grain"]), "left_anti")
        _assert_unique(output, spec["grain"], sheet_name)
        if rejected.limit(1).count():
            LOGGER.warning(
                "%s has %s source rows with duplicate grain keys; "
                "quarantining them in rejected_fact_asylum_claims",
                sheet_name,
                rejected.count(),
            )
        return (
            spec["fact"],
            _add_lineage(output, metadata, sheet_name),
            _add_lineage(rejected, metadata, sheet_name),
        )
    _assert_unique(output, spec["grain"], sheet_name)
    return spec["fact"], _add_lineage(output, metadata, sheet_name), None


def _validate_header(
    export: SheetExport,
    expected_prefix: tuple[str, ...],
    sheet_name: str,
) -> None:
    actual = tuple(normalize_header(value) for value in export.headers)
    if actual[: len(expected_prefix)] != expected_prefix:
        raise TransformationError(
            f"{sheet_name} header changed: expected prefix {expected_prefix}, "
            f"found {actual[:len(expected_prefix)]}"
        )


def _transform_mye1(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(export, ("groups_codes",), "MYE1")
    country_codes = frame.filter(_text(0) == "Country Code").first()
    if country_codes is None:
        raise TransformationError("MYE1 is missing its Country Code row")
    geography_names = [str(value).replace("\n", " ").strip() for value in export.headers[1:]]
    if len(geography_names) != 7:
        raise TransformationError(
            f"MYE1 expected seven geography columns, found {len(geography_names)}"
        )

    groups = frame.filter(_text(0).isin("All Persons", "Females", "Males"))
    rows = []
    for offset, geography_name in enumerate(geography_names, start=1):
        geography_code = country_codes[f"_c{offset}"]
        if not geography_code:
            raise TransformationError(
                f"MYE1 has no geography code for {geography_name}"
            )
        population_group = (
            F.when(_text(0) == "All Persons", F.lit("Persons"))
            .when(_text(0) == "Females", F.lit("Females"))
            .otherwise(F.lit("Males"))
        )
        value = _number(offset, "BIGINT")
        rows.append(
            groups.select(
                F.lit(str(geography_code).strip()).alias("geography_code"),
                F.lit(geography_name).alias("geography_name"),
                F.lit("Country").alias("geography_type"),
                population_group.alias("population_group"),
                value.alias("population"),
            )
        )
    output = rows[0]
    for row in rows[1:]:
        output = output.unionByName(row)
    output = output.withColumn("reference_period", F.lit(ONS_RELEASE))
    _assert_nonempty(output, "MYE1")
    _assert_required(
        output,
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "population_group",
            "population",
            "reference_period",
        ),
        "MYE1",
    )
    _assert_nonnegative(output, ("population",), "MYE1")
    _assert_unique(
        output,
        ("geography_code", "population_group", "reference_period"),
        "MYE1",
    )

    persons = output.filter(F.col("population_group") == "Persons").select(
        "geography_code",
        F.col("population").alias("persons"),
    )
    sex_totals = (
        output.filter(F.col("population_group").isin("Females", "Males"))
        .groupBy("geography_code")
        .agg(F.sum("population").alias("sex_total"))
    )
    compared = persons.join(sex_totals, "geography_code", "full")
    _fail_if_rows(
        compared,
        F.col("persons").isNull()
        | F.col("sex_total").isNull()
        | (F.col("persons") != F.col("sex_total")),
        "MYE1 Persons does not reconcile to Females plus Males",
        ["geography_code", "persons", "sex_total"],
    )
    return _add_lineage(output, metadata, "MYE1")


def _transform_mye2(
    frames: dict[str, DataFrame],
    exports: dict[str, SheetExport],
    metadata: dict[str, Any],
) -> DataFrame:
    output_parts = []
    for sheet_name, population_group in MYE2_SHEETS:
        export = exports[sheet_name]
        _validate_header(
            export,
            ("code", "name", "geography", "all_ages"),
            sheet_name,
        )
        frame = frames[sheet_name]
        def part(age_label: str, index: int) -> DataFrame:
            return frame.select(
                _text(0).alias("geography_code"),
                _text(1).alias("geography_name"),
                _text(2).alias("geography_type"),
                F.lit(population_group).alias("population_group"),
                F.lit(age_label).alias("age"),
                _number(index, "BIGINT").alias("population"),
            )

        output_parts.append(part("All ages", 3))
        for index, header in enumerate(export.headers[4:], start=4):
            if header is not None and str(header).strip():
                output_parts.append(part(str(header).strip(), index))

    output = output_parts[0]
    for part in output_parts[1:]:
        output = output.unionByName(part)
    output = output.withColumn("reference_period", F.lit(ONS_RELEASE))
    _validate_fact(
        output,
        "MYE2",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "population_group",
            "age",
            "population",
            "reference_period",
        ),
        (
            "geography_code",
            "population_group",
            "age",
            "reference_period",
        ),
    )
    _assert_nonnegative(output, ("population",), "MYE2")

    persons = output.filter(F.col("population_group") == "Persons").alias("p")
    sex_totals = (
        output.filter(F.col("population_group").isin("Females", "Males"))
        .groupBy("geography_code", "age")
        .agg(F.sum("population").alias("sex_total"))
        .alias("s")
    )
    compared = persons.join(sex_totals, ["geography_code", "age"], "full")
    _fail_if_rows(
        compared,
        F.col("p.population").isNull()
        | F.col("s.sex_total").isNull()
        | (F.col("p.population") != F.col("s.sex_total")),
        "MYE2 Persons does not reconcile to Females plus Males",
        ["geography_code", "age", "population", "sex_total"],
    )
    return _add_lineage(output, metadata, "MYE2")


def _transform_mye3(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(
        export,
        (
            "code",
            "name",
            "geography",
            "estimated_population_mid_2024",
            "births",
            "deaths",
            "births_minus_deaths",
            "internal_migration_inflow",
            "internal_migration_outflow",
            "internal_migration_net",
            "international_migration_inflow",
            "international_migration_outflow",
            "international_migration_net",
            "other",
            "estimated_population_mid_2025",
        ),
        "MYE3",
    )
    output = frame.select(
        *[F.col(f"_c{index}") for index in range(len(export.headers))],
        _text(0).alias("geography_code"),
        _text(1).alias("geography_name"),
        _text(2).alias("geography_type"),
    )
    values = [
        ("estimated_population_mid_2024", 3, False),
        ("births", 4, False),
        ("deaths", 5, False),
        ("births_minus_deaths", 6, False),
        ("internal_migration_inflow", 7, True),
        ("internal_migration_outflow", 8, True),
        ("internal_migration_net", 9, False),
        ("international_migration_inflow", 10, False),
        ("international_migration_outflow", 11, False),
        ("international_migration_net", 12, False),
        ("other_changes", 13, False),
        ("estimated_population_mid_2025", 14, False),
    ]
    for column, index, allow_no_data in values:
        raw = F.trim(F.col(f"_c{index}"))
        parsed = _number(index, "BIGINT")
        if allow_no_data:
            is_no_data = F.lower(raw) == "no data"
            output = output.withColumn(
                column,
                F.when(is_no_data, F.lit(None).cast("long")).otherwise(parsed),
            ).withColumn(
                f"{column}_status",
                F.when(is_no_data, F.lit("not_available"))
                .when(parsed.isNull(), F.lit("missing"))
                .otherwise(F.lit("available")),
            )
        else:
            output = output.withColumn(column, parsed)
            _assert_numeric_parse(
                frame,
                f"_c{index}",
                parsed,
                "MYE3",
            )

    output = output.drop(*[f"_c{index}" for index in range(len(export.headers))])
    output = (
        output.withColumn("period_start_year", F.lit(2024))
        .withColumn("period_end_year", F.lit(2025))
        .withColumn("period_label", F.lit("Mid-2024 to Mid-2025"))
    )
    _validate_fact(
        output,
        "MYE3",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "estimated_population_mid_2024",
            "births",
            "deaths",
            "births_minus_deaths",
            "internal_migration_net",
            "international_migration_inflow",
            "international_migration_outflow",
            "international_migration_net",
            "other_changes",
            "estimated_population_mid_2025",
            "period_start_year",
            "period_end_year",
            "period_label",
        ),
        ("geography_code", "period_start_year", "period_end_year"),
    )
    _fail_if_rows(
        output,
        F.col("internal_migration_inflow_status").isin("missing")
        | F.col("internal_migration_outflow_status").isin("missing"),
        "MYE3 has an unavailable internal migration value not marked 'No data'",
        [
            "geography_code",
            "internal_migration_inflow",
            "internal_migration_inflow_status",
            "internal_migration_outflow",
            "internal_migration_outflow_status",
        ],
    )
    _assert_nonnegative(
        output,
        (
            "estimated_population_mid_2024",
            "births",
            "deaths",
            "internal_migration_inflow",
            "internal_migration_outflow",
            "international_migration_inflow",
            "international_migration_outflow",
            "estimated_population_mid_2025",
        ),
        "MYE3",
    )
    _fail_if_rows(
        output,
        F.abs(
            F.col("estimated_population_mid_2024")
            + F.col("births_minus_deaths")
            + F.col("internal_migration_net")
            + F.col("international_migration_net")
            + F.col("other_changes")
            - F.col("estimated_population_mid_2025")
        )
        > 10,
        "MYE3 population change does not reconcile within 10 people",
        [
            "geography_code",
            "estimated_population_mid_2024",
            "births_minus_deaths",
            "internal_migration_net",
            "international_migration_net",
            "other_changes",
            "estimated_population_mid_2025",
        ],
    )
    return _add_lineage(output, metadata, "MYE3")


def _year_from_header(header: Any, sheet_name: str) -> int:
    match = re.search(r"(20\d{2})", str(header))
    if not match:
        raise TransformationError(
            f"{sheet_name} has an unrecognised year header: {header!r}"
        )
    return int(match.group(1))


def _long_population_series(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(export, ("code", "name", "geography"), "MYE4")
    parts = []
    for index, header in enumerate(export.headers[3:], start=3):
        if header is None:
            continue
        year = _year_from_header(header, "MYE4")
        if not str(header).strip().lower().startswith("mid"):
            raise TransformationError(f"MYE4 has an unexpected period: {header!r}")
        parts.append(
            frame.select(
                _text(0).alias("geography_code"),
                _text(1).alias("geography_name"),
                _text(2).alias("geography_type"),
                F.lit(year).alias("estimate_year"),
                F.lit(f"Mid-{year}").alias("period_label"),
                _number(index, "BIGINT").alias("population_estimate"),
            )
        )
    output = parts[0]
    for part in parts[1:]:
        output = output.unionByName(part)
    _validate_fact(
        output,
        "MYE4",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "estimate_year",
            "period_label",
            "population_estimate",
        ),
        ("geography_code", "estimate_year"),
    )
    _assert_nonnegative(output, ("population_estimate",), "MYE4")
    return _add_lineage(output, metadata, "MYE4")


def _long_density_series(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(
        export,
        ("code", "name", "geography", "area_sq_km"),
        "MYE5",
    )
    parts = []
    for index in range(4, len(export.headers), 2):
        if index + 1 >= len(export.headers):
            raise TransformationError("MYE5 has an incomplete population/density pair")
        population_header = str(export.headers[index] or "").strip()
        density_header = str(export.headers[index + 1] or "").strip()
        year = _year_from_header(population_header, "MYE5")
        if (
            "estimated population" not in population_header.lower()
            or year != _year_from_header(density_header, "MYE5")
            or "people per sq" not in density_header.lower()
        ):
            raise TransformationError(
                f"MYE5 has an unexpected year pair: "
                f"{population_header!r}, {density_header!r}"
            )
        parts.append(
            frame.select(
                _text(0).alias("geography_code"),
                _text(1).alias("geography_name"),
                _text(2).alias("geography_type"),
                _number(3, "DOUBLE").alias("area_sq_km"),
                F.lit(year).alias("estimate_year"),
                F.lit(f"Mid-{year}").alias("period_label"),
                _number(index, "BIGINT").alias("population_estimate"),
                _number(index + 1, "DOUBLE").alias("people_per_sq_km"),
            )
        )
    output = parts[0]
    for part in parts[1:]:
        output = output.unionByName(part)
    _validate_fact(
        output,
        "MYE5",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "area_sq_km",
            "estimate_year",
            "period_label",
            "population_estimate",
            "people_per_sq_km",
        ),
        ("geography_code", "estimate_year"),
    )
    _assert_nonnegative(
        output,
        ("population_estimate", "people_per_sq_km"),
        "MYE5",
    )
    _fail_if_rows(
        output,
        F.col("area_sq_km") <= 0,
        "MYE5 area must be positive",
        ["geography_code", "area_sq_km"],
    )
    _fail_if_rows(
        output,
        F.abs(
            F.col("people_per_sq_km")
            - F.col("population_estimate") / F.col("area_sq_km")
        )
        > 0.500001,
        "MYE5 published density differs from population divided by area",
        [
            "geography_code",
            "estimate_year",
            "population_estimate",
            "area_sq_km",
            "people_per_sq_km",
        ],
    )
    return _add_lineage(output, metadata, "MYE5")


def _long_median_age_series(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(export, ("code", "name", "geography"), "MYE6")
    parts = []
    for index, header in enumerate(export.headers[3:], start=3):
        if header is None:
            continue
        year = _year_from_header(header, "MYE6")
        parts.append(
            frame.select(
                _text(0).alias("geography_code"),
                _text(1).alias("geography_name"),
                _text(2).alias("geography_type"),
                F.lit(year).alias("estimate_year"),
                F.lit(f"Mid-{year}").alias("period_label"),
                _number(index, "DOUBLE").alias("median_age"),
            )
        )
    output = parts[0]
    for part in parts[1:]:
        output = output.unionByName(part)
    _validate_fact(
        output,
        "MYE6",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "estimate_year",
            "period_label",
            "median_age",
        ),
        ("geography_code", "estimate_year"),
    )
    _fail_if_rows(
        output,
        F.col("median_age") < 0,
        "MYE6 median age must be non-negative",
        ["geography_code", "estimate_year", "median_age"],
    )
    return _add_lineage(output, metadata, "MYE6")


def _long_uncertainty_series(
    frame: DataFrame,
    export: SheetExport,
    metadata: dict[str, Any],
) -> DataFrame:
    _validate_header(export, ("code", "name", "geography"), "MYE0")
    if (len(export.headers) - 3) % 3:
        raise TransformationError("MYE0 confidence intervals are not complete triples")
    parts = []
    for index in range(3, len(export.headers), 3):
        estimate_header = str(export.headers[index] or "").strip()
        lower_header = str(export.headers[index + 1] or "").strip().lower()
        upper_header = str(export.headers[index + 2] or "").strip().lower()
        year = _year_from_header(estimate_header, "MYE0")
        if (
            not estimate_header.lower().startswith("mid")
            or year != _year_from_header(export.headers[index + 1], "MYE0")
            or year != _year_from_header(export.headers[index + 2], "MYE0")
            or "lower bound" not in lower_header
            or "upper bound" not in upper_header
        ):
            raise TransformationError(
                f"MYE0 has an unexpected confidence interval header near "
                f"{estimate_header!r}"
            )
        parts.append(
            frame.select(
                _text(0).alias("geography_code"),
                _text(1).alias("geography_name"),
                _text(2).alias("geography_type"),
                F.lit(year).alias("estimate_year"),
                F.lit(f"Mid-{year}").alias("period_label"),
                _number(index, "DOUBLE").alias("population_estimate"),
                _number(index + 1, "DOUBLE").alias("confidence_interval_lower"),
                _number(index + 2, "DOUBLE").alias("confidence_interval_upper"),
            )
        )
    output = parts[0]
    for part in parts[1:]:
        output = output.unionByName(part)
    _validate_fact(
        output,
        "MYE0",
        (
            "geography_code",
            "geography_name",
            "geography_type",
            "estimate_year",
            "period_label",
            "population_estimate",
            "confidence_interval_lower",
            "confidence_interval_upper",
        ),
        ("geography_code", "estimate_year"),
    )
    _fail_if_rows(
        output,
        (F.col("confidence_interval_lower") > F.col("population_estimate"))
        | (F.col("population_estimate") > F.col("confidence_interval_upper")),
        "MYE0 estimate is outside its confidence interval",
        [
            "geography_code",
            "estimate_year",
            "population_estimate",
            "confidence_interval_lower",
            "confidence_interval_upper",
        ],
    )
    return _add_lineage(output, metadata, "MYE0")


def _write_outputs(
    outputs: dict[str, DataFrame],
    output_dir: Path,
    write_to_silver: bool,
) -> dict[str, int]:
    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and not output_dir.is_dir():
        raise TransformationError(
            f"Output path exists and is not a directory: {output_dir}"
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    staging_dir = output_dir.with_name(f".{output_dir.name}.staging-{run_id}")
    counts = {name: frame.count() for name, frame in outputs.items()}
    replaced: list[tuple[Path, Path]] = []

    try:
        for name, frame in outputs.items():
            frame.write.mode("errorifexists").parquet(
                str((staging_dir / name).resolve())
            )
        if write_to_silver:
            silver_bucket = s3_bucket_name("silver")
            for name, frame in outputs.items():
                prefix = (
                    "home_office"
                    if name.startswith(("fact_asylum_", "rejected_fact_asylum_"))
                    else "ons"
                )
                silver_path = f"s3a://{silver_bucket}/{prefix}/{name}"
                LOGGER.info("Writing %s to %s", name, silver_path)
                frame.write.mode("overwrite").parquet(silver_path)
        for name in outputs:
            staged_path = staging_dir / name
            destination = output_dir / name
            backup = staging_dir / f"{name}.backup"
            if destination.exists():
                if not destination.is_dir():
                    raise TransformationError(
                        f"Fact output exists and is not a directory: {destination}"
                    )
                destination.rename(backup)
            try:
                staged_path.rename(destination)
            except OSError:
                if backup.exists():
                    backup.rename(destination)
                raise
            replaced.append((destination, backup))
    except (OSError, TransformationError) as exc:
        for destination, backup in reversed(replaced):
            if destination.exists():
                shutil.rmtree(destination)
            if backup.exists():
                backup.rename(destination)
        if isinstance(exc, TransformationError):
            raise
        raise TransformationError(
            f"Could not write transformed Parquet outputs: {exc}"
        ) from exc
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
    return counts


def transform_workbooks(
    spark: SparkSession,
    home_office_path: Path = DEFAULT_HOME_OFFICE_FILE,
    ons_path: Path = DEFAULT_ONS_FILE,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    write_to_silver: bool | None = None,
) -> dict[str, int]:
    home_office_path = Path(home_office_path)
    ons_path = Path(ons_path)
    for path in (home_office_path, ons_path):
        if not path.is_file():
            raise TransformationError(f"Source workbook does not exist: {path}")
    home_metadata = load_source_metadata(home_office_path, "home-office-asylum")
    ons_metadata = load_source_metadata(ons_path, "ons-population")

    with tempfile.TemporaryDirectory(prefix="uk-immigration-transform-") as work_dir:
        temp_dir = Path(work_dir)
        home_exports = {
            sheet: export_worksheet_to_csv(
                home_office_path,
                sheet,
                2,
                temp_dir / f"{sheet}.csv",
            )
            for sheet in HOME_OFFICE_TABLES
        }
        ons_sheet_names = (
            "MYE1",
            *(sheet for sheet, _ in MYE2_SHEETS),
            "MYE3",
            "MYE4",
            "MYE5",
            "MYE6",
            "MYE0",
        )
        ons_header_rows = {sheet: 7 if sheet == "MYE1" else 8 for sheet in ons_sheet_names}
        ons_exports = {
            sheet: export_worksheet_to_csv(
                ons_path,
                sheet,
                ons_header_rows[sheet],
                temp_dir / f"{normalize_header(sheet)}.csv",
            )
            for sheet in ons_sheet_names
        }

        home_frames = {
            sheet: _spark_csv(spark, export)
            for sheet, export in home_exports.items()
        }
        ons_frames = {
            sheet: _spark_csv(spark, export)
            for sheet, export in ons_exports.items()
        }

        outputs: dict[str, DataFrame] = {}
        for sheet_name, frame in home_frames.items():
            fact_name, transformed, rejected = _transform_home_office(
                frame,
                sheet_name,
                home_exports[sheet_name],
                home_metadata,
            )
            outputs[fact_name] = transformed
            if rejected is not None:
                outputs["rejected_fact_asylum_claims"] = rejected

        outputs["fact_population_summary"] = _transform_mye1(
            ons_frames["MYE1"],
            ons_exports["MYE1"],
            ons_metadata,
        )
        outputs["fact_population_by_age_population_group"] = _transform_mye2(
            ons_frames,
            ons_exports,
            ons_metadata,
        )
        outputs["fact_population_change"] = _transform_mye3(
            ons_frames["MYE3"],
            ons_exports["MYE3"],
            ons_metadata,
        )
        outputs["fact_population_estimates"] = _long_population_series(
            ons_frames["MYE4"],
            ons_exports["MYE4"],
            ons_metadata,
        )
        outputs["fact_population_density"] = _long_density_series(
            ons_frames["MYE5"],
            ons_exports["MYE5"],
            ons_metadata,
        )
        outputs["fact_population_median_age"] = _long_median_age_series(
            ons_frames["MYE6"],
            ons_exports["MYE6"],
            ons_metadata,
        )
        outputs["fact_population_uncertainty"] = _long_uncertainty_series(
            ons_frames["MYE0"],
            ons_exports["MYE0"],
            ons_metadata,
        )
        if write_to_silver is None:
            write_to_silver = bool(os.environ.get("S3_ENDPOINT_URL"))
        counts = _write_outputs(outputs, output_dir, write_to_silver)
        LOGGER.info("Wrote %d warehouse-ready fact datasets", len(counts))
        for name, count in counts.items():
            LOGGER.info("%s: %s rows", name, count)
        return counts


def _build_spark_session(enable_s3: bool) -> SparkSession:
    builder = (
        SparkSession.builder.appName("uk-immigration-transform")
        .master("local[*]")
    )
    if enable_s3:
        try:
            access_key, secret_key = s3_credentials()
        except ObjectStorageError as exc:
            raise TransformationError(str(exc)) from exc
        builder = (
            builder.config(
                "spark.jars.packages",
                "org.apache.hadoop:hadoop-aws:3.5.0",
            )
            .config("spark.hadoop.fs.s3a.endpoint", s3_endpoint_url())
            .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
            .config("spark.hadoop.fs.s3a.access.key", access_key)
            .config("spark.hadoop.fs.s3a.secret.key", secret_key)
            .config("spark.hadoop.fs.s3a.path.style.access", "true")
            .config(
                "spark.hadoop.fs.s3a.impl",
                "org.apache.hadoop.fs.s3a.S3AFileSystem",
            )
            .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        )
    return builder.getOrCreate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transform the selected Home Office and ONS workbooks with PySpark."
    )
    parser.add_argument("--home-office-file", type=Path, default=DEFAULT_HOME_OFFICE_FILE)
    parser.add_argument("--ons-file", type=Path, default=DEFAULT_ONS_FILE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--read-from-bronze",
        action="store_true",
        help="Download source workbooks and metadata from the MinIO bronze bucket.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    spark: SparkSession | None = None
    try:
        if args.read_from_bronze:
            with tempfile.TemporaryDirectory(
                prefix="uk-immigration-bronze-"
            ) as temporary_dir:
                home_office_path, ons_path = download_bronze_workbooks(
                    Path(temporary_dir)
                )
                spark = _build_spark_session(enable_s3=True)
                transform_workbooks(
                    spark,
                    home_office_path=home_office_path,
                    ons_path=ons_path,
                    output_dir=args.output_dir,
                    write_to_silver=True,
                )
        else:
            enable_s3 = bool(os.environ.get("S3_ENDPOINT_URL"))
            spark = _build_spark_session(enable_s3=enable_s3)
            transform_workbooks(
                spark,
                home_office_path=args.home_office_file,
                ons_path=args.ons_file,
                output_dir=args.output_dir,
                write_to_silver=enable_s3,
            )
    except TransformationError as exc:
        LOGGER.error("%s", exc)
        return 1
    finally:
        if spark is not None:
            spark.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
