"""Giriş doğrulama testleri: E senaryoları ve denetim bulguları (hata
kodları, mükerrer kayıt, Decimal zorunluluğu, mesaj biçimi).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

import pytest

from satin_alma.ayarlar import KarantinaNedeni
from satin_alma.hatalar import (
    GecersizGirisError,
    IslemYapilamazError,
    KayitBulunamadiError,
)
from satin_alma.modeller import NedenliMiktar


def test_ayni_tedarikci_ayni_fatura_numarasini_iki_kez_giremez(servis):
    """E1 — mükerrer fatura: aynı tedarikçinin F-1001'i ikinci kez girilemez (14a, E37).

    A1 kurulur (SAS-0001, TED-0001). SAS-0002 de TED-0001'in; aynı
    numarayla fatura reddedilir, hata mesajı çakışan FTR-0001'i gösterir.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError, match="FTR-0001"):
        servis.fatura_kaydet(
            "SAS-0002",
            "F-1001",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("100"),
                    "birim_fiyat": Decimal("20"),
                },
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert len(servis.faturalar) == 1


def test_siparise_ikinci_aktif_fatura_girilmez(servis):
    """E2 — ikinci aktif fatura: v1a'da siparişe tek aktif fatura (5c, E2)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError):
        servis.fatura_kaydet(
            "SAS-0001",
            "F-1002",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("10"),
                    "birim_fiyat": Decimal("100"),
                },
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert len(servis.faturalar) == 1


def test_yuzde_yuz_oran_iskonto_reddedilir(servis):
    """E3 — geçersiz iskonto: ORAN 100 kabul edilmez, fatura oluşmaz (13a, E32)."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError):
        servis.fatura_kaydet(
            "SAS-0001",
            "F-1001",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("10"),
                    "birim_fiyat": Decimal("100"),
                    "iskonto_turu": "ORAN",
                    "iskonto_degeri": Decimal("100"),
                },
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert servis.faturalar == {}


def test_miktari_sifir_kalem_faturaya_eklenmez(servis):
    """E4 — miktarı 0 olan kalem: oluşturulmaz, fatura tek kalemle onaylanır (E10)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("0"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert len(kaydedilen_fatura.fatura_kalemleri) == 1
    assert kaydedilen_fatura.fatura_kalemleri[0].siparis_kalem_no == 10
    assert kaydedilen_fatura.durum == "ONAYLANDI"


def test_diger_gerekcesi_notsuzsa_fatura_iptal_edilmez(servis):
    """E5 — DIGER seçildi, not boş: fatura iptal edilmez (12a, E28)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(GecersizGirisError):
        servis.fatura_iptal_et(
            kaydedilen_fatura.fatura_no, "DIGER", notu="", tarih=test_tarihi
        )
    assert kaydedilen_fatura.iptal_bilgisi.iptal_edildi is False


def test_sadece_bloke_fatura_serbest_birakilir(servis):
    """E6 — onaylı faturayı serbest bırakma: sadece BLOKE serbest bırakılır (7b)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError):
        servis.serbest_birak(
            kaydedilen_fatura.fatura_no, "FIYAT_FARKI_ONAYLANDI", tarih=test_tarihi
        )
    assert kaydedilen_fatura.durum == "ONAYLANDI"


def test_reddedilmis_fatura_eslestirilemez(servis):
    """E7 — reddedilmiş faturayı eşleştirme: sadece bekleyen eşleşir (6b, E27).

    A5'in 1. adımı: A2 kurulur, FTR-0001 reddedilir; eslestir hata verir.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("103"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )
    servis.reddet(kaydedilen_fatura.fatura_no, "FIYAT_HATALI", tarih=test_tarihi)

    with pytest.raises(IslemYapilamazError):
        servis.eslestir(kaydedilen_fatura.fatura_no)
    assert kaydedilen_fatura.durum == "REDDEDILDI"


