"""Malzeme kartı testleri (v2b Malzeme, E158).

Kart açma ve doğrulama (30a-30f), arama (31a), benzer ad ve güncelleme;
kalemde malzeme kodu + birim dönüşümü (2i-2l) ve MalzemeKurali (5o,
MALZEME_FARKLI) burada; tolerans çözümü son adımda bu dosyaya eklenir.
Başlangıç verisinde MLZ-0001 … MLZ-0009 vardır (conftest); yeni kart
MLZ-0010'dan başlar.
"""

from datetime import date
from decimal import Decimal

import pytest

from satin_alma.ayarlar import BulguNedeni, Kategori
from satin_alma.eslestirme import gecerli_siniri_bul
from satin_alma.hatalar import (
    GecersizGirisError,
    IslemYapilamazError,
    KayitBulunamadiError,
)
from satin_alma.modeller import FaturaDurumu, OzelTolerans
from satin_alma.servis import SatinAlmaServisi

TARIH = date(2026, 11, 2)


def test_malzeme_karti_acilir_ve_diske_yazilir(servis, veri_dosyasi):
    """E158 — kod sistemden gelir; ad ve birim temizlenir; kart kalıcıdır."""
    malzeme = servis.malzeme_ekle(
        " Fotokopi Kağıdı ",
        " Paket ",
        "SARF",
        miktar_tavani=Decimal("5"),
        birim_donusumleri={" Koli ": Decimal("5")},
    )

    assert malzeme.malzeme_kodu == "MLZ-0010"
    assert malzeme.malzeme_adi == "Fotokopi Kağıdı"
    assert malzeme.temel_birim == "paket"
    assert malzeme.kategori == Kategori.SARF
    assert malzeme.birim_donusumleri == {"koli": Decimal("5")}
    assert malzeme.ozel_tolerans == OzelTolerans()
    assert malzeme.olusturma_zamani is not None
    yeniden = type(servis)(veri_dosyasi)
    assert yeniden.malzeme_bul("MLZ-0010") == malzeme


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
    assert len(servis.malzemeler) == 9  # sadece başlangıç verisi
    assert servis.malzeme_ekle("Defter", "adet", "SARF").malzeme_kodu == "MLZ-0010"


def test_malzeme_bulunamazsa_31a(servis):
    """31a — kayıtlı olmayan kod."""
    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        servis.malzeme_bul("MLZ-9999")
    assert hata_bilgisi.value.kod == "31a"


@pytest.mark.parametrize(
    ("ad", "benzer_sayisi"),
    [("fotokopi kağıdı.", 1), ("FOTOKOPİ-KAĞIDI", 1), ("Fotokopi Kartonu", 0)],
)
def test_benzer_adli_malzemeler_bulunur(servis, ad, benzer_sayisi):
    """Büyük-küçük harf ve noktalama farkı benzer sayılır; kayıt engellenmez."""
    servis.malzeme_ekle("Fotokopi Kağıdı", "paket", "SARF")
    assert len(servis.benzer_adli_malzemeler(ad)) == benzer_sayisi


def test_malzemeler_kayit_sirasiyla_listelenir(servis):
    servis.malzeme_ekle("Defter", "adet", "SARF")
    servis.malzeme_ekle("Sunucu", "adet", "STRATEJIK")
    kodlar = [malzeme.malzeme_kodu for malzeme in servis.malzemeleri_listele()]
    assert kodlar[-2:] == ["MLZ-0010", "MLZ-0011"]


