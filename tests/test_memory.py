from types import SimpleNamespace

from commands.session_commands import handle_profile
from core import memory


def test_parse_dan_format_topik_backward_compatible():
    raw = "Memori lama tanpa topik."
    topics, legacy = memory.parse_topics(raw)
    assert topics == [] and legacy == raw
    text = memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    assert "[TOPIC: Kafe]" in text and "[/TOPIC]" in text
    assert memory.memory_topic_count(text) == 1


def test_summarize_memory_text_membatasi_dan_idempoten():
    raw = "Fakta penting. " * 2000
    result = memory.summarize_memory_text(raw, max_chars=600)
    assert len(result) <= 600
    assert "[TOPIC:" in result
    assert memory.summarize_memory_text(result, max_chars=600) == result


def test_merge_topic_updates_idempoten():
    base = memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    once = memory.merge_topic_updates(base, [("Kafe", "Seika suka teh.")], max_chars=600)
    twice = memory.merge_topic_updates(once, [("Kafe", "Seika suka teh.")], max_chars=600)
    assert once == twice
    assert "Seika suka teh." in once


def test_summarize_memory_text_mempertahankan_fakta_terbaru():
    raw = "Fakta lama tentang kafe. " * 80 + "FAKTA_TERBARU_PENTING"
    result = memory.summarize_memory_text(raw, max_chars=300)
    assert len(result) <= 300
    assert "FAKTA_TERBARU_PENTING" in result


def test_merge_topic_updates_mempertahankan_update_terbaru():
    base = memory.format_topics(
        [memory.TopicMemory("Kafe", "Fakta lama tentang kafe. " * 80)]
    )
    merged = memory.merge_topic_updates(
        base, [("Kafe", "FAKTA_TERBARU_PENTING")], max_chars=300
    )
    assert len(merged) <= 300
    assert "FAKTA_TERBARU_PENTING" in merged


def test_format_memory_context_kosong_dan_isi():
    assert memory.format_memory_context("") == ""
    ctx = memory.format_memory_context(
        memory.format_topics([memory.TopicMemory("Kafe", "Seika suka teh.")])
    )
    assert "[MEMORI JANGKA PANJANG]" in ctx and "Kafe" in ctx


class _Msg:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_profile_menampilkan_jumlah_topik(tmp_path):
    png = tmp_path / "char.png"
    png.write_bytes(b"x")
    topic_text = "[TOPIC: Kafe]\nSeika suka teh.\n[/TOPIC]"

    class _Session:
        state = {}
        mood = "Netral"

        async def memory(self):
            return topic_text

    bot = SimpleNamespace(
        card={"name": "Seika", "description": "d", "lorebook": []},
        trigger_names=[],
        session=_Session(),
        png_path=str(png),
    )
    msg = _Msg()
    await handle_profile(bot, msg, "Ayu")
    embed = msg.replies[-1][1]["embed"]
    field = next(f for f in embed.fields if f.name == "Memori AI")
    assert "1 topik" in field.value
