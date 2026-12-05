# CS Fırsat Radarı — Çalışma Mantığı, Mimari, Algoritmalar ve Fonksiyon Rehberi

Bu doküman, **CS Fırsat Radarı (`cs-opportunity-radar`)** projesinin uçtan uca çalışma mantığını, katmanlı mimarisini, arka planda kullandığı temel algoritmaları ve her modül/sınıf/fonksiyonun kullanım amacını ayrıntılı olarak açıklar.

---

## 1. Projenin Çalışma Mantığı (Uçtan Uca İşleyiş)

Proje, Bilgisayar Mühendisliği öğrencileri ve yazılım geliştiriciler için web üzerindeki dağınık hackathon, yarışma, bootcamp, teknik atölye ve staj duyurularını **3 aşamalı bir veri hattı (pipeline)** ile toplar, filtreler, tekilleştirir ve kullanıcıya sunar.

### Çalıştırma Modları (`main.py`)
1. **`python main.py serve --port 8000`:** Eski sentetik demo kayıtlarını temizler; veritabanı boşsa gerçek canlı kaynakları **HTTP 404 Kalkanı** ile tarar, ardından `ThreadingHTTPServer` ile hem `web/` minimalist arayüzünü hem de `/api/*` REST/ICS/takip uç noktalarını yayınlar.
2. **`python main.py scan`:** Gerçek dünyadaki canlı kaynakları (`DevpostCollector`, `CTFtimeCollector`, `CodeforcesCollector`, `LeetCodeCollector`, `KaggleCollector`, `SitemapDiscoveryCollector`, `VerifiedEcosystemCollector`, `RSSCollector`, `ListingPageCollector`, `SearchAPICollector`) tarar, `LinkValidator` ile doğrular, SQLite/Supabase'e yazar ve `TelegramNotifier` ile bildirim atar.
3. **`python main.py verify-links`:** Veritabanındaki tüm aktif linkleri paralel HTTP kontrolünden geçirip sonradan `404` verenleri otomatik arşivler.
4. **`python main.py export-ics --output data/takvim.ics`:** Aktif tüm fırsatları RFC 5545 standardında `.ics` takvim dosyasına dönüştürür.
5. **`python main.py demo`:** Yalnızca çevrimdışı birim test/simülasyon amacıyla `DemoSeedCollector` verisiyle pipeline çalıştırır.

### Uçtan Uca Akış Diyagramı

```mermaid
sequenceDiagram
    autonumber
    actor User as Kullanıcı / GitHub Actions
    participant CLI as main.py / server.py
    participant Pipe as OpportunityPipeline
    participant Col as Stage 1 Collectors
    participant DB as SQLiteOpportunityStore
    participant Ext as WebExtractor
    participant Par as OpportunityParser
    participant Dedup as HybridDeduplicator
    participant Out as Telegram / Supabase / .ics

    User->>CLI: demo / scan / POST /api/scan
    CLI->>Pipe: run(demo, send_notifications)
    Pipe->>DB: archive_expired(today_istanbul_iso)
    Pipe->>Col: Aday linkleri topla (API / Listing / Search / Demo)
    Col-->>Pipe: list[CandidateLink]

    loop Her CandidateLink için
        Pipe->>DB: is_url_seen(url)
        alt URL daha önce işlendiyse
            DB-->>Pipe: True -> skipped_seen++ (Kota harcanmaz)
        else Yeni detay URL'si
            alt structured_opportunity yoksa
                Pipe->>Ext: fetch_as_markdown(url)
                Pipe->>Par: extract(markdown, url) -> ExtractionBatch(events[])
            end
            alt events boşsa
                Pipe->>DB: mark_url_seen(url, "rejected")
            else Etkinlikler bulunduysa
                loop Batch içindeki her Opportunity için
                    Pipe->>Pipe: deadline < today_istanbul kontrolü
                    Pipe->>Dedup: find_duplicate(opp, embedding, active_records)
                    alt Mükerrer ilan ise
                        Pipe->>DB: append_source_urls(existing_id, opp.source_urls)
                    else Gerçekten yeni fırsat ise
                        Pipe->>DB: insert_opportunity(opp, embedding)
                        Pipe->>Out: Supabase upsert + Telegram bildirimi
                    end
                end
                Pipe->>DB: mark_url_seen(url, "valid" / "duplicate" / "expired")
            end
        end
    end
    Pipe-->>CLI: PipelineReport
```

---

## 2. Sistem Mimarisi ve Veri Katmanları

Proje yalnızca Python 3.11+ standart kütüphanesi üzerine kuruludur ve 5 katmanlı modüler bir mimari izler:

```mermaid
flowchart TB
    subgraph L1["1. Keşif Katmanı (Stage 1 - collectors.py)"]
        C1[DevpostCollector<br/>Resmi JSON API]
        C2[KaggleCollector<br/>Resmi REST API]
        C3[RSSCollector<br/>RSS 2.0 / Atom XML]
        C4[ListingPageCollector<br/>Liste Sayfalarından Detay Linki]
        C5[SearchAPICollector<br/>Tavily / Serper.dev]
        C6[DemoSeedCollector<br/>Çevrimdışı Test Verisi]
    end

    subgraph L2["2. Temizleme ve Zeka Katmanı (Stage 2 - extractor.py & llm_parser.py)"]
        E1[WebExtractor + HTMLToMarkdownParser<br/>nav/header/footer/script temizliği]
        P1[GeminiStructuredExtractor<br/>JSON Schema + TSİ Tarih Enjeksiyonu]
        P2[RuleBasedFallbackExtractor<br/>API Anahtarsız Kural Tabanlı Ayrıştırıcı]
    end

    subgraph L3["3. Tekilleştirme ve Depolama Katmanı (Stage 3 - deduplicator.py & storage.py)"]
        D1[Embedder<br/>Gemini text-embedding-004 / Yerel 256-dim Hash]
        D2[HybridDeduplicator<br/>URL + Kardeş Kulvar Koruması + Gri Bölge]
        S1[(SQLiteOpportunityStore<br/>seen_urls + opportunities)]
        S2[(SupabaseSyncClient<br/>PostgreSQL + pgvector)]
    end

    subgraph L4["4. Otomasyon Katmanı (pipeline.py & GitHub Actions)"]
        O1[OpportunityPipeline<br/>Orkestrasyon + Raporlama]
        O2[opportunity_radar.yml<br/>09:00 ve 20:00 TSİ Cron]
    end

    subgraph L5["5. Sunum ve Bildirim Katmanı (server.py, web/, notifier.py, ics_generator.py)"]
        U1[Web Paneli<br/>web/index.html + app.js + styles.css]
        U2[TelegramNotifier<br/>HTML Bildirim Kartı]
        U3[.ics &amp; Google Takvim Üretici]
    end

    L1 --> L2 --> L3 --> L5
    L4 --> L1
    L4 --> L2
    L4 --> L3
    L4 --> L5
```

### Veritabanı Şeması (SQLite & Supabase `pgvector`)

| Tablo | Amacı | Kritik Tasarım Kararı |
| :--- | :--- | :--- |
| **`seen_urls`** | İncelenen tüm detay URL'lerinin SHA-256 hash önbelleği (`valid`, `rejected`, `expired`, `duplicate`, `error`). | Geçersiz blog/haber yazıları da buraya kaydedilir; böylece sonraki taramalarda tekrar indirilip LLM kotası yakılmaz. Sabit liste sayfaları (`Coderspace`, `Teknofest` ana listeleri vb.) ise bu tabloya yazılmadığı için her çalışmada taranabilir. |
| **`opportunities`** | Aktif ve arşivlenmiş tüm CS fırsatları (`title`, `organizer`, `category`, `deadline`, `event_date`, `location_type`, `city`, `tech_tags`, `summary`, `prize_or_benefit`, `primary_url`, `source_urls`, `embedding`, `is_archived`). | Tekil `primary_url UNIQUE` yerine **`UNIQUE(primary_url, title)`** kullanılır; çünkü tek bir üniversite bülteni sayfasından birden fazla farklı etkinlik çıkabilir. |

Supabase tarafında (`supabase/schema.sql`) buna ek olarak `embedding vector(768)` sütunu üzerinde **HNSW** vektör indeksi, `match_opportunities` RPC fonksiyonu ve Next.js/Vercel istemcilerinin anon key ile aktif ilanları okuyabilmesi için **Row Level Security (RLS)** politikası tanımlıdır.

### Yerel HTTP Sunucusu ve API Uç Noktaları (`radar/server.py`)

* **`GET /`** ve statik dosyalar (`styles.css`, `app.js`): `web/` dizininden yol geçişi (path traversal) korumalı olarak servis edilir.
* **`GET /api/opportunities`**: `tracking` (`all`, `urgent`, `saved`, `applied`, `hidden`), `category`, `location`, `tag` ve `q` sorgu parametrelerini destekler; dönen her kayda `days_left` ve `google_calendar_url` alanlarını ekler.
* **`GET /api/stats`**: Aktif fırsat, HTTP doğrulanan link, kaydedilen/başvurulan/gizlenen sayaçları, `seen_urls` önbellek boyutu ve entegrasyon durumlarını döndürür.
* **`PATCH /api/opportunities/{id}/tracking`**: Kişisel takip durumunu (`none`, `saved`, `applied`, `hidden`) ve `user_note` alanını veritabanında günceller.
* **`POST /api/verify-links`**: Kayıtlı tüm aktif URL'leri `LinkValidator.check_many` ile yeniden doğrulayıp `404` olanları arşivler.
* **`GET /api/calendar.ics`** ve **`GET /api/opportunities/{id}/calendar.ics`**: Tekil veya toplu RFC 5545 takvim dosyası indirir.
* **`POST /api/scan`**: İsteğe bağlı `{"demo": true/false}` gövdesiyle arayüzden tarama başlatır ve `PipelineReport` JSON çıktısı verir.

---

### `radar/link_validator.py` — 404 ve Ölü Link Kalkanı
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `is_synthetic_or_reserved_url(url)` | Fonksiyon | `.example.*`, `.test`, `.invalid`, `localhost` ve HTTP dışı şemaları baştan eler. |
| `LinkCheckResult` | Sınıf | Doğrulama sonucunu (`ok`, `status_code`, `final_url`, `link_status`, `reason`) taşır. |
| `LinkValidator.check_url(url)` | Metot | Önce `HEAD`, başarısız/engelli ise `Range: bytes=0-4096` ile `GET` dener; `/404` yönlendirmelerini yakalar; `verified`, `protected` (WAF) veya `dead` sınıflandırır. |
| `LinkValidator.check_many(items, max_workers)` | Metot | `ThreadPoolExecutor` ile toplu link kontrolünü paralel yürütür. |

---

## 3. Kullanılan Algoritmalar ve Matematiksel Mantık

### Algoritma 1: URL Kanonikleştirme ve SHA-256 Önbellekleme (`canonicalize_url`, `url_hash`)
Aynı etkinliğe giden linkler çoğu zaman takip parametreleriyle farklı görünür (`?utm_source=linkedin`, `#apply`, `www.` öneki, sondaki `/` farkı).
1. Şema ve alan adı küçük harfe çevrilir; başındaki `www.` kaldırılır.
2. Parça (`#fragment`) atılır ve ardışık `/` karakterleri teke indirilir.
3. `utm_*`, `fbclid`, `gclid`, `mc_*`, `ref`, `source` önekli sorgu parametreleri temizlenir, kalan parametreler alfabetik sıralanır.
4. Elde edilen kanonik URL'nin **SHA-256** özeti `seen_urls` tablosunda birincil anahtar olarak saklanır.

### Algoritma 2: Gürültü Temizlemeli HTML-to-Markdown ve Detay Link Keşfi
* **`HTMLToMarkdownParser`:** Bir yığın derinliği (`_ignore_depth`) sayacı kullanarak `<script>`, `<style>`, `<nav>`, `<header>`, `<footer>`, `<svg>`, `<noscript>`, `<aside>` ve `<iframe>` bloklarının içindeki tüm metin ve linkleri yok sayar. Başlıkları (`h1`–`h4`), listeleri (`li`) ve bağlantıları (`a`) temiz Markdown formatına dönüştürür; böylece LLM'in karakter limiti (`18.000–20.000` karakter) menü çöpleriyle dolmaz.
* **`ListingPageCollector.is_likely_detail_link`:** Liste sayfalarından yalnızca görsel/CSS/JS uzantısı taşımayan, liste URL'sinin kendisinden farklı ve yol/metin içinde `/hackathon`, `/etkinlik`, `/yarisma`, `/bootcamp`, `/challenge` gibi detay kalıpları barındıran bağlantıları aday olarak toplar.

### Algoritma 3: Çift Modlu Çoklu Etkinlik Çıkarımı (`OpportunityParser`)
* **Canlı AI Modu (`GeminiStructuredExtractor`):** Gemini Flash'a `responseMimeType: "application/json"` ve `EXTRACTION_BATCH_JSON_SCHEMA` verilerek **tek bir nesne yerine `events: list[Opportunity]` dizisi** istenir. Sistem istemine `Europe/Istanbul` saat dilimindeki güncel tarih enjekte edilir.
* **Çevrimdışı / Yedek Mod (`RuleBasedFallbackExtractor`):**
  1. `_RETROSPECTIVE_MARKERS` (*"anılarım"*, *"deneyimimi"*, *"kişisel notlarımı"* vb.) içeren ve *"son başvuru"* ifadesi taşımayan anı/blog yazılarını doğrudan eler.
  2. Sayfada birden fazla `##` başlığı ve son başvuru/kategori alanı varsa her bölümü bağımsız etkinliğe ayırır (`_split_event_sections`).
  3. Etiketli alanları (`Son Başvuru`, `Etkinlik Tarihi`, `Organizatör`, `Kategori`, `Konum`, `Ödül`, `Teknolojiler`, `Özet`) ayıklar ve `parse_iso_date_safe` ile yalnızca geçerli `YYYY-MM-DD` tarihlerini kabul eder.

### Algoritma 4: Yerel Hash Tabanlı N-Gram Vektörleme ve Kosinüs Benzerliği
`GEMINI_API_KEY` girilmediğinde bile vektör tekilleştirmenin çalışabilmesi için `local_hash_embedding` fonksiyonu kullanılır:
1. Metin (`title | organizer | summary`) noktalama işaretlerinden arındırılır ve `_STOPWORDS` filtresinden geçirilir.
2. **256 boyutlu** bir vektör üzerinde her kelime için `MD5("w:" + kelime) mod 256` indeksine **`+2.0`**, her 3 karakterli alt dizi (character 3-gram) için `MD5("g:" + gram) mod 256` indeksine **`+0.6`** ağırlık eklenir.
3. Vektör L2 normuna bölünerek birim vektöre normalize edilir:
   $$\vec{v}_{\text{norm}} = \frac{\vec{v}}{\|\vec{v}\|_2}, \qquad \text{benzerlik}(\vec{a}, \vec{b}) = \frac{\vec{a} \cdot \vec{b}}{\|\vec{a}\|_2 \|\vec{b}\|_2}$$
4. `GEMINI_API_KEY` tanımlıysa `Embedder.encode` bunun yerine Gemini `text-embedding-004` (`embedContent`) modelinden gelen semantik vektörü kullanır.

### Algoritma 5: 3 Bölgeli Hibrit Tekilleştirme ve Kardeş Kulvar Koruması (`HybridDeduplicator`)
Sadece sabit bir `0.88` vektör eşiği kullanmanın yarattığı hataları önlemek için 3 kademeli karar ağacı işletilir:

1. **Aynı Sayfa / Kardeş Kulvar Koruması (`has_sibling_conflict`):**
   - Kategoriler farklıysa (`hackathon` vs `bootcamp_training`) → **birleştirme**.
   - İki ilanın son başvuru tarihleri arasında **3 günden fazla fark** varsa → **birleştirme**.
   - Başlıklarda 11 farklı özel kulvar grubundan (`_EXCLUSIVE_TRACK_GROUPS`: *Yapay Zeka* vs *Siber Güvenlik*, *Gömülü/Rust* vs *Fintech/Web3*, *1. Dönem* vs *2. Dönem*, *Lise* vs *Üniversite* vb.) farklı gruplar eşleşiyorsa → **birleştirme**.
   - İki kayıt aynı kanonik URL'yi paylaşsa bile (ör. aynı üniversite bültenindeki iki farklı duyuru) `has_sibling_conflict` pozitifse veya başlık tokenlarının Jaccard benzerliği `< 0.45` ise → **birleştirme**.
2. **Benzerlik Bölgeleri:**
   - **Yüksek Bölge (`score >= 0.94`):** Otomatik mükerrer kabul edilir; yeni kaynağın URL'si mevcut kaydın `source_urls` listesine eklenir.
   - **Gri Bölge (`0.72 <= score < 0.94`):** `GEMINI_API_KEY` varsa `verify_same_event` LLM doğrulaması çağrılır; yoksa başlıkların Jaccard benzerliği `>= 0.55` ve son başvuru tarihleri aynıysa mükerrer sayılır.
   - **Düşük Bölge (`score < 0.72`):** Yeni bağımsız fırsat olarak eklenir.

