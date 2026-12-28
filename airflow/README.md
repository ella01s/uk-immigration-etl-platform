# Airflow orchestration

The `uk_immigration_etl` DAG runs the pipeline every Monday at 06:00 UTC:

1. Download the configured Home Office and ONS workbooks and upload them with
   their provenance metadata to MinIO's `bronze` bucket.
2. Verify each workbook, its configured source, and its SHA-256 metadata.
3. Transform and validate the source tables, writing warehouse-ready Parquet
   facts locally and to MinIO's `silver` bucket.
4. Load the facts and rejected records into PostgreSQL.

Tasks run in the custom Airflow image so the Python ETL dependencies and Java 21
required by PySpark are available. Airflow retries each failed task twice, with
a ten-minute delay. Task stdout/stderr and Python logging are captured in the
Airflow task logs. The load remains idempotent if Airflow retries it.

Build and start the local stack from the repository root after setting the
required values in the ignored `.env` file:

```powershell
docker compose build
docker compose up airflow-init
docker compose up -d
```

The MinIO community server and client are built from pinned upstream source
versions when you build the stack; upstream no longer publishes community
server container images. This local-development image is not maintained by
MinIO.

Open `http://localhost:8080`, sign in with `AIRFLOW_ADMIN_USERNAME` and
`AIRFLOW_ADMIN_PASSWORD`, then unpause `uk_immigration_etl`. It can also be
triggered manually from the Airflow UI. Source workbooks and processed data
persist in the `etl-data` Docker volume; the warehouse persists separately in
`warehouse-db-data`. MinIO provisions the `bronze` and `silver` buckets on
startup; its S3 API and web console are available at `http://localhost:9000`
and `http://localhost:9001`. Set `MINIO_ROOT_PASSWORD` in `.env` before
starting the stack.
