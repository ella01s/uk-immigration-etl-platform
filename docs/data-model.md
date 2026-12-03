# Data Model Design

## 1. Initial Scope

The initial warehouse model covers:

- The `Data_Asy_D01`, `Data_Asy_D01a`, and `Data_Asy_D02` worksheets in the Home Office `asylum-claims-datasets-sep-2026.xlsx` workbook.
- The MYE0-MYE6 population tables in the ONS Mid-2025 `mye25tablesuk.xlsx` workbook.

The Exchangerate.host API is excluded from this initial model while its data-use permission is unresolved. It can be added later if permission is confirmed or replaced by a source with suitable terms.

Model each source table at its own grain. Retain the source workbook, worksheet, release/vintage, and retrieval timestamp as lineage metadata so refreshed or revised releases remain identifiable. Source details and profiling notes are in [data-sources.md](data-sources.md) and [source-profiling.md](source-profiling.md).

## 2. Fact Tables and Grain

The grain states what one row in each fact table represents. Do not combine source tables with different grains or measures into one fact table.

| Fact table | Source | One row represents | Measures |
|---|---|---|---|
| `fact_asylum_claims` | Home Office `Data_Asy_D01` | A period, nationality and its source-associated region, age, sex, applicant type, UASC category, and claim location | `claims` |
| `fact_asylum_prior_route` | Home Office `Data_Asy_D01a` | A period, nationality and its source-associated region, and prior-route group, route, and subgroup | `claims` |
| `fact_asylum_decisions` | Home Office `Data_Asy_D02` | A period, nationality and its source-associated region, case-outcome group and outcome, age, sex, applicant type, and UASC category | `decisions` |
| `fact_population_summary` | ONS MYE1 | A geography, population group, and Mid-2025 reference period | `population` |
| `fact_population_by_age_population_group` | ONS MYE2 Persons/Females/Males | A geography, age category, population group, and Mid-2025 reference period | `population` |
| `fact_population_change` | ONS MYE3 | A geography and the Mid-2024 to Mid-2025 interval | Mid-2024 and Mid-2025 population; births; deaths; births minus deaths; internal and international migration inflow, outflow, and net; other changes |
| `fact_population_estimates` | ONS MYE4 | A geography and an estimate year from Mid-2011 through Mid-2025 | `population_estimate` |
| `fact_population_density` | ONS MYE5 | A geography and an estimate year from Mid-2011 through Mid-2025 | `area_sq_km`, `population_estimate`, `people_per_sq_km` |
| `fact_population_median_age` | ONS MYE6 | A geography and an estimate year from Mid-2011 through Mid-2025 | `median_age` |
| `fact_population_uncertainty` | ONS MYE0 | An England or Wales geography and an estimate year from Mid-2021 through Mid-2025 | `population_estimate`, `confidence_interval_lower`, `confidence_interval_upper` |

MYE1 is a Mid-2025 cross-tab. MYE2's three population-group worksheets are combined after reshaping the age columns. MYE4-MYE6 and MYE0 are reshaped from year columns to one row per geography and year. MYE3 represents an annual interval, not a point-in-time estimate.

## 3. Dimensions

### Shared Time Dimension

`dim_period` represents the reference period for each fact. It must distinguish Home Office calendar quarters, ONS mid-year snapshots, and ONS mid-year change intervals. Store a period type and source label; do not join records on year alone or treat a quarterly asylum measure as directly equivalent to an annual population estimate.

### Home Office Dimensions

- `dim_nationality`: source nationality label and the associated source `Region` label. Preserve source-defined values such as `Total (pre-2020)` as aggregate categories, not as missing nationalities.
- `dim_asylum_age`: Home Office age categories used by D01 and D02.
- `dim_sex`: Home Office sex categories used by D01 and D02.
- `dim_applicant_type`: source applicant-type categories used by D01 and D02.
- `dim_uasc_status`: source UASC categories used by D01 and D02.
- `dim_claim_location`: source location-of-claim categories used by D01.
- `dim_prior_route`: prior-route group, route, and subgroup hierarchy used by D01a.
- `dim_case_outcome`: case-outcome group and outcome hierarchy used by D02.

The Home Office `Region` describes the region associated with nationality; it is not a UK administrative geography and must not be joined to ONS geography.

### ONS Dimensions

- `dim_ons_geography`: source geography code, name, and geography type. Retain codes as text and do not assume every row is a local authority.
- `dim_population_group`: `Persons`, `Females`, or `Males` as identified by the MYE2 worksheets and MYE1 population groups. Keep `Persons` distinct from the sex dimension.
- `dim_ons_age`: ONS single-year age categories, including `90 and over` and the `All ages` total. Keep these separate from Home Office age bands unless a justified mapping is defined.

Reuse dimensions across facts only where the categories have the same meaning. Home Office nationality, claim location, and `Region` are not interchangeable with ONS geography.

## 4. Keys and Relationships

### Key Conventions

- Give each dimension a generated surrogate primary key, such as `period_key` or `geography_key`. Keep source codes and labels as attributes; do not use display names as warehouse primary keys.
- Define a unique natural key for each dimension from its source values. Preserve source category labels exactly, including historical aggregate labels.
- Add `source_release_key` to each fact to identify the source, workbook, worksheet, and release/vintage. Record retrieval timestamps and file hashes in ingestion metadata rather than treating each download as a new release.
- Enforce a unique constraint on each fact's dimension keys plus `source_release_key`. This prevents duplicate rows within a source release while allowing a later release to revise historical values.
- A fact-table surrogate ID is optional; it does not replace the unique constraint at the fact's documented grain.

