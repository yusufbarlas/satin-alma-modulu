"""Veri sürümü dönüşüm testleri (E162, T13).

Her dönüşümün kendi testi (bir önceki sürümün dosyasıyla) ve zincir testi
(sürüm 1 dosyası en son sürüme) burada; dönüşüm öncesi yedek (10e) de.
Sürüm dosyaları, ortak test verisi kurulup JSON'dan o sürümde olmayan
alanlar silinerek elde edilir.
"""

import json
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from satin_alma.ayarlar import VERI_SURUMU
from satin_alma.hatalar import DepolamaError
from satin_alma.modeller import OzelTolerans, TedarikciDurumu
from satin_alma.servis import SatinAlmaServisi


def _surum_4_hali(ham_veri: dict[str, Any]) -> dict[str, Any]:
    """Sürüm 5 sözlüğünden sürüm 5'te eklenen alanları silip sürüm 4 yapar."""
    ham_veri["veri_surumu"] = 4
    del ham_veri["sayaclar"]["MLZ"]
    del ham_veri["malzemeler"]
    for tedarikci in ham_veri["tedarikciler"]:
        del tedarikci["ozel_tolerans"]
    for belge_listesi, kalem_listesi in (
        ("talepler", "talep_kalemleri"),
        ("teklifler", "teklif_kalemleri"),
        ("siparisler", "siparis_kalemleri"),
    ):
        for belge in ham_veri[belge_listesi]:
            for kalem in belge[kalem_listesi]:
                del kalem["malzeme_kodu"]
                del kalem["donusum_katsayisi"]
    for fatura in ham_veri["faturalar"]:
        for kalem in fatura["fatura_kalemleri"]:
            del kalem["faturadaki_malzeme_kodu"]
    return ham_veri


def _surum_3_hali(ham_veri: dict[str, Any]) -> dict[str, Any]:
    """Sürüm 5 sözlüğünü önce sürüm 4'e, sonra sürüm 4'te eklenen alanları
    silerek sürüm 3'e indirir."""
    ham_veri = _surum_4_hali(ham_veri)
    ham_veri["veri_surumu"] = 3
    for tedarikci in ham_veri["tedarikciler"]:
        del tedarikci["vkn"]
        del tedarikci["durum"]
        del tedarikci["vade_gun"]
        del tedarikci["irtibat_kisileri"]
        del tedarikci["durum_gerekcesi"]
        del tedarikci["durum_notu"]
    for siparis in ham_veri["siparisler"]:
        del siparis["vade_gun"]
    for fatura in ham_veri["faturalar"]:
        del fatura["tedarikci_vkn"]
    return ham_veri


def _surum_2_hali(ham_veri: dict[str, Any]) -> dict[str, Any]:
    """Sürüm 5 sözlüğünü önce sürüm 3'e, sonra sürüm 3'te eklenen alanları
    silerek sürüm 2'ye indirir."""
    ham_veri = _surum_3_hali(ham_veri)
    ham_veri["veri_surumu"] = 2
    for liste_adi in (
        "tedarikciler",
        "siparisler",
        "mal_kabuller",
        "faturalar",
        "karantina_kararlari",
        "talepler",
        "teklifler",
        "odemeler",
    ):
        for kayit in ham_veri[liste_adi]:
            del kayit["olusturma_zamani"]
    for fatura in ham_veri["faturalar"]:
        del fatura["belge_tarihi"]
        del fatura["vade_gun"]
    for mal_kabul in ham_veri["mal_kabuller"]:
        del mal_kabul["belge_tarihi"]
        del mal_kabul["irsaliye_no"]
    for teklif in ham_veri["teklifler"]:
        del teklif["belge_tarihi"]
        del teklif["gecerlilik_tarihi"]
    for talep in ham_veri["talepler"]:
        for talep_kalemi in talep["talep_kalemleri"]:
            del talep_kalemi["istenen_teslim_tarihi"]
    return ham_veri


