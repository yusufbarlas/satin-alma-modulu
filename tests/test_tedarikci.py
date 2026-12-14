"""Tedarikçi kartı testleri (v2b Paket 2, E173, E174).

VKN / TCKN doğrulaması (1b, 1c), mükerrer VKN (1d), kart vadesi (1e),
benzer ad uyarısı, kart güncelleme ve irtibat kişisi (1f, 1g, 29a),
bloke / pasif (29b, 29c, 2h, 19i, 5m), vade kopyası (kart → sipariş →
fatura), faturada VKN beyanı (5n).
Başlangıç verisinde TED-0001 (ABC Kırtasiye, VKN 1234567890) ve TED-0002
(XYZ Bilişim, VKN 4840847211) vardır.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from satin_alma.ayarlar import VARSAYILAN_VADE_GUN
from satin_alma.hatalar import (
    GecersizGirisError,
    IslemYapilamazError,
    KayitBulunamadiError,
)
from satin_alma.modeller import IrtibatKisisi, TedarikciDurumu
from satin_alma.servis import SatinAlmaServisi
from satin_alma.vergi_no import vergi_no_dogrula

# Testlerin ortak verisi: tek kalemli talepsiz sipariş kalemi ve sabit gün
KALEM = {
    "malzeme_adi": "A4 kağıt",
    "miktar": Decimal("1"),
    "birim": "adet",
    "birim_fiyat": Decimal("100"),
    "kategori": "SARF",
}
TEST_TARIHI = date(2026, 11, 2)


@pytest.mark.parametrize(
    ("girdi", "beklenen"),
    [
        ("4840847211", "4840847211"),  # VKN
        ("1234567890", "1234567890"),  # VKN
        (" 484 084 7211 ", "4840847211"),  # boşluklar silinir
        ("10000000146", "10000000146"),  # TCKN
        ("12345678950", "12345678950"),  # TCKN
    ],
)
def test_gecerli_vergi_numarasi_temiz_haliyle_doner(girdi, beklenen):
    """1b / 1c — geçerli VKN ve TCKN boşluksuz döner."""
    assert vergi_no_dogrula(girdi) == beklenen


@pytest.mark.parametrize(
    ("girdi", "kod"),
    [
        ("", "1b"),
        ("12345", "1b"),  # kısa
        ("123456789012", "1b"),  # uzun
        ("48408472ab", "1b"),  # harf
        ("4840847212", "1c"),  # VKN kontrol hanesi
        ("10000000147", "1c"),  # TCKN 11. hane
        ("10000000156", "1c"),  # TCKN 10. hane
        ("01234567890", "1c"),  # TCKN 0 ile başlayamaz
    ],
)
def test_gecersiz_vergi_numarasi_reddedilir(girdi, kod):
    """1b biçim, 1c kontrol hanesi."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        vergi_no_dogrula(girdi)
    assert hata_bilgisi.value.kod == kod


def test_tedarikci_vkn_ve_varsayilan_vadeyle_eklenir(servis):
    """E173 — yeni kartta VKN temiz saklanır; vade verilmezse varsayılan."""
    tedarikci = servis.tedarikci_ekle("Yeni Ltd", vkn="100 000 001 46")

    assert tedarikci.tedarikci_kodu == "TED-0003"
    assert tedarikci.vkn == "10000000146"
    assert tedarikci.vade_gun == VARSAYILAN_VADE_GUN
    assert tedarikci.irtibat_kisileri == []


def test_ayni_vkn_ikinci_kartta_reddedilir_sayac_artmaz(servis):
    """1d — aynı VKN başka kartta varsa kayıt yok, numara harcanmaz."""
    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.tedarikci_ekle("ABC Kırtasiye Şube", vkn="1234567890")

    assert hata_bilgisi.value.kod == "1d"
    assert "TED-0001" in str(hata_bilgisi.value)
    assert servis.sayaclar["TED"] == 2


