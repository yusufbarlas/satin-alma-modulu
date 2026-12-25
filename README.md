# Satın Alma Modülü

[![CI](https://github.com/yusufbarlas/satin-alma-modulu/actions/workflows/ci.yml/badge.svg)](https://github.com/yusufbarlas/satin-alma-modulu/actions/workflows/ci.yml)

ERP mantığında satın alma süreci: **talep → teklif → sipariş → mal kabul → fatura → ödeme**,
kalbinde faturanın **üçlü eşleştirmesi** (three-way match). SAP MM'deki satın alma
ve fatura doğrulama (MM-IV) mantığını örnek alan, Python ile yazılmış katmanlı bir
terminal uygulaması.

> **Durum:** Geliştirme devam ediyor. v2a (profesyonelleştirme) tamamlandı: paket yapısı, tip
> kontrolü (mypy strict), lint ve biçim (ruff), loglama ve olay kaydı, 107 otomatik test (kapsam %92)
> ve her push'ta çalışan CI. İş kuralları v1b ile aynı. Sıradaki sürüm v2b (bkz. Yol haritası).

## Ne yapar?

**Talep ve teklif (v1b)**
- Satın alma talebi açar; talep onaylanır ya da gerekçeyle reddedilir. Onaysız talepten
  sipariş ya da teklif açılamaz.
- Aynı talep için birden çok tedarikçiden teklif kaydeder, uygun olmayanı gerekçeyle reddeder.
- Tekliften tek adımda sipariş açar; malzeme adı, birim ve kategori talepten kopyalanır.
- Talep kalemi bölünebilir: siparişteki miktar talep miktarını aşamaz, aynı talep kalemi
  iki aktif siparişe bağlanamaz.

**Sipariş, mal kabul ve fatura (v1a)**
- Tedarikçi ekler, sipariş açar ve onaylar.
- Mal kabulde gelen miktarı üç kovaya ayırır: **kabul**, **karantina**, **kapıda red**
  (fazla teslimat toleransı ve aşırı sınıra göre).
- Faturayı sipariş ve mal kabulle karşılaştırır:
  - Miktar: faturalanan miktar kabul edilen miktarı aşamaz.
  - Fiyat: fatura net fiyatı, sipariş net fiyatının alt ve üst toleransı içinde olmalı.
  - Sonuç **ONAYLANDI** ya da nedeniyle birlikte **BLOKE** (ör. `FIYAT_YUKSEK`).
- Mal gelmeden gelen fatura **ESLESME_BEKLIYOR** durumunda bekler; mal kabul
  kaydedilince kendiliğinden eşleşir.
- BLOKE faturayı gerekçeyle **serbest bırakır** ya da **reddeder**; bloke nedeni
  kalem kalem gösterilir (beklenen, gelen, izin verilen fark).
- Karantinadaki fazla mal için **iade kararı** kaydeder (kısmi olabilir).
- Tolerans malzeme kategorisine göredir (SARF / STRATEJIK); sipariş açılırken kaleme kopyalanır.

**Ödeme (v1b)**
- Sadece ONAYLANDI ya da SERBEST durumdaki aktif faturalar ödenir.
- Kısmi ödeme yapılabilir; tek ödeme aynı tedarikçinin birden çok faturasını kapatabilir.
  Kalan borç aşılamaz.
- Ödeme bekleyen faturalar kalan borçlarıyla listelenir.

**Her yerde**
- Belgeler silinmez, gerekçeyle **iptal edilir**; zincir tersten çözülür
  (ödeme → fatura → mal kabul → sipariş → teklif → talep).
- Bekleyen işleri listeler: eşleşme bekleyen, bloke ve ödeme bekleyen faturalar, karantinadaki mal.
- Tutarlar `float` değil `Decimal` ile hesaplanır; Türkçe biçim (`1.250,50`).
- Bütün veri ve belge numaraları tek bir JSON dosyasında saklanır; program kapanıp açılınca
  geri gelir. Eski sürümün dosyası açılışta yeni biçime dönüştürülür.
- Güvenli yazma: dosya önce geçici dosyaya yazılır, sonra tek hamlede yer değiştirilir;
  yazma bozulursa eski dosya sağlam kalır, bellek de son sağlam hâle döner.
- Menüde numara sorulan her ekranda boş Enter ile vazgeçilir; hata satırları `Hata:` ile başlar.
- Durumlar ve kod listeleri `enum` ile tutulur, ekranda Türkçe etiketleriyle görünür; veri dosyası metin olarak kalır.
- **Denetim izi:** her belge oluşturma, durum değişikliği ve iptal, zaman damgasıyla `olaylar.jsonl`
  dosyasına satır satır yazılır (JSON Lines). Teknik log ayrı dosyadadır (`satin_alma.log`).

## Akış

```mermaid
flowchart LR
    TLP["Talep<br/>TASLAK → ONAYLANDI / REDDEDILDI"] --> TKL["Teklif<br/>ACIK / REDDEDILDI"]
    TLP -. teklifsiz de olur .-> SAS
    TKL --> SAS["Sipariş<br/>TASLAK → ONAYLANDI"]
    SAS --> MKB["Mal kabul<br/>kabul · karantina · kapıda red"]
    SAS --> FTR
    MKB --> FTR["Fatura · üçlü eşleştirme<br/>ONAYLANDI / BLOKE / ESLESME_BEKLIYOR"]
    FTR -- "BLOKE" --> KRR{"Serbest bırak / reddet"}
    KRR -- "SERBEST" --> ODM
    FTR -- "ONAYLANDI" --> ODM["Ödeme<br/>kısmi olabilir"]
```

İptal zinciri tersten yürür: ödemesi olan fatura, faturası olan mal kabul, mal kabulü
olan sipariş, siparişe dönüşmüş teklif ve teklifi ya da siparişi olan talep iptal edilemez;
önce zincirin sonundaki belge iptal edilir.

## Sınıf diyagramı

```mermaid
classDiagram
    class Tedarikci {
        tedarikci_kodu
        tedarikci_adi
    }
    class Talep {
        talep_no
        talep_eden
        durum
        durum_degistir()
    }
    class TalepKalemi {
        kalem_no
        malzeme_adi
        miktar
        tahmini_birim_fiyat
    }
    class Teklif {
        teklif_no
        tedarikci_kodu
        durum
        genel_toplam()
    }
    class TeklifKalemi {
        kalem_no
        birim_fiyat
        talep_no
        talep_kalem_no
        tutar()
    }
    class Siparis {
        siparis_no
        tedarikci_kodu
        durum
        genel_toplam()
    }
    class SiparisKalemi {
        kalem_no
        miktar
        birim_fiyat
        tolerans
        talep_no
        teklif_no
        tutar()
    }
    class MalKabul {
        mal_kabul_no
        siparis_no
    }
    class MalKabulKalemi {
        siparis_kalem_no
        kabul_edilen_miktar
        karantinalar
        kapida_redler
    }
    class Fatura {
        fatura_no
        tedarikci_fatura_no
        siparis_no
        durum
        bloke_neden_kodlari
    }
    class FaturaKalemi {
        siparis_kalem_no
        miktar
        birim_fiyat
        mal_kabul_dagitimi
        tutar()
    }
    class Odeme {
        odeme_no
        tedarikci_kodu
        odeme_yontemi
        toplam()
    }
    class OdemeKalemi {
        fatura_no
        tutar
    }
    class EslestirmeKurali {
        <<abstract>>
        kontrol_et()
    }
    class SatinAlmaServisi {
        talep_ac()
        teklif_kaydet()
        siparis_ac()
        mal_kabul_kaydet()
        fatura_kaydet()
        odeme_kaydet()
    }

    Talep *-- TalepKalemi
    Teklif *-- TeklifKalemi
    Siparis *-- SiparisKalemi
    MalKabul *-- MalKabulKalemi
    Fatura *-- FaturaKalemi
    Odeme *-- OdemeKalemi
    TeklifKalemi ..> TalepKalemi : talep bağı
    SiparisKalemi ..> TalepKalemi : talep bağı
    SiparisKalemi ..> TeklifKalemi : teklif bağı
    MalKabul --> Siparis
    Fatura --> Siparis
    FaturaKalemi ..> MalKabul : mal kabul dağıtımı
    OdemeKalemi --> Fatura
    Teklif --> Tedarikci
    Siparis --> Tedarikci
    Odeme --> Tedarikci
    EslestirmeKurali <|-- MiktarKurali
    EslestirmeKurali <|-- FiyatKurali
    SatinAlmaServisi ..> EslestirmeKurali : faturayı eşleştirir
```

Belgeler arası bağ numarayla kurulur (ör. sipariş kalemindeki `talep_no` + `talep_kalem_no`);
belgeler birbirinin nesnesini tutmaz. İş kuralları `SatinAlmaServisi`'ndedir, menü kural kontrol etmez.

## Kurulum

Python 3.11 veya üstü gerekir. Programın kendisi dış kütüphane kullanmaz; geliştirme araçları
(pytest, pytest-cov, mypy, ruff) `dev` grubuyla kurulur.

```bash
git clone https://github.com/yusufbarlas/satin-alma-modulu.git
cd satin-alma-modulu
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -e ".[dev]"
```

`-e` düzenlenebilir kurulumdur: kod kopyalanmaz, `src/` klasörüne bakılır; kodda yapılan değişiklik
yeniden kurulum gerektirmez.

## Çalıştırma

```bash
python -m satin_alma   # terminal menüsü
satin-alma             # aynı menü, kurulumla gelen komut
```

Menü gerçek veriyi `veri.json`'a yazar (Git'e girmez). Ayarlar ortam değişkeniyle değiştirilebilir:

| Değişken | Varsayılan | Ne |
|---|---|---|
| `SATIN_ALMA_VERI` | `veri.json` | Veri dosyasının yolu; olay kaydı (`olaylar.jsonl`) aynı klasöre yazılır |
| `SATIN_ALMA_LOG` | `satin_alma.log` | Teknik log dosyası |
| `SATIN_ALMA_LOG_SEVIYESI` | `INFO` | Log eşiği (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

```powershell
$env:SATIN_ALMA_VERI = "deneme.json"   # PowerShell: sadece bu terminal oturumu için
python -m satin_alma
```

## Test ve kalite

```bash
pytest -v              # bütün testler
pytest --cov           # testler + kod kapsamı (eksik satırlarıyla)
ruff check .           # lint (karmaşıklık sınırı dahil: max-complexity 10)
ruff format --check .  # biçim kontrolü
mypy                   # tip kontrolü (strict)
```

Testler her seferinde pytest'in açtığı geçici bir klasörde çalışır; gerçek veriye dokunmaz.
Aynı kontroller her push'ta ve her PR'da GitHub Actions'ta Python 3.11 ve 3.15 ile otomatik
çalışır (`.github/workflows/ci.yml`).

| Dosya | Ne dener | Sayı |
|---|---|---|
| `test_eslestirme.py` | Üçlü eşleştirme: onay, bloke, serbest bırakma, ret, fiyat toleransı sınırları, bloke nedeni ayrıntısı | 18 |
| `test_mal_kabul.py` | Fazla teslimat kovaları, karantina, kapıda red, yuvarlama | 10 |
| `test_iptaller.py` | İptal zinciri: tersten iptal, bağlı belgesi olan belgenin iptal edilememesi | 10 |
| `test_dogrulama.py` | Giriş doğrulama: hata kodları, mükerrer kayıt, Decimal zorunluluğu, mesaj biçimi | 21 |
| `test_talep_teklif_siparis.py` | Talep onayı, belge bağları, talepten ve tekliften sipariş, uçtan uca akış | 14 |
| `test_odeme.py` | Tam ve kısmi ödeme, kalan borç, ödenebilir fatura kuralları | 6 |
| `test_listeler.py` | Bekleyen faturalar, karantinadaki mal | 2 |
| `test_depolama.py` | Kaydet / yükle, veri sürümü dönüşümü, güvenli yazma, kayıt hatasında geri yükleme, bozuk dosya | 12 |
| `test_olaylar.py` | Denetim izi: olay kaydına yazılanlar | 2 |
| `test_mimari.py` | Büyüme bekçisi: bir sınıf 20 açık metodu, bir dosya 800 satırı geçerse kırmızı olur | 2 |
| `test_ana.py` | Menü: klavye girişi taklit edilir, ekran çıktısı ve kaydedilen veri kontrol edilir | 12 |

Ortak test verisi ve yardımcılar `tests/conftest.py`'de (pytest fixture'ları). Toplam 107 test.

## Elle test (menü)

Menü boş veri dosyasından başlanarak iki oturumda denendi; ikinci oturumda
program kapatılıp açıldı. Her kaydın başında senaryo tablosu, altında ekran çıktısının tamamı var.

| Kayıt | Menü | Kapsam |
|---|---|---|
| `docs/v1b-elle-test-kaydi.md` | 26 seçenekli v1b menüsü | M1-M14: talep, iki teklif ve red, tekliften sipariş, mal kabul, fatura, kısmi ve kalan ödeme, hatalı girişler, boş Enter ile vazgeçme, kapat-aç, iptal zinciri |
| `docs/v1a-elle-test-kaydi.md` | v1a menüsü (eski numaralar) | M1-M14: sipariş, mal kabul ve karantina, bloke fatura ve serbest bırakma, malden önce gelen fatura, mükerrer fatura, iptal zinciri |

## Proje yapısı

```text
satin-alma-modulu/
├── pyproject.toml              # paket bilgisi, bağımlılıklar, araç ayarları (ruff, mypy, pytest, coverage)
├── src/satin_alma/
│   ├── __main__.py             # python -m satin_alma: logu ayarlar, menüyü açar
│   ├── ayarlar.py              # sabitler, enum'lar, toleranslar, ortam değişkenleri
│   ├── hatalar.py              # hata sınıfları; her hata bir kod taşır
│   ├── para.py                 # Türkçe tutar çevirme, yuvarlama, iskontolu net fiyat
│   ├── modeller.py             # belgeler ve kalemleri, durum geçişleri
│   ├── eslestirme.py           # eşleştirme kuralları ve fazla teslimatın üç kova hesabı
│   ├── depolama.py             # JSON'a güvenli kaydetme, yükleme, veri sürümü dönüşümü
│   ├── olaylar.py              # denetim izi: durum değişikliklerini bulur, olaylar.jsonl'a yazar
│   ├── servis.py               # tek giriş kapısı (cephe): SatinAlmaServisi işi ilgili servise yönlendirir
│   ├── servisler/              # iş kuralları, konu konu
│   │   ├── ortak_veri.py           # bellekteki belgeler, kaydetme, numara verme, saat
│   │   ├── ortak_kurallar.py       # birden çok konunun kullandığı kontroller
│   │   ├── kalem_kurallari.py      # talep, teklif ve siparişin ortak kalem kontrolleri
│   │   ├── tedarikci_servisi.py    # tedarikçi kartı
│   │   ├── malzeme_servisi.py      # malzeme kartı
│   │   ├── talep_servisi.py        # talep, onay, red
│   │   ├── teklif_servisi.py       # teklif
│   │   ├── siparis_servisi.py      # sipariş
│   │   ├── eslestirme_servisi.py   # faturayı sipariş ve mal kabulle eşleştirir
│   │   ├── mal_kabul_servisi.py    # mal kabul, karantina
│   │   ├── fatura_servisi.py       # fatura, kararları, borç takibi
│   │   └── odeme_servisi.py        # ödeme
│   └── ana.py                  # terminal menüsü (kullanıcıyla konuşan tek dosya)
├── tests/                      # conftest.py + konu konu 10 test dosyası
├── docs/                       # menüden elle test kayıtları
└── .github/                    # CI workflow'u ve PR şablonu
```

Bağımlılık yönü tek: üstteki katman alttakini kullanır, tersi olmaz (`ana` → `servis` → `servisler` → `eslestirme`,
`depolama`, `olaylar` → `modeller` → `para`, `hatalar`, `ayarlar`).

## Gerçek ERP'den farklar

Bu modül SAP MM'nin satın alma ve fatura doğrulama (üçlü eşleştirme) mantığını modeller. Aşağıdaki
farklar bilinçli seçimdir; her birinin gerekçesi ve hangi sürümde değişebileceği yazılıdır.

| # | Bu projede | Gerçek ERP'de | Neden farklı | Sürümlere göre |
|---|---|---|---|---|
| S1 | Fatura net fiyatı siparişin alt sınırının altına düşerse fatura BLOKE olur | S/4HANA standardında alt sınırın altındaki fiyat sadece mesaj verir, faturayı bloke etmez | SAP'ta sipariş fiyatı fiyat anlaşmasından gelir; düşük fatura fiyatı orada çoğu zaman lehimize bir indirimdir. Burada sipariş fiyatı elle girilir ve malzeme / birim kontrolü yoktur; düşük fiyat yanlış ürün, birim karışıklığı (koli ↔ adet) ya da atlanmış kalemin tek belirtisidir. Uyarı ekranda kaybolur, BLOKE listede kalır | v2: malzeme kontrolü, birim dönüşümü ve fiyat anlaşması gelince yeniden değerlendirilir. v3: bildirim kanalı gelince uyarıya dönebilir |
| S2 | Siparişin açık / kapalı durumu ve kalan miktarı saklanmaz, aktif belgelerden hesaplanır | SAP Business One sipariş durumunu belgeye yazar (tüm mal gelince Closed) | Saklanan durum her iptalde, kısmi teslimatta ve karantinadan kabulde güncellenmezse yanlış kalır; bu ölçekte hesaplama maliyeti ihmal edilebilir | Her sürümde aynı. v3'te sorgular yavaşlarsa veritabanı görünümü kullanılır |
| S3 | Fatura siparişe bağlıdır; hangi teslimatı kapattığı fatura kaleminde ayrıca kaydedilir (mal kabul dağıtımı) | SAP Business One'da fatura siparişe ya da mal kabule bağlanabilir; S/4HANA'da mal kabul bazlı fatura doğrulama bir seçenektir | Eşleştirme kararı aktif belgelerin toplamlarıyla verilir; iptaller ve bir faturanın birden çok teslimatı kapsaması kararı bozmaz. İzlenebilirlik ayrı bir kayıtla sağlanır | v1: sistem doldurur. v2: kullanıcı dağıtımı seçer. v3: raporlarda kullanılır |
| S4 | Fiyat toleransı malzeme kategorisine göredir (SARF / STRATEJIK); küçük farklara hiç bakılmaz | S/4HANA'da tolerans limitleri şirket kodu düzeyinde tolerans anahtarlarıyla tanımlanır | Ucuz sarf malzemesiyle pahalı stratejik malzemeye aynı yüzde uygulanınca gereksiz blokeler oluşur. Küçük fark eşiği SAP'ın "küçük farklar" anahtarının karşılığıdır | v2'de tedarikçi bazında tolerans eklenir; kategoriyle çatışma kuralı o zaman belirlenir |
| S5 | Mal kabul belgesinde tedarikçi kodu tutulmaz, siparişten okunur | SAP Business One ve S/4HANA'da her belgede tedarikçi bulunur | Rapor yokken kopya bir şey kazandırmaz; bir belgede tedarikçi hiç değişmediği için kopya ileride güvenle eklenebilir | v3'te veritabanı ve raporlarla eklenir |
| S6 | Fazla teslimatta iki eşik (tolerans + aşırı sınır), üç kova (kabul / karantina / kapıda red) | S/4HANA: sipariş kaleminde tek fazla teslimat toleransı ve "sınırsız" işareti | Ara bölgedeki fazlalık için kararı insana bırakır; tır kapıdayken iade ile sonradan karar ayrılır | v2'de karantinadan KABUL eklenir |
| S7 | Fiyat toleransı sipariş açılırken kaleme kopyalanır | S/4HANA: tolerans şirket kodu ayarında, fatura girilirken o anki ayardan okunur | Belge o günün fotoğrafıdır: ayar değişince eski sipariş etkilenmez | Her sürümde aynı |
| S8 | Fatura REDDEDILDI durumuna geçer | SAP'ta red durumu yok; fatura kaydı iptal edilir ya da alacak dekontu kesilir | Muhasebe kaydı yok; red kararı gerekçesiyle kayıtta kalır | e-Fatura ile yeniden bakılır |
| S9 | Mal gelmeden gelen fatura ESLESME_BEKLIYOR olur, mal gelince kendiliğinden eşleşir | S/4HANA: miktar farkı faturanın tamamını bloke eder, ayrı adımla serbest bırakılır | Sistem hatırlar, kullanıcı değil; beklemek hata değildir | Her sürümde aynı |

"Bir kalemde sapma varsa bütün fatura bloke olur" kuralı fark değildir; S/4HANA standardıyla aynıdır.

## Yol haritası

> Proje geliştirilmeye devam ediyor. Tamamlanan son sürüm **v2a**; sırada **v2b**.

| Sürüm | Kapsam | Durum |
|---|---|---|
| v1a | Sipariş, mal kabul, fatura, üçlü eşleştirme, iptaller, bloke faturayı serbest bırakma / reddetme; 52 test | ✅ Tamamlandı |
| v1a.1 | Hata düzeltmeleri: aynı kalem bir belgede iki satır girilemez, mükerrer fatura kontrolü boşluk ve harf farkını yok sayar, birim küçük harfle saklanır; 56 test | ✅ Tamamlandı |
| v1b | Satın alma talebi ve onayı, teklif ve tekliften sipariş, ödeme (kısmi, çok faturalı), hata kodları, veri sürümü dönüşümü, güvenli yazma, menü testleri ve menü okunaklılığı; 100 test | ✅ Tamamlandı |
| v2a | Profesyonelleştirme, iş kuralı değişmeden: paket yapısı (`src/`, `pyproject.toml`), enum ve Türkçe etiketler, tip ipuçları + mypy strict, ruff (lint + biçim, karmaşıklık sınırı), loglama ve olay kaydı (`olaylar.jsonl`), fixture ve parametrize ile test düzeni, refactoring, CI (GitHub Actions), menü düzeni; 107 test | ✅ Tamamlandı |
| v2b | Özellikler: tarihler (fatura tarihi, vade, yaşlandırma), tedarikçi kartı (vergi numarası, mükerrer tedarikçi, bloke), teslimat zinciri (kısmi teslimat, çoklu fatura, yeniden eşleştirme, sipariş kapatma), fiyat ve vergi (KDV, fiyat anlaşması), malzeme, stok (giriş, çıkış, yeniden sipariş noktası, iade belgesi), onaylı kaynak listesi ve teklif isteği | ⏳ Sırada |
| v3a | Web API: FastAPI, PostgreSQL, kullanıcı rolleri ve onay yetkisi, onay kademeleri, bildirim, SQL raporları (tedarikçi performansı, teklif karşılaştırma) | Planlandı |
| v3b | Web arayüzü (Streamlit): iş kuralı içermez, sadece API'yi çağırır | Planlandı |
| v4 | Akıllı Satın Alma: stok uyarısından teklif toplamaya ve gerekçeli sipariş önerisine kadar onaylı adımlarla çalışan satın alma ajanı, tekliflerden ve PDF faturalardan alan okuma, yönetmelik / sözleşme asistanı, tahmin modelleri. Parayla ilgili her karar kesin kurallarda ve insan onayında kalır | Planlandı |
| Sonrası | e-Fatura, çok şube, çok kiracılı yapı | Fikir |
