import os
import re
import json
import base64
import asyncio
import httpx
import discord
from PIL import Image
from design.rp_formatter import send_formatted_reply
from feature.chat_commands import handle_feature_command
from prompt_loader import (
    TRIGGER_PATH,
    load_global_system_prompt,
    load_triggers_for_character,
    load_user_persona,
    merge_rules,
)

PERCHANCE_API_URL = "http://127.0.0.1:8000"
PERCHANCE_BEARER_TOKEN = ""  # Isi jika ACC_API_KEY di .env diatur

DEFAULT_USER_NAME = "User"
DEFAULT_USER_PERSONA = ""

CHAR_FOLDER = "./characters"
HISTORY_FOLDER = "./history"
os.makedirs(HISTORY_FOLDER, exist_ok=True)

# Alias tambahan opsional di kode jika tidak memakai Trigger.txt
NAME_ALIASES: dict[str, list[str]] = {}


def baca_kartu_png(png_path: str) -> dict:
    with Image.open(png_path) as img:
        img.load()
        chara_b64 = img.info.get("chara")

    if not chara_b64:
        raise ValueError(f"File {png_path} tidak memiliki metadata kartu karakter!")

    raw_json = base64.b64decode(chara_b64).decode("utf-8")
    card = json.loads(raw_json)
    data = card.get("data", card)

    lore_entries = []
    book = data.get("character_book") or {}
    for entry in book.get("entries", []):
        if entry.get("enabled", True):
            keys = [k.strip().lower() for k in entry.get("keys", []) if k.strip()]
            content = entry.get("content", "")
            if keys and content:
                lore_entries.append({"keys": keys, "content": content})

    return {
        "name": data.get("name", "Karakter"),
        "description": data.get("description", ""),
        "personality": data.get("personality", ""),
        "scenario": data.get("scenario", ""),
        "first_mes": data.get("first_mes", ""),
        "mes_example": data.get("mes_example", ""),
        "lorebook": lore_entries,
    }


def ganti_placeholder(teks: str, char_name: str, user_name: str) -> str:
    return (
        teks.replace("{{char}}", char_name)
        .replace("{{Char}}", char_name)
        .replace("{{user}}", user_name)
        .replace("{{User}}", user_name)
        .replace("<START>", "\n[Contoh Dialog]\n")
    )


def susun_instruction(char_data: dict, user_name: str, user_persona: str) -> str:
    char_name = char_data["name"]
    bagian = []

    if char_data["personality"]:
        bagian.append(f"Kepribadian: {char_data['personality']}")
    if char_data["scenario"]:
        bagian.append(f"Skenario Saat Ini:\n{char_data['scenario']}")
    if user_persona:
        bagian.append(f"Lawan bicara kamu adalah {user_name} ({user_persona}).")
    else:
        bagian.append(f"Lawan bicara kamu adalah {user_name}.")
    if char_data["mes_example"]:
        bagian.append(f"Contoh Gaya Bicara:\n{char_data['mes_example']}")

    return ganti_placeholder("\n\n".join(bagian), char_name, user_name)


def siapkan_semua_lore(char_data: dict, user_name: str) -> list[dict]:
    char_name = char_data["name"]
    hasil = []
    for entry in char_data.get("lorebook", []):
        sig = "|".join(sorted(entry["keys"])) + "::" + entry["content"]
        hasil.append({
            "sig": sig,
            "keys": entry["keys"],
            "content": ganti_placeholder(entry["content"], char_name, user_name),
            "position": "before",
        })
    return hasil


