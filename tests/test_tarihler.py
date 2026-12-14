"""Tarihler paketi testleri (v2b, E155-E157, E165-E167).

Saat (tek an, gece yarısı), oluşturma zamanı, belge tarihi kuralları
(4j, 4k, 5j, 5l, 17b, 19g, 19h, 20j), vade (5k) ve yaşlandırma. Servis fixture'ı
SabitSaat ile kurulur: başlangıç 02.11.2026 09:00 İstanbul (06:00 UTC);
ortak siparişler (SAS-0001 … SAS-0005) bu günde kayıtlı.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from satin_alma.ayarlar import AZAMI_VADE_GUN, VARSAYILAN_VADE_GUN
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.servis import SatinAlmaServisi, yaslandirma_dilimi
from satin_alma.tarihler import tarihe_cevir, tarihi_yaz

TALEP_KALEMI = {
    "malzeme_adi": "Defter",
    "miktar": Decimal("10"),
    "birim": "adet",
    "kategori": "SARF",
}
TEKLIF_KALEMI = {
    "malzeme_adi": "Defter",
    "miktar": Decimal("10"),
    "birim": "adet",
    "kategori": "SARF",
    "birim_fiyat": Decimal("12"),
}
SAS1_FATURA_KALEMI = {
    "siparis_kalem_no": 10,
    "miktar": Decimal("10"),
    "birim_fiyat": Decimal("100"),
}
SAS1_MAL_KABUL_KALEMI = {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")}


def test_islemdeki_butun_zamanlar_tek_andan_gelir(servis, saat):
    """E157 — kayıt tarihi ve oluşturma zamanı aynı andan türer."""
    saat.ileri_al(gun=5)

    talep = servis.talep_ac("Muhasebe", [TALEP_KALEMI])

    assert talep.olusturma_zamani == saat()
    assert talep.kayit_tarihi == date(2026, 11, 7)


def test_gece_yarisindan_sonra_kayit_tarihi_yerel_gune_gore(servis, saat):
    """E157 — UTC 21:00 İstanbul'da ertesi günün 00:00'ı; kayıt tarihi
    yerel güne göre yazılır, oluşturma zamanı UTC kalır."""
    saat.ileri_al(saat=15)

    talep = servis.talep_ac("Muhasebe", [TALEP_KALEMI])

    assert talep.olusturma_zamani == datetime(2026, 11, 2, 21, 0, tzinfo=UTC)
    assert talep.kayit_tarihi == date(2026, 11, 3)


def test_olusturma_zamani_utc_saklanir_kapat_ac_geri_gelir(servis, saat, veri_dosyasi):
    """E155 — oluşturma zamanı dosyaya zaman dilimli ISO metin olarak
    yazılır ve aynen geri okunur."""
    tedarikci = servis.tedarikci_ekle("Yeni Tedarikçi", vkn="10000000146")

    yeni_servis = SatinAlmaServisi(veri_dosyasi)

    assert yeni_servis.tedarikciler[tedarikci.tedarikci_kodu].olusturma_zamani == saat()
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    assert ham_veri["tedarikciler"][-1]["olusturma_zamani"] == (
        "2026-11-02T06:00:00+00:00"
    )


@pytest.mark.parametrize(
    ("belge_tarihi", "kayit_tarihi"),
    [
        (date(2026, 11, 3), None),
        (date(2026, 11, 5), date(2026, 11, 10)),
    ],
)
def test_fatura_tarihi_kayittan_ve_bugunden_ileri_olamaz_5j(
    servis, belge_tarihi, kayit_tarihi
):
    """5j — fatura tarihi kayıt tarihinden de bugünden de ileri olamaz;
    kayıt tarihi elle ileri verilse bile bugün sınırı geçerli (E167)."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.fatura_kaydet(
            "SAS-0001",
            "F-2001",
            [SAS1_FATURA_KALEMI],
            belge_tarihi=belge_tarihi,
            tarih=kayit_tarihi,
        )
    assert hata_bilgisi.value.kod == "5j"


