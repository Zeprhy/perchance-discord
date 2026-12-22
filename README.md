# Perchance Discord RP Bot

> **Proyek Pribadi — All Rights Reserved**  
> Lisensi: [`LICENSE`](LICENSE) · Keamanan: [`SECURITY.md`](SECURITY.md) · Kontribusi: [`CONTRIBUTING.md`](CONTRIBUTING.md)  
> **Tidak menerima PR/Issue publik.** Dokumentasi ini untuk referensi pemilik & deployment sendiri.

> ⚠️ **DISCLAIMER PENTING**  
> Proyek ini dibagikan **as-is (sebagaimana adanya)** tanpa jaminan apapun — baik tersurat maupun tersirat.  
> **Penulis tidak bertanggung jawab** atas: kerusakan sistem, kebocoran data, pemblokiran/ban akun Discord,  
> masalah hukum, kerugian finansial, atau kerusakan reputasi akibat penggunaan, modifikasi, atau deployment kode ini.  
> **Gunakan sepenuhnya risiko Anda sendiri.**  
> 
> **Data sensitif TIDAK TERMASUK** dalam repositori ini (sudah di-`.gitignore`):  
> - Token bot Discord (`.env`, `*.token`)  
> - Server bridge Perchance (`bridge/` — browser profile, cookies, session)  
> - State karakter & memori (`history/*.json`)  
> - Kartu karakter & token (`characters/*.png`, `characters/*.token`)  
> - Log runtime (`logs/`)  
> Setiap deployment **wajib menyiapkan sendiri** per `.env.example` dan struktur folder.

Bot roleplay Discord multi-karakter yang terhubung ke server lokal `perchance-chat-api`
(folder `bridge/`). Setiap file karakter `.png` di `characters/` dijalankan sebagai
akun bot Discord sendiri, dengan sesi, lorebook, memori, dan persona yang tersinkron
ke bridge.

## Quick Start (Ringkas)

```bash
# 1. Clone & setup environment
git clone <repo-url>
cd perchance-discord-rp
cp .env.example .env          # isi token Discord & bridge
setup_env.bat                 # install requirements, buat folder runtime

# 2. Siapkan bridge & karakter (manual, tidak di-repo)
#    - bridge/  → server perchance-chat-api + bridge/.env
#    - characters/  → file .png & .token per bot

# 3. Jalankan
start_rp.bat                  # atau: python bot_monitor.py
```

> **Catatan**: `bridge/`, `characters/`, `history/`, `logs/`, `.env` **tidak di-commit** (lihat `.gitignore`). Setiap deployment harus menyiapkan sendiri.

---

## Struktur Proyek

```
core/        Inti runtime: config, bridge client, sesi, state, routing, prompt, logging, continuity
commands/    Handler perintah: router, aksi, roleplay, gambar, sesi/memori, persona
ui/          Format balasan RP, embed bantuan, style.txt
tools/       GUI Bot Monitor (host) + Runtime Manager (native/docker) + CLI editor lorebook
behaviour/   GlobalSystemPrompt.txt, UserPersona.txt, Trigger.txt, CharacterPrompt/<id>.txt
characters/  File kartu karakter (*.png) dan token bot (*.token)
history/     State runtime per karakter (*_state.json, flag avatar)
logs/        Log runtime bot.log dan monitor-YYYYMMDD.log
bridge/      Server lokal perchance-chat-api (tidak di-commit ke git)
tests/       Unit test
main.py          Entry point bot Discord
bot_monitor.py   Entry point GUI Bot Monitor
```

## Kebutuhan

- Windows 10/11
- Python 3.11+ (disarankan sesuai versi di `requirements.txt`)
- Server bridge lokal di `bridge/` beserta dependensinya (sudah termasuk di `requirements.txt`)
- Edge/Chrome dengan CDP aktif di port `9222` untuk verifikasi/generasi Perchance
- File karakter `characters/<id>.png` dan `characters/<id>.token`

## Setup

1. Jalankan `setup_env.bat` (membuat folder runtime dan memasang `requirements.txt`).
2. Siapkan folder `bridge/` berisi server `perchance-chat-api` dan file `bridge/.env`
   (contoh: `ACC_CHROME_CDP_URL=http://127.0.0.1:9222`, `ACC_IMAGE_PROVIDER=perchance`).
