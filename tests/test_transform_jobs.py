import csv
import hashlib
import json
import os
import shutil
from pathlib import Path

import openpyxl
import pytest

from src.transform import jobs


def test_download_bronze_workbooks_retrieves_files_and_provenance(tmp_path, monkeypatch):
    downloaded = []

    class FakeS3Client:
        def download_file(self, bucket, object_name, local_path):
            downloaded.append((bucket, object_name))
            Path(local_path).write_bytes(object_name.encode())

    monkeypatch.setattr(jobs, "create_s3_client", lambda: FakeS3Client())

    home_office_path, ons_path = jobs.download_bronze_workbooks(tmp_path)

    assert downloaded == [
        ("bronze", "home_office/asylum-claims-datasets-sep-2026.xlsx"),
        (
            "bronze",
            "home_office/asylum-claims-datasets-sep-2026.xlsx.metadata.json",
        ),
        ("bronze", "ons/mye25tablesuk.xlsx"),
        ("bronze", "ons/mye25tablesuk.xlsx.metadata.json"),
    ]
    assert home_office_path.read_bytes() == (
        b"home_office/asylum-claims-datasets-sep-2026.xlsx"
    )
    assert ons_path.read_bytes() == b"ons/mye25tablesuk.xlsx"


def test_normalize_header_standardises_source_labels():
    assert jobs.normalize_header("Location of claim") == "location_of_claim"
    assert (
        jobs.normalize_header("Mid-2025  95% research-based confidence interval - lower bound ")
        == "mid_2025_95_research_based_confidence_interval_lower_bound"
    )


def test_export_worksheet_streams_data_rows_and_skips_blank_rows(tmp_path):
    workbook_path = tmp_path / "source.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "Data"
    worksheet.append(["Title"])
    worksheet.append(["Year", "Quarter", "Claims"])
    worksheet.append([2026, "2026 Q3", 42])
    worksheet.append([None, None, None])
    worksheet.append([2026, "2026 Q4", 55])
    workbook.save(workbook_path)

    export = jobs.export_worksheet_to_csv(
        workbook_path,
        "Data",
        header_row=2,
        output_path=tmp_path / "export.csv",
    )

    assert export.headers == ("Year", "Quarter", "Claims")
    with export.path.open(encoding="utf-8", newline="") as source:
        assert list(csv.reader(source)) == [
            ["2026", "2026 Q3", "42"],
            ["2026", "2026 Q4", "55"],
        ]


def test_source_metadata_rejects_workbook_hash_mismatch(tmp_path):
    workbook_path = tmp_path / "source.xlsx"
    workbook_path.write_bytes(b"workbook bytes")
    metadata = {
        "dataset_id": "home-office-asylum",
        "filename": workbook_path.name,
        "publisher": "Home Office",
        "source_release": "Year ending September 2026",
        "retrieved_at_utc": "2026-12-03T00:00:00Z",
        "sha256": hashlib.sha256(b"different bytes").hexdigest(),
    }
    workbook_path.with_name(f"{workbook_path.name}.metadata.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    with pytest.raises(jobs.TransformationError, match="checksum"):
        jobs.load_source_metadata(workbook_path, "home-office-asylum")


JAVA_AVAILABLE = bool(
    shutil.which("java")
    or (
        os.environ.get("JAVA_HOME")
        and (Path(os.environ["JAVA_HOME"]) / "bin" / "java.exe").is_file()
    )
)


@pytest.mark.skipif(not JAVA_AVAILABLE, reason="PySpark integration test requires Java")
def test_home_office_transform_standardises_period_and_preserves_categories():
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[1]")
        .appName("transform-test")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    try:
        frame = spark.sql(
            """
            SELECT '2026' AS _c0, '2026 Q3' AS _c1,
                   ' Total (pre-2020) ' AS _c2, 'Asia Central' AS _c3,
                   '18 to 29' AS _c4, 'Female' AS _c5,
                   'Main Applicant' AS _c6, 'Non-UASC' AS _c7,
                   'In Country' AS _c8, '42' AS _c9
            """
        )
        export = jobs.SheetExport(
            Path("source.csv"),
            (
                "Year",
                "Quarter",
                "Nationality",
                "Region",
                "Age",
                "Sex",
                "Applicant type",
                "UASC",
                "Location of claim",
                "Claims",
            ),
        )
        metadata = {
            "dataset_id": "home-office-asylum",
            "publisher": "Home Office",
            "filename": "asylum-claims-datasets-sep-2026.xlsx",
            "source_release": "Year ending September 2026",
            "source_url": "https://example.test/workbook.xlsx",
            "source_page_url": "https://example.test/source",
            "retrieved_at_utc": "2026-12-03T00:00:00Z",
            "sha256": "test-hash",
        }

        fact_name, transformed, rejected = jobs._transform_home_office(
            frame,
            "Data_Asy_D01",
            export,
            metadata,
        )
        row = transformed.first()

        assert fact_name == "fact_asylum_claims"
        assert transformed.columns == [
            "year",
            "quarter",
            "nationality",
            "region",
            "age",
            "sex",
            "applicant_type",
            "uasc",
            "location_of_claim",
            "claims",
            "period_label",
            "source_dataset_id",
            "source_publisher",
            "source_file",
            "source_sheet",
            "source_release",
            "source_url",
            "source_page_url",
            "source_retrieved_at_utc",
            "source_sha256",
        ]
        assert {
            field.name: field.dataType.simpleString()
            for field in transformed.schema.fields
        } == {
            "year": "int",
            "quarter": "int",
            "nationality": "string",
            "region": "string",
            "age": "string",
            "sex": "string",
            "applicant_type": "string",
            "uasc": "string",
            "location_of_claim": "string",
            "claims": "bigint",
            "period_label": "string",
            "source_dataset_id": "string",
            "source_publisher": "string",
            "source_file": "string",
            "source_sheet": "string",
            "source_release": "string",
            "source_url": "string",
            "source_page_url": "string",
            "source_retrieved_at_utc": "string",
            "source_sha256": "string",
        }
        assert row.year == 2026
        assert row.quarter == 3
        assert row.period_label == "2026 Q3"
        assert row.nationality == "Total (pre-2020)"
        assert row.claims == 42
        assert rejected is not None
        assert rejected.count() == 0
    finally:
        spark.stop()


@pytest.mark.skipif(not JAVA_AVAILABLE, reason="PySpark integration test requires Java")
def test_home_office_duplicate_grain_rows_are_quarantined_not_summed():
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[1]")
        .appName("transform-duplicate-test")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    try:
        frame = spark.sql(
            """
            SELECT '2008' AS _c0, '2008 Q1' AS _c1,
                   'British overseas citizens' AS _c2, 'Other' AS _c3,
                   'Total (pre-2009)' AS _c4, 'Total (pre-2009)' AS _c5,
                   'Main Applicant' AS _c6, 'Non-UASC' AS _c7,
                   'In Country' AS _c8, '1' AS _c9
            UNION ALL
            SELECT '2008', '2008 Q1', 'British overseas citizens', 'Other',
                   'Total (pre-2009)', 'Total (pre-2009)', 'Main Applicant',
                   'Non-UASC', 'In Country', '3'
            UNION ALL
            SELECT '2008', '2008 Q1', 'Afghanistan', 'Asia Central',
                   '18 to 29', 'Female', 'Main Applicant', 'Non-UASC',
                   'In Country', '42'
            """
        )
        export = jobs.SheetExport(
            Path("source.csv"),
            (
                "Year",
                "Quarter",
                "Nationality",
                "Region",
                "Age",
                "Sex",
                "Applicant type",
                "UASC",
                "Location of claim",
                "Claims",
            ),
        )
        metadata = {
            "dataset_id": "home-office-asylum",
            "publisher": "Home Office",
            "filename": "asylum-claims-datasets-sep-2026.xlsx",
            "source_release": "Year ending September 2026",
            "source_url": "https://example.test/workbook.xlsx",
            "source_page_url": "https://example.test/source",
            "retrieved_at_utc": "2026-12-03T00:00:00Z",
            "sha256": "test-hash",
        }

        fact_name, transformed, rejected = jobs._transform_home_office(
            frame,
            "Data_Asy_D01",
            export,
            metadata,
        )

        assert fact_name == "fact_asylum_claims"
        assert transformed.count() == 1
        assert transformed.first().claims == 42
        assert rejected.count() == 2
        assert rejected.select("rejection_reason").first().rejection_reason == (
            "duplicate source records at documented fact grain"
        )
    finally:
        spark.stop()


@pytest.mark.skipif(not JAVA_AVAILABLE, reason="PySpark integration test requires Java")
def test_mye1_transform_assigns_country_geography_type_and_group_totals():
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[1]")
        .appName("transform-mye1-test")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    try:
        frame = spark.sql(
            """
            SELECT 'Country Code' AS _c0, 'K02000001' AS _c1,
                   'K03000001' AS _c2, 'K04000001' AS _c3,
                   'E92000001' AS _c4, 'W92000004' AS _c5,
                   'S92000003' AS _c6, 'N92000002' AS _c7
            UNION ALL
            SELECT 'All Persons', '100', '90', '80', '70', '10', '5', '5'
            UNION ALL
            SELECT 'Females', '51', '46', '41', '36', '5', '3', '2'
            UNION ALL
            SELECT 'Males', '49', '44', '39', '34', '5', '2', '3'
            """
        )
        export = jobs.SheetExport(
            Path("source.csv"),
            (
                "Groups/Codes",
                "United Kingdom",
                "Great Britain",
                "England and Wales",
                "England",
                "Wales",
                "Scotland",
                "Northern Ireland",
            ),
        )
        metadata = {
            "dataset_id": "ons-population",
            "publisher": "Office for National Statistics",
            "filename": "mye25tablesuk.xlsx",
            "source_release": "Mid-2025 edition",
            "source_url": "https://example.test/workbook.xlsx",
            "source_page_url": "https://example.test/source",
            "retrieved_at_utc": "2026-12-03T00:00:00Z",
            "sha256": "test-hash",
        }

        transformed = jobs._transform_mye1(frame, export, metadata)

        assert transformed.count() == 21
        row = transformed.filter(
            "geography_code = 'K02000001' AND population_group = 'Persons'"
        ).first()
        assert row.geography_name == "United Kingdom"
        assert row.geography_type == "Country"
        assert row.population == 100
        assert row.source_url == "https://example.test/workbook.xlsx"
    finally:
        spark.stop()
