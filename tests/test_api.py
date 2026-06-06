from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_index_loads():
    response = client.get("/")
    assert response.status_code == 200
    assert "Pipeline Legenda Video" in response.text


def test_upload_rejects_unsupported_file(tmp_path: Path):
    response = client.post(
        "/api/upload",
        files={"file": ("sample.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400


def test_upload_accepts_audio_file(tmp_path: Path):
    response = client.post(
        "/api/upload",
        files={"file": ("sample.mp3", b"audio-bytes", "audio/mpeg")},
    )
    assert response.status_code == 200
    assert response.json()["original_filename"] == "sample.mp3"
