# Data Sources

## Source 1: Home Office Asylum Statistics

### Dataset

[Asylum claims and initial decisions detailed datasets, year ending September 2026](https://www.gov.uk/government/statistical-data-sets/immigration-system-statistics-data-tables)

### Selected File

[asylum-claims-datasets-sep-2026.xlsx](https://assets.publishing.service.gov.uk/media/6afd7a71f24e0dfc46aa7f73/asylum-claims-datasets-sep-2026.xlsx)

### Format

Excel (.xlsx)

### Selected Initial Scope

Use the `Data_Asy_D01`, `Data_Asy_D01a`, and `Data_Asy_D02` worksheets from this workbook. These cover asylum claims, prior route to claim, and initial decisions. They are related tables in one source workbook and should be loaded into separate fact tables.

This is a deliberately bounded asylum-focused first phase, not complete coverage of Home Office immigration statistics. It does not include visa grants or settlement applications. Add one of those datasets later only if broader visa coverage is needed for the project or interview.

### Coverage

- `Data_Asy_D01`: 2001 Q1 to 2026 Q3
- `Data_Asy_D01a`: 2018 Q1 to 2026 Q3
- `Data_Asy_D02`: 2001 Q1 to 2026 Q3

### Update Frequency

Quarterly. The selected filename is a release snapshot; record the release/vintage when loading new quarterly workbooks.

### Purpose

Primary source for asylum claims, prior routes, and initial decisions. The workbook's first row is a table title, its second row contains headers, and data starts on row 3. Earlier periods may use `Total (pre-YYYY)` aggregate categories where detailed breakdowns were not available; preserve these labels and avoid treating them as missing or additive detail.

### Reuse and Attribution

The workbook cover states `Crown copyright © 2026`. GOV.UK's [terms of use](https://www.gov.uk/help/terms-conditions) say that most GOV.UK content is Crown copyright and published under the Open Government Licence. No different reuse notice was found on the [September 2026 release page](https://www.gov.uk/government/statistics/immigration-system-statistics-year-ending-september-2026) or in the selected workbook. On that evidence, treat this Home Office dataset as available under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/), subject to its exclusions, including third-party rights the provider is not authorised to license.

Unless the provider specifies another attribution, use: “Source: Home Office, Immigration system statistics, year ending September 2026. Contains public sector information licensed under the Open Government Licence v3.0.”

---

## Source 2: ONS Population Statistics

### Dataset

[Estimates of the population for the UK, England, Wales, Scotland, and Northern Ireland](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland)

### Selected Edition and File

Mid-2025 edition: `mye25tablesuk.xlsx` (Excel workbook).

### Contents

The workbook contains country and subnational population summaries, age and sex estimates, components of population change, population time series, density, median age, and research-based uncertainty measures. The tables have different grains and should be profiled and loaded separately.

### Release and Update Frequency

The workbook cover gives the original publication date as 1 October 2026 and says the next publication is scheduled for summer 2027. Population estimates are published annually. Earlier estimates can be revised, so use a single release edition's complete time series and retain its edition and retrieval date.

### Workbook Structure

The workbook includes documentation worksheets (Cover sheet, Contents, Notes, Geography guide, and Related publications) and data worksheets MYE1-MYE6 and MYE0. MYE2 is split into Persons, Females, and Males worksheets. MYE2-MYE6 include multiple geography levels, so retain the source geography code, name, and type.

### Purpose

Population context and demographic analysis. Use only where geography and reference period align with an immigration measure; do not directly join nationality-level counts to local-authority population. ONS international migration estimates are a separate statistical measure from Home Office administrative datasets.

### Reuse and Attribution

The ONS [terms and conditions](https://www.ons.gov.uk/help/terms-conditions) state that most ONS content is Crown copyright and published under the Open Government Licence; they note that some content, including third-party photographs, illustrations, and videos, is exempt. The [selected dataset page](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland) lists the Mid-2025 workbook, and no separate reuse notice was found in that page or in `mye25tablesuk.xlsx`. On that evidence, treat this statistical workbook as available under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/), subject to its exclusions, including third-party rights the provider is not authorised to license.

Unless the provider specifies another attribution, use: “Source: Office for National Statistics, Estimates of the population for the UK, England, Wales, Scotland, and Northern Ireland, Mid-2025 edition. Contains public sector information licensed under the Open Government Licence v3.0.”

---

## Source 3: Exchangerate.host API

### Status

Provider and initial endpoint selected; the account is on the Free plan. The Playground test returned HTTP 200 and `success: true`. Exchangerate.host is operated by APILayer.

### Endpoint and Authentication

- `GET https://api.apilayer.net/exchangerate/v1/latest` (endpoint shown by the account Playground)
- Pass the key using the `access_key` query parameter
- Request `symbols=GBP` for a UK-pound quote; the test response used EUR as its base currency

The observed JSON fields are `success`, `timestamp` (Unix time), `base`, `date`, and `rates` (a currency-to-rate object). Use the response's base field when interpreting the GBP quote.

### Plan and Terms

The provider's Free plan currently lists 100 requests per month, daily updates, historical rates, and non-commercial use; time-frame queries are listed on higher plans. However, the provider's published [Terms of Use](https://exchangerate.host/terms) and [Permitted and Prohibited Uses](https://exchangerate.host/permitted-prohibited-use) appear to restrict public redistribution and embedding API data into other data files or applications without written permission. This may conflict with loading rates into PostgreSQL and Power BI. Do not persist, publish, or commit rate values until APILayer confirms in writing that this use is permitted. If it is not, remove this source or choose one with terms that allow the intended use. Keep the API key in environment configuration or a secrets manager, and redact it from request logs.

### Purpose

An independent API-ingestion demonstration. Keep exchange rates separate from immigration measures unless a relevant monetary analysis is added.

### Provider References

- [API documentation](https://docs.apilayer.com/exchangerate/docs/api-documentation)
- [Quickstart](https://docs.apilayer.com/exchangerate/docs/quickstart-guide)
- [Subscription plans](https://exchangerate.host/pricing)