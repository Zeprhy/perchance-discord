# Catatan Roadmap Fase 2 & 3

## Status

- **Fase 1 selesai**: Mood & Energy, Trust & Jealousy, Outfit/Mode, Milestone
  Sikap, HUD status, warna embed dinamis mengikuti mood, serta `!help` card satu
  kolom.
- **Fase 2 selesai**: `!mind`/`!peek` (temporary chat + spoiler), `!text` (Phone
  UI), `!tod`, dan `!sleep`.

## Fase 2 — Catatan Implementasi

- **Target mention wajib**: `!mind`, `!peek`, `!text`, `!tod`, dan `!sleep`
  harus diarahkan ke karakter lewat mention, misal `!mind <@karakter>`,
  `!text <@karakter> halo`, `!tod <@karakter> truth`, `!sleep <@karakter>`.
  `!profile <@karakter>` juga mendukung mention target (tanpa mention tetap
  memakai karakter responder/utama).
- **`!mind` / `!peek`**: dijalankan di **temporary chat** bridge
  (`buat_chat(..., include_greetings=False)`), lalu chat sementara selalu
  dihapus di blok `finally`. Chat RP utama tidak menerima pesan baru; hasil
  dibungkus spoiler `||...||`. Alias `!peek` memakai handler yang sama.
- **`!text`**: memakai chat RP utama dengan instruksi khusus gaya chat HP/SMS
  (singkat, tanpa narasi panjang) dan dikirim sebagai embed Phone UI dari
  `ui/phone.py` (header Online + jam + bubble user/karakter).
- **`!tod`**: Truth or Dare; mode bisa dipaksa dengan argumen `truth`/`dare`
  atau dipilih acak. Kategori **Minigame** ditambahkan ke `!help`.
- **`!sleep <@karakter>`**: yang tidur adalah **karakter target**, bukan user.
  Sebelum merespons, memori chat dirangkum best-effort; balasan selamat tidur
  dibuat dengan konteks malam saat ini; setelah balasan terkirim, state
  karakter diperbarui: `energy` dipulihkan ke `SLEEP_ENERGY_RESTORE` (default
  100%), `mood` menjadi `Netral` (atau `Ngantuk` bila hasil restore di bawah
  ambang), dan `world_state` maju ke `time_of_day = "pagi"` dengan suasana pagi
  baru. Konfigurasi ada di `.env.example`.

## Fase 3 — Visual Novel Polish (selesai)

- **Visual Novel choice buttons**: toggle **`!vn on/off`** bersifat global dan
  default **off** (`VN_ENABLED=false`). Toggle disimpan di runtime settings lokal
  (`history/runtime_settings.json`) sehingga berlaku untuk semua bot.
- **Pembersihan teks opsi**: `core/vn_choices.py` mengenali blok pilihan
  bernomor/huruf/bullet di akhir balasan (dengan heading `[Pilihan]` atau
  sekuensial tanpa heading). Teks opsi dihapus dari body setelah dikonversi
  menjadi tombol; opsi yang melebihi budget tombol tetap dipertahankan sebagai
  teks.
- **Budget komponen Discord**: `RPResponseView` menaruh tombol dasar
  **Regenerate**, **Lanjut**, **Imagine** di baris 0, lalu tombol pilihan VN
  maksimal 4 baris × 5 tombol (total maksimal 20 pilihan / 5 baris komponen).
- **Klik pilihan**: tombol lama dinonaktifkan, teks pilihan dikirim sebagai
  pesan user ke karakter lewat alur RP normal, dan balasan baru membawa view
  dengan pilihan berikutnya. Hanya user pemicu yang valid yang bisa menekan.
- **Phone UI `!text`**: embed dirapikan (header Online + jam, pemisah, bubble
  user/karakter dengan timestamp konsisten, truncation aman, warna mengikuti
  mood, thumbnail avatar karakter bila tersedia).
- **Group RP robustness**: retry stream aman setelah token parsial dengan reset
  preview, backoff bertahap (2s → 5s → 10s), cek balasan tersimpan pada putus
  koneksi, serta shared turn lock antar-bot agar satu giliran kirim+generate
  tidak diselingi bot lain. `bridge/` tidak diubah.

## GUI Bot Monitor — Pengaturan Roleplay (selesai)

- **Tema warm minimalist**: palet warna dan komponen tombol/kartu dipisah ke
  `tools/monitor_theme.py`; font default `Segoe UI`, latar `#F6EFE6`, kartu
  `#FFF9F2`, aksen `#C96F4A`.
- **Dua halaman**: dashboard (status API/bot dalam bahasa Indonesia, health
  server, log, restart, terminate) dan halaman **Pengaturan Roleplay** yang
  dibuka lewat kartu `🎭 Pengaturan Roleplay`. Tombol `← Kembali` tersedia di
  pojok kiri atas halaman roleplay.
- **Panjang dialog RP**: pilihan `Pendek` / `Sedang` / `Panjang` disimpan lewat
  `core/runtime_settings.py` (`get_dialogue_length`,
  `set_dialogue_length`, `dialogue_length_instruction`) ke
  `history/runtime_settings.json` bersama toggle `!vn`, sehingga bot membacanya
  langsung di setiap giliran RP tanpa restart. Default awal dari
  `RP_DIALOGUE_LENGTH` (`.env.example`).
- **Instruksi prompt**: saat `format_rp=True`, `core/bot.py` menambahkan
  instruksi `[PANJANG DIALOG: ...]` ke `extra_instruction`; instruksi mode
  khusus yang meminta lebih singkat (mis. `!tod`, `!sleep`) tetap diutamakan.
  Aturan default di `behaviour/GlobalSystemPrompt.txt` dilonggarkan agar tidak
  melawan pengaturan runtime.
- **Test**: getter/setter/validasi panjang dialog, mapping instruksi, preview
  GUI, dan pengiriman instruksi panjang ke generate (`124 passed`).