def test_malzeme_guncellenir_verilmeyen_alan_degismez(servis):
    """Verilen alanlar değişir; verilmeyenler aynı kalır."""
    servis.malzeme_ekle(
        "Defter", "adet", "SARF", birim_donusumleri={"koli": Decimal("20")}
    )

    malzeme = servis.malzeme_guncelle(
        "MLZ-0010",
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
    assert servis.malzeme_guncelle("MLZ-0010", temel_birim="Paket").temel_birim == (
        "paket"
    )


def test_guncellemede_hatali_alan_varsa_hicbir_alan_degismez(servis):
    """Ad geçerli, dönüşüm hatalı (30e): ad da değişmez."""
    servis.malzeme_ekle("Defter", "adet", "SARF")

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.malzeme_guncelle(
            "MLZ-0010",
            malzeme_adi="Yeni Ad",
            birim_donusumleri={"koli": Decimal("-1")},
        )

    assert hata_bilgisi.value.kod == "30e"
    assert servis.malzeme_bul("MLZ-0010").malzeme_adi == "Defter"


def test_yeni_temel_birim_eski_donusumle_cakisirsa_30e(servis):
    """Temel birim "koli" yapılırsa eski "koli" dönüşümü anlamsız olur."""
    servis.malzeme_ekle(
        "Defter", "adet", "SARF", birim_donusumleri={"koli": Decimal("20")}
    )

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.malzeme_guncelle("MLZ-0010", temel_birim="koli")

    assert hata_bilgisi.value.kod == "30e"
    assert servis.malzeme_bul("MLZ-0010").temel_birim == "adet"


# --- Kalemde malzeme kodu (E158) ---------------------------------------------


def _siparis_kalemi(**alanlar):
    kalem = {
        "malzeme_kodu": "MLZ-0007",
        "miktar": Decimal("10"),
        "birim_fiyat": Decimal("5"),
    }
    kalem.update(alanlar)
    return kalem


def test_siparis_kalemi_karttan_doldurulur(servis):
    """Ad, birim, kategori ve katsayı karttan gelir; kod büyük harfe çevrilir."""
    siparis = servis.siparis_ac(
        "TED-0001", [_siparis_kalemi(malzeme_kodu=" mlz-0004 ")], tarih=TARIH
    )

    kalem = siparis.siparis_kalemleri[0]
    assert kalem.malzeme_kodu == "MLZ-0004"
    assert kalem.malzeme_adi == "Dizüstü bilgisayar"
    assert kalem.birim == "adet"
    assert kalem.kategori == Kategori.STRATEJIK
    assert kalem.donusum_katsayisi == Decimal("1")
    assert kalem.miktar_tavani is None


def test_talep_ve_teklif_kalemi_karttan_doldurulur(servis):
    talep = servis.talep_ac(
        "Muhasebe", [{"malzeme_kodu": "MLZ-0003", "miktar": Decimal("2")}], tarih=TARIH
    )
    teklif = servis.teklif_kaydet(
        "TED-0001", [_siparis_kalemi(malzeme_kodu="MLZ-0002")], tarih=TARIH
    )

    talep_kalemi = talep.talep_kalemleri[0]
    assert (talep_kalemi.malzeme_kodu, talep_kalemi.malzeme_adi) == ("MLZ-0003", "Un")
    assert talep_kalemi.birim == "kg"
    teklif_kalemi = teklif.teklif_kalemleri[0]
    assert (teklif_kalemi.malzeme_kodu, teklif_kalemi.malzeme_adi) == (
        "MLZ-0002",
        "Toner",
    )


@pytest.mark.parametrize(
    ("alanlar", "hata", "kod"),
    [
        ({"malzeme_kodu": " "}, GecersizGirisError, "2i"),
        ({"malzeme_kodu": None}, GecersizGirisError, "2i"),
        ({"malzeme_kodu": "MLZ-9999"}, KayitBulunamadiError, "2j"),
        ({"birim": "koli"}, GecersizGirisError, "2k"),
    ],
)
def test_hatali_malzeme_kodu_ya_da_birimle_siparis_acilmaz(servis, alanlar, hata, kod):
    with pytest.raises(hata) as hata_bilgisi:
        servis.siparis_ac("TED-0001", [_siparis_kalemi(**alanlar)], tarih=TARIH)
    assert hata_bilgisi.value.kod == kod
    assert servis.sayaclar["SAS"] == 5


def test_talepte_malzeme_kodu_zorunlu(servis):
    """Kullanıcı kararı: talepte de kod zorunlu (E158 güncellendi)."""
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.talep_ac("Muhasebe", [{"miktar": Decimal("2")}], tarih=TARIH)
    assert hata_bilgisi.value.kod == "2i"


def test_koli_ile_siparis_katsayi_ve_tavan_kalem_biriminde(servis):
    """1 koli = 12 adet; kartın tavanı 24 adet → kalemde 2 koli."""
    servis.malzeme_ekle(
        "Silgi",
        "adet",
        "SARF",
        miktar_tavani=Decimal("24"),
        birim_donusumleri={"koli": Decimal("12")},
    )

    siparis = servis.siparis_ac(
        "TED-0001",
        [_siparis_kalemi(malzeme_kodu="MLZ-0010", birim=" Koli ")],
        tarih=TARIH,
    )

    kalem = siparis.siparis_kalemleri[0]
    assert kalem.birim == "koli"
    assert kalem.donusum_katsayisi == Decimal("12")
    assert kalem.miktar_tavani == Decimal("2")


def test_kart_sonradan_degisse_de_siparis_kalemi_ayni_kalir(servis):
    """E59 — kalem o günün fotoğrafıdır."""
    servis.malzeme_guncelle("MLZ-0007", malzeme_adi="Çizgili Defter")
    assert servis.siparis_bul("SAS-0001").siparis_kalemleri[0].malzeme_adi == (
        "A4 kağıt"
    )
    yeni = servis.siparis_ac("TED-0001", [_siparis_kalemi()], tarih=TARIH)
    servis.malzeme_guncelle("MLZ-0007", malzeme_adi="Kareli Defter")
    assert yeni.siparis_kalemleri[0].malzeme_adi == "Çizgili Defter"


def test_kullanilmis_malzemenin_temel_birimi_degismez_31b(servis):
    """31b — MLZ-0001 başlangıç siparişinde kullanıldı."""
    with pytest.raises(IslemYapilamazError) as hata_bilgisi:
        servis.malzeme_guncelle("MLZ-0001", temel_birim="paket")
    assert hata_bilgisi.value.kod == "31b"
    assert servis.malzeme_bul("MLZ-0001").temel_birim == "adet"


def test_talepten_ve_tekliften_siparis_malzeme_kodunu_tasir(servis):
    talep = servis.talep_ac(
        "Muhasebe", [{"malzeme_kodu": "MLZ-0002", "miktar": Decimal("4")}], tarih=TARIH
    )
    servis.talep_onayla(talep.talep_no)
    teklif = servis.teklif_kaydet(
        "TED-0001",
        [
            {
                "talep_no": talep.talep_no,
                "talep_kalem_no": 10,
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("50"),
            },
            _siparis_kalemi(),
        ],
        tarih=TARIH,
    )

    siparis = servis.tekliften_siparis_ac(teklif.teklif_no, tarih=TARIH)

    kodlar = [kalem.malzeme_kodu for kalem in siparis.siparis_kalemleri]
    assert kodlar == ["MLZ-0002", "MLZ-0007"]


def test_talebe_bagli_kalemde_malzeme_kodu_verilemez(servis):
    """Bağlı kalemde malzeme talepten gelir (B6); kod da verilmez (20h)."""
    talep = servis.talep_ac(
        "Muhasebe", [{"malzeme_kodu": "MLZ-0002", "miktar": Decimal("4")}], tarih=TARIH
    )
    servis.talep_onayla(talep.talep_no)

    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        servis.siparis_ac(
            "TED-0001",
            [
                {
                    "talep_no": talep.talep_no,
                    "talep_kalem_no": 10,
                    "malzeme_kodu": "MLZ-0007",
                    "miktar": Decimal("4"),
                    "birim_fiyat": Decimal("50"),
                }
            ],
            tarih=TARIH,
        )
    assert hata_bilgisi.value.kod == "20h"


# --- MalzemeKurali: faturadaki malzeme beyanı (E29) --------------------------


def _sas1_faturasi(servis, faturadaki_kodlar):
    """SAS-0001 (10: MLZ-0001 A4 kağıt, 20: MLZ-0002 Toner) için tam mal kabul
    ve A1 fiyatlı fatura; faturadaki malzeme kodları kalem kalem verilir."""
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=TARIH,
    )
    kalemler = [
        {
            "siparis_kalem_no": 10,
            "miktar": Decimal("10"),
            "birim_fiyat": Decimal("100"),
        },
        {"siparis_kalem_no": 20, "miktar": Decimal("4"), "birim_fiyat": Decimal("250")},
    ]
    for kalem, kod in zip(kalemler, faturadaki_kodlar, strict=True):
        if kod is not None:
            kalem["faturadaki_malzeme_kodu"] = kod
    return servis.fatura_kaydet(
        "SAS-0001", "F-1001", kalemler, tarih=TARIH, belge_tarihi=TARIH
    )