class PerchanceBridgeClient:
    def __init__(self, base_url: str, api_key: str = ""):
        self.base_url = base_url.rstrip("/")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(240.0, connect=10.0),
        )

    async def buat_karakter(self, char_data: dict, instruction: str, user_name: str) -> str:
        char_name = char_data["name"]
        greeting = (
            ganti_placeholder(char_data["first_mes"], char_name, user_name)
            if char_data["first_mes"]
            else ""
        )
        desc = ganti_placeholder(char_data["description"], char_name, user_name)

        base_rules = [f"Tetap dalam karakter sebagai {char_name}."]
        global_prompt = load_global_system_prompt(char_name=char_name, user_name=user_name)
        rules_final = merge_rules(base_rules, global_prompt)

        reminder_teks = f"Balaslah secara natural dalam roleplay sebagai {char_name}."
        if global_prompt:
            reminder_teks = f"{reminder_teks}\n\n{global_prompt}"

        payload = {
            "name": char_name,
            "description": desc,
            "instruction": instruction,
            "reminder": reminder_teks,
            "greeting": greeting,
            "strict_rules": rules_final,
        }
        res = await self.client.post("/v1/characters", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def tambah_lore(self, remote_char_id: str, lore_items: list[dict]) -> None:
        for item in lore_items:
            payload = {
                "keys": item["keys"],
                "content": item["content"],
                "position": item.get("position", "before"),
            }
            res = await self.client.post(f"/v1/characters/{remote_char_id}/lore", json=payload)
            res.raise_for_status()

    async def buat_chat(self, remote_char_id: str, title: str, user_name: str) -> str:
        payload = {
            "title": title,
            "character_ids": [remote_char_id],
            "user_name": user_name,
        }
        res = await self.client.post("/v1/chats", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def kirim_pesan_dan_generate(
        self, chat_id: str, char_name: str, user_name: str, teks_user: str
    ) -> str:
        msg_res = await self.client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"role": "user", "name": user_name, "content": teks_user},
        )
        msg_res.raise_for_status()

        gen_res = await self.client.post(
            f"/v1/chats/{chat_id}/generate",
            json={"num_messages": 1, "speaker": char_name},
        )
        gen_res.raise_for_status()
        data = gen_res.json()

        if isinstance(data, dict):
            if "messages" in data and data["messages"]:
                last_msg = data["messages"][-1]
                return (last_msg.get("content") or last_msg.get("text") or "").strip()
            for key in ("reply", "text", "content", "raw_text"):
                if isinstance(data.get(key), str) and data[key].strip():
                    return data[key].strip()

        return str(data).strip()

    async def hapus_chat(self, chat_id: str) -> None:
        res = await self.client.delete(f"/v1/chats/{chat_id}")
        if res.status_code != 404:
            res.raise_for_status()

    async def ambil_memori(self, chat_id: str) -> str:
        try:
            res = await self.client.get(f"/v1/chats/{chat_id}")
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, dict):
                    return (data.get("memory") or "").strip()
        except httpx.HTTPError:
            pass
        return ""

    async def ambil_pesan_terakhir(self, chat_id: str, limit: int = 6) -> list[dict]:
        try:
            res = await self.client.get(f"/v1/chats/{chat_id}/messages")
            if res.status_code == 200:
                data = res.json()
                msgs = data if isinstance(data, list) else data.get("messages", [])
                return msgs[-limit:] if isinstance(msgs, list) else []
        except httpx.HTTPError:
            pass
        return []

    async def ambil_dan_ringkas_memori(self, chat_id: str) -> str:
        try:
            await self.client.post(f"/v1/chats/{chat_id}/memory/summarize", json={})
        except httpx.HTTPError:
            pass
        return await self.ambil_memori(chat_id)

    async def simpan_memori(self, chat_id: str, memory_text: str) -> None:
        if not memory_text:
            return
        res = await self.client.put(f"/v1/chats/{chat_id}/memory", json={"memory": memory_text})
        if res.status_code in (400, 422):
            res = await self.client.put(f"/v1/chats/{chat_id}/memory", json={"text": memory_text})
        res.raise_for_status()

    async def susun_prompt_gambar(self, context_text: str) -> str:
        """Mengubah kejadian RP saat ini menjadi prompt visual bahasa Inggris tanpa mengotori chat RP."""
        async with self._painter_lock:
            if not self._painter_char_id:
                res = await self.client.post(
                    "/v1/characters",
                    json={
                        "name": "ScenePainter",
                        "description": "Expert visual scene prompt writer for anime illustrations.",
                        "instruction": (
                            "Convert the given roleplay moment into ONE concise English image-generation prompt "
                            "(50-90 words). MUST include: character appearance & outfit, facial expression, "
                            "current pose/action, exact location/setting, time of day, lighting, and atmosphere. "
                            "Output ONLY the visual prompt text, no quotes, no explanation."
                        ),
                        "reminder": "Output ONLY the English visual prompt.",
                        "greeting": "",
                        "strict_rules": ["Output only one English image prompt."],
                    },
                )
                res.raise_for_status()
                self._painter_char_id = res.json()["id"]

            try:
                chat_id = await self.buat_chat(self._painter_char_id, "ScenePainterTemp", "Director")
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    self._painter_char_id = None
                    return ""
                raise

            try:
                prompt = await self.kirim_pesan_dan_generate(
                    chat_id=chat_id,
                    char_name="ScenePainter",
                    user_name="Director",
                    teks_user=context_text,
                )
                return prompt.strip().strip('"')
            finally:
                try:
                    await self.hapus_chat(chat_id)
                except httpx.HTTPError:
                    pass

    async def generate_image(self, chat_id: str | None, prompt: str) -> tuple[bytes | None, str | None]:
        payload = {"prompt": prompt, "shape": "square", "resolution": "768x768"}
        path = f"/v1/chats/{chat_id}/images" if chat_id else "/v1/images"
        res = await self.client.post(path, json=payload)
        if res.status_code == 404 and chat_id:
            res = await self.client.post("/v1/images", json=payload)
        res.raise_for_status()
        data = res.json()

        img_obj = data.get("image") if isinstance(data.get("image"), dict) else data
        data_url = img_obj.get("data_url") or data.get("data_url")
        if isinstance(data_url, str) and data_url.startswith("data:") and "," in data_url:
            return base64.b64decode(data_url.split(",", 1)[1]), None

        img_id = img_obj.get("id") or data.get("image_id")
        if img_id:
            dl = await self.client.get(f"/v1/images/{img_id}/download")
            if dl.status_code == 200:
                return dl.content, None

        return None, img_obj.get("url") or data.get("url")

    async def tutup(self) -> None:
        await self.client.aclose()


