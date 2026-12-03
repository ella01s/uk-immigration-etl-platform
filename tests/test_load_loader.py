import pytest

from src.load import loader


def test_env_reader_ignores_comments_and_unquotes_values(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nWAREHOUSE_DB_PASSWORD='local-password'\nWAREHOUSE_DB_PORT=5433\n",
        encoding="utf-8",
    )

    assert loader.read_env_file(env_file) == {
        "WAREHOUSE_DB_PASSWORD": "local-password",
        "WAREHOUSE_DB_PORT": "5433",
    }


def test_database_config_prefers_environment_without_exposing_password(
    tmp_path,
    monkeypatch,
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "WAREHOUSE_DB_PASSWORD=file-password\nWAREHOUSE_DB_PORT=5433\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WAREHOUSE_DB_PASSWORD", "environment-password")
    monkeypatch.setenv("WAREHOUSE_DB_HOST", "127.0.0.1")

    config = loader.database_config(env_file)

    assert config["password"] == "environment-password"
    assert config["host"] == "127.0.0.1"
    assert config["port"] == 5433
    assert config["dbname"] == "immigration_warehouse"
    assert "password" not in repr(
        {key: value for key, value in config.items() if key != "password"}
    )


def test_database_config_rejects_placeholder_password(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "WAREHOUSE_DB_PASSWORD=replace-with-a-url-safe-random-password\n",
        encoding="utf-8",
    )

    with pytest.raises(loader.LoadError, match="Set WAREHOUSE_DB_PASSWORD"):
        loader.database_config(env_file)


def test_database_config_can_read_only_from_environment(monkeypatch):
    monkeypatch.setenv("WAREHOUSE_DB_PASSWORD", "environment-password")
    monkeypatch.setenv("WAREHOUSE_DB_HOST", "warehouse-db")

    config = loader.database_config(None)

    assert config["password"] == "environment-password"
    assert config["host"] == "warehouse-db"
    assert config["port"] == 5433


def test_source_release_requires_and_maps_source_urls():
    row = {
        "source_dataset_id": "ons-population",
        "source_publisher": "Office for National Statistics",
        "source_file": "mye25tablesuk.xlsx",
        "source_sheet": "MYE2",
        "source_release": "Mid-2025 edition",
        "source_url": "https://example.test/workbook.xlsx",
        "source_page_url": "https://example.test/dataset",
        "source_retrieved_at_utc": "2026-12-03T00:00:00Z",
        "source_sha256": "a" * 64,
    }

    class Cursor:
        def execute(self, sql, values):
            self.values = values

        def fetchone(self):
            return (17,)

    dimensions = loader.Dimensions(Cursor())

    assert dimensions.source_release(row) == 17
    assert dimensions.cursor.values[5:7] == (
        "https://example.test/workbook.xlsx",
        "https://example.test/dataset",
    )


def test_fact_inserts_have_grain_conflict_target_and_measure_updates():
    for dataset, (table, columns, conflict_columns, measure_columns) in (
        loader.FACT_TABLES.items()
    ):
        sql, actual_columns = loader._fact_insert_sql(dataset)

        assert table in sql
        assert actual_columns == columns
        assert "ON CONFLICT" in sql
        assert ", ".join(conflict_columns) in sql
        for measure in measure_columns:
            assert f"{measure} = EXCLUDED.{measure}" in sql


def test_rejected_record_load_deduplicates_identical_rows_within_batch(monkeypatch):
    row = {
        "rejection_reason": "duplicate grain",
        "source_dataset_id": "home-office-asylum",
        "source_file": "asylum.xlsx",
        "source_sheet": "Data_Asy_D01",
        "source_retrieved_at_utc": "2026-12-03T18:00:00Z",
        "source_sha256": "a" * 64,
        "record": {"year": 2025, "claims": 10},
    }

    class SparkRow:
        def __init__(self, value):
            self.value = value

        def asDict(self, recursive):
            return self.value

    class Frame:
        def toLocalIterator(self):
            refreshed_row = {
                **row,
                "source_retrieved_at_utc": "2026-12-03T19:00:00Z",
            }
            return iter([SparkRow(row), SparkRow(refreshed_row)])

    class SourceRelease:
        def source_release(self, _row):
            return 17

    class Cursor:
        def execute(self, _sql):
            pass

        def fetchall(self):
            return []

    inserted = []
    monkeypatch.setattr(
        loader,
        "execute_values",
        lambda _cursor, _sql, values, page_size: inserted.extend(values),
    )

    count = loader._load_rejections(
        cursor=Cursor(),
        frame=Frame(),
        dimensions=SourceRelease(),
        batch_size=10,
    )

    assert count == 1
    assert len(inserted) == 1


def test_existing_rejections_migrate_to_timestamp_independent_hashes(monkeypatch):
    earlier = {
        "rejection_reason": "duplicate grain",
        "source_dataset_id": "home-office-asylum",
        "source_retrieved_at_utc": "2026-12-03T18:00:00Z",
        "source_sha256": "a" * 64,
        "record": {"year": 2025, "claims": 10},
    }
    latest = {
        **earlier,
        "source_retrieved_at_utc": "2026-12-03T19:00:00Z",
    }

    class Cursor:
        def __init__(self):
            self.statements = []

        def execute(self, sql):
            self.statements.append(sql)

        def fetchall(self):
            return [
                ("1" * 64, 17, "duplicate grain", earlier, "2026-12-03T18:01:00Z"),
                ("2" * 64, 17, "duplicate grain", latest, "2026-12-03T19:01:00Z"),
            ]

    migrated = []
    monkeypatch.setattr(
        loader,
        "execute_values",
        lambda _cursor, _sql, values, page_size: migrated.extend(values),
    )
    cursor = Cursor()

    loader._migrate_existing_rejections(cursor, batch_size=10)

    assert any("DELETE FROM immigration.etl_rejected_records" in sql for sql in cursor.statements)
    assert len(migrated) == 1
    assert migrated[0][0] == loader._rejection_hash(latest)
    assert migrated[0][3].adapted["source_retrieved_at_utc"] == latest[
        "source_retrieved_at_utc"
    ]
    assert migrated[0][4] == "2026-12-03T18:01:00Z"


def test_input_validation_lists_missing_transformed_datasets(tmp_path):
    (tmp_path / "fact_asylum_claims").mkdir()

    with pytest.raises(loader.LoadError, match="Missing transformed Parquet dataset"):
        loader._validate_input_dir(tmp_path)


def test_schema_declares_unique_fact_grains_and_rejection_audit():
    schema = loader.SCHEMA_FILE.read_text(encoding="utf-8")

    for dataset in loader.FACT_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS immigration.{dataset}" in schema
        assert "UNIQUE (" in schema
    assert "CREATE TABLE IF NOT EXISTS immigration.dim_source_release" in schema
    assert "CREATE TABLE IF NOT EXISTS immigration.etl_rejected_records" in schema