def test_gecersiz_vkn_ile_kart_acilmaz(servis):
    """1c — kontrol hanesi tutmayan VKN ile kart açılmaz."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.tedarikci_ekle("Yeni Ltd", vkn="4840847212")

    assert hata_bilgisi.value.kod == "1c"
    assert servis.sayaclar["TED"] == 2


@pytest.mark.parametrize("vade_gun", [-1, 366])
def test_kart_vadesi_aralik_disinda_reddedilir(servis, vade_gun):
    """1e — kart vadesi 0 ile 365 arasında olmalı (E171)."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.tedarikci_ekle("Yeni Ltd", vkn="10000000146", vade_gun=vade_gun)

    assert hata_bilgisi.value.kod == "1e"


@pytest.mark.parametrize("vade_gun", [0, 365])
def test_kart_vadesi_sinirlarda_kabul_edilir(servis, vade_gun):
    """1e — 0 (peşin) ve 365 sınırları kabul edilir."""
    tedarikci = servis.tedarikci_ekle("Yeni Ltd", vkn="10000000146", vade_gun=vade_gun)

    assert tedarikci.vade_gun == vade_gun


@pytest.mark.parametrize(
    ("ad", "benzer_sayisi"),
    [
        ("ABC Kırtasiye", 1),
        ("abc kırtasiye.", 1),  # harf ve noktalama farkı
        ("ABC-Kırtasiye", 1),
        ("ABC KIRTASİYE", 1),  # Türkçe büyük I ve İ
        ("ABC Kırtasiye Şube", 0),
    ],
)
def test_benzer_adli_tedarikciler_bulunur(servis, ad, benzer_sayisi):
    """E173 — ad karşılaştırması büyük-küçük harf ve noktalamayı yok sayar."""
    assert len(servis.benzer_adli_tedarikciler(ad)) == benzer_sayisi


def test_tedarikci_bulunamazsa_29a(servis):
    """29a — olmayan kart kodu."""
    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.tedarikci_bul("TED-0099")

    assert hata_bilgisi.value.kod == "29a"


def test_kart_guncellenir_verilmeyen_alan_degismez(servis):
    """E173 — ad ve vade değişir; verilmeyen firma adı ve VKN aynı kalır."""
    tedarikci = servis.tedarikci_guncelle(
        "TED-0001", tedarikci_adi=" ABC Kırtasiye A.Ş. ", vade_gun=60
    )

    assert tedarikci.tedarikci_adi == "ABC Kırtasiye A.Ş."
    assert tedarikci.vade_gun == 60
    assert tedarikci.vkn == "1234567890"


def test_eski_karta_vkn_eklenebilir_kendi_vknsi_mukerrer_sayilmaz(servis):
    """E173 — kart kendi VKN'siyle güncellenebilir (1d değil); dönüşümden
    gelen VKN'siz karta VKN yazılır."""
    servis.tedarikciler["TED-0001"].vkn = None  # eski kart gibi

    servis.tedarikci_guncelle("TED-0001", vkn="12345 67890")
    servis.tedarikci_guncelle("TED-0001", vkn="1234567890")

    assert servis.tedarikci_bul("TED-0001").vkn == "1234567890"


def test_guncellemede_baska_kartin_vknsi_reddedilir_hicbir_alan_degismez(servis):
    """1d — başka kartın VKN'si verilirse kayıt yok; aynı çağrıdaki ad da
    değişmez (önce kontrol, sonra yazma)."""
    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.tedarikci_guncelle("TED-0001", tedarikci_adi="Yeni Ad", vkn="4840847211")

    assert hata_bilgisi.value.kod == "1d"
    assert servis.tedarikci_bul("TED-0001").tedarikci_adi == "ABC Kırtasiye"


@pytest.mark.parametrize(
    ("alanlar", "kod"),
    [
        ({"tedarikci_adi": "  "}, "1a"),
        ({"vkn": "123"}, "1b"),
        ({"vade_gun": 400}, "1e"),
    ],
)
def test_guncellemede_gecersiz_alan_reddedilir(servis, alanlar, kod):
    """1a, 1b, 1e — güncellemede de eklemedeki kurallar geçerli."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.tedarikci_guncelle("TED-0001", **alanlar)

    assert hata_bilgisi.value.kod == kod


def test_irtibat_kisisi_eklenir_ve_diske_yazilir(servis, veri_dosyasi):
    """E173 — irtibat kişisi kartın listesine eklenir, kapat-aç sonrası durur."""
    servis.irtibat_kisisi_ekle(
        "TED-0001",
        " Ayşe ",
        "Yılmaz",
        telefon=" 0212 555 00 00 ",
        eposta="ayse@abc.com.tr",
    )
    servis.irtibat_kisisi_ekle("TED-0001", "Mehmet", "Kaya")

    kisiler = SatinAlmaServisi(veri_dosyasi).tedarikci_bul("TED-0001").irtibat_kisileri
    assert kisiler == [
        IrtibatKisisi("Ayşe", "Yılmaz", "0212 555 00 00", "ayse@abc.com.tr"),
        IrtibatKisisi("Mehmet", "Kaya", None, None),
    ]


@pytest.mark.parametrize(
    ("ad", "soyad", "eposta", "kod"),
    [
        ("", "Yılmaz", None, "1f"),
        ("Ayşe", " ", None, "1f"),
        ("Ayşe", "Yılmaz", "ayse.abc.com", "1g"),  # @ yok
        ("Ayşe", "Yılmaz", "@abc.com", "1g"),  # @ öncesi boş
        ("Ayşe", "Yılmaz", "ayse@abc", "1g"),  # alan adında nokta yok
    ],
)
def test_irtibat_kisisi_gecersiz_bilgiyle_eklenmez(servis, ad, soyad, eposta, kod):
    """1f ad / soyad boş, 1g e-posta biçimi."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.irtibat_kisisi_ekle("TED-0001", ad, soyad, eposta=eposta)

    assert hata_bilgisi.value.kod == kod
    assert servis.tedarikci_bul("TED-0001").irtibat_kisileri == []


@pytest.mark.parametrize(
    ("yol", "gerekceler"),
    [
        ([TedarikciDurumu.BLOKE], ["KALITE_SORUNU"]),
        ([TedarikciDurumu.PASIF], ["FAALIYET_DURDU"]),
        (
            [TedarikciDurumu.BLOKE, TedarikciDurumu.AKTIF],
            ["TESLIMAT_SORUNU", "SORUN_GIDERILDI"],
        ),
        (
            [TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF],
            ["ODEME_ANLASMAZLIGI", "MUKERRER_GIRIS"],
        ),
        (
            [TedarikciDurumu.PASIF, TedarikciDurumu.AKTIF],
            ["FAALIYET_DURDU", "SORUN_GIDERILDI"],
        ),
    ],
)
def test_izinli_durum_gecisleri(servis, yol, gerekceler):
    """E173 — izinli geçişler; son gerekçe kartta durur."""
    for yeni_durum, gerekce in zip(yol, gerekceler, strict=True):
        servis.tedarikci_durumu_degistir("TED-0001", yeni_durum, gerekce)

    tedarikci = servis.tedarikci_bul("TED-0001")
    assert tedarikci.durum == yol[-1]
    assert tedarikci.durum_gerekcesi == gerekceler[-1]


@pytest.mark.parametrize(
    ("ilk", "yeni"),
    [
        (None, TedarikciDurumu.AKTIF),  # zaten aktif
        (TedarikciDurumu.BLOKE, TedarikciDurumu.BLOKE),  # zaten bloke
        (TedarikciDurumu.PASIF, TedarikciDurumu.BLOKE),  # pasif bloke edilmez
    ],
)
def test_izinsiz_durum_gecisi_29b(servis, ilk, yeni):
    """29b — geçiş tablosunda olmayan değişiklik reddedilir."""
    if ilk is not None:
        servis.tedarikci_durumu_degistir("TED-0001", ilk, "DIGER", notu="deneme")

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.tedarikci_durumu_degistir("TED-0001", yeni, "DIGER", notu="deneme")

    assert hata_bilgisi.value.kod == "29b"


