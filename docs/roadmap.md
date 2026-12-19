# Roadmap Fase 4 — Kualitas RP, Reliabilitas, DX & Ops

Status: **Sebagian diimplementasikan** — §1.1 overlay prompt, §1.4 proactive group RP, §2.3 structured logging + correlation ID, §2.4 `/metrics`, §4.2 Docker Compose, serta item §5 lorebook editor & scene continuity checker sudah selesai. Item lain masih rencana.
Target file: `docs/roadmap.md` (menggantikan seluruh isi lama)
Catatan: Fase 1–3 sudah selesai dan diarsipkan di git history (commit `52a419f`, `e910b45`, `69935e3`, `08de91e`). Baris ini satu-satunya jejak roadmap lama; sisanya ditulis ulang.

---

## 1. Peningkatan Kualitas RP (Prompt & Logika)

### 1.1 Character-specific prompt overlay — *Quick win*
**Kondisi saat ini:** `core/prompts.py` hanya memuat `behaviour/GlobalSystemPrompt.txt` + fallback `DEFAULT_GLOBAL_SYSTEM_PROMPT`; aturan bahasa (Indonesia) dan format ada di sana. `core/session.py` merakit `extra_instruction` dari konteks state + instruksi mode.

**Rencana:**
- Folder baru `behaviour/CharacterPrompt/` berisi `<char_id>.txt` (nama sama dengan file `.png`, tanpa ekstensi), plus `<char_id>.txt.example` sebagai templat.
- Fungsi baru `load_character_prompt(char_id, char_name)` di `core/prompts.py`, memakai `FileCache` yang sama, placeholder `{{char}}`/`{{user}}` diproses ulang.
- Prioritas perakitan di `core/session.py`: **instruksi mode khusus (`!tod`, `!sleep`) > panjang dialog runtime > overlay karakter > global prompt**. Overlay bersifat *additif*; override hanya jika ada penanda eksplisit `[OVERRIDE]`.
- Tambah pola ignore di `.gitignore` untuk `behaviour/CharacterPrompt/*.txt` (konsisten dengan file `behaviour/` lain yang sensitif) dan siapkan `.example`.
- Test: `tests/test_prompts.py` (file ada → dipakai, file kosong → abaikan, override menang, cache invalidate).

### 1.2 Memory summarization berbasis topik
**Kondisi saat ini:** `core/config.py` → `CHAT_SETTINGS` memakai `auto_memory=True`, `auto_memory_every=24`, `MAX_MEMORY_CHARS=6000`. Ringkasan linier via `POST /v1/chats/{id}/memory/summarize` (`core/bridge_client.py: ambil_dan_ringkas_memori`).

**Rencana:**
- Modul baru `core/memory.py`: parsing memori menjadi blok `[TOPIC: nama] ... [/TOPIC]` dengan fallback ke memori lama yang tidak berstruktur (migrasi tanpa reset).
- Saat ringkasan otomatis ke-24 (dan manual `!sleep`/`!sweep`), kelompokkan entri baru ke topik yang sudah ada atau buat topik baru; topik lama yang jarang dipakai dikompresi, bukan dihapus mentah-mentah.
- Anggaran `MAX_MEMORY_CHARS` dibagi: ringkasan topik + ekor percakapan terbaru (mis. 70/30) agar detail terakhir tidak hilang.
- Ekspos `format_memory_context()` untuk disuntik ke `extra_instruction`; `!profile` menampilkan jumlah topik.
- Test: fixture memori panjang, idempotensi summarization, batas karakter, backward compatibility.

### 1.3 Emotional State Machine eksplisit
**Kondisi saat ini:** `core/rpg_state.py` berisi konstanta (`MOODS`, `ENERGY_*`, `TRUST_*`, `JEALOUSY_*`) dan tabel delta aksi (`ACTION_MOODS`, `ACTION_TRUST_DELTAS`, `MENTION_JEALOUSY_DELTA=15`), diterapkan scattered di `commands/actions.py` dan `core/group.py`.

