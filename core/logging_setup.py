from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from core.config import LOGS_DIR


def setup_logging() -> None:
    root = logging.getLogger()
    if getattr(root, "_rp_logging_configured", False):
        return
    root.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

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
