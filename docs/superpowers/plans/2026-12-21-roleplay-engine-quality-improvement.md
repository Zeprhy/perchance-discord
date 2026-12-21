# Roleplay Engine Quality Improvement Implementation Plan

**Goal:** Meningkatkan kualitas, konsistensi, dan naturalitas sistem roleplay multi-karakter yang ada agar karakter berperilaku seperti peserta dalam satu adegan bersama, bukan sekadar chatbot independen yang hanya bereaksi pada pesan user.

**Scope:** core/group.py, core/bot.py, core/scene.py, core/nudge_settings.py, core/app.py, commands/nudge.py, commands/roleplay.py, commands/qol.py, ui/nudge_view.py, ui/help.py, .env.example, README.md, docs/roadmap.md, dan tes-tes baru di tests/.

**Non-Goals (dihapus dari scope):**
- core/emotion.py dan sistem emosi (jealousy, trust decay, energy, mood simulation).
- Semua variabel EMOTION_* di konfigurasi.
- Tes yang khusus untuk sistem emosi.
- Energy-based autonomous behavior dan mood simulation.
- Pair interaction yang bergantung pada target.kirim_dan_balas() tanpa audit semantik.

**Tech Stack:** Python 3.15, pytest + pytest-asyncio (auto mode), discord.py, httpx.

**Spec:** docs/superpowers/specs/2026-12-20-multicharacter-rp-experience-design.md
**Plan sebelumnya (referensi):** docs/superpowers/plans/2026-12-20-multicharacter-rp-experience.md

---

## Global Constraints

- python -m pytest -q (root) dan cd bridge && python -m pytest tests -q harus tetap hijau.
- python -m py_compile pada semua file yang disentuh; tidak ada circular import.
- Jangan menyentuh bridge/.
- Tidak ada secret baru; verifikasi python -m tools.scan_secrets . sebelum selesai.
- Update .env.example, README.md, docs/roadmap.md bila ada config/perilaku baru.
- Nama branch: feat/rpe-quality-improvement (dibuat dari main).
- Roadmap hanya menyebut fitur ini sebagai PLANNED / NOT STARTED. Tidak ada task yang ditandai selesai.
- Tidak boleh menambah jumlah tes yang ada di baseline DoD (roadmap tetap 287 passed root, 15 passed bridge).

## Review Focus - Six likely failure modes (one line each)

1. Nudge toggle ignored - settings stored but not applied at runtime, allowing interactions when they should be disabled.
2. Character selected outside scene - eligible-character logic picks a character that is not participating in the current scene/channel, breaking continuity.
3. Speaker/recipient mix-up - a character's generated prompt references another character's name or perspective, causing identity collision.
4. Pair interaction assumes kirim_dan_balas semantics - target.kirim_dan_balas() audited and found unsuitable for character-originated dialogue; dedicated pair pipeline required.
5. Mutable global current_pair - coordinator uses shared mutable current_pair, breaking multi-channel concurrency.
6. Dialogue history not shared - first character's generated line not recorded as shared history for the second character to read.

## Prioritized Implementation Plan

Urutan task:
1. Nudge Integration
2. Character Activity & Scene Participation
3. Shared Scene Context & Dialogue History
4. Speaker Identity & Interaction Context
5. Character-to-Character Conversation Pipeline
6. Natural Conversation & Repetition Prevention
7. Application Wiring, Regression & Documentation

Setiap task ditulis sebagai unit yang mandiri dan dapat diimplementasi, diuji, dan di-commit secara independen. Dependensi dicatat; task harus diselesaikan dalam urutan yang terdaftar karena task selanjutnya memakan interface yang dibentuk oleh task sebelumnya.

### Task 1 - Nudge Integration

| Files | Modify |
|-------|--------|
| core/nudge_settings.py | Pastikan model NudgeSettings mencerminkan per-channel GUI toggle, talkativeness, scene-event frequency, dan advanced settings (min-idle, cooldown, max-interactions/hour). |
| core/group.py | Tambah apply_nudge_settings(channel_id, settings) yang membaca override per-channel (atau fallback ke .env) dan gate panggilan maybe_proactive serta start_proactive dari coordinator. |
| commands/nudge.py | Wire action 'Save' modal GUI agar menyimpan settings via StateStore dan segera memanggil apply_nudge_settings. |
| ui/nudge_view.py | Verifikasi setiap kontrol advanced setting memperbarui in-memory model; action 'Reset to Default' menghapus override per-channel. |

