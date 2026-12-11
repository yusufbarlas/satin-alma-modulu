"""Mal kabul testleri: C senaryoları (fazla teslimat kovaları, karantina,
kapıda red, yuvarlama).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import KapidaRedNedeni, KarantinaNedeni
from satin_alma.modeller import NedenliMiktar


def test_tolerans_sinirindaki_fazla_teslimat_kabul_edilir(servis):
    """C1 — tam tolerans sınırında: 10 sipariş, 11 gelir, hepsi kabul (E25).

    SARF test toleransı %10 → izin 1 adet (YUZDE); sınır dahil olduğu için
    karantina ve kapıda red boş kalır. Kovalar saklanan mal kabul
    belgesinden, belirleyici sınır saklanmayan kova sonucundan okunur.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("11")},
        ],
        tarih=test_tarihi,
    )

    assert mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[
        0
    ].kabul_edilen_miktar == Decimal("11")
    assert mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0].karantinalar == []
    assert mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0].kapida_redler == []
    assert mal_kabul_sonucu.kova_sonuclari[10].belirleyici_sinir == "YUZDE"


def test_iki_esik_arasindaki_fazla_karantinaya_ayrilir(servis):
    """C2 — iki eşik arası: 12 gelir → kabul 11, karantina 1 KARAR_BEKLIYOR (E25).

    İzin 1 (%10), aşırı sınır 3 (%30); 1 fazlalık iznin üstünde, aşırı
    sınırın altında kalır.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("12")},
        ],
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("11")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("1")),
    ]
    assert mal_kabul_kalemi.kapida_redler == []


def test_asiri_sinir_ustu_tir_kapidaysa_kapida_reddedilir(servis):
    """C3 — aşırı sınır üstü, tır kapıda: üstteki 2 adet kapıda geri verilir (E25).

    15 gelir: kabul 11, karantina 2 KARAR_BEKLIYOR (11-13 arası),
    kapıda red 2 ASIRI_TESLIMAT (13'ün üstü).
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("15")},
        ],
        tir_kapida=True,
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("11")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("2")),
    ]
    assert mal_kabul_kalemi.kapida_redler == [
        NedenliMiktar(neden=KapidaRedNedeni.ASIRI_TESLIMAT, miktar=Decimal("2")),
    ]


def test_asiri_sinir_ustu_tir_gittiyse_iade_bekler(servis):
    """C4 — aşırı sınır üstü, tır gitti: üstteki 2 adet IADE_BEKLIYOR olur (E25).

    15 gelir: kabul 11, karantina 2 KARAR_BEKLIYOR + 2 IADE_BEKLIYOR;
    tır gittiği için kapıda red yok.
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
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("11")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("2")),
        NedenliMiktar(neden=KarantinaNedeni.IADE_BEKLIYOR, miktar=Decimal("2")),
    ]
    assert mal_kabul_kalemi.kapida_redler == []


def test_miktar_tavani_fazla_teslimati_belirler(servis):
    """C5 — miktar tavanı belirler: 1.000 sipariş, tavan 50 → kabul 1.050 (E48).

    Yüzde izni 100, TL izni 500 ÷ 0,45 ≈ 1.111; en küçüğü kalemdeki
    miktar tavanı 50. 1.080 gelir: 30'u karantinaya.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0004",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("1080")},
        ],
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("1050")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("30")),
    ]
    assert mal_kabul_sonucu.kova_sonuclari[10].belirleyici_sinir == "MIKTAR_TAVANI"


def test_kg_kaleminde_ondalik_miktar_korunur(servis):
    """C6 — kg kalemi: ondalık kalır, aşağı yuvarlanmaz (Karar 2c).

    100 kg sipariş, izin 10 kg; 112,5 kg gelir → kabul 110, karantina 2,5.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0002",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("112.5")},
        ],
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("110")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("2.5")),
    ]


def test_karantinada_kismi_iade_kalan_miktari_dusurur(servis):
    """C7 — karantina İADE (kısmi): kalan hesaplanır, belge değişmez.

    C4 kurulur (k10 gelen 15, tır gitti → kabul 11; karantina 2
    KARAR_BEKLIYOR + 2 IADE_BEKLIYOR = 4). 3'ü için İADE kararı verilir.
    Karar ayrı kayıttır; kalan 1 saklanmaz, karantinadakileri_listele
    hesaplar; mal kabul belgesinde karantina hâlâ 4 (Parça 5 Karar 6-7).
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

    karantina_karari = servis.karantina_karari_ver(
        mal_kabul_sonucu.mal_kabul.mal_kabul_no,
        10,
        "IADE",
        Decimal("3"),
        "FAZLA_KABUL_EDILMEDI",
        tarih=test_tarihi,
    )

    assert karantina_karari.miktar == Decimal("3")
    assert servis.karantinadakileri_listele()[0].kalan_miktar() == Decimal("1")
    assert mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[
        0
    ].karantina_miktari() == Decimal("4")


def test_asiri_sinira_esit_teslimatta_kapida_red_olmaz(servis):
    """C8 — aşırı sınırın tam üstünde: 13 gelir, kapıda red yok (E25).

    Aşırı sınır 3 dahildir: kabul 11, karantina 2 KARAR_BEKLIYOR,
    kapıda red boş.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("13")},
        ],
        tir_kapida=True,
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("11")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("2")),
    ]
    assert mal_kabul_kalemi.kapida_redler == []


def test_kapida_yanlis_urun_ve_fazla_fatura_bloke_eder(servis):
    """C9 — kapıda yanlış ürün + fazla fatura: kabul 8, fatura 10 → BLOKE (E25, R1).

    k10'a 10 gelir, 2'si yanlış ürün kapıda reddedilir (YANLIS_URUN).
    Fatura 10 adet keser: faturalanan 10 > kabul 8 → MIKTAR_FAZLA.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {
                "siparis_kalem_no": 10,
                "gelen_miktar": Decimal("10"),
                "yanlis_urun_miktari": Decimal("2"),
            },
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
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[0]

    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("8")
    assert mal_kabul_kalemi.kapida_redler == [
        NedenliMiktar(neden=KapidaRedNedeni.YANLIS_URUN, miktar=Decimal("2")),
    ]
    assert kaydedilen_fatura.durum == "BLOKE"
    assert kaydedilen_fatura.bloke_neden_kodlari == ["MIKTAR_FAZLA"]


def test_adet_kaleminde_tolerans_asagi_yuvarlanir(servis):
    """C10 — adette aşağı yuvarlama: 4 adet sipariş, 5 gelir (Karar 2c).

    k20 izni 0,4 → 0, aşırı sınır 1,2 → 1 (adet aşağı yuvarlanır):
    kabul 4, karantina 1 KARAR_BEKLIYOR. k20 mal kabulün 2. satırıdır.
    """
    test_tarihi = date(2026, 11, 2)
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("5")},
        ],
        tarih=test_tarihi,
    )
    mal_kabul_kalemi = mal_kabul_sonucu.mal_kabul.mal_kabul_kalemleri[1]

    assert mal_kabul_kalemi.siparis_kalem_no == 20
    assert mal_kabul_kalemi.kabul_edilen_miktar == Decimal("4")
    assert mal_kabul_kalemi.karantinalar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("1")),
    ]
    assert mal_kabul_kalemi.kapida_redler == []
