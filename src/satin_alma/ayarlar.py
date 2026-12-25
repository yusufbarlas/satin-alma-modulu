"""Satın Alma Modülü'nün sabit değerleri ve listeleri.

Ayar değişince kod değişmez (ilke 6). Bu dosyada hesap ve dosya işi
yoktur; kapalı kod listeleri etiketli enum olarak burada durur (E141).
"""

import os
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Self


class EtiketliEnum(StrEnum):
    """Kodu metin olan, ekranda Türkçe etiketi gösterilen sabit liste (E141).

    Değer (kod) JSON'a aynen yazılır; etiket sadece ekranda kullanılır.
    Üye tanımı: KOD = "KOD", "Türkçe etiket".
    """

    etiket: str

    def __new__(cls, kod: str, etiket: str = "") -> Self:
        """Üyeyi kod değeriyle kurar ve etiketini yanına ekler."""
        uye = str.__new__(cls, kod)
        uye._value_ = kod
        uye.etiket = etiket
        return uye


class BulguNedeni(EtiketliEnum):
    """Eşleştirmede bulunan sapmanın kodu (faturanın bloke nedeni)."""

    MIKTAR_FAZLA = "MIKTAR_FAZLA", "Faturalanan miktar kabul edilenden fazla"
    FIYAT_YUKSEK = "FIYAT_YUKSEK", "Fatura fiyatı üst toleransın üstünde"
    FIYAT_DUSUK = "FIYAT_DUSUK", "Fatura fiyatı alt toleransın altında"
    MALZEME_FARKLI = (
        "MALZEME_FARKLI",
        "Faturadaki malzeme siparişteki malzemeden farklı",
    )


class Kategori(EtiketliEnum):
    """Kalem kategorisi; tolerans buna göre seçilir."""

    SARF = "SARF", "Sarf malzemesi"
    STRATEJIK = "STRATEJIK", "Stratejik malzeme"


class IskontoTuru(EtiketliEnum):
    """Kalem iskontosunun türü."""

    ORAN = "ORAN", "Oran (%)"
    TUTAR = "TUTAR", "Tutar (adet başına TL)"


class OdemeYontemi(EtiketliEnum):
    """Ödemenin yapıldığı yol."""

    HAVALE_EFT = "HAVALE_EFT", "Havale / EFT"
    NAKIT = "NAKIT", "Nakit"


# v2: KALITE_RET eklenir.
class KarantinaNedeni(EtiketliEnum):
    """Mal kabulde karantinaya ayrılan miktarın nedeni."""

    KARAR_BEKLIYOR = "KARAR_BEKLIYOR", "Fazlalık için karar bekleniyor"
    IADE_BEKLIYOR = "IADE_BEKLIYOR", "Tedarikçiye iade bekleniyor"


# v2: KALITE_RET eklenir.
class KapidaRedNedeni(EtiketliEnum):
    """Mal kabulde kapıda reddedilen miktarın nedeni."""

    ASIRI_TESLIMAT = "ASIRI_TESLIMAT", "Aşırı sınırın üstündeki fazlalık"
    YANLIS_URUN = "YANLIS_URUN", "Yanlış ürün geldi"


KALEM_NO_ARTISI = 10
# İş tarihleri ve ekrandaki saat bu dilimde; olay ve oluşturma zamanı UTC
# saklanır (E155).
SAAT_DILIMI = "Europe/Istanbul"
# Yeni tedarikçi kartının vadesi (gün); kartında ya da siparişinde vade
# olmayan eski kayıtlarda faturanın varsayılanı da budur (E166, E173).
VARSAYILAN_VADE_GUN = 30
# Vade gününün üst sınırı; büyük değer vade tarihini takvim dışına taşır
# (OverflowError) ve yaşlandırmayı çökertir (E171).
AZAMI_VADE_GUN = 365
# Yaşlandırma dilimlerinin üst sınırları (gün): 1-30, 31-60, 61-90, 90+
# (E167).
YASLANDIRMA_DILIMLERI = (30, 60, 90)
# Yeni malzemenin adı kayıtlı bir ada en az bu kadar benziyorsa uyarılır
# (0 = hiç benzemiyor, 1 = aynı). Düşürülürse daha çok uyarı çıkar.
BENZER_AD_ESIGI = 0.75
VERI_SURUMU = 5
# Dosya yolları ortam değişkeniyle değiştirilebilir (E139, E143); yoksa
# terminalin bulunduğu klasördeki varsayılan ad kullanılır.
VERI_DOSYASI = Path(os.environ.get("SATIN_ALMA_VERI", "veri.json"))
LOG_DOSYASI = Path(os.environ.get("SATIN_ALMA_LOG", "satin_alma.log"))
LOG_SEVIYESI = os.environ.get("SATIN_ALMA_LOG_SEVIYESI", "INFO")
OLAY_DOSYASI_ADI = "olaylar.jsonl"
KUCUK_FARK_ESIGI = Decimal("10")

