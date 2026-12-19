import json

import httpx
import pytest

from core.bridge_client import PerchanceBridgeClient
from tools import lore_editor
from tools.lore_editor import (
    LoreEditor,
    LoreEditorError,
    main,
    match_character,
    normalize_keys,
)


class FakeLoreClient:
    def __init__(self):
        self.characters = [
            {"id": "char_1", "name": "Seika"},
            {"id": "char_2", "name": "Rena Oomiya"},
            {"id": "char_3", "name": "Seika Alter"},
        ]
        self.lore = {
            "char_1": [
                {
                    "id": "lore_1",
                    "character_id": "char_1",
                    "keys": ["teh"],
                    "content": "Seika suka teh.",
                    "comment": "awal",
                    "position": "before",
                    "priority": 0,
                    "enabled": True,
                }
            ],
            "char_2": [],
            "char_3": [],
        }
        self._next = 2

    async def daftar_karakter(self):
        return list(self.characters)

    async def ambil_lore(self, char_id):
        return list(self.lore.get(char_id, []))

    async def buat_lore(self, char_id, **fields):
        item = {"id": f"lore_{self._next}", "character_id": char_id, **fields}
        self._next += 1
        self.lore[char_id].append(item)
        return dict(item)

    async def patch_lore(self, lore_id, payload):
        for items in self.lore.values():
            for item in items:
                if item["id"] == lore_id:
                    item.update(payload)
                    return dict(item)
        raise AssertionError("lore tidak ditemukan")

    async def hapus_lore(self, lore_id):
        for char_id, items in self.lore.items():
            self.lore[char_id] = [item for item in items if item["id"] != lore_id]


def test_normalize_keys_memangkas_dan_menghapus_duplikat():
    assert normalize_keys(" teh, kamar ,teh,  ") == ["teh", "kamar"]
    assert normalize_keys(["a", " a ", "b"]) == ["a", "b"]
    assert normalize_keys("") == []


def test_match_character_berdasarkan_id_nama_dan_partial():
    characters = FakeLoreClient().characters
    assert match_character(characters, "char_2")["name"] == "Rena Oomiya"
    assert match_character(characters, "  rena oomiya ")["id"] == "char_2"
    assert match_character(characters, "rena")["id"] == "char_2"
    assert match_character(characters, "seika")["id"] == "char_1"

    with pytest.raises(LoreEditorError) as ambiguous:
        match_character(characters, "sei")
    assert "ambigu" in str(ambiguous.value)

    with pytest.raises(LoreEditorError) as missing:
        match_character(characters, "Yumenoki")
    assert "tidak ditemukan" in str(missing.value)


async def test_editor_add_list_edit_delete():
    client = FakeLoreClient()
    editor = LoreEditor(client)

    character, added = await editor.add(
        "char_2",
        keys="atap, senja, atap",
        content="  Rena sering ke atap saat senja.  ",
        position="after",
        priority=3,
        comment="scene",
    )
    assert character["id"] == "char_2"
    assert added["keys"] == ["atap", "senja"]
    assert added["content"] == "Rena sering ke atap saat senja."
    assert added["position"] == "after"
    assert added["priority"] == 3
    assert added["enabled"] is True

    edited = await editor.edit(
        added["id"], content="Isi baru", enabled=False, comment="revisi", priority=9
    )
    assert edited["content"] == "Isi baru"
    assert edited["enabled"] is False
    assert edited["comment"] == "revisi"
    assert edited["priority"] == 9

    entries = await editor.list_entries("Rena")
    assert len(entries) == 1
    assert [item["id"] for item in entries[0][1]] == [added["id"]]

    await editor.delete(added["id"])
    assert (await editor.list_entries("Rena"))[0][1] == []


async def test_editor_menolak_input_tidak_valid():
    client = FakeLoreClient()
    editor = LoreEditor(client)

    with pytest.raises(LoreEditorError):
        await editor.add("char_1", keys=" , ", content="isi")
    with pytest.raises(LoreEditorError):
        await editor.add("char_1", keys="teh", content="   ")
    with pytest.raises(LoreEditorError):
        await editor.edit("lore_1")