**Rencana:**
- Modul baru `core/emotion.py`: `EmotionalState` (mood, energy, trust, jealousy) + tabel transisi `(mood, trigger, threshold) -> mood_baru`, kurva decay (energy -2/giliran, jealousy turun saat tidak ada mention, trust lambat), dan priority rule (mis. energy rendah → `Ngantuk` mengalahkan `Salting`).
- Satu entry point `apply_event(state, event)` dipakai ulang oleh aksi, mention group, dan pergantian giliran; hapus duplikasi logika update.
- Config baru di `.env.example`: `EMOTION_JEALOUSY_DECAY_PER_TURN`, `EMOTION_TRUST_DECAY_PER_TURN`, `EMOTION_PROACTIVE_THRESHOLD`.
- State JSON lama tetap dibaca lewat `normalize_mood`/`clamp_*` (tanpa migrasi paksa).
- Test: matriks transisi, decay, prioritas, reject nilai di luar rentang.

### 1.4 Proactive Group RP
**Kondisi saat ini:** `core/group.py` hanya reaktif: `collect_context()` membaca history channel dan memicu reaksi berantai saat nama disebut (`GROUP_CHAIN_MAX_DEPTH=2`, cooldown 12 detik).

**Rencana:**
- Komponen `ProactiveScheduler` di `core/group.py` (atau `core/proactive.py`): cek idle channel (tidak ada pesan user N detik), pilih satu karakter, ambil inspirasi dari topik memori §1.2 + `world_state`, lalu kirim satu balasan inisiatif lewat jalur generate yang sama.
- Gunakan `bot.turn_lock` yang sudah ada, jeda antar inisiatif, kuota per jam, dan **tidak** jalan saat bridge tidak sehat / DM / channel tidak diizinkan.
- Config: `GROUP_PROACTIVE_ENABLED=false` (default mati), `GROUP_PROACTIVE_IDLE_SECONDS=180`, `GROUP_PROACTIVE_COOLDOWN=300`, `GROUP_PROACTIVE_MAX_PER_HOUR=3`.
- Test: stub bot & channel, pastikan tidak double-generate dan tidak menimpa VN choices.

---

## 2. Performa & Reliabilitas

### 2.1 Bridge connection pool + retry terpusat
**Kondisi saat ini:** `core/bridge_client.py` sudah punya satu `httpx.AsyncClient` per client, `_queue_lock`, dan `retry_transient()` dengan backoff 2/5/10 detik. Belum ada `httpx.Limits` eksplisit dan kebijakan retry per endpoint terdiferensiasi.

**Rencana:**
- Tambah `httpx.Limits(max_connections, max_keepalive_connections, keepalive_expiry)` dari env; pastikan satu client dipakai ulang di seluruh bot (`core/app.py`).
- Satu `RetryPolicy` terpusat: kelas error transient (502/503/504, timeout, connect), exponential backoff + jitter, dan aturan **POST `/messages` tidak di-retry** (anti pesan dobel — sudah ada komentar di kode).
- Endpoint generate/stream tetap memakai baseline message id + `on_retry` seperti sekarang; image generate mengikuti policy yang sama.
- Config baru: `BRIDGE_MAX_CONNECTIONS`, `BRIDGE_MAX_KEEPALIVE`, `BRIDGE_RETRY_BASE_DELAY`, `BRIDGE_RETRY_JITTER`.
- Test: retry count, tidak retry pada POST pesan, koneksi dilepas saat `tutup()`.

### 2.2 Streaming cancellation saat Regenerate
**Kondisi saat ini:** `ui/views.py` memakai flag `_busy` dan mereset preview; `core/bot.py` meneruskan `on_retry=cleanup_preview` ke `generate_balasan_stream`. Pembatalan belum sampai ke request SSE.