3. Salin kartu karakter `.png` dan token bot `.token` ke `characters/`.
4. Opsional: salin `.env.example` menjadi `.env` lalu sesuaikan nilainya bila perlu.
5. Jalankan `start_rp.bat` (membuka Edge CDP lalu Bot Monitor) atau langsung
   `python bot_monitor.py`.

Bot Monitor default memakai **Native Runtime**: menyalakan bridge, menunggu `/v1/health`,
lalu menyalakan bot Discord. GUI terdiri dari dua halaman bertema warm minimalist:
dashboard status/kontrol runtime/roleplay dan halaman **Pengaturan Roleplay** (tombol kartu
`🎭 Pengaturan Roleplay` dengan tombol `← Kembali` di kiri atas). Halaman roleplay mengatur
panjang dialog RP (`Pendek` / `Sedang` / `Panjang`) lengkap dengan contoh hasil; pilihan
disimpan ke `history/runtime_settings.json` dan langsung dipakai bot pada balasan RP
berikutnya tanpa restart. Mode khusus seperti `!text` tetap memakai gaya singkatnya sendiri.
Bridge juga bisa dijalankan manual dari folder `bridge/`:

```
python -m uvicorn perchance_chat_api.main:app --host 127.0.0.1 --port 8000
```

## Docker Compose (Opsional)

`docker-compose.yml` menyediakan dua service: `bridge` (Playwright/Chromium + volume
`bridge/data`, healthcheck `/v1/health`) dan `bot` (`python main.py`, volume `characters/`,
`history/`, `behaviour/`, `logs/`, `env_file: .env`, menunggu `bridge` sehat).

```bash
cp .env.example .env
cp bridge/.env.example bridge/.env   # bila bridge/.env belum ada
docker compose up -d --build
docker compose logs -f bot
```

Catatan Docker:

- Di dalam network compose, bot otomatis memakai `PERCHANCE_API_URL=http://bridge:8000`
  (bukan `127.0.0.1`); bridge hanya di-publish ke `127.0.0.1:8000` di host.
- `ACC_HEADLESS` default `true` di container; bisa arahkan `BRIDGE_CDP_URL` ke browser CDP
  host bila perlu. `ACC_DB_PATH`/`ACC_DATA_DIR` diarahkan ke volume `/app/data`.
- **`tools/monitor.py` (GUI Tkinter) sengaja tidak dijalankan di container** karena butuh
  display dan path Python Windows. Perannya di Docker diganti `restart: unless-stopped` +
  healthcheck; GUI Bot Monitor tetap dipakai di host Windows.
- `.env`, `bridge/.env`, karakter, history, log, dan prompt aktif tidak di-bake ke image
  (lihat `Dockerfile`, `bridge/Dockerfile`, `.dockerignore`).

## Runtime Manager GUI (Native / Docker)

Bot Monitor kini menjadi **Control Plane** untuk dua runtime dengan antarmuka seragam
(`preflight`, `status`, `start`, `stop`, `logs`):

- **Native** — menjalankan bridge (`python -m uvicorn ...`) dan bot (`python -u main.py`)
  sebagai proses lokal Windows seperti sebelumnya. Tidak membutuhkan Docker.
- **Docker** — menjalankan kedua service lewat `docker compose` dari root proyek
  (`docker compose up -d --build`, `stop`, `restart <service>`, `logs`).

Kontrol di kartu **Runtime** dashboard:

- Pilihan **Native / Docker**.
- **Validate** — preflight runtime terpilih:
  - Native: lokasi Python, `main.py`, paket bridge, ketersediaan port 8000, serta warning
    bila `.env`/`bridge/.env` belum ada.
  - Docker: Docker CLI + Compose, Docker daemon (`docker info`), `docker-compose.yml`,
    validasi `docker compose config -q`, port 8000, dan warning env file.
  - Keduanya juga melaporkan konflik runtime (proses native dan container Docker aktif
    bersamaan, port 8000 dipakai proses lain, atau PID file native basi).
- **Apply & Restart** — memvalidasi target, menghentikan runtime lama secara aman lebih
  dulu, memverifikasi sudah berhenti, baru menjalankan runtime target (tidak pernah dua
  runtime aktif bersamaan). Bila start target gagal setelah runtime lama dihentikan,
  manager mencoba rollback ke runtime sebelumnya dan melaporkan hasilnya. Pilihan runtime
  yang berhasil disimpan di `history/runtime_settings.json` (`runtime_mode`) dan dipulihkan
  saat GUI dibuka lagi.

