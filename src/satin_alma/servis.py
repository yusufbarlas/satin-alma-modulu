"""Satın alma servisi: programın tek giriş kapısı (cephe, facade; E179).

Menü (ana.py) ve testler sadece SatinAlmaServisi'ni kullanır. Bu sınıf iş
kuralı içermez; her işlemi servisler/ klasöründeki ilgili servise
yönlendirir. Yeni bir açık metot eklenince buraya da yönlendirme satırı
eklenir.
"""

from pathlib import Path

from satin_alma.modeller import (
    Fatura,
    MalKabul,
    Malzeme,
    Odeme,
    Siparis,
    Talep,
    Tedarikci,
    Teklif,
)
from satin_alma.servisler.eslestirme_servisi import EslestirmeServisi
from satin_alma.servisler.fatura_servisi import FaturaServisi, yaslandirma_dilimi
from satin_alma.servisler.kalem_kurallari import KalemKurallari
from satin_alma.servisler.mal_kabul_servisi import MalKabulServisi
from satin_alma.servisler.malzeme_servisi import MalzemeServisi
from satin_alma.servisler.odeme_servisi import OdemeServisi
from satin_alma.servisler.ortak_kurallar import KalemGirdisi
from satin_alma.servisler.ortak_veri import OrtakVeri, Saat
from satin_alma.servisler.siparis_servisi import SiparisServisi
from satin_alma.servisler.talep_servisi import TalepServisi
from satin_alma.servisler.tedarikci_servisi import TedarikciServisi
from satin_alma.servisler.teklif_servisi import TeklifServisi
from satin_alma.tarihler import gercek_saat

# Bu modülden dışarıya açılan adlar; menü ve testler bunları kullanır.
__all__ = ["KalemGirdisi", "SatinAlmaServisi", "yaslandirma_dilimi"]


