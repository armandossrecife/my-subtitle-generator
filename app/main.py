from __future__ import annotations

from contextlib import asynccontextmanager
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from time import sleep

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import (
    ALLOWED_INPUT_EXTENSIONS,
    DEFAULT_LANGUAGE,
    DEFAULT_WHISPER_MODEL,
    OUTPUT_DIR,
    STATIC_DIR,
    UPLOAD_DIR,
    ensure_directories,
)
from app.database import SessionLocal, get_db, init_database
from app.logging_utils import configure_application_logger, create_log
from app.models import DownloadRecord, ProcessingLog, VideoJob
from app.pipeline import artifacts_for, run_video_pipeline
from app.schemas import DownloadRecordOut, FrontendLogIn, ProcessRequest, ProcessingLogOut, VideoJobOut


ensure_directories()
app_logger = configure_application_logger()
pipeline_executor = ThreadPoolExecutor(max_workers=2)


def log_startup_event(level: str, message: str) -> None:
    getattr(app_logger, level.lower())(message)
    try:
        create_log(None, "startup", level, message)
    except Exception as exc:
        app_logger.error("Não foi possível persistir log de startup no SQLite: %s", exc)


def check_python_package(import_name: str, package_name: str) -> None:
    spec = importlib.util.find_spec(import_name)
    if spec is None:
        raise RuntimeError(
            f"Pacote {package_name} não está instalado no ambiente ativo. "
            "Execute ./run.sh para sincronizar as dependências com uv."
        )
    log_startup_event("INFO", f"Pacote Python disponível: {package_name} ({spec.origin})")


def check_executable(name: str) -> None:
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"Dependência externa não encontrada no PATH: {name}")
    log_startup_event("INFO", f"Dependência externa disponível: {name} ({path})")


@asynccontextmanager
async def lifespan(_: FastAPI):
    strict_startup = os.getenv("PIPELINE_STRICT_STARTUP", "0") == "1"
    log_startup_event("INFO", "==== Início da inicialização FastAPI ====")
    log_startup_event("INFO", f"Modo de checagem estrita: {strict_startup}")
    try:
        ensure_directories()
        log_startup_event("INFO", "Diretórios da aplicação verificados/criados.")
        init_database()
        log_startup_event("INFO", "Banco SQLite inicializado e tabelas verificadas.")
        check_executable("ffmpeg")
        check_executable("ffprobe")
        check_python_package("whisper", "openai-whisper")
        log_startup_event("INFO", "Executor de pipeline pronto para receber jobs.")
        log_startup_event("INFO", "==== Inicialização FastAPI concluída com sucesso ====")
    except Exception as exc:
        log_startup_event("ERROR", f"Erro durante a inicialização FastAPI: {exc}")
        if strict_startup:
            raise
    yield
    log_startup_event("INFO", "Aplicação FastAPI finalizada.")


