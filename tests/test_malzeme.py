"""Malzeme kartı testleri (v2b Malzeme, E158).

Kart açma ve doğrulama (30a-30f), arama (31a), benzer ad ve güncelleme
burada; kalemde malzeme kodu, birim dönüşümü, tolerans çözümü ve
MalzemeKurali sonraki adımlarda bu dosyaya eklenir.
"""

from decimal import Decimal

import pytest

from satin_alma.ayarlar import Kategori
from satin_alma.hatalar import GecersizGirisError, KayitBulunamadiError
from satin_alma.modeller import OzelTolerans


def test_malzeme_karti_acilir_ve_diske_yazilir(servis, veri_dosyasi):
    """E158 — kod sistemden gelir; ad ve birim temizlenir; kart kalıcıdır."""
    malzeme = servis.malzeme_ekle(
        " A4 Kağıt ",
        " Paket ",
        "SARF",
        miktar_tavani=Decimal("5"),
        birim_donusumleri={" Koli ": Decimal("5")},
    )

    assert malzeme.malzeme_kodu == "MLZ-0001"
    assert malzeme.malzeme_adi == "A4 Kağıt"
    assert malzeme.temel_birim == "paket"
    assert malzeme.kategori == Kategori.SARF
    assert malzeme.birim_donusumleri == {"koli": Decimal("5")}
    assert malzeme.ozel_tolerans == OzelTolerans()
    assert malzeme.olusturma_zamani is not None
    yeniden = type(servis)(veri_dosyasi)
    assert yeniden.malzeme_bul("MLZ-0001") == malzeme


@pytest.mark.parametrize(
    ("alanlar", "kod"),
    [
        ({"malzeme_adi": "  "}, "30a"),
        ({"temel_birim": ""}, "30b"),
        ({"kategori": "XX"}, "30c"),
        ({"miktar_tavani": Decimal("-1")}, "30d"),
        ({"birim_donusumleri": {"koli": Decimal("0")}}, "30e"),
        ({"birim_donusumleri": {"adet": Decimal("12")}}, "30e"),
        ({"ozel_tolerans": OzelTolerans(fiyat_ust_yuzde=Decimal("-2"))}, "30f"),
    ],
)
def test_gecersiz_malzeme_karti_acilmaz_sayac_artmaz(servis, alanlar, kod):
    """30a-30f — hatalı girişte kart açılmaz, MLZ sayacı artmaz."""
    girdi = {
        "malzeme_adi": "Defter",
        "temel_birim": "adet",
        "kategori": "SARF",
    }
    girdi.update(alanlar)

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.malzeme_ekle(**girdi)

    assert hata_bilgisi.value.kod == kod
    assert servis.malzemeler == {}
    assert servis.malzeme_ekle("Defter", "adet", "SARF").malzeme_kodu == "MLZ-0001"


def test_malzeme_bulunamazsa_31a(servis):
    """31a — kayıtlı olmayan kod."""
    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.malzeme_bul("MLZ-9999")
    assert hata_bilgisi.value.kod == "31a"


@pytest.mark.parametrize(
    ("ad", "benzer_sayisi"),
    [("a4 kağıt.", 1), ("A4-KAĞIT", 1), ("A5 Kağıt", 0)],
)
def test_benzer_adli_malzemeler_bulunur(servis, ad, benzer_sayisi):
    """Büyük-küçük harf ve noktalama farkı benzer sayılır; kayıt engellenmez."""
    servis.malzeme_ekle("A4 Kağıt", "paket", "SARF")
    assert len(servis.benzer_adli_malzemeler(ad)) == benzer_sayisi


def test_malzemeler_kayit_sirasiyla_listelenir(servis):
    servis.malzeme_ekle("Defter", "adet", "SARF")
    servis.malzeme_ekle("Sunucu", "adet", "STRATEJIK")
    kodlar = [malzeme.malzeme_kodu for malzeme in servis.malzemeleri_listele()]
    assert kodlar == ["MLZ-0001", "MLZ-0002"]


def test_malzeme_guncellenir_verilmeyen_alan_degismez(servis):
    """Verilen alanlar değişir; verilmeyenler aynı kalır."""
    servis.malzeme_ekle(
        "Defter", "adet", "SARF", birim_donusumleri={"koli": Decimal("20")}
    )

    malzeme = servis.malzeme_guncelle(
        "MLZ-0001",
        malzeme_adi="Çizgili Defter",
        kategori="STRATEJIK",
        miktar_tavani=Decimal("3"),
    )

    assert malzeme.malzeme_adi == "Çizgili Defter"
    assert malzeme.kategori == Kategori.STRATEJIK
    assert malzeme.miktar_tavani == Decimal("3")
    assert malzeme.temel_birim == "adet"
    assert malzeme.birim_donusumleri == {"koli": Decimal("20")}


def test_kullanilmamis_malzemenin_temel_birimi_degisir(servis):
    servis.malzeme_ekle("Defter", "adet", "SARF")
    assert servis.malzeme_guncelle("MLZ-0001", temel_birim="Paket").temel_birim == (
        "paket"
    )


def test_guncellemede_hatali_alan_varsa_hicbir_alan_degismez(servis):
    """Ad geçerli, dönüşüm hatalı (30e): ad da değişmez."""
    servis.malzeme_ekle("Defter", "adet", "SARF")

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.malzeme_guncelle(
            "MLZ-0001",
            malzeme_adi="Yeni Ad",
            birim_donusumleri={"koli": Decimal("-1")},
        )

    assert hata_bilgisi.value.kod == "30e"
    assert servis.malzeme_bul("MLZ-0001").malzeme_adi == "Defter"


def test_yeni_temel_birim_eski_donusumle_cakisirsa_30e(servis):
    """Temel birim "koli" yapılırsa eski "koli" dönüşümü anlamsız olur."""
    servis.malzeme_ekle(
        "Defter", "adet", "SARF", birim_donusumleri={"koli": Decimal("20")}
    )

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.malzeme_guncelle("MLZ-0001", temel_birim="koli")

    assert hata_bilgisi.value.kod == "30e"
    assert servis.malzeme_bul("MLZ-0001").temel_birim == "adet"
