---
title: VidDrop
emoji: ⬇️
colorFrom: blue
colorTo: cyan
sdk: docker
app_port: 7860
pinned: false
---

# VidDrop — iPhone Video İndirici (PWA + iOS Kestirme)

YouTube, Instagram (Reels/Post/Carousel), TikTok (filigransız), X (Twitter), Reddit ve `yt-dlp`'nin desteklediği **1000+ platformdan** doğrudan iPhone'a güncel video ve ses indirme aracı.

## Özellikler
- **iPhone Galeri Uyumlu MP4 Garantisi:** Videoları öncelikli olarak H.264/HEVC + AAC indirir; VP9, AV1 veya Opus sesli videoları `ffmpeg` ile otomatik iPhone Fotoğraflar uyumlu MP4'e dönüştürür (`+faststart`).
- **PWA + iOS Kestirme (Paylaş Menüsü):**
  - Safari → *Ana Ekrana Ekle* ile tam ekran mobil uygulama deneyimi.
  - Apple *Kestirmeler (Shortcuts)* ile Instagram/TikTok/YouTube/X içinden **Paylaş → VidDrop** deyip tek dokunuşla doğrudan iPhone Galeri'ye kaydetme.
- **Her Zaman Güncel Motor (`yt-dlp` + Deno/Node EJS):**
  - 24 saatte bir otomatik `yt-dlp` güncelleme + Ayarlar'dan tek tıkla (Stable / Nightly) canlı güncelleme.
  - 2026 YouTube imza çözümü için Docker içinde **Deno** yerleşik gelir; Mac'te lokalde **Node.js** otomatik algılanır.
- **Önizleme & Kalite Seçimi:** Kapak fotoğrafı, başlık, süre, tahminî dosya boyutu, 4K/1080p/720p veya sadece ses (M4A/MP3) ve çoklu gönderi (carousel) seçici.
- **Cookie Yönetimi & Erişim Şifresi:** Instagram/X/YouTube bot doğrulaması için Netscape `cookies.txt` yükleme + bulutta kalıcı olması için `YTDLP_COOKIES_B64` Secret desteği + kişisel `ACCESS_KEY` koruması.
- **Disk Dostu:** İndirilen dosyalar telefona aktarıldıktan/TTL dolduktan sonra sunucudan otomatik silinir.

---

## Bedava & Her Yerden Erişim Kurulum Seçenekleri ($0)

### Seçenek 1 (En İyisi — Önerilen): Hugging Face Spaces (Ücretsiz 2 vCPU, 16 GB RAM)
1. [huggingface.co](https://huggingface.co) üzerinde ücretsiz hesap aç.
2. **Spaces → Create new Space** de:
   - **Space SDK:** `Docker` (Blank template)
   - **Hardware:** `CPU basic (Free)` — 2 vCPU, 16 GB RAM
   - **Visibility:** `Public` veya `Private` (Public yaparsan mutlaka `ACCESS_KEY` ekle!)
3. Bu klasördeki tüm dosyaları Space reposuna yükle / git push yap (bu `README.md` başındaki YAML bloğu otomatik algılanır!).
4. Space → **Settings → Variables and secrets** kısmına:
   - `ACCESS_KEY`: kendin belirlediğin güçlü bir şifre (sadece sen kullanabil diye!)
   - `YTDLP_COOKIES_B64`: (isteğe bağlı) Instagram/YouTube cookie dosyanın Base64 hali (uygulamanın Ayarlar sekmesinden 1 tıkla üretebilirsin).
5. Space ayağa kalkınca **Embed this Space → Direct URL** (`https://<kullanici>-<space>.hf.space`) adresini iPhone Safari'de aç → **Paylaş → Ana Ekrana Ekle**!

### Seçenek 2: Render.com (Ücretsiz Docker Web Service)
1. Bu klasörü bir GitHub reposuna yükle.
2. [render.com](https://render.com) → **New → Blueprint** (veya Web Service → Docker) ile repoyu bağla (`render.yaml` otomatik algılanır ve `ACCESS_KEY` üretir).
3. Verilen `https://viddrop-xxxx.onrender.com` adresini iPhone Safari'de aç. *(Not: Render ücretsiz planda 15 dk kullanılmayınca uyur, ilk açılış ~30-50 sn sürebilir ve RAM limiti 512 MB'dır.)*

### Seçenek 3: Kendi Mac'inde Anında Çalıştır
```bash
chmod +x run_local.sh
./run_local.sh
```
Aynı Wi-Fi'daki iPhone'dan terminalde yazan `http://192.168.x.x:7860` adresini aç.

---

## Ortam Değişkenleri (Environment Variables)
| Değişken | Varsayılan | Açıklama |
| --- | --- | --- |
| `PORT` | `7860` | Sunucu portu (HF Spaces `7860`, Render otomatik ayarlar) |
| `ACCESS_KEY` | *(boş)* | Kişisel erişim şifresi. Buluta koyarken **mutlaka ayarla**. |
| `AUTO_UPDATE_HOURS` | `24` | `yt-dlp` otomatik güncelleme periyodu (saat). `0` ile kapatılır. |
| `YTDLP_COOKIES_B64` | *(boş)* | Base64 kodlu `cookies.txt` (yeniden başlatmalarda kalıcı olur). |
| `FILE_TTL_SECONDS` | `900` | Geçici dosyaların sunucuda tutulma süresi (saniye, varsayılan 15 dk). |