ONEKLER = {
    "tedarikci": "TED",
    "siparis": "SAS",
    "mal_kabul": "MKB",
    "fatura": "FTR",
    "talep": "TLP",
    "teklif": "TKL",
    "odeme": "ODM",
    "malzeme": "MLZ",
}

ISKONTO_TURLERI = tuple(IskontoTuru)
ODEME_YONTEMLERI = tuple(OdemeYontemi)

TOLERANSLAR = {
    Kategori.SARF: {
        "fazla_teslimat_yuzde": Decimal("10"),
        "fazla_teslimat_tl": Decimal("1000"),
        "asiri_sinir_yuzde": Decimal("25"),
        "asiri_sinir_tl": Decimal("5000"),
        "fiyat_ust_yuzde": Decimal("5"),
        "fiyat_ust_tl": Decimal("500"),
        "fiyat_alt_yuzde": Decimal("10"),
        "fiyat_alt_tl": Decimal("1000"),
    },
    Kategori.STRATEJIK: {
        "fazla_teslimat_yuzde": Decimal("0"),
        "fazla_teslimat_tl": Decimal("0"),
        "asiri_sinir_yuzde": Decimal("5"),
        "asiri_sinir_tl": Decimal("10000"),
        "fiyat_ust_yuzde": Decimal("2"),
        "fiyat_ust_tl": Decimal("1000"),
        "fiyat_alt_yuzde": Decimal("5"),
        "fiyat_alt_tl": Decimal("2000"),
    },
}


class Gerekce(EtiketliEnum):
    """Karar, iptal ve karantina kararlarının gerekçe kodu (E164).

    Bütün işlemlerin gerekçeleri tek listede; her işlemin izinli kodları
    aşağıdaki gruplarda. Ortak kodlar (DIGER, MUKERRER_GIRIS) bir kez
    tanımlanır. Değer JSON'a aynen yazılır, etiket sadece ekranda görünür.
    """

    FIYAT_FARKI_ONAYLANDI = "FIYAT_FARKI_ONAYLANDI", "Fiyat farkı onaylandı"
    TEDARIKCI_INDIRIMI = "TEDARIKCI_INDIRIMI", "Tedarikçi habersiz indirim yaptı"
    YONETICI_ONAYI = "YONETICI_ONAYI", "Yönetici onayı"
    FIYAT_HATALI = "FIYAT_HATALI", "Faturadaki fiyat hatalı"
    MIKTAR_HATALI = "MIKTAR_HATALI", "Faturadaki miktar hatalı"
    MAL_TESLIM_EDILMEDI = "MAL_TESLIM_EDILMEDI", "Mal teslim edilmedi"
    BUTCE_YOK = "BUTCE_YOK", "Bütçe yok"
    IHTIYAC_YOK = "IHTIYAC_YOK", "İhtiyaç yok"
    STOKTA_VAR = "STOKTA_VAR", "Malzeme stokta var"
    DAHA_IYI_TEKLIF_VAR = "DAHA_IYI_TEKLIF_VAR", "Daha iyi bir teklif var"
    TESLIM_SURESI_UYGUN_DEGIL = (
        "TESLIM_SURESI_UYGUN_DEGIL",
        "Teslim süresi uygun değil",
    )
    SARTLAR_UYGUN_DEGIL = "SARTLAR_UYGUN_DEGIL", "Teklif şartları uygun değil"
    YANLIS_TEDARIKCI_SECILDI = "YANLIS_TEDARIKCI_SECILDI", "Yanlış tedarikçi seçildi"
    YANLIS_SIPARIS_SECILDI = "YANLIS_SIPARIS_SECILDI", "Yanlış sipariş seçildi"
    YANLIS_FATURA_SECILDI = "YANLIS_FATURA_SECILDI", "Yanlış fatura seçildi"
    MIKTAR_FIYAT_YANLIS_GIRILDI = (
        "MIKTAR_FIYAT_YANLIS_GIRILDI",
        "Miktar / fiyat yanlış girildi",
    )
    MIKTAR_YANLIS_GIRILDI = "MIKTAR_YANLIS_GIRILDI", "Miktar yanlış girildi"
    TUTAR_YANLIS_GIRILDI = "TUTAR_YANLIS_GIRILDI", "Tutar yanlış girildi"
    MUKERRER_GIRIS = "MUKERRER_GIRIS", "Mükerrer giriş"
    VAZGECILDI = "VAZGECILDI", "Vazgeçildi"
    BANKA_IADESI = "BANKA_IADESI", "Banka ödemeyi iade etti"
    FAZLA_KABUL_EDILMEDI = "FAZLA_KABUL_EDILMEDI", "Fazla miktar kabul edilmedi"
    KALITE_SORUNU = "KALITE_SORUNU", "Kalite sorunu"
    TESLIMAT_SORUNU = "TESLIMAT_SORUNU", "Teslimat sorunu"
    ODEME_ANLASMAZLIGI = "ODEME_ANLASMAZLIGI", "Ödeme anlaşmazlığı"
    FAALIYET_DURDU = "FAALIYET_DURDU", "Firma faaliyetini durdurdu"
    SORUN_GIDERILDI = "SORUN_GIDERILDI", "Sorun giderildi"
    DIGER = "DIGER", "Diğer"


