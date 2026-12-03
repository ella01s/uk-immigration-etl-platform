# UK Immigration and Population Dashboard

This Power BI project reports Home Office asylum claims alongside ONS UK
population estimates. It is a PBIP source project; open
`uk-immigration-dashboard.pbip` in Power BI Desktop.

## Set up the local warehouse

Start the PostgreSQL service, then create the reporting views:

```powershell
docker compose up -d warehouse-db
Get-Content dashboard\sql\dashboard_views.sql | docker compose exec -T warehouse-db psql -U warehouse -d immigration_warehouse -v ON_ERROR_STOP=1
```

In Power BI Desktop, open the PBIP file and configure the PostgreSQL data-source
credentials when prompted, using username `warehouse` and the local
`WAREHOUSE_DB_PASSWORD` value from `.env`. The project defaults to
`localhost:5433` and `immigration_warehouse`; the password is not stored in
the project.
The model imports the reporting views, so refresh it after the ETL pipeline has
loaded new data.

## Pages

- **Asylum trends:** quarterly claims, a claims-per-100,000 contextual rate,
  and the ten largest nationality categories in the latest available quarter.
- **Population context:** the UK's annual population-estimate trend and the
  Mid-2025 population total.

The population-adjusted rate divides each quarter's claims by the fixed
Mid-2025 UK population. It is provided for context only: the denominator is
not period-aligned to the asylum claims and the rate is not a time-matched
population rate. No asylum regional breakdown is shown because the Home Office
`Region` field describes nationality-associated regions, not UK geography.
The report uses only the latest source release per worksheet to prevent
historical rows from being counted again when a new release is loaded.

The model intentionally excludes visa data because no visa fact is currently
loaded into this warehouse. It also avoids combining overlapping ONS
geographies or adding parent totals to their detailed categories.

## Refresh requirements

Run the extraction, validation, transformation, and load pipeline first. Then
refresh the Power BI model. Each reporting view selects the latest loaded
release for its source worksheet; the latest-quarter nationality chart is
limited to that quarter's ten largest categories.

Power BI Desktop is required to open, render, and interactively validate the
report. The project source and reporting SQL can be validated independently
of Desktop.
