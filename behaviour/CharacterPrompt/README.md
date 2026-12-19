# Overlay Prompt per Karakter

Taruh file di folder ini dengan nama **sama persis** dengan ID karakter (nama file
`.png` di `characters/`, tanpa ekstensi), contoh: `Rena Oomiya.txt`.

## Mode default — additive

Isi file ditambahkan ke prompt global (`GlobalSystemPrompt.txt`) hanya untuk
karakter tersebut. Cocok untuk menambah sifat/gaya bicara (tsundere, yandere,
kebiasaan unik) tanpa mengubah karakter lain.

```
Kamu cenderung tsundere: mudah malu, sering menyangkal perasaanmu, dan
memanggil {{user}} dengan nada menantang walau sebenarnya peduli.
```

Placeholder `{{char}}` dan `{{user}}` diganti otomatis.

## Mode override

Bila baris pertama yang tidak kosong adalah `[OVERRIDE]`, isi file
**menggantikan** global prompt untuk karakter ini (aturan format global ikut
hilang). Gunakan hanya jika benar-benar paham konsekuensinya.

```
[OVERRIDE]
Kamu adalah {{char}}. Balas selalu dalam Bahasa Indonesia dengan gaya ...
```

## Catatan

- File `*.txt` di folder ini di-`.gitignore` (sensitif); jangan commit.
- Overlay additive dibaca ulang setiap giliran RP (langsung berlaku tanpa
  restart). Mode override juga memengaruhi payload karakter saat sesi remote
  disinkronkan.