**Rencana:**
- Perkenalkan `GenerationToken` (`asyncio.Event` + id) per chat/giliran, dilewatkan ke `generate_balasan_stream(..., token=...)`.
- Cek token sebelum setiap `on_token` dan sebelum retry; saat dibatalkan: tutup response SSE (`res.aclose()`), batalkan task generate, jangan simpan balasan parsial ke history, kembalikan preview ke teks sebelumnya.
- Tombol **Regenerate** di `ui/views.py` memanggil `cancel_active(chat_id)` sebelum generate ulang; tombol lama dinonaktifkan immediately (client-side) agar tidak dobel klik.
- Tahap lanjutan: di `bridge/perchance_chat_api/main.py:/generate/stream`, cek `await request.is_disconnected()` di loop SSE agar backend berhenti lebih awal (validasi dulu apakah backend/library mendukung pembatalan generasi; bila tidak, cukup hentikan pengiriman event).
- Test: cancel di tengah token, cancel sebelum token pertama, cancel saat retry, tidak ada pesan assistant ganda.

### 2.3 Structured logging + correlation ID
**Kondisi saat ini:** `core/logging_setup.py` memakai `logging.Formatter` teks biasa + `RotatingFileHandler` (5 MB × 3) dan StreamHandler; tidak ada id korelasi.

**Rencana:**
- Formatter JSON baru: `ts`, `level`, `logger`, `event`, `correlation_id`, `char_id`, `chat_id`, `channel_id`, `message_id`, `duration_ms`, `status`. Pilih via `LOG_FORMAT=json|text` (default `text` agar GUI monitor tetap terbaca).
- `contextvars` untuk correlation id; dibuat di `commands/router.py` saat pesan Discord masuk dan dibawa sampai balasan terkirim.
- Header `X-Correlation-ID` dikirim `core/bridge_client.py` ke semua request; bridge membaca header, menempelkan ke log dan event SSE (`done`/`error`), lalu bot mencocokkannya di log akhir.
- **Jangan** log token, isi pesan mentah, atau `.env`; content dicatat sebagai hash pendek/length saja.
- Test: formatter JSON valid, correlation id konsisten lintas modul (bot → bridge → reply), tidak ada secret di output.

### 2.4 Endpoint `/metrics` (Prometheus)
**Kondisi saat ini:** `bridge/perchance_chat_api/main.py` punya `/v1/health`; belum ada metrik.

**Rencana:**
- Tambah `GET /metrics` di bridge (teks Prometheus). Mulai tanpa dependency baru: exposition ringan dari counter/histogram internal; bila lebih nyaman, tambah `prometheus-client` ke `bridge/pyproject.toml` dan `requirements.txt`.
- Metrik: `bridge_request_duration_seconds{endpoint,status}`, `bridge_generate_total{status}`, `bridge_stream_tokens_total`, `bridge_errors_total{type}`, `bridge_active_chars`, `bridge_memory_chars`.
- Akses dibatasi ke localhost atau token terpisah `METRICS_TOKEN` (jangan pakai bearer bridge yang sama); tidak perlu di UI monitor.
- Test: endpoint 200, format parseable, counter bertambah setelah generate.

---

## 3. Developer Experience

### 3.1 Prompt Playground (CLI)
- `tools/prompt_playground.py` dijalankan `python -m tools.prompt_playground --char "Rena Oomiya" --context file.txt [--dry-run]`.
- Memakai ulang `core.prompts`, `core.config`, state dari `history/`, dan builder `extra_instruction` di `core/session.py`; **tanpa Discord dan tanpa bridge** saat `--dry-run`.
- Output: global prompt + overlay karakter + konteks state + instruksi akhir; opsi `--send` untuk benar-benar generate (dengan konfirmasi).
- Test: bundling prompt sesuai urutan prioritas §1.1, dry-run tidak memanggil bridge.