**Expected behavioral change:**
- Mematikan toggle Nudge utama di GUI segera menghentikan semua interaksi otomatis untuk channel tersebut.
- Mengubah talkativeness, scene-event frequency, atau advanced cooldown/idle memperbarui limit runtime tanpa restart.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_nudge_integration.py (new) | pytest tests/test_nudge_integration.py -q |

**Test expectations:**
- test_nudge_off_stops_proactive - setelah toggle Nudge mati, maybe_proactive() mengembalikan None.
- test_talkativeness_adjusts_probability - talkativeness lebih tinggi menghasilkan lebih banyak panggilan proaktif dalam cooldown.
- test_scene_event_frequency_toggles - setiap tingkat frequency mengubah rata-rata panggilan maybe_random_event.
- test_multi_channel_nudge_isolation - setting Nudge di channel A tidak mempengaruhi channel B (multi-channel concurrency).

**Dependencies:** None (fondasi untuk task berikutnya).

### Task 2 - Character Activity & Scene Participation

| Files | Modify |
|-------|--------|
| core/group.py | Refactor _eligible_proactive_channel untuk menghormati SCENE_EVENTS_ENABLED, SceneState saat ini (lokasi/waktu/atmosfer), dan daftar active_characters. Tambah note_activity(channel, message) yang mencatat karakter sebagai aktif hanya saat pesan adalah pesan RP genuina (bukan command). |
| core/scene.py | Export SceneCoordinator.get(channel_id) dan SceneState.as_dict() sehingga coordinator dapat memeriksa scene saat ini. |
| core/bot.py | Di on_message, panggil self.group.note_activity(message.channel, message) setelah konfirmasi pesan bukan command (tidak diawali !). |

**Expected behavioral change:**
- Karakter ditandai aktif hanya saat user mengirim pesan RP biasa, bukan saat command seperti !nudge atau !scene.
- Pemeriksaan kelayakan coordinator sekarang melihat state scene saat ini, mencegah seleksi karakter yang tidak memiliki konteks scene.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_scene_participation.py (new) | pytest tests/test_scene_participation.py -q |

**Test expectations:**
- test_activity_only_on_rp_messages - pesan non-command mengatur active=True, command tidak.
- test_eligibility_respects_scene - karakter yang tidak ada di scene saat ini dikecualikan dari seleksi proaktif.
- test_activity_lifecycle_enter_active_inactive_exit - karakter masuk scene, menjadi aktif, kemudian tidak aktif, dan keluar dari scene.

**Dependencies:** Task 1 (nudge gating) harus ada terlebih dahulu, karena pemeriksaan kelayakan akan menggunakan limit yang berasal dari nudge.

### Task 3 - Shared Scene Context & Dialogue History

| Files | Modify |
|-------|--------|
| core/bot.py | Refactor kirim_dan_balas dan generate_initiative untuk membangun scene_context tunggal via self.group.scene_context(channel) (dilindungi dengan getattr). Tambahkan ke extra_parts sebelum group-context, untuk keduanya jalur reaktif (pesan user) dan proaktif. |
| core/group.py | Tambah scene_context(self, channel) -> str yang mengembalikan blok terformat [SCENE ADEGAN BERSAMA] (menggunakan SceneCoordinator.format_scene_context) saat scene aktif, sebaliknya "". Tambah push_scene_event dan trigger_random_scene_event yang dapat dipanggil jalur proaktif. |
| core/scene.py | Pastikan format_scene_context berfungsi saat hanya beberapa field tersedia (lokasi, waktu, atmosfer); kembalikan "" saat semua kosong. |
| core/group.py (dialogue history) | Tambah shared_dialogue_history per channel yang menyimpan dialog terbaru antar karakter dalam satu adegan. Setiap generated line dari karakter pertama dicatat dan tersedia untuk karakter kedua. |

**Expected behavioral change:**
- Setiap generation (baik dipicu pesan user maupun jadwal proaktif otonom) menerima scene description, daftar karakter, dan event terbaru yang sama dan up-to-date.
- Karakter tidak lagi "lupa" adegan setelah command user; konteks persisten melalui turn.
- Dialog yang dihasilkan karakter pertama benar-benar dicatat dan tersedia sebagai shared dialogue history bagi karakter kedua.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_scene_context_integration.py (new) | pytest tests/test_scene_context_integration.py -q |

**Test expectations:**
- test_reactive_gets_scene_context - balasan yang dihasilkan dari pesan user mengandung blok scene.
- test_proactive_gets_scene_context - balasan proaktif otonom mengandung blok scene yang sama.
- test_scene_context_consistency - kedua jalur menggunakan instance SceneCoordinator yang sama, sehingga konteks identik.
- test_shared_dialogue_history_recorded_and_available - dialog karakter pertama dicatat dan dapat dibaca karakter kedua.

**Dependencies:** Task 1-2 harus selesai; scene context bergantung pada coordinator dan scene state yang dibentuk sebelumnya.

### Task 4 - Speaker Identity & Interaction Context

| Files | Modify |
|-------|--------|
| core/bot.py | Tambah helper _build_interaction_context(speaker_char, recipient_char, scene_context, shared_history, personal_context) -> InteractionContext yang mengembalikan immutable per-interaction context object dengan: speaker tag, recipient tag, scene context block, shared dialogue history, dan character personal context. Semua {{char}} dan {{user}} placeholder menyelesaikan ke identitas yang benar. |
| core/group.py | Tidak ada mutable global current_pair. Alih-alih, setiap interaksi membawa InteractionContext yang immutable yang diteruskan secara eksplisit. |
| core/config.py | Tambah CHARACTER_IDENTITY_CHECK = True (default True) yang dapat di-off untuk debugging; gunakan untuk mencegah penulisan lintas-identitas. |

**Expected behavioral change:**
- Setiap prompt secara eksplasit menyatakan siapa yang berbicara dan siapa penerima yang dimaksud, menghindari "speaking as another character" secara tidak sengaja.
- Identitas interaksi bawaan immutable per-interaction, bukan mutable global current_pair, sehingga multi-channel concurrency aman.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_identity_consistency.py (new) | pytest tests/test_identity_consistency.py -q |

**Test expectations:**
- test_speaker_tag_correct - prompt yang dihasilkan mengandung tag pemicara yang benar.
- test_recipient_tag_correct - prompt yang dihasilkan mengandung tag penerima yang benar.
- test_no_cross_identity - saat partner karakter berubah, tag partner lama dihapus.
- test_immutable_context_per_channel - interaksi di channel A tidak bocor ke channel B.

**Dependencies:** Task 3 harus selesai; helper identitas bergantung pada string konteks scene yang dibentuk di Task 3.

### Task 5 - Character-to-Character Conversation Pipeline

| Files | Modify |
|-------|--------|
| core/group.py | Implement dedicated pair conversation pipeline. Jangan mengasumsikan target.kirim_dan_balas() cocok untuk menerima dialog karakter lain. Audit terlebih dahulu: semantik kirim_dan_balas() (history handling, user identity assumptions, message dispatch, group notification), cara user identity dan speaker identity ditentukan, cara history percakapan disimpan, cara generated dialogue dikirim ke Discord, dan bagaimana reaktif dan proaktif menggunakan history. Rancang pipeline pair interaction terpisah jika diperlukan. |
| core/bot.py | Pastikan kirim_dan_balas menerima parameter group_depth dan group_visited yang baru dan menyuntikkan instruksi konteks scene dan karakter-identitas yang sesuai. |
| core/config.py | Expose PROACTIVE_PAIR_EVERY (default 3) dan GROUP_PROACTIVE_ENABLED (default True) sebagai environment variables; import di dalam function untuk menghindari circular import. |