### Algoritma 6: RFC 5545 iCalendar Satır Katlama ve Hatırlatıcı Üretimi (`ics_generator.py`)
* Tüm metinlerde `\`, `,`, `;` ve yeni satırlar RFC 5545 kurallarına uygun kaçış karakterleriyle (`_escape_ics_text`) düzenlenir.
* `_fold_ics_line`, UTF-8 bayt uzunluğu 75 okteti aşan satırları çok baytlı Türkçe karakterleri bölmeden alt satıra katlar.
* Her `VEVENT` içine etkinlik/son başvuru tarihinden **24 saat önce (`TRIGGER:-P1D`)** tetiklenen bir `VALARM` uyarısı yerleştirilir.

---

## 4. Modül, Sınıf ve Fonksiyonların Kullanım Amaçları (Tam Sözlük)

### `main.py` — Komut Satırı Arayüzü (CLI)
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `_print_report(report_dict)` | Fonksiyon | `PipelineReport` sözlüğünü okunaklı Türkçe özet tablosu olarak terminale yazdırır. |
| `main(argv=None)` | Fonksiyon | `demo`, `scan`, `serve` ve `export-ics` alt komutlarını ayrıştırır; `Settings` ve `SQLiteOpportunityStore` örneklerini başlatıp ilgili akışı yürütür. |

### `radar/config.py` — Yapılandırma, `.env` ve TSİ Zaman Yönetimi
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `_load_istanbul_tz()` | Fonksiyon | `ZoneInfo("Europe/Istanbul")` yükler; Windows'ta `tzdata` paketi yoksa sabit `UTC+3` `timezone` nesnesine güvenli düşüş yapar. |
| `now_istanbul()` | Fonksiyon | `Europe/Istanbul` saat dilimindeki güncel `datetime` nesnesini döndürür. |
| `today_istanbul()` | Fonksiyon | `Europe/Istanbul` saat dilimindeki bugünün `date` nesnesini döndürür. |
| `today_istanbul_iso()` | Fonksiyon | Bugünün tarihini `YYYY-MM-DD` biçiminde döndürür. |
| `load_dotenv_file(path=".env")` | Fonksiyon | Harici paket gerektirmeden `.env` dosyasındaki `KEY=VALUE` satırlarını `os.environ` içine (mevcutları ezmeden) yükler. |
| `Settings` | Sınıf | Tüm API anahtarlarını, model adını, `DB_PATH`'i, `DEFAULT_SEED_LISTING_SOURCES` listesini ve `DEFAULT_SEARCH_QUERIES` sorgularını tutar. |
| `Settings.from_env(env_path)` | Sınıf Metodu | `.env` dosyasını okuyup ortam değişkenlerinden `Settings` nesnesi oluşturur. |
| `Settings.integration_status()` | Metot | Gemini, Tavily, Serper, Jina, Kaggle, Supabase ve Telegram entegrasyonlarının aktiflik bayraklarını döndürür. |

### `radar/models.py` — Veri Modelleri ve Doğrulama
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `canonicalize_url(url)` | Fonksiyon | URL'yi normalize eder (`www.` ve takip parametrelerini siler, sorgu parametrelerini sıralar, fragment'i atar). |
| `url_hash(url)` | Fonksiyon | Kanonikleştirilmiş URL için deterministik SHA-256 hex özeti üretir. |
| `parse_iso_date_safe(value)` | Fonksiyon | Yalnızca gerçek ve tam `YYYY-MM-DD` tarihlerini kabul eder; `2027-05-XX`, `Belirsiz` gibi hatalı değerlerde `None` döndürür. |
| `normalize_category(value)` | Fonksiyon | Türkçe/İngilizce kategori varyantlarını (`datathon`, `ctf`, `kamp`, `staj` vb.) 5 standart kategoriden birine eşler. |
| `normalize_location(value)` | Fonksiyon | Konum ifadelerini (`uzaktan`, `çevrimiçi`, `yüz yüze`, `hibrit` vb.) `online`, `onsite` veya `hybrid` değerine eşler. |
| `Opportunity` | Sınıf | Doğrulanmış fırsat kaydını temsil eder; `__post_init__` içinde `primary_url` ve `source_urls` listesini kanonikleştirip tekilleştirir. |
| `Opportunity.validate_and_normalize(raw, fallback_url)` | Sınıf Metodu | LLM veya API'den gelen ham sözlüğü doğrular, eksik/kısa kayıtları eler ve normalize edilmiş `Opportunity` döndürür. |
| `Opportunity.to_dict()` | Metot | Veritabanı ve JSON çıktıları için sözlük gösterimi üretir. |
| `CandidateLink` | Sınıf | Stage 1 toplayıcılarının bulduğu aday bağlantıyı (`url`, `source_name`, `discovery_type`, isteğe bağlı `prefetched_markdown` ve `structured_opportunity`) taşır. |
| `ExtractionBatch` | Sınıf | Stage 2 ayrıştırıcısının tek bir sayfadan çıkardığı `events: list[Opportunity]` listesini kapsar. |

### `radar/extractor.py` — HTML Temizleme ve Sayfa Çekme
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `HTMLToMarkdownParser` | Sınıf | Python `HTMLParser` alt sınıfı; gürültü etiketlerini (`nav`, `footer`, `script` vb.) atlayıp başlık, liste ve bağlantıları Markdown'a çevirir. |
| `HTMLToMarkdownParser.handle_starttag` / `handle_endtag` / `handle_data` | Metotlar | `_ignore_depth` durum makinesini yönetir, bağlantıları `links` listesinde toplar ve HTML varlıklarını çözer. |
| `HTMLToMarkdownParser.get_markdown()` | Metot | Fazla boşlukları ve ardışık boş satırları temizleyip son Markdown metnini döndürür. |
| `html_to_markdown(raw_html, base_url)` | Fonksiyon | Tek çağrıda ham HTML'i temiz Markdown'a çevirir. |
| `extract_links(raw_html, base_url)` | Fonksiyon | Ana içerik alanındaki tekil `(absolute_url, anchor_text)` bağlantı çiftlerini çıkarır. |
| `WebExtractor` | Sınıf | Jina Reader API (`r.jina.ai`) veya doğrudan HTTP isteği ile sayfaları indirir. |
| `WebExtractor.fetch_raw_html(url)` | Metot | Tarayıcı `User-Agent` başlıklarıyla ham HTML indirir. |
| `WebExtractor.fetch_via_jina(url)` | Metot | JS/SPA ağırlıklı sayfaları Jina Reader üzerinden Markdown olarak çeker. |
| `WebExtractor.fetch_as_markdown(url, use_jina, max_chars)` | Metot | Önce Jina (ayarlıysa), aksi halde doğrudan HTML + `html_to_markdown` ile temiz Markdown üretir ve `max_chars` sınırında keser. |

### `radar/collectors.py` — Stage 1 Keşif Toplayıcıları
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `_http_get_json` / `_http_post_json` | Fonksiyonlar | Standart `urllib.request` ile JSON GET/POST istekleri yapar. |
| `DevpostCollector.collect(limit)` | Metot | Devpost'un resmi JSON API'sinden (`status[]=upcoming&status[]=open`) doğrudan yapılandırılmış `CandidateLink` listesi üretir. |
| `KaggleCollector.collect(limit)` | Metot | `KAGGLE_USERNAME` / `KAGGLE_KEY` ile HTTP Basic Auth kullanarak aktif Kaggle yarışmalarını çeker. |
| `RSSCollector.collect(limit_per_feed)` | Metot | RSS 2.0 (`<item>`) ve Atom (`<entry>`) XML beslemelerini ayrıştırıp aday linkler çıkarır. |
| `ListingPageCollector.is_likely_detail_link` | Statik Metot | Bir bağlantının gerçek bir etkinlik detay sayfası olup olmadığını uzantı ve yol anahtar kelimelerine göre filtreler. |
| `ListingPageCollector.collect(max_links_per_source)` | Metot | Sabit liste sayfalarından (Coderspace, Youthall, Patika.dev, Teknofest vb.) yalnızca detay linklerini toplar. |
| `SearchAPICollector.collect(queries, max_results_per_query)` | Metot | Tavily veya Serper.dev arama API'leri üzerinden son 7 günün açık web sonuçlarını getirir. |
| `DemoSeedCollector.collect()` | Metot | Bugünün TSİ tarihine göre dinamik üretilmiş 10 senaryoluk çevrimdışı test/demo veri seti oluşturur. |
| `gather_live_candidates(settings, extractor)` | Fonksiyon | Tüm aktif canlı Stage 1 toplayıcılarını sırayla çalıştırıp tek bir aday listesinde birleştirir. |

### `radar/llm_parser.py` — Stage 2 Yapılandırılmış Veri Çıkarımı
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `GeminiStructuredExtractor._generate_json` | Metot | Gemini REST API'ye `responseSchema` kısıtlı JSON üretim isteği gönderir. |
| `GeminiStructuredExtractor.extract(markdown, source_url)` | Metot | Sayfadaki tüm güncel CS etkinliklerini `ExtractionBatch` içinde yapılandırılmış JSON olarak çıkarır. |
| `GeminiStructuredExtractor.verify_same_event(event_a, event_b)` | Metot | Gri bölgedeki iki adayın gerçekte aynı etkinlik olup olmadığını LLM ile doğrular. |
| `RuleBasedFallbackExtractor.extract` | Metot | Gemini anahtarı yokken Markdown metninden etkinlikleri ayıklar; anı/blog yazılarını reddeder. |
| `RuleBasedFallbackExtractor._split_event_sections` | Statik Metot | Çoklu `##` başlığı taşıyan sayfalarda her etkinlik bloğunu ayrı ayrı böler. |
| `RuleBasedFallbackExtractor._extract_field` | Statik Metot | Etiketli Markdown satırlarından (`Son Başvuru:`, `Organizatör:` vb.) değer okur. |
| `RuleBasedFallbackExtractor._parse_section` | Metot | Bir bölümün CS alanıyla ilgili olup olmadığını kontrol eder, alanları çıkarır ve `Opportunity` oluşturur. |
| `OpportunityParser` | Sınıf | `GEMINI_API_KEY` varsa Gemini'yi, sonuç gelmezse veya anahtar yoksa `RuleBasedFallbackExtractor`'ı devreye sokan birleşik arayüz. |

