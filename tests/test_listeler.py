"""Liste testleri: G1-G2 (bekleyen faturalar, karantinadakiler).

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import KarantinaNedeni
from satin_alma.modeller import NedenliMiktar


def test_bekleyen_faturalar_listesi_mal_gelince_bosalir(servis):
    """G1 — bekleyen faturalar: fatura önce listede, mal gelince çıkar (İlke 10).

    Kaynak: E18.
    A6 akışı: mal kabulsüz fatura bekleyenlerde; mal kabulden sonra
    kendiliğinden eşleşir ve listeden çıkar.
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

    assert servis.bekleyen_faturalari_listele() == [kaydedilen_fatura]

    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )

    assert servis.bekleyen_faturalari_listele() == []


def test_karantinadakiler_listesi_kalan_miktari_gosterir(tmp_path, servis_kur):
    """G2 — karantinadakiler: C2'de 1 KARAR_BEKLIYOR, C7'den sonra kalan 1.

    Kaynak: Parça 5 Karar 8.
    İki ayrı akış, iki ayrı geçici dosya: C2 (12 gelir) ve C7 (C4 + İADE 3).
    C7'de karar önce IADE_BEKLIYOR'dan düşülür: 2 IADE + 1 KARAR → kalan
    1 KARAR_BEKLIYOR.
    """
    test_tarihi = date(2026, 11, 2)
    servis_c2 = servis_kur(tmp_path / "c2.json")
    servis_c2.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("12")},
        ],
        tarih=test_tarihi,
    )
    karantina_satiri = servis_c2.karantinadakileri_listele()[0]

    assert karantina_satiri.mal_kabul_no == "MKB-0001"
    assert karantina_satiri.mal_kabul_kalem_no == 10
    assert karantina_satiri.kalanlar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("1")),
    ]

    servis_c7 = servis_kur(tmp_path / "c7.json")
    mal_kabul_sonucu = servis_c7.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("15")},
        ],
        tir_kapida=False,
        tarih=test_tarihi,
    )
    servis_c7.karantina_karari_ver(
        mal_kabul_sonucu.mal_kabul.mal_kabul_no,
        10,
        "IADE",
        Decimal("3"),
        "FAZLA_KABUL_EDILMEDI",
        tarih=test_tarihi,
    )
    karantina_satiri = servis_c7.karantinadakileri_listele()[0]

    assert karantina_satiri.kalanlar == [
        NedenliMiktar(neden=KarantinaNedeni.KARAR_BEKLIYOR, miktar=Decimal("1")),
    ]
    assert karantina_satiri.kalan_miktar() == Decimal("1")