@pytest.mark.parametrize(
    ("gerekce", "notu"),
    [
        ("SORUN_GIDERILDI", None),  # blokeye izinli değil
        ("DIGER", None),  # not zorunlu
        ("DIGER", "  "),
    ],
)
def test_bloke_gerekcesi_izinsizse_29c_durum_degismez(servis, gerekce, notu):
    """29c — gerekçe hedef durumun listesinde değilse ya da DIGER notsuzsa."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.tedarikci_durumu_degistir(
            "TED-0001", TedarikciDurumu.BLOKE, gerekce, notu=notu
        )

    assert hata_bilgisi.value.kod == "29c"
    assert servis.tedarikci_bul("TED-0001").durum == TedarikciDurumu.AKTIF


def test_durum_degisikligi_olay_kaydina_yazilir(servis, veri_dosyasi):
    """E173 — durum değişikliğinin zamanı olaylar.jsonl'da (E143)."""
    servis.tedarikci_durumu_degistir("TED-0001", TedarikciDurumu.BLOKE, "KALITE_SORUNU")

    satirlar = (veri_dosyasi.parent / "olaylar.jsonl").read_text(encoding="utf-8")
    son_olay = json.loads(satirlar.splitlines()[-1])
    assert son_olay["olay"] == "DURUM_DEGISTI"
    assert son_olay["belge_turu"] == "tedarikci"
    assert son_olay["belge_no"] == "TED-0001"
    assert (son_olay["eski_durum"], son_olay["yeni_durum"]) == ("AKTIF", "BLOKE")


def test_bloke_tedarikciye_teklif_siparis_fatura_engellenir_mal_kabul_serbest(
    servis,
):
    """2h, 19i, 5m — bloke kart yeni teklif, sipariş ve fatura almaz; açık
    siparişin malı yine de kabul edilir (E38)."""
    servis.tedarikci_durumu_degistir("TED-0001", TedarikciDurumu.BLOKE, "KALITE_SORUNU")

    for islem, kod in [
        (lambda: servis.siparis_ac("TED-0001", [KALEM], tarih=TEST_TARIHI), "2h"),
        (lambda: servis.teklif_kaydet("TED-0001", [KALEM], tarih=TEST_TARIHI), "19i"),
    ]:
        with pytest.raises(IslemYapilamazError) as hata_bilgisi:
            islem()
        assert hata_bilgisi.value.kod == kod

    mal_kabul = servis.mal_kabul_kaydet(
        "SAS-0001",
        [{"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")}],
        tarih=TEST_TARIHI,
    )
    assert mal_kabul.mal_kabul.mal_kabul_no == "MKB-0001"

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.fatura_kaydet(
            "SAS-0001",
            "F-1",
            [
                {
                    "siparis_kalem_no": 10,
                    "miktar": Decimal("10"),
                    "birim_fiyat": Decimal("100"),
                }
            ],
            tarih=TEST_TARIHI,
            belge_tarihi=TEST_TARIHI,
        )
    assert hata_bilgisi.value.kod == "5m"
    assert servis.faturalar == {}


def test_pasif_tedarikciye_siparis_engellenir_fatura_serbest(servis, sas1_faturasi_kur):
    """2h — pasif kart yeni sipariş almaz; açık siparişin faturası kaydedilir."""
    servis.tedarikci_durumu_degistir(
        "TED-0001", TedarikciDurumu.PASIF, "FAALIYET_DURDU"
    )

    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.siparis_ac("TED-0001", [KALEM], tarih=TEST_TARIHI)
    assert hata_bilgisi.value.kod == "2h"

    fatura = sas1_faturasi_kur(servis, TEST_TARIHI)
    assert fatura.fatura_no == "FTR-0001"