def test_yanlis_urun_gelenden_fazlaysa_mal_kabul_olusmaz(servis):
    """E8 — yanlış ürün > gelen: mal kabul oluşmaz, sayaç artmaz (4h, E60, E64)."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError):
        servis.mal_kabul_kaydet(
            "SAS-0001",
            [
                {
                    "siparis_kalem_no": 10,
                    "gelen_miktar": Decimal("10"),
                    "yanlis_urun_miktari": Decimal("12"),
                },
            ],
            tarih=test_tarihi,
        )
    assert servis.mal_kabuller == {}
    assert servis.sayaclar["MKB"] == 0


def test_gecersiz_kategoriyle_siparis_olusmaz(servis):
    """E9 — geçersiz kategori: HAMMADDE yok, sipariş oluşmaz (2f, E62, E64)."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError):
        servis.siparis_ac(
            "TED-0001",
            [
                {
                    "malzeme_adi": "Çelik sac",
                    "miktar": Decimal("10"),
                    "birim": "adet",
                    "birim_fiyat": Decimal("100"),
                    "kategori": "HAMMADDE",
                },
            ],
            tarih=test_tarihi,
        )
    assert len(servis.siparisler) == 5
    assert servis.sayaclar["SAS"] == 5


def test_negatif_miktar_tavaniyla_siparis_olusmaz(servis):
    """E10 — negatif miktar tavanı: sipariş oluşmaz (2g, E64, E77)."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError):
        servis.siparis_ac(
            "TED-0001",
            [
                {
                    "malzeme_adi": "A4 kağıt",
                    "miktar": Decimal("10"),
                    "birim": "adet",
                    "birim_fiyat": Decimal("100"),
                    "kategori": "SARF",
                    "miktar_tavani": Decimal("-5"),
                },
            ],
            tarih=test_tarihi,
        )
    assert len(servis.siparisler) == 5
    assert servis.sayaclar["SAS"] == 5


def test_serbest_birakmada_diger_notsuzsa_fatura_bloke_kalir(servis):
    """E11 — serbest bırakmada DIGER, not boş: fatura BLOKE kalır (7c, E28, E76).

    A2 kurulur (FIYAT_YUKSEK, BLOKE).
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("103"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(GecersizGirisError):
        servis.serbest_birak(
            kaydedilen_fatura.fatura_no, "DIGER", notu="", tarih=test_tarihi
        )
    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.karar_gerekcesi is None


def test_mal_kabulde_ayni_kalem_iki_satirda_girilemez(servis):
    """E12 — mal kabulde aynı sipariş kalemi iki satırda: kayıt oluşmaz (4i, E126).

    SAS-0001 k10: sipariş 10, tolerans %10. 11 + 11 iki satır kabul
    edilseydi tolerans her satıra ayrı uygulanır, 22 kabul edilirdi.
    """
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError, match="iki kez"):
        servis.mal_kabul_kaydet(
            "SAS-0001",
            [
                {"siparis_kalem_no": 10, "gelen_miktar": Decimal("11")},
                {"siparis_kalem_no": 10, "gelen_miktar": Decimal("11")},
            ],
            tarih=test_tarihi,
        )
    assert servis.mal_kabuller == {}
    assert servis.sayaclar["MKB"] == 0


def test_faturada_ayni_kalem_iki_satirda_girilemez(servis):
    """E13 — faturada aynı sipariş kalemi iki satırda: fatura oluşmaz (5i, E126).

    Satırlara bölünen kalemde küçük fark eşiği her satıra ayrı
    uygulanırdı; aynı sipariş kalemi faturada tek satır olur.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
        ],
        tarih=test_tarihi,
    )

    with pytest.raises(GecersizGirisError, match="iki kez"):
        servis.fatura_kaydet(
            "SAS-0001",
            "F-1001",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("5"),
                    "birim_fiyat": Decimal("104"),
                },
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("5"),
                    "birim_fiyat": Decimal("104"),
                },
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert servis.faturalar == {}
    assert servis.sayaclar["FTR"] == 0


def test_mukerrer_fatura_kontrolu_bosluk_ve_harf_farkini_yok_sayar(servis):
    """E14 — mükerrer fatura: boşluk ve harf farkı yok sayılır (14a, E126).

    Farklı yazım aynı fatura sayılır.
    " f-1001" girilen fatura "F-1001" olarak saklanır. SAS-0002 de
    TED-0001'in; "F-1001 " ile girilen fatura reddedilir.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0001",
        " f-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError, match="FTR-0001"):
        servis.fatura_kaydet(
            "SAS-0002",
            "F-1001 ",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("100"),
                    "birim_fiyat": Decimal("20"),
                },
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert kaydedilen_fatura.tedarikci_fatura_no == "F-1001"
    assert len(servis.faturalar) == 1


