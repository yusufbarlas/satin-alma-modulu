"""Tedarikçi kartı testleri (v2b Paket 2, E173, E174).

VKN / TCKN doğrulaması (1b, 1c), mükerrer VKN (1d), kart vadesi (1e) ve
benzer ad uyarısı. Başlangıç verisinde TED-0001 (ABC Kırtasiye, VKN
1234567890) ve TED-0002 (XYZ Bilişim, VKN 4840847211) vardır.
"""

import pytest

from satin_alma.ayarlar import VARSAYILAN_VADE_GUN
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.vergi_no import vergi_no_dogrula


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
        ("ABC Kırtasiye Şube", 0),
    ],
)
def test_benzer_adli_tedarikciler_bulunur(servis, ad, benzer_sayisi):
    """E173 — ad karşılaştırması büyük-küçük harf ve noktalamayı yok sayar."""
    assert len(servis.benzer_adli_tedarikciler(ad)) == benzer_sayisi
