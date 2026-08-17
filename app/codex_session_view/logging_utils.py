from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler

from .paths import Paths


def configure_logging(paths: Paths, name: str = "codex_session_view") -> logging.Logger:
    paths.ensure_data_dirs()
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        paths.logs / "application.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def log_exception(logger: logging.Logger, event: str, thread_id: str | None, exc: BaseException) -> None:
    logger.error(
        json.dumps(
            {
                "event": event,
                "thread_id": thread_id,
                "error_type": type(exc).__name__,
                "detail": str(exc),
            },
            ensure_ascii=False,
        ),
        exc_info=True,
    )
