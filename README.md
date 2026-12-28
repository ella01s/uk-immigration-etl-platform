# UK Immigration Analytics ETL Platform

## Project Overview
This project demonstrates the development of a production-style data engineering solution using Python, PySpark, PostgreSQL and Apache Airflow. The platform ingests UK immigration and asylum datasets from multiple public sources, transforms them into a standardised analytical model and loads them into a data warehouse for reporting.

### Technology Stack
* Python
* PySpark
* PostgreSQL
* SQL
* Apache Airflow
* Docker
* Power BI
* GitHub


## Architecture

[Architecture diagram]

## Project Status

In Development

## Tests and lint

Use Python 3.12 and Java 21 or newer for the PySpark integration tests. Install
the development dependencies and run the same checks as GitHub Actions:

```powershell
python -m pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
```

GitHub Actions runs these checks on every push and pull request.

## Documentation

- Project Charter
- Architecture Design
- Data Model