class CharacterBot(discord.Client):
    def __init__(
        self,
        char_id: str,
        char_data: dict,
        png_path: str,
        base_triggers: list[str],
        bridge: PerchanceBridgeClient,
        is_primary: bool = False,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.char_id = char_id
        self.char_data = char_data
        self.png_path = png_path
        self.base_triggers = base_triggers
        self.bridge = bridge
        self.is_primary = is_primary
        self.state_file = os.path.join(HISTORY_FOLDER, f"{char_id}_state.json")
        self.state = self.muat_state()
        self._session_lock = asyncio.Lock()

        self._trigger_mtime: float | None = None
        self.trigger_names: list[str] = []
        self.trigger_patterns: list[re.Pattern] = []
        self._refresh_triggers(force=True)

        self._painter_char_id: str | None = None
        self._painter_lock = asyncio.Lock()

    def _refresh_triggers(self, force: bool = False) -> None:
        current_mtime = TRIGGER_PATH.stat().st_mtime if TRIGGER_PATH.exists() else None
        if not force and current_mtime == self._trigger_mtime:
            return

        self._trigger_mtime = current_mtime
        file_triggers = load_triggers_for_character(self.char_id, self.char_data["name"])
        gabungan = self.base_triggers + file_triggers
        self.trigger_names = list(dict.fromkeys([n.strip() for n in gabungan if n and n.strip()]))
        self.trigger_patterns = [
            re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", flags=re.IGNORECASE)
            for n in self.trigger_names
        ]

    def muat_state(self) -> dict:
        if os.path.exists(self.state_file):
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                data.setdefault("synced_lore_sigs", [])
                return data
        return {"synced_lore_sigs": []}

    def simpan_state(self) -> None:
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=2)

    def cocok_trigger_nama(self, teks: str) -> bool:
        self._refresh_triggers()
        return any(p.search(teks) for p in self.trigger_patterns)

    async def pastikan_sesi_bridge(self, user_name: str, user_persona: str) -> str:
        async with self._session_lock:
            persona_sig = f"{user_name}::{user_persona}"
            if self.state.get("remote_char_id") and self.state.get("persona_sig") != persona_sig:
                print(f"[PERSONA {self.char_data['name']}] UserPersona berubah -> membuat ulang sesi bridge.")
                self.state.pop("remote_char_id", None)
                self.state.pop("chat_id", None)
                self.state["synced_lore_sigs"] = []

            if not self.state.get("remote_char_id"):
                instruction = susun_instruction(self.char_data, user_name, user_persona)
                remote_char_id = await self.bridge.buat_karakter(
                    self.char_data, instruction, user_name
                )
                self.state["remote_char_id"] = remote_char_id
                self.state["persona_sig"] = persona_sig
                self.state["synced_lore_sigs"] = []
                self.simpan_state()

            remote_char_id = self.state["remote_char_id"]
            synced_set = set(self.state.get("synced_lore_sigs", []))
            all_lore = siapkan_semua_lore(self.char_data, user_name)
            lore_baru = [item for item in all_lore if item["sig"] not in synced_set]

            if lore_baru:
                await self.bridge.tambah_lore(remote_char_id, lore_baru)
                for item in lore_baru:
                    synced_set.add(item["sig"])
                self.state["synced_lore_sigs"] = list(synced_set)
                self.simpan_state()
                print(f"[LORE {self.char_data['name']}] {len(lore_baru)} lore disinkronkan.")

            if not self.state.get("chat_id"):
                chat_id = await self.bridge.buat_chat(
                    remote_char_id,
                    f"Discord-{self.char_data['name']}",
                    user_name,
                )
                self.state["chat_id"] = chat_id
                self.state["persona_sig"] = persona_sig
                self.simpan_state()

            return self.state["chat_id"]

    async def _reset_state_remote(self) -> None:
        async with self._session_lock:
            self.state.pop("remote_char_id", None)
            self.state.pop("chat_id", None)
            self.state["synced_lore_sigs"] = []
            self.simpan_state()

    async def kirim_dan_balas(
        self,
        message: discord.Message,
        prompt_text: str,
        user_name: str,
        user_persona: str,
        format_rp: bool = True,
    ) -> None:
        """Helper DRY untuk mengirim pesan ke bridge, auto-retry 404, dan membalas ke Discord."""
        async with message.channel.typing():
            try:
                chat_id = await self.pastikan_sesi_bridge(user_name, user_persona)
                try:
                    balasan = await self.bridge.kirim_pesan_dan_generate(
                        chat_id=chat_id,
                        char_name=self.char_data["name"],
                        user_name=user_name,
                        teks_user=prompt_text,
                    )
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 404:
                        await self._reset_state_remote()
                        chat_id = await self.pastikan_sesi_bridge(user_name, user_persona)
                        balasan = await self.bridge.kirim_pesan_dan_generate(
                            chat_id=chat_id,
                            char_name=self.char_data["name"],
                            user_name=user_name,
                            teks_user=prompt_text,
                        )
                    else:
                        raise

                if not balasan:
                    balasan = "*(Tidak ada balasan teks yang diterima dari server bridge.)*"

                if format_rp:
                    await send_formatted_reply(message, balasan)
                else:
                    for i in range(0, len(balasan), 1950):
                        await message.reply(balasan[i:i + 1950])
            except httpx.HTTPStatusError as e:
                body = e.response.text[:300]
                print(f"[HTTP ERROR {self.char_data['name']}]: {e.response.status_code} -> {body}")
                await message.reply(f"*(Bridge mengembalikan status {e.response.status_code}.)*")
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                print(f"[CONN ERROR {self.char_data['name']}]: {repr(e)}")
                await message.reply("*(Gagal terhubung ke server perchance-chat-api di port 8000. Pastikan servernya aktif.)*")
            except Exception as e:
                print(f"[ERROR {self.char_data['name']}]: {type(e).__name__}: {e}")
                await message.reply(f"*(Error saat memproses balasan: {type(e).__name__})*")

    async def on_ready(self) -> None:
        self._refresh_triggers(force=True)
        user_name, _ = load_user_persona(DEFAULT_USER_NAME, DEFAULT_USER_PERSONA)
        jumlah_lore = len(self.char_data.get("lorebook", []))
        print(
            f"[AKTIF] {self.char_data['name']} online sebagai {self.user} "
            f"| User: {user_name} | Lorebook: {jumlah_lore} | Trigger: {self.trigger_names}"
        )
        flag_avatar = os.path.join(HISTORY_FOLDER, f"{self.char_id}.avatar_set")
        if not os.path.exists(flag_avatar):
            try:
                with open(self.png_path, "rb") as img_file:
                    await self.user.edit(avatar=img_file.read())
                with open(flag_avatar, "w", encoding="utf-8"):
                    pass
                print(f"[AVATAR] Foto profil {self.char_data['name']} berhasil dipasang!")
            except Exception as e:
                print(f"[INFO] Lewati update avatar {self.char_data['name']}: {e}")

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or self.user is None:
            return

        is_mentioned = self.user in message.mentions
        is_dm = isinstance(message.channel, discord.DMChannel)
        is_name_triggered = self.cocok_trigger_nama(message.content)

        is_reply = False
        if message.reference is not None:
            ref_msg = message.reference.resolved or message.reference.cached_message
            if isinstance(ref_msg, discord.Message) and ref_msg.author == self.user:
                is_reply = True

        teks_user = re.sub(r"[ \t]{2,}", " ", re.sub(rf"<@!?{self.user.id}>", "", message.content)).strip()
        is_targeted = is_mentioned or is_reply or is_dm or is_name_triggered
        user_name, user_persona = load_user_persona(DEFAULT_USER_NAME, DEFAULT_USER_PERSONA)

        if teks_user.startswith("!"):
            cmd_name, _, cmd_arg = teks_user.partition(" ")
            cmd = cmd_name.lower()
            if is_targeted or (not message.mentions and message.reference is None):
                handled = await handle_feature_command(
                    bot=self,
                    message=message,
                    cmd=cmd,
                    arg=cmd_arg.strip(),
                    user_name=user_name,
                    user_persona=user_persona,
                    is_targeted=is_targeted,
                    is_primary=self.is_primary,
                )
                if handled:
                    return

        if not is_targeted or not teks_user:
            return

        await self.kirim_dan_balas(message, teks_user, user_name, user_persona, format_rp=True)