**Expected behavioral change:**
- Saat dua atau lebih karakter hadir dan ronde proaktif mencapai PROACTIVE_PAIR_EVERY, percakapan pasangan karakter dijadwalkan secara deterministik.
- Karakter sumber mengajak dengan prompt yang menyebut target dengan nama; target bereaksi dari perspektifnya sendiri; percakapan dicatat dengan group_visited untuk mencegah loop langsung.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_group_pair.py (new) | pytest tests/test_group_pair.py -q |

**Test expectations:**
- test_pair_conversation_deterministic - dengan pair_every=1 dan dua bot, tepat satu percakapan pasangan terjadi per ronde proaktif.
- test_no_self_reply - bot tidak pernah menghasilkan dialog untuk diri sendiri.
- test_group_visited_prevents_immediate_repeat - setelah percakapan pasangan, pasangan yang sama tidak dapat berbicara lagi hingga counter ronde bertambah.
- test_pair_does_not_use_kirim_dan_balas_as_target - pipeline pair tidak mengandalkan semantik target.kirim_dan_balas() untuk dialog karakter lain.

**Dependencies:** Task 1-3 harus selesai; percakapan pasangan bergantung pada nudge gating dan scene-participation eligibility yang dibentuk sebelumnya.

### Task 6 - Natural Conversation & Repetition Prevention

| Files | Modify |
|-------|--------|
| core/group.py | Tambah repetition prevention set recent_dialogue_hashes (per channel, size 5) yang menyimpan hash dari N baris terbaru yang dihasilkan; sebelum menjadwalkan panggilan proaktif baru, periksa apakah teks yang diusulkan sudah ada dalam set. |
| core/bot.py | Di kirim_dan_balas, setelah generation berhasil, masukkan baris yang dihasilkan (dipotong ke max chars) ke dalam set recent-dialogue coordinator. |
| core/group.py | Evaluasi repetition prevention setelah generation dan sebelum dikirim, bukan hanya sebelum generation. |

**Expected behavioral change:**
- Karakter tidak secara berulang mengucapkan baris yang sama dalam waktu dekat, meningkatkan alur percakapan natural.
- Pencegahan repetisi dievaluasi setelah generation dan sebelum dikirim ke Discord.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_group_repetition.py (new) | pytest tests/test_group_repetition.py -q |

**Test expectations:**
- test_no_recent_repeat - dua pesan proaktif berturut-turut tidak identik.
- test_exact_duplicate_prevented_before_send - teks duplikat exact terdeteksi dan dicegah sebelum dikirim.
- test_semantic_repetition_not_claimed - tes tidak mengklaim SHA-256 dapat mendeteksi pengulangan semantik (hanya exact duplicate).
- test_repetition_evaluated_after_generation_before_send - evaluasi terjadi setelah generation dan sebelum pengiriman.

**Dependencies:** Task 1-5 harus selesai; kontrol emosi dan repetisi membangun di atas konteks scene dan helper identitas.

### Task 7 - Application Wiring, Regression & Documentation

| Files | Modify |
|-------|--------|
| core/app.py | Selalu buat group = RPGroupCoordinator(enabled=GROUP_RP_ENABLED, scene=SceneCoordinator(HISTORY_DIR / "scenes.json")); hapus guard if len(entries) > 1. Import SceneCoordinator dari core.scene. Pertahankan guard if group is not None: (akan selalu true). Panggil group.start_proactive() pada startup untuk 1+ bot. |
| .env.example | Tambah env vars baru: SCENE_EVENTS_ENABLED=true, SCENE_EVENT_CHANCE=0.35, PROACTIVE_PAIR_EVERY=3 plus yang sudah ada. Beri komentar bahwa GROUP_PROACTIVE_ENABLED=true juga berlaku untuk mode DM satu karakter. |
| README.md | Perluas section "Nudge - Kontrol Interaksi Otomatis per-Channel" dengan penjelasan gating yang ditingkatkan, dan tambah subsection "Shared Scene Context" yang menggambarkan !scene, !event, percakapan pasangan proaktif, dan single-character DM initiatives. |
| docs/roadmap.md | Tambah baris catatan bahwa fitur "Roleplay Engine Quality Improvement" adalah PLANNED / NOT STARTED. Jangan menandai task sebagai selesai. Jangan menambah jumlah tes baseline. |
| docs/superpowers/plans/2026-12-21-roleplay-engine-quality-improvement.md | Buat file ini dengan rencana lengkap (dokumen yang sedang dibaca). |

