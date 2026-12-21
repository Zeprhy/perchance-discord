# Implementation Progress

## Current Status: BATCH 1 COMPLETE — TASKS 2–5 (UNCOMMITTED, PENDING REVIEW)

Task 1 (Nudge Integration) sudah di-commit pada `e2b97f2` (`Refactor : NudgeSystem`).
Batch 1 mengerjakan Task 2–5 secara berurutan dengan TDD, tanpa commit dan tanpa
menyentuh Task 6–7. Review Task 1 masih memiliki temuan yang belum ditutup; temuan
yang secara langsung memblokir Task 2–5 diperbaiki seminimal mungkin dan dicatat
di bagian "Unresolved Risks / Notes".

## Task Status Overview

| Stage | Task | Status |
|-------|------|--------|
| 1️⃣ | Nudge Integration | COMMITTED (`e2b97f2`) — unresolved review findings recorded |
| 2️⃣ | Character Activity & Scene Participation | IMPLEMENTED — 3 targeted tests green (uncommitted) |
| 3️⃣ | Shared Scene Context & Dialogue History | IMPLEMENTED — 4 targeted tests green (uncommitted) |
| 4️⃣ | Speaker Identity & Interaction Context | IMPLEMENTED — 5 targeted tests green (uncommitted) |
| 5️⃣ | Character-to-Character Conversation Pipeline | IMPLEMENTED — 4 targeted tests green (uncommitted) |
| 6️⃣ | Natural Conversation & Repetition Prevention | NOT_STARTED |
| 7️⃣ | Application Wiring, Regression & Documentation | NOT_STARTED |

## Task 1 — Committed Baseline

Task 1 sudah berada di `e2b97f2` sebelum Batch 1 dimulai. Perubahan Batch 1 tidak
mengulang refactor Task 1 secara luas; hanya bagian yang beririsan langsung dengan
Task 2–5 yang disentuh:

- `core/group.py`: gating varian inisiatif (`_allowed_variants`) kini mengikuti
  `allow_character_to_user` / `allow_solo_activity` tanpa fallback paksa ke
  `invite`; `maybe_proactive` menentukan aksi valid sebelum meng-commit cooldown,
  kuota, dan counter ronde; gate channel dicek ulang di runner.
- `core/config.py`: menambah `CHARACTER_IDENTITY_CHECK` (Task 4).

## Task 2 — Character Activity & Scene Participation

### Changed Files

| File | Change |
|------|--------|
| `core/scene.py` | Tambah `SceneCoordinator.remove_active(channel_id, char_id)` idempoten untuk lifecycle keluar dari daftar aktif tanpa menghapus metadata scene. `SceneState.as_dict()`, `SceneCoordinator.get()`, dan `format_scene_context()` parsial diverifikasi. |
| `core/group.py` | `note_activity(channel, message, char_id=None)` mengabaikan command (`parse_command` bukan `None`), hanya mencatat `_last_activity`/`_last_user_message` untuk pesan RP genuine, dan opsional menandai karakter aktif. `_ready_bots(channel_id)` memfilter bot berdasarkan `scene.active_characters`; `_eligible_proactive_channel` dan `_pick_proactive_bot` memakai channel-aware readiness. `note_inactive_character` menandai karakter tidak aktif tanpa menghapus scene. |
| `core/bot.py` | `on_message` memanggil `note_activity` dan `note_active_character` hanya setelah command diproses dan hanya bila `parse_command(message.content)` adalah `None`. |
| `tests/test_scene_participation.py` | Tes baru: pesan RP mencatat aktivitas/active, command tidak; eligibility mengikuti daftar karakter aktif scene; lifecycle masuk/aktif/tidak aktif/keluar scene. |

### Targeted Test

`python -m pytest tests/test_scene_participation.py -q` → **3 passed**.

## Task 3 — Shared Scene Context & Dialogue History

### Changed Files

| File | Change |
|------|--------|
| `core/group.py` | Riwayat dialog bersama per-channel (`_shared_dialogue`, `record_shared_dialogue`, `shared_dialogue_history`, `format_shared_dialogue_history`) dengan dedupe baris terakhir, batas ukuran, dan snapshot immutable. Riwayat ini terpisah dari metadata `SceneState`. `scene_context`, `push_scene_event`, `trigger_random_scene_event` sudah tersedia dan diverifikasi. |
| `core/bot.py` | `kirim_dan_balas` dan `generate_initiative` membangun satu `scene_context` dari `self.group.scene_context(channel)` (guarded `getattr`) dan menaruhnya sebelum group-context. `generate_initiative` juga menyertakan `collect_context` (guarded). Blok `[RIWAYAT DIALOG BERSAMA]` disuntikkan ke kedua jalur; setelah balasan terkirim, baris dialog dicatat via `_record_shared_dialogue` (guarded). |
| `tests/test_scene_context_integration.py` | Tes baru: jalur reaktif dan proaktif mendapat blok scene yang sama, konsistensi satu `SceneCoordinator` (termasuk format field parsial dan kosong), serta dialog karakter pertama tercatat dan tersedia bagi karakter kedua tanpa mencemari metadata scene. |

### Targeted Test

`python -m pytest tests/test_scene_context_integration.py -q` → **4 passed**.

## Task 4 — Speaker Identity & Interaction Context

### Changed Files

| File | Change |
|------|--------|
| `core/config.py` | Tambah `CHARACTER_IDENTITY_CHECK = env_bool("CHARACTER_IDENTITY_CHECK", True)`. |
| `core/bot.py` | Tambah `InteractionContext` frozen dataclass dan helper `_build_interaction_context(speaker_char, recipient_char, scene_context, shared_history, personal_context, channel=...)`. Context membawa tag `[SPEAKER: ...]` / `[RECIPIENT: ...]`, scene context, shared history immutable (`tuple`), personal context, dan guard identitas bila `CHARACTER_IDENTITY_CHECK` aktif. `resolve_placeholders()` memetakan `{{char}}` ke pembicara dan `{{user}}` ke penerima interaksi. Context dibangun per interaksi dan disuntikkan ke jalur reaktif, proaktif, dan pasangan. |
| `core/group.py` | Diverifikasi tidak memiliki mutable global `current_pair`; semua interaksi pasangan membawa konteks eksplisit per pemanggilan. |
| `tests/test_identity_consistency.py` | Tes baru: tag pembicara benar, tag penerima benar, perubahan partner tidak menyisakan tag partner lama (context frozen), isolasi context antar-channel A/B, `CHARACTER_IDENTITY_CHECK` dapat dimatikan, dan pipeline balasan pasangan nyata memakai POV sendiri serta shared history. |

### Targeted Test

`python -m pytest tests/test_identity_consistency.py -q` → **5 passed**.

## Task 5 — Character-to-Character Conversation Pipeline

### Audit & Decision

`CharacterBot.kirim_dan_balas()` mengirim `prompt_text` sebagai pesan user ke
bridge (`_kirim_dan_generate` → `_kirim_pesan_retry`), lalu memakai identitas user
untuk balasan. Semantik itu tidak cocok untuk dialog karakter-ke-karakter karena
dialog karakter lain akan tercatat sebagai pesan user dan konteks POV penerima
bisa salah. Karena itu ditambahkan pipeline khusus `CharacterBot.generate_pair_reply()`
yang generate langsung via `_generate_retry(extra_instruction=...)` tanpa mengirim
pesan user palsu, memakai `InteractionContext` (speaker target, recipient source),
scene context, shared dialogue history, identity guard, lalu mengirim balasan
terformat ke Discord.

`generate_initiative()` menerima parameter keyword opsional `recipient_char` agar
pembuka percakapan pasangan memakai recipient karakter target, bukan user. Coordinator
meneruskan parameter itu hanya bila signature bot mendukung (bot/fake lama tetap
kompatibel). Untuk bot lama tanpa `generate_pair_reply`, coordinator tetap menyediakan
fallback `kirim_dan_balas` (dipertahankan agar fake/tes lama tidak pecah); seluruh
`CharacterBot` nyata memakai pipeline baru.

`group_visited=frozenset({source.char_id})` diteruskan ke balasan target, dan coordinator
mencatat pasangan pada `_pair_visited` per channel/ronde. Panggilan proaktif berikutnya
saat task pasangan masih berjalan langsung ditolak sebelum menaikkan counter ronde;
setelah counter ronde bertambah, pasangan yang sama boleh berbicara lagi.

### Changed Files

| File | Change |
|------|--------|
| `core/group.py` | `_run_pair_conversation` memakai `generate_pair_reply` bila tersedia, meneruskan `source_bot`, `source_text`, `scene_context`, `shared_history`, `group_depth=1`, `group_visited`; mencatat dialog sumber ke shared history sebelum target membalas; guard `source_id == target_id`; record `_pair_visited`. `_call_generate_initiative` meneruskan `recipient_char` hanya bila didukung. Fallback legacy dipertahankan untuk fake/klien lama. |
| `core/bot.py` | Tambah `generate_pair_reply(...)`: generate tanpa pesan user palsu, memakai `InteractionContext` dan shared history, mengirim balasan terformat, mencatat dialog target ke shared history, dan tidak memicu rantai reaksi balik. `generate_initiative` menerima `recipient_char` opsional. `kirim_dan_balas` sudah menerima `group_depth` dan `group_visited` serta menyuntikkan identity/scene context. |
| `core/config.py` | Diverifikasi `GROUP_PROACTIVE_ENABLED` (default `True`) dan `PROACTIVE_PAIR_EVERY` (default `3`) sudah diekspos via `env_bool`/`env_int`. |
| `tests/test_group_pair.py` | Tes baru: satu percakapan pasangan deterministik per ronde proaktif, tidak pernah self-reply, `group_visited` + ronde mencegah repeat langsung, dan pipeline tidak memakai `kirim_dan_balas` sebagai target. |

### Targeted Test

`python -m pytest tests/test_group_pair.py -q` → **4 passed**.

## Final Verification (Batch 1)

| Command | Result |
|---------|--------|
| `python -m pytest -q` | **394 passed, 1 warning** (warning pre-existing thread Tk di `tests/test_monitor.py`) |
| `cd bridge && python -m pytest tests -q` | **17 passed** |
| `python -m pytest tests/test_batch1_review_fixes.py -q` | **13 passed** (regresi temuan review Batch 1 Fix 1–4) |
| `python -m pytest tests/test_scene_participation.py -q` | **3 passed** |
| `python -m pytest tests/test_scene_context_integration.py -q` | **4 passed** |
| `python -m pytest tests/test_identity_consistency.py -q` | **5 passed** |
| `python -m pytest tests/test_group_pair.py -q` | **4 passed** |
| `python -m pytest tests/test_group_pair.py tests/test_identity_consistency.py tests/test_scene_context_integration.py tests/test_scene_participation.py tests/test_scene_integration.py tests/test_group.py tests/test_nudge_integration.py -q` | **51 passed** (integrasi Batch 1 + regresi user→character) |
| `python -m py_compile core/bot.py core/group.py core/scene.py core/config.py tests/test_batch1_review_fixes.py tests/test_scene_participation.py tests/test_scene_context_integration.py tests/test_identity_consistency.py tests/test_group_pair.py` | **OK** |
| `python -c "import core.bot, core.group, core.scene, core.config, core.app; print('imports ok')"` | **imports ok** |
| `python -m tools.scan_secrets .` | **OK**, tidak ada secret baru |

Verifikasi integrasi antartask yang dicakup: user→character regression (suite penuh
dan `test_group.py`/`test_bot_streaming.py`/`test_scene_integration.py`), isolasi
lintas-channel dan lintas-scene (identity context per channel + scene coordinator
per channel + eligibility active characters), serta pemahaman POV lintas karakter
(shared dialogue history + speaker/recipient tags + `generate_pair_reply`).

## Architecture Decisions (Tasks 2–5)

1. **Scene participation digabung dengan eligibility tanpa mengubah perilaku solo.**
   Bila scene channel punya `active_characters`, hanya karakter terdaftar di daftar
   itu yang eligible; bila belum ada daftar aktif, semua bot siap tetap eligible
   (kompatibel dengan DM/single-character).
2. **Shared dialogue history dipisah dari `SceneState`.**
   `SceneState` tetap metadata adegan (lokasi/waktu/atmosfer/active/events);
   dialog karakter disimpan di `_shared_dialogue` per channel dengan snapshot immutable
   dan blok prompt `[RIWAYAT DIALOG BERSAMA]`.
3. **Immutable `InteractionContext` per interaksi, tanpa `current_pair` global.**
   Speaker/recipient/scene/history/personal context dibangun baru untuk tiap interaksi;
   perubahan partner tidak menyisakan tag lama dan dua channel tidak berbagi objek.
4. **Dedicated pair pipeline.**
   `generate_pair_reply()` tidak memakai `kirim_dan_balas()` karena metode itu
   berasumsi prompt adalah pesan user ke bridge. Fallback legacy hanya untuk fake/bot
   lama yang belum punya pipeline baru.
5. **Identity placeholder resolution per interaksi.**
   `{{char}}` → speaker dan `{{user}}` → penerima interaksi (user pada jalur reaktif,
   karakter target pada percakapan pasangan), bukan selalu user global.
6. **Reaksi pasangan tidak memicu loop reaksi.**
   Balasan target pada pipeline pasangan tidak memanggil `maybe_schedule_reactions`,
   dan `group_visited` membawa id sumber untuk mencegah balasan langsung.

## Tinjauan Temuan Code Review Batch 1 (Fix 1–4)

Empat temuan dari code review Batch 1 diverifikasi terhadap kode saat ini
(HEAD `b62f7a4`, upstream `origin/main`, cabang `feat/nudge-settings`, working tree
belum di-commit). Semua empat temuan dikonfirmasi sebagai bug dan diperbaiki dengan
tes regresi di `tests/test_batch1_review_fixes.py` (13 tes).

| No | Temuan | Prioritas | Status | File yang diubah | Catatan singkat |
|----|--------|-----------|--------|------------------|-----------------|
| 1 | `on_message` menandai **semua** karakter aktif di scene untuk setiap pesan non-command, sebelum generation/dispatch berhasil. | HIGH | **FIXED** | `core/bot.py` | Hapus `note_active_character` dari `on_message`; biarkan `note_activity` tanpa `char_id` untuk pesan RP genuina; tandai karakter aktif hanya setelah pengiriman berhasil di `kirim_dan_balas`/`generate_initiative`/`generate_pair_reply` (`sent is not None`). Pipeline pasangan mencatat sumber dan target. |
| 2 | `_run_pair_conversation` mengirim `message` (pesan user asli) bukan balasan karakter sumber sebagai referensi reply Discord ke target. | MEDIUM | **FIXED** | `core/group.py`, `core/bot.py` | Kirim `sent` (balasan terakhir karakter sumber, fallback pesan user) sebagai `message`; `generate_pair_reply` terima `fallback_message` dengan fallback ke `channel.send` bila referensi gagal. |
| 3 | Guard `_pair_visited` (`last_round >= next_round`) efektif tidak pernah mencegah repeat langsung; perlu diperbaiki agar pasangan yang baru dipakai tidak segera diulang bila ada alternatif. | MEDIUM | **FIXED** | `core/group.py` | Pasangan yang baru dipakai dilewati bila ada kandidat lain (`last_round >= next_round - 1`); pasangan sama bisa kembali setelah jendela satu ronde; karakter/alternatif tidak dikunci selamanya. |
| 4 | `shared_dialogue_history` mengembalikan tuple eksternal immutable tetapi inner `dict` masih mutable → snapshot bisa diubah dari luar. | LOW | **FIXED** | `core/group.py`, `core/bot.py` | Perkenalkan `SharedDialogueEntry` (frozen dataclass `Mapping[str, str]`); `record_shared_dialogue` mengembalikan entry immutable; `shared_dialogue_history` mengembalikan tuple entry; konsumen (`_shared_dialogue_block`, `_normalize_shared_history`, formatter) menangani `Mapping`. |

Hasil tes regresi baru: `tests/test_batch1_review_fixes.py` → **13 passed** (Fix 1 activity lifecycle ×5, Fix 2 pair reply reference/fallback ×3, Fix 3 pair exclusion ×2, Fix 4 immutable snapshot ×1).

Verifikasi akhir terbaru: suite penuh **394 passed**, bridge **17 passed**, `py_compile` OK, import OK, secret scan OK, tanpa perubahan yang tidak terkait.

## Unresolved Risks / Notes

### Task 1 review findings

- **HIGH-1 `_allowed_variants` invite gating — FIXED (minimum, uncommitted).**
  Varian hanya mencakup `invite`/`text` bila `allow_character_to_user` dan `solo`
  bila `allow_solo_activity`; tidak ada fallback `("invite",)` saat semua toggle off.
  `maybe_proactive` juga tidak meng-commit state bila tidak ada aksi valid.
- **Per-channel settings masih memakai scalar fields bersama — OPEN.**
  `apply_nudge_settings` tetap menulis `proactive_enabled`, `scene_event_chance`,
  `pair_every`, idle/cooldown/max, dan `scene_events_enabled` ke atribut coordinator.
  Alur `_eligible_proactive_channel`/`maybe_proactive` menerapkan ulang settings
  channel terpilih sebelum dipakai, dan `_channel_proactive_enabled` membaca store
  per channel untuk gate; tetapi kode lain yang membaca scalar di luar alur tersebut
  bisa melihat nilai channel yang terakhir di-apply. Belum dimigrasikan ke config
  per-channel karena di luar scope minimum Batch 1.
- **In-flight proactive task gate hanya di entry — OPEN.**
  `_run_initiative`/`_run_pair_conversation` mengecek `_channel_proactive_enabled`
  saat task mulai; belum ada pengecekan ulang tepat sebelum pengiriman Discord di
  dalam `CharacterBot` jika Nudge dimatikan saat generasi berlangsung.
- **`NudgeView._apply_runtime` broad `TypeError` fallback — OPEN (tidak disentuh).**
- **GUI permission checks (`NudgeView`/`NudgeAdvancedModal`) tidak konsisten — OPEN
  (tidak disentuh).**
- **`min_scene_event_interval` belum ditegakkan; error persistensi store diabaikan;
  monitor GUI belum apply runtime; default env `NUDGE_*` belum dimuat — OPEN
  (tidak disentuh Batch 1).**
- **Shared scalar caveat untuk Task 4–5:** tidak ada `current_pair` global; interaction
  context immutable, tetapi gate Nudge coordinator tetap memakai mekanisme Task 1 di atas.

### Batasan lain

- Fallback legacy `kirim_dan_balas` di `_run_pair_conversation` sengaja dipertahankan
  untuk fake/klien lama; `CharacterBot` nyata selalu memakai `generate_pair_reply`.
- `docs/roadmap.md`, `.env.example`, dan `README.md` belum diperbarui (menunggu Task 7).

## Documentation Status

- `docs/superpowers/plans/2026-12-21-roleplay-engine-quality-improvement.md`: tidak diubah
- `docs/development/PROJECT_CONTEXT.md`: tidak diubah
- `docs/development/ARCHITECTURE_DECISIONS.md`: tidak diubah
- `docs/development/IMPLEMENTATION_PROGRESS.md`: UPDATED (status Batch 1 Task 2–5 + verifikasi)
- `docs/roadmap.md`, `.env.example`, `README.md`: belum diubah (pending Task 7)

## Next Step

Review diff Batch 1 (Task 2–5), putuskan commit, lalu lanjut ke Task 6–7 hanya
setelah disetujui. Working tree saat ini belum di-commit dan tetap di branch
`feat/nudge-settings` (HEAD `b62f7a4`, upstream `origin/main`).
