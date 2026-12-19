import json

import httpx
import pytest

from core.config import CHAT_SETTINGS, CHAT_SETTINGS_VERSION
from core.cache import FileCache
import core.prompts as prompts
from core.session import CharacterSession

CARD = {
    "name": "Seika",
    "description": "Teman {{user}}.",
    "personality": "Ramah",
    "scenario": "Di ruang kelas",
    "first_mes": "Halo {{user}}!",
    "mes_example": "",
    "lorebook": [
        {"keys": ["sihir"], "content": "{{char}} mahir sihir bersama {{user}}."},
    ],
}


def _404(method: str, path: str) -> httpx.HTTPStatusError:
    request = httpx.Request(method, f"http://bridge.test{path}")
    response = httpx.Response(404, request=request, json={"detail": "not found"})
    return httpx.HTTPStatusError("404 not found", request=request, response=response)


class FakeBridge:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.characters: dict[str, dict] = {}
        self.chats: dict[str, dict] = {}
        self.messages: dict[str, list[dict]] = {}
        self.generate_queue: list[str] = []
        self._seq = {"char": 0, "chat": 0, "lore": 0, "msg": 0}

    def _next_id(self, prefix: str) -> str:
        self._seq[prefix] += 1
        return f"{prefix}_{self._seq[prefix]}"

    def _append_message(
        self,
        chat_id: str,
        role: str,
        content: str,
        speaker: str | None = None,
    ) -> dict:
        messages = self.messages.setdefault(chat_id, [])
        message = {
            "id": self._next_id("msg"),
            "seq": len(messages) + 1,
            "role": role,
            "speaker": speaker or "",
            "content": content,
        }
        messages.append(message)
        return message

    async def buat_karakter(self, payload: dict) -> str:
        char_id = self._next_id("char")
        self.characters[char_id] = {"payload": payload, "lore": []}
        self.calls.append(("buat_karakter", char_id, payload))
        return char_id

    async def patch_karakter(self, char_id: str, payload: dict) -> None:
        self.calls.append(("patch_karakter", char_id, payload))
        if char_id not in self.characters:
            raise _404("PATCH", f"/v1/characters/{char_id}")
        self.characters[char_id]["payload"] = payload

    async def hapus_karakter(self, char_id: str) -> None:
        self.calls.append(("hapus_karakter", char_id))
        self.characters.pop(char_id, None)
        for chat_id in [k for k, v in self.chats.items() if char_id in v["character_ids"]]:
            self.chats.pop(chat_id, None)

    async def ambil_lore(self, char_id: str) -> list[dict]:
        self.calls.append(("ambil_lore", char_id))
        if char_id not in self.characters:
            raise _404("GET", f"/v1/characters/{char_id}/lore")
        return [
            {"id": l["id"], "keys": list(l["keys"]), "content": l["content"]}
            for l in self.characters[char_id]["lore"]
        ]

    async def tambah_lore(self, char_id: str, lore_items: list[dict]) -> None:
        self.calls.append(("tambah_lore", char_id, lore_items))
        if char_id not in self.characters:
            raise _404("POST", f"/v1/characters/{char_id}/lore")
        for item in lore_items:
            self.characters[char_id]["lore"].append(
                {
                    "id": self._next_id("lore"),
                    "keys": list(item["keys"]),
                    "content": item["content"],
                    "position": item.get("position", "before"),
                }
            )

    async def hapus_lore(self, lore_id: str) -> None:
        self.calls.append(("hapus_lore", lore_id))
        for character in self.characters.values():
            character["lore"] = [l for l in character["lore"] if l["id"] != lore_id]

    async def buat_chat(
        self,
        char_id: str,
        title: str,
        user_name: str,
        settings: dict | None = None,
        include_greetings: bool = True,
    ) -> str:
        self.calls.append(
            ("buat_chat", char_id, title, user_name, settings, include_greetings)
        )
        if char_id not in self.characters:
            raise _404("POST", "/v1/chats")
        chat_id = self._next_id("chat")
        self.chats[chat_id] = {
            "id": chat_id,
            "character_ids": [char_id],
            "title": title,
            "user_name": user_name,
            "settings": dict(settings or {}),
            "memory": "",
        }
        self.messages[chat_id] = []
        return chat_id

    async def ambil_chat(self, chat_id: str) -> dict | None:
        self.calls.append(("ambil_chat", chat_id))
        chat = self.chats.get(chat_id)
        return dict(chat) if chat else None

    async def daftar_pesan(self, chat_id: str, limit: int = 200) -> list[dict]:
        self.calls.append(("daftar_pesan", chat_id, limit))
        if chat_id not in self.chats:
            raise _404("GET", f"/v1/chats/{chat_id}/messages")
        return [dict(m) for m in self.messages.get(chat_id, [])[-limit:]]

    async def kirim_pesan_mentah(
        self,
        chat_id: str,
        role: str,
        content: str,
        speaker: str | None = None,
    ) -> dict:
        self.calls.append(("kirim_pesan_mentah", chat_id, role, content, speaker))
        if chat_id not in self.chats:
            raise _404("POST", f"/v1/chats/{chat_id}/messages")
        return self._append_message(chat_id, role, content, speaker)

    async def generate_balasan(
        self, chat_id: str, char_name: str, extra_instruction: str = ""
    ) -> str:
        self.calls.append(("generate_balasan", chat_id, char_name, extra_instruction))
        if chat_id not in self.chats:
            raise _404("POST", f"/v1/chats/{chat_id}/generate")
        reply = (
            self.generate_queue.pop(0)
            if self.generate_queue
            else f"balasan baru {self._seq['msg'] + 1}"
        )
        self._append_message(chat_id, "assistant", reply, char_name)
        return reply

    async def patch_chat(self, chat_id: str, payload: dict) -> None:
        self.calls.append(("patch_chat", chat_id, payload))
        if chat_id not in self.chats:
            raise _404("PATCH", f"/v1/chats/{chat_id}")
        if "memory" in payload:
            self.chats[chat_id]["memory"] = payload["memory"]
        if "settings" in payload:
            self.chats[chat_id]["settings"] = dict(payload["settings"])

    async def simpan_pengaturan_chat(self, chat_id: str, settings: dict) -> None:
        await self.patch_chat(chat_id, {"settings": settings})

    async def simpan_memori(self, chat_id: str, text: str) -> None:
        await self.patch_chat(chat_id, {"memory": text})

    async def hapus_chat(self, chat_id: str) -> None:
        self.calls.append(("hapus_chat", chat_id))
        self.chats.pop(chat_id, None)
        self.messages.pop(chat_id, None)

    async def ambil_memori(self, chat_id: str) -> str:
        self.calls.append(("ambil_memori", chat_id))
        chat = self.chats.get(chat_id)
        return chat["memory"] if chat else ""

    async def ambil_dan_ringkas_memori(self, chat_id: str) -> str:
        self.calls.append(("ambil_dan_ringkas_memori", chat_id))
        chat = self.chats.get(chat_id)
        return chat["memory"] if chat else ""