Catatan keamanan data & kompatibilitas:

- Saat berpindah ke Docker, GUI memakai `docker compose stop` (bukan `down`, dan tidak
  pernah `down -v`); container dihentikan tetapi volume/data (`bridge/data`, `characters`,
  `history`, `behaviour`, `logs`) tetap utuh.
- **Terminate Semua** menghentikan runtime aktif lalu menutup GUI; di mode Docker tetap
  memakai `stop` tanpa menghapus volume.
- Tombol **Cek Log API/Bot** membaca output proses native atau `docker compose logs` untuk
  service terkait; **Restart API/Bot** me-restart proses native atau service Docker aktif.
  **Cek Health Server** tetap memanggil `/v1/health` di `PERCHANCE_API_URL`.
- Mode Native tetap default dan bisa berjalan tanpa Docker terpasang; Docker hanya
  diprobe untuk deteksi konflik saat CLI-nya tersedia dan wajib saat mode Docker
  divalidasi/dijalankan.
- Saat mode Docker tersimpan, `start_rp.bat` melewati persiapan Edge CDP/Validator native
  dan langsung membuka Bot Monitor (GUI tetap di host Windows).
- `docker compose` manual di bagian atas tetap bisa dipakai; jangan menjalankan native dan
  Docker bersamaan.

## Konfigurasi Environment

Semua opsional; dibaca dari environment atau file `.env` di root proyek:

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `PERCHANCE_API_URL` | `http://127.0.0.1:8000` | URL server bridge |
| `PERCHANCE_BEARER_TOKEN` | kosong | Samakan dengan `ACC_API_KEY` bridge bila diisi |
| `PERCHANCE_CDP_URL` | `http://127.0.0.1:9222` | CDP browser untuk preflight startup |
| `PERCHANCE_HTTP_TIMEOUT` | `300` | Timeout request bot ke bridge (detik) |
| `BRIDGE_STARTUP_WAIT` | `90` | Batas tunggu health bridge saat startup (detik) |
| `BRIDGE_MAX_CONNECTIONS` | `20` | Batas maksimal koneksi HTTP pool ke bridge (`httpx.Limits`) |
| `BRIDGE_MAX_KEEPALIVE` | `10` | Batas koneksi keep-alive yang dipertahankan ke bridge |
| `STREAM_REPLIES` | `true` | Stream balasan via `/generate/stream` dengan preview live |
| `GROUP_RP_ENABLED` | `true` | Group RP: konteks lintas karakter & reaksi berantai |
| `GROUP_CHAIN_MAX_DEPTH` | `2` | Batas kedalaman reaksi berantai antar-karakter |
| `GROUP_MAX_TARGETS_PER_REPLY` | `2` | Maksimal karakter yang bereaksi per balasan |
| `GROUP_REACTION_COOLDOWN` | `12` | Jeda minimal (detik) reaksi ke karakter yang sama di channel |
| `GROUP_PROACTIVE_ENABLED` | `true` | Inisiatif group RP: karakter memulai topik saat channel sepi (1+ karakter, termasuk DM satu karakter) |
| `GROUP_PROACTIVE_IDLE_SECONDS` | `180` | Lama channel tanpa aktivitas sebelum inisiatif boleh jalan |
| `GROUP_PROACTIVE_COOLDOWN` | `300` | Jeda minimal (detik) antar inisiatif di channel yang sama |
| `GROUP_PROACTIVE_MAX_PER_HOUR` | `3` | Kuota maksimal inisiatif per channel per jam |
| `GROUP_PROACTIVE_CHECK_INTERVAL` | `30` | Interval loop pengecekan inisiatif (detik) |
| `SCENE_EVENTS_ENABLED` | `true` | Event adegan bersama acak (cuaca/gangguan/suasana) |
| `SCENE_EVENT_CHANCE` | `0.35` | Peluang event adegan acak tiap putaran inisiatif |
| `PROACTIVE_PAIR_EVERY` | `3` | Tiap berapa putaran inisiatif dipakai percakapan pasangan karakter |
| `NUDGE_ENABLED` | `true` | Aktifkan Nudge (GUI kontrol interaksi otomatis per-channel) |
| `NUDGE_TALKATIVENESS` | `balanced` | Default talkativeness: silent|shy|balanced|talkative|very_talkative |
| `NUDGE_SCENE_EVENT_FREQUENCY` | `occasional` | Default frekuensi event adegan: rare|occasional|frequent|very_frequent |
| `ORPHAN_CLEANUP_ENABLED` | `true` | Bersihkan karakter/chat remote yatim saat bot utama startup |
| `ORPHAN_CLEANUP_GRACE_SECONDS` | `60` | Remote yang lebih baru dari ini tidak dianggap orphan |
| `ENERGY_DECAY_PER_TURN` | `2` | Pengurangan energi karakter tiap giliran RP |
| `ENERGY_LOW_THRESHOLD` | `20` | Ambang energi rendah yang memicu mood `Ngantuk` |
| `SLEEP_ENERGY_RESTORE` | `100` | Energi karakter setelah `!sleep` |
| `EMOTION_JEALOUSY_DECAY_PER_TURN` | `2` | Pengurangan cemburu tiap giliran tanpa mention karakter lain |
| `EMOTION_TRUST_DECAY_PER_TURN` | `0` | Pengurangan trust tiap giliran tanpa mention karakter lain |
| `EMOTION_PROACTIVE_THRESHOLD` | `70` | Ambang energi minimum agar karakter siap memulai inisiatif proaktif |
| `VN_ENABLED` | `false` | Default awal tombol pilihan Visual Novel (bisa diubah lewat `!vn on/off`) |
| `RP_DIALOGUE_LENGTH` | `medium` | Default awal panjang dialog RP (`short`/`medium`/`long`); bisa diubah dari GUI Bot Monitor |
| `LOG_FORMAT` | `text` | Format log bot: `text` (ramah GUI monitor) atau `json` (structured logging) |
| `DEFAULT_USER_NAME` | `User` | Nama user default bila `UserPersona.txt` kosong |
| `DEFAULT_USER_PERSONA` | kosong | Deskripsi user default |