def test_faturadaki_malzeme_ayniysa_fatura_onaylanir(servis):
    fatura = _sas1_faturasi(servis, [" mlz-0001 ", "MLZ-0002"])
    assert fatura.durum == FaturaDurumu.ONAYLANDI
    assert fatura.fatura_kalemleri[0].faturadaki_malzeme_kodu == "MLZ-0001"


def test_faturadaki_malzeme_farkliysa_fatura_bloke(servis):
    """A4 yerine Toner faturalanmış: fiyat tutsa da BLOKE (MALZEME_FARKLI)."""
    fatura = _sas1_faturasi(servis, ["MLZ-0002", None])

    assert fatura.durum == FaturaDurumu.BLOKE
    assert fatura.bloke_neden_kodlari == [BulguNedeni.MALZEME_FARKLI]
    bulgu = servis.fatura_ayrintisini_hesapla(fatura.fatura_no).bulgular()[0]
    assert (bulgu.beklenen, bulgu.gerceklesen) == ("MLZ-0001", "MLZ-0002")


def test_faturadaki_malzeme_bossa_kontrol_edilmez(servis):
    fatura = _sas1_faturasi(servis, [None, None])
    assert fatura.durum == FaturaDurumu.ONAYLANDI
    assert fatura.fatura_kalemleri[0].faturadaki_malzeme_kodu is None


