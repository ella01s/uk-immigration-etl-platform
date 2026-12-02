# Source Profiling

## Home Office Asylum Workbook Scope

The initial Home Office input is `asylum-claims-datasets-sep-2026.xlsx`. The three selected worksheets below are related asylum tables in the same quarterly workbook, not three separate source files. In this workbook, row 1 is the table title, row 2 contains the column headers, and data starts on row 3. Load each worksheet into a separate fact table because the measures and grains differ.

The source contains `Total (pre-YYYY)` category values where detailed breakdowns were not available in earlier periods. Preserve these as source categories, not nulls or specific nationalities, routes, or outcomes. Do not combine such aggregate categories with detailed categories as if they were additive.

In these asylum tables, `Region` is the region associated with nationality (for example, Afghanistan is classified as `Asia Central`), not a UK administrative region or the location where the claim was made. Do not join this field to ONS `Geography`; use `Location of Claim` only for the claim-location categories published in D01.

## Data_Asy_D01

### Description

Asylum claims dataset, covering 2001 Q1 to 2026 Q3 in the selected September 2026 workbook.

### Columns

- Year
- Quarter
- Nationality
- Region
- Age
- Sex
- Applicant Type
- UASC
- Location of Claim
- Claims

### Grain

One row represents asylum claims for a specific combination of:

- Year
- Quarter
- Nationality
- Region
- Age
- Sex
- Applicant Type
- UASC
- Location of Claim

### Dimensions

- Date
- Nationality
- Region
- Age
- Sex
- Applicant Type
- UASC
- Location of Claim

### Measures

- Claims

### Candidate Fact Table

fact_asylum_claims

## Data_Asy_D01a

### Description

People claiming asylum by prior route, covering 2018 Q1 to 2026 Q3 in the selected September 2026 workbook.

### Columns

- Year
- Quarter
- Nationality
- Region
- Route Prior To Claim Group
- Route Prior To Claim
- Route Prior To Claim Subgroup
- Claims

### Grain

One row represents asylum claims for a specific combination of:

- Year
- Quarter
- Nationality
- Region
- Route Prior To Claim Group
- Route Prior To Claim
- Route Prior To Claim Subgroup

For 2018 and 2019, Nationality and Region are reported as `Total (pre-2020)` in this workbook.

### Dimensions

- Date
- Nationality
- Region
- Route Prior To Claim Group
- Route Prior To Claim
- Route Prior To Claim Subgroup

### Measures

- Claims

### Candidate Fact Table

fact_asylum_prior_route

## Data_Asy_D02

### Description

Asylum initial decisions dataset, covering 2001 Q1 to 2026 Q3 in the selected September 2026 workbook.

### Columns

- Year
- Quarter
- Nationality
- Region
- Case Outcome Group
- Case Outcome
- Age
- Sex
- Applicant Type
- UASC
- Decisions

### Grain

One row represents asylum decisions for a specific combination of:

- Year
- Quarter
- Nationality
- Region
- Case Outcome Group
- Case Outcome
- Age
- Sex
- Applicant Type
- UASC

### Dimensions

- Date
- Nationality
- Region
- Case Outcome Group
- Case Outcome
- Age
- Sex
- Applicant Type
- UASC

### Measures

- Decisions

### Candidate Fact Table

fact_asylum_decisions


## ONS Population Estimates: Mid-2025

### Source

[Estimates of the population for the UK, England, Wales, Scotland, and Northern Ireland](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland)

Use the Mid-2025 edition of the workbook. The workbook contains several tables with different grains; profile and transform each table independently rather than treating the workbook as one flat dataset.

The main population-estimates workbook is `mye25tablesuk.xlsx`. Do not substitute the separate `qualityindicatorsmid2025.xlsx` companion workbook; it contains quality-indicator, uncertainty, and revisions material, not the MYE0-MYE6 tables profiled below. MYE0's research-based uncertainty measures are part of the main population-estimates workbook.

The workbook also contains Cover sheet, Contents, Notes, Geography guide, and Related publications worksheets. Treat these as documentation/metadata, not fact data. In this workbook, the MYE1 table starts at row 7 and MYE2-MYE6 and MYE0 tables start at row 8, after introductory text. The Geography guide says MYE2-MYE6 cover UK and constituent countries, regions, counties, and local authority geographies; retain the `Geography` field rather than assuming every row is a local authority.

