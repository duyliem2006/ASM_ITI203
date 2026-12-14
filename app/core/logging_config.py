import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.config import settings

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "app.log"
IS_VERCEL = bool(os.getenv("VERCEL"))

_CONFIGURED = False


def setup_logging() -> Path:
    """Cấu hình hệ thống logging.

    - Local: ghi đồng thời ra Console và file logs/app.log (UTF-8).
    - Vercel Serverless (read-only filesystem): chỉ ghi ra Console (stdout/stderr) để xem trên Vercel Logs.
    """
    global _CONFIGURED

    root_logger = logging.getLogger()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root_logger.setLevel(level)

    if _CONFIGURED and (
        IS_VERCEL or any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers)
    ):
        return LOG_FILE

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not IS_VERCEL and not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
        for h in root_logger.handlers
    ):
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    _CONFIGURED = True
    return LOG_FILE