## Perintah Discord

- `!help` — daftar perintah.
- `!persona [nama | deskripsi]` — lihat/ubah persona user. Perubahan membuat sesi remote
  karakter dibuat ulang dan sesi remote lama dibersihkan.
- `!lang [id/en/jp]` — lihat/ubah bahasa balasan karakter secara runtime (alias:
  `indonesia`, `english`, `japanese`; default `id`). Disimpan di
  `history/runtime_settings.json` dan disuntikkan ke prompt global serta instruksi generate.
- `!profile [@karakter]` — profil karakter, HUD status, trigger, dan memori aktif.
- `!relationship [±N|nilai]` (alias `!affinity`) — lihat affinity, sikap, dan matriks
  hubungan antar karakter; `+10`/`-5` mengubah relatif, angka mengubah absolut. Saat
  label naik ke `Dekat`, scene khusus terbuka.
- `!ooc <tanya>` / `!scene <lokasi | waktu | suasana>` / `!event [random|<deskripsi>]` / `!timeskip <waktu>` — kontrol roleplay dan scene adegan bersama.
- `!nudge` — buka GUI pengaturan interaksi otomatis per-channel (Nudge): main toggle, talkativeness, scene event frequency, dan toggle interaksi.
- `!schedule [list|add|apply|remove]` (alias `!calendar`) — kelola jadwal/event cerita:
  `!schedule add <judul> | <waktu> | <lokasi> | <suasana>`, `list`, `apply <nomor>`
  (menulis field non-kosong ke `world_state`), `remove <nomor>`.
- `!outfit [pakaian]` / `!mode [mode]` — lihat atau ganti outfit/mode karakter.
- `!mind <@karakter>` (alias `!peek`) — baca pikiran karakter lewat chat sementara,
  hasil ditampilkan sebagai spoiler tanpa mengotori riwayat RP utama.
- `!text <@karakter> <pesan>` — chat HP/SMS singkat dengan tampilan Phone UI.
- `!tod <@karakter> [truth/dare]` — main Truth or Dare bersama karakter target.
- `!sleep <@karakter>` — karakter target tidur/istirahat: ringkas memori, pulihkan
  energi, lanjut ke pagi baru. (Yang tidur adalah karakter, bukan user.)
- `!regenerate` (alias `!regen`, `!ulang`) — buat ulang balasan karakter terakhir.
- `!continue [arahan]` (alias `!lanjut`) — lanjutkan balasan terakhir yang terpotong;
  hasil digabung ke balasan lama dan pesan Discord diperbarui.
