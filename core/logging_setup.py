from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any

from core.config import LOG_FORMAT, LOGS_DIR
from core.correlation import get_correlation_id

# Field terstruktur yang aman ditambahkan lewat ``logger.info(..., extra={...})``.
STRUCTURED_FIELDS = (
    "event",
    "char_id",
    "chat_id",
    "channel_id",
    "message_id",
    "duration_ms",
    "status",
    "http_status",
    "error_type",
    "code",
    "verified",
    "ready",
)


class JsonLogFormatter(logging.Formatter):
    """Formatter log JSON satu baris untuk agregasi/log debugging terstruktur."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        correlation_id = get_correlation_id()
        if correlation_id:
            payload["correlation_id"] = correlation_id
        for field in STRUCTURED_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def _build_formatter() -> logging.Formatter:
    if LOG_FORMAT == "json":
        return JsonLogFormatter()
    return logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def setup_logging() -> None:
    root = logging.getLogger()
    if getattr(root, "_rp_logging_configured", False):
        return
    root.setLevel(logging.INFO)

    fmt = _build_formatter()

    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            LOGS_DIR / "bot.log",
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError:
        pass

    stream_target = sys.stdout if sys.stdout is not None else sys.stderr
    if stream_target is not None:
        stream_handler = logging.StreamHandler(stream_target)
        stream_handler.setFormatter(fmt)
        root.addHandler(stream_handler)

    for noisy in ("discord", "httpx", "httpcore", "asyncio", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    root._rp_logging_configured = True  # type: ignore[attr-defined]