### `radar/deduplicator.py` — Stage 3 Vektörleme ve Hibrit Tekilleştirme
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `_tokenize(text)` | Fonksiyon | Metni küçük harfe çevirip noktalama ve durak sözcüklerinden arındırır. |
| `local_hash_embedding(text, dims=256)` | Fonksiyon | Kelime + 3-gram MD5 hash projeksiyonu ile 256 boyutlu normalize vektör üretir. |
| `cosine_similarity(vec_a, vec_b)` | Fonksiyon | İki vektör arasındaki kosinüs benzerliğini ($[-1, 1]$) hesaplar. |
| `Embedder.encode(opportunity)` / `_encode_gemini` | Metotlar | Gemini `text-embedding-004` veya yerel hash gömme vektörü üretir. |
| `_matched_track_groups(title)` | Fonksiyon | Başlık içinde geçen özel kulvar gruplarını (`_EXCLUSIVE_TRACK_GROUPS`) tespit eder. |
| `has_sibling_conflict(a, b)` | Fonksiyon | Farklı kategori, `> 3` gün son başvuru farkı veya farklı kulvar grubu tespit ettiğinde birleştirmeyi engeller. |
| `HybridDeduplicator.find_duplicate` | Metot | Kanonik URL çakışması (Jaccard korumalı) + vektör benzerliği + gri bölge doğrulaması ile mükerrer kaydı bulur. |