def _session(tmp_path, bridge: FakeBridge) -> CharacterSession:
    return CharacterSession(
        char_id="seika",
        card=CARD,
        bridge=bridge,
        state_path=tmp_path / "seika_state.json",
    )


async def test_character_overlay_masuk_extra_dan_payload(tmp_path, monkeypatch):
    overlay_dir = tmp_path / "CharacterPrompt"
    overlay_dir.mkdir()
    (overlay_dir / "seika.txt").write_text(
        "Sifat tsundere {{char}} ke {{user}}.", encoding="utf-8"
    )
    monkeypatch.setattr(prompts, "CHARACTER_PROMPT_DIR", overlay_dir)
    monkeypatch.setattr(prompts, "_cache", FileCache())

    bridge = FakeBridge()
    session = _session(tmp_path, bridge)

    extra = session.build_extra_instruction("Ayu", "mode khusus")
    assert extra.startswith("mode khusus")
    assert "Sifat tsundere Seika ke Ayu." in extra

    payload = session._character_payload("Ayu", "ramah")
    assert "[PROMPT KARAKTER]" in payload["instruction"]
    assert "Sifat tsundere Seika ke Ayu." in payload["instruction"]
    assert "Sifat tsundere Seika ke Ayu." in payload["reminder"]
    assert any("Sifat tsundere Seika ke Ayu." in rule for rule in payload["strict_rules"])


async def test_ensure_ready_membuat_karakter_lore_dan_chat_dengan_settings(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)

    chat_id = await session.ensure_ready("Ayu", "cewek ramah")

    assert chat_id == "chat_1"
    assert list(bridge.characters) == ["char_1"]
    assert list(bridge.chats) == ["chat_1"]
    chat = bridge.chats["chat_1"]
    assert chat["settings"] == CHAT_SETTINGS
    assert chat["title"] == "Discord-Seika"
    assert chat["user_name"] == "Ayu"
    lore = bridge.characters["char_1"]["lore"]
    assert len(lore) == 1
    assert lore[0]["content"] == "Seika mahir sihir bersama Ayu."
    assert session.state["remote_char_id"] == "char_1"
    assert session.state["chat_id"] == "chat_1"
    assert session.state["settings_version"] == CHAT_SETTINGS_VERSION
    assert json.loads((tmp_path / "seika_state.json").read_text(encoding="utf-8"))[
        "chat_id"
    ] == "chat_1"