### MYE1: Population summary for the UK and constituent geographies

#### Columns

- Geography names are column headings for the UK, Great Britain, England and Wales, England, Wales, Scotland, and Northern Ireland
- Country codes are provided in a separate row
- Population group rows: all persons, females, and males
- Population estimate values for mid-2025
- The Age Groups row is marked `No data`

#### Grain

The source is a cross-tab. After reshaping, one row represents a geography, population group, and mid-2025 reference period. `Persons` is the overall population, not a sex.

#### Candidate Fact Table

`fact_population_summary`

### MYE2: Population by single year of age and population group

#### Columns

- Geography code and name
- Geography
- All ages
- Single-year age values, including 90 and over
- Population group, identified by worksheet: Persons, Females, or Males

#### Grain

The source has separate `MYE2 - Persons`, `MYE2 - Females`, and `MYE2 - Males` worksheets. After unpivoting age columns and combining the worksheets, one row represents a geography, population group, age, and mid-2025 reference period. Treat `All ages` as a total, not an additional age band.

#### Candidate Fact Table

`fact_population_by_age_population_group`

### MYE3: Components of population change

#### Columns

- Geography code and name
- Geography
- Estimated population mid-2024
- Births
- Deaths
- Births minus deaths
- Internal migration inflow, outflow, and net
- International migration inflow, outflow, and net
- Other changes
- Estimated population mid-2025

#### Grain

One row represents a geography and the annual change interval from mid-2024 to mid-2025. The table includes national and subnational geographies, not only local authorities. Some component cells contain the text `No data`; preserve these as unavailable values rather than converting them to zero.

#### Candidate Fact Table

`fact_population_change`

### MYE4: Population summary time series

#### Columns

- Geography code and name
- Geography
- Population estimates for mid-2011 through mid-2025

#### Grain

One row represents a geography across the published years. Unpivot the year columns to produce one row per geography and estimate year.

#### Candidate Fact Table

`fact_population_estimates`

### MYE5: Population density time series

#### Columns

- Geography code and name
- Geography
- Area in square kilometres
- Population estimates and people per square kilometre for mid-2011 through mid-2025

#### Grain

One row represents a geography across the published years. Unpivot the year columns to produce one row per geography and estimate year.

#### Candidate Fact Table

`fact_population_density`

### MYE6: Median age time series

#### Columns

- Geography code and name
- Geography
- Median age for mid-2011 through mid-2025

#### Grain

One row represents a geography across the published years. Unpivot the year columns to produce one row per geography and estimate year.

#### Candidate Fact Table

`fact_population_median_age`

### MYE0: Population estimates and research-based uncertainty

#### Columns

- Geography code and name
- Population estimate for mid-2021 through mid-2025
- Lower and upper bounds of the 95% research-based confidence interval for each year

#### Grain

One row represents a geography and estimate year after unpivoting the year columns. The table covers England and Wales.

#### Candidate Fact Table

`fact_population_uncertainty`

### Profiling Notes

- The workbook cover gives the original publication date as 1 October 2026 and says the next publication is scheduled for summer 2027.
- This is an annual population-estimates release; use the complete time series from the selected edition because ONS may revise previous years in later releases.
- Preserve the release edition and retrieval date so revised figures can be identified and reproduced.
- Read the workbook Notes and Geography guide when interpreting geographic types, methods, and `No data` values.
- Geography and reference period must match before calculating population rates against immigration measures. Nationality-level counts cannot be joined directly to local-authority population.
- The MYE3 international migration estimates are distinct from Home Office visa grants, asylum claims, and other administrative counts. Keep their definitions and fact tables separate.
- The UK-level estimates are compiled with contributions from ONS, National Records of Scotland, and the Northern Ireland Statistics and Research Agency.

## Exchange Rate API: Exchangerate.host

### Provider and Documentation