# İşlem başına izinli gerekçeler. tuple: sıra menüdeki sıradır (DIGER en
# sonda) ve değişmez; "kod in grup" kontrolü aynı çalışır (E164, E168).
KARAR_GEREKCELERI: dict[str, tuple[Gerekce, ...]] = {
    "SERBEST": (
        Gerekce.FIYAT_FARKI_ONAYLANDI,
        Gerekce.TEDARIKCI_INDIRIMI,
        Gerekce.YONETICI_ONAYI,
        Gerekce.DIGER,
    ),
    "REDDEDILDI": (
        Gerekce.FIYAT_HATALI,
        Gerekce.MIKTAR_HATALI,
        Gerekce.MAL_TESLIM_EDILMEDI,
        Gerekce.DIGER,
    ),
    "TALEP_RED": (
        Gerekce.BUTCE_YOK,
        Gerekce.IHTIYAC_YOK,
        Gerekce.STOKTA_VAR,
        Gerekce.DIGER,
    ),
    "TEKLIF_RED": (
        Gerekce.DAHA_IYI_TEKLIF_VAR,
        Gerekce.TESLIM_SURESI_UYGUN_DEGIL,
        Gerekce.SARTLAR_UYGUN_DEGIL,
        Gerekce.DIGER,
    ),
}

# Tedarikçi durum değişikliğinin izinli gerekçeleri; anahtar hedef durum
# (E173, E174).
TEDARIKCI_DURUM_GEREKCELERI: dict[str, tuple[Gerekce, ...]] = {
    "BLOKE": (
        Gerekce.KALITE_SORUNU,
        Gerekce.TESLIMAT_SORUNU,
        Gerekce.ODEME_ANLASMAZLIGI,
        Gerekce.DIGER,
    ),
    "PASIF": (
        Gerekce.FAALIYET_DURDU,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.DIGER,
    ),
    "AKTIF": (
        Gerekce.SORUN_GIDERILDI,
        Gerekce.DIGER,
    ),
}

IPTAL_GEREKCELERI: dict[str, tuple[Gerekce, ...]] = {
    "SIPARIS": (
        Gerekce.YANLIS_TEDARIKCI_SECILDI,
        Gerekce.MIKTAR_FIYAT_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.VAZGECILDI,
        Gerekce.DIGER,
    ),
    "MAL_KABUL": (
        Gerekce.YANLIS_SIPARIS_SECILDI,
        Gerekce.MIKTAR_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.DIGER,
    ),
    "FATURA": (
        Gerekce.YANLIS_SIPARIS_SECILDI,
        Gerekce.MIKTAR_FIYAT_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.DIGER,
    ),
    "TALEP": (
        Gerekce.MIKTAR_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.VAZGECILDI,
        Gerekce.DIGER,
    ),
    "TEKLIF": (
        Gerekce.YANLIS_TEDARIKCI_SECILDI,
        Gerekce.MIKTAR_FIYAT_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.DIGER,
    ),
    "ODEME": (
        Gerekce.YANLIS_FATURA_SECILDI,
        Gerekce.TUTAR_YANLIS_GIRILDI,
        Gerekce.MUKERRER_GIRIS,
        Gerekce.BANKA_IADESI,
        Gerekce.DIGER,
    ),
}

# v2: "KABUL" grubu eklenir (IHTIYAC_VAR_SIPARIS_REVIZE, DIGER).
KARANTINA_KARAR_GEREKCELERI: dict[str, tuple[Gerekce, ...]] = {
    "IADE": (Gerekce.FAZLA_KABUL_EDILMEDI, Gerekce.DIGER),
}
