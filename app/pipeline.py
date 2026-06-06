from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import OUTPUT_DIR, WORK_DIR
from app.database import SessionLocal
from app.logging_utils import append_job_file_log, create_log
from app.models import VideoJob

try:
    import whisper  # type: ignore
except ImportError:
    whisper = None


@dataclass(frozen=True)
class PipelineArtifacts:
    workdir: Path
    original_video: Path
    transcript_txt: Path
    transcript_timestamped_txt: Path
    subtitle_srt: Path
    output_video: Path


@dataclass(frozen=True)
class MediaInfo:
    metadata: dict[str, Any]
    has_audio: bool
    has_video: bool
    duration: float


class JobLogger:
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id

    def log(self, message: str, level: str = "INFO") -> None:
        create_log(self.job_id, "pipeline", level, message)
        append_job_file_log(self.job_id, level, message)


def artifacts_for(job: VideoJob) -> PipelineArtifacts:
    workdir = WORK_DIR / job.id
    base_name = Path(job.stored_filename).stem
    return PipelineArtifacts(
        workdir=workdir,
        original_video=workdir / f"{base_name}_video_original.mp4",
        transcript_txt=workdir / f"{base_name}_transcricao.txt",
        transcript_timestamped_txt=workdir / f"{base_name}_transcricao_com_tempo.txt",
        subtitle_srt=workdir / f"{base_name}_legenda.srt",
        output_video=OUTPUT_DIR / f"{base_name}_com_legenda.mp4",
    )


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def format_txt_timestamp(seconds: float) -> str:
    milliseconds = int(round(seconds * 1000))
    hours = milliseconds // 3_600_000
    milliseconds %= 3_600_000
    minutes = milliseconds // 60_000
    milliseconds %= 60_000
    secs = milliseconds // 1000
    ms = milliseconds % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def format_srt_timestamp(seconds: float) -> str:
    return format_txt_timestamp(seconds).replace(".", ",")


def wrap_caption(text: str, max_chars: int = 42, max_lines: int = 2) -> str:
    words = normalize_text(text).split()
    if not words:
        return ""
    lines: list[str] = []
    current: list[str] = []
    current_len = 0
    for word in words:
        proposed_len = current_len + len(word) + (1 if current else 0)
        if current and proposed_len > max_chars and len(lines) < max_lines - 1:
            lines.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len = proposed_len
    if current:
        lines.append(" ".join(current))
    return "\n".join(lines)


def run_command(command: list[str], logger: JobLogger, check: bool = True) -> subprocess.CompletedProcess[str]:
    logger.log(f"Executando comando externo: {' '.join(command)}", "DEBUG")
    started = time.perf_counter()
    proc = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    elapsed = time.perf_counter() - started
    logger.log(f"Comando finalizado em {elapsed:.2f}s com código {proc.returncode}", "DEBUG")
    if proc.stdout.strip():
        logger.log(f"stdout: {proc.stdout.strip()}", "DEBUG")
    if proc.stderr.strip():
        logger.log(f"stderr: {proc.stderr.strip()}", "DEBUG")
    if check and proc.returncode != 0:
        raise RuntimeError(f"Comando falhou com código {proc.returncode}: {' '.join(command)}")
    return proc


def find_executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise FileNotFoundError(f"{name} não encontrado no PATH. Instale o FFmpeg e tente novamente.")
    return path


def inspect_media(ffprobe: str, input_file: Path, logger: JobLogger) -> MediaInfo:
    logger.log("Inspecionando metadados do arquivo com ffprobe.")
    result = run_command(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=index,codec_type,codec_name,width,height",
            "-of",
            "json",
            str(input_file),
        ],
        logger,
    )
    metadata = json.loads(result.stdout)
    streams = metadata.get("streams", [])
    has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
    has_video = any(stream.get("codec_type") == "video" for stream in streams)
    duration = get_duration(metadata)
    logger.log(f"Streams detectados: vídeo={has_video} | áudio={has_audio} | duração={duration:.3f}s")
    return MediaInfo(metadata=metadata, has_audio=has_audio, has_video=has_video, duration=duration)


def validate_input_media(media: MediaInfo) -> None:
    if not media.has_audio:
        raise ValueError("O arquivo enviado não possui stream de áudio para transcrição.")
    if media.duration <= 0:
        raise ValueError("Não foi possível detectar uma duração válida.")