async def main() -> None:
    intents = discord.Intents.default()
    intents.message_content = True

    if not os.path.isdir(CHAR_FOLDER):
        print(f"Folder {CHAR_FOLDER} tidak ditemukan!")
        return

    bridge = PerchanceBridgeClient(PERCHANCE_API_URL, PERCHANCE_BEARER_TOKEN)
    tasks = []

    for file_name in sorted(os.listdir(CHAR_FOLDER)):
        if file_name.lower().endswith(".png"):
            char_id = os.path.splitext(file_name)[0]
            png_path = os.path.join(CHAR_FOLDER, file_name)
            token_path = os.path.join(CHAR_FOLDER, f"{char_id}.token")

            if not os.path.exists(token_path):
                print(f"[LEWATI] File {char_id}.token tidak ditemukan untuk {file_name}")
                continue

            with open(token_path, "r", encoding="utf-8") as tf:
                token = tf.read().strip()

            char_data = baca_kartu_png(png_path)
            base_triggers = [char_data["name"], char_id] + NAME_ALIASES.get(char_id.lower(), [])

            bot = CharacterBot(
                char_id=char_id,
                char_data=char_data,
                png_path=png_path,
                base_triggers=base_triggers,
                bridge=bridge,
                is_primary=(len(tasks) == 0),
                intents=intents,
            )
            tasks.append(bot.start(token))

    if not tasks:
        print("Tidak ada pasangan file .png dan .token yang ditemukan di folder characters!")
        await bridge.tutup()
        return

    try:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, Exception):
                print(f"[BOT ERROR] {type(res).__name__}: {res}")
    finally:
        await bridge.tutup()


if __name__ == "__main__":
    asyncio.run(main())