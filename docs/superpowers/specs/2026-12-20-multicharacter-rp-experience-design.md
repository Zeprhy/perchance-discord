# Multi-Character RP Experience Upgrade — Design

## Intent & Why

Roleplay multi-karakter saat ini terasa hambar karena tiap karakter terisolasi:
tidak ada state adegan bersama, karakter jarang berbicara satu sama lain tanpa
dipicu user, dan saat hanya ada satu karakter (atau channel sepi) bot tidak
pernah memulai apa pun. Tujuan perubahan ini adalah membuat adegan terasa hidup
dan natural untuk 1 karakter maupun banyak karakter.

## Goals

- **Scene adegan bersama per channel**: lokasi, waktu, suasana, karakter aktif,
  dan riwayat event adegan yang disuntik ke prompt semua karakter.
- **Karakter berbincang dengan karakter lain**: reaksi lintas-karakter memakai
  konteks adegan yang sama, dan loop inisiatif kadang memilih dua karakter untuk
  bercakap-cakap tanpa user.
- **Event adegan acak**: cuaca/gangguan/suasana yang muncul saat channel sepi
  dan langsung terlihat oleh semua karakter.
- **Inisiatif karakter untuk 1+ karakter**: karakter bisa mengajak user, mengirim
  pesan chat singkat, atau melakukan sesuatu sendiri; juga berfungsi di DM untuk
  mode satu karakter.
- **Command**: `!scene` mengatur/menampilkan adegan bersama, `!event` memicu atau
  menambah event adegan.

## Non-Goals

- Tidak mengubah bridge (`bridge/`).
- Tidak menambah database eksternal; persistensi scene memakai `StateStore` JSON.
- Tidak membuat karakter mengirim DM Discord terpisah; inisiatif "text user"
  adalah pesan RP bergaya chat di channel/DM yang sedang dipakai.

## Constraints

- `python -m pytest -q` dan `cd bridge && python -m pytest tests -q` harus hijau.
- Perubahan perilaku baru harus lewat test RED→GREEN.
- `.env.example`, `README.md`, `docs/roadmap.md` diperbarui.
- Tidak ada secret baru.

## Approaches Considered

- **Opsi A — Shared Scene State**: fondasi adegan bersama. Dipilih.
- **Opsi B — Matriks hubungan antar-karakter**: tidak dipilih sekarang; butuh
  state per pasangan yang lebih besar.
- **Opsi C — Reaksi lintas-karakter hidup + event acak**: dipilih.
- **Gabungan A + C + percakapan antar-karakter**: pendekatan yang disetujui user.

## Design Decisions

- `core/scene.py` memiliki `SceneEvent`, `SceneState`, `normalize_scene`,
  `format_scene_context`, `record_event`, `generate_random_event`, dan
  `SceneCoordinator` per channel (persisten via `StateStore`).
- `RPGroupCoordinator` selalu ada (1+ bot), memegang `SceneCoordinator`, dan
  mengelola inisiatif proaktif: rotasi varian `invite` → `text` → `solo`, event
  adegan acak berbasis `rng`, dan percakapan pasangan karakter setiap
  `PROACTIVE_PAIR_EVERY` putaran saat ada ≥2 bot.
- Proaktif di DM hanya diizinkan untuk mode satu karakter; channel guild tetap
  seperti sebelumnya. `GROUP_PROACTIVE_ENABLED` default menjadi `true`.
- `CharacterBot` menyuntikkan konteks scene ke `extra_instruction` pada
  `kirim_dan_balas` dan `generate_initiative`, serta mendaftarkan karakter aktif
  saat menerima pesan.
- `!scene <latar>` mendukung format `lokasi | waktu | suasana` dan tetap
  memperbarui world_state responder. `!event` menampilkan event, memicu event
  acak (`random`), atau menambah event manual lalu memicu reaksi karakter.
- Config baru: `SCENE_EVENTS_ENABLED` (default `true`), `SCENE_EVENT_CHANCE`
  (default `0.35`), `PROACTIVE_PAIR_EVERY` (default `3`).

## What's Left to the Builder

- Detail implementasi tiap task ada di plan
  `docs/superpowers/plans/2026-12-20-multicharacter-rp-experience.md`.