def _surum_2_dosyasi_kur(veri_dosyasi: Path, servis_kur, sas1_faturasi_kur) -> str:
    """Ortak veri + SAS-0001 faturası kurar, dosyayı sürüm 2'ye çevirir.

    Returns:
        Dosyaya yazılan sürüm 2 metni (yedekle karşılaştırmak için).
    """
    servis = servis_kur(veri_dosyasi)
    sas1_faturasi_kur(servis, date(2026, 11, 2))
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    metin = json.dumps(_surum_2_hali(ham_veri), ensure_ascii=False, indent=4)
    veri_dosyasi.write_text(metin, encoding="utf-8")
    return metin


def test_surum_2_dosyasi_son_surume_donusturulur(
    tmp_path, servis_kur, sas1_faturasi_kur
):
    """E162 — sürüm 2 dosyası açılınca son sürüme gelir; sürüm 3 alanları
    None, eski veri aynen (T12: dönüşüm ekler, uydurmaz)."""
    veri_dosyasi = tmp_path / "veri.json"
    _surum_2_dosyasi_kur(veri_dosyasi, servis_kur, sas1_faturasi_kur)

    servis = SatinAlmaServisi(veri_dosyasi)

    assert servis.veri_surumu == VERI_SURUMU
    fatura = servis.fatura_bul("FTR-0001")
    assert fatura.belge_tarihi is None
    assert fatura.vade_gun is None
    assert fatura.olusturma_zamani is None
    assert fatura.kayit_tarihi == date(2026, 11, 2)
    mal_kabul = servis.mal_kabul_bul("MKB-0001")
    assert mal_kabul.belge_tarihi is None
    assert mal_kabul.irsaliye_no is None
    assert servis.tedarikciler["TED-0001"].olusturma_zamani is None
    assert servis.siparis_bul("SAS-0001").siparis_kalemleri[0].miktar == Decimal("10")


def test_surum_3_dosyasi_son_surume_donusturulur(
    tmp_path, servis_kur, sas1_faturasi_kur
):
    """E173 — sürüm 3 dosyası açılınca son sürüme gelir: kartta VKN ve vade
    None, durum AKTIF, irtibat listesi boş; siparişte vade, faturada VKN
    beyanı None. Eski veri aynen kalır."""
    veri_dosyasi = tmp_path / "veri.json"
    servis = servis_kur(veri_dosyasi)
    sas1_faturasi_kur(servis, date(2026, 11, 2))
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    veri_dosyasi.write_text(json.dumps(_surum_3_hali(ham_veri)), encoding="utf-8")

    servis = SatinAlmaServisi(veri_dosyasi)

    assert servis.veri_surumu == VERI_SURUMU
    tedarikci = servis.tedarikciler["TED-0001"]
    assert tedarikci.vkn is None
    assert tedarikci.vade_gun is None
    assert tedarikci.durum == TedarikciDurumu.AKTIF
    assert tedarikci.irtibat_kisileri == []
    assert servis.siparis_bul("SAS-0001").vade_gun is None
    assert servis.fatura_bul("FTR-0001").tedarikci_vkn is None
    assert servis.fatura_bul("FTR-0001").kayit_tarihi == date(2026, 11, 2)


def test_surum_4_dosyasi_surum_5e_donusturulur(tmp_path, servis_kur, sas1_faturasi_kur):
    """E158 — sürüm 4 dosyası açılınca sürüm 5 olur: malzeme listesi boş,
    MLZ sayacı 0, tedarikçinin özel toleransı boş; kalemlerde malzeme kodu
    ve dönüşüm katsayısı, fatura kaleminde malzeme beyanı None. Eski
    kalemden malzeme kartı açılmaz; eski veri aynen kalır."""
    veri_dosyasi = tmp_path / "veri.json"
    servis = servis_kur(veri_dosyasi)
    sas1_faturasi_kur(servis, date(2026, 11, 2))
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    veri_dosyasi.write_text(json.dumps(_surum_4_hali(ham_veri)), encoding="utf-8")

    servis = SatinAlmaServisi(veri_dosyasi)

    assert servis.veri_surumu == 5
    assert servis.malzemeler == {}
    assert servis.sayaclar["MLZ"] == 0
    assert servis.tedarikciler["TED-0001"].ozel_tolerans == OzelTolerans()
    siparis_kalemi = servis.siparis_bul("SAS-0001").siparis_kalemleri[0]
    assert siparis_kalemi.malzeme_kodu is None
    assert siparis_kalemi.donusum_katsayisi is None
    assert siparis_kalemi.malzeme_adi == "A4 kağıt"
    fatura_kalemi = servis.fatura_bul("FTR-0001").fatura_kalemleri[0]
    assert fatura_kalemi.faturadaki_malzeme_kodu is None


