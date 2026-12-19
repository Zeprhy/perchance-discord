# Roadmap — Pekerjaan Tersisa

Dokumen ini hanya berisi item **belum diimplementasikan**. Item yang selesai dihapus dari sini dan diarsipkan di git history.

Sudah selesai & diarsipkan (tidak dibahas lagi di dokumen ini):
- **Fase 1–3** (commit `52a419f`, `e910b45`, `69935e3`, `08de91e`).
- **§1.1** character prompt overlay, **§1.4** proactive group RP, **§2.3** structured logging + correlation ID, **§2.4** endpoint `/metrics` (Prometheus), **§4.2** Docker Compose, **§5** lorebook editor & scene continuity checker.
- **Stability Batch A — Phase 1–3**: settings persistence (`runtime_mode`/dialog length), switching safety (Apply & Restart, rollback, konflik, PID basi/orphan), native lifecycle (health-gated bot start, generation guard, PID file v2 + ownership signature) — commit `e724ad2`.
- **Stability Batch B — Phase 4 (Bridge Resilience)**: retry non-stream aman (`_is_safe_nonstream_retry` + rekonsiliasi balasan tersimpan via baseline message id, anti pesan dobel), POST `/messages` tanpa auto-retry, `_generate_retry` hanya retry 429, health terklasifikasi (`core/health.py`: reachable vs ready vs verified), atomic `add_messages` + `Database.transaction()` (BEGIN IMMEDIATE + write lock), stream queue bounded + cancel task saat client disconnect, `/v1/health` membedakan `status`/`ready`/`verified`/`browser_started`.
- **Stability Batch B — Phase 5 (Observability & Performance)**: `check_health` mem-parse `ready`/`verified`/`browser_started` (top-level + backend fallback), state runtime baru `crashed`/`recovery`/`bridge_unavailable` + pemetaan overall, label GUI baru, log queue native dibatasi (drop terlama), monitor Tkinter: status/poll/health/stop dipindah ke worker thread + `root.after` (main thread bebas blocking), guard worker status & health in-flight, shutdown stop_all async.

---

## 1. Peningkatan Kualitas RP (Prompt & Logika)

### 1.1 Memory summarization berbasis topik
**Kondisi saat ini:** `core/config.py` → `CHAT_SETTINGS` memakai `auto_memory=True`, `auto_memory_every=24`, `MAX_MEMORY_CHARS=6000`. Ringkasan linier via `POST /v1/chats/{id}/memory/summarize` (`core/bridge_client.py: ambil_dan_ringkas_memori`).

**Rencana:**
- Modul baru `core/memory.py`: parsing memori menjadi blok `[TOPIC: nama] ... [/TOPIC]` dengan fallback ke memori lama yang tidak berstruktur (migrasi tanpa reset).
- Saat ringkasan otomatis ke-24 (dan manual `!sleep`/`!sweep`), kelompokkan entri baru ke topik yang sudah ada atau buat topik baru; topik lama yang jarang dipakai dikompresi, bukan dihapus mentah-mentah.
- Anggaran `MAX_MEMORY_CHARS` dibagi: ringkasan topik + ekor percakapan terbaru (mis. 70/30) agar detail terakhir tidak hilang.
- Ekspos `format_memory_context()` untuk disuntik ke `extra_instruction`; `!profile` menampilkan jumlah topik.
- Test: fixture memori panjang, idempotensi summarization, batas karakter, backward compatibility.

### 1.2 Emotional State Machine eksplisit
**Kondisi saat ini:** `core/rpg_state.py` berisi konstanta (`MOODS`, `ENERGY_*`, `TRUST_*`, `JEALOUSY_*`) dan tabel delta aksi (`ACTION_MOODS`, `ACTION_TRUST_DELTAS`, `MENTION_JEALOUSY_DELTA=15`), diterapkan scattered di `commands/actions.py` dan `core/group.py`.

**Rencana:**
- Modul baru `core/emotion.py`: `EmotionalState` (mood, energy, trust, jealousy) + tabel transisi `(mood, trigger, threshold) -> mood_baru`, kurva decay (energy -2/giliran, jealousy turun saat tidak ada mention, trust lambat), dan priority rule (mis. energy rendah → `Ngantuk` mengalahkan `Salting`).
- Satu entry point `apply_event(state, event)` dipakai ulang oleh aksi, mention group, dan pergantian giliran; hapus duplikasi logika update.
- Config baru di `.env.example`: `EMOTION_JEALOUSY_DECAY_PER_TURN`, `EMOTION_TRUST_DECAY_PER_TURN`, `EMOTION_PROACTIVE_THRESHOLD`.
- State JSON lama tetap dibaca lewat `normalize_mood`/`clamp_*` (tanpa migrasi paksa).
- Test: matriks transisi, decay, prioritas, reject nilai di luar rentang.

---

## 2. Performa & Reliabilitas

### 2.1 Bridge connection pool (sisa dari §2.1 lama)
**Kondisi saat ini:** retry policy terpusat + anti-pesan-dobel sudah selesai (Batch B). Belum ada `httpx.Limits` eksplisit.

**Rencana:**
- Tambah `httpx.Limits(max_connections, max_keepalive_connections, keepalive_expiry)` dari env; pastikan satu client dipakai ulang di seluruh bot (`core/app.py`).
- Config baru: `BRIDGE_MAX_CONNECTIONS`, `BRIDGE_MAX_KEEPALIVE`.
- Test: limit diterapkan ke client, koneksi dilepas saat `tutup()`.

### 2.2 Streaming cancellation di sisi klien (sisa dari §2.2 lama)
**Kondisi saat ini:** server-side stream cancel saat client disconnect sudah selesai (Batch B: cancel task + await + logging). Pembatalan dari sisi bot (tombol Regenerate) belum sampai ke request SSE.

**Rencana:**
- Perkenalkan `GenerationToken` (`asyncio.Event` + id) per chat/giliran, dilewatkan ke `generate_balasan_stream(..., token=...)`.
- Cek token sebelum setiap `on_token` dan sebelum retry; saat dibatalkan: tutup response SSE (`res.aclose()`), jangan simpan balasan parsial, kembalikan preview ke teks sebelumnya.
- Tombol **Regenerate** di `ui/views.py` memanggil `cancel_active(chat_id)` sebelum generate ulang; tombol lama dinonaktifkan immediately (client-side) agar tidak dobel klik.
- Test: cancel di tengah token, cancel sebelum token pertama, cancel saat retry, tidak ada pesan assistant ganda.

---

## 3. Developer Experience

### 3.1 Prompt Playground (CLI)
- `tools/prompt_playground.py` dijalankan `python -m tools.prompt_playground --char "Rena Oomiya" --context file.txt [--dry-run]`.
- Memakai ulang `core.prompts`, `core.config`, state dari `history/`, dan builder `extra_instruction` di `core/session.py`; **tanpa Discord dan tanpa bridge** saat `--dry-run`.
- Output: global prompt + overlay karakter + konteks state + instruksi akhir; opsi `--send` untuk benar-benar generate (dengan konfirmasi).
- Test: bundling prompt sesuai urutan prioritas overlay, dry-run tidak memanggil bridge.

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

### 4.2 Backup / restore script
- `tools/backup.py` dan `tools/restore.py` (stdlib: `zipfile`, `hashlib`, `sqlite3`, `tempfile`).
- Cakupan: `history/`, `characters/`, `behaviour/`, `.env` (opsional via `--include-env`), `bridge/data/`. File SQLite **tidak** disalin mentah saat WAL aktif — pakai `sqlite3.Connection.backup()` / `VACUUM INTO`.
- Nama file ber-timestamp + manifest berisi checksum; `--dry-run`, `--retention N` (hapus backup lama), dan `--verify` sebelum restore.
- Restore: ekstrak ke direktori sementara, verifikasi checksum, lalu atomic swap dengan backup otomatis dari state sebelum ditimpa; `--force` eksplisit untuk menimpa.
- Dokumentasi singkat di `README.md` + opsi penjadwalan (task scheduler / cron) tanpa mengubah perilaku bot.
- Test: backup→restore roundtrip dengan fixture `history/` & SQLite WAL, korupsi checksum terdeteksi.

---

## 5. QOL — Backlog tersisa

| Fitur | Catatan pengait dengan kode existing |
| --- | --- |
| `!relationship` / `!affinity` | Affinity & label sudah ada di `core/rpg_state.py` dan tampil di `!profile`; yang baru: lihat/ubah nilai, matriks antar karakter, dan unlock scene khusus. |
| `!schedule` / `!calendar` | `WORLD_STATE_KEYS = (location, time_of_day, atmosphere)` sudah ada; event berulang tinggal menulis ke `world_state` lewat jalur `!scene`/`!timeskip`. |
| `!lang id/en/jp` | `DEFAULT_GLOBAL_SYSTEM_PROMPT` saat ini memaksa Bahasa Indonesia; toggle runtime perlu menyuntik aturan bahasa baru dan mengubah aturan default jadi dinamis. |

---

## 6. Urutan Implementasi & Definition of Done

| Phase | Item | Alasan |
| --- | --- | --- |
| A — Quick win | §4.1 secret scan, §3.3 generator, §3.1 playground | Risiko rendah, dampak langsung ke keamanan & DX. |
| B — Kualitas RP | §1.1 memory topik, §1.2 emotion state machine | Observability + retry sudah stabil (Batch B), aman menyentuh logika RP. |
| C — Sisa reliabilitas | §2.1 connection pool, §2.2 cancel streaming klien | Perubahan kecil di atas fondasi Batch B. |
| D — Ops & QA | §4.2 backup, §3.2 golden test, §5 backlog | Deploy reproducible & perlindungan data setelah runtime stabil. |

**DoD per item:**
- `python -m pytest -q` lulus (baseline saat ini: 231 passed) + `cd bridge && python -m pytest tests -q` lulus (baseline: 15 passed) + test baru untuk tiap item.
- `python -m py_compile` pada semua file yang disentuh; tidak ada circular import.
- `.env.example`, `README.md`, `docs/roadmap.md`, dan `SECURITY.md` diperbarui bila ada config/perilaku baru; item yang selesai dihapus dari roadmap ini.
- Perubahan `bridge/` hanya untuk item yang menuliskan `bridge/` eksplisit.
- Tidak ada token/secret yang masuk git; verifikasi dengan secret scan sebelum merge.