**Expected behavioral change:**
- Bot dimulai dengan group coordinator yang fungsional sepenuhnya terlepas dari jumlah karakter.
- Semua variabel konfigurasi baru didokumentasikan dan dapat dioverride per-channel melalui GUI nudge.
- Roadmap dan README sinkron, memudahkan onboarding di masa depan.

**Required tests:**

| Test file | Command |
|-----------|---------|
| tests/test_app_startup.py (new, minimal) | pytest tests/test_app_startup.py -q |

**Dependencies:** Semua task sebelumnya harus selesai; ini adalah langkah wiring akhir.
## Config Audit - Tanggung jawab konfigurasi (tidak tumpang tindih)

| Konfigurasi | Tanggung jawab | Catatan |
|-------------|----------------|---------|
| Nudge per-channel toggle | Mengaktifkan/menonaktifkan semua interaksi otomatis per-channel | Gate utama di runtime |
| GROUP_PROACTIVE_ENABLED | Aktifkan/nonaktifkan proactive secara global | Default true |
| GROUP_RP_ENABLED | Aktifkan/nonaktifkan RP group secara global | Beda dari nudge toggle |
| SCENE_EVENTS_ENABLED | Aktifkan/nonaktifkan event adegan acak | Tidak boleh tumpang tindih dengan nudge |
| PROACTIVE_PAIR_EVERY | Frekuensi percakapan pasangan per ronde proaktif | Tidak ada overlap dengan scene event |

Hindari konfigurasi yang memiliki fungsi tumpang tindih tanpa alasan. Setiap variabel harus memiliki satu tanggung jawab yang jelas.
## Acceptance Criteria (scenario-based)

1. Karakter bisa memulai percakapan dengan karakter lain tanpa menunggu pesan user lain.
2. Karakter berbicara dari perspektifnya sendiri (speaker tag benar), bukan dari perspektif karakter lain.
3. Karakter target merespons dari perspektifnya sendiri dan memahami dialog sebelumnya (recipient tag + scene context + shared dialogue history tersedia).
4. Kedua karakter tidak mengambil alih dialog atau aksi karakter lain (identity checks lolos).
5. Karakter dapat menjaga percakapan multi-turn dengan kontinuitas yang relevan (scene context persisted di seluruh turn).
6. Karakter tidak berulang secara tidak terbatas atau bereaksi satu sama lain (repetition prevention berfungsi).
7. Pengaturan Nudge secara akurat mengaktifkan dan menonaktifkan jenis interaksi yang sesuai (toggle gate panggilan proaktif).
8. Karakter di luar scene yang relevan tidak dipilih sembarangan (eligibility menghormati scene saat ini).
9. Interaksi user-ke-karakter yang ada tetap berfungsi (regression test suite lolos).
10. Tes yang ada tetap valid, dan perilaku yang hilang mendapat coverage regresi (tes baru lolos).
## Change Summary

**Original tasks removed or redesigned:**
- Dihapus seluruh sistem emosi (core/emotion.py, jealousy/trust decay, energy/mood simulation, EMOTION_* env vars, dan tes khusus emotion).
- Dihapus asersi bahwa target.kirim_dan_balas() cocok untuk dialog karakter lain; diganti dengan audit semantik + dedicated pair pipeline.
- Dihapus mutable global current_pair di coordinator; diganti immutable per-interaction context object.
- Dialogue history dipisahkan dari scene metadata; ditambahkan sebagai konteks terpisah yang dicatat dan tersedia untuk karakter lain.