- `!edit <teks>` — ganti teks balasan karakter terakhir di Discord dan histori remote.
- `!vn on/off` — toggle tombol pilihan Visual Novel di bawah balasan RP (default off).
  Saat aktif, blok pilihan di akhir balasan diubah menjadi tombol dan teks opsinya
  dibersihkan dari body pesan; tombol tetap mengikuti batas komponen Discord.
- `!imagine` — ilustrasi kejadian RP saat ini (prompt disusun langsung dari kartu +
  konteks, tanpa panggilan LLM ScenePainter tambahan).
- `!generate_image <prompt>` — gambar custom (tidak mengotori riwayat RP).
- `!reset` — reset obrolan karakter terpilih (chat Discord tetap ada).
- `!sweep` — reset chat & ringkas memori **semua karakter**; chat Discord dibersihkan
  sekali oleh responder.
- `!clear` — hapus seluruh riwayat & memori **semua karakter**; chat Discord dibersihkan
  sekali oleh responder.
- Aksi: `!hug`, `!give <hadiah>`, `!pat`, `!massage`, `!kiss`, `!spank`, `!squeeze`, `!kick`
  (bisa dengan `prompt: ...`).

Aturan pemilihan responder: DM ke bot selalu dijawab bot penerima; mention beberapa bot
dipilih ID bot terkecil; reply ke bot dijawab bot yang di-reply; tanpa keduanya dipakai
karakter utama (urutan file di `characters/`). Aksi dengan `@mention` ganda juga hanya
diekspos oleh responder.

Group RP: sebelum generate, tiap karakter menerima konteks pesan user & karakter lain di
channel sejak giliran terakhirnya. Bila balasan menyebut nama karakter lain (atau
`@mention`), karakter tersebut dijadwalkan merespons dengan batas kedalaman, cooldown, dan
maksimal target di atas agar percakapan tidak berputar tanpa henti.

## Trigger Text Routing (Priority 5)

Trigger per karakter dari `behaviour/Trigger.txt` dapat mempengaruhi routing reaktif sebagai
prioritas kelima (sesudah direct address, sebelum *None*).

**Urutan prioritas routing:**
1. Discord mention (`<@!id>`)
2. Reply-to pesan bot lain
3. DM channel → receiving_bot
4. Direct address (nama di awal teks)
5. **Hybrid text trigger** — klasifikasi *invocation* vs *topic* (Priority 5)
6. *None* (tidak ada addressee)

**Klasifikasi *Invocation* (mendorong routing ke karakter):**
- Sapaan/peri starting: `halo`, `hai`, `hey` di awal atau sebelum trigger
- *Vocative*: `mbak X`, `kak X`, `mas X` sebelum trigger
- Suffix hormat setelah trigger: `X-san`, `X-sama`, `X-kun`, `X-chan`
- Trigger itu sendiri bentuk vocative (mis. `mbak rena`) → invocation

**Klasifikasi *Topic* (menghindari routing):**
- Frasa *topic exclusion*: `menurutku`, `tentang`, `pendapat`, `dengan`, `kata`, `berkata`,
  `bahwa`, `dengan`, `pendapat`, `pikiran`, `tadi`, `sudah`, `pernah`, `lalu`, `kemarin`,
  `sebelumnya`, `suka`, `cinta`, `namanya`, `sebut`, `disebut`, `bilang`
- Trigger berada di tengah tanpa konteks pemanggilan (hanya disebut sebagai topik/konteks)

**Contoh kasus:**
| Input | Hasil routing |
|---|---|
| `Halo Seika` | Seika (greeting + trigger) |
| `Seika halo` | Seika (Priority 4) |
| `Mbak Rena, bisa bantu?` | Rena (vocative) |
| `Rena, apa pendapatmu tentang Seika?` | Rena (direct address Priority 4) |
| `Menurutku Seika benar.` | *None* (topic exclusion) |
| `Aku tadi berbicara dengan Rena.` | *None* (topic exclusion) |
| `Aku suka pendapat Seika.` | *None* (topic exclusion) |
| `Halo Rena dan Seika` | *None* (ambiguous) |
| `Hai, Rena-san!` | Rena (honorific) |
| `*` (global `halo semua, kumpul`) | Distributed ke semua karakter sebagai trigger, tetapi tidak otomatis memicu *group-call*; jika beberapa karakter cocok, hasil → *None* (ambiguous) |

**Catatan global `*`:**
Baris `* = halo semua, kumpul` di `Trigger.txt` menambahkan frasa tersebut ke trigger SETIAP karakter. Jika pesan cocok `halo semua` dan dua karakter terpicu, hasilnya *ambiguous* → *None* (tidak auto-fallback). *Global trigger ini bersifat distribusi, bukan orchestration grup.*