Exchangerate.host, operated by APILayer. See the [API documentation](https://docs.apilayer.com/exchangerate/docs/api-documentation), [quickstart](https://docs.apilayer.com/exchangerate/docs/quickstart-guide), and [subscription plans](https://exchangerate.host/pricing).

The provider and initial endpoint are selected. The account Playground returned HTTP 200 and `success: true` for a test request; resolve the licence concern below before implementing extraction.

### Endpoint and Authentication

- Method: `GET`
- Endpoint shown by the account Playground: `https://api.apilayer.net/exchangerate/v1/latest`
- Authentication: `access_key` query parameter
- Initial query: request `symbols=GBP` to demonstrate the UK pound quote. The successful account test returned `base` as EUR; treat the response's base field as authoritative rather than assuming a base currency.

Read the API key from environment configuration or a secrets manager. Because the key is sent in the query string, redact it from logs and never commit or document the key itself.

### Format, Cadence, and Plan

The account is on the Free plan. The provider's pricing page currently lists 100 requests per month, daily updates, historical rates, and non-commercial use. Time-frame queries are listed on higher plans, so do not assume bulk historical retrieval is available on Free.

### Observed Test Response

The successful test returned `success`, `timestamp` (Unix time), `base`, `date`, and `rates` (a currency-to-rate object). The observed base was EUR. In the normalized model, the GBP rate is the GBP amount per one unit of the response's base currency. Provider examples use inconsistent field names, so keep the parser aligned with the actual response.

### Licence and Use Restriction

The Free plan is described as non-commercial. The provider's published [Terms of Use](https://exchangerate.host/terms) and [Permitted and Prohibited Uses](https://exchangerate.host/permitted-prohibited-use) also appear to restrict public redistribution and embedding API data into other data files or applications without written permission. These terms may conflict with loading rates into PostgreSQL and displaying them through Power BI. Do not persist, publish, or include rate values in the repository unless APILayer confirms in writing that the intended ETL and reporting use is permitted. If permission is not available, remove this source or replace it with a source whose licence allows the intended use.

### Grain

One row represents an exchange rate for a date, base currency, and quote currency.

### Candidate Fact Table

`fact_exchange_rates`

# Initial Data Quality Rules

## Data_Asy_D01

- Claims must be greater than or equal to 0
- Year must be populated and valid
- Quarter must be populated, be Q1-Q4, and agree with Year
- Required categorical fields must be populated; source-defined `Total (pre-YYYY)` values are valid categories, not missing values
- Rows must be unique at the documented grain

## Data_Asy_D01a

- Claims must be greater than or equal to 0
- Year and Quarter must be populated, valid, and agree
- Nationality, Region, and all prior-route fields must be populated; `Total (pre-2020)` is a valid historical aggregate category
- Rows must be unique at the documented grain

## Data_Asy_D02

- Decisions must be greater than or equal to 0
- Year and Quarter must be populated, valid, and agree
- Case Outcome Group and Case Outcome must be populated; source-defined `Total (pre-YYYY)` values are valid categories
- Rows must be unique at the documented grain

## ONS Population Estimates

- Geography code and name must be populated
- Geography type must be retained so national, regional, county, and local-authority records are distinguishable
- Estimate year or reference period must be populated and within the years available in the selected table
- Numeric population stocks, age counts, births, deaths, and gross migration inflow/outflow counts must be non-negative
- Do not apply a non-negative rule to net migration, births-minus-deaths, or other population-change measures; these can be negative
- Treat `No data` as unavailable, not as zero, and retain only numeric values in numeric measure fields
- For MYE1 and MYE2, totals for Persons should reconcile to Females plus Males where all three values are available
- For MYE3, the population at mid-2025 should reconcile to the mid-2024 population plus the published change components where the components are numeric
- Do not sum overlapping geography levels (for example, UK, constituent countries, and regions) together
- For MYE0, the lower confidence bound must be less than or equal to the estimate, and the estimate must be less than or equal to the upper confidence bound
- Population density and median age must be non-negative
- Unpivoted rows must be unique at their documented geography, population group/age where applicable, and year or reference-period grain

## Exchange Rate API

- The API response must indicate success before rates are loaded
- Base and quote currencies must be valid three-letter currency codes
- Exchange rates must be numeric and greater than zero
- Rows must be unique by rate date, base currency, and quote currency
- Do not log the request URL with its `access_key`
- Do not load or publish rates until the provider's licence permits the intended storage and reporting use

## Exchange Rate API

- Confirm the provider, endpoint, authentication method, response schema, terms, and refresh cadence before ingestion
- Keep the API key in environment configuration or a secrets manager; never commit it
- Once the provider is selected, define numeric/range, currency-code, date, and uniqueness rules against its actual response