def test_donusumden_once_yedek_alinir(tmp_path, servis_kur, sas1_faturasi_kur):
    """E162, E167 — dönüşümden önce eski dosyanın birebir yedeği alınır;
    sonraki kayıtlar yedeği değiştirmez."""
    veri_dosyasi = tmp_path / "veri.json"
    eski_metin = _surum_2_dosyasi_kur(veri_dosyasi, servis_kur, sas1_faturasi_kur)

    servis = SatinAlmaServisi(veri_dosyasi)
    servis.tedarikci_ekle("Yeni Tedarikçi", vkn="10000000146")

    yedek = tmp_path / "veri.json.surum2.bak"
    assert yedek.read_text(encoding="utf-8") == eski_metin
    ham_veri = json.loads(veri_dosyasi.read_text(encoding="utf-8"))
    assert ham_veri["veri_surumu"] == VERI_SURUMU


def test_yedek_alinamazsa_10e_ve_dosya_degismez(
    tmp_path, servis_kur, sas1_faturasi_kur, monkeypatch
):
    """10e — yedek yazılamazsa dönüşüm yapılmaz; veri dosyası değişmez."""
    veri_dosyasi = tmp_path / "veri.json"
    eski_metin = _surum_2_dosyasi_kur(veri_dosyasi, servis_kur, sas1_faturasi_kur)

    def yazilamaz(*args: object, **kwargs: object) -> None:
        raise OSError("disk dolu")

    monkeypatch.setattr(shutil, "copy2", yazilamaz)

    with pytest.raises(DepolamaError) as hata_bilgisi:
        SatinAlmaServisi(veri_dosyasi)
    assert hata_bilgisi.value.kod == "10e"
    assert veri_dosyasi.read_text(encoding="utf-8") == eski_metin


def test_surum_1_dosyasi_zincirle_son_surume_donusturulur(tmp_path, servis_kur):
    """M1 — sürüm 1 dosyası açılınca adım adım son sürüme gelir (E131, E162).

    Ortak test verisi kurulur, dosya elle sürüm 1 hâline getirilir (v1a'nın
    yazdığı şekil): talep, teklif, ödeme listeleri ve sayaçları ile sipariş
    kalemlerinin dört bağ alanı silinir. Servis açılınca DONUSUMLER zinciri
    çalışır (1→2→3→4→5): son sürüm, yeni listeler boş, eski belgeler aynen,
    sonradan eklenen alanlar None, sayaçlar devam (zincir testi, T13).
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
    # Sürüm 1 dosyasında malzeme kartı yok; dönüşüm kart açmaz (E158).
    assert yeni_servis.malzemeler == {}
    defter = yeni_servis.malzeme_ekle("Defter", "adet", "SARF")
    yeni_talep = yeni_servis.talep_ac(
        "Muhasebe",
        [
            {
                "malzeme_kodu": defter.malzeme_kodu,
                "miktar": Decimal("10"),
            },
        ],
        tarih=test_tarihi,
    )
    yeni_siparis = yeni_servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_kodu": defter.malzeme_kodu,
                "miktar": Decimal("1"),
                "birim_fiyat": Decimal("100"),
            },
        ],
        tarih=test_tarihi,
    )

    assert yeni_servis.veri_surumu == VERI_SURUMU
    assert yeni_servis.siparis_bul("SAS-0001").olusturma_zamani is None
    assert yeni_servis.tedarikciler["TED-0001"].durum == TedarikciDurumu.AKTIF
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
