"""Idempotently load transformed Parquet facts into the PostgreSQL warehouse."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import Json, execute_values
from pyspark.sql import SparkSession


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_DIR = Path.home() / "uk-immigration-processed"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
SCHEMA_FILE = Path(__file__).with_name("schema.sql")

FACT_TABLES = {
    "fact_asylum_claims": (
        "immigration.fact_asylum_claims",
        (
            "period_key",
            "nationality_key",
            "asylum_age_key",
            "sex_key",
            "applicant_type_key",
            "uasc_status_key",
            "claim_location_key",
            "source_release_key",
            "claims",
        ),
        (
            "period_key",
            "nationality_key",
            "asylum_age_key",
            "sex_key",
            "applicant_type_key",
            "uasc_status_key",
            "claim_location_key",
            "source_release_key",
        ),
        ("claims",),
    ),
    "fact_asylum_prior_route": (
        "immigration.fact_asylum_prior_route",
        (
            "period_key",
            "nationality_key",
            "prior_route_key",
            "source_release_key",
            "claims",
        ),
        ("period_key", "nationality_key", "prior_route_key", "source_release_key"),
        ("claims",),
    ),
    "fact_asylum_decisions": (
        "immigration.fact_asylum_decisions",
        (
            "period_key",
            "nationality_key",
            "case_outcome_key",
            "asylum_age_key",
            "sex_key",
            "applicant_type_key",
            "uasc_status_key",
            "source_release_key",
            "decisions",
        ),
        (
            "period_key",
            "nationality_key",
            "case_outcome_key",
            "asylum_age_key",
            "sex_key",
            "applicant_type_key",
            "uasc_status_key",
            "source_release_key",
        ),
        ("decisions",),
    ),
    "fact_population_summary": (
        "immigration.fact_population_summary",
        (
            "period_key",
            "geography_key",
            "population_group_key",
            "source_release_key",
            "population",
        ),
        ("period_key", "geography_key", "population_group_key", "source_release_key"),
        ("population",),
    ),
    "fact_population_by_age_population_group": (
        "immigration.fact_population_by_age_population_group",
        (
            "period_key",
            "geography_key",
            "ons_age_key",
            "population_group_key",
            "source_release_key",
            "population",
        ),
        (
            "period_key",
            "geography_key",
            "ons_age_key",
            "population_group_key",
            "source_release_key",
        ),
        ("population",),
    ),
    "fact_population_change": (
        "immigration.fact_population_change",
        (
            "period_key",
            "geography_key",
            "source_release_key",
            "estimated_population_mid_2024",
            "births",
            "deaths",
            "births_minus_deaths",
            "internal_migration_inflow",
            "internal_migration_inflow_status",
            "internal_migration_outflow",
            "internal_migration_outflow_status",
            "internal_migration_net",
            "international_migration_inflow",
            "international_migration_outflow",
            "international_migration_net",
            "other_changes",
            "estimated_population_mid_2025",
        ),
        ("period_key", "geography_key", "source_release_key"),
        (
            "estimated_population_mid_2024",
            "births",
            "deaths",
            "births_minus_deaths",
            "internal_migration_inflow",
            "internal_migration_inflow_status",
            "internal_migration_outflow",
            "internal_migration_outflow_status",
            "internal_migration_net",
            "international_migration_inflow",
            "international_migration_outflow",
            "international_migration_net",
            "other_changes",
            "estimated_population_mid_2025",
        ),
    ),
    "fact_population_estimates": (
        "immigration.fact_population_estimates",
        (
            "period_key",
            "geography_key",
            "source_release_key",
            "population_estimate",
        ),
        ("period_key", "geography_key", "source_release_key"),
        ("population_estimate",),
    ),
    "fact_population_density": (
        "immigration.fact_population_density",
        (
            "period_key",
            "geography_key",
            "source_release_key",
            "area_sq_km",
            "population_estimate",
            "people_per_sq_km",
        ),
        ("period_key", "geography_key", "source_release_key"),
        ("area_sq_km", "population_estimate", "people_per_sq_km"),
    ),
    "fact_population_median_age": (
        "immigration.fact_population_median_age",
        ("period_key", "geography_key", "source_release_key", "median_age"),
        ("period_key", "geography_key", "source_release_key"),
        ("median_age",),
    ),
    "fact_population_uncertainty": (
        "immigration.fact_population_uncertainty",
        (
            "period_key",
            "geography_key",
            "source_release_key",
            "population_estimate",
            "confidence_interval_lower",
            "confidence_interval_upper",
        ),
        ("period_key", "geography_key", "source_release_key"),
        (
            "population_estimate",
            "confidence_interval_lower",
            "confidence_interval_upper",
        ),
    ),
}

REQUIRED_DATASETS = frozenset(
    (*FACT_TABLES.keys(), "rejected_fact_asylum_claims")
)

REJECTION_UPSERT_SQL = """
    INSERT INTO immigration.etl_rejected_records (
        rejection_hash, source_release_key, rejection_reason, record_data
    )
    VALUES %s
    ON CONFLICT (rejection_hash) DO UPDATE SET
        source_release_key = EXCLUDED.source_release_key,
        rejection_reason = EXCLUDED.rejection_reason,
        record_data = EXCLUDED.record_data
