# PySpark transformation

The transformation job reads the raw workbook copies and their extraction
metadata from `data/raw/`. It standardises the selected Home Office asylum
worksheets and ONS MYE0-MYE6 tables into separate fact-shaped Parquet datasets
under `data/processed/`.

Excel sheets are streamed to temporary CSV files, then loaded and transformed
with PySpark. The job preserves source categories, converts `No data` to null
with status fields where published, checks each fact's grain, and validates
source-specific measures. It stages the Parquet outputs before replacing the
managed fact datasets, leaving other files in the output directory untouched.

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

Use `--home-office-file`, `--ons-file`, or `--output-dir` to override the
default paths. The generated Parquet datasets are local build outputs and are
excluded from Git. The exchange-rate API is intentionally excluded while its
data-use permission remains unresolved.
