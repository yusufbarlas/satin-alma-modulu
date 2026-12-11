"""Ödeme testleri: K senaryoları (tam / kısmi ödeme, kalan borç, ödenebilir
fatura kuralları).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

import pytest

from satin_alma.hatalar import (
    GecersizGirisError,
    IslemYapilamazError,
)


def test_onayli_fatura_tam_odenince_listeden_cikar(servis, sas1_faturasi_kur):
    """K1 — ONAYLANDI faturayı tam öde: kalan 0, listeden çıkar (O3, O6)."""
    test_tarihi = date(2026, 11, 2)
    kaydedilen_fatura = sas1_faturasi_kur(servis, test_tarihi)
    assert servis.odeme_bekleyen_faturalari_listele() == [kaydedilen_fatura]

    servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("2000")},
        ],
        "HAVALE_EFT",
        tarih=test_tarihi,
    )

    assert servis.fatura_kalan_borc("FTR-0001") == Decimal("0")
    assert servis.odeme_bekleyen_faturalari_listele() == []


def test_kismi_odemede_kalan_borc_hesaplanir(servis, sas1_faturasi_kur):
    """K2 — kısmi ödeme: 2000'in 600'ü; kalan 1400, listede kalır (O3)."""
    test_tarihi = date(2026, 11, 2)
    kaydedilen_fatura = sas1_faturasi_kur(servis, test_tarihi)

    servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("600")},
        ],
        "NAKIT",
        tarih=test_tarihi,
    )

    assert servis.fatura_kalan_borc("FTR-0001") == Decimal("1400")
    assert servis.odeme_bekleyen_faturalari_listele() == [kaydedilen_fatura]


def test_kalan_borcu_asan_odeme_kabul_edilmez(servis, sas1_faturasi_kur):
    """K3 — kalan borcu aşan ödeme: 23e; ödeme oluşmaz (O3, O4)."""
    test_tarihi = date(2026, 11, 2)
    sas1_faturasi_kur(servis, test_tarihi)
    servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("600")},
        ],
        "NAKIT",
        tarih=test_tarihi,
    )

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.odeme_kaydet(
            "TED-0001",
            [
                {"fatura_no": "FTR-0001", "tutar": Decimal("1400.01")},
            ],
            "NAKIT",
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "23e"
    assert list(servis.odemeler) == ["ODM-0001"]


def test_bloke_fatura_odenmez_serbest_birakilinca_odenir(servis, sas1_faturasi_kur):
    """K4 — BLOKE fatura ödenmez (23c); serbest bırakılınca ödenir (O1)."""
    test_tarihi = date(2026, 11, 2)
    kaydedilen_fatura = sas1_faturasi_kur(
        servis, test_tarihi, k10_fiyati=Decimal("103")
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.odeme_kaydet(
            "TED-0001",
            [
                {"fatura_no": "FTR-0001", "tutar": Decimal("100")},
            ],
            "NAKIT",
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "23c"

    servis.serbest_birak("FTR-0001", "FIYAT_FARKI_ONAYLANDI", tarih=test_tarihi)
    servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("2030")},
        ],
        "NAKIT",
        tarih=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "SERBEST"
    assert servis.fatura_kalan_borc("FTR-0001") == Decimal("0")


def test_baska_tedarikcinin_faturasi_odenmez(servis, sas1_faturasi_kur):
    """K5 — başka tedarikçinin faturası ödenmez: 23d (O2)."""
    test_tarihi = date(2026, 11, 2)
    sas1_faturasi_kur(servis, test_tarihi)

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.odeme_kaydet(
            "TED-0002",
            [
                {"fatura_no": "FTR-0001", "tutar": Decimal("100")},
            ],
            "NAKIT",
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "23d"


def test_tek_odemeyle_iki_fatura_kapanir(servis, sas1_faturasi_kur):
    """K6 — tek ödemeyle aynı tedarikçinin iki faturası kapanır (O2)."""
    test_tarihi = date(2026, 11, 2)
    sas1_faturasi_kur(servis, test_tarihi)
    servis.mal_kabul_kaydet(
        "SAS-0002",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("100")},
        ],
        tarih=test_tarihi,
    )
    servis.fatura_kaydet(
        "SAS-0002",
        "F-1002",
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

    kaydedilen_odeme = servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("2000")},
            {"fatura_no": "FTR-0002", "tutar": Decimal("2000")},
        ],
        "HAVALE_EFT",
        tarih=test_tarihi,
    )

    assert kaydedilen_odeme.toplam() == Decimal("4000")
    assert kaydedilen_odeme.odeme_kalemleri[1].kalem_no == 20
    assert servis.fatura_kalan_borc("FTR-0001") == Decimal("0")
    assert servis.fatura_kalan_borc("FTR-0002") == Decimal("0")
