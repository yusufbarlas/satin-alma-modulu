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
VERI_SURUMU = 2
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

KARAR_GEREKCELERI = {
    "SERBEST": {
        "FIYAT_FARKI_ONAYLANDI": "Fiyat farkı onaylandı",
        "TEDARIKCI_INDIRIMI": "Tedarikçi habersiz indirim yaptı",
        "YONETICI_ONAYI": "Yönetici onayı",
        "DIGER": "Diğer",
    },
    "REDDEDILDI": {
        "FIYAT_HATALI": "Faturadaki fiyat hatalı",
        "MIKTAR_HATALI": "Faturadaki miktar hatalı",
        "MAL_TESLIM_EDILMEDI": "Mal teslim edilmedi",
        "DIGER": "Diğer",
    },
    "TALEP_RED": {
        "BUTCE_YOK": "Bütçe yok",
        "IHTIYAC_YOK": "İhtiyaç yok",
        "STOKTA_VAR": "Malzeme stokta var",
        "DIGER": "Diğer",
    },
    "TEKLIF_RED": {
        "DAHA_IYI_TEKLIF_VAR": "Daha iyi bir teklif var",
        "TESLIM_SURESI_UYGUN_DEGIL": "Teslim süresi uygun değil",
        "SARTLAR_UYGUN_DEGIL": "Teklif şartları uygun değil",
        "DIGER": "Diğer",
    },
}

IPTAL_GEREKCELERI = {
    "SIPARIS": {
        "YANLIS_TEDARIKCI_SECILDI": "Yanlış tedarikçi seçildi",
        "MIKTAR_FIYAT_YANLIS_GIRILDI": "Miktar / fiyat yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "VAZGECILDI": "Siparişten vazgeçildi",
        "DIGER": "Diğer",
    },
    "MAL_KABUL": {
        "YANLIS_SIPARIS_SECILDI": "Yanlış sipariş seçildi",
        "MIKTAR_YANLIS_GIRILDI": "Miktar yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "DIGER": "Diğer",
    },
    "FATURA": {
        "YANLIS_SIPARIS_SECILDI": "Yanlış sipariş seçildi",
        "MIKTAR_FIYAT_YANLIS_GIRILDI": "Miktar / fiyat yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "DIGER": "Diğer",
    },
    "TALEP": {
        "MIKTAR_YANLIS_GIRILDI": "Miktar yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "VAZGECILDI": "Talepten vazgeçildi",
        "DIGER": "Diğer",
    },
    "TEKLIF": {
        "YANLIS_TEDARIKCI_SECILDI": "Yanlış tedarikçi seçildi",
        "MIKTAR_FIYAT_YANLIS_GIRILDI": "Miktar / fiyat yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "DIGER": "Diğer",
    },
    "ODEME": {
        "YANLIS_FATURA_SECILDI": "Yanlış fatura seçildi",
        "TUTAR_YANLIS_GIRILDI": "Tutar yanlış girildi",
        "MUKERRER_GIRIS": "Mükerrer giriş",
        "BANKA_IADESI": "Banka ödemeyi iade etti",
        "DIGER": "Diğer",
    },
}

# v2: "KABUL" grubu eklenir (IHTIYAC_VAR_SIPARIS_REVIZE, DIGER).
KARANTINA_KARAR_GEREKCELERI = {
    "IADE": {
        "FAZLA_KABUL_EDILMEDI": "Fazla miktar kabul edilmedi",
        "DIGER": "Diğer",
    },
}
