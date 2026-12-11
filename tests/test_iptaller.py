"""İptal zinciri testleri: D ve L senaryoları (zincir tersten iptal, bağlı
belgesi olan belgenin iptal edilememesi).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

import pytest

from satin_alma.hatalar import (
    IslemYapilamazError,
)


def test_faturali_mal_kabul_fatura_iptal_edilmeden_iptal_edilmez(servis):
    """D1 — faturalı mal kabul iptali: önce fatura iptal edilmeli (8c, E22, R3).

    A1 kurulur; MKB-0001'e dayanan aktif fatura olduğu için iptal
    IslemYapilamazError verir ve mal kabul iptal edilmemiş kalır.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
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
        servis.mal_kabul_iptal_et(
            mal_kabul_sonucu.mal_kabul.mal_kabul_no, "MUKERRER_GIRIS", tarih=test_tarihi
        )
    assert mal_kabul_sonucu.mal_kabul.iptal_bilgisi.iptal_edildi is False


def test_iptal_edilen_fatura_numarasi_yeniden_girilebilir(servis):
    """D2 — iptal edilen numara yeniden girilir (14a engellemez, E37, E53).

    F-1001 yanlış fiyatla (10 × 110) girilir, MIKTAR_FIYAT_YANLIS_GIRILDI
    gerekçesiyle iptal edilir; iptal kartına tarih yazılır. Aynı numara
    doğru fiyatla yeniden girilir: 5c ve 14a iptal edileni saymaz.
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
    yanlis_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("110"),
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

    servis.fatura_iptal_et(
        yanlis_fatura.fatura_no, "MIKTAR_FIYAT_YANLIS_GIRILDI", tarih=test_tarihi
    )
    dogru_fatura = servis.fatura_kaydet(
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

    assert yanlis_fatura.iptal_bilgisi.iptal_edildi is True
    assert yanlis_fatura.iptal_bilgisi.iptal_tarihi == test_tarihi
    assert dogru_fatura.fatura_no == "FTR-0002"
    assert dogru_fatura.durum == "ONAYLANDI"


def test_bekleyen_faturali_siparis_fatura_iptal_edilmeden_iptal_edilmez(servis):
    """D3 — bekleyen faturayla sipariş iptali: önce fatura (11c, E14, R3).

    A6'nın 1. adımı: SAS-0001'e mal kabulsüz fatura (ESLESME_BEKLIYOR).
    Aktif fatura olduğu için sipariş iptali IslemYapilamazError verir.
    """
    test_tarihi = date(2026, 11, 2)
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
        servis.siparis_iptal_et("SAS-0001", "VAZGECILDI", tarih=test_tarihi)
    assert servis.siparis_bul("SAS-0001").iptal_bilgisi.iptal_edildi is False


def test_eksik_teslimat_dogru_faturayla_onaylanir(servis):
    """D4 — eksik teslimat, doğru fatura: 8 gelir, 8 faturalanır → ONAYLANDI (R1, R4).

    Eksik miktar (10 − 8 = 2) saklanmaz; sipariş ve mal kabulden hesaplanır.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("8")},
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
                "miktar": Decimal("8"),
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
    siparis_kalemi = servis.siparis_bul("SAS-0001").siparis_kalemleri[0]
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []
    assert siparis_kalemi.miktar - mal_kabul_kalemi.kabul_edilen_miktar == Decimal("2")


def test_mal_gelmezse_fatura_reddedilir_siparis_iptal_edilir(servis):
    """D5 — mal gelmedi: bekleyen fatura reddedilir, sipariş iptal edilir (E27, E53).

    A6'nın 1. adımı; fatura MAL_TESLIM_EDILMEDI ile reddedilir. Reddedilen
    fatura aktif sayılmadığı için 11c sipariş iptalini engellemez.
    """
    test_tarihi = date(2026, 11, 2)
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

    servis.reddet(kaydedilen_fatura.fatura_no, "MAL_TESLIM_EDILMEDI", tarih=test_tarihi)
    servis.siparis_iptal_et("SAS-0001", "VAZGECILDI", tarih=test_tarihi)
    siparis = servis.siparis_bul("SAS-0001")

    assert kaydedilen_fatura.durum == "REDDEDILDI"
    assert siparis.iptal_bilgisi.iptal_edildi is True
    assert siparis.iptal_bilgisi.iptal_tarihi == test_tarihi


