from __future__ import annotations

import re
from typing import Iterable

from core.cache import file_signature
from core.prompts import TRIGGER_PATH, load_all_triggers


class TriggerRegistry:
    """Registry gabungan semua trigger karakter untuk deteksi lintas-bot."""

    def __init__(self, base_names: Iterable[str]) -> None:
        self._base_names = [n.strip() for n in base_names if n and n.strip()]
        self._signature: tuple[int, int] | None = None
        self._initialized = False
        self._names: list[str] = []
        self._patterns: list[re.Pattern[str]] = []
        self.refresh()

    def refresh(self) -> None:
        signature = file_signature(TRIGGER_PATH)
        if self._initialized and signature == self._signature:
            return

        self._signature = signature
        self._initialized = True
        names = list(dict.fromkeys(self._base_names + load_all_triggers()))
        self._names = names
        self._patterns = [
            re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", flags=re.IGNORECASE)
            for name in names
        ]

    def matches(self, text: str) -> bool:
        self.refresh()
        return any(pattern.search(text) for pattern in self._patterns)

    def other_names_mentioned(self, text: str, own_names: Iterable[str]) -> list[str]:
        """Kembalikan nama karakter lain (trigger) yang disebut dalam teks."""
        self.refresh()
        own = {str(name).strip().lower() for name in (own_names or []) if name}
        found: list[str] = []
        seen: set[str] = set()
        teks = text or ""
        for name, pattern in zip(self._names, self._patterns):
            key = name.lower()
            if key in own or key in seen:
                continue
            if pattern.search(teks):
                seen.add(key)
                found.append(name)
        return found
