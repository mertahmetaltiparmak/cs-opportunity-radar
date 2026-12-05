# 🔑 API Anahtarları ve Public GitHub Güvenlik Rehberi

**CS Fırsat Radarı**, herhangi bir API anahtarı girmesen bile Devpost API, CTFtime API, Codeforces API, LeetCode GraphQL, Türkiye platform sitemapleri (JSON-LD/OpenGraph) ve doğrulanmış ekosistem hub'ları üzerinden çalışır.

Ancak **Gemini Flash** (akıllı metin çıkarımı), **Tavily / Serper** (açık web araması), **Kaggle API**, **Supabase** (bulut veritabanı) ve **Telegram Bot** bildirimlerini açmak istersen, bu anahtarların tamamını **ücretsiz** katmanlardan alıp Public GitHub reponda güvenle kullanabilirsin.

---

## 1. Ücretsiz API Anahtarları Nereden ve Nasıl Alınır?

| Değişken Adı | Nereden Alınır? | Adım Adım Alma Rehberi & Ücretsiz Kota |
| :--- | :--- | :--- |
| **`GEMINI_API_KEY`** | [Google AI Studio](https://aistudio.google.com/apikey) | Google hesabınla giriş yap → **Create API Key** butonuna tıkla → Çıkan anahtarı kopyala. Ücretsiz katman günlük yüzlerce ilan analizine yeter. |
| **`TAVILY_API_KEY`** | [Tavily App](https://app.tavily.com) | Hesap oluştur → Dashboard'daki `tvly-...` anahtarını kopyala. Ayda **1.000 ücretsiz** yapay zeka dostu web araması verir. |
| **`SERPER_API_KEY`** *(Alternatif)* | [Serper.dev](https://serper.dev) | Tavily yerine Google sonuçları istersen kayıt olup **2.500 ücretsiz** başlangıç kredisi alabilirsin. |
| **`JINA_API_KEY`** *(İsteğe bağlı)* | [Jina Reader](https://jina.ai/reader/) | Anahtarsız da çalışır; yüksek hız limiti gerekirse ücretsiz key üretip ekle. |
| **`KAGGLE_USERNAME`** & **`KAGGLE_KEY`** | [Kaggle Settings](https://www.kaggle.com/settings) | Hesap ayarlarına git → **API** bölümünde **Create New Token**'a tıkla. İnen `kaggle.json` içindeki `username` ve `key` alanlarını `.env` dosyasına yaz. |
| **`SUPABASE_URL`** & **`SUPABASE_SERVICE_KEY`** | [Supabase Dashboard](https://supabase.com/dashboard) | Yeni proje aç → `supabase/schema.sql` içeriğini **SQL Editor**'de çalıştır → **Project Settings → API** ekranından Project URL ve `service_role` key'i al. (500 MB ücretsiz PostgreSQL + `pgvector`). |
| **`TELEGRAM_BOT_TOKEN`** & **`TELEGRAM_CHAT_ID`** | Telegram `@BotFather` & `@userinfobot` | Telegram'da `@BotFather` botuna `/newbot` yazıp bot token'ını al. Kendi Chat ID'ni öğrenmek için `@userinfobot`'a mesaj at. Oluşturduğun bota ilk mesajı (`/start`) göndermeyi unutma. |

---

## 2. Public GitHub Reposunda API Anahtarlarını Nasıl Gizlersin?

Projeyi GitHub'da **Public (Herkese Açık)** yayınlarken anahtarlarının çalınmasını önlemek için **4 katmanlı güvenlik kuralını** uygula:

### Katman 1: Yerel Ortamda Sadece `.env` Kullan ve `.gitignore` ile Koru
1. Proje klasöründeki `.env.example` dosyasını kopyalayıp adını `.env` yap:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Gerçek anahtarlarını sadece `.env` içine yaz. **Asla `.py` veya `.js` dosyalarının içine yapıştırma.**
3. `.gitignore` dosyasında `.env`, `.env.*` ve `data/` satırları zaten tanımlıdır; böylece `git add .` yaptığında `.env` git'e **eklenmez**.

### Katman 2: GitHub Actions İçin "Repository Secrets" Kullan
Otomatik tarama dosyamız (`.github/workflows/opportunity_radar.yml`) anahtarları koddan değil, GitHub'ın şifreli kasasından (`${{ secrets.GEMINI_API_KEY }}` vb.) okur:
1. GitHub'da deponu aç → **Settings** sekmesine gir.
2. Sol menüden **Secrets and variables → Actions** yolunu izle.
3. **New repository secret** diyerek aşağıdaki anahtarları tek tek ekle:
   - `GEMINI_API_KEY`
   - `TAVILY_API_KEY` *(veya `SERPER_API_KEY`)*
   - `JINA_API_KEY` *(opsiyonel)*
   - `KAGGLE_USERNAME`, `KAGGLE_KEY` *(opsiyonel)*
   - `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` *(opsiyonel)*
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` *(opsiyonel)*
4. GitHub Actions loglarında secret değerleri otomatik olarak `***` şeklinde maskelenir.

### Katman 3: Frontend / Backend Ayrımı (İstemciye Key Sızdırma)
- Tarayıcıda çalışan `web/app.js` ve `web/index.html` dosyalarında **hiçbir API anahtarı bulunmaz**.
- Eğer ileride Vercel üzerinde ayrı bir Next.js ön yüzü yayınlarsan, tarayıcıya yalnızca Supabase'in salt-okunur (`SELECT`) RLS politikasıyla kısıtlı **`anon public` anahtarını** ver; `SUPABASE_SERVICE_KEY`, `GEMINI_API_KEY` ve `TELEGRAM_BOT_TOKEN` yalnızca Python arka ucunda veya GitHub Actions'ta kalmalıdır.

### Katman 4: Otomatik Sızıntı Tarayıcı, Pre-Commit Kancası & CI
* **Yerel Pre-Commit Kancası:** Repo içinde `.githooks/pre-commit` hazırdır. Şu komutu çalıştırarak her `git commit` öncesinde `scripts/check_secrets.py` tarayıcısını otomatik çalıştırabilirsin:
  ```powershell
  git config core.hooksPath .githooks
  ```
* **Manuel Tarama & CI:** `python scripts/check_secrets.py` komutu tüm repo dosyalarını `AIza...`, `AQ....`, `tvly-...`, `sk-...`, Telegram bot token ve takip edilen `.env`/`.db` dosyalarına karşı tarar. Aynı kontrol `.github/workflows/ci.yml` ile her GitHub `push` işleminde otomatik çalışır.
* `git push` yapmadan önce ayrıca `git status` çıktısında `.env` veya `data/` olmadığını doğrula.
* **Yanlışlıkla bir anahtar commit edersen:** Dosyayı sonradan silmek yetmez (Git geçmişinde kalır). Hemen ilgili panelden (Google AI Studio / Tavily / BotFather vb.) **eski anahtarı iptal edip (Revoke) yeni anahtar üret**.
