from __future__ import annotations

from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "videos_com_legenda"
WORK_DIR = BASE_DIR / "work"
LOG_DIR = BASE_DIR / "logs"
STATIC_DIR = BASE_DIR / "static"
DATABASE_URL = f"sqlite:///{BASE_DIR / 'pipeline_legenda_video.db'}"

ALLOWED_INPUT_EXTENSIONS = {
    ".mp4",
    ".m4a",
    ".mp3",
    ".wav",
    ".aac",
    ".flac",
    ".ogg",
    ".opus",
}
ALLOWED_VIDEO_EXTENSIONS = {".mp4"}
ALLOWED_AUDIO_EXTENSIONS = ALLOWED_INPUT_EXTENSIONS - ALLOWED_VIDEO_EXTENSIONS
DEFAULT_WHISPER_MODEL = "small"
DEFAULT_LANGUAGE = "Portuguese"


def ensure_directories() -> None:
    for directory in (UPLOAD_DIR, OUTPUT_DIR, WORK_DIR, LOG_DIR, STATIC_DIR):
        directory.mkdir(parents=True, exist_ok=True)