def test_reddedilen_fatura_mal_kabul_iptalini_engellemez(servis):
    """D6 — reddedilen fatura mal kabul iptalini engellemez (8c, Parça 5 (d), E53).

    A3 kurulur (MIKTAR_FAZLA, BLOKE); fatura MIKTAR_HATALI ile reddedilir,
    mal kabul MIKTAR_YANLIS_GIRILDI ile iptal edilir.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("8")},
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

    servis.reddet(kaydedilen_fatura.fatura_no, "MIKTAR_HATALI", tarih=test_tarihi)
    servis.mal_kabul_iptal_et(
        mal_kabul_sonucu.mal_kabul.mal_kabul_no,
        "MIKTAR_YANLIS_GIRILDI",
        tarih=test_tarihi,
    )

    assert mal_kabul_sonucu.mal_kabul.iptal_bilgisi.iptal_edildi is True
    assert mal_kabul_sonucu.mal_kabul.iptal_bilgisi.iptal_tarihi == test_tarihi


def test_karantina_karari_olan_mal_kabul_iptal_edilmez(servis):
    """D7 — karantina kararı varken mal kabul iptali: iptal edilmez (8d, R3).

    C7 kurulur (karantinaya İADE 3 kararı verilmiş); mal kabul iptali
    IslemYapilamazError verir.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("15")},
        ],
        tir_kapida=False,
        tarih=test_tarihi,
    )
    servis.karantina_karari_ver(
        mal_kabul_sonucu.mal_kabul.mal_kabul_no,
        10,
        "IADE",
        Decimal("3"),
        "FAZLA_KABUL_EDILMEDI",
        tarih=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError):
        servis.mal_kabul_iptal_et(
            mal_kabul_sonucu.mal_kabul.mal_kabul_no, "MUKERRER_GIRIS", tarih=test_tarihi
        )
    assert mal_kabul_sonucu.mal_kabul.iptal_bilgisi.iptal_edildi is False


def test_odenmis_fatura_odeme_iptal_edilmeden_iptal_edilmez(servis, sas1_faturasi_kur):
    """L1 — ödenmiş fatura iptal edilmez (9c); ödeme iptal edilince edilir (O5)."""
    test_tarihi = date(2026, 11, 2)
    kaydedilen_fatura = sas1_faturasi_kur(servis, test_tarihi)
    kaydedilen_odeme = servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("600")},
        ],
        "NAKIT",
        tarih=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.fatura_iptal_et("FTR-0001", "MUKERRER_GIRIS", tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "9c"

    servis.odeme_iptal_et(
        kaydedilen_odeme.odeme_no, "TUTAR_YANLIS_GIRILDI", tarih=test_tarihi
    )
    servis.fatura_iptal_et("FTR-0001", "MUKERRER_GIRIS", tarih=test_tarihi)

    assert kaydedilen_odeme.iptal_bilgisi.iptal_edildi is True
    assert kaydedilen_fatura.iptal_bilgisi.iptal_edildi is True


def test_bagli_teklifi_olan_talep_iptal_edilmez(servis, onayli_talep_kur):
    """L2 — bağlı teklifi olan talep iptal edilmez: 22a (R3)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    servis.teklif_kaydet(
        "TED-0001",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("12"),
            },
        ],
        tarih=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.talep_iptal_et("TLP-0001", "VAZGECILDI", tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "22a"


def test_bagli_siparisi_olan_teklif_iptal_edilmez(servis, onayli_talep_kur):
    """L3 — bağlı siparişi olan teklif iptal edilmez: 22b (R3)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    servis.teklif_kaydet(
        "TED-0001",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("12"),
            },
        ],
        tarih=test_tarihi,
    )
    servis.tekliften_siparis_ac("TKL-0001", tarih=test_tarihi)

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.teklif_iptal_et("TKL-0001", "MUKERRER_GIRIS", tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "22b"