### `radar/storage.py` — Kalıcı SQLite & Supabase Depolama
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `SQLiteOpportunityStore._connect` | Metot | Bağlam yöneticisi olarak SQLite bağlantısı açar, işlem sonrası commit/rollback yapıp dosya tanıtıcısını kapatır (`WinError 32` önlemi). |
| `SQLiteOpportunityStore._init_schema` | Metot | `seen_urls` ve `opportunities` tablolarını ile indeksleri oluşturur. |
| `SQLiteOpportunityStore.is_url_seen(url)` | Metot | URL hash'inin `seen_urls` tablosunda olup olmadığını sorgular. |
| `SQLiteOpportunityStore.mark_url_seen(url, source_name, status)` | Metot | İncelenen URL'yi durumuyla (`valid`, `rejected`, `expired`, `duplicate`, `error`) kaydeder/günceller. |
| `SQLiteOpportunityStore.insert_opportunity(opp, embedding)` | Metot | Yeni fırsatı ve embedding vektörünü veritabanına ekler. |
| `SQLiteOpportunityStore.append_source_urls(opp_id, new_urls)` | Metot | Mükerrer bulunan ilanın alternatif kaynak linkini mevcut kaydın `source_urls_json` listesine ekler. |
| `SQLiteOpportunityStore.archive_expired(today_iso)` | Metot | Son başvurusu `today_iso` tarihinden küçük kalan kayıtları `is_archived = 1` olarak arşivler. |
| `SQLiteOpportunityStore.list_active_opportunities(...)` | Metot | Kategori, konum, etiket ve arama metnine göre aktif kayıtları en yakın son başvuru tarihine göre sıralı döndürür. |
| `SQLiteOpportunityStore.get_opportunity_by_id(opp_id)` | Metot | Tekil fırsat kaydını ID ile getirir. |
| `SQLiteOpportunityStore.get_stats()` | Metot | Panel üst kartları için özet istatistikleri hesaplar. |
| `SupabaseSyncClient` (`enabled`, `_post`, `upsert_seen_url`, `upsert_opportunity`) | Sınıf | Supabase REST API üzerinden `seen_urls` ve `opportunities` tablolarını bulutla senkronize eder. |