def test_faturadaki_malzeme_kayitli_degilse_5o_fatura_yok(servis):
    with pytest.raises(KayitBulunamadiError) as hata_bilgisi:
        _sas1_faturasi(servis, ["MLZ-9999", None])
    assert hata_bilgisi.value.kod == "5o"
    assert servis.faturalar == {}


def test_eski_siparis_kaleminde_kod_yoksa_kural_atlanir(servis):
    """Sürüm 5 öncesi kalem (malzeme_kodu None): karşılaştırılacak kod yok."""
    servis.siparis_bul("SAS-0001").siparis_kalemleri[0].malzeme_kodu = None
    fatura = _sas1_faturasi(servis, ["MLZ-0002", None])
    assert fatura.durum == FaturaDurumu.ONAYLANDI


# --- Altın set: beklenen sonuçlar kod çalıştırılmadan, iş kuralından yazıldı --


@pytest.fixture
def kagit_servisi(tmp_path):
    """Depoda tek kart: MLZ-0001 A4 Kağıt, paket, 1 koli = 5 paket."""
    servis = SatinAlmaServisi(tmp_path / "kagit.json")
    servis.tedarikci_ekle("ABC Kırtasiye", vkn="1234567890")
    servis.malzeme_ekle(
        "A4 Kağıt", "paket", "SARF", birim_donusumleri={"koli": Decimal("5")}
    )
    return servis


def _kagit_siparisi(servis, birim):
    kalem = _siparis_kalemi(malzeme_kodu="MLZ-0001", miktar=Decimal("3"), birim=birim)
    return servis.siparis_ac("TED-0001", [kalem]).siparis_kalemleri[0]


@pytest.mark.parametrize(
    ("ad", "uyarir"),
    [
        ("A4 KAĞIT", True),  # büyük harf
        ("a4 kagit", True),  # ğ → g, ı → i
        ("A4 Kağıd", True),  # t → d
        ("A4 Kağıdı", True),
        ("A3 Kağıt", True),  # başka malzeme ama adı yakın: yine sorulur
        ("Toner", False),
    ],
)
def test_altin_1_2_benzeyen_adda_uyarilir(kagit_servisi, ad, uyarir):
    assert bool(kagit_servisi.benzer_adli_malzemeler(ad)) == uyarir


def test_altin_3_koli_paket_karsiligi_siparis_gunundeki_katsayiyla(kagit_servisi):
    """3 koli = 15 paket; kolinin içi sonradan 6 olsa da eski sipariş değişmez."""
    kalem = _kagit_siparisi(kagit_servisi, "koli")
    kagit_servisi.malzeme_guncelle("MLZ-0001", birim_donusumleri={"koli": Decimal("6")})
    assert kalem.miktar * kalem.donusum_katsayisi == Decimal("15")


def test_altin_5_kart_adsiz_kalmaz(kagit_servisi):
    """Ad verilmezse eskisi kalır; boş ad yazılamaz (30a)."""
    kagit_servisi.malzeme_guncelle("MLZ-0001", miktar_tavani=Decimal("9"))
    with pytest.raises(GecersizGirisError):
        kagit_servisi.malzeme_guncelle("MLZ-0001", malzeme_adi=" ")
    assert kagit_servisi.malzeme_bul("MLZ-0001").malzeme_adi == "A4 Kağıt"