def test_birim_bosluklu_yazilsa_da_adet_kurali_calisir(servis):
    """E15 — birim "Adet " yazılsa da adet kuralı çalışır (E126).

    15 adet sipariş, 17 gelir. SARF ayarı: izin %10 = 1,5 → adette 1;
    aşırı sınır %25 = 3,75 → 3. Kabul 16, karantina 1 KARAR_BEKLIYOR.
    """
    test_tarihi = date(2026, 11, 2)
    yeni_siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_adi": "Zımba",
                "miktar": Decimal("15"),
                "birim": "Adet ",
                "birim_fiyat": Decimal("10"),
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )
    servis.siparis_onayla(yeni_siparis.siparis_no)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        yeni_siparis.siparis_no,
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("17")},
        ],
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert yeni_siparis.siparis_kalemleri[0].birim == "adet"
    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("16")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("1")),
    ]


def test_siparis_miktari_talep_miktarini_asamaz(servis, onayli_talep_kur):
    """B5 — sipariş miktarı talep miktarını aşamaz: 20g."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.siparis_ac(
            "TED-0001",
            [
                {
                    "talep_no": "TLP-0001",
                    "talep_kalem_no": 10,
                    "miktar": Decimal("11"),
                    "birim_fiyat": Decimal("12"),
                },
            ],
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "20g"


def test_bagli_kalemde_malzeme_birim_kategori_verilmez(servis, onayli_talep_kur):
    """B6 — bağlı kalemde malzeme / birim / kategori ayrıca verilmez: 20h ve 19e."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    bagli_kalem = {
        "talep_no": "TLP-0001",
        "talep_kalem_no": 10,
        "miktar": Decimal("10"),
        "birim_fiyat": Decimal("12"),
        "birim": "kg",
    }

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.siparis_ac("TED-0001", [bagli_kalem], tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "20h"

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.teklif_kaydet("TED-0001", [bagli_kalem], tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "19e"


def test_miktar_ve_fiyat_decimal_olmalidir(servis):
    """B8 — miktar ve fiyat Decimal olmalı: 2d, 4e, 5f."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.siparis_ac(
            "TED-0001",
            [
                {
                    "malzeme_adi": "A4 kağıt",
                    "miktar": 10,
                    "birim": "adet",
                    "birim_fiyat": Decimal("100"),
                    "kategori": "SARF",
                },
            ],
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "2d"

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.mal_kabul_kaydet(
            "SAS-0001",
            [
                {"siparis_kalem_no": 10, "gelen_miktar": "10"},
            ],
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "4e"

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.fatura_kaydet(
            "SAS-0001",
            "F-1001",
            [
                {"siparis_kalem_no": 10, "miktar": Decimal("10"), "birim_fiyat": 100.0},
            ],
            tarih=test_tarihi,
            belge_tarihi=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "5f"


def test_ayni_talep_kalemi_ayni_belgede_iki_kez_girilemez(servis, onayli_talep_kur):
    """B10 — aynı belgede aynı talep kalemi ikinci satırda: 20i ve 19f."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    bagli_kalem = {
        "talep_no": "TLP-0001",
        "talep_kalem_no": 10,
        "miktar": Decimal("5"),
        "birim_fiyat": Decimal("12"),
    }

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.siparis_ac("TED-0001", [bagli_kalem, bagli_kalem], tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "20i"

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.teklif_kaydet("TED-0001", [bagli_kalem, bagli_kalem], tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "19f"


def test_bulunamadi_mesaji_kaydin_turunu_soyler(servis):
    """E132 bulgu 3 — bulunamadı mesajı kaydın türünü söyler.

    Boş numarada "girilmedi" yazar.
    """

    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.siparis_bul("SAS-0099")
    assert str(hata_bilgisi.value) == "Sipariş bulunamadı: SAS-0099"
    assert hata_bilgisi.value.kod == "27a"

    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.fatura_bul("")
    assert str(hata_bilgisi.value) == "Fatura numarası girilmedi"

    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.siparis_onayla("12")
    assert str(hata_bilgisi.value) == "Sipariş bulunamadı: 12"
    assert hata_bilgisi.value.kod == "3a"


def test_hata_kodu_verilmeden_satin_alma_hatasi_kurulamaz():
    """Deneme köşesinden taşındı (hatalar.py, E146): her hata bir kod
    taşımak zorunda; kodsuz kurulursa TypeError (E127)."""
    with pytest.raises(TypeError):
        GecersizGirisError("Ad boş")  # type: ignore[call-arg]