### 3.2 Regression / golden-master suite
- Folder `tests/golden/` berisi pasangan `case.json` (prompt + context + config) dan `expected.txt`.
- Default **offline**: bandingkan hasil dengan snapshot; mode live di-hidden di balik `RUN_LIVE_GOLDEN=1` agar tidak menggantikan test cepat.
- Simpan seed/temperature bila bridge mendukung; laporan drift berupa diff ringkas bila model berubah.
- Test: deteksi perubahan satu kata, skip otomatis bila env belum diset.

### 3.3 Character template generator
- `tools/gen_character.py` → `python -m tools.gen_character --name "X" --archetype tsundere`.
- Scaffold: `behaviour/CharacterPrompt/X.txt` dari preset arketipe, baris trigger di `behaviour/Trigger.txt`, dan catatan bahwa `.png`/`.token` tetap disiapkan manual.
- Idempoten: tidak menimpa file ada kecuali `--force`; daftar arketipe (tsundere, yandere, kuudere, dandere) di satu tabel.
- Test: generated content, no-overwrite, nama file sanitized.

---

## 4. Security & Ops

### 4.1 Secret scanning di CI
- Tambah workflow `.github/workflows/secret-scan.yml` memakai **gitleaks** (alternatif: trufflehog) pada `push`/`pull_request`, plus opsi `pip-audit` untuk dependency.
- Pastikan pola ignore sudah mencakup semua jalur sensitif: `.env`, `.env.*` (kecuali `.env.example`), `*.token`, `behaviour/GlobalSystemPrompt.txt`, `behaviour/Trigger.txt`, `behaviour/UserPersona.txt`, `behaviour/CharacterPrompt/*.txt`, `bridge/`, `characters/*`, `history/*`, `logs/*`.
- Verifikasi sekali dengan `git ls-files` bahwa tidak ada file sensitif yang pernah ter-commit; bila ada, rotasi kredensial sebelum menambah baseline.
- Fallback bukan GitHub Actions: skrip lokal `tools/scan_secrets.py` (regex token Discord/Bearer + entropy ringan) bisa dijalankan sebelum commit; dokumentasikan di `SECURITY.md` bagian "Hardening Default".
- Test: fixture berisi token palsu harus terdeteksi; `.env.example` tidak boleh terdeteksi.

### 4.2 Docker Compose (reproducible deploy)
- `docker-compose.yml` dengan service:
  - **bridge**: image dengan Playwright/Chromium, CDP expose, volume `bridge/data`, `env_file: bridge/.env`, healthcheck `GET /v1/health`.
  - **bot**: `python main.py`, volume `characters/`, `history/`, `behaviour/`, `logs/`, `env_file: .env`, `depends_on: bridge: service_healthy`.
- **Keputusan penting:** `tools/monitor.py` adalah GUI Tkinter + path Windows hardcoded (`C:\SoftwareTambahanGw\Phyton\python.exe`), sehingga **tidak dijalankan di container**. Di Docker peran monitor digantikan `restart: unless-stopped` + healthcheck; GUI tetap dipakai untuk deployment Windows.
- Build: `Dockerfile` multi-stage atau target `bridge`/`bot` dari satu image; pin versi sesuai `requirements.txt` + `bridge/pyproject.toml`.
- Pastikan `PERCHANCE_API_URL` di container memakai nama service (`http://bridge:8000`), bukan `127.0.0.1`; CDP browser di dalam container atau di-host dengan akses jaringan yang jelas.
- Test: `docker compose config` valid, healthcheck menjawab, bot terhubung ke bridge.

### 4.3 Backup / restore script
- `tools/backup.py` dan `tools/restore.py` (stdlib: `zipfile`, `hashlib`, `sqlite3`, `tempfile`).
- Cakupan: `history/`, `characters/`, `behaviour/`, `.env` (opsional via `--include-env`), `bridge/data/`. File SQLite **tidak** disalin mentah saat WAL aktif — pakai `sqlite3.Connection.backup()` / `VACUUM INTO`.
- Nama file ber-timestamp + manifest berisi checksum; `--dry-run`, `--retention N` (hapus backup lama), dan `--verify` sebelum restore.
- Restore: ekstrak ke direktori sementara, verifikasi checksum, lalu atomic swap dengan backup otomatis dari state sebelum ditimpa; `--force` eksplisit untuk menimpa.
- Dokumentasi singkat di `README.md` + opsi penjadwalan (task scheduler / cron) tanpa mengubah perilaku bot.
- Test: backup→restore roundtrip dengan fixture `history/` & SQLite WAL, korupsi checksum terdeteksi.

