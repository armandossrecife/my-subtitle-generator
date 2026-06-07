from pathlib import Path

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import VideoJob
from app.pipeline import artifacts_for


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


def create_completed_job_with_work_artifacts() -> str:
    response = client.post(
        "/api/upload",
        files={"file": ("artifact-source.mp3", b"audio-bytes", "audio/mpeg")},
    )
    job_id = response.json()["id"]
    with SessionLocal() as db:
        job = db.get(VideoJob, job_id)
        assert job is not None
        artifacts = artifacts_for(job)
        artifacts.workdir.mkdir(parents=True, exist_ok=True)
        artifacts.subtitle_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nTeste\n\n", encoding="utf-8")
        artifacts.transcript_timestamped_txt.write_text("[00:00:00.000 - 00:00:01.000] Teste\n", encoding="utf-8")
        job.status = "completed"
        job.subtitle_path = str(artifacts.subtitle_srt)
        db.commit()
    return job_id


def test_download_subtitle_for_completed_job():
    job_id = create_completed_job_with_work_artifacts()

    response = client.get(f"/api/videos/{job_id}/subtitle/download")

    assert response.status_code == 200
    assert "00:00:00,000 --> 00:00:01,000" in response.text


def test_download_timed_transcript_for_completed_job():
    job_id = create_completed_job_with_work_artifacts()

    response = client.get(f"/api/videos/{job_id}/transcript-timed/download")

    assert response.status_code == 200
    assert "[00:00:00.000 - 00:00:01.000] Teste" in response.text