def test_altin_8_kagit_kiloyla_siparis_edilemez(kagit_servisi):
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        _kagit_siparisi(kagit_servisi, "kilo")
    assert hata_bilgisi.value.kod == "2k"


def test_altin_9_eski_sipariste_eski_ad_kalir_kod_yeni_karta_baglar(kagit_servisi):
    kalem = _kagit_siparisi(kagit_servisi, "paket")
    kagit_servisi.malzeme_guncelle("MLZ-0001", malzeme_adi="A4 Fotokopi Kağıdı")
    assert kalem.malzeme_adi == "A4 Kağıt"
    kart = kagit_servisi.malzeme_bul(kalem.malzeme_kodu)
    assert kart.malzeme_adi == "A4 Fotokopi Kağıdı"


def test_malzeme_acilisi_olay_kaydina_yazilir(kagit_servisi):
    olaylar = kagit_servisi.olay_dosyasi.read_text(encoding="utf-8")
    assert '"belge_no": "MLZ-0001"' in olaylar


# --- Altın set: tolerans (E44); genel fiyat kuralı %5 -------------------------


@pytest.mark.parametrize(
    ("tedarikci", "malzeme", "beklenen"),
    [
        ((None, None), (None, None), "5"),
        (("3", None), (None, None), "3"),
        (("3", None), ("1", None), "1"),
        (("2", None), ("4", None), "2"),
        (("8", None), (None, None), "5"),  # not yok: sayılmaz
        (("8", "2026 sözleşmesi"), (None, None), "8"),
        (("8", "2026 sözleşmesi"), ("1", None), "1"),
        (("1", None), ("8", "2026 sözleşmesi"), "1"),  # sıra sonucu değiştirmez
        ((None, None), ("0", None), "0"),  # 0 boş değildir: hiç fark yok
    ],
)
def test_altin_gecerli_sinir(tedarikci, malzeme, beklenen):
    """Bugünkü kural için doğru, tam kural için eksik: firma + ürün anlaşması
    henüz yok. ABC ile A4 Kağıt için %8 konuşulsa da ürünün %1'i kazanır.

    Fiyat ve vergi paketinde anlaşma kaydı ve bitiş tarihi gelince yeni test
    yazılmaz, bu test güncellenir: süresi geçmemiş anlaşma %8 vermelidir.
    """
    ozel_sinirlar = [
        (None if sinir is None else Decimal(sinir), anlasma_notu)
        for sinir, anlasma_notu in (tedarikci, malzeme)
    ]
    assert gecerli_siniri_bul(Decimal("5"), ozel_sinirlar) == Decimal(beklenen)


def test_altin_fiyati_tedarikci_miktari_malzeme_belirler(kagit_servisi):
    """Sınırlar tek tek çözülür; kart sonradan değişse de sipariş değişmez."""
    kagit_servisi.tedarikci_guncelle(
        "TED-0001", ozel_tolerans=OzelTolerans(fiyat_ust_yuzde=Decimal("3"))
    )
    kagit_servisi.malzeme_guncelle(
        "MLZ-0001", ozel_tolerans=OzelTolerans(fazla_teslimat_yuzde=Decimal("2"))
    )
    kalem = _kagit_siparisi(kagit_servisi, "paket")
    kagit_servisi.tedarikci_guncelle(
        "TED-0001", ozel_tolerans=OzelTolerans(fiyat_ust_yuzde=Decimal("1"))
    )
    assert kalem.tolerans.fiyat_ust_yuzde == Decimal("3")
    assert kalem.tolerans.fazla_teslimat_yuzde == Decimal("2")


def test_tedarikci_toleransi_negatif_olamaz_1h(kagit_servisi):
    with pytest.raises(GecersizGirisError) as hata_bilgisi:
        kagit_servisi.tedarikci_guncelle(
            "TED-0001", ozel_tolerans=OzelTolerans(fiyat_ust_yuzde=Decimal("-1"))
        )
    assert hata_bilgisi.value.kod == "1h"


def test_ozel_tolerans_ve_anlasma_notu_diske_yazilir(kagit_servisi):
    tolerans = OzelTolerans(fiyat_ust_yuzde=Decimal("8"), anlasma_notu="Sözleşme")
    kagit_servisi.tedarikci_guncelle("TED-0001", ozel_tolerans=tolerans)
    yeniden = SatinAlmaServisi(kagit_servisi.dosya_yolu)
    assert yeniden.tedarikci_bul("TED-0001").ozel_tolerans == tolerans
