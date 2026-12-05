# CS Opportunity Radar (`cs-opportunity-radar`)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-18181b?style=flat-square)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Stdlib%20Only-10b981?style=flat-square)](#hızlı-başlangıç)
[![License: MIT](https://img.shields.io/badge/License-MIT-6b7280?style=flat-square)](./LICENSE)

Bilgisayar Mühendisliği öğrencileri ve yazılım geliştiriciler için önümüzdeki **hackathon, algoritma/CTF yarışması, açık kaynak mentorluk ve bootcamp** fırsatlarını canlı olarak keşfeden, **HTTP 404 kalkanıyla** doğrulayan, tekilleştiren ve kişisel başvuru takibi sunan web uygulaması.

> **Sıfır Kurulum Engeli:** Çekirdek sistem yalnızca **Python 3.11+ standart kütüphanesi** ile çalışır. API anahtarı girmeden bile resmi API'ler ve sitemap kaynakları üzerinden canlı fırsatları çeker; isteğe bağlı `.env` ile **Gemini Flash, Tavily, Kaggle, Supabase ve Telegram** entegrasyonlarını açabilirsin.

---

## Temel Özellikler

| Katman | Ne Yapar? |
| :--- | :--- |
| **Canlı Kaynak Keşfi** | Devpost API, CTFtime API, Codeforces API, LeetCode GraphQL, GSoC/LFX/MLH ve Türkiye platformlarının (`Teknofest`, `Coderspace`, `Patika.dev`, `BTK Akademi`, `Youthall`) sitemap + JSON-LD verilerini toplar. |
| **HTTP 404 Kalkanı** | Kayıt öncesi her linke `HEAD` / `GET` doğrulaması yapar; `404/410/5xx`, DNS hataları ve test alan adlarını eler. |
| **Hibrit Tekilleştirme** | Vektör benzerliğini kategori, son başvuru tarihi farkı ve kulvar etiketleriyle birleştirerek kardeş yarışmaları ayırır, farklı sitelerdeki mükerrer ilanları birleştirir. |
| **Minimalist Web Paneli** | Açık/Koyu tema, Kart & Kompakt Tablo görünümü, sağdan açılan detay çekmecesi, kişisel durum (`Kaydettim` / `Başvurdum` / `Gizle`), kişisel not ve `.ics` / Google Takvim desteği. |
| **Otomasyon & Güvenlik** | GitHub Actions ile günde 2 kez otomatik tarama (`09:00` ve `20:00 TSİ`), yerel pre-commit kancası ve CI gizli anahtar sızıntı tarayıcısı (`scripts/check_secrets.py`). |

---

## Hızlı Başlangıç

### Tek Tıkla Başlatma (Windows)
Klasör içindeki **`baslat.bat`** dosyasına çift tıkla — yerel sunucuyu başlatır ve tarayıcıyı otomatik açar.

### Terminal Üzerinden
```powershell
# 1. Proje klasörüne geç
cd cs-opportunity-radar

# 2. Sunucuyu başlat ve tarayıcıyı aç (veritabanı boşsa canlı kaynakları otomatik tarar)
python main.py serve --port 8000 --open
```

Tarayıcıdan **`http://127.0.0.1:8000`** adresini açabilirsin.

---

## GitHub Pages ile Ücretsiz Uzaktan Yayınlama

Bu depo **çift modlu (Dual-Mode)** çalışır: yerelde Python API'sine bağlanır, GitHub Pages üzerinde ise otomatik üretilen statik `web/data/` verisiyle çalışıp ziyaretçilerin kişisel kaydetme/notlarını tarayıcılarında (`localStorage`) saklar.

1. Bu klasörü GitHub'a yükle (`.env` ve `/data/` otomatik hariç tutulur).
2. GitHub'da **Settings → Pages → Build and deployment → Source** seçeneğini **GitHub Actions** yap.
3. İsteğe bağlı olarak **Settings → Secrets and variables → Actions** kısmına `GEMINI_API_KEY` vb. ekle. `.github/workflows/deploy_pages.yml` günde 2 kez (`09:00` ve `20:00 TSİ`) canlı taramayı çalıştırıp `https://<kullanici-adin>.github.io/cs-opportunity-radar/` adresini otomatik günceller.

### Diğer CLI Komutları

| Komut | Açıklama |
| :--- | :--- |
| `python main.py scan` | Canlı kaynakları HTTP 404 kalkanıyla tarar. |
| `python main.py verify-links` | Kayıtlı tüm aktif linkleri yeniden doğrular, 404 olanları arşivler. |
| `python main.py export-ics --output data/takvim.ics` | Aktif fırsatları 24 saat hatırlatıcılı `.ics` takvimine aktarır. |
| `python scripts/check_secrets.py` | GitHub'a yüklemeden önce tüm dosyaları gizli anahtar sızıntısına karşı tarar. |
| `python -m unittest discover -s tests -v` | Tüm birim testlerini çalıştırır. |

---

## Sistem Akışı

```mermaid
flowchart LR
    A[Stage 1: Canlı Kaynaklar<br/>Devpost · CTFtime · Codeforces · Sitemap] --> B{seen_urls<br/>önbelleğinde var mı?}
    B -- Evet --> C[Atla]
    B -- Hayır --> D[Stage 2: Temiz Markdown +<br/>Gemini / Kural Tabanlı Çıkarım]
    D --> E{HTTP 404 Kalkanı &<br/>TSİ Tarih Geçerli mi?}
    E -- Hayır --> F[Reddet &amp; Önbelleğe Al]
    E -- Evet --> G[Stage 3: Hibrit Tekilleştirme]
    G --> H[(SQLite / Supabase pgvector)]
    H --> I[Web Paneli · .ics Takvim · Telegram]
```

---

## İsteğe Bağlı API Anahtarları (`.env`)

Çekirdek uygulama anahtarsız da çalışır. Ekstra AI çıkarımı, açık web araması veya bildirim için `.env.example` dosyasını `.env` adıyla kopyalayıp ihtiyacın olanları doldurabilirsin:

| Değişken | Amaç | Ücretsiz Kaynak |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yapılandırılmış JSON çıkarımı (`AIza...` ve `AQ....` destekli) | [Google AI Studio](https://aistudio.google.com/api-keys) |
| `TAVILY_API_KEY` / `SERPER_API_KEY` | Haftalık açık web araması | [Tavily](https://app.tavily.com) / [Serper](https://serper.dev) |
| `JINA_API_KEY` | JS ağırlıklı sayfaları hızlı Markdown okuma | [Jina Reader](https://jina.ai/reader/) |
| `KAGGLE_USERNAME` / `KAGGLE_KEY` | Resmi Kaggle yarışma listesi | [Kaggle Settings](https://www.kaggle.com/settings) |
| `SUPABASE_URL` / `SUPABASE_SERVICE_KEY` | Bulut PostgreSQL + `pgvector` senkronizasyonu | [Supabase](https://supabase.com/dashboard) |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | Yeni fırsatlar için anlık Telegram bildirimi | `@BotFather` & `@userinfobot` |

---

## Public GitHub Güvenliği

1. **`.env` ve `data/` izole edilmiştir:** `.gitignore` dosyası `.env`, `.env.*`, `data/`, `*.db` ve `*.ics` dosyalarını otomatik hariç tutar.
2. **Yerel Pre-Commit Koruması:** Git kullanırken şu komutu bir kez çalıştırarak anahtar sızıntılarını commit aşamasında engelleyebilirsin:
   ```powershell
   git config core.hooksPath .githooks
   ```
3. **GitHub Actions Secrets:** Otomatik tarama ve CI için anahtarları repoya değil, **Settings → Secrets and variables → Actions** altına ekle.

---

## Klasör Yapısı & Dokümantasyon

```text
cs-opportunity-radar/
├── .github/workflows/       # CI (ci.yml) ve günlük cron tarama (opportunity_radar.yml)
├── .githooks/               # Yerel pre-commit gizli anahtar kancası
├── docs/
│   ├── MIMARI_VE_ALGORITMALAR.md    # Detaylı mimari, algoritmalar ve fonksiyon sözlüğü
│   └── API_VE_GUVENLIK_REHBERI.md   # Adım adım API alma ve Public repo güvenlik rehberi
├── radar/                   # Modüler Python çekirdeği
├── scripts/                 # Sızıntı tarayıcı (check_secrets.py)
├── supabase/                # PostgreSQL + pgvector şeması (schema.sql)
├── tests/                   # Birim testleri (test_radar.py)
├── web/                     # Minimalist Açık/Koyu tema arayüzü
├── main.py                  # CLI giriş noktası
└── .env.example             # Güvenli ortam değişkeni şablonu
```

* Teknik Mimari, Algoritmalar ve Fonksiyon Rehberi → **[docs/MIMARI_VE_ALGORITMALAR.md](./docs/MIMARI_VE_ALGORITMALAR.md)**
* API Anahtarı & Public Repo Güvenlik Rehberi → **[docs/API_VE_GUVENLIK_REHBERI.md](./docs/API_VE_GUVENLIK_REHBERI.md)**