class SatinAlmaServisi:
    """Satın alma sürecinin bütün işlemleri: talep, teklif, sipariş, mal
    kabul, fatura, ödeme.

    İşi konu servisleri yapar; belgeler OrtakVeri'dedir. Her başarılı işlem
    sonunda veri kaydedilir; hata veren işlem hiçbir şeyi kaydetmez (E61).
    """

    def __init__(self, dosya_yolu: str | Path, saat: Saat = gercek_saat) -> None:
        """Ortak veriyi açar, servisleri kurar ve metotlarını bağlar.

        Args:
            dosya_yolu: Veri dosyasının yolu (programda VERI_DOSYASI,
                testlerde tmp_path altındaki geçici dosya).
            saat: Çağrılınca zaman dilimli şu anı (UTC) döndüren fonksiyon
                (E157).

        Raises:
            DepolamaError: Dosya bozuksa ya da sürümü uyumsuzsa (10a, 10c).
        """
        self._veri = OrtakVeri(dosya_yolu, saat)
        self.dosya_yolu = self._veri.dosya_yolu
        self.olay_dosyasi = self._veri.olay_dosyasi
        self.bugun = self._veri.bugun

        self._tedarikci = TedarikciServisi(self._veri)
        self.tedarikci_ekle = self._tedarikci.tedarikci_ekle
        self.benzer_adli_tedarikciler = self._tedarikci.benzer_adli_tedarikciler
        self.tedarikci_bul = self._tedarikci.tedarikci_bul
        self.tedarikci_guncelle = self._tedarikci.tedarikci_guncelle
        self.irtibat_kisisi_ekle = self._tedarikci.irtibat_kisisi_ekle
        self.tedarikci_durumu_degistir = self._tedarikci.tedarikci_durumu_degistir
        self.tedarikcileri_listele = self._tedarikci.tedarikcileri_listele

        self._kalem = KalemKurallari(self._veri)

        self._malzeme = MalzemeServisi(self._veri)
        self.malzeme_ekle = self._malzeme.malzeme_ekle
        self.malzeme_bul = self._malzeme.malzeme_bul
        self.malzemeleri_listele = self._malzeme.malzemeleri_listele
        self.benzer_adli_malzemeler = self._malzeme.benzer_adli_malzemeler
        self.malzeme_guncelle = self._malzeme.malzeme_guncelle

        self._talep = TalepServisi(self._veri, self._kalem)
        self.talep_ac = self._talep.talep_ac
        self.talep_bul = self._talep.talep_bul
        self.talep_onayla = self._talep.talep_onayla
        self.talep_reddet = self._talep.talep_reddet
        self.talep_iptal_et = self._talep.talep_iptal_et

        self._teklif = TeklifServisi(self._veri, self._kalem, self._tedarikci)
        self.teklif_kaydet = self._teklif.teklif_kaydet
        self.teklif_bul = self._teklif.teklif_bul
        self.teklif_siparise_donustu_mu = self._teklif.teklif_siparise_donustu_mu
        self.teklif_reddet = self._teklif.teklif_reddet
        self.teklif_iptal_et = self._teklif.teklif_iptal_et

        self._siparis = SiparisServisi(
            self._veri, self._kalem, self._tedarikci, self._teklif
        )
        self.siparis_vadesi = self._siparis.siparis_vadesi
        self.siparis_ac = self._siparis.siparis_ac
        self.tekliften_siparis_ac = self._siparis.tekliften_siparis_ac
        self.siparis_onayla = self._siparis.siparis_onayla
        self.siparis_bul = self._siparis.siparis_bul
        self.siparis_iptal_et = self._siparis.siparis_iptal_et

        self._eslestirme = EslestirmeServisi(self._veri)
        self.eslestir = self._eslestirme.eslestir
        self.fatura_ayrintisini_hesapla = self._eslestirme.fatura_ayrintisini_hesapla

        self._mal_kabul = MalKabulServisi(self._veri, self._eslestirme)
        self.mal_kabul_bul = self._mal_kabul.mal_kabul_bul
        self.mal_kabul_kaydet = self._mal_kabul.mal_kabul_kaydet
        self.mal_kabul_iptal_et = self._mal_kabul.mal_kabul_iptal_et
        self.karantina_karari_ver = self._mal_kabul.karantina_karari_ver
        self.karantinadakileri_listele = self._mal_kabul.karantinadakileri_listele

        self._fatura = FaturaServisi(
            self._veri, self._tedarikci, self._siparis, self._eslestirme
        )
        self.fatura_vadesi = self._fatura.fatura_vadesi
        self.fatura_bul = self._fatura.fatura_bul
        self.fatura_kaydet = self._fatura.fatura_kaydet
        self.serbest_birak = self._fatura.serbest_birak
        self.reddet = self._fatura.reddet
        self.fatura_iptal_et = self._fatura.fatura_iptal_et
        self.fatura_kalan_borc = self._fatura.fatura_kalan_borc
        self.odeme_bekleyen_faturalari_listele = (
            self._fatura.odeme_bekleyen_faturalari_listele
        )
        self.fatura_yaslandirma = self._fatura.fatura_yaslandirma
        self.bekleyen_faturalari_listele = self._fatura.bekleyen_faturalari_listele
        self.bloke_faturalari_listele = self._fatura.bloke_faturalari_listele

        self._odeme = OdemeServisi(self._veri, self._fatura)
        self.odeme_kaydet = self._odeme.odeme_kaydet
        self.odeme_bul = self._odeme.odeme_bul
        self.odeme_iptal_et = self._odeme.odeme_iptal_et

    @property
    def tedarikciler(self) -> dict[str, Tedarikci]:
        """Tedarikçi kartları: numara → Tedarikci."""
        return self._veri.tedarikciler

    @property
    def malzemeler(self) -> dict[str, Malzeme]:
        """Malzeme kartları: numara → Malzeme."""
        return self._veri.malzemeler

    @property
    def talepler(self) -> dict[str, Talep]:
        """Talepler: numara → Talep."""
        return self._veri.talepler

    @property
    def teklifler(self) -> dict[str, Teklif]:
        """Teklifler: numara → Teklif."""
        return self._veri.teklifler

    @property
    def siparisler(self) -> dict[str, Siparis]:
        """Siparişler: numara → Siparis."""
        return self._veri.siparisler

    @property
    def mal_kabuller(self) -> dict[str, MalKabul]:
        """Mal kabuller: numara → MalKabul."""
        return self._veri.mal_kabuller

    @property
    def faturalar(self) -> dict[str, Fatura]:
        """Faturalar: numara → Fatura."""
        return self._veri.faturalar

    @property
    def odemeler(self) -> dict[str, Odeme]:
        """Ödemeler: numara → Odeme."""
        return self._veri.odemeler

    @property
    def sayaclar(self) -> dict[str, int]:
        """Numara sayaçları: önek → son verilen sayı."""
        return self._veri.sayaclar

    @property
    def veri_surumu(self) -> int:
        """Yüklenen verinin biçim sürümü."""
        return self._veri.veri_surumu