async def test_ensure_ready_idempoten_tidak_menggandakan_lore(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)

    await session.ensure_ready("Ayu", "cewek ramah")
    await session.ensure_ready("Ayu", "cewek ramah")

    assert len(bridge.characters) == 1
    assert len(bridge.chats) == 1
    assert len(bridge.characters["char_1"]["lore"]) == 1
    assert [c[0] for c in bridge.calls].count("buat_karakter") == 1
    assert [c[0] for c in bridge.calls].count("buat_chat") == 1


async def test_ensure_ready_migrasi_settings_chat_lama(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")

    # Simulasikan state lama yang belum punya settings_version.
    session.state["settings_version"] = 0
    session._save()
    bridge.chats["chat_1"]["settings"] = {}

    session2 = _session(tmp_path, bridge)
    chat_id = await session2.ensure_ready("Ayu", "cewek ramah")

    assert chat_id == "chat_1"
    assert len(bridge.characters) == 1
    assert bridge.chats["chat_1"]["settings"] == CHAT_SETTINGS
    assert session2.state["settings_version"] == CHAT_SETTINGS_VERSION
    assert ("patch_chat", "chat_1", {"settings": CHAT_SETTINGS}) in bridge.calls


async def test_persona_berubah_menghapus_remote_lama_dan_membuat_baru(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id

    new_chat = await session.ensure_ready("Ayu", "cewek pemalu")

    assert new_chat != old_chat
    assert session.remote_char_id != old_char
    assert old_char not in bridge.characters
    assert old_chat not in bridge.chats
    assert ("hapus_chat", old_chat) in bridge.calls
    assert ("hapus_karakter", old_char) in bridge.calls
    new_char = bridge.characters[session.remote_char_id]
    assert "cewek pemalu" in new_char["payload"]["instruction"]
    assert len(new_char["lore"]) == 1


async def test_404_saat_patch_settings_cleanup_dan_recreate(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id
    # Bikin chat remote hilang dan paksa jalur upgrade settings memicu 404.
    bridge.chats.pop(old_chat)
    session.state["settings_version"] = 0
    session.state["card_hash"] = "force-sync"  # tidak memicu patch karakter

    new_chat = await session.ensure_ready("Ayu", "cewek ramah")

    assert new_chat != old_chat
    assert old_char not in bridge.characters
    assert session.remote_char_id != old_char
    assert ("hapus_karakter", old_char) in bridge.calls
    assert bridge.chats[new_chat]["settings"] == CHAT_SETTINGS


async def test_recover_after_404_menghapus_remote_lama(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id

    new_chat = await session.recover_after_404("Ayu", "cewek ramah")

    assert new_chat != old_chat
    assert old_char not in bridge.characters
    assert old_chat not in bridge.chats
    assert session.remote_char_id != old_char
    assert session.state["settings_version"] == CHAT_SETTINGS_VERSION


async def test_clear_menghapus_chat_dan_karakter_remote(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id

    await session.clear()

    assert bridge.characters == {}
    assert bridge.chats == {}
    assert ("hapus_chat", old_chat) in bridge.calls
    assert ("hapus_karakter", old_char) in bridge.calls
    assert "remote_char_id" not in session.state
    assert "chat_id" not in session.state
    assert session.state["settings_version"] == 0
    assert session.state["synced_lore_sigs"] == []


async def test_reset_chat_keep_memory_memindahkan_ringkasan(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id
    bridge.chats[old_chat]["memory"] = "Ringkasan lama"

    summary, saved = await session.reset_chat("Ayu", keep_memory=True)

    assert summary == "Ringkasan lama"
    assert saved is True
    assert old_chat not in bridge.chats
    new_chat = session.chat_id
    assert new_chat != old_chat
    assert bridge.chats[new_chat]["memory"] == "Ringkasan lama"
    assert bridge.chats[new_chat]["settings"] == CHAT_SETTINGS
    assert old_char in bridge.characters  # karakter remote dipertahankan
    assert ("hapus_karakter", old_char) not in bridge.calls
    assert ("patch_chat", new_chat, {"memory": "Ringkasan lama"}) in bridge.calls


async def test_reset_chat_tanpa_memory_tidak_menyimpan_ringkasan(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_char, old_chat = session.remote_char_id, session.chat_id
    bridge.chats[old_chat]["memory"] = "Ringkasan lama"

    summary, saved = await session.reset_chat("Ayu", keep_memory=False)

    assert summary == ""
    assert saved is False
    assert old_chat not in bridge.chats
    assert session.chat_id != old_chat
    assert bridge.chats[session.chat_id]["memory"] == ""
    assert old_char in bridge.characters


async def test_reset_chat_404_karakter_mereset_state(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    bridge.characters.pop(session.remote_char_id)
    bridge.chats.clear()

    summary, saved = await session.reset_chat("Ayu", keep_memory=True)

    assert summary == ""
    assert saved is False
    assert "remote_char_id" not in session.state
    assert "chat_id" not in session.state

async def test_regenerate_last_membuat_chat_baru_tanpa_balasan_lama(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_chat = session.chat_id
    bridge._append_message(old_chat, "user", "Ayo bermain", "Ayu")
    bridge._append_message(old_chat, "assistant", "Balasan lama", "Seika")
    bridge.chats[old_chat]["memory"] = "Ingatan penting"
    bridge.generate_queue = ["Balasan baru!"]

    result = await session.regenerate_last("Ayu", "cewek ramah")

    assert result == "Balasan baru!"
    assert session.chat_id != old_chat
    assert old_chat not in bridge.chats
    new_messages = bridge.messages[session.chat_id]
    assert [(m["role"], m["content"]) for m in new_messages] == [
        ("user", "Ayo bermain"),
        ("assistant", "Balasan baru!"),
    ]
    assert bridge.chats[session.chat_id]["memory"] == "Ingatan penting"
    assert bridge.chats[session.chat_id]["settings"] == CHAT_SETTINGS


async def test_regenerate_last_tanpa_balasan_mengembalikan_none(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")

    assert await session.regenerate_last("Ayu", "cewek ramah") is None


async def test_regenerate_gagal_tidak_menghapus_chat_lama(tmp_path, monkeypatch):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_chat = session.chat_id
    bridge._append_message(old_chat, "user", "Halo", "Ayu")
    bridge._append_message(old_chat, "assistant", "Hai", "Seika")

    async def fail_generate(*args, **kwargs):
        raise RuntimeError("gagal generate")

    monkeypatch.setattr(bridge, "generate_balasan", fail_generate)
    with pytest.raises(RuntimeError):
        await session.regenerate_last("Ayu", "cewek ramah")

    assert session.chat_id == old_chat
    assert old_chat in bridge.chats
    assert list(bridge.chats) == [old_chat]


async def test_continue_last_menggabungkan_dua_pesan_assistant(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_chat = session.chat_id
    bridge._append_message(old_chat, "user", "Ayo bermain", "Ayu")
    bridge._append_message(old_chat, "assistant", "Kalimat awal", "Seika")
    bridge.generate_queue = ["dan lanjutannya."]

    old_text, merged = await session.continue_last("Ayu", "cewek ramah")

    assert old_text == "Kalimat awal"
    assert merged == "Kalimat awal\ndan lanjutannya."
    assert session.chat_id != old_chat
    assert old_chat not in bridge.chats
    new_messages = bridge.messages[session.chat_id]
    assert [m["content"] for m in new_messages] == ["Ayo bermain", merged]
    assert new_messages[-1]["role"] == "assistant"
    generate_calls = [c for c in bridge.calls if c[0] == "generate_balasan"]
    assert len(generate_calls) == 1
    assert "Lanjutkan pesan terakhirmu" in generate_calls[0][3]


async def test_edit_last_mengganti_isi_balasan_terakhir(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")
    old_chat = session.chat_id
    bridge._append_message(old_chat, "user", "Halo", "Ayu")
    bridge._append_message(old_chat, "assistant", "Teks lama", "Seika")
    bridge.chats[old_chat]["memory"] = "Memori"

    ok = await session.edit_last("Ayu", "cewek ramah", "Teks baru edit")

    assert ok is True
    assert session.chat_id != old_chat
    assert old_chat not in bridge.chats
    new_chat = session.chat_id
    assert bridge.chats[new_chat]["memory"] == "Memori"
    assert [m["content"] for m in bridge.messages[new_chat]] == [
        "Halo",
        "Teks baru edit",
    ]
    assert bridge.messages[new_chat][-1]["role"] == "assistant"


async def test_edit_last_tanpa_balasan_mengembalikan_false(tmp_path):
    bridge = FakeBridge()
    session = _session(tmp_path, bridge)
    await session.ensure_ready("Ayu", "cewek ramah")

    assert await session.edit_last("Ayu", "cewek ramah", "baru") is False