**Original tasks merged or redefined:**
- Task 1 (Nudge) tetap tetapi sekarang mencakup gating yang tepat terhadap panggilan proaktif.
- Task 2 (Activity) sekarang benar membedakan pesan RP dari command.
- Task 3 (Context) sekarang jelas memisahkan scene metadata dari shared dialogue history dan character personal context.
- Task 4 (Identity) menggantikan konsep global current_pair lama dengan immutable per-interaction context object.
- Task 5 (Character-to-character) sekarang menggunakan dedicated pair conversation pipeline, bukan bergantung pada kirim_dan_balas untuk user-originated dialogue.
- Task 6 (Natural conversation) hanya menyertakan repetition prevention (exact duplicate vs semantic repetition dibedakan); emosi dimuarkan sepenuhnya.
- Task 7 (App wiring) menyertakan regression testing dan dokumentasi.

**Roadmap correction:**
- Baris PLANNED / NOT STARTED untuk Roleplay Engine Quality Improvement ditambahkan di docs/roadmap.md.
- Tidak ada task yang ditandai selesai.
- Tidak ada penambahan jumlah tes baseline.
- Struktur, formatting, dan nomor item roadmap yang ada dipertahankan.

**Plan file location:**
docs/superpowers/plans/2026-12-21-roleplay-engine-quality-improvement.md
## Change Summary

**Original tasks removed or redesigned:**
- Dihapus seluruh sistem emosi (core/emotion.py, jealousy/trust decay, energy/mood simulation, EMOTION_* env vars, dan tes khusus emotion).
- Dihapus asersi bahwa target.kirim_dan_balas() cocok untuk dialog karakter lain; diganti dengan audit semantik + dedicated pair pipeline.
- Dihapus mutable global current_pair di coordinator; diganti immutable per-interaction context object.
- Dialogue history dipisahkan dari scene metadata; ditambahkan sebagai konteks terpisah yang dicatat dan tersedia untuk karakter lain.

**Original tasks merged or redefined:**
- Task 1 (Nudge) tetap tetapi sekarang mencakup gating yang tepat terhadap panggilan proaktif.
- Task 2 (Activity) sekarang benar membedakan pesan RP dari command.
- Task 3 (Context) sekarang jelas memisahkan scene metadata dari shared dialogue history dan character personal context.
- Task 4 (Identity) menggantikan konsep global current_pair lama dengan immutable per-interaction context object.
- Task 5 (Character-to-character) sekarang menggunakan dedicated pair conversation pipeline, bukan bergantung pada kirim_dan_balas untuk user-originated dialogue.
- Task 6 (Natural conversation) hanya menyertakan repetition prevention (exact duplicate vs semantic repetition dibedakan); emosi dimuarkan sepenuhnya.
- Task 7 (App wiring) menyertakan regression testing dan dokumentasi.

**Roadmap correction:**
- Baris PLANNED / NOT STARTED untuk Roleplay Engine Quality Improvement ditambahkan di docs/roadmap.md.
- Tidak ada task yang ditandai selesai.
- Tidak ada penambahan jumlah tes baseline.
- Struktur, formatting, dan nomor item roadmap yang ada dipertahankan.
**Plan file location:**
docs/superpowers/plans/2026-12-21-roleplay-engine-quality-improvement.md

**Main findings (audit summary):**
- Nudge settings disimpan tetapi tidak konsisten diterapkan di runtime.
- Karakter activity dikaitkan dengan event Discord; scene context seringkali hilang.
- Pair-conversation logic terfragmentasi dan tidak terjangkau tanpa trigger user eksplisit.
- Jalur prompt reaktif dan proaktif membangun konteks secara independen, menyebabkan drift identitas dan perspektif.
- Sistem emosi dan repetition prevention belum ada, menyebabkan dialog robotik dan looping.
- kirim_dan_balas() memerlukan audit semantik sebelum digunakan untuk dialog karakter lain.

**Proposed implementation stages** (as listed above) address these findings in priority order, with clear task boundaries, test-first approach, and minimal risk of regressions.

**Decisions needing review:**
- Apakah kirim_dan_balas() layak untuk target dalam pair conversation, atau apakah dedicated pipeline diperlukan.
- Apakah InteractionContext immutable cukup untuk semua kasus penggunaan multi-channel.
- Apakah ukuran repetition-prevention hash set (5) cukup untuk semua skenario.
