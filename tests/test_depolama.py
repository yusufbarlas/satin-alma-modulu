"""Kalıcılık testleri: F ve M senaryoları, güvenli yazma (B3), bellek geri
yükleme (B4), bozuk / uyumsuz veri dosyası (10a, 10c, 10d) ve logu.

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from satin_alma.depolama import bos_veri_olustur, kaydet, yukle
from satin_alma.hatalar import (
    DepolamaError,
)
from satin_alma.servis import SatinAlmaServisi


def test_kapat_ac_belgeler_ve_sayaclar_geri_gelir(tmp_path, servis_kur):
    """F1 — kapat-aç: kaydedilen belgeler ve sayaçlar dosyadan geri gelir.

    A1 yürütülür (SAS-0001'e mal kabul + fatura), sonra aynı geçici
    dosyayla yeni bir servis açılır (programın kapanıp açılması) ve
    yeni sipariş açılır (E6, E7, E53).
    """
    veri_dosyasi = tmp_path / "veri.json"
    servis = servis_kur(veri_dosyasi)
    test_tarihi = date(2026, 11, 2)
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    servis.fatura_kaydet(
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
    )

    yeni_servis = SatinAlmaServisi(veri_dosyasi)
    yeni_siparis = yeni_servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_adi": "A4 kağıt",
                "miktar": Decimal("1"),
                "birim": "adet",
                "birim_fiyat": Decimal("100"),
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )

    assert yeni_siparis.siparis_no == "SAS-0006"
    assert "MKB-0001" in yeni_servis.mal_kabuller
    assert "FTR-0001" in yeni_servis.faturalar
    assert yeni_servis.faturalar["FTR-0001"].durum == "ONAYLANDI"
    assert yeni_servis.faturalar["FTR-0001"].kayit_tarihi == test_tarihi


def test_bozuk_dosyada_program_bos_baslamaz(tmp_path):
    """F2 — bozuk dosya: program asla boş başlamaz, veri kaybolmaz.

    Test dosyasına JSON olmayan bir metin yazılır, servis bu dosyayla
    açılmaya çalışılır. DepolamaError gelmeli ve dosyanın üstüne
    yazılmamış olmalı (10a, E61).
    """
    bozuk_metin = "{bozuk}"
    veri_dosyasi = tmp_path / "veri.json"
    veri_dosyasi.write_text(bozuk_metin, encoding="utf-8")
    with pytest.raises(DepolamaError):
        SatinAlmaServisi(veri_dosyasi)
    icerik = veri_dosyasi.read_text(encoding="utf-8")
    assert icerik == bozuk_metin


def test_kaydedilen_dosyada_veri_surumu_2_yazar(tmp_path, servis_kur):
    """F3 — veri sürümü: kaydedilen dosyada "veri_surumu": 2 yazar (R5, E131).

    Ortak test verisi kurulur (her işlem dosyaya kaydedilir), sonra
    dosya doğrudan JSON olarak okunur.
    """
    veri_dosyasi = tmp_path / "veri.json"
    servis_kur(veri_dosyasi)
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    assert ham_veri["veri_surumu"] == 2


def test_veri_dosyasi_yoksa_program_bos_baslar(tmp_path):
    """F4 — ilk açılış: veri dosyası yokken program boş başlar (E77, E109).

    Dosya yokken servis hata vermeden açılır ve dosya oluşturmaz; bütün
    listeler boş, ilk tedarikçi TED-0001 alır. İlk kayıttan sonra dosya
    oluşur ve içinde "veri_surumu": 2 yazar (4.5, E6, R5, E131).
    """
    veri_dosyasi = tmp_path / "veri.json"
    servis = SatinAlmaServisi(veri_dosyasi)
    assert not veri_dosyasi.exists()
    assert servis.tedarikciler == {}
    assert servis.siparisler == {}
    assert servis.mal_kabuller == {}
    assert servis.faturalar == {}

    eklenen_tedarikci = servis.tedarikci_ekle("ABC Kırtasiye")
    assert eklenen_tedarikci.tedarikci_kodu == "TED-0001"
    assert veri_dosyasi.exists()
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    assert ham_veri["veri_surumu"] == 2


def test_surum_1_dosyasi_surum_2ye_donusturulur(tmp_path, servis_kur):
    """M1 — sürüm 1 dosyası açılınca sürüm 2'ye dönüştürülür (E120, E131).

    Ortak test verisi kurulur, dosya elle sürüm 1 hâline getirilir (v1a'nın
    yazdığı şekil): talep, teklif, ödeme listeleri ve sayaçları ile sipariş
    kalemlerinin dört bağ alanı silinir. Servis açılınca surum_1den_2ye
    çalışır: sürüm 2, yeni listeler boş, eski belgeler aynen, sayaçlar devam.
    """
    veri_dosyasi = tmp_path / "veri.json"
    servis_kur(veri_dosyasi)
    test_tarihi = date(2026, 11, 2)
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    ham_veri["veri_surumu"] = 1
    del ham_veri["talepler"]
    del ham_veri["teklifler"]
    del ham_veri["odemeler"]
    del ham_veri["sayaclar"]["TLP"]
    del ham_veri["sayaclar"]["TKL"]
    del ham_veri["sayaclar"]["ODM"]
    for siparis in ham_veri["siparisler"]:
        for siparis_kalemi in siparis["siparis_kalemleri"]:
            del siparis_kalemi["talep_no"]
            del siparis_kalemi["talep_kalem_no"]
            del siparis_kalemi["teklif_no"]
            del siparis_kalemi["teklif_kalem_no"]
    veri_dosyasi.write_text(json.dumps(ham_veri), encoding="utf-8")

    yeni_servis = SatinAlmaServisi(veri_dosyasi)
    yeni_talep = yeni_servis.talep_ac(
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
    yeni_siparis = yeni_servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_adi": "A4 kağıt",
                "miktar": Decimal("1"),
                "birim": "adet",
                "birim_fiyat": Decimal("100"),
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )

    assert yeni_servis.veri_surumu == 2
    assert yeni_servis.teklifler == {}
    assert yeni_servis.odemeler == {}
    assert len(yeni_servis.siparisler) == 6
    assert (
        yeni_servis.siparis_bul("SAS-0001").siparis_kalemleri[0].malzeme_adi
        == "A4 kağıt"
    )
    assert yeni_servis.siparis_bul("SAS-0001").siparis_kalemleri[0].talep_no is None
    assert (
        yeni_servis.siparis_bul("SAS-0001").siparis_kalemleri[0].teklif_kalem_no is None
    )
    assert yeni_talep.talep_no == "TLP-0001"
    assert yeni_siparis.siparis_no == "SAS-0006"


def test_kapat_ac_talep_teklif_ve_odeme_geri_gelir(
    tmp_path, servis_kur, onayli_talep_kur, sas1_faturasi_kur
):
    """M2 — kapat-aç: talep, teklif ve ödeme geri gelir (F1 kalıbı).

    Sayaçlar kaldığı yerden devam eder.
    """
    veri_dosyasi = tmp_path / "veri.json"
    servis = servis_kur(veri_dosyasi)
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
    sas1_faturasi_kur(servis, test_tarihi)
    servis.odeme_kaydet(
        "TED-0001",
        [
            {"fatura_no": "FTR-0001", "tutar": Decimal("600")},
        ],
        "NAKIT",
        tarih=test_tarihi,
    )

    yeni_servis = SatinAlmaServisi(veri_dosyasi)
    yeni_talep = yeni_servis.talep_ac(
        "Depo",
        [
            {
                "malzeme_adi": "Kalem",
                "miktar": Decimal("1"),
                "birim": "adet",
                "kategori": "SARF",
            },
        ],
        tarih=test_tarihi,
    )

    assert yeni_servis.talep_bul("TLP-0001").durum == "ONAYLANDI"
    assert yeni_servis.teklif_bul("TKL-0001").teklif_kalemleri[0].talep_no == "TLP-0001"
    assert yeni_servis.odeme_bul("ODM-0001").toplam() == Decimal("600")
    assert yeni_servis.fatura_kalan_borc("FTR-0001") == Decimal("1400")
    assert yeni_talep.talep_no == "TLP-0002"


def test_kayit_hatasinda_bellek_dosyadan_geri_yuklenir(servis, monkeypatch):
    """B4 — kayıt hata verince bellek dosyadan geri yüklenir: 10b.

    Diske yazma sahte kaydet ile bozulur (disk dolu taklidi). Sipariş
    açılırken _kaydet hatayı yakalar, belleği dosyadan yeniden yükler ve
    hatayı iletir: bellekte hayalet sipariş ya da artmış sayaç kalmaz.
    Sahte kaldırılınca açılan sipariş yine SAS-0006 alır (numara boşa
    gitmez).
    """
    test_tarihi = date(2026, 11, 2)
    onceki_siparis_sayisi = len(servis.siparisler)
    onceki_sas_sayaci = servis.sayaclar["SAS"]

    def sahte_kaydet(veri, dosya_yolu):
        """Disk dolu taklidi: her çağrıda 10b atar."""
        raise DepolamaError("Kaydedilemedi: disk dolu (test)", kod="10b")

    monkeypatch.setattr("satin_alma.servis.kaydet", sahte_kaydet)

    with pytest.raises(DepolamaError) as hata_bilgisi:
        servis.siparis_ac(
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
            tarih=test_tarihi,
        )
    assert hata_bilgisi.value.kod == "10b"
    assert len(servis.siparisler) == onceki_siparis_sayisi
    assert servis.sayaclar["SAS"] == onceki_sas_sayaci

    monkeypatch.undo()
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
        tarih=test_tarihi,
    )
    assert siparis.siparis_no == "SAS-0006"


def test_guvenli_yazmada_hata_eski_dosyayi_bozmaz(tmp_path, monkeypatch, servis_kur):
    """B3 — güvenli yazma: os.replace hata verince eski dosya bozulmaz: 10b.

    Diskte 5 siparişli veri durur; üstüne boş veri yazılmak istenir.
    Geçici dosyayı asıl dosyanın yerine koyan os.replace sahteyle bozulur.
    kaydet hatayı yakalar, geçici dosyayı siler, DepolamaError (10b) atar:
    asıl dosya hatadan önceki içeriğiyle aynı kalır, .tmp diskte kalmaz.
    """
    dosya_yolu = tmp_path / "veri.json"
    servis_kur(dosya_yolu)
    onceki_icerik = dosya_yolu.read_text(encoding="utf-8")

    def sahte_replace(kaynak, hedef):
        """Disk hatası taklidi: her çağrıda OSError atar."""
        raise OSError("Yer değiştirilemedi (test)")

    monkeypatch.setattr("os.replace", sahte_replace)

    with pytest.raises(DepolamaError) as hata_bilgisi:
        kaydet(bos_veri_olustur(), dosya_yolu)
    assert hata_bilgisi.value.kod == "10b"
    assert dosya_yolu.read_text(encoding="utf-8") == onceki_icerik
    assert not (tmp_path / "veri.json.tmp").exists()


def test_yapisi_bozuk_veri_dosyasi_10c_hatasi_verir(tmp_path):
    """Deneme köşesinden taşındı (depolama.py, E146): JSON geçerli ama
    belge listeleri eksik → DepolamaError (10c)."""
    dosya_yolu = tmp_path / "veri.json"
    dosya_yolu.write_text('{"veri_surumu": 1}', encoding="utf-8")

    with pytest.raises(DepolamaError) as hata_bilgisi:
        yukle(dosya_yolu)
    assert hata_bilgisi.value.kod == "10c"


def test_programdan_yeni_surumlu_veri_dosyasi_10d_hatasi_verir(tmp_path):
    """Deneme köşesinden taşındı (depolama.py, E146): dosyanın veri sürümü
    programınkinden yeni (3) → DepolamaError (10d); dosya bozulmadan kalır."""
    dosya_yolu = tmp_path / "veri.json"
    dosya_yolu.write_text('{"veri_surumu": 3}', encoding="utf-8")

    with pytest.raises(DepolamaError) as hata_bilgisi:
        yukle(dosya_yolu)
    assert hata_bilgisi.value.kod == "10d"
    assert dosya_yolu.read_text(encoding="utf-8") == '{"veri_surumu": 3}'


def test_bozuk_json_loglanir_ve_10a_verir(tmp_path, caplog):
    """E143 — bozuk veri dosyası ERROR seviyesinde, hata ayrıntısıyla loglanır."""
    dosya_yolu = tmp_path / "veri.json"
    dosya_yolu.write_text("{ bozuk", encoding="utf-8")

    with pytest.raises(DepolamaError) as hata_bilgisi:
        yukle(dosya_yolu)
    assert hata_bilgisi.value.kod == "10a"
    assert any(
        kayit.levelname == "ERROR" and kayit.exc_info for kayit in caplog.records
    )


def test_gecersiz_durum_kodlu_veri_dosyasi_10c_hatasi_verir(tmp_path, servis_kur):
    """E141 + E143 — dosyadaki durum enum'da yoksa ValueError değil 10c gelir."""
    dosya_yolu = tmp_path / "veri.json"
    servis = servis_kur(dosya_yolu)
    ham_veri = json.loads(dosya_yolu.read_text(encoding="utf-8"))
    ham_veri["siparisler"][0]["durum"] = "BILINMEYEN"
    dosya_yolu.write_text(json.dumps(ham_veri), encoding="utf-8")
    del servis

    with pytest.raises(DepolamaError) as hata_bilgisi:
        yukle(dosya_yolu)
    assert hata_bilgisi.value.kod == "10c"
