# Project Charter

## Project Title

UK Immigration Analytics ETL Platform

## Business Problem

Immigration and asylum statistics are published across multiple government datasets and formats. Analysts often spend significant time gathering, cleaning and integrating data before analysis can take place.

## Project Goal

Build an automated ETL pipeline that extracts data from multiple public sources, transforms and validates the data, and loads it into a PostgreSQL analytical database for reporting and analysis.

## Objectives

- Automate ingestion of government datasets
- Perform data quality validation
- Transform and standardise data using PySpark
- Load data into a PostgreSQL data warehouse
- Implement a star schema for reporting
- Schedule workflows using Apache Airflow
- Support analytical reporting through Power BI

## Technology Stack

- Python
- PySpark
- PostgreSQL
- SQL