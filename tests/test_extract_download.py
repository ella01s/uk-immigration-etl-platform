import hashlib
import io
import json
import zipfile

import pytest
import requests

from src.extract import download
from src.extract import validate
from src import object_storage


def make_xlsx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as workbook:
        workbook.writestr("[Content_Types].xml", "<Types/>")
        workbook.writestr("xl/workbook.xml", "<workbook/>")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, content: bytes, status_code: int = 200):
        self.content = content
        self.status_code = status_code
        self.headers = {"Content-Type": "application/vnd.openxmlformats"}
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.closed = True

    def raise_for_status(self):
        if self.status_code >= 400:
            response = requests.Response()
            response.status_code = self.status_code
            raise requests.HTTPError(response=response)

    def iter_content(self, chunk_size):
        yield self.content


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error

    def get(self, url, **kwargs):
        if self.error is not None:
            raise self.error
        return self.response


class FakeS3Client:
    def upload_file(self, local_file_path, bucket, object_name):
        return None


@pytest.fixture(autouse=True)
def mock_bronze_upload(monkeypatch):
    monkeypatch.setenv("MINIO_ROOT_USER", "test-user")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "test-password")
    monkeypatch.setattr(
        download,
        "create_s3_client",
        lambda *args, **kwargs: FakeS3Client(),
    )


def test_download_writes_workbook_and_provenance_metadata(tmp_path):
    content = make_xlsx_bytes()
    session = FakeSession(FakeResponse(content))

    data_path, metadata_path = download.download_dataset(
        "ons-population",
        output_dir=tmp_path,
        session=session,
    )

    assert data_path.read_bytes() == content
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["dataset_id"] == "ons-population"
    assert metadata["publisher"] == "Office for National Statistics"
    assert metadata["file_size_bytes"] == len(content)
    assert metadata["sha256"] == hashlib.sha256(content).hexdigest()
    assert metadata["retrieved_at_utc"].endswith("Z")
    assert not list(tmp_path.glob("*.part"))


def test_download_uploads_workbook_and_metadata_to_bronze(tmp_path, monkeypatch):
    uploaded = []
    monkeypatch.setenv("MINIO_ROOT_USER", "test-user")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "test-password")
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://minio:9000")
    monkeypatch.setattr(
        download,
        "create_s3_client",
        lambda *args, **kwargs: type(
            "FakeS3Client",
            (),
            {"upload_file": lambda self, *upload_args: uploaded.append(upload_args)},
        )(),
    )

    data_path, metadata_path = download.download_dataset(
        "ons-population",
        output_dir=tmp_path,
        session=FakeSession(FakeResponse(make_xlsx_bytes())),
    )

    assert uploaded == [
        (str(data_path), "bronze", f"ons/{data_path.name}"),
        (str(metadata_path), "bronze", f"ons/{metadata_path.name}"),
    ]


def test_download_fails_when_bronze_credentials_are_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("MINIO_ROOT_USER", raising=False)
    monkeypatch.delenv("MINIO_ROOT_PASSWORD", raising=False)
    monkeypatch.setattr(download, "create_s3_client", object_storage.create_s3_client)

    with pytest.raises(download.ExtractionError, match="MinIO credentials are required"):
        download.download_dataset(
            "ons-population",
            output_dir=tmp_path,
            session=FakeSession(FakeResponse(make_xlsx_bytes())),
        )


def test_invalid_workbook_does_not_replace_existing_raw_file(tmp_path):
    data_path = tmp_path / download.DATASETS["ons-population"].filename
    original = b"previous valid raw file"
    data_path.write_bytes(original)
    session = FakeSession(FakeResponse(b"not an Excel workbook"))

    with pytest.raises(download.ExtractionError, match="not a valid Excel workbook"):
        download.download_dataset(
            "ons-population",
            output_dir=tmp_path,
            session=session,
        )

    assert data_path.read_bytes() == original
    assert not list(tmp_path.glob("*.part"))


def test_http_error_is_reported_without_leaving_partial_files(tmp_path):
    session = FakeSession(FakeResponse(b"", status_code=404))

    with pytest.raises(download.ExtractionError, match="HTTP 404"):
        download.download_dataset(
            "home-office-asylum",
            output_dir=tmp_path,
            session=session,
        )

    assert list(tmp_path.iterdir()) == []


def test_raw_validation_checks_workbook_and_extraction_metadata(tmp_path):
    download.download_dataset(
        "ons-population",
        output_dir=tmp_path,
        session=FakeSession(FakeResponse(make_xlsx_bytes())),
    )

    validated = validate.validate_dataset("ons-population", tmp_path)

    assert validated == tmp_path / download.DATASETS["ons-population"].filename


def test_raw_validation_rejects_a_workbook_changed_after_extraction(tmp_path):
    workbook_path, _ = download.download_dataset(
        "ons-population",
        output_dir=tmp_path,
        session=FakeSession(FakeResponse(make_xlsx_bytes())),
    )
    workbook_path.write_bytes(b"modified")

    with pytest.raises(validate.ValidationError, match="checksum"):
        validate.validate_dataset("ons-population", tmp_path)
