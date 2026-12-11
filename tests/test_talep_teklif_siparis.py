"""Talep → teklif → sipariş testleri: H, I, J senaryoları (onay, belge
bağları, talepten / tekliften sipariş, uçtan uca akış).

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


def test_talep_acilir_ve_onaylanir(servis, onayli_talep_kur):
    """H1 — talep aç ve onayla: TLP-0001 ONAYLANDI (E121)."""
    test_tarihi = date(2026, 11, 2)

    acilan_talep = onayli_talep_kur(servis, test_tarihi)

    assert acilan_talep.talep_no == "TLP-0001"
    assert acilan_talep.durum == "ONAYLANDI"
    assert acilan_talep.karar_tarihi == test_tarihi
    assert acilan_talep.talep_kalemleri[0].kalem_no == 10
    assert acilan_talep.talep_kalemleri[1].tahmini_birim_fiyat is None


def test_reddedilen_taleple_teklif_acilmaz(servis):
    """H2 — reddedilen talepten teklif açılmaz (19b, E121, K2)."""
    test_tarihi = date(2026, 11, 2)
    acilan_talep = servis.talep_ac(
        "Muhasebe",
        [
            {
                "malzeme_adi": "Defter",
                "miktar": Decimal("10"),
                "birim": "adet",
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )
    servis.talep_reddet(acilan_talep.talep_no, "BUTCE_YOK", tarih=test_tarihi)

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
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
    assert hata_bilgisi.value.kod == "19b"
    assert acilan_talep.durum == "REDDEDILDI"
    assert acilan_talep.karar_gerekcesi == "BUTCE_YOK"


def test_talep_eden_bossa_talep_olusmaz(servis):
    """H3 — talep_eden boş: 17a; sayaç artmaz."""
    test_tarihi = date(2026, 11, 2)

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.talep_ac(
            "  ",
            [
                {
                    "malzeme_adi": "Defter",
                    "miktar": Decimal("10"),
                    "birim": "adet",
                    "kategori": "SARF",
                },
            ],
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "17a"
    assert servis.talepler == {}


def test_onayli_talep_yeniden_onaylanmaz(servis, onayli_talep_kur):
    """H4 — onaylı talep yeniden onaylanmaz (18b, T3)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.talep_onayla("TLP-0001", tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "18b"


def test_onayli_talep_icin_iki_tedarikciden_teklif_alinir(servis, onayli_talep_kur):
    """I1 — onaylı talep için iki tedarikçiden teklif: ikisi de ACIK (T4).

    Bağlı kalemde malzeme, birim ve kategori talepten kopyalanır (B6).
    """
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    abc_teklifi = servis.teklif_kaydet(
        "TED-0001",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("12"),
            },
        ],
        tedarikci_teklif_no="ABC-T1",
        tarih=test_tarihi,
    )
    xyz_teklifi = servis.teklif_kaydet(
        "TED-0002",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("11"),
            },
        ],
        tarih=test_tarihi,
    )

    assert abc_teklifi.teklif_no == "TKL-0001"
    assert xyz_teklifi.teklif_no == "TKL-0002"
    assert abc_teklifi.durum == "ACIK"
    assert xyz_teklifi.durum == "ACIK"
    assert abc_teklifi.teklif_kalemleri[0].malzeme_adi == "Defter"
    assert abc_teklifi.teklif_kalemleri[0].kategori == "SARF"
    assert abc_teklifi.genel_toplam() == Decimal("120")
    assert xyz_teklifi.genel_toplam() == Decimal("110")


def test_taslak_taleple_teklif_acilmaz(servis):
    """I2 — TASLAK talepten teklif açılmaz (19b, K2)."""
    test_tarihi = date(2026, 11, 2)
    servis.talep_ac(
        "Muhasebe",
        [
            {
                "malzeme_adi": "Defter",
                "miktar": Decimal("10"),
                "birim": "adet",
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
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
    assert hata_bilgisi.value.kod == "19b"
    assert servis.teklifler == {}


def test_yarim_talep_bagiyla_teklif_olusmaz(servis, onayli_talep_kur):
    """I3 — bağ yarım (talep_no var, talep_kalem_no yok): 19d (E120)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.teklif_kaydet(
            "TED-0001",
            [
                {
                    "talep_no": "TLP-0001",
                    "miktar": Decimal("10"),
                    "birim_fiyat": Decimal("12"),
                },
            ],
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "19d"


def test_reddedilen_tekliften_siparis_acilmaz(servis, onayli_talep_kur):
    """I4 — reddedilen tekliften sipariş açılmaz (20b, E122)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    kaydedilen_teklif = servis.teklif_kaydet(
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
    servis.teklif_reddet(
        kaydedilen_teklif.teklif_no, "DAHA_IYI_TEKLIF_VAR", tarih=test_tarihi
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.tekliften_siparis_ac(kaydedilen_teklif.teklif_no, tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "20b"
    assert kaydedilen_teklif.durum == "REDDEDILDI"


def test_tekliften_siparis_kalem_fiyat_ve_baglari_kopyalar(servis, onayli_talep_kur):
    """J1 — tekliften sipariş: kalemler, fiyatlar ve bağlar kopyalanır (K1, R4).

    Teklif "siparişe dönüştü" sayılır; bu bir durum değil, hesaplanır.
    """
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    kaydedilen_teklif = servis.teklif_kaydet(
        "TED-0002",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("11"),
                "iskonto_turu": "ORAN",
                "iskonto_degeri": Decimal("5"),
            },
        ],
        tarih=test_tarihi,
    )

    yeni_siparis = servis.tekliften_siparis_ac(
        kaydedilen_teklif.teklif_no, tarih=test_tarihi
    )
    siparis_kalemi = yeni_siparis.siparis_kalemleri[0]

    assert yeni_siparis.siparis_no == "SAS-0006"
    assert yeni_siparis.durum == "TASLAK"
    assert yeni_siparis.tedarikci_kodu == "TED-0002"
    assert siparis_kalemi.malzeme_adi == "Defter"
    assert siparis_kalemi.birim_fiyat == Decimal("11")
    assert siparis_kalemi.iskonto_degeri == Decimal("5")
    assert siparis_kalemi.talep_no == "TLP-0001"
    assert siparis_kalemi.talep_kalem_no == 10
    assert siparis_kalemi.teklif_no == "TKL-0001"
    assert siparis_kalemi.teklif_kalem_no == 10
    assert servis.teklif_siparise_donustu_mu("TKL-0001") is True
    assert kaydedilen_teklif.durum == "ACIK"


def test_ayni_talep_kalemi_icin_ikinci_tekliften_siparis_acilmaz(
    servis, onayli_talep_kur
):
    """J2 — aynı talep kalemi için ikinci tekliften sipariş: 20c (K3)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)
    for tedarikci_kodu in ["TED-0001", "TED-0002"]:
        servis.teklif_kaydet(
            tedarikci_kodu,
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
        servis.tekliften_siparis_ac("TKL-0002", tarih=test_tarihi)
    assert hata_bilgisi.value.kod == "20c"
    assert servis.teklif_siparise_donustu_mu("TKL-0002") is False


def test_talepten_dogrudan_sipariste_baglar_kalemde_durur(servis, onayli_talep_kur):
    """J3 — talepten doğrudan sipariş: bağlar sipariş kaleminde (E120)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    yeni_siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 20,
                "miktar": Decimal("2"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
    )
    siparis_kalemi = yeni_siparis.siparis_kalemleri[0]

    assert siparis_kalemi.malzeme_adi == "Toner"
    assert siparis_kalemi.birim == "adet"
    assert siparis_kalemi.talep_no == "TLP-0001"
    assert siparis_kalemi.talep_kalem_no == 20
    assert siparis_kalemi.teklif_no is None


def test_talep_kalemleri_farkli_tedarikcilere_bolunebilir(servis, onayli_talep_kur):
    """J4 — talebi bölme: kalem 10 → ABC, kalem 20 → XYZ (E120)."""
    test_tarihi = date(2026, 11, 2)
    onayli_talep_kur(servis, test_tarihi)

    abc_siparisi = servis.siparis_ac(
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
    xyz_siparisi = servis.siparis_ac(
        "TED-0002",
        [
            {
                "talep_no": "TLP-0001",
                "talep_kalem_no": 20,
                "miktar": Decimal("2"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tarih=test_tarihi,
    )

    assert abc_siparisi.siparis_kalemleri[0].talep_kalem_no == 10
    assert xyz_siparisi.siparis_kalemleri[0].talep_kalem_no == 20
    assert abc_siparisi.siparis_kalemleri[0].malzeme_adi == "Defter"
    assert xyz_siparisi.siparis_kalemleri[0].malzeme_adi == "Toner"


def test_siparis_iptal_edilince_teklif_ve_talep_kalemi_serbest_kalir(
    servis, onayli_talep_kur
):
    """J5 — sipariş iptal edilince teklif yeniden açık, talep kalemi serbest (R4)."""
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
    ilk_siparis = servis.tekliften_siparis_ac("TKL-0001", tarih=test_tarihi)

    servis.siparis_iptal_et(ilk_siparis.siparis_no, "VAZGECILDI", tarih=test_tarihi)
    ikinci_siparis = servis.tekliften_siparis_ac("TKL-0001", tarih=test_tarihi)

    assert servis.teklif_siparise_donustu_mu("TKL-0001") is True
    assert ilk_siparis.iptal_bilgisi.iptal_edildi is True
    assert ikinci_siparis.siparis_no == "SAS-0007"
    assert ikinci_siparis.siparis_kalemleri[0].talep_kalem_no == 10


def test_talepten_odemeye_uctan_uca_akis(servis, onayli_talep_kur):
    """J6 — uçtan uca: talep → teklif → sipariş → mal kabul → fatura → ödeme.

    Her adım doğru; ödemeden sonra kalan borç 0 (E120-E123).
    """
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
    yeni_siparis = servis.tekliften_siparis_ac("TKL-0001", tarih=test_tarihi)
    servis.siparis_onayla(yeni_siparis.siparis_no)
    servis.mal_kabul_kaydet(
        yeni_siparis.siparis_no,
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        yeni_siparis.siparis_no,
        "F-2001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("12"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    kaydedilen_odeme = servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": kaydedilen_fatura.fatura_no, "tutar": Decimal("120")},
        ],
        "HAVALE_EFT",
        tarih=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_odeme.odeme_no == "ODM-0001"
    assert kaydedilen_odeme.toplam() == Decimal("120")
    assert servis.fatura_kalan_borc(kaydedilen_fatura.fatura_no) == Decimal("0")
    assert servis.odeme_bekleyen_faturalari_listele() == []
