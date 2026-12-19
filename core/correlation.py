from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator, Optional

_correlation_id: ContextVar[Optional[str]] = ContextVar(
    "rp_correlation_id", default=None
)


def new_correlation_id() -> str:
    """Buat id pendek untuk menautkan satu pesan Discord -> bridge -> balasan."""
    return uuid.uuid4().hex[:12]


def get_correlation_id() -> Optional[str]:
    return _correlation_id.get()


def set_correlation_id(value: Optional[str]) -> Any:
    return _correlation_id.set(value or None)


def reset_correlation_id(token: Any) -> None:
    _correlation_id.reset(token)


@contextmanager
def correlation_scope(value: Optional[str] = None) -> Iterator[str]:
    """Pakai correlation id tertentu (atau buat baru) selama blok berjalan."""
    cid = value or new_correlation_id()
    token = _correlation_id.set(cid)
    try:
        yield cid
    finally:
        _correlation_id.reset(token)
