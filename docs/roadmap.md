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

## Fase 3 — Visual Novel Polish (belum diimplementasikan)

- **Visual Novel choice buttons**: sediakan toggle **`!vn on/off`** dengan
  default **off**.
- Saat pilihan dijadikan tombol di bawah balasan, **bersihkan teks opsi dari
  body pesan** agar tidak tampil ganda.
- Gabungkan tombol pilihan ke `RPResponseView` dengan tetap menjaga budget
  komponen/tombol Discord (maksimal 5 baris komponen per pesan).
