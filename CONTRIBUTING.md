# Contributing Guidelines

## Proyek Pribadi — Tidak Menerima Kontribusi Eksternal

Repositori ini adalah **proyek pribadi** (personal project) yang dikembangkan dan dikelola sepenuhnya oleh **Zeprhy**.

### Kebijakan
- **Tidak menerima Pull Request** dari pihak mana pun (termasuk AI/asisten kode).
- **Tidak menerima Issue** untuk feature request atau bug report dari publik.
- Kode ini **bukan** proyek open source kolaboratif.

### Alasan
- Proyek ini mengandung logika RP pribadi, konfigurasi karakter, dan preferensi pengguna yang tidak ditujukan untuk dikembangkan bersama.
- Bridge (`bridge/`) dan data runtime (`history/`, `characters/`, `logs/`) bersifat sensitif dan spesifik per deployment.
- Pengembangan dilakukan secara internal sesuai kebutuhan pribadi.

---

## Jika Kamu Ingin Mempelajari / Menggunakan Konsep Serupa

Kamu bebas mempelajari arsitektur, pola desain, atau cuplikan kode yang **tidak bersifat proprietary** (seperti struktur `core/`, `commands/`, `ui/`) untuk proyek **sendiri** dengan catatan:

1. **Jangan** menyalin file konfigurasi pribadi (`.env`, `characters/`, `history/`, `bridge/`).
2. **Jangan** mempublikasikan fork/cloning repositori ini sebagai milikmu.
3. Buat implementasi sendiri dari nol atau referensi publik lain (discord.py, fastapi, dll).
4. Gunakan lisensi MIT/Apache-2.0 untuk kode **mu** sendiri.

---

## Internal Development (Hanya untuk Pemilik)

Jika kamu adalah pemilik repositori (Zeprhy), alur kerja internal:

```bash
# 1. Buat branch fitur/perbaikan
git checkout -b fitur/nama-fitur

# 2. Kembangkan & test
# python -m py_compile <file>
# pytest -q

# 3. Commit dengan pesan jelas
git commit -m "feat: deskripsi singkat"

# 4. Push ke remote pribadi (bukan publik)
git push origin fitur/nama-fitur

# 5. Merge ke main setelah divalidasi
git checkout main && git merge fitur/nama-fitur
```

**Standar kode:**
- `py_compile` harus lolos
- `pytest -q` harus hijau (124+ passed)
- Ikuti SOLID, DRY, KISS
- Type hints wajib pada fungsi baru
- Docstring pada modul/fungsi publik

---

## Pertanyaan?

Hubungi pemilik repositori secara pribadi. Tidak ada saluran publik untuk kontribusi.