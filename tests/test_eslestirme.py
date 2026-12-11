"""Üçlü eşleştirme testleri: A (akış: onay, bloke, serbest, ret) ve B (fiyat
toleransı) senaryoları, bloke nedeni ayrıntısı (G3).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

import pytest

from satin_alma.modeller import ToleransKopyasi


def test_tam_eslesmede_fatura_onaylanir(servis):
    """A1 — tam eşleşme: sipariş = mal kabul = fatura, fatura onaylanır.

    SAS-0001'e tam miktarda mal kabul (10 / 4) ve sipariş fiyatlarıyla
    fatura F-1001 (10 × 100, 4 × 250) kaydedilir. Fatura ONAYLANDI olmalı,
    bloke nedeni olmamalı; her kalem MKB-0001'den kendi miktarı kadar
    kapanmalı (E5, E41).
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        siparis_no="SAS-0001",
        kalemler=[
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )

    kaydedilen_fatura = servis.fatura_kaydet(
        siparis_no="SAS-0001",
        tedarikci_fatura_no="F-1001",
        kalemler=[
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

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []
    assert (
        kaydedilen_fatura.fatura_kalemleri[0].mal_kabul_dagitimi[0].mal_kabul_no
        == "MKB-0001"
    )
    assert kaydedilen_fatura.fatura_kalemleri[0].mal_kabul_dagitimi[
        0
    ].miktar == Decimal("10")
    assert (
        kaydedilen_fatura.fatura_kalemleri[1].mal_kabul_dagitimi[0].mal_kabul_no
        == "MKB-0001"
    )
    assert kaydedilen_fatura.fatura_kalemleri[1].mal_kabul_dagitimi[
        0
    ].miktar == Decimal("4")


def test_fiyat_yuksekse_fatura_bloke_olur(servis):
    """A2 — fiyat yüksek: k10 103 TL faturalanır, bütün fatura bloke olur.

    SAS-0001'e tam mal kabul (10 / 4), fatura k10 10 × 103, k20 4 × 250.
    İzin 2 TL (YUZDE); k10 FIYAT_YUKSEK, k20 sorunsuz ama tek kalem bütün
    faturayı bloke eder; neden kodu sadece k10'dan gelir (E5, E29).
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

    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK"]


def test_faturalanan_kabulden_fazlaysa_miktar_fazla_bulgusu_cikar(servis):
    """A3 — miktar fazla: 8 kabul edildi, 10 faturalandı → MIKTAR_FAZLA (E25, R1)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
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

    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["MIKTAR_FAZLA"]


def test_bloke_fatura_gerekceyle_serbest_birakilir(servis):
    """A4 — BLOKE → SERBEST: gerekçeyle serbest bırakılır, iz kalır (E36).

    A2'nin adımları (k10 10 × 103 → FIYAT_YUKSEK) kurulur, fatura
    FIYAT_FARKI_ONAYLANDI gerekçesiyle serbest bırakılır. serbest_birak
    değer döndürmez; aynı fatura nesnesinin alanlarına bakılır (E113).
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

    servis.serbest_birak(
        kaydedilen_fatura.fatura_no, "FIYAT_FARKI_ONAYLANDI", tarih=test_tarihi
    )

    assert kaydedilen_fatura.durum == "SERBEST"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK"]
    assert kaydedilen_fatura.karar_gerekcesi == "FIYAT_FARKI_ONAYLANDI"
    assert kaydedilen_fatura.karar_tarihi == test_tarihi


def test_reddedilen_fatura_aktif_sayilmaz_yeni_fatura_girilir(servis):
    """A5 — BLOKE → REDDEDILDI → yeni fatura: reddedilen aktif sayılmaz (E27).

    A2 kurulur, FTR-0001 FIYAT_HATALI gerekçesiyle reddedilir. Tedarikçi
    doğru fiyatla yeni fatura (F-1002) keser; 5c engellemez, ONAYLANDI.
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
    reddedilen_fatura = servis.fatura_kaydet(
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

    servis.reddet(reddedilen_fatura.fatura_no, "FIYAT_HATALI", tarih=test_tarihi)
    yeni_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1002",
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

    assert reddedilen_fatura.durum == "REDDEDILDI"
    assert reddedilen_fatura.karar_gerekcesi == "FIYAT_HATALI"
    assert yeni_fatura.durum == "ONAYLANDI"
    assert yeni_fatura.bloke_neden_kodlari == []


def test_once_gelen_fatura_mal_gelince_kendiliginden_onaylanir(servis):
    """A6 — fatura önce gelir: önce bekler, mal gelince kendiliğinden onaylanır.

    SAS-0001'e mal kabulsüz fatura F-1001 (10 × 100, 4 × 250) kaydedilir;
    ESLESME_BEKLIYOR olmalı. Mal kabul (10 / 4) kaydedilince servis bekleyen
    faturayı kendisi eşleştirir: fatura ONAYLANDI olur ve mal kabul sonucu
    onu eşleşen faturalarda bildirir (E18, R2).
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

    assert kaydedilen_fatura.durum == "ESLESME_BEKLIYOR"
    assert kaydedilen_fatura.bloke_neden_kodlari == []

    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []
    assert mal_kabul_sonucu.eslesen_faturalar == [kaydedilen_fatura.fatura_no]


@pytest.mark.parametrize(
    ("fatura_fiyati", "beklenen_durum", "beklenen_nedenler"),
    [
        pytest.param(Decimal("102.00"), "ONAYLANDI", [], id="B1-tam-sinirda-gecer"),
        pytest.param(
            Decimal("102.01"), "BLOKE", ["FIYAT_YUKSEK"], id="B2-1-kurus-ustu"
        ),
        pytest.param(Decimal("97.99"), "BLOKE", ["FIYAT_DUSUK"], id="B3-dusuk-fiyat"),
    ],
)
def test_fiyat_toleransi_sinirlari(
    servis, fatura_fiyati, beklenen_durum, beklenen_nedenler
):
    """B1-B3 — fiyat toleransının sınırları: izin 2 TL (E29, E33, E39).

    Sipariş net fiyatı 100, SARF üst / alt sınır 2 TL. B1: tam sınırda
    (102,00) geçer, sınır dahildir. B2: 1 kuruş üstü (102,01) FIYAT_YUKSEK.
    B3: alt sınırın altı (97,99) FIYAT_DUSUK.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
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
                "birim_fiyat": fatura_fiyati,
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == beklenen_durum
    assert kaydedilen_fatura.bloke_neden_kodlari == beklenen_nedenler


def test_kucuk_fark_esiginin_altindaki_fark_yok_sayilir(servis):
    """B4 — küçük fark eşiği kurtarır: net 0,45, fatura 0,46 (E40).

    Yüzde izni 0,009; eşik 10 TL ÷ 1.000 = 0,01 → izin 0,01, onaylanır.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0004",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("1000")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0004",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("1000"),
                "birim_fiyat": Decimal("0.46"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []


def test_tl_tavani_yuzdeden_kucukse_izni_belirler(servis):
    """B5 — TL tavanı belirler: izin 50 TL ÷ 5 = 10, fatura 10.011 (E33)."""
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0003",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("5")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0003",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("5"),
                "birim_fiyat": Decimal("10011"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK"]


def test_tanimsiz_alt_sinirda_dusuk_fiyata_bakilmaz(servis):
    """B6 — tanımsız sınır: fiyat alt sınırı boşsa alta bakılmaz.

    SARF test toleransı, fiyat alt sınırının iki sınırı boş (None).
    100 TL'lik kaleme 90 TL fatura gelir; onaylanır (E29, Karar 2c).
    """
    test_tarihi = date(2026, 11, 2)
    alt_siniri_bos_tolerans = ToleransKopyasi(
        fazla_teslimat_yuzde=Decimal("10"),
        fazla_teslimat_tl=Decimal("500"),
        asiri_sinir_yuzde=Decimal("30"),
        asiri_sinir_tl=Decimal("2000"),
        fiyat_ust_yuzde=Decimal("2"),
        fiyat_ust_tl=Decimal("100"),
        fiyat_alt_yuzde=None,
        fiyat_alt_tl=None,
        kucuk_fark_esigi=Decimal("10"),
    )
    siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_adi": "A4 kağıt",
                "miktar": Decimal("10"),
                "birim": "adet",
                "birim_fiyat": Decimal("100"),
                "kategori": "SARF",
            },
        ],
        tolerans=alt_siniri_bos_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)
    servis.mal_kabul_kaydet(
        siparis.siparis_no,
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        siparis.siparis_no,
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("90"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []


def test_fiyatlar_iskonto_dusulmus_net_fiyatla_karsilastirilir(servis):
    """B7 — net fiyat karşılaştırması: sipariş 0,50 − %10 = 0,45 (E30).

    Fatura iskontosuz 0,45; net fiyatlar eşit, onaylanır.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0004",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("1000")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0004",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("1000"),
                "birim_fiyat": Decimal("0.45"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.bloke_neden_kodlari == []


def test_ayar_degisse_de_siparisteki_tolerans_kopyasi_gecer(servis):
    """B8 — ayar değişti, eski sipariş: kalemdeki tolerans kopyası geçer.

    SAS-0001 %2 kopyayla açıldı; fatura 101,50 onaylanır. Aynı fatura,
    üst sınırı %1'e indirilmiş yeni bir siparişte bloke olur (Karar 1b, E47).
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
        ],
        tarih=test_tarihi,
    )
    eski_fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("101.50"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    yeni_tolerans = ToleransKopyasi(
        fazla_teslimat_yuzde=Decimal("10"),
        fazla_teslimat_tl=Decimal("500"),
        asiri_sinir_yuzde=Decimal("30"),
        asiri_sinir_tl=Decimal("2000"),
        fiyat_ust_yuzde=Decimal("1"),
        fiyat_ust_tl=Decimal("100"),
        fiyat_alt_yuzde=Decimal("2"),
        fiyat_alt_tl=Decimal("100"),
        kucuk_fark_esigi=Decimal("10"),
    )
    yeni_siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_adi": "A4 kağıt",
                "miktar": Decimal("10"),
                "birim": "adet",
                "birim_fiyat": Decimal("100"),
                "kategori": "SARF",
            },
        ],
        tolerans=yeni_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(yeni_siparis.siparis_no)
    servis.mal_kabul_kaydet(
        yeni_siparis.siparis_no,
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
        ],
        tarih=test_tarihi,
    )
    yeni_fatura = servis.fatura_kaydet(
        yeni_siparis.siparis_no,
        "F-1002",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("101.50"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert eski_fatura.durum == "ONAYLANDI"
    assert yeni_fatura.durum == "BLOKE"
    assert yeni_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK"]


def test_kalem_fiyatlari_yer_degistirirse_fatura_bloke_olur(servis):
    """B9 — kalem yer değiştirme: k10 250, k20 100 faturalanır (E29)."""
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
                "birim_fiyat": Decimal("250"),
            },
            {
                "siparis_kalem_no": 20,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("100"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK", "FIYAT_DUSUK"]


def test_tutar_iskontodan_sonra_tek_kez_yuvarlanir(servis):
    """B10 — tek yuvarlama: 3 × 33,33, ORAN %7 → tutar 92,99 (E35).

    Ara yuvarlama yapılsaydı 93,00 çıkardı.
    """
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0005",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("3")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        "SAS-0005",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("3"),
                "birim_fiyat": Decimal("33.33"),
                "iskonto_turu": "ORAN",
                "iskonto_degeri": Decimal("7"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "ONAYLANDI"
    assert kaydedilen_fatura.fatura_kalemleri[0].tutar() == Decimal("92.99")


def test_sifir_alt_sinir_hic_izin_yok_demektir(servis):
    """B11 — alt sınır 0 ≠ tanımsız: 0 hiç izin yok demektir.

    STRATEJIK test toleransı, fiyat alt sınırı %0 ve 0 TL. İzin küçük fark
    eşiğine çıkar (10 ÷ 5 = 2); 9.997 < 9.998 → FIYAT_DUSUK. Alt sınır
    tanımsız olsaydı onaylanırdı (B6) (E29, E40, Karar 2c).
    """
    test_tarihi = date(2026, 11, 2)
    sifir_alt_tolerans = ToleransKopyasi(
        fazla_teslimat_yuzde=Decimal("2"),
        fazla_teslimat_tl=Decimal("1000"),
        asiri_sinir_yuzde=Decimal("5"),
        asiri_sinir_tl=Decimal("5000"),
        fiyat_ust_yuzde=Decimal("1"),
        fiyat_ust_tl=Decimal("50"),
        fiyat_alt_yuzde=Decimal("0"),
        fiyat_alt_tl=Decimal("0"),
        kucuk_fark_esigi=Decimal("10"),
    )
    siparis = servis.siparis_ac(
        "TED-0002",
        [
            {
                "malzeme_adi": "Dizüstü bilgisayar",
                "miktar": Decimal("5"),
                "birim": "adet",
                "birim_fiyat": Decimal("10000"),
                "kategori": "STRATEJIK",
            },
        ],
        tolerans=sifir_alt_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)
    servis.mal_kabul_kaydet(
        siparis.siparis_no,
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("5")},
        ],
        tarih=test_tarihi,
    )
    kaydedilen_fatura = servis.fatura_kaydet(
        siparis.siparis_no,
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("5"),
                "birim_fiyat": Decimal("9997"),
            },
        ],
        tarih=test_tarihi,
        belge_tarihi=test_tarihi,
    )

    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_DUSUK"]


def test_bloke_nedeni_ayrintisi_faturayi_degistirmez(servis):
    """G3 — bloke nedeni ayrıntısı: Bulgu yeniden hesaplanır, fatura değişmez (E63).

    A2 kurulur. Ayrıntıda tek Bulgu var: k10, beklenen 100, gerçekleşen
    103, izin 2 (YUZDE), FIYAT_YUKSEK; k20'de Bulgu yok.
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

    ayrinti = servis.fatura_ayrintisini_hesapla(kaydedilen_fatura.fatura_no)
    bulgular = ayrinti.bulgular()

    assert len(bulgular) == 1
    assert bulgular[0].kalem_no == 10
    assert bulgular[0].neden_kodu == "FIYAT_YUKSEK"
    assert bulgular[0].beklenen == Decimal("100")
    assert bulgular[0].gerceklesen == Decimal("103")
    assert bulgular[0].izin_verilen_sapma == Decimal("2")
    assert bulgular[0].belirleyici_sinir == "YUZDE"
    assert ayrinti.kalem_sonuclari[1].bulgular == []
    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["FIYAT_YUKSEK"]
