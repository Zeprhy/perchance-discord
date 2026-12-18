from types import SimpleNamespace

from commands.actions import handle_action_command
from commands.roleplay import handle_customization_command
from commands.session_commands import handle_profile
from core.bot import CharacterBot
from core.rpg_state import (
    apply_action_effects,
    apply_turn_effects,
    build_roleplay_context,
    default_gameplay_state,
    format_hud,
)
from core.session import CharacterSession
from core.triggers import TriggerRegistry
from ui.formatter import embed_color_for_session, get_embed_color
from ui.help import build_help_embed


def _session(tmp_path, name="seika"):
    return CharacterSession(
        char_id=name,
        card={"name": "Seika"},
        bridge=object(),
        state_path=tmp_path / f"{name}_state.json",
    )


def test_aksi_gift_dan_punishment_mengubah_mood_energy_trust():
    state = default_gameplay_state()
    state["energy"] = 50

    gift = apply_action_effects(state, "!give")
    assert gift["affinity"] == 5
    assert gift["mood"] == "Senang"
    assert gift["energy"] == 56
    assert gift["trust"] == 4

    state.update(gift)
    punish = apply_action_effects(state, "!kick")
    assert punish["affinity"] == -3
    assert punish["mood"] == "Sedih"
    assert punish["energy"] == 50
    assert punish["trust"] == -2
    assert punish["jealousy"] == 5


def test_energi_rendah_memicu_mood_ngantuk():
    state = default_gameplay_state()
    result = apply_turn_effects(state, decay=85)
    assert result["energy"] == 15
    assert result["mood"] == "Ngantuk"


def test_menyebut_karakter_lain_memicu_cemburu_dan_kesal():
    state = default_gameplay_state()
    result = apply_turn_effects(state, other_names=["Yumenoki"], decay=2)
    assert result["energy"] == 98
    assert result["jealousy"] == 15
    assert result["trust"] == -3
    assert result["mood"] == "Kesal"


def test_format_hud_dan_context_ringkas():
    state = default_gameplay_state()
    state.update(
        {
            "affinity": 35,
            "energy": 50,
            "mood": "Senang",
            "outfit": "seragam",
            "mode": "lembut",
            "world_state": {
                "location": "Kafe",
                "time_of_day": "malam",
                "atmosphere": "hangat",
            },
        }
    )
    hud = format_hud(state)
    assert "Akrab (35/100)" in hud
    assert "50%" in hud
    assert "Senang" in hud
    assert "seragam" in hud

    context = build_roleplay_context(state, user_name="Ayu", char_name="Seika")
    for token in (
        "Lokasi: Kafe",
        "Waktu: malam",
        "Suasana: hangat",
        "Mood: Senang",
        "Energi: 50%",
        "Trust: 0",
        "Cemburu: 0",
        "Outfit: seragam",
        "Mode: lembut",
        "Akrab (35/100)",
    ):
        assert token in context
    assert len(context) < 600


async def test_session_persistensi_status_dan_reset_clear_vs_reset_chat(tmp_path):
    session = _session(tmp_path)
    session.state["energy"] = 50
    session.apply_action("!massage")
    assert session.energy == 62
    assert session.mood == "Senang"
    assert session.trust == 2

    session.apply_turn(other_names=["Yumenoki"], decay=2)
    assert session.energy == 60
    assert session.jealousy == 15
    assert session.trust == -1
    assert session.mood == "Kesal"

    session.set_outfit("kimono")
    session.set_mode("lembut")

    reloaded = _session(tmp_path)
    assert reloaded.energy == 60
    assert reloaded.jealousy == 15
    assert reloaded.trust == -1
    assert reloaded.mood == "Kesal"
    assert reloaded.outfit == "kimono"
    assert reloaded.mode == "lembut"
    assert "Mood: Kesal" in reloaded.roleplay_context("Ayu")

    before = reloaded.gameplay_state
    await reloaded.reset_chat("Ayu", keep_memory=False)
    assert reloaded.gameplay_state == before

    await reloaded.clear()
    assert reloaded.gameplay_state == default_gameplay_state()


def test_registry_mendeteksi_nama_karakter_lain():
    registry = TriggerRegistry(["Seika", "Yumenoki"])
    assert "Yumenoki" in registry.other_names_mentioned(
        "Aku suka Yumenoki", ["Seika"]
    )
    assert "Yumenoki" not in registry.other_names_mentioned("Halo Seika", ["Seika"])