def test_fatura_kayit_tarihi_siparisten_once_olamaz_5l(servis):
    """5l — fatura, siparişin kayıt gününden önce kaydedilemez."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.fatura_kaydet(
            "SAS-0001",
            "F-2001",
            [SAS1_FATURA_KALEMI],
            belge_tarihi=date(2026, 11, 1),
            tarih=date(2026, 11, 1),
        )
    assert hata_bilgisi.value.kod == "5l"


def test_vade_tarihi_fatura_tarihi_arti_vade_gunu(servis, saat):
    """E166 — vade = faturanın üstündeki tarih + vade günü: 01.12 + 30 =
    31.12; vade günü faturaya kopyalanır."""
    saat.ileri_al(gun=29)

    fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-2001",
        [SAS1_FATURA_KALEMI],
        belge_tarihi=date(2026, 12, 1),
        vade_gun=30,
    )

    assert fatura.vade_gun == 30
    assert fatura.vade_tarihi() == date(2026, 12, 31)


def test_vade_gunu_verilmezse_varsayilan_kullanilir(servis):
    """E166 — vade günü verilmezse ayarlardaki varsayılan (30) kopyalanır."""
    fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-2001",
        [SAS1_FATURA_KALEMI],
        belge_tarihi=date(2026, 11, 2),
    )

    assert fatura.vade_gun == VARSAYILAN_VADE_GUN
    assert fatura.vade_tarihi() == date(2026, 12, 2)


@pytest.mark.parametrize("vade_gun", [-1, AZAMI_VADE_GUN + 1, 3_000_000])
def test_vade_gunu_aralik_disi_5k(servis, vade_gun):
    """5k — vade günü 0 ile AZAMI_VADE_GUN arasında olmalı; büyük değer vade
    tarihini takvim dışına taşırdı (E171)."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.fatura_kaydet(
            "SAS-0001",
            "F-2001",
            [SAS1_FATURA_KALEMI],
            belge_tarihi=date(2026, 11, 2),
            vade_gun=vade_gun,
        )
    assert hata_bilgisi.value.kod == "5k"


def test_vade_gunu_sinirlari_kabul_edilir(servis):
    """5k — 0 (peşin) ve AZAMI_VADE_GUN sınırları kabul edilir."""
    fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-2001",
        [SAS1_FATURA_KALEMI],
        belge_tarihi=date(2026, 11, 2),
        vade_gun=AZAMI_VADE_GUN,
    )

    assert fatura.vade_tarihi() == date(2027, 11, 2)


def test_irsaliye_tarihi_verilmezse_kayit_tarihi_olur(servis):
    """E156 — irsaliye tarihi verilmezse kayıt tarihi olur; irsaliye
    numarası saklanır."""
    mal_kabul_sonucu = servis.mal_kabul_kaydet(
        "SAS-0001", [SAS1_MAL_KABUL_KALEMI], irsaliye_no="IRS-55"
    )

    mal_kabul = mal_kabul_sonucu.mal_kabul
    assert mal_kabul.belge_tarihi == mal_kabul.kayit_tarihi == date(2026, 11, 2)
    assert mal_kabul.irsaliye_no == "IRS-55"


def test_irsaliye_tarihi_ileri_olamaz_4j(servis):
    """4j — irsaliye tarihi kayıt tarihinden ve bugünden ileri olamaz."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.mal_kabul_kaydet(
            "SAS-0001", [SAS1_MAL_KABUL_KALEMI], belge_tarihi=date(2026, 11, 3)
        )
    assert hata_bilgisi.value.kod == "4j"


def test_mal_kabul_kayit_tarihi_siparisten_once_olamaz_4k(servis):
    """4k — mal kabul, siparişin kayıt gününden önce kaydedilemez."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.mal_kabul_kaydet(
            "SAS-0001", [SAS1_MAL_KABUL_KALEMI], tarih=date(2026, 11, 1)
        )
    assert hata_bilgisi.value.kod == "4k"


def test_teklif_tarihi_ileri_olamaz_19g(servis):
    """19g — tedarikçinin teklif tarihi bugünden ileri olamaz."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.teklif_kaydet(
            "TED-0001", [TEKLIF_KALEMI], belge_tarihi=date(2026, 11, 3)
        )
    assert hata_bilgisi.value.kod == "19g"


def test_gecerlilik_tarihi_kayittan_once_olamaz_19h(servis):
    """19h — teklifin geçerlilik tarihi kayıt tarihinden önce olamaz."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.teklif_kaydet(
            "TED-0001", [TEKLIF_KALEMI], gecerlilik_tarihi=date(2026, 11, 1)
        )
    assert hata_bilgisi.value.kod == "19h"


