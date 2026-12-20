"""Memori jangka panjang berbasis topik.

Format blok:
    [TOPIC: nama topik]
    isi ringkasan
    [/TOPIC]

Memori lama yang tidak berstruktur tetap didukung (legacy) dan otomatis
dikelompokkan ke topik "Umum" saat diringkas/dinormalisasi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from core.config import MAX_MEMORY_CHARS

TOPIC_PATTERN = re.compile(
    r"\[TOPIC:\s*(?P<name>[^\]]+?)\]\s*(?P<body>.*?)\s*\[/TOPIC\]",
    re.DOTALL,
)
MEMORY_CONTEXT_HEADER = "[MEMORI JANGKA PANJANG]"
DEFAULT_TOPIC_NAME = "Umum"
TOPIC_BUDGET_RATIO = 0.7
_MIN_TOPIC_BODY = 12


@dataclass(frozen=True)
class TopicMemory:
    name: str
    content: str


def _normalize_name(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    return cleaned[:60] or DEFAULT_TOPIC_NAME


def _normalize_content(content: str) -> str:
    text = str(content or "").strip()
    if not text:
        return ""
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def parse_topics(memory_text: str) -> tuple[list[TopicMemory], str]:
    """Pisahkan memori menjadi daftar topik dan sisa teks legacy."""
    raw = str(memory_text or "").strip()
    if not raw:
        return [], ""

    topics: list[TopicMemory] = []
    index_by_name: dict[str, int] = {}
    for match in TOPIC_PATTERN.finditer(raw):
        name = _normalize_name(match.group("name"))
        body = _normalize_content(match.group("body"))
        if not body:
            continue
        key = name.casefold()
        if key in index_by_name:
            idx = index_by_name[key]
            existing = topics[idx]
            if body.casefold() not in existing.content.casefold():
                merged = f"{existing.content}\n{body}".strip()
                topics[idx] = TopicMemory(existing.name, merged)
        else:
            index_by_name[key] = len(topics)
            topics.append(TopicMemory(name, body))

    legacy = TOPIC_PATTERN.sub("", raw).strip()
    legacy = re.sub(r"\n{3,}", "\n\n", legacy).strip()
    return topics, legacy


def format_topics(topics: list[TopicMemory], legacy: str = "") -> str:
    """Format daftar topik (+ teks legacy) menjadi blok memori."""
    blocks: list[str] = []
    for topic in topics:
        name = _normalize_name(topic.name)
        content = _normalize_content(topic.content)
        if not content:
            continue
        blocks.append(f"[TOPIC: {name}]\n{content}\n[/TOPIC]")
    legacy_clean = _normalize_content(legacy)
    if legacy_clean:
        blocks.append(legacy_clean)
    return "\n\n".join(blocks).strip()


def memory_topic_count(memory_text: str) -> int:
    topics, _ = parse_topics(memory_text)
    return len(topics)


def _truncate(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[-limit:]
    # Simpan bagian akhir (fakta terbaru) agar ringkasan tidak membuang update
    # terakhir saat memori dipadatkan.
    return "..." + text[-(limit - 3):].lstrip()


def _fold_legacy_into_topics(
    topics: list[TopicMemory], legacy: str
) -> list[TopicMemory]:
    legacy_clean = _normalize_content(legacy)
    if not legacy_clean:
        return topics
    result = list(topics)
    for idx, topic in enumerate(result):
        if topic.name.casefold() == DEFAULT_TOPIC_NAME.casefold():
            if legacy_clean.casefold() not in topic.content.casefold():
                result[idx] = TopicMemory(
                    topic.name, f"{topic.content}\n{legacy_clean}".strip()
                )
            return result
    result.append(TopicMemory(DEFAULT_TOPIC_NAME, legacy_clean))
    return result


def _fit_to_budget(
    topics: list[TopicMemory], legacy: str, max_chars: int
) -> str:
    max_chars = max(1, int(max_chars))
    work = [
        TopicMemory(_normalize_name(t.name), _normalize_content(t.content))
        for t in topics
        if _normalize_content(t.content)
    ]
    legacy_clean = _normalize_content(legacy)
    text = format_topics(work, legacy_clean)
    if len(text) <= max_chars:
        return text

    # Trim isi topik terpanjang dulu agar nama topik tetap dipertahankan.
    for _ in range(10000):
        text = format_topics(work, legacy_clean)
        if len(text) <= max_chars:
            return text
        if not work:
            break
        overflow = len(text) - max_chars
        longest = max(range(len(work)), key=lambda i: len(work[i].content))
        current = work[longest]
        if len(current.content) <= _MIN_TOPIC_BODY:
            work.pop()
            continue
        new_limit = max(_MIN_TOPIC_BODY, len(current.content) - overflow)
        new_content = _truncate(current.content, new_limit)
        if new_content == current.content:
            new_content = _truncate(
                current.content, max(1, len(current.content) - max(1, overflow))
            )
        if new_content == current.content:
            work.pop(longest)
            continue
        work[longest] = TopicMemory(current.name, new_content)

    text = format_topics(work, legacy_clean)
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip()


def summarize_memory_text(
    raw: str, *, max_chars: int = MAX_MEMORY_CHARS
) -> str:
    """Normalisasi/ringkas memori mentah menjadi blok topik dalam batas karakter."""
    topics, legacy = parse_topics(raw)
    topics = _fold_legacy_into_topics(topics, legacy)
    if not topics:
        return ""
    return _fit_to_budget(topics, "", max_chars)


def merge_topic_updates(
    existing_text: str,
    updates: list[tuple[str, str]],
    *,
    max_chars: int = MAX_MEMORY_CHARS,
) -> str:
    """Gabungkan update topik ke memori lama secara idempoten."""
    topics, legacy = parse_topics(existing_text)
    topics = _fold_legacy_into_topics(topics, legacy)

    for raw_name, raw_content in updates or []:
        name = _normalize_name(raw_name)
        content = _normalize_content(raw_content)
        if not content:
            continue
        key = name.casefold()
        match_idx = next(
            (i for i, t in enumerate(topics) if t.name.casefold() == key), None
        )
        if match_idx is None:
            topics.append(TopicMemory(name, content))
            continue
        current = topics[match_idx]
        if content.casefold() in current.content.casefold():
            continue
        topics[match_idx] = TopicMemory(
            current.name, f"{current.content}\n{content}".strip()
        )

    if not topics:
        return ""
    return _fit_to_budget(topics, "", max_chars)


def format_memory_context(
    memory_text: str, *, max_chars: int = MAX_MEMORY_CHARS
) -> str:
    """Format memori untuk disuntik ke extra_instruction (anggaran 70%)."""
    raw = str(memory_text or "").strip()
    if not raw:
        return ""
    budget = max(1, int(int(max_chars) * TOPIC_BUDGET_RATIO))
    header = MEMORY_CONTEXT_HEADER
    available = budget - len(header) - 1
    if available <= 0:
        return header[:budget]
    body = raw
    if len(body) > available:
        body = _truncate(body, available)
    return f"{header}\n{body}"[:budget].rstrip()