**Prioritas tetap dipertahankan:**
- Mention → reply → DM → direct address → trigger invocation → None
- Direct address di awal teks (Priority 4) tetap menang sebelum trigger (Priority 5).

Bila `GROUP_PROACTIVE_ENABLED=true`, bot mengecek channel yang sudah sepi dan memilih satu
karakter (1+ karakter, termasuk satu karakter di DM) untuk memulai inisiatif lewat generate
yang sama tanpa mengirim pesan user palsu ke histori. Varian inisiatif berotasi: ajak user
(`invite`), kirim pesan chat singkat (`text`), atau melakukan sesuatu sendirian (`solo`). Saat
ada ≥2 karakter dan giliran inisiatif mencapai `PROACTIVE_PAIR_EVERY`, dua karakter bisa
berbincang satu sama lain tanpa pemicu user. Event adegan acak (`SCENE_EVENTS_ENABLED`)
dapat muncul saat inisiatif dan ditampilkan kepada semua karakter. Dibatasi kuota per jam,
cooldown, dan jeda antar inisiatif; default aktif.

## Nudge — Kontrol Interaksi Otomatis per-Channel (GUI)

Nudge memungkinkan user mengatur seberapa aktif karakter melakukan interaksi
otomatis langsung melalui Discord, tanpa mengedit `.env`. Buka dengan command
`!nudge` di channel yang diinginkan.

**Pengaturan utama:**
- **Main Toggle** — aktifkan/nonaktifkan Nudge untuk channel ini. Ketika dimatikan, tidak ada inisiatif otomatis.
- **Talkativeness** — 5 preset (Silent, Shy, Balanced, Talkative, Very Talkative) yang memengaruhi probabilitas kesempatan inisiatif. Cooldown, idle threshold, dan hourly limit tetap hard limits; talkativeness tinggi tidak melewati batas ini.
- **Scene Event Frequency** — 4 tier (Rare, Occasional, Frequent, Very Frequent) yang menentukan peluang event adegan acak, terpisah dari Talkativeness.
- **Interaction Behavior** — toggle independen untuk karakter-ke-karakter, karakter-ke-user, aktivitas solo, dan event adegan acak.

**Advanced Settings** (via modal): minimum idle duration, cooldown, maks interaksi per jam, dan jeda minimum antar scene event.

**Per-channel:** setiap channel punya pengaturan sendiri. Channel tanpa override mewarisi nilai dari `.env`. Reset to Default menghapus override dan kembali ke `.env`.

**Permission:** hanya administrator atau pengguna dengan `manage_channels` yang dapat mengubah pengaturan. DM diizinkan tanpa check guild.

**Backward compatibility:** `GROUP_PROACTIVE_ENABLED=false` di `.env` adalah master switch — Nudge per-channel tidak boleh mengaktifkannya. Pengubahan via GUI berlaku tanpa restart dan persist setelah restart.

## Prompt Karakter (Overlay)

Setiap karakter bisa punya instruksi tambahan sendiri di
`behaviour/CharacterPrompt/<char_id>.txt` (nama file sama dengan `<char_id>.png`).
Templat contoh ada di `behaviour/CharacterPrompt/example.txt.example`; file `*.txt` asli
di-ignore git.

- Default **additif**: isi digabung ke prompt setelah overlay global; placeholder
  `{{char}}` dan `{{user}}` diproses seperti prompt lain.
- Bila baris non-kosong pertama berisi `[OVERRIDE]`, isi file menggantikan global prompt
  untuk karakter tersebut.
- Prioritas perakitan: instruksi mode/runtime (bahasa, panjang dialog, VN, `!tod`, dll.) tetap
  di atas, lalu overlay karakter, lalu konteks roleplay/global.
- Aturan bahasa di prompt global memakai placeholder `{{language_rules}}`; prompt lokal lama
  yang masih berisi blok `[Language Rules - CRITICAL]` hardcoded otomatis ditimpa aturan
  bahasa runtime (`!lang`) saat dimuat.
- File di-cache berdasarkan mtime; edit langsung berlaku tanpa restart. File kosong
  diabaikan.

## Lorebook & Kontinuitas Adegan

Editor lorebook remote (memakai endpoint bridge `POST/GET/PATCH/DELETE /v1/lore`):

