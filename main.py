import os
import re
import json
import base64
import asyncio
import httpx
import discord
from PIL import Image
from prompt_loader import load_global_system_prompt, merge_rules

PERCHANCE_API_URL = "http://127.0.0.1:8000"
PERCHANCE_BEARER_TOKEN = ""  # Isi jika ACC_API_KEY di .env diatur

USER_NAME = "Kazuma"
USER_PERSONA = "Seorang pelajar biasa yang ramah dan santai."

CHAR_FOLDER = "./characters"
HISTORY_FOLDER = "./history"
os.makedirs(HISTORY_FOLDER, exist_ok=True)

# Alias/panggilan tambahan opsional per nama file karakter (tanpa ekstensi .png)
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


def ganti_placeholder(teks: str, char_name: str) -> str:
    return (
        teks.replace("{{char}}", char_name)
        .replace("{{user}}", USER_NAME)
        .replace("<START>", "\n[Contoh Dialog]\n")
    )


def susun_instruction(char_data: dict) -> str:
    char_name = char_data["name"]
    bagian = []

    if char_data["personality"]:
        bagian.append(f"Kepribadian: {char_data['personality']}")
    if char_data["scenario"]:
        bagian.append(f"Skenario Saat Ini:\n{char_data['scenario']}")
    bagian.append(f"Lawan bicara kamu adalah {USER_NAME} ({USER_PERSONA}).")
    if char_data["mes_example"]:
        bagian.append(f"Contoh Gaya Bicara:\n{char_data['mes_example']}")

    return ganti_placeholder("\n\n".join(bagian), char_name)


