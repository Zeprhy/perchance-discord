# Security Policy

## Proyek Pribadi — Tidak Ada Program Bug Bounty

Repositori ini adalah proyek pribadi (closed-source) dan **tidak memiliki** program keamanan formal, bug bounty, atau SLA untuk penanganan kerentanan.

## Melaporkan Kerentanan Keamanan

Jika kamu menemukan celah keamanan yang **spesifik pada kode repositori ini** (bukan dependency upstream), laporkan **secara pribadi** ke pemilik:

- **Jangan** buka Issue publik di GitHub
- **Jangan** diskusikan di forum/chat publik
- Kirim laporan langsung ke pemilik repositori (Zeprhy) melalui channel komunikasi pribadi

### Informasi yang Disertakan
1. Deskripsi kerentanan & dampaknya
2. Langkah reproduksi (minimal)
3. Versi/branch yang terpengaruh
4. Apakah sudah dieksploitasi atau hanya teori

## Ruang Lingkup

| Dalam Ruang Lingkup | Di Luar Ruang Lingkup |
|---------------------|----------------------|
| Kode original di `core/`, `commands/`, `ui/`, `tools/` | Dependency third-party (discord.py, httpx, Pillow, fastapi, uvicorn, pydantic, playwright, dll) |
| Logika autentikasi/otorisasi bot | Infrastruktur bridge Perchance (`bridge/`) |
| Penanganan input user Discord | Konfigurasi deployment (VPS, Docker, firewall) |
| Manajemen state & memori karakter | Token/secret yang disimpan di `.env` oleh user |

**Dependency upstream**: Laporkan ke maintainer masing-masing (GitHub Security Advisories, dst).

## Tanggapan

- Pemilik akan mengevaluasi laporan secara **best-effort** (tidak ada jadwal/waktu pasti)
- Jika valid & kritis: patch akan dibuat di branch privat, lalu di-merge ke main
- Tidak ada CVE assignment, tidak ada disclosure timeline publik

## Hardening Default (Sudah Diterapkan)

- Token/secret **hanya** di `.env` (di-ignore git); image Docker tidak membawa `.env`,
  karakter, history, log, atau prompt aktif (diserahkan lewat volume/env_file)
- Pemindaian secret lokal: `python -m tools.scan_secrets .` (deteksi token Discord,
  bearer token; exit 1 bila ada temuan) dan workflow CI `.github/workflows/secret-scan.yml`
  (gitleaks + scanner repo + `pip-audit -r requirements.txt`)
- Bridge & data runtime (`bridge/`, `history/`, `characters/`, `logs/`) di-ignore git
- Overlay prompt sensitif `behaviour/CharacterPrompt/*.txt` di-ignore git (template `.example` tetap di-track)
- `PERCHANCE_BEARER_TOKEN` terpisah dari token Discord
- Structured log (`LOG_FORMAT=json`) hanya metadata + correlation id; tidak mencatat token, isi pesan mentah, atau `.env`
- Endpoint `/metrics` bridge dibatasi localhost dan opsional token terpisah `ACC_METRICS_TOKEN` (bukan bearer bridge)
- Auto-restart terbatas (max 3×/5 menit) mencegah loop crash
- Shared turn lock mencegah race condition antar bot
- Temporary chat `!mind`/`!peek` selalu dihapus di `finally` block
- Orphan cleanup hanya hapus pola `Discord-*` / `ScenePainterTemp`

## Disclaimer

**Penggunaan repositori ini sepenuhnya risiko pengguna.** Pemilik tidak bertanggung jawab atas:
- Kebocoran data akibat misconfiguration deployment
- Penyalahgunaan token/secret yang tidak diamankan user
- Kerentanan di dependency upstream
- Konten RP yang dihasilkan bot (fiktif, uncensored, user-controlled)

---

**Kontak**: Hanya melalui channel pribadi pemilik repositori (Zeprhy).