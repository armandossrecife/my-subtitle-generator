from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_index_loads():
    response = client.get("/")
    assert response.status_code == 200
    assert "Pipeline Legenda Video" in response.text


def test_upload_rejects_non_mp4(tmp_path: Path):
    response = client.post(
        "/api/upload",
        files={"file": ("sample.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
