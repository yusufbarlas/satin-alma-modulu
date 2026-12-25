"""Testlerin ortak fixture'ları (E144).

pytest bu dosyayı kendiliğinden bulur; buradaki fixture'lar bütün test
dosyalarında parametre adıyla kullanılır, import edilmez.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from satin_alma.depolama import bos_veri_olustur, kaydet
from satin_alma.modeller import Fatura, Talep, ToleransKopyasi
from satin_alma.servis import SatinAlmaServisi

# 02.11.2026 09:00 İstanbul; test_tarihi ile aynı yerel gün.
BASLANGIC_ANI = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
# Başlangıç verisindeki tedarikçilerin geçerli VKN'leri (E173)
ABC_VKN = "1234567890"
XYZ_VKN = "4840847211"


class SabitSaat:
    """Testlerin saati: kendiliğinden ilerlemez, elle ileri alınır (E157).

    Servis saati dışarıdan alır (bağımlılık enjeksiyonu); programda gerçek
    saat, testlerde bu sınıf verilir. Nesne fonksiyon gibi çağrılır:
    saat() → şu anki an (__call__). Böylece kayıt tarihi ve olay zamanı
    her çalıştırmada aynı çıkar; vade, yaşlandırma gibi testler gerçek
    takvime bağlı kalmaz.

    Args:
        baslangic: Saatin başlangıç anı, zaman dilimli (UTC).
    """

    def __init__(self, baslangic: datetime = BASLANGIC_ANI) -> None:
        self.an = baslangic

    def __call__(self) -> datetime:
        """Saatin şu anki anını döndürür; an değişmez.

        Returns:
            Zaman dilimli an, ör. datetime(2026, 11, 2, 6, 0, tzinfo=UTC).
        """
        return self.an

    def ileri_al(self, gun: int = 0, saat: int = 0) -> None:
        """Saati verilen gün ve saat kadar ileri alır.

        Args:
            gun: Kaç gün ileri, ör. 30.
            saat: Kaç saat ileri, ör. 15.
        """
        self.an += timedelta(days=gun, hours=saat)


def baslangic_verisini_kur(
    dosya_yolu: Path, saat: SabitSaat | None = None
) -> SatinAlmaServisi:
    """Senaryolar için temiz başlangıç verisini kurar ve servisi döndürür.

    Verilen dosya boş veriyle temizlenir, o dosyayla yeni servis açılır,
    ortak test verisi (D madde 8) servis metotlarıyla kurulur: 2 tedarikçi,
    5 onaylı sipariş. Toleranslar ayarlar.py'den değil, varsayılan test
    ayarlarından gelir (E47, E55); tarih sabit date(2026, 11, 2) (E53, E165). Her
    test ilk iş bunu kendi tmp_path yoluyla çağırır (E49, E88, E119).

    Args:
        dosya_yolu: Verinin yazılacağı dosya; testte tmp_path / "veri.json".
        saat: Servisin saati; verilmezse yeni SabitSaat (E157).

    Returns:
        SatinAlmaServisi: TED-0001, TED-0002, MLZ-0001 … MLZ-0009 ve
        SAS-0001 … SAS-0005 (ONAYLANDI) kurulu servis.
    """
    bos_veri = bos_veri_olustur()
    kaydet(bos_veri, dosya_yolu)
    if saat is None:
        saat = SabitSaat()
    servis = SatinAlmaServisi(dosya_yolu, saat)
    servis.tedarikci_ekle(tedarikci_adi="ABC Kırtasiye", vkn=ABC_VKN)
    servis.tedarikci_ekle(tedarikci_adi="XYZ Bilişim", vkn=XYZ_VKN)
    # Malzeme kartları (v2b Malzeme, E158); kalemler bunlara kodla bağlanır:
    # MLZ-0001 A4 kağıt · 0002 Toner · 0003 Un (kg) · 0004 Dizüstü bilgisayar
    # (STRATEJIK) · 0005 Kurşun kalem (tavan 50) · 0006 Dosya · 0007 Defter ·
    # 0008 Kalem · 0009 Zımba. Hepsi adet ve SARF, belirtilen dışında.
    for malzeme_adi, temel_birim, kategori, miktar_tavani in (
        ("A4 kağıt", "adet", "SARF", None),
        ("Toner", "adet", "SARF", None),
        ("Un", "kg", "SARF", None),
        ("Dizüstü bilgisayar", "adet", "STRATEJIK", None),
        ("Kurşun kalem", "adet", "SARF", Decimal("50")),
        ("Dosya", "adet", "SARF", None),
        ("Defter", "adet", "SARF", None),
        ("Kalem", "adet", "SARF", None),
        ("Zımba", "adet", "SARF", None),
    ):
        servis.malzeme_ekle(
            malzeme_adi, temel_birim, kategori, miktar_tavani=miktar_tavani
        )
    sarf_tolerans = ToleransKopyasi(
        fazla_teslimat_yuzde=Decimal("10"),
        fazla_teslimat_tl=Decimal("500"),
        asiri_sinir_yuzde=Decimal("30"),
        asiri_sinir_tl=Decimal("2000"),
        fiyat_ust_yuzde=Decimal("2"),
        fiyat_ust_tl=Decimal("100"),
        fiyat_alt_yuzde=Decimal("2"),
        fiyat_alt_tl=Decimal("100"),
        kucuk_fark_esigi=Decimal("10"),
    )
    stratejik_tolerans = ToleransKopyasi(
        fazla_teslimat_yuzde=Decimal("2"),
        fazla_teslimat_tl=Decimal("1000"),
        asiri_sinir_yuzde=Decimal("5"),
        asiri_sinir_tl=Decimal("5000"),
        fiyat_ust_yuzde=Decimal("1"),
        fiyat_ust_tl=Decimal("50"),
        fiyat_alt_yuzde=Decimal("1"),
        fiyat_alt_tl=Decimal("50"),
        kucuk_fark_esigi=Decimal("10"),
    )
    test_tarihi = date(2026, 11, 2)

    siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_kodu": "MLZ-0001",
                "miktar": Decimal("10"),
                "birim_fiyat": Decimal("100"),
            },
            {
                "malzeme_kodu": "MLZ-0002",
                "miktar": Decimal("4"),
                "birim_fiyat": Decimal("250"),
            },
        ],
        tolerans=sarf_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)

    siparis = servis.siparis_ac(
        "TED-0001",
        [
            {
                "malzeme_kodu": "MLZ-0003",
                "miktar": Decimal("100"),
                "birim_fiyat": Decimal("20"),
            },
        ],
        tolerans=sarf_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)

    siparis = servis.siparis_ac(
        "TED-0002",
        [
            {
                "malzeme_kodu": "MLZ-0004",
                "miktar": Decimal("5"),
                "birim_fiyat": Decimal("10000"),
            },
        ],
        tolerans=stratejik_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)

    siparis = servis.siparis_ac(
        "TED-0002",
        [
            {
                "malzeme_kodu": "MLZ-0005",
                "miktar": Decimal("1000"),
                "birim_fiyat": Decimal("0.50"),
                "iskonto_turu": "ORAN",
                "iskonto_degeri": Decimal("10"),
            },
        ],
        tolerans=sarf_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)

    siparis = servis.siparis_ac(
        "TED-0002",
        [
            {
                "malzeme_kodu": "MLZ-0006",
                "miktar": Decimal("3"),
                "birim_fiyat": Decimal("33.33"),
                "iskonto_turu": "ORAN",
                "iskonto_degeri": Decimal("7"),
            },
        ],
        tolerans=sarf_tolerans,
        tarih=test_tarihi,
    )
    servis.siparis_onayla(siparis.siparis_no)

    return servis


def _onayli_talep_kur(servis: SatinAlmaServisi, test_tarihi: date) -> Talep:
    """İki kalemli talebi (TLP-0001) açar, onaylar ve döndürür.

    Kalem 10: 10 adet Defter (SARF, tahmini 12); kalem 20: 2 adet Toner
    (SARF, tahmini fiyat yok).
    """
    talep = servis.talep_ac(
        "Muhasebe",
        [
            {
                "malzeme_kodu": "MLZ-0007",
                "miktar": Decimal("10"),
                "tahmini_birim_fiyat": Decimal("12"),
            },
            {
                "malzeme_kodu": "MLZ-0002",
                "miktar": Decimal("2"),
            },
        ],
        tarih=test_tarihi,
    )
    servis.talep_onayla(talep.talep_no, tarih=test_tarihi)
    return talep


def _sas1_faturasi_kur(
    servis: SatinAlmaServisi, test_tarihi: date, k10_fiyati: Decimal = Decimal("100")
) -> Fatura:
    """SAS-0001'e tam mal kabul ve fatura (A1 kalıbı) kaydeder, faturayı döndürür.

    k10_fiyati 100 ise fatura ONAYLANDI ve toplam 2000; 103 ise BLOKE (A2).
    """
    servis.mal_kabul_kaydet(
        "SAS-0001",
        [
            {"siparis_kalem_no": 10, "gelen_miktar": Decimal("10")},
            {"siparis_kalem_no": 20, "gelen_miktar": Decimal("4")},
        ],
        tarih=test_tarihi,
    )
    return servis.fatura_kaydet(
        "SAS-0001",
        "F-1001",
        [
            {
                "siparis_kalem_no": 10,
                "miktar": Decimal("10"),
                "birim_fiyat": k10_fiyati,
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


@pytest.fixture
def veri_dosyasi(tmp_path: Path) -> Path:
    """Testin geçici klasöründeki veri dosyasının yolu."""
    return tmp_path / "veri.json"


@pytest.fixture
def saat() -> SabitSaat:
    """Teste özel sabit saat; servis fixture'ı da aynı nesneyi kullanır.

    Testte saat.ileri_al(gun=30) denince servisin saati de ilerler.
    """
    return SabitSaat()


@pytest.fixture
def servis(veri_dosyasi: Path, saat: SabitSaat) -> SatinAlmaServisi:
    """Başlangıç verisi kurulmuş, sabit saatli servis."""
    return baslangic_verisini_kur(veri_dosyasi, saat)


@pytest.fixture
def servis_kur(saat: SabitSaat) -> Callable[[Path], SatinAlmaServisi]:
    """Başka bir dosyaya ikinci bir başlangıç verisi kurmak için fabrika.

    Kurulan servisler testin saatini paylaşır.
    """

    def kur(dosya_yolu: Path) -> SatinAlmaServisi:
        return baslangic_verisini_kur(dosya_yolu, saat)

    return kur


@pytest.fixture
def onayli_talep_kur() -> Callable[..., Talep]:
    """İki kalemli onaylı talep (TLP-0001) kuran yardımcıyı verir."""
    return _onayli_talep_kur


@pytest.fixture
def sas1_faturasi_kur() -> Callable[..., Fatura]:
    """SAS-0001'e mal kabul + fatura kuran yardımcıyı verir."""
    return _sas1_faturasi_kur