def siapkan_semua_lore(char_data: dict) -> list[dict]:
    char_name = char_data["name"]
    hasil = []
    for entry in char_data.get("lorebook", []):
        sig = "|".join(sorted(entry["keys"])) + "::" + entry["content"]
        hasil.append({
            "sig": sig,
            "keys": entry["keys"],
            "content": ganti_placeholder(entry["content"], char_name),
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

    async def buat_karakter(self, char_data: dict, instruction: str) -> str:
        char_name = char_data["name"]
        greeting = ganti_placeholder(char_data["first_mes"], char_name) if char_data["first_mes"] else ""
        desc = ganti_placeholder(char_data["description"], char_name)

        base_rules = [f"Tetap dalam karakter sebagai {char_name}."]
        global_prompt = load_global_system_prompt(char_name=char_name, user_name=USER_NAME)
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

    async def buat_chat(self, remote_char_id: str, title: str) -> str:
        payload = {
            "title": title,
            "character_ids": [remote_char_id],
            "user_name": USER_NAME,
        }
        res = await self.client.post("/v1/chats", json=payload)
        res.raise_for_status()
        return res.json()["id"]

    async def kirim_pesan_dan_generate(self, chat_id: str, char_name: str, teks_user: str) -> str:
        msg_res = await self.client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"role": "user", "name": USER_NAME, "content": teks_user},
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

    async def tutup(self) -> None:
        await self.client.aclose()


class CharacterBot(discord.Client):
    def __init__(
        self,
        char_id: str,
        char_data: dict,
        png_path: str,
        trigger_names: list[str],
        bridge: PerchanceBridgeClient,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.char_id = char_id
        self.char_data = char_data
        self.png_path = png_path
        self.trigger_names = trigger_names
        self.trigger_patterns = [
            re.compile(rf"\b{re.escape(n.strip())}\b", flags=re.IGNORECASE)
            for n in trigger_names
            if n.strip()
        ]
        self.all_lore = siapkan_semua_lore(char_data)
        self.bridge = bridge
        self.state_file = os.path.join(HISTORY_FOLDER, f"{char_id}_state.json")
        self.state = self.muat_state()
        self._session_lock = asyncio.Lock()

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
        return any(p.search(teks) for p in self.trigger_patterns)

    async def pastikan_sesi_bridge(self) -> str:
        async with self._session_lock:
            if not self.state.get("remote_char_id"):
                instruction = susun_instruction(self.char_data)
                remote_char_id = await self.bridge.buat_karakter(self.char_data, instruction)
                self.state["remote_char_id"] = remote_char_id
                self.state["synced_lore_sigs"] = []
                self.simpan_state()

            remote_char_id = self.state["remote_char_id"]
            synced_set = set(self.state.get("synced_lore_sigs", []))
            lore_baru = [item for item in self.all_lore if item["sig"] not in synced_set]

            if lore_baru:
                await self.bridge.tambah_lore(remote_char_id, lore_baru)
                for item in lore_baru:
                    synced_set.add(item["sig"])
                self.state["synced_lore_sigs"] = list(synced_set)
                self.simpan_state()
                print(f"[LORE {self.char_data['name']}] {len(lore_baru)} lore disinkronkan ke bridge.")

            if not self.state.get("chat_id"):
                chat_id = await self.bridge.buat_chat(
                    remote_char_id,
                    f"Discord-{self.char_data['name']}",
                )
                self.state["chat_id"] = chat_id
                self.simpan_state()

            return self.state["chat_id"]

    async def _reset_state_remote(self) -> None:
        async with self._session_lock:
            self.state.pop("remote_char_id", None)
            self.state.pop("chat_id", None)
            self.state["synced_lore_sigs"] = []
            self.simpan_state()

    async def on_ready(self) -> None:
        jumlah_lore = len(self.char_data.get("lorebook", []))
        print(
            f"[AKTIF] {self.char_data['name']} online sebagai {self.user} "
            f"| Lorebook aktif di PNG: {jumlah_lore} | Trigger: {self.trigger_names}"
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

        if not (is_mentioned or is_reply or is_dm or is_name_triggered):
            return

        teks_user = re.sub(rf"<@!?{self.user.id}>", "", message.content).strip()

        if teks_user.lower() == "!reset":
            async with self._session_lock:
                if self.state.get("remote_char_id"):
                    try:
                        chat_baru = await self.bridge.buat_chat(
                            self.state["remote_char_id"],
                            f"Discord-{self.char_data['name']}",
                        )
                        self.state["chat_id"] = chat_baru
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code == 404:
                            self.state.pop("remote_char_id", None)
                            self.state.pop("chat_id", None)
                            self.state["synced_lore_sigs"] = []
                        else:
                            raise
                    self.simpan_state()
            await message.reply(f"*Ingatan obrolan {self.char_data['name']} telah di-reset.*")
            return

        if not teks_user:
            return

        async with message.channel.typing():
            try:
                chat_id = await self.pastikan_sesi_bridge()
                try:
                    balasan = await self.bridge.kirim_pesan_dan_generate(
                        chat_id=chat_id,
                        char_name=self.char_data["name"],
                        teks_user=teks_user,
                    )
                except httpx.HTTPStatusError as e:
                    # Jika DB bridge baru di-reset (404), buat ulang sesi otomatis 1x
                    if e.response.status_code == 404:
                        await self._reset_state_remote()
                        chat_id = await self.pastikan_sesi_bridge()
                        balasan = await self.bridge.kirim_pesan_dan_generate(
                            chat_id=chat_id,
                            char_name=self.char_data["name"],
                            teks_user=teks_user,
                        )
                    else:
                        raise

                if not balasan:
                    balasan = "*(Tidak ada balasan teks yang diterima dari server bridge.)*"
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
            kandidat_nama = [char_data["name"], char_id] + NAME_ALIASES.get(char_id.lower(), [])
            trigger_names = list(dict.fromkeys([n.strip() for n in kandidat_nama if n and n.strip()]))

            bot = CharacterBot(
                char_id=char_id,
                char_data=char_data,
                png_path=png_path,
                trigger_names=trigger_names,
                bridge=bridge,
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