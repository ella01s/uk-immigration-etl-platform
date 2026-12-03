# PostgreSQL warehouse load

The loader creates the `immigration` schema, resolves source natural keys to
surrogate dimension keys, and loads each transformed Parquet dataset into its
own fact table. Unique constraints enforce the documented fact grains. Fact
rows use `ON CONFLICT` updates so rerunning the same release does not create
duplicates; a revised copy of a release updates its existing grain rows.

The 12 ambiguous D01 rows quarantined during transformation are loaded into
`immigration.etl_rejected_records` with their source release, reason, and full
record payload for review. Stable record hashes exclude retrieval timestamps,
so downloading the same source release again does not duplicate its rejected
records. Existing rejection hashes are normalised automatically on load.

## Run from WSL

Start Docker Desktop, then start the warehouse from PowerShell in the
repository:

```powershell
docker compose up -d warehouse-db
```

In the Ubuntu WSL terminal, from the repository root with the Linux virtual
environment activated:

```bash
python -m src.load.loader
```

By default, the loader reads Parquet datasets from
`$HOME/uk-immigration-processed` and connection settings from the repository's
ignored `.env` file. The database password is not accepted on the command line
or printed in logs. Environment variables can override the host, port, user,
database name, and password. Use `--input-dir`, `--env-file`, and
`--batch-size` to override defaults. Use `--no-env-file` when all connection
settings are provided through environment variables, as in the Airflow task.

All schema creation, dimension upserts, fact upserts, and rejection records run
in one PostgreSQL transaction. A failure rolls back the full load. Do not
commit `.env` or generated Parquet output.