app = FastAPI(title="Pipeline Legenda Video", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "video.mp4"


def format_sse(data: str) -> str:
    return f"data: {data}\n\n"


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = datetime.utcnow()
    response = await call_next(request)
    elapsed_ms = (datetime.utcnow() - started).total_seconds() * 1000
    message = f"{request.method} {request.url.path} -> {response.status_code} ({elapsed_ms:.1f}ms)"
    app_logger.info(message)
    create_log(None, "backend", "INFO", message)
    return response


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    index_path = STATIC_DIR / "index.html"
    return index_path.read_text(encoding="utf-8")


@app.post("/api/upload", response_model=VideoJobOut)
async def upload_video(file: UploadFile = File(...), db: Session = Depends(get_db)) -> VideoJob:
    original_name = sanitize_filename(file.filename or "video.mp4")
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_INPUT_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Envie um arquivo de vídeo .mp4 ou áudio suportado.")

    content_type = file.content_type or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    if not (content_type.startswith("video/") or content_type.startswith("audio/")):
        app_logger.warning("Upload com MIME type inesperado: %s", content_type)

    job_id = str(uuid.uuid4())
    stored_filename = f"{job_id}_{original_name}"
    upload_path = UPLOAD_DIR / stored_filename
    size = 0
    with upload_path.open("wb") as destination:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            destination.write(chunk)

    if size == 0:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Arquivo vazio.")

    job = VideoJob(
        id=job_id,
        original_filename=original_name,
        stored_filename=stored_filename,
        mime_type=content_type,
        file_size=size,
        upload_path=str(upload_path),
        status="uploaded",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    create_log(job.id, "backend", "INFO", f"Upload concluído: {original_name} ({size} bytes)", db)
    return job


@app.post("/api/videos/{job_id}/process", response_model=VideoJobOut)
def start_processing(job_id: str, payload: ProcessRequest, db: Session = Depends(get_db)) -> VideoJob:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    if job.status == "processing":
        raise HTTPException(status_code=409, detail="Este vídeo já está em processamento.")

    model_name = payload.model or DEFAULT_WHISPER_MODEL
    language = payload.language or DEFAULT_LANGUAGE
    job.status = "queued"
    job.error_message = None
    job.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(job)
    create_log(job.id, "backend", "INFO", f"Processamento enfileirado com modelo={model_name}, idioma={language}", db)
    pipeline_executor.submit(run_video_pipeline, job.id, model_name, language)
    return job


@app.get("/api/videos", response_model=list[VideoJobOut])
def list_videos(db: Session = Depends(get_db)) -> list[VideoJob]:
    return list(db.scalars(select(VideoJob).order_by(desc(VideoJob.created_at))).all())


@app.get("/api/videos/{job_id}", response_model=VideoJobOut)
def get_video(job_id: str, db: Session = Depends(get_db)) -> VideoJob:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    return job


@app.get("/api/videos/{job_id}/logs", response_model=list[ProcessingLogOut])
def get_logs(job_id: str, after_id: int = 0, db: Session = Depends(get_db)) -> list[ProcessingLog]:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    query = (
        select(ProcessingLog)
        .where(ProcessingLog.job_id == job_id, ProcessingLog.id > after_id)
        .order_by(ProcessingLog.id)
    )
    return list(db.scalars(query).all())


@app.get("/api/videos/{job_id}/logs/stream")
def stream_logs(job_id: str) -> StreamingResponse:
    def event_stream():
        last_id = 0
        while True:
            with SessionLocal() as db:
                job = db.get(VideoJob, job_id)
                if job is None:
                    yield format_sse('{"level":"ERROR","message":"Vídeo não encontrado."}')
                    break
                rows = list(
                    db.scalars(
                        select(ProcessingLog)
                        .where(ProcessingLog.job_id == job_id, ProcessingLog.id > last_id)
                        .order_by(ProcessingLog.id)
                    ).all()
                )
                for row in rows:
                    last_id = row.id
                    payload = json.dumps(
                        {
                            "id": row.id,
                            "level": row.level,
                            "source": row.source,
                            "message": row.message,
                            "created_at": row.created_at.isoformat(),
                        },
                        ensure_ascii=False,
                    )
                    yield format_sse(payload)
                if job.status in {"completed", "failed"} and not rows:
                    break
            sleep(1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/frontend/log", status_code=204)
def receive_frontend_log(payload: FrontendLogIn, db: Session = Depends(get_db)) -> None:
    create_log(payload.job_id, "frontend", payload.level, payload.message, db)


@app.get("/api/downloads", response_model=list[DownloadRecordOut])
def list_downloads(db: Session = Depends(get_db)) -> list[DownloadRecord]:
    query = select(DownloadRecord).order_by(desc(DownloadRecord.downloaded_at))
    return list(db.scalars(query).all())


@app.get("/api/videos/{job_id}/download")
def download_video(job_id: str, db: Session = Depends(get_db)) -> FileResponse:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    if job.status != "completed" or not job.output_path:
        raise HTTPException(status_code=409, detail="Vídeo ainda não foi concluído.")

    output_path = Path(job.output_path)
    if not output_path.exists() or not output_path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo de saída não encontrado.")
    if OUTPUT_DIR not in output_path.resolve().parents:
        raise HTTPException(status_code=403, detail="Caminho de saída inválido.")

    record = DownloadRecord(
        job_id=job.id,
        original_filename=job.original_filename,
        output_filename=output_path.name,
    )
    db.add(record)
    db.commit()
    create_log(job.id, "backend", "INFO", f"Download solicitado: {output_path.name}", db)
    return FileResponse(output_path, media_type="video/mp4", filename=output_path.name)


def ensure_completed_job(job_id: str, db: Session) -> VideoJob:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    if job.status != "completed":
        raise HTTPException(status_code=409, detail="Artefatos disponíveis apenas após conclusão do processamento.")
    return job


def ensure_work_artifact(path: Path, workdir: Path) -> Path:
    resolved_path = path.resolve()
    resolved_workdir = workdir.resolve()
    if not resolved_path.exists() or not resolved_path.is_file():
        raise HTTPException(status_code=404, detail="Artefato não encontrado.")
    if resolved_workdir not in resolved_path.parents:
        raise HTTPException(status_code=403, detail="Caminho de artefato inválido.")
    return resolved_path


@app.get("/api/videos/{job_id}/subtitle/download")
def download_subtitle(job_id: str, db: Session = Depends(get_db)) -> FileResponse:
    job = ensure_completed_job(job_id, db)
    artifacts = artifacts_for(job)
    subtitle_path = Path(job.subtitle_path) if job.subtitle_path else artifacts.subtitle_srt
    resolved_path = ensure_work_artifact(subtitle_path, artifacts.workdir)
    create_log(job.id, "backend", "INFO", f"Download de legenda solicitado: {resolved_path.name}", db)
    return FileResponse(resolved_path, media_type="application/x-subrip", filename=resolved_path.name)


@app.get("/api/videos/{job_id}/transcript-timed/download")
def download_timed_transcript(job_id: str, db: Session = Depends(get_db)) -> FileResponse:
    job = ensure_completed_job(job_id, db)
    artifacts = artifacts_for(job)
    resolved_path = ensure_work_artifact(artifacts.transcript_timestamped_txt, artifacts.workdir)
    create_log(job.id, "backend", "INFO", f"Download de transcrição com tempo solicitado: {resolved_path.name}", db)
    return FileResponse(resolved_path, media_type="text/plain", filename=resolved_path.name)