```bash
python -m tools.lore_editor list --char Seika
python -m tools.lore_editor list --char Seika --json
python -m tools.lore_editor add --char Seika --keys "teh,kafe" \
  --content "Seika suka teh hangat di kafe dekat stasiun." \
  --position before --priority 2 --comment "fakta tetap"
python -m tools.lore_editor edit --lore-id lore_xxx --priority 5 --disable
python -m tools.lore_editor delete --lore-id lore_xxx        # minta konfirmasi; --yes untuk lewati
```

CLI memakai `PERCHANCE_API_URL` dan `PERCHANCE_BEARER_TOKEN` yang sama dengan bot. Catatan:
saat kartu karakter berubah (atau sesi remote dibuat ulang), bot menyinkronkan ulang lore
dari kartu sehingga entri manual bisa tertimpa aturan sinkronisasi tersebut.

**Scene continuity checker** (`core/continuity.py`) berjalan otomatis sebelum generate:
memeriksa lokasi/waktu/suasana (`world_state`), outfit, mode, keberadaan nama karakter
(termasuk apakah terdaftar di `RPGroupCoordinator`), serta konflik waktu vs suasana.
Temuan ditambahkan ke `extra_instruction` sebagai blok
`[KONTINUITAS ADEGAN — peringatan, bukan larangan]`, tidak memblokir balasan. Lengkapi
adegan lewat `!scene`, `!timeskip`, `!outfit`, dan `!mode` untuk menghilangkan peringatan.

## Observability

- **Structured logging**: set `LOG_FORMAT=json` agar `logs/bot.log` dan stdout berisi JSON
  per baris (`ts`, `level`, `logger`, `message`, `event`, `correlation_id`, `char_id`,
  `chat_id`, `channel_id`, `message_id`, `duration_ms`, `status`). Correlation id dibuat
  per pesan Discord dan diteruskan ke bridge lewat header `X-Correlation-ID`.
- Isi pesan mentah, token, dan rahasia tidak ditulis ke log; field hanya metadata.
- **Metrik Prometheus bridge**: `GET http://127.0.0.1:8000/metrics` (request duration,
  generate counter, stream token, error, active chars, memory chars). Lindungi dengan
  `ACC_METRICS_TOKEN` di `bridge/.env`; kirim lewat header `X-Metrics-Token: <token>`
  (atau Bearer token terpisah dari `ACC_API_KEY`). Log bridge diatur `ACC_LOG_FORMAT=json|text`.

## Tools Developer

- **Secret scanner**: `python -m tools.scan_secrets .` memindai token Discord/Bearer di repo
  (termasuk `.env`, kecuali `.env.example`) dan melewati jalur runtime/sensitif (`bridge/`,
  `history/`, `characters/`, `logs/`, `backups/`, dll.); exit `1` bila ada temuan. Workflow
  CI ada di `.github/workflows/secret-scan.yml`.
- **Character template generator**:
  `python -m tools.gen_character --name "Rena Oomiya" --archetype tsundere` membuat overlay
  `behaviour/CharacterPrompt/<nama>.txt` (arketipe `tsundere`/`yandere`/`kuudere`/`dandere`)
  dan menambahkan baris trigger secara idempoten; `--force` menimpa overlay. File `.png` dan
  `.token` karakter tetap disiapkan manual di `characters/`.
- **Prompt Playground**:
  `python -m tools.prompt_playground --char Seika --dry-run` merender prompt lengkap tanpa
  menghubungi bridge; `--send` (dengan konfirmasi, atau `--yes`) mengirim ke bridge.
  Opsi lain: `--context <file>`, `--user-name`, `--user-persona`, `--message`.

## Pengujian

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Atau jalankan `pytest` langsung dari root proyek.

Golden-master prompt offline ada di `tests/golden/` (`case.json` + `expected.txt`,
dibandingkan via `tools/golden.py`). Mode live hanya aktif bila `RUN_LIVE_GOLDEN=1`.

## Backup & Restore

```powershell
# Backup history/, characters/, behaviour/, bridge/data/ (SQLite via sqlite3 backup API)
python -m tools.backup --output-dir backups --retention 7

# Sertakan .env (berisi rahasia - simpan arsip dengan aman)
python -m tools.backup --include-env

# Dry-run tanpa menulis arsip
python -m tools.backup --dry-run

# Restore ke direktori target (verifikasi checksum dulu; --force untuk menimpa)
python -m tools.restore backups/backup-YYYYMMDD-HHMMSS-xxxxxx.zip . --force
```

