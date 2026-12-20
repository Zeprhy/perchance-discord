# Roadmap — Pekerjaan Tersisa

Dokumen ini hanya berisi item **belum diimplementasikan**. Item yang selesai dihapus dari sini dan diarsipkan di git history.

Sudah selesai & diarsipkan (tidak dibahas lagi di dokumen ini):
- **Fase 1–3** (commit `52a419f`, `e910b45`, `69935e3`, `08de91e`).
- **§1.1** character prompt overlay, **§1.4** proactive group RP, **§2.3** structured logging + correlation ID, **§2.4** endpoint `/metrics` (Prometheus), **§4.2** Docker Compose, **§5** lorebook editor & scene continuity checker.
- **Stability Batch A — Phase 1–3**: settings persistence (`runtime_mode`/dialog length), switching safety (Apply & Restart, rollback, konflik, PID basi/orphan), native lifecycle (health-gated bot start, generation guard, PID file v2 + ownership signature) — commit `e724ad2`.
- **Stability Batch B — Phase 4 (Bridge Resilience)**: retry non-stream aman (`_is_safe_nonstream_retry` + rekonsiliasi balasan tersimpan via baseline message id, anti pesan dobel), POST `/messages` tanpa auto-retry, `_generate_retry` hanya retry 429, health terklasifikasi (`core/health.py`: reachable vs ready vs verified), atomic `add_messages` + `Database.transaction()` (BEGIN IMMEDIATE + write lock), stream queue bounded + cancel task saat client disconnect, `/v1/health` membedakan `status`/`ready`/`verified`/`browser_started`.
- **Stability Batch B — Phase 5 (Observability & Performance)**: `check_health` mem-parse `ready`/`verified`/`browser_started` (top-level + backend fallback), state runtime baru `crashed`/`recovery`/`bridge_unavailable` + pemetaan overall, label GUI baru, log queue native dibatasi (drop terlama), monitor Tkinter: status/poll/health/stop dipindah ke worker thread + `root.after` (main thread bebas blocking), guard worker status & health in-flight, shutdown stop_all async.
- **Implementasi Roadmap 2026-12-20**: §4.1 secret scanning, §3.3 character generator, §3.1 prompt playground, §1.1 memory topik, §1.2 emotional state machine, §2.1 bridge connection pool, §2.2 streaming cancellation, §4.2 backup/restore, §3.2 golden-master suite, §5 QOL (`!relationship`/`!affinity`, `!schedule`/`!calendar`, `!lang`) — commit `7c8b977`, `afc5535`, `09e1e4c`, `c7c6a18`, `30a4848`, `1edf70e`, `b3e7ecb`, `77cd4c2`, `60de2e5`, `f859d4a`, `2513a7d`, `328a28a`.
- **Pengalaman RP multi-karakter (Opsi A + C)**: scene adegan bersama per channel (`core/scene.py` + `SceneCoordinator`), injeksi konteks scene ke prompt (`core/group.py`, `core/bot.py`), inisiatif proaktif 1+ karakter dengan varian invite/text/solo, percakapan pasangan karakter, dan event adegan acak, command `!scene` dan `!event` — commit `1e4d39b`, `c86356d`, `8785bd5`, `76b8162`, `b7b589c` + wiring & dokumen.
- **Nudge — Kontrol Interaksi Otomatis per-Channel (GUI)**: `core/nudge_settings.py` (`NudgeSettings` + `NudgeSettingsStore` via `StateStore`), `ui/nudge_view.py` (`NudgeView` select menu + tombol + modal advanced), `commands/nudge.py` (`!nudge`), wiring `core/app.py` + `core/group.py` (`nudge_store`, `apply_nudge_settings`) — commit `3c39f27`, `fd8303e`, `8d8aa23`, `b04287e`, `d107855`, `28f56a6`, `4629c96` + dokumen.

## Item baru: Interaksi Multi-Karakter & Sinkronisasi Nudge

| # | Item | Deskripsi |
|---|------|-----------|
| M1 | Perbaikan `_find_targets` prioritas mention/reply | Karakter tidak lagi men-target semua nama yang muncul secara buta; mention/reply menjadi prioritas utama. |
| M2 | Perintah `!bicara` / `!ajak` | User dapat secara eksplen menyuruh karakter A berbicara dengan karakter B (sumber + target terarah). |
| M3 | Sinkronisasi nudge/proaktif dengan scene konteks | Inisiatif proaktif mempertimbangkan scene aktif dan pasangan karakter dalam adegan yang sama. |
| M4 | Tes regresi interaksi karakter-karakter | Pastikan `maybe_schedule_reactions`, `group_visited`, dan cooldown tidak merusak perilaku yang sudah ada. |
| M5 | Full regression + roadmap | Root pytest, bridge pytest, py_compile, scan_secrets; update `docs/roadmap.md`. |


---

## 6. Urutan Implementasi & Definition of Done

| Phase | Item | Alasan |
| --- | --- | --- |
| A — Quick win | §4.1 secret scan, §3.3 generator, §3.1 playground | Risiko rendah, dampak langsung ke keamanan & DX. |
| B — Kualitas RP | §1.1 memory topik, §1.2 emotion state machine | Observability + retry sudah stabil (Batch B), aman menyentuh logika RP. |
| C — Sisa reliabilitas | §2.1 connection pool, §2.2 cancel streaming klien | Perubahan kecil di atas fondasi Batch B. |
| D — Ops & QA | §4.2 backup, §3.2 golden test, §5 backlog | Deploy reproducible & perlindungan data setelah runtime stabil. |

**DoD per item:**
- `python -m pytest -q` lulus (baseline saat ini: 287 passed) + `cd bridge && python -m pytest tests -q` lulus (baseline: 15 passed) + test baru untuk tiap item.
- `python -m py_compile` pada semua file yang disentuh; tidak ada circular import.
- `.env.example`, `README.md`, `docs/roadmap.md`, dan `SECURITY.md` diperbarui bila ada config/perilaku baru; item yang selesai dihapus dari roadmap ini.
- Perubahan `bridge/` hanya untuk item yang menuliskan `bridge/` eksplisit.
- Tidak ada token/secret yang masuk git; verifikasi dengan secret scan sebelum merge.
