# Raw source extraction

The downloader retrieves the selected Home Office asylum workbook and ONS
Mid-2025 population workbook from their official source URLs. Each workbook is
saved under `data/raw/` with a JSON sidecar containing its source, release,
retrieval time, response headers, file size, and SHA-256 checksum. Downloads use
temporary files so a failed or invalid response does not replace an existing
raw workbook.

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