| Dimension | Candidate natural key |
|---|---|
| `dim_period` | Period type plus source period label, for example `home_office_quarter / 2026 Q3` or `ons_midyear_snapshot / Mid-2025` |
| `dim_nationality` | Source nationality label plus source `Region` label |
| `dim_asylum_age` | Home Office age label |
| `dim_sex` | Home Office sex label |
| `dim_applicant_type` | Home Office applicant-type label |
| `dim_uasc_status` | Home Office UASC label |
| `dim_claim_location` | Home Office location-of-claim label |
| `dim_prior_route` | Route group, route, and route subgroup labels |
| `dim_case_outcome` | Case-outcome group and case-outcome labels |
| `dim_ons_geography` | ONS geography code plus geography type |
| `dim_population_group` | ONS population-group label |
| `dim_ons_age` | ONS age scheme plus age label |
| `dim_source_release` | Source, workbook, worksheet, and release/vintage |

Store ONS geography codes as text. Use source labels as natural keys only within their defined source and classification; the same displayed label can have different meanings in different datasets.

### Fact Uniqueness at Grain

The fact's uniqueness constraint is the combination of its listed dimension keys and `source_release_key`:

- `fact_asylum_claims`: period, nationality, asylum age, sex, applicant type, UASC status, and claim location.
- `fact_asylum_prior_route`: period, nationality, and prior route.
- `fact_asylum_decisions`: period, nationality, case outcome, asylum age, sex, applicant type, and UASC status.
- `fact_population_summary`: period, ONS geography, and population group.
- `fact_population_by_age_population_group`: period, ONS geography, ONS age, and population group.
- `fact_population_change`, `fact_population_estimates`, `fact_population_density`, `fact_population_median_age`, and `fact_population_uncertainty`: period and ONS geography.

### Relationships

Each fact references its applicable dimensions through foreign keys; each dimension can relate to many fact rows. Reuse shared dimensions only where their meanings match: asylum facts may share period, nationality, age, sex, applicant-type, and UASC dimensions; ONS facts may share period and ONS geography. Do not join fact tables directly. The Home Office `Region` and `Location of Claim` are not keys to `dim_ons_geography`.

Cross-source population-adjusted analysis requires an explicitly justified geography mapping and period-alignment method. Do not create a direct relationship based only on matching labels or years.

## 5. Measure Aggregation Rules

- Home Office `claims` and `decisions` are counts. Sum them only across mutually exclusive categories at the same hierarchy level. Do not add a parent total to its detailed children or combine `Total (pre-YYYY)` aggregate categories with detailed categories.
- MYE1 and MYE2 population counts include totals. Do not add `Persons` to `Females` and `Males`, or `All ages` to its age bands.
- Population estimates are point-in-time stocks. Do not sum them across years. Do not sum across overlapping ONS geographies, such as the UK and its constituent countries.
- MYE3's births, deaths, and migration inflow/outflow measures describe components over an interval. Net migration, births minus deaths, and other changes may be negative. Starting and ending population are stocks, not interval flows.
- MYE5 area and people-per-square-kilometre values are not additive. MYE6 median age is not additive; do not average subgroup medians without a suitable method.
- MYE0 estimates and confidence-interval bounds are not additive across geographies or years.
- Keep measures from different ONS tables separate even when they describe related population estimates; the tables have different grains and may contain alternate views of the same population.

## 6. Validation Rules

### Rules for Every Fact

- The source-release and all required dimension foreign keys must resolve.
- Rows must be unique at the documented grain within a source release.
- Period values must match the source label and the period type; reject invalid years or quarters.
- Preserve source-defined category values. Do not silently replace aggregate labels, `No data`, or other meaningful source categories with nulls or zero.
- Parse numeric measures as numeric values; record unavailable values as null with their source status retained where applicable.

### Home Office Facts

- `fact_asylum_claims`: claims are non-negative; Year and Quarter are populated, valid, and consistent; required categorical fields are populated; historical `Total (pre-YYYY)` categories are accepted.
- `fact_asylum_prior_route`: claims are non-negative; Year and Quarter are populated, valid, and consistent; nationality, Region, and all prior-route fields are populated; `Total (pre-2020)` is accepted as a historical aggregate.
- `fact_asylum_decisions`: decisions are non-negative; Year and Quarter are populated, valid, and consistent; Case Outcome Group and Case Outcome are populated; source-defined historical aggregate categories are accepted.

### ONS Facts

- Geography code, name, and type and the applicable reference period must be populated and valid for the table.
- Population counts, births, deaths, and gross migration inflow/outflow counts must be non-negative. Do not reject negative net migration, births-minus-deaths, or other change values.
- Treat `No data` as unavailable, not zero. Do not load its text into a numeric measure.
- For MYE1 and MYE2, check that Persons reconciles to Females plus Males when all values are present, allowing only for source precision or rounding.
- For MYE3, check that the mid-2024 population plus natural change (`births minus deaths`), internal migration net, international migration net, and other changes reconciles to the mid-2025 population when those components are available. Do not add births and deaths again when using their published net subtotal; investigate differences beyond source precision.
- For MYE5, area must be positive and population density non-negative; compare published density with population divided by area within the published rounding precision.
- For MYE6, median age must be non-negative.
- For MYE0, the lower confidence bound must be less than or equal to the estimate, and the estimate must be less than or equal to the upper bound.
- After reshaping/unpivoting, rows must be unique at each fact's documented geography, period, and other dimension grain.
- Never aggregate overlapping geography levels as if they were disjoint.

PostgreSQL data types, physical constraints, indexes, and implementation-level test cases are defined during the load and testing phases.