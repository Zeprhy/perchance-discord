# Roadmap — Pekerjaan Tersisa

Dokumen ini hanya berisi item **belum diimplementasikan**. Item yang selesai dihapus dari sini dan diarsipkan di git history.

Sudah selesai & diarsipkan (tidak dibahas lagi di dokumen ini):
- **Fase 1–3** (commit `52a419f`, `e910b45`, `69935e3`, `08de91e`).
- **§1.1** character prompt overlay, **§1.4** proactive group RP, **§2.3** structured logging + correlation ID, **§2.4** endpoint `/metrics` (Prometheus), **§4.2** Docker Compose, **§5** lorebook editor & scene continuity checker.
- **Stability Batch A — Phase 1–3**: settings persistence (`runtime_mode`/dialog length), switching safety (Apply & Restart, rollback, konflik, PID basi/orphan), native lifecycle (health-gated bot start, generation guard, PID file v2 + ownership signature) — commit `e724ad2`.
- **Stability Batch B — Phase 4 (Bridge Resilience)**: retry non-stream aman (`_is_safe_nonstream_retry` + rekonsiliasi balasan tersimpan via baseline message id, anti pesan dobel), POST `/messages` tanpa auto-retry, `_generate_retry` hanya retry 429, health terklasifikasi (`core/health.py`: reachable vs ready vs verified), atomic `add_messages` + `Database.transaction()` (BEGIN IMMEDIATE + write lock), stream queue bounded + cancel task saat client disconnect, `/v1/health` membedakan `status`/`ready`/`verified`/`browser_started`.
- **Stability Batch B — Phase 5 (Observability & Performance)**: `check_health` mem-parse `ready`/`verified`/`browser_started` (top-level + backend fallback), state runtime baru `crashed`/`recovery`/`bridge_unavailable` + pemetaan overall, label GUI baru, log queue native dibatasi (drop terlama), monitor Tkinter: status/poll/health/stop dipindah ke worker thread + `root.after` (main thread bebas blocking), guard worker status & health in-flight, shutdown stop_all async.
- **§4.1 Secret scanning di CI**: `tools/scan_secrets.py` (regex token Discord/Bearer, skip jalur runtime/sensitif) + workflow `.github/workflows/secret-scan.yml` (gitleaks, scanner repo, `pip-audit`); `git ls-files` diverifikasi bersih dari file sensitif.
- **§3.3 Character template generator**: `tools/gen_character.py` (arketipe tsundere/yandere/kuudere/dandere, sanitasi nama, scaffold overlay + trigger idempoten, `--force`).
- **§3.1 Prompt Playground (CLI)**: `tools/prompt_playground.py` (`build_prompt_bundle`/`render_bundle`, `--dry-run` tanpa bridge, `--send` dengan konfirmasi).
- **§1.1 Memory summarization berbasis topik**: `core/memory.py` (blok `[TOPIC: ...]`, migrasi legacy ke `Umum`, anggaran karakter, merge idempoten) + integrasi `summarize_memory`/`memory_context`, konteks memori di generate, jumlah topik di `!profile`.
- **§1.2 Emotional State Machine eksplisit**: `core/emotion.py` (`EmotionEvent`, `EmotionalState`, `apply_event`, `is_proactive_ready`, prioritas `Ngantuk` saat energi rendah, decay cemburu/trust) + delegasi `apply_*_effects`/session + env `EMOTION_*`.
- **§2.1 Bridge connection pool**: `httpx.Limits` eksplisit di `PerchanceBridgeClient` dari env `BRIDGE_MAX_CONNECTIONS`/`BRIDGE_MAX_KEEPALIVE`, koneksi ditutup lewat `tutup()`.
- **§2.2 Streaming cancellation di sisi klien**: `GenerationCancelled`/`GenerationToken` + `begin_generation`/`cancel_active`/`end_generation` di bridge client; token dicek sebelum request, tiap token, dan retry; `!regenerate` & tombol Regenerate membatalkan generasi aktif sebelum lock, tombol dinonaktifkan langsung.
- **§4.2 Backup / restore script**: `tools/backup.py` (`create_backup`, `verify_backup`, manifest SHA-256, backup SQLite via `Connection.backup()`, `--dry-run`, `--retention`, `--include-env`) dan `tools/restore.py` (verifikasi checksum, ekstraksi aman, rollback atomik, `--force`).
- **§3.2 Regression / golden-master suite**: `tools/golden.py` (`render_case` deterministik dari prompt default, `run_case` dengan unified diff, `live_enabled` via `RUN_LIVE_GOLDEN`) + fixture `tests/golden/basic/`.
- **§5 QOL `!relationship`/`!affinity`**: `commands/qol.py` (`handle_relationship_command`, `SPECIAL_SCENES`, matriks via `RPGroupCoordinator.get_bot`), ubah affinity relatif/absolut, unlock scene `Dekat`.
- **§5 QOL `!schedule`/`!calendar`**: `core/schedule.py` (`ScheduleEvent`, `list_events`, `add_event` dedupe, `remove_event`, `apply_event_to_world`) + `handle_schedule_command` (`add`/`list`/`apply`/`remove`).
- **§5 QOL `!lang id/en/jp`**: `core/runtime_settings.py` (`LANGUAGES`, `normalize_language`, `get_language`/`set_language`, `language_instruction`), placeholder `{{language_rules}}` di prompt global + fallback blok bahasa legacy, injeksi ke session/bot/playground, `handle_lang_command`.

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
