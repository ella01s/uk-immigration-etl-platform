"""Weekly orchestration for the UK immigration and population ETL pipeline."""

from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.providers.standard.operators.bash import BashOperator


PROJECT_DIR = "/opt/airflow/project"
RAW_DIR = f"{PROJECT_DIR}/data/raw"
PROCESSED_DIR = f"{PROJECT_DIR}/data/processed"


def _project_command(command: str) -> str:
    return f"set -euo pipefail\ncd {PROJECT_DIR}\n{command}"


with DAG(
    dag_id="uk_immigration_etl",
    description="Extract, validate, transform, and load UK public statistics.",
    schedule="0 6 * * 1",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "data-engineering",
        "retries": 2,
        "retry_delay": timedelta(minutes=10),
    },
    tags=["uk-immigration", "etl"],
) as dag:
    extract = BashOperator(
        task_id="extract",
        bash_command=_project_command(
            f"python -m src.extract.download all --output-dir {RAW_DIR}"
        ),
    )

    validate = BashOperator(
        task_id="validate",
        bash_command=_project_command(
            f"python -m src.extract.validate --input-dir {RAW_DIR}"
        ),
    )

    transform = BashOperator(
        task_id="transform",
        bash_command=_project_command(
            f"python -m src.transform.jobs --read-from-bronze "
            f"--output-dir {PROCESSED_DIR}"
        ),
        execution_timeout=timedelta(hours=3),
    )

    load = BashOperator(
        task_id="load",
        bash_command=_project_command(
            "python -m src.load.loader "
            f"--input-dir {PROCESSED_DIR} --no-env-file"
        ),
        execution_timeout=timedelta(hours=3),
    )

    extract >> validate >> transform >> load
