# PySpark transformation

The transformation job can read the raw workbook copies and their extraction
metadata from `data/raw/`, or download them from the MinIO `bronze` bucket with
`--read-from-bronze`. It standardises the selected Home Office asylum
worksheets and ONS MYE0-MYE6 tables into separate fact-shaped Parquet datasets
under `data/processed/`. When `S3_ENDPOINT_URL` is configured, it also writes
those datasets to the `silver` bucket under `home_office/` or `ons/`; Airflow
uses this mode by default.

Excel sheets are streamed to temporary CSV files, then loaded and transformed
with PySpark. In S3 mode, Spark uses the Hadoop AWS 3.5.0 connector, matching
the Hadoop version bundled with PySpark 4.3.0. The job preserves source
categories, converts `No data` to null with status fields where published,
checks each fact's grain, and validates source-specific measures. It stages
the local Parquet outputs before replacing the managed fact datasets, leaving
other files in the output directory untouched.

The selected Home Office D01 release contains repeated rows at its documented
grain with differing counts. The job does not add or silently discard these
ambiguous records: it excludes all rows for those duplicate keys from
`fact_asylum_claims` and writes the source rows with a rejection reason and
lineage to `rejected_fact_asylum_claims` for review.

Run from the repository root with the project environment active and Java 17
or newer available:

```powershell
python -m src.transform.jobs
```

To read from bronze and also write Parquet to silver, configure
`S3_ENDPOINT_URL`, `MINIO_ROOT_USER`, and `MINIO_ROOT_PASSWORD`, then run:

```powershell
python -m src.transform.jobs --read-from-bronze
```

Inside Docker, use `http://minio:9000` for `S3_ENDPOINT_URL`; from the host,
use `http://localhost:9000`.

Use `--home-office-file`, `--ons-file`, or `--output-dir` to override the
default paths. The generated Parquet datasets are local build outputs and are
excluded from Git. The exchange-rate API is intentionally excluded while its
data-use permission remains unresolved.
