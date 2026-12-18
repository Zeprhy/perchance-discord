# Catatan Roadmap Fase 2 & 3

Fase 1 sudah diimplementasikan: Mood & Energy, Trust & Jealousy, Outfit/Mode,
Milestone Sikap, HUD status, warna embed dinamis mengikuti mood, serta `!help`
card satu kolom.

## Fase 2 — Minigame & Interaksi Khusus

- **`!mind` / `!peek`**: WAJIB dijalankan lewat **temporary chat** di bridge
  (buat chat sementara, generate, lalu hapus chat tersebut) agar tidak
  mengotori riwayat chat RP utama. Tampilkan hasil sebagai spoiler box.
- **`!text <pesan>`**: Phone/SMS mode dengan tampilan chat HP (header online,
  jam, balasan singkat tanpa narasi panjang).
- **`!tod`**: Truth or Dare; tambahkan kategori **Minigame** di `!help`
  karena kategori ini belum ada.
- **`!sleep`**: ringkas memori hari itu bila memungkinkan, pulihkan `energy`
  ke 100%, ubah `world_state` ke pagi hari baru, lalu beri respon selamat tidur.
  Tambahkan config `SLEEP_ENERGY_RESTORE` saat fitur ini dibuat.

## Fase 3 — Visual Novel Polish

- **Visual Novel choice buttons**: sediakan toggle **`!vn on/off`** dengan
  default **off**.
- Saat pilihan dijadikan tombol di bawah balasan, **bersihkan teks opsi dari
  body pesan** agar tidak tampil ganda.
- Gabungkan tombol pilihan ke `RPResponseView` dengan tetap menjaga budget
  komponen/tombol Discord (maksimal 5 baris komponen per pesan).