def test_cli_list_add_edit_delete_dan_konfirmasi():
    client = FakeLoreClient()
    output = []

    def run(argv, input_fn=input):
        return main(
            argv,
            client=client,
            input_fn=input_fn,
            emit=output.append,
        )

    assert run(["list", "--char", "Seika", "--json"]) == 0
    payload = json.loads("\n".join(output))
    assert payload[0]["character"]["id"] == "char_1"
    assert payload[0]["lore"][0]["id"] == "lore_1"

    output.clear()
    assert (
        run(
            [
                "add",
                "--char",
                "Rena",
                "--keys",
                "atap,senja",
                "--content",
                "Rena di atap.",
                "--position",
                "after",
                "--priority",
                "4",
                "--comment",
                "catatan",
            ]
        )
        == 0
    )
    assert "Lore ditambahkan ke Rena Oomiya (char_2): lore_2" in output[-1]
    added = client.lore["char_2"][0]
    assert added["keys"] == ["atap", "senja"]
    assert added["position"] == "after"
    assert added["priority"] == 4

    output.clear()
    assert run(["list"]) == 0
    text = "\n".join(output)
    assert "Seika (char_1) — 1 entri" in text
    assert "lore_1 [on]" in text
    assert "keys=[teh]" in text
    assert "Rena Oomiya (char_2) — 1 entri" in text

    output.clear()
    assert (
        run(["edit", "--lore-id", "lore_2", "--priority", "7", "--disable", "--content", "Baru"])
        == 0
    )
    assert client.lore["char_2"][0]["priority"] == 7
    assert client.lore["char_2"][0]["enabled"] is False
    assert client.lore["char_2"][0]["content"] == "Baru"

    output.clear()
    assert run(["delete", "--lore-id", "lore_2"], input_fn=lambda _: "n") == 1
    assert len(client.lore["char_2"]) == 1
    assert output[-1] == "Dibatalkan."

    output.clear()
    assert run(["delete", "--lore-id", "lore_2"], input_fn=lambda _: "y") == 0
    assert client.lore["char_2"] == []
    assert "Lore dihapus: lore_2" in output[-1]


def test_cli_galat_mengembalikan_kode_1():
    client = FakeLoreClient()
    output = []
    code = main(
        ["add", "--char", "Tidak Ada", "--keys", "x", "--content", "y"],
        client=client,
        emit=output.append,
    )
    assert code == 1
    assert "tidak ditemukan" in output[-1]

    output.clear()
    code = main(
        ["edit", "--lore-id", "lore_1"],
        client=client,
        emit=output.append,
    )
    assert code == 1
    assert "tidak ada perubahan" in output[-1]


def test_parser_menerima_perintah_valid():
    parser = lore_editor.build_parser()
    args = parser.parse_args(["add", "--char", "Seika", "--keys", "a", "--content", "b"])
    assert args.command == "add"
    assert args.position == "before"
    assert args.disabled is False


async def test_bridge_client_buat_dan_patch_lore_mengirim_body_benar():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content)))
        if request.method == "POST":
            return httpx.Response(201, json={"id": "lore_9", "character_id": "char_1"})
        return httpx.Response(200, json={"id": "lore_9", "priority": 5})

    client = PerchanceBridgeClient(
        "http://bridge.test", transport=httpx.MockTransport(handler)
    )
    try:
        created = await client.buat_lore(
            "char_1",
            keys=["teh"],
            content="isi",
            position="after",
            priority=2,
            enabled=False,
            comment="c",
        )
        patched = await client.patch_lore("lore_9", {"priority": 5, "enabled": True})
    finally:
        await client.tutup()

    assert created["id"] == "lore_9"
    assert patched["priority"] == 5
    assert seen[0] == (
        "POST",
        "/v1/characters/char_1/lore",
        {
            "keys": ["teh"],
            "content": "isi",
            "position": "after",
            "priority": 2,
            "enabled": False,
            "comment": "c",
        },
    )
    assert seen[1] == ("PATCH", "/v1/lore/lore_9", {"priority": 5, "enabled": True})