async def test_bot_hook_meneruskan_nama_lain_ke_apply_turn():
    bot = object.__new__(CharacterBot)
    bot.card = {"name": "Seika"}
    bot.trigger_names = ["Seika"]
    bot.trigger_registry = TriggerRegistry(["Seika", "Yumenoki"])
    calls = []

    class _Session:
        def apply_turn(self, other_names=None):
            calls.append(other_names)

    bot.session = _Session()
    names = bot._other_character_names("Aku baru bertemu Yumenoki kemarin")
    assert "Yumenoki" in names

    await bot._catat_turn_rpg(names)
    assert calls and "Yumenoki" in calls[0]


class _ActionSession:
    def __init__(self):
        self.applied = []

    def apply_action(self, cmd):
        self.applied.append(cmd)


class _ActionBot:
    def __init__(self):
        self.card = {"name": "Seika"}
        self.trigger_names = ["Seika"]
        self.session = _ActionSession()
        self.sent = []

    def is_any_character_triggered(self, text):
        return False

    async def kirim_dan_balas(
        self, message, prompt_text, user_name, user_persona, format_rp=True
    ):
        self.sent.append(prompt_text)


class _ActionMessage:
    mentions = []
    reference = None
    content = ""

    async def reply(self, content=None, **kwargs):
        return None


async def test_aksi_menerapkan_efek_rpg_ke_session():
    bot = _ActionBot()
    handled = await handle_action_command(
        bot,
        _ActionMessage(),
        "!give",
        "cookies",
        "Ayu",
        "",
        is_targeted=True,
        is_responder=True,
    )
    assert handled is True
    assert bot.session.applied == ["!give"]


class _ReplyMessage:
    def __init__(self):
        self.replies = []

    async def reply(self, content=None, **kwargs):
        self.replies.append((content, kwargs))
        return SimpleNamespace(id=1)


async def test_command_outfit_dan_mode_menyimpan_state(tmp_path):
    session = _session(tmp_path)
    bot = SimpleNamespace(card={"name": "Seika"}, session=session)
    message = _ReplyMessage()

    await handle_customization_command(bot, message, "!outfit", "seragam sekolah")
    assert session.outfit == "seragam sekolah"
    assert "seragam sekolah" in message.replies[-1][0]

    await handle_customization_command(bot, message, "!mode", "lembut dan perhatian")
    assert session.mode == "lembut dan perhatian"
    assert "lembut dan perhatian" in message.replies[-1][0]

    await handle_customization_command(bot, message, "!outfit", "")
    assert "seragam sekolah" in message.replies[-1][0]


async def test_profile_menampilkan_hud_status_dan_warna_mood(tmp_path):
    session = _session(tmp_path)
    session.apply_action("!give")
    session.set_outfit("seragam")
    session.set_mode("lembut")
    session.set_world_state(location="Kafe", time_of_day="malam", atmosphere="hangat")

    png = tmp_path / "char.png"
    png.write_bytes(b"fake-png")
    bot = SimpleNamespace(
        card={"name": "Seika", "description": "Deskripsi", "lorebook": []},
        trigger_names=["Seika"],
        session=session,
        png_path=str(png),
    )
    message = _ReplyMessage()

    await handle_profile(bot, message, "Ayu")

    content, kwargs = message.replies[-1]
    assert content is None
    embed = kwargs["embed"]
    assert embed.color.value == get_embed_color("Senang")
    field_names = [field.name for field in embed.fields]
    for expected in ("HUD", "Affinity", "Mood & Energi", "Trust & Cemburu", "Outfit & Mode"):
        assert expected in field_names
    hud_field = next(field for field in embed.fields if field.name == "HUD")
    assert "Senang" in hud_field.value
    assert "seragam" in hud_field.value
    affinity_field = next(field for field in embed.fields if field.name == "Affinity")
    assert "Milestone:" in affinity_field.value
    assert "Kenalan" in affinity_field.value
    assert kwargs.get("file") is not None


def test_help_card_satu_kolom_dan_kategori_rapi():
    embed = build_help_embed()
    assert embed.description.startswith("**`!help`**")
    assert len(embed.fields) >= 5
    assert all(field.inline is False for field in embed.fields)
    # Ikon hanya ada di judul kategori (karakter pertama bukan alfanumerik).
    assert all(not field.name[:1].isalnum() for field in embed.fields)

    text = embed.description + "\n" + "\n".join(field.value for field in embed.fields)
    assert "!help <kategori>" not in text
    assert "!outfit" in text and "!mode" in text
    for field in embed.fields[:-1]:
        assert field.value.endswith("\u200b")
    assert not embed.fields[-1].value.endswith("\u200b")


def test_warna_embed_dinamis_mengikuti_mood():
    assert get_embed_color() == get_embed_color("Netral")
    assert get_embed_color("Senang") != get_embed_color("Kesal")
    assert embed_color_for_session(SimpleNamespace(mood="Ngantuk")) == get_embed_color(
        "Ngantuk"
    )
