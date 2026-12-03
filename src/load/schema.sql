CREATE SCHEMA IF NOT EXISTS immigration;

CREATE TABLE IF NOT EXISTS immigration.dim_period (
    period_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    period_type TEXT NOT NULL,
    period_label TEXT NOT NULL,
    start_year SMALLINT NOT NULL,
    end_year SMALLINT NOT NULL,
    quarter_number SMALLINT,
    CONSTRAINT uq_dim_period_natural UNIQUE (period_type, period_label),
    CONSTRAINT ck_dim_period_years CHECK (start_year <= end_year),
    CONSTRAINT ck_dim_period_quarter CHECK (
        quarter_number IS NULL OR quarter_number BETWEEN 1 AND 4
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_source_release (
    source_release_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_dataset_id TEXT NOT NULL,
    publisher TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_sheet TEXT NOT NULL,
    source_release TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_page_url TEXT NOT NULL,
    retrieved_at_utc TIMESTAMPTZ NOT NULL,
    source_sha256 CHAR(64) NOT NULL,
    CONSTRAINT uq_dim_source_release_natural UNIQUE (
        source_dataset_id,
        source_file,
        source_sheet,
        source_release
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_nationality (
    nationality_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nationality_label TEXT NOT NULL,
    region_label TEXT NOT NULL,
    CONSTRAINT uq_dim_nationality_natural UNIQUE (
        nationality_label,
        region_label
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_asylum_age (
    asylum_age_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    age_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_sex (
    sex_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sex_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_applicant_type (
    applicant_type_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    applicant_type_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_uasc_status (
    uasc_status_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    uasc_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_claim_location (
    claim_location_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_location_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_prior_route (
    prior_route_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    route_group_label TEXT NOT NULL,
    route_label TEXT NOT NULL,
    route_subgroup_label TEXT NOT NULL,
    CONSTRAINT uq_dim_prior_route_natural UNIQUE (
        route_group_label,
        route_label,
        route_subgroup_label
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_case_outcome (
    case_outcome_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    outcome_group_label TEXT NOT NULL,
    outcome_label TEXT NOT NULL,
    CONSTRAINT uq_dim_case_outcome_natural UNIQUE (
        outcome_group_label,
        outcome_label
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_ons_geography (
    geography_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    geography_code TEXT NOT NULL,
    geography_name TEXT NOT NULL,
    geography_type TEXT NOT NULL,
    CONSTRAINT uq_dim_ons_geography_natural UNIQUE (
        geography_code,
        geography_type
    )
);

CREATE TABLE IF NOT EXISTS immigration.dim_population_group (
    population_group_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    population_group_label TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS immigration.dim_ons_age (
    ons_age_key BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    age_scheme TEXT NOT NULL,
    age_label TEXT NOT NULL,
    CONSTRAINT uq_dim_ons_age_natural UNIQUE (age_scheme, age_label)
);

CREATE TABLE IF NOT EXISTS immigration.fact_asylum_claims (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    nationality_key BIGINT NOT NULL REFERENCES immigration.dim_nationality(nationality_key),
    asylum_age_key BIGINT NOT NULL REFERENCES immigration.dim_asylum_age(asylum_age_key),
    sex_key BIGINT NOT NULL REFERENCES immigration.dim_sex(sex_key),
    applicant_type_key BIGINT NOT NULL REFERENCES immigration.dim_applicant_type(applicant_type_key),
    uasc_status_key BIGINT NOT NULL REFERENCES immigration.dim_uasc_status(uasc_status_key),
    claim_location_key BIGINT NOT NULL REFERENCES immigration.dim_claim_location(claim_location_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    claims BIGINT NOT NULL CHECK (claims >= 0),
    CONSTRAINT uq_fact_asylum_claims_grain UNIQUE (
        period_key,
        nationality_key,
        asylum_age_key,
        sex_key,
        applicant_type_key,
        uasc_status_key,
        claim_location_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_asylum_prior_route (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    nationality_key BIGINT NOT NULL REFERENCES immigration.dim_nationality(nationality_key),
    prior_route_key BIGINT NOT NULL REFERENCES immigration.dim_prior_route(prior_route_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    claims BIGINT NOT NULL CHECK (claims >= 0),
    CONSTRAINT uq_fact_asylum_prior_route_grain UNIQUE (
        period_key,
        nationality_key,
        prior_route_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_asylum_decisions (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    nationality_key BIGINT NOT NULL REFERENCES immigration.dim_nationality(nationality_key),
    case_outcome_key BIGINT NOT NULL REFERENCES immigration.dim_case_outcome(case_outcome_key),
    asylum_age_key BIGINT NOT NULL REFERENCES immigration.dim_asylum_age(asylum_age_key),
    sex_key BIGINT NOT NULL REFERENCES immigration.dim_sex(sex_key),
    applicant_type_key BIGINT NOT NULL REFERENCES immigration.dim_applicant_type(applicant_type_key),
    uasc_status_key BIGINT NOT NULL REFERENCES immigration.dim_uasc_status(uasc_status_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    decisions BIGINT NOT NULL CHECK (decisions >= 0),
    CONSTRAINT uq_fact_asylum_decisions_grain UNIQUE (
        period_key,
        nationality_key,
        case_outcome_key,
        asylum_age_key,
        sex_key,
        applicant_type_key,
        uasc_status_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_summary (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    population_group_key BIGINT NOT NULL REFERENCES immigration.dim_population_group(population_group_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    population BIGINT NOT NULL CHECK (population >= 0),
    CONSTRAINT uq_fact_population_summary_grain UNIQUE (
        period_key,
        geography_key,
        population_group_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_by_age_population_group (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    ons_age_key BIGINT NOT NULL REFERENCES immigration.dim_ons_age(ons_age_key),
    population_group_key BIGINT NOT NULL REFERENCES immigration.dim_population_group(population_group_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    population BIGINT NOT NULL CHECK (population >= 0),
    CONSTRAINT uq_fact_population_age_grain UNIQUE (
        period_key,
        geography_key,
        ons_age_key,
        population_group_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_change (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    estimated_population_mid_2024 BIGINT NOT NULL CHECK (estimated_population_mid_2024 >= 0),
    births BIGINT NOT NULL CHECK (births >= 0),
    deaths BIGINT NOT NULL CHECK (deaths >= 0),
    births_minus_deaths BIGINT NOT NULL,
    internal_migration_inflow BIGINT,
    internal_migration_inflow_status TEXT NOT NULL,
    internal_migration_outflow BIGINT,
    internal_migration_outflow_status TEXT NOT NULL,
    internal_migration_net BIGINT NOT NULL,
    international_migration_inflow BIGINT NOT NULL CHECK (international_migration_inflow >= 0),
    international_migration_outflow BIGINT NOT NULL CHECK (international_migration_outflow >= 0),
    international_migration_net BIGINT NOT NULL,
    other_changes BIGINT NOT NULL,
    estimated_population_mid_2025 BIGINT NOT NULL CHECK (estimated_population_mid_2025 >= 0),
    CONSTRAINT uq_fact_population_change_grain UNIQUE (
        period_key,
        geography_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_estimates (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    population_estimate BIGINT NOT NULL CHECK (population_estimate >= 0),
    CONSTRAINT uq_fact_population_estimates_grain UNIQUE (
        period_key,
        geography_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_density (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    area_sq_km DOUBLE PRECISION NOT NULL CHECK (area_sq_km > 0),
    population_estimate BIGINT NOT NULL CHECK (population_estimate >= 0),
    people_per_sq_km DOUBLE PRECISION NOT NULL CHECK (people_per_sq_km >= 0),
    CONSTRAINT uq_fact_population_density_grain UNIQUE (
        period_key,
        geography_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_median_age (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    median_age DOUBLE PRECISION NOT NULL CHECK (median_age >= 0),
    CONSTRAINT uq_fact_population_median_age_grain UNIQUE (
        period_key,
        geography_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.fact_population_uncertainty (
    period_key BIGINT NOT NULL REFERENCES immigration.dim_period(period_key),
    geography_key BIGINT NOT NULL REFERENCES immigration.dim_ons_geography(geography_key),
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    population_estimate DOUBLE PRECISION NOT NULL CHECK (population_estimate >= 0),
    confidence_interval_lower DOUBLE PRECISION NOT NULL CHECK (confidence_interval_lower >= 0),
    confidence_interval_upper DOUBLE PRECISION NOT NULL CHECK (confidence_interval_upper >= 0),
    CONSTRAINT ck_fact_population_uncertainty_bounds CHECK (
        confidence_interval_lower <= population_estimate
        AND population_estimate <= confidence_interval_upper
    ),
    CONSTRAINT uq_fact_population_uncertainty_grain UNIQUE (
        period_key,
        geography_key,
        source_release_key
    )
);

CREATE TABLE IF NOT EXISTS immigration.etl_rejected_records (
    rejection_hash CHAR(64) PRIMARY KEY,
    source_release_key BIGINT NOT NULL REFERENCES immigration.dim_source_release(source_release_key),
    rejection_reason TEXT NOT NULL,
    record_data JSONB NOT NULL,
    recorded_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