def get_duration(metadata: dict[str, Any]) -> float:
    try:
        return float(metadata.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        return 0.0


def transcribe_with_whisper(input_file: Path, model_name: str, language: str, logger: JobLogger) -> dict[str, Any]:
    if whisper is None:
        raise ImportError("Pacote openai-whisper não está instalado. Instale com: pip install openai-whisper")

    logger.log(f"Carregando modelo Whisper: {model_name}")
    started = time.perf_counter()
    model = whisper.load_model(model_name)  # type: ignore[union-attr]
    logger.log(f"Modelo Whisper carregado em {time.perf_counter() - started:.2f}s")

    logger.log("Iniciando transcrição do áudio com Whisper.")
    started = time.perf_counter()
    result = model.transcribe(str(input_file), language=language, task="transcribe", verbose=False, fp16=False)
    elapsed = time.perf_counter() - started
    segments = result.get("segments", []) or []
    text = normalize_text(result.get("text", ""))
    logger.log(f"Transcrição concluída em {timedelta(seconds=int(elapsed))}")
    logger.log(f"Segmentos gerados: {len(segments)} | caracteres transcritos: {len(text)}")
    if not segments:
        raise RuntimeError("Whisper não retornou segmentos de transcrição.")
    return result


def write_transcript_files(result: dict[str, Any], artifacts: PipelineArtifacts, logger: JobLogger) -> None:
    plain_text = normalize_text(result.get("text", ""))
    artifacts.transcript_txt.write_text(plain_text + "\n", encoding="utf-8")
    with artifacts.transcript_timestamped_txt.open("w", encoding="utf-8") as file:
        for segment in result.get("segments", []) or []:
            start = float(segment.get("start", 0.0))
            end = float(segment.get("end", start))
            text = normalize_text(segment.get("text", ""))
            if text:
                file.write(f"[{format_txt_timestamp(start)} - {format_txt_timestamp(end)}] {text}\n")
    logger.log("Arquivos de transcrição textual gerados.")


def write_srt(result: dict[str, Any], artifacts: PipelineArtifacts, logger: JobLogger) -> int:
    count = 0
    last_end = 0.0
    with artifacts.subtitle_srt.open("w", encoding="utf-8") as file:
        for segment in result.get("segments", []) or []:
            text = wrap_caption(segment.get("text", ""))
            if not text:
                continue
            start = max(float(segment.get("start", 0.0)), last_end)
            end = float(segment.get("end", start + 1.0))
            if end <= start:
                end = start + 1.0
            count += 1
            file.write(f"{count}\n")
            file.write(f"{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}\n")
            file.write(f"{text}\n\n")
            last_end = end
    if count == 0:
        raise RuntimeError("Nenhum bloco de legenda foi gerado.")
    logger.log(f"Legenda SRT gerada com {count} blocos.")
    return count


def escape_filter_path(path: Path) -> str:
    value = str(path.resolve())
    value = value.replace("\\", "\\\\")
    value = value.replace(":", "\\:")
    value = value.replace("'", "\\'")
    return value


def build_force_style() -> str:
    return ",".join(
        [
            "FontName=Arial",
            "FontSize=36",
            "PrimaryColour=&H00FFFFFF",
            "OutlineColour=&H00000000",
            "BorderStyle=1",
            "Outline=2",
            "Shadow=1",
            "Alignment=2",
            "MarginV=70",
        ]
    )


def build_burn_command(ffmpeg: str, input_file: Path, artifacts: PipelineArtifacts) -> list[str]:
    subtitle_filter = f"subtitles='{escape_filter_path(artifacts.subtitle_srt)}':force_style='{build_force_style()}'"
    return [
        ffmpeg,
        "-y",
        "-i",
        str(input_file),
        "-vf",
        subtitle_filter,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(artifacts.output_video),
    ]


def build_audio_to_video_command(
    ffmpeg: str,
    input_file: Path,
    artifacts: PipelineArtifacts,
    duration: float,
    audio_codec: str = "copy",
) -> list[str]:
    command = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=1920x1080:r=30",
        "-i",
        str(input_file),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        audio_codec,
    ]
    if audio_codec == "aac":
        command.extend(["-b:a", "160k"])
    command.extend(["-shortest", "-t", f"{duration:.3f}", "-movflags", "+faststart", str(artifacts.original_video)])
    return command


def convert_audio_to_original_video(
    ffmpeg: str,
    ffprobe: str,
    input_file: Path,
    artifacts: PipelineArtifacts,
    media: MediaInfo,
    logger: JobLogger,
) -> tuple[Path, MediaInfo]:
    logger.log("Entrada sem stream de vídeo. Convertendo áudio para vídeo original intermediário via FFmpeg.")
    logger.log(f"Vídeo original intermediário: {artifacts.original_video}")
    command = build_audio_to_video_command(ffmpeg, input_file, artifacts, media.duration)
    try:
        run_command(command, logger)
    except RuntimeError:
        logger.log("Falha ao copiar áudio para o vídeo intermediário. Tentando converter áudio para AAC.", "WARNING")
        fallback = build_audio_to_video_command(ffmpeg, input_file, artifacts, media.duration, audio_codec="aac")
        run_command(fallback, logger)
    converted_media = inspect_media(ffprobe, artifacts.original_video, logger)
    if not converted_media.has_audio or not converted_media.has_video:
        raise RuntimeError(
            f"Vídeo original intermediário inválido. vídeo={converted_media.has_video}, áudio={converted_media.has_audio}"
        )
    logger.log("Conversão áudio -> vídeo original intermediário concluída com sucesso.")
    return artifacts.original_video, converted_media


