from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import LOG_DIR
from app.database import SessionLocal
from app.models import ProcessingLog


APP_LOG_PATH = LOG_DIR / "application.log"


def configure_application_logger() -> logging.Logger:
    logger = logging.getLogger("pipeline_web_app")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler = logging.FileHandler(APP_LOG_PATH, encoding="utf-8")
    handler.setFormatter(formatter)
    handler.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    return logger


def create_log(job_id: str | None, source: str, level: str, message: str, db: Session | None = None) -> None:
    owns_session = db is None
    session = db or SessionLocal()
    try:
        session.add(
            ProcessingLog(
                job_id=job_id,
                source=source,
                level=level.upper(),
                message=message,
            )
        )
        session.commit()
    finally:
        if owns_session:
            session.close()


def append_job_file_log(job_id: str, level: str, message: str) -> None:
    path = LOG_DIR / f"{job_id}.log"
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{level.upper():<8} | {message}\n")