Arsip berisi `manifest.json` dengan SHA-256 setiap file; checksum rusak ditolak saat
restore. Backup dengan sumber kosong ditolak (exit `1`) agar tidak menghasilkan arsip yang
tidak bisa direstore. Restore mengekstrak ke direktori sementara lalu mengganti item top-level
dengan rollback otomatis bila gagal. Jadwalkan lewat Task Scheduler/cron, misalnya
`python -m tools.backup --retention 7` harian. Folder `backups/` di-ignore git.

## Catatan Operasional

- State per karakter disimpan atomik di `history/<id>_state.json`. File korup otomatis
  dibackup menjadi `*.corrupt-<timestamp>` lalu state direset.
- Pengaturan chat yang dibuat/dimigrasikan otomatis: `num_messages=1`,
  `max_context_messages=30`, `top_n_lore=6`, `include_memory=True`, `include_lore=True`,
  `auto_memory=True`, `auto_memory_every=24`.
- Endpoint memori bridge yang dipakai adalah `PATCH /v1/chats/{id}` (field `memory`),
  karena `PUT /v1/chats/{id}/memory` bridge membaca query parameter sehingga JSON body
  menghasilkan 422.
- Memori jangka panjang dinormalisasi menjadi blok `[TOPIC: nama] ... [/TOPIC]`
  (`core/memory.py`); memori lama tanpa topik otomatis masuk topik `Umum`. Konteks
  memori disuntik ke generate dengan anggaran 70% dari `MAX_MEMORY_CHARS`, dan
  `!profile` menampilkan jumlah topik. Saat memori dipadatkan, bagian terbaru
  (akhir topik) dipertahankan agar fakta terakhir tidak hilang.
- Emotional state machine (`core/emotion.py`) memproses aksi, giliran, dan tidur sebagai
  `EmotionEvent` (`apply_event`): mood/trust/cemburu/energi diperbarui eksplisit, energi
  rendah memprioritaskan mood `Ngantuk`, cemburu/trust meluruh sesuai
  `EMOTION_JEALOUSY_DECAY_PER_TURN`/`EMOTION_TRUST_DECAY_PER_TURN`, dan inisiatif proaktif
  hanya siap bila energi memenuhi `EMOTION_PROACTIVE_THRESHOLD`.
- Gambar memakai `POST /v1/chats/{id}/images` dengan `as_message=false` agar tidak
  mengotori riwayat percakapan RP.
- Persona, trigger, dan `ui/style.txt` di-cache berdasarkan mtime file sehingga tidak
  dibaca ulang setiap pesan.
- Bot Monitor menulis log ke `logs/monitor-YYYYMMDD.log`; bot menulis ke `logs/bot.log`.
  Pada mode Native, auto-restart monitor memakai backoff 3s, 10s, 30s (maksimal 3 kali per
  5 menit) dan tersedia tombol restart manual per proses. Pada mode Docker, restart
  otomatis mengikuti `restart: unless-stopped` + healthcheck Compose; tombol restart
  manual memanggil `docker compose restart <service>`. Runtime Manager menyimpan PID proses
  native managed di `history/runtime_native_pids.json` untuk deteksi PID basi/orphan.
- Jika bridge membalas 404 saat sesi dipakai, bot membersihkan sesi remote, membuat sesi
  baru, lalu mengirim ulang pesan user. Retry otomatis hanya untuk 429/502/503 saat
  generate; timeout tidak di-retry agar tidak menggandakan aksi.
- Regenerate/edit/continue memakai kloning chat via API bridge (buat chat baru, salin
  memori + settings + pesan, generate, baru hapus chat lama) karena bridge tidak punya
  endpoint hapus/edit pesan. Bila langkah gagal, chat lama tetap utuh. `!regenerate`
  dan tombol Regenerate membatalkan generasi streaming aktif (`GenerationToken`/
  `cancel_active`) sebelum mengambil giliran; preview parsial dibersihkan diam-diam.
- Orphan cleanup dijalankan bot utama saat startup: chat berjudul `Discord-*` /
  `ScenePainterTemp` dan karakter remote yang tidak direferensikan state lokal dihapus.
  Chat/karakter asing (di luar pola tersebut) dibiarkan, dan item berumur < grace
  dilewati untuk mencegah balapan dengan karakter yang baru dibuat.