def prepare_original_video(
    ffmpeg: str,
    ffprobe: str,
    input_file: Path,
    artifacts: PipelineArtifacts,
    media: MediaInfo,
    logger: JobLogger,
) -> tuple[Path, MediaInfo]:
    if media.has_video:
        logger.log("Entrada já possui stream de vídeo. Usando arquivo enviado como vídeo original.")
        return input_file, media
    return convert_audio_to_original_video(ffmpeg, ffprobe, input_file, artifacts, media, logger)


def burn_subtitles(ffmpeg: str, original_video: Path, artifacts: PipelineArtifacts, logger: JobLogger) -> None:
    logger.log("Gerando vídeo final com legenda queimada sobre o vídeo original.")
    command = build_burn_command(ffmpeg, original_video, artifacts)
    try:
        run_command(command, logger)
    except RuntimeError:
        logger.log("Falha ao copiar áudio original. Tentando gerar saída final com áudio AAC.", "WARNING")
        fallback = command.copy()
        audio_index = fallback.index("-c:a") + 1
        fallback[audio_index] = "aac"
        fallback.insert(audio_index + 1, "-b:a")
        fallback.insert(audio_index + 2, "160k")
        run_command(fallback, logger)
    logger.log("Vídeo final gerado com sucesso.")


def validate_output(ffprobe: str, artifacts: PipelineArtifacts, logger: JobLogger) -> None:
    if not artifacts.output_video.exists() or artifacts.output_video.stat().st_size == 0:
        raise RuntimeError("Arquivo final não foi criado ou está vazio.")
    media = inspect_media(ffprobe, artifacts.output_video, logger)
    if not media.has_audio or not media.has_video:
        raise RuntimeError(f"Arquivo final inválido. vídeo={media.has_video}, áudio={media.has_audio}")
    logger.log(f"Arquivo final validado: {artifacts.output_video.name}")


def run_video_pipeline(job_id: str, model_name: str = "small", language: str = "Portuguese") -> None:
    db: Session = SessionLocal()
    logger = JobLogger(job_id)
    started = time.perf_counter()
    try:
        job = db.get(VideoJob, job_id)
        if job is None:
            raise RuntimeError(f"Job não encontrado: {job_id}")

        artifacts = artifacts_for(job)
        artifacts.workdir.mkdir(parents=True, exist_ok=True)

        job.status = "processing"
        job.updated_at = datetime.utcnow()
        db.commit()
        logger.log("==== Início do pipeline Whisper + SRT + vídeo original legendado ====")

        ffmpeg = find_executable("ffmpeg")
        ffprobe = find_executable("ffprobe")
        input_file = Path(job.upload_path)

        media = inspect_media(ffprobe, input_file, logger)
        validate_input_media(media)
        original_video, _ = prepare_original_video(ffmpeg, ffprobe, input_file, artifacts, media, logger)
        result = transcribe_with_whisper(input_file, model_name, language, logger)

        logger.log("Gerando TXT e SRT em paralelo.")
        with ThreadPoolExecutor(max_workers=2) as executor:
            transcript_future = executor.submit(write_transcript_files, result, artifacts, logger)
            srt_future = executor.submit(write_srt, result, artifacts, logger)
            transcript_future.result()
            srt_future.result()

        burn_subtitles(ffmpeg, original_video, artifacts, logger)
        validate_output(ffprobe, artifacts, logger)

        job.output_path = str(artifacts.output_video)
        job.transcript_path = str(artifacts.transcript_txt)
        job.subtitle_path = str(artifacts.subtitle_srt)
        job.status = "completed"
        job.completed_at = datetime.utcnow()
        job.updated_at = datetime.utcnow()
        db.commit()
        logger.log(f"Tempo total do pipeline: {timedelta(seconds=int(time.perf_counter() - started))}")
        logger.log("==== Pipeline finalizado com sucesso ====")
    except Exception as exc:
        db.rollback()
        job = db.get(VideoJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error_message = str(exc)
            job.updated_at = datetime.utcnow()
            db.commit()
        logger.log(f"Falha crítica no pipeline: {exc}", "ERROR")
    finally:
        db.close()
