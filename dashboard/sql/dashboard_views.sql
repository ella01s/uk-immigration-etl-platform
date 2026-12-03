CREATE SCHEMA IF NOT EXISTS reporting;

CREATE OR REPLACE VIEW reporting.asylum_quarterly AS
WITH latest_release AS (
    SELECT source_release_key
    FROM immigration.dim_source_release
    WHERE source_dataset_id = 'home-office-asylum'
      AND source_sheet = 'Data_Asy_D01'
    ORDER BY retrieved_at_utc DESC, source_release_key DESC
    LIMIT 1
)
SELECT
    p.period_key,
    p.period_label,
    p.start_year,
    p.quarter_number,
    (p.start_year * 10 + p.quarter_number)::INTEGER AS period_sort,
    SUM(f.claims)::BIGINT AS claims
FROM immigration.fact_asylum_claims AS f
JOIN latest_release AS latest
    ON latest.source_release_key = f.source_release_key
JOIN immigration.dim_period AS p
    ON p.period_key = f.period_key
GROUP BY
    p.period_key,
    p.period_label,
    p.start_year,
    p.quarter_number;

CREATE OR REPLACE VIEW reporting.asylum_latest_quarter_nationality AS
WITH latest_release AS (
    SELECT source_release_key
    FROM immigration.dim_source_release
    WHERE source_dataset_id = 'home-office-asylum'
      AND source_sheet = 'Data_Asy_D01'
    ORDER BY retrieved_at_utc DESC, source_release_key DESC
    LIMIT 1
),
latest_period AS (
    SELECT period_key, period_label
    FROM reporting.asylum_quarterly
    ORDER BY start_year DESC, quarter_number DESC
    LIMIT 1
)
SELECT
    period.period_label,
    nationality.nationality_label,
    SUM(f.claims)::BIGINT AS claims
FROM immigration.fact_asylum_claims AS f
JOIN latest_release AS latest
    ON latest.source_release_key = f.source_release_key
JOIN latest_period AS period
    ON period.period_key = f.period_key
JOIN immigration.dim_nationality AS nationality
    ON nationality.nationality_key = f.nationality_key
GROUP BY period.period_label, nationality.nationality_label
ORDER BY claims DESC, nationality.nationality_label
LIMIT 10;

CREATE OR REPLACE VIEW reporting.uk_population_context AS
WITH latest_release AS (
    SELECT source_release_key
    FROM immigration.dim_source_release
    WHERE source_dataset_id = 'ons-population'
      AND source_sheet = 'MYE1'
    ORDER BY retrieved_at_utc DESC, source_release_key DESC
    LIMIT 1
)
SELECT
    p.period_label,
    geography.geography_code,
    geography.geography_name,
    population_group.population_group_label,
    f.population,
    release.source_release
FROM immigration.fact_population_summary AS f
JOIN latest_release AS latest
    ON latest.source_release_key = f.source_release_key
JOIN immigration.dim_source_release AS release
    ON release.source_release_key = f.source_release_key
JOIN immigration.dim_period AS p
    ON p.period_key = f.period_key
JOIN immigration.dim_ons_geography AS geography
    ON geography.geography_key = f.geography_key
JOIN immigration.dim_population_group AS population_group
    ON population_group.population_group_key = f.population_group_key
WHERE p.period_type = 'ons_midyear_snapshot'
  AND p.period_label = 'Mid-2025'
  AND geography.geography_code = 'K02000001'
  AND geography.geography_type = 'Country'
  AND population_group.population_group_label = 'Persons';

CREATE OR REPLACE VIEW reporting.uk_population_trend AS
WITH latest_release AS (
    SELECT source_release_key
    FROM immigration.dim_source_release
    WHERE source_dataset_id = 'ons-population'
      AND source_sheet = 'MYE4'
    ORDER BY retrieved_at_utc DESC, source_release_key DESC
    LIMIT 1
)
SELECT
    p.start_year AS estimate_year,
    p.period_label,
    f.population_estimate
FROM immigration.fact_population_estimates AS f
JOIN latest_release AS latest
    ON latest.source_release_key = f.source_release_key
JOIN immigration.dim_period AS p
    ON p.period_key = f.period_key
JOIN immigration.dim_ons_geography AS geography
    ON geography.geography_key = f.geography_key
WHERE p.period_type = 'ons_midyear_snapshot'
  AND geography.geography_code = 'K02000001'
  AND geography.geography_type = 'Country';