@pytest.mark.parametrize(("ilerleyen_gun", "dolmus_mu"), [(8, False), (9, True)])
def test_suresi_dolan_tekliften_siparis_acilamaz_20j(
    servis, saat, ilerleyen_gun, dolmus_mu
):
    """20j — geçerlilik günü dahil sipariş açılır, ertesi gün açılamaz
    (geçerlilik 10.11; 8 gün sonra 10.11, 9 gün sonra 11.11)."""
    teklif = servis.teklif_kaydet(
        "TED-0001", [TEKLIF_KALEMI], gecerlilik_tarihi=date(2026, 11, 10)
    )
    saat.ileri_al(gun=ilerleyen_gun)

    if dolmus_mu:
        with pytest.raises(IslemYapilamazError) as hata_bilgisi:
            servis.tekliften_siparis_ac(teklif.teklif_no)
        assert hata_bilgisi.value.kod == "20j"
    else:
        siparis = servis.tekliften_siparis_ac(teklif.teklif_no)
        assert siparis.kayit_tarihi == date(2026, 11, 10)


def test_istenen_teslim_tarihi_kayittan_once_olamaz_17b(servis):
    """17b — talepte istenen teslim tarihi kayıt tarihinden önce olamaz;
    geçerli tarih talep kalemine yazılır."""
    gecmis_tarihli = dict(TALEP_KALEMI, istenen_teslim_tarihi=date(2026, 11, 1))
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.talep_ac("Muhasebe", [gecmis_tarihli])
    assert hata_bilgisi.value.kod == "17b"

    gecerli = dict(TALEP_KALEMI, istenen_teslim_tarihi=date(2026, 11, 20))
    talep = servis.talep_ac("Muhasebe", [gecerli])
    assert talep.talep_kalemleri[0].istenen_teslim_tarihi == date(2026, 11, 20)


@pytest.mark.parametrize(
    ("gecikme_gun", "dilim"),
    [
        (None, "Vade bilinmiyor"),
        (-3, "Vadesi gelmedi"),
        (0, "Vadesi gelmedi"),
        (1, "1-30"),
        (30, "1-30"),
        (31, "31-60"),
        (75, "61-90"),
        (91, "90+"),
    ],
)
def test_yaslandirma_dilimi_gecikme_gunune_gore(gecikme_gun, dilim):
    """E167 — dilim sınırları dahil: 30 → 1-30, 31 → 31-60."""
    assert yaslandirma_dilimi(gecikme_gun) == dilim


def test_yaslandirma_vadesi_en_cok_gecen_ustte(servis, saat, sas1_faturasi_kur):
    """E167 — 02.11 tarihli, 30 gün vadeli fatura 02.12'de vadeye gelir;
    45 gün sonra (17.12) gecikme 15 gün, dilim 1-30; kalan borç tam tutar."""
    sas1_faturasi_kur(servis, date(2026, 11, 2))
    saat.ileri_al(gun=45)

    satirlar = servis.fatura_yaslandirma()

    assert len(satirlar) == 1
    assert satirlar[0].fatura_no == "FTR-0001"
    assert satirlar[0].vade_tarihi == date(2026, 12, 2)
    assert satirlar[0].gecikme_gun == 15
    assert satirlar[0].dilim == "1-30"
    assert satirlar[0].kalan_borc == Decimal("2000")


def test_eski_faturada_vade_bilinmiyor_dilimine_duser(servis, saat, sas1_faturasi_kur):
    """E155, E166 — dönüşümden gelen faturada belge tarihi yok; vade
    hesaplanamaz, satır "Vade bilinmiyor" diliminde kalır."""
    fatura = sas1_faturasi_kur(servis, date(2026, 11, 2))
    fatura.belge_tarihi = None

    satirlar = servis.fatura_yaslandirma()

    assert satirlar[0].vade_tarihi is None
    assert satirlar[0].gecikme_gun is None
    assert satirlar[0].dilim == "Vade bilinmiyor"


@pytest.mark.parametrize(
    ("metin", "beklenen"),
    [
        ("05.12.2026", date(2026, 12, 5)),
        (" 29.02.2028 ", date(2028, 2, 29)),
    ],
)
def test_tarihe_cevir_gecerli(metin, beklenen):
    """E164 — GG.AA.YYYY; baştaki ve sondaki boşluk atılır."""
    assert tarihe_cevir(metin) == beklenen


@pytest.mark.parametrize("metin", ["31.02.2026", "2026-12-05", "5/12/2026", ""])
def test_tarihe_cevir_gecersiz_28a(metin):
    """28a — takvimde olmayan gün ya da başka biçim geçersiz."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        tarihe_cevir(metin)
    assert hata_bilgisi.value.kod == "28a"


def test_tarihi_yaz():
    """E164 — ekranda GG.AA.YYYY; bilinmeyen tarih "—"."""
    assert tarihi_yaz(date(2026, 12, 5)) == "05.12.2026"
    assert tarihi_yaz(None) == "—"