### `radar/ics_generator.py` — Takvim Dışa Aktarımı
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `_escape_ics_text(value)` | Fonksiyon | RFC 5545 özel karakterlerini (`\`, `,`, `;`, `\n`) kaçış dizilerine çevirir. |
| `_fold_ics_line(line)` | Fonksiyon | 75 baytı aşan iCalendar satırlarını UTF-8 karakter sınırlarını bozmadan katlar. |
| `_pick_target_date(opp)` | Fonksiyon | Öncelikli olarak `deadline`, yoksa `event_date` tarihini `date` nesnesine çevirir. |
| `generate_ics_for_opportunities(opportunities)` | Fonksiyon | 24 saat önceden `VALARM` uyarılı tam `VCALENDAR` / `VEVENT` çıktısı üretir. |
| `build_google_calendar_url(opp)` | Fonksiyon | Tarayıcıda tek tıkla etkinlik eklemek için Google Calendar şablon bağlantısı oluşturur. |

### `radar/notifier.py` — Telegram Bildirim Servisi
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `TelegramNotifier.enabled` | Özellik | `TELEGRAM_BOT_TOKEN` ve `TELEGRAM_CHAT_ID` tanımlıysa `True` döner. |
| `TelegramNotifier.format_message(opp)` | Statik Metot | Başlık, kurum, son başvuru, konum, ödül, etiketler ve link içeren HTML kaçışlı Telegram mesajı hazırlar. |
| `TelegramNotifier.send(opp)` | Metot | Telegram Bot `sendMessage` uç noktasına POST isteği gönderir. |

### `radar/pipeline.py` — Ana İş Akışı Orkestratörü
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `PipelineReport` | Sınıf | Tarama sırasında toplanan tüm sayaçları (`discovered`, `skipped_seen`, `extracted`, `rejected_pages`, `expired_filtered`, `duplicates_merged`, `inserted`, `archived_existing`, `notifications_sent`) tutar. |
| `OpportunityPipeline._record_seen` | Metot | URL durumunu hem yerel SQLite'a hem de aktifse Supabase'e işler. |
| `OpportunityPipeline._process_candidate` | Metot | Tek bir `CandidateLink` için önbellek kontrolü, içerik çekme/ayrıştırma, tarih doğrulama, hibrit tekilleştirme, kayıt ve bildirim adımlarını işletir. |
| `OpportunityPipeline.run(...)` | Metot | Önce süresi geçmiş kayıtları arşivler, ardından Demo veya Canlı toplayıcıları çalıştırır ve tüm adayları işleyip `PipelineReport` döndürür. |

### `radar/server.py` & `web/app.js` — Web Sunucusu ve Ön Yüz
| Sembol | Tür | Kullanım Amacı |
| :--- | :--- | :--- |
| `enrich_opportunity(item)` | Fonksiyon | Kayda TSİ bazlı `days_left` ve `google_calendar_url` alanlarını ekler. |
| `RadarRequestHandler` | Sınıf | `/api/opportunities`, `/api/stats`, `/api/calendar.ics`, `/api/opportunities/{id}/calendar.ics`, `POST /api/scan` rotalarını ve `web/` dosyalarını sunar. |
| `create_server(...)` | Fonksiyon | Ayarları ve veritabanını işleyici sınıfına bağlayıp `ThreadingHTTPServer` örneği döndürür. |
| `web/app.js` (`renderCards`, `renderTagChips`, `renderDeadlinePill`, `loadStats`, `loadOpportunities`, `triggerScan`) | İstemci JS | Filtrelenebilir kart arayüzünü dinamik oluşturur, kalan gün aciliyet rozetlerini boyar ve arayüzden canlı/demo tarama tetikler. |