---

## 5. QOL — Backlog (sebagian sudah dikerjakan)

| Fitur | Catatan pengait dengan kode existing |
| --- | --- |
| `!relationship` / `!affinity` | Affinity & label sudah ada di `core/rpg_state.py` dan tampil di `!profile`; yang baru: lihat/ubah nilai, matriks antar karakter, dan unlock scene khusus. |
| `!schedule` / `!calendar` | `WORLD_STATE_KEYS = (location, time_of_day, atmosphere)` sudah ada; event berulang tinggal menulis ke `world_state` lewat jalur `!scene`/`!timeskip`. |
| Lorebook entry editor | Endpoint `POST/GET/PATCH/DELETE /v1/lore` sudah ada di bridge; client `tambah_lore`/`ambil_lore`/`hapus_lore` sudah ada di `core/bridge_client.py`. Tinggal CLI/GUI. **Selesai:** CLI `tools/lore_editor.py` + `buat_lore`/`patch_lore` di client. |
| Scene continuity checker | Validasi pre-generate: lokasi/waktu/outfit/mode/karakter hadir, memakai `build_roleplay_context()` + `RPGroupCoordinator`. Bisa jadi `extra_instruction` peringatan, bukan blocker. **Selesai:** `core/continuity.py` + `registered_characters()` di koordinator group. |
| `!lang id/en/jp` | `DEFAULT_GLOBAL_SYSTEM_PROMPT` saat ini memaksa Bahasa Indonesia; toggle runtime perlu menyuntik aturan bahasa baru dan mengubah aturan default jadi dinamis. |
| Runtime Manager Native/Docker di GUI | **Selesai (lanjutan Fase 4):** `tools/runtime_{models,base,native,docker,manager}.py`; `tools/monitor.py` menjadi Control Plane dengan pilihan Native/Docker, Validate, Apply & Restart, switching aman, deteksi konflik/port/PID basi, rollback, log/health terpadu, dan persistensi `runtime_mode` di `history/runtime_settings.json`. Docker CLI/daemon tetap tidak diwajibkan untuk Native. |

---

## 6. Urutan Implementasi & Definition of Done

| Phase | Item | Alasan |
| --- | --- | --- |
| A — Quick win | §1.1 overlay prompt, §3.3 generator, §4.1 secret scan, §3.1 playground | Risiko rendah, dampak langsung ke kualitas & keamanan. |
| B — Observability | §2.3 logging, §2.4 metrics, §1.3 state machine | Membantu debugging sebelum perubahan besar. |
| C — Inti runtime | §2.1 pool/retry, §2.2 cancel, §1.2 memory topik, §1.4 proactive | Butuh observability Phase B untuk validasi. |
| D — Ops & QA | §4.2 Docker, §4.3 backup, §3.2 golden test | Deploy reproducible setelah runtime stabil. |
| E — Backlog | §5 QOL | Dipilih satu per satu lewat roadmap berikutnya. |

**DoD per item:**
- `pytest -q` lulus (baseline saat ini: 124 passed) + test baru untuk tiap item.
- `python -m py_compile` pada semua file yang disentuh; tidak ada circular import.
- `.env.example`, `README.md`, `docs/roadmap.md`, dan `SECURITY.md` diperbarui bila ada config/perilaku baru.
- Perubahan bridge hanya dilakukan pada item yang menuliskan `bridge/` eksplisit (§2.2 lanjutan, §2.4).
- Tidak ada token/secret yang masuk git; verifikasi dengan secret scan sebelum merge.