def test_siparis_kart_vadesini_kopyalar_kart_degisse_de_degismez(servis):
    """E173 — vade kartdan siparişin başlığına kopyalanır; kart sonradan
    değişince açılmış sipariş aynı kalır (E59 kalıbı)."""
    servis.tedarikci_guncelle("TED-0001", vade_gun=45)
    siparis = servis.siparis_ac("TED-0001", [KALEM], tarih=TEST_TARIHI)

    servis.tedarikci_guncelle("TED-0001", vade_gun=90)

    assert servis.siparis_bul(siparis.siparis_no).vade_gun == 45
    assert servis.siparis_vadesi("TED-0001") == 90


def test_fatura_vadesi_verilmezse_siparisten_gelir(servis, sas1_faturasi_kur):
    """E173 — faturada vade boşsa siparişin vadesi kullanılır."""
    servis.siparis_bul("SAS-0001").vade_gun = 60

    fatura = sas1_faturasi_kur(servis, TEST_TARIHI)

    assert fatura.vade_gun == 60
    assert servis.fatura_vadesi("SAS-0001") == 60


def test_faturada_yazilan_vade_siparisin_onune_gecer(servis):
    """E173 — faturada vade yazıldıysa o kullanılır (tedarikçinin kâğıdı)."""
    servis.siparis_bul("SAS-0001").vade_gun = 60
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [{"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")}],
        tarih=TEST_TARIHI,
    )

    fatura = servis.fatura_kaydet(
        "SAS-0001",
        "F-1",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            }
        ],
        belge_tarihi=TEST_TARIHI,
        vade_gun=15,
        tarih=TEST_TARIHI,
    )

    assert fatura.vade_gun == 15


def test_vadesi_bilinmeyen_kart_ve_siparis_varsayilani_kullanir(servis):
    """E173 — dönüşümden gelen (vade None) kart ve sipariş için
    VARSAYILAN_VADE_GUN."""
    servis.tedarikciler["TED-0001"].vade_gun = None
    servis.siparis_bul("SAS-0001").vade_gun = None

    yeni = servis.siparis_ac("TED-0001", [KALEM], tarih=TEST_TARIHI)

    assert yeni.vade_gun == VARSAYILAN_VADE_GUN
    assert servis.fatura_vadesi("SAS-0001") == VARSAYILAN_VADE_GUN


def _sas1_faturasi_vknli(servis, tedarikci_vkn):
    """SAS-0001'e mal kabul + verilen VKN beyanıyla tek kalemli fatura."""
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [{"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")}],
        tarih=TEST_TARIHI,
    )
    return servis.fatura_kaydet(
        "SAS-0001",
        "F-1",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            }
        ],
        belge_tarihi=TEST_TARIHI,
        tarih=TEST_TARIHI,
        tedarikci_vkn=tedarikci_vkn,
    )


def test_faturadaki_vkn_kartla_ayniysa_kaydedilir(servis):
    """E173 — beyan kartla aynıysa fatura kaydedilir, beyan temiz saklanır."""
    fatura = _sas1_faturasi_vknli(servis, "12345 67890")

    assert fatura.tedarikci_vkn == "1234567890"


def test_faturadaki_vkn_kartla_farkliysa_5n_fatura_yok(servis):
    """5n — beyan başka firmanın VKN'siyse fatura kaydedilmez."""
    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        _sas1_faturasi_vknli(servis, "4840847211")

    assert hata_bilgisi.value.kod == "5n"
    assert servis.faturalar == {}


def test_faturadaki_vkn_gecersizse_1c(servis):
    """1c — beyanın kontrol hanesi tutmuyorsa kartla karşılaştırılmadan
    reddedilir."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        _sas1_faturasi_vknli(servis, "1234567891")

    assert hata_bilgisi.value.kod == "1c"


def test_kartta_vkn_yoksa_beyan_karsilastirilmadan_saklanir(servis):
    """E173 — dönüşümden gelen VKN'siz kartta beyan saklanır, 5n yok."""
    servis.tedarikciler["TED-0001"].vkn = None

    fatura = _sas1_faturasi_vknli(servis, "4840847211")

    assert fatura.tedarikci_vkn == "4840847211"
