FROM apache/airflow:3.4.0-python3.12

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        ca-certificates-java \
        openjdk-21-jre-headless \
        which \
    && update-ca-certificates -f \
    && rm -rf /var/lib/apt/lists/*

ENV JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
ENV PATH="${JAVA_HOME}/bin:${PATH}"

USER airflow
RUN pip install --no-cache-dir \
    boto3 \
    openpyxl==3.1.5 \
    psycopg2-binary==2.9.13 \
    pyspark==4.3.0