"""

REJECTION_MIGRATION_SQL = """
    INSERT INTO immigration.etl_rejected_records (
        rejection_hash, source_release_key, rejection_reason,
        record_data, recorded_at_utc
    )
    VALUES %s
    ON CONFLICT (rejection_hash) DO UPDATE SET
        source_release_key = EXCLUDED.source_release_key,
        rejection_reason = EXCLUDED.rejection_reason,
        record_data = EXCLUDED.record_data,
        recorded_at_utc = EXCLUDED.recorded_at_utc
"""


class LoadError(Exception):
    """Raised when the warehouse load cannot safely complete."""


def read_env_file(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE entries without logging or exporting secret values."""
    path = Path(path)
    if not path.is_file():
        raise LoadError(f"Environment file does not exist: {path}")
    values = {}
    try:
        for line_number, raw_line in enumerate(
            path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise LoadError(
                    f"Malformed environment entry at {path}:{line_number}"
                )
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            values[key.strip()] = value
    except OSError as exc:
        raise LoadError(f"Could not read environment file {path}: {exc}") from exc
    return values


def database_config(env_file: Path | None) -> dict[str, Any]:
    file_values = read_env_file(env_file) if env_file is not None else {}

    def setting(key: str, default: str | None = None) -> str | None:
        return os.environ.get(key) or file_values.get(key) or default

    config = {
        "host": setting("WAREHOUSE_DB_HOST", "127.0.0.1"),
        "port": setting("WAREHOUSE_DB_PORT", "5433"),
        "dbname": setting("WAREHOUSE_DB_NAME", "immigration_warehouse"),
        "user": setting("WAREHOUSE_DB_USER", "warehouse"),
        "password": setting("WAREHOUSE_DB_PASSWORD"),
        "connect_timeout": 10,
        "application_name": "uk-immigration-etl-loader",
    }
    if not config["password"] or config["password"].startswith("replace-with-"):
        raise LoadError(
            "Set WAREHOUSE_DB_PASSWORD in the ignored .env file or environment."
        )
    try:
        config["port"] = int(config["port"])
    except (TypeError, ValueError) as exc:
        raise LoadError("WAREHOUSE_DB_PORT must be an integer.") from exc
    return config


def _insert_returning_key(
    cursor: Any,
    cache: dict[tuple[Any, ...], int],
    natural_key: tuple[Any, ...],
    sql: str,
    values: tuple[Any, ...],
) -> int:
    if natural_key not in cache:
        cursor.execute(sql, values)
        row = cursor.fetchone()
        if row is None:
            raise LoadError("Dimension upsert did not return a surrogate key.")
        cache[natural_key] = row[0]
    return cache[natural_key]


class Dimensions:
    """Create or retrieve dimension keys while caching repeated natural keys."""

    def __init__(self, cursor: Any):
        self.cursor = cursor
        self.cache: dict[str, dict[tuple[Any, ...], int]] = {}

    def _get(
        self,
        name: str,
        natural_key: tuple[Any, ...],
        sql: str,
        values: tuple[Any, ...],
    ) -> int:
        cache = self.cache.setdefault(name, {})
        return _insert_returning_key(
            self.cursor,
            cache,
            natural_key,
            sql,
            values,
        )

    def period(
        self,
        period_type: str,
        label: str,
        start_year: int,
        end_year: int,
        quarter_number: int | None = None,
    ) -> int:
        return self._get(
            "period",
            (period_type, label),
            """
            INSERT INTO immigration.dim_period
                (period_type, period_label, start_year, end_year, quarter_number)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (period_type, period_label) DO UPDATE SET
                start_year = EXCLUDED.start_year,
                end_year = EXCLUDED.end_year,
                quarter_number = EXCLUDED.quarter_number
            RETURNING period_key
            """,
            (period_type, label, start_year, end_year, quarter_number),
        )

    def source_release(self, row: dict[str, Any]) -> int:
        key = (
            row["source_dataset_id"],
            row["source_file"],
            row["source_sheet"],
            row["source_release"],
        )
        return self._get(
            "source_release",
            key,
            """
            INSERT INTO immigration.dim_source_release (
                source_dataset_id, publisher, source_file, source_sheet,
                source_release, source_url, source_page_url,
                retrieved_at_utc, source_sha256
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (
                source_dataset_id, source_file, source_sheet, source_release
            ) DO UPDATE SET
                publisher = EXCLUDED.publisher,
                source_url = EXCLUDED.source_url,
                source_page_url = EXCLUDED.source_page_url,
                retrieved_at_utc = EXCLUDED.retrieved_at_utc,
                source_sha256 = EXCLUDED.source_sha256
            RETURNING source_release_key
            """,
            (
                row["source_dataset_id"],
                row["source_publisher"],
                row["source_file"],
                row["source_sheet"],
                row["source_release"],
                row["source_url"],
                row["source_page_url"],
                row["source_retrieved_at_utc"],
                row["source_sha256"],
            ),
        )

    def nationality(self, label: str, region: str) -> int:
        return self._get(
            "nationality",
            (label, region),
            """
            INSERT INTO immigration.dim_nationality
                (nationality_label, region_label)
            VALUES (%s, %s)
            ON CONFLICT (nationality_label, region_label) DO UPDATE SET
                nationality_label = EXCLUDED.nationality_label
            RETURNING nationality_key
            """,
            (label, region),
        )

    def label(self, dimension: str, label: str) -> int:
        definitions = {
            "asylum_age": (
                "immigration.dim_asylum_age",
                "age_label",
                "asylum_age_key",
            ),
            "sex": ("immigration.dim_sex", "sex_label", "sex_key"),
            "applicant_type": (
                "immigration.dim_applicant_type",
                "applicant_type_label",
                "applicant_type_key",
            ),
            "uasc_status": (
                "immigration.dim_uasc_status",
                "uasc_label",
                "uasc_status_key",
            ),
            "claim_location": (
                "immigration.dim_claim_location",
                "claim_location_label",
                "claim_location_key",
            ),
            "population_group": (
                "immigration.dim_population_group",
                "population_group_label",
                "population_group_key",
            ),
        }
        try:
            table, label_column, key_column = definitions[dimension]
        except KeyError as exc:
            raise LoadError(f"Unsupported label dimension: {dimension}") from exc
        return self._get(
            dimension,
            (label,),
            f"""
            INSERT INTO {table} ({label_column})
            VALUES (%s)
            ON CONFLICT ({label_column}) DO UPDATE SET
                {label_column} = EXCLUDED.{label_column}
            RETURNING {key_column}
            """,
            (label,),
        )

    def prior_route(self, group: str, route: str, subgroup: str) -> int:
        key = (group, route, subgroup)
        return self._get(
            "prior_route",
            key,
            """
            INSERT INTO immigration.dim_prior_route (
                route_group_label, route_label, route_subgroup_label
            )
            VALUES (%s, %s, %s)
            ON CONFLICT (
                route_group_label, route_label, route_subgroup_label
            ) DO UPDATE SET route_group_label = EXCLUDED.route_group_label
            RETURNING prior_route_key
            """,
            key,
        )

    def case_outcome(self, group: str, outcome: str) -> int:
        key = (group, outcome)
        return self._get(
            "case_outcome",
            key,
            """
            INSERT INTO immigration.dim_case_outcome (
                outcome_group_label, outcome_label
            )
            VALUES (%s, %s)
            ON CONFLICT (outcome_group_label, outcome_label) DO UPDATE SET
                outcome_group_label = EXCLUDED.outcome_group_label
            RETURNING case_outcome_key
            """,
            key,
        )

    def geography(self, code: str, name: str, geography_type: str) -> int:
        key = (code, geography_type)
        return self._get(
            "geography",
            key,
            """
            INSERT INTO immigration.dim_ons_geography (
                geography_code, geography_name, geography_type
            )
            VALUES (%s, %s, %s)
            ON CONFLICT (geography_code, geography_type) DO UPDATE SET
                geography_name = EXCLUDED.geography_name
            RETURNING geography_key
            """,
            (code, name, geography_type),
        )

    def ons_age(self, label: str) -> int:
        key = ("single_year_or_total", label)
        return self._get(
            "ons_age",
            key,
            """
            INSERT INTO immigration.dim_ons_age (age_scheme, age_label)
            VALUES (%s, %s)
            ON CONFLICT (age_scheme, age_label) DO UPDATE SET
                age_label = EXCLUDED.age_label
            RETURNING ons_age_key
            """,
            key,
        )


def _period_for_snapshot(
    dimensions: Dimensions,
    label: str,
    period_type: str = "ons_midyear_snapshot",
) -> int:
    match = re.fullmatch(r"Mid-(20\d{2})", label)
    if not match:
        raise LoadError(f"Unrecognised ONS snapshot period: {label!r}")
    year = int(match.group(1))
    return dimensions.period(period_type, label, year, year)


def _period_for_asylum(dimensions: Dimensions, row: dict[str, Any]) -> int:
    return dimensions.period(
        "home_office_quarter",
        row["period_label"],
        int(row["year"]),
        int(row["year"]),
        int(row["quarter"]),
    )


def _period_for_interval(dimensions: Dimensions, row: dict[str, Any]) -> int:
    return dimensions.period(
        "ons_midyear_interval",
        row["period_label"],
        int(row["period_start_year"]),
        int(row["period_end_year"]),
    )


def _geography_key(dimensions: Dimensions, row: dict[str, Any]) -> int:
    return dimensions.geography(
        row["geography_code"],
        row["geography_name"],
        row["geography_type"],
    )


def _source_release_key(dimensions: Dimensions, row: dict[str, Any]) -> int:
    return dimensions.source_release(row)


def _fact_values(
    dataset: str,
    row: dict[str, Any],
    dimensions: Dimensions,
) -> tuple[Any, ...]:
    source_release_key = _source_release_key(dimensions, row)

    if dataset == "fact_asylum_claims":
        return (
            _period_for_asylum(dimensions, row),
            dimensions.nationality(row["nationality"], row["region"]),
            dimensions.label("asylum_age", row["age"]),
            dimensions.label("sex", row["sex"]),
            dimensions.label("applicant_type", row["applicant_type"]),
            dimensions.label("uasc_status", row["uasc"]),
            dimensions.label("claim_location", row["location_of_claim"]),
            source_release_key,
            row["claims"],
        )
    if dataset == "fact_asylum_prior_route":
        return (
            _period_for_asylum(dimensions, row),
            dimensions.nationality(row["nationality"], row["region"]),
            dimensions.prior_route(
                row["route_prior_to_claim_group"],
                row["route_prior_to_claim"],
                row["route_prior_to_claim_subgroup"],
            ),
            source_release_key,
            row["claims"],
        )
    if dataset == "fact_asylum_decisions":
        return (
            _period_for_asylum(dimensions, row),
            dimensions.nationality(row["nationality"], row["region"]),
            dimensions.case_outcome(
                row["case_outcome_group"],
                row["case_outcome"],
            ),
            dimensions.label("asylum_age", row["age"]),
            dimensions.label("sex", row["sex"]),
            dimensions.label("applicant_type", row["applicant_type"]),
            dimensions.label("uasc_status", row["uasc"]),
            source_release_key,
            row["decisions"],
        )
    if dataset == "fact_population_summary":
        return (
            _period_for_snapshot(dimensions, row["reference_period"]),
            _geography_key(dimensions, row),
            dimensions.label("population_group", row["population_group"]),
            source_release_key,
            row["population"],
        )
    if dataset == "fact_population_by_age_population_group":
        return (
            _period_for_snapshot(dimensions, row["reference_period"]),
            _geography_key(dimensions, row),
            dimensions.ons_age(row["age"]),
            dimensions.label("population_group", row["population_group"]),
            source_release_key,
            row["population"],
        )
    if dataset == "fact_population_change":
        return (
            _period_for_interval(dimensions, row),
            _geography_key(dimensions, row),
            source_release_key,
            row["estimated_population_mid_2024"],
            row["births"],
            row["deaths"],
            row["births_minus_deaths"],
            row["internal_migration_inflow"],
            row["internal_migration_inflow_status"],
            row["internal_migration_outflow"],
            row["internal_migration_outflow_status"],
            row["internal_migration_net"],
            row["international_migration_inflow"],
            row["international_migration_outflow"],
            row["international_migration_net"],
            row["other_changes"],
            row["estimated_population_mid_2025"],
        )
    if dataset == "fact_population_estimates":
        return (
            _period_for_snapshot(dimensions, row["period_label"]),
            _geography_key(dimensions, row),
            source_release_key,
            row["population_estimate"],
        )
    if dataset == "fact_population_density":
        return (
            _period_for_snapshot(dimensions, row["period_label"]),
            _geography_key(dimensions, row),
            source_release_key,
            row["area_sq_km"],
            row["population_estimate"],
            row["people_per_sq_km"],
        )
    if dataset == "fact_population_median_age":
        return (
            _period_for_snapshot(dimensions, row["period_label"]),
            _geography_key(dimensions, row),
            source_release_key,
            row["median_age"],
        )
    if dataset == "fact_population_uncertainty":
        return (
            _period_for_snapshot(dimensions, row["period_label"]),
            _geography_key(dimensions, row),
            source_release_key,
            row["population_estimate"],
            row["confidence_interval_lower"],
            row["confidence_interval_upper"],
        )
    raise LoadError(f"Unsupported transformed dataset: {dataset}")


def _fact_insert_sql(dataset: str) -> tuple[str, tuple[str, ...]]:
    try:
        table, columns, conflict_columns, measure_columns = FACT_TABLES[dataset]
    except KeyError as exc:
        raise LoadError(f"Unsupported fact dataset: {dataset}") from exc
    column_sql = ", ".join(columns)
    conflict_sql = ", ".join(conflict_columns)
    updates = ", ".join(
        f"{column} = EXCLUDED.{column}" for column in measure_columns
    )
    sql = (
        f"INSERT INTO {table} ({column_sql}) VALUES %s "
        f"ON CONFLICT ({conflict_sql}) DO UPDATE SET {updates}"
    )
    return sql, columns


def _load_fact(
    cursor: Any,
    dataset: str,
    frame: Any,
    dimensions: Dimensions,
    batch_size: int,
) -> int:
    sql, _ = _fact_insert_sql(dataset)
    batch: list[tuple[Any, ...]] = []
    loaded_count = 0

    def flush() -> None:
        nonlocal loaded_count
        if batch:
            execute_values(cursor, sql, batch, page_size=batch_size)
            loaded_count += len(batch)
            batch.clear()

    for spark_row in frame.toLocalIterator():
        batch.append(_fact_values(dataset, spark_row.asDict(recursive=True), dimensions))
        if len(batch) >= batch_size:
            flush()
    flush()
    return loaded_count


def _rejection_hash(row: dict[str, Any]) -> str:
    hash_record = {
        key: value
        for key, value in row.items()
        if key != "source_retrieved_at_utc"
    }
    canonical_record = json.dumps(
        hash_record,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical_record.encode("utf-8")).hexdigest()


def _migrate_existing_rejections(cursor: Any, batch_size: int) -> None:
    cursor.execute(
        """
        SELECT rejection_hash, source_release_key, rejection_reason,
               record_data, recorded_at_utc
        FROM immigration.etl_rejected_records
        """
    )
    existing_rows = cursor.fetchall()
    grouped: dict[
        str,
        tuple[int, str, dict[str, Any], Any, str],
    ] = {}
    migration_required = False

    for old_hash, source_release_key, reason, record, recorded_at in existing_rows:
        if not isinstance(record, dict):
            raise LoadError("Stored rejected record is not a JSON object.")
        stable_hash = _rejection_hash(record)
        retrieved_at = str(record.get("source_retrieved_at_utc", ""))
        existing = grouped.get(stable_hash)
        if old_hash != stable_hash or existing is not None:
            migration_required = True
        if existing is None:
            grouped[stable_hash] = (
                source_release_key,
                reason,
                record,
                recorded_at,
                retrieved_at,
            )
            continue

        old_source_key, old_reason, old_record, old_recorded_at, old_retrieved_at = (
            existing
        )
        if old_source_key != source_release_key or old_reason != reason:
            raise LoadError("Rejected-record hash maps to conflicting source data.")
        if retrieved_at > old_retrieved_at:
            record_to_keep = record
            retrieved_at_to_keep = retrieved_at
        else:
            record_to_keep = old_record
            retrieved_at_to_keep = old_retrieved_at
        grouped[stable_hash] = (
            source_release_key,
            reason,
            record_to_keep,
            min(recorded_at, old_recorded_at),
            retrieved_at_to_keep,
        )

    if not migration_required:
        return

    cursor.execute("DELETE FROM immigration.etl_rejected_records")
    rows = [
        (stable_hash, source_key, reason, Json(record), recorded_at)
        for stable_hash, (source_key, reason, record, recorded_at, _) in grouped.items()
    ]
    for start in range(0, len(rows), batch_size):
        execute_values(
            cursor,
            REJECTION_MIGRATION_SQL,
            rows[start : start + batch_size],
            page_size=batch_size,
        )
    LOGGER.info(
        "Normalised %s stored rejected-record entries to stable hashes",
        len(existing_rows),
    )


def _load_rejections(
    cursor: Any,
    frame: Any,
    dimensions: Dimensions,
    batch_size: int,
) -> int:
    _migrate_existing_rejections(cursor, batch_size)
    batch: list[tuple[Any, ...]] = []
    loaded_count = 0
    seen_hashes: set[str] = set()

    def flush() -> None:
        nonlocal loaded_count
        if batch:
            execute_values(
                cursor,
                REJECTION_UPSERT_SQL,
                batch,
                page_size=batch_size,
            )
            loaded_count += len(batch)
            batch.clear()

    for spark_row in frame.toLocalIterator():
        row = spark_row.asDict(recursive=True)
        digest = _rejection_hash(row)
        if digest in seen_hashes:
            continue
        seen_hashes.add(digest)
        batch.append(
            (
                digest,
                _source_release_key(dimensions, row),
                row["rejection_reason"],
                Json(row),
            )
        )
        if len(batch) >= batch_size:
            flush()
    flush()
    return loaded_count


def _validate_input_dir(input_dir: Path) -> None:
    missing = [
        dataset
        for dataset in sorted(REQUIRED_DATASETS)
        if not (input_dir / dataset).is_dir()
    ]
    if missing:
        raise LoadError(
            f"Missing transformed Parquet dataset(s) in {input_dir}: "
            + ", ".join(missing)
        )


def load_warehouse(
    spark: SparkSession,
    input_dir: Path = DEFAULT_INPUT_DIR,
    env_file: Path | None = DEFAULT_ENV_FILE,
    batch_size: int = 1000,
) -> dict[str, int]:
    input_dir = Path(input_dir).expanduser().resolve()
    if batch_size < 1:
        raise LoadError("Batch size must be at least 1.")
    _validate_input_dir(input_dir)
    config = database_config(env_file)

    try:
        schema_sql = SCHEMA_FILE.read_text(encoding="utf-8")
    except OSError as exc:
        raise LoadError(f"Could not read warehouse schema {SCHEMA_FILE}: {exc}") from exc

    frames = {
        dataset: spark.read.parquet(str(input_dir / dataset))
        for dataset in REQUIRED_DATASETS
    }
    counts: dict[str, int] = {}

    connection = None
    try:
        connection = psycopg2.connect(**config)
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(schema_sql)
                dimensions = Dimensions(cursor)
                for dataset in FACT_TABLES:
                    counts[dataset] = _load_fact(
                        cursor,
                        dataset,
                        frames[dataset],
                        dimensions,
                        batch_size,
                    )
                    LOGGER.info("%s: processed %s rows", dataset, counts[dataset])
                counts["rejected_fact_asylum_claims"] = _load_rejections(
                    cursor,
                    frames["rejected_fact_asylum_claims"],
                    dimensions,
                    batch_size,
                )
                LOGGER.info(
                    "rejected_fact_asylum_claims: processed %s rows",
                    counts["rejected_fact_asylum_claims"],
                )
    except psycopg2.Error as exc:
        raise LoadError(
            "PostgreSQL warehouse load failed; the transaction was rolled back. "
            f"Database reported: {exc}"
        ) from exc
    finally:
        if connection is not None:
            connection.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Load transformed Parquet datasets into the PostgreSQL warehouse."
    )
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument(
        "--no-env-file",
        action="store_true",
        help="Read database settings only from environment variables.",
    )
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        _validate_input_dir(args.input_dir.expanduser().resolve())
        env_file = None if args.no_env_file else args.env_file
        config = database_config(env_file)
    except LoadError as exc:
        LOGGER.error("%s", exc)
        return 1

    spark = (
        SparkSession.builder.appName("uk-immigration-warehouse-load")
        .master("local[*]")
        .getOrCreate()
    )
    try:
        load_warehouse(
            spark,
            input_dir=args.input_dir,
            env_file=env_file,
            batch_size=args.batch_size,
        )
    except (LoadError, psycopg2.Error) as exc:
        LOGGER.error("%s", exc)
        return 1
    finally:
        spark.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
