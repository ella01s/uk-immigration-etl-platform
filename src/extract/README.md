# Raw source extraction

The downloader retrieves the selected Home Office asylum workbook and ONS
Mid-2025 population workbook from their official source URLs. Each workbook is
saved under `data/raw/` with a JSON sidecar containing its source, release,
retrieval time, response headers, file size, and SHA-256 checksum. Downloads use
temporary files so a failed or invalid response does not replace an existing
raw workbook. After download, both the workbook and its provenance sidecar are
uploaded to MinIO's `bronze` bucket under `home_office/` or `ons/`.

Configure `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` in the environment before
running the downloader. `S3_ENDPOINT_URL` defaults to `http://localhost:9000`
for local runs; Docker services set it to `http://minio:9000`. The target bucket
defaults to `bronze` and can be changed with `S3_BUCKET_BRONZE`.

Run from the repository root with the project virtual environment active:

```powershell
python -m src.extract.download all
```

Download one workbook by ID:

```powershell
python -m src.extract.download home-office-asylum
python -m src.extract.download ons-population
```

Use `--output-dir PATH` to choose another local output directory. The raw
workbooks and metadata are local ingestion artifacts and are excluded from Git.
The exchange-rate API is intentionally not included while its data-use
permission remains unresolved.
