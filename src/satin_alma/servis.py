"""Satın alma servisi: iş kurallarını uygular; veri OrtakVeri'dedir.

Menü (ana.py) ve senaryolar sadece SatinAlmaServisi'nin metotlarını
çağırır; belgeleri kendileri değiştirmez. Her başarılı işlemden sonra
veri dosyaya kaydedilir (E61).
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from satin_alma.ayarlar import (
    AZAMI_VADE_GUN,
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARANTINA_KARAR_GEREKCELERI,
    KARAR_GEREKCELERI,
    ODEME_YONTEMLERI,
    ONEKLER,
    VARSAYILAN_VADE_GUN,
    YASLANDIRMA_DILIMLERI,
    IskontoTuru,
    KapidaRedNedeni,
    KarantinaNedeni,
    OdemeYontemi,
)
from satin_alma.eslestirme import (
    EslestirmeSonucu,
    KovaSonucu,
    kovalara_ayir,
    kurallari_uygula,
)
from satin_alma.hatalar import (
    GecersizGirisError,
    IslemYapilamazError,
)
from satin_alma.modeller import (
    Fatura,
    FaturaDurumu,
    FaturaKalemi,
    KarantinaKarari,
    MalKabul,
    MalKabulDagitimi,
    MalKabulKalemi,
    Malzeme,
    NedenliMiktar,
    Odeme,
    OdemeKalemi,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
    Talep,
    Tedarikci,
    TedarikciDurumu,
    Teklif,
)
from satin_alma.para import iskontoyu_dogrula, net_fiyat_hesapla
from satin_alma.servisler.kalem_kurallari import KalemKurallari
from satin_alma.servisler.malzeme_servisi import MalzemeServisi
from satin_alma.servisler.ortak_kurallar import (
    KalemGirdisi,
    belge_tarihini_dogrula,
    gerekceyi_dogrula,
    siparisten_once_olamaz,
)
from satin_alma.servisler.ortak_veri import OrtakVeri, Saat
from satin_alma.servisler.siparis_servisi import SiparisServisi
from satin_alma.servisler.talep_servisi import TalepServisi
from satin_alma.servisler.tedarikci_servisi import TedarikciServisi
from satin_alma.servisler.teklif_servisi import TeklifServisi
from satin_alma.tarihler import gercek_saat, yerel_gun

# Bu modülden dışarıya açılan adlar; menü ve testler bunları kullanır.
__all__ = ["KalemGirdisi", "SatinAlmaServisi", "yaslandirma_dilimi"]


@dataclass
class MalKabulSonucu:
    """mal_kabul_kaydet'in sonucu; saklanmaz (E95).

    Attributes:
        mal_kabul: Kaydedilen MalKabul.
        kova_sonuclari: {sipariş kalem no: KovaSonucu}; menü belirleyici
            sınırı buradan gösterir.
        eslesen_faturalar: Mal kabulden sonra otomatik eşleşen bekleyen
            faturaların numaraları (R2); yoksa boş liste.
    """

    mal_kabul: MalKabul
    kova_sonuclari: dict[int, KovaSonucu]
    eslesen_faturalar: list[str] = field(default_factory=list)


@dataclass
class YaslandirmaSatiri:
    """Yaşlandırma listesinin bir satırı; saklanmaz (E167).

    Vadesi geçen borç gecikme gününe göre dilime düşer; satın almacı ve
    muhasebe önce en eski borca bakar (SAP'de satıcı yaşlandırma raporu).

    Attributes:
        fatura_no: Fatura numarası, ör. "FTR-0001".
        siparis_no: Faturanın siparişi, ör. "SAS-0001".
        vade_tarihi: Son ödeme günü; eski faturada None.
        gecikme_gun: Bugün − vade (gün); vadesi gelmediyse 0 ya da eksi;
            vade bilinmiyorsa None.
        kalan_borc: Ödenmemiş tutar.
        dilim: "Vadesi gelmedi", "1-30", "31-60", "61-90", "90+" ya da
            "Vade bilinmiyor".
    """

    fatura_no: str
    siparis_no: str
    vade_tarihi: date | None
    gecikme_gun: int | None
    kalan_borc: Decimal
    dilim: str


def yaslandirma_dilimi(gecikme_gun: int | None) -> str:
    """Gecikme gününün düştüğü yaşlandırma dilimini bulur (E167).

    Dilim sınırları ayarlardan gelir (YASLANDIRMA_DILIMLERI = 30, 60, 90):
    1-30, 31-60, 61-90, 90+.

    Args:
        gecikme_gun: Bugün − vade (gün) ya da None.

    Returns:
        Dilim adı, ör. 45 → "31-60", 0 → "Vadesi gelmedi", None →
        "Vade bilinmiyor".
    """
    if gecikme_gun is None:
        return "Vade bilinmiyor"
    if gecikme_gun <= 0:
        return "Vadesi gelmedi"
    alt_sinir = 1
    for ust_sinir in YASLANDIRMA_DILIMLERI:
        if gecikme_gun <= ust_sinir:
            return f"{alt_sinir}-{ust_sinir}"
        alt_sinir = ust_sinir + 1
    return f"{YASLANDIRMA_DILIMLERI[-1]}+"


@dataclass
class KarantinaSatiri:
    """Karantinadakiler listesinin bir satırı; saklanmaz (E118).

    Kalanlar nedene göre gösterilir; verilen kararlar önce
    IADE_BEKLIYOR'dan, sonra KARAR_BEKLIYOR'dan düşülmüştür (C7).

    Attributes:
        mal_kabul_no: Mal kabul numarası, ör. "MKB-0001".
        mal_kabul_kalem_no: Mal kabul kaleminin numarası, ör. 10.
        siparis_no: Mal kabulün siparişi, ör. "SAS-0001".
        kalanlar: Karar bekleyen miktarlar, NedenliMiktar listesi.
    """

    mal_kabul_no: str
    mal_kabul_kalem_no: int
    siparis_no: str
    kalanlar: list[NedenliMiktar]

    def kalan_miktar(self) -> Decimal:
        """Bütün nedenlerin kalan toplamı.

        Returns:
            Decimal, ör. 1 IADE_BEKLIYOR + 2 KARAR_BEKLIYOR → Decimal("3").
        """
        toplam = Decimal("0")
        for kalan in self.kalanlar:
            toplam += kalan.miktar
        return toplam


class SatinAlmaServisi:
    """Satın alma sürecinin bütün işlemleri: talep, teklif, sipariş, mal
    kabul, fatura, ödeme.

    Belgeler ortak veri nesnesindedir (OrtakVeri). Her başarılı işlem
    sonunda veri kaydedilir; hata veren işlem hiçbir şeyi kaydetmez (E61).
    """

    def __init__(self, dosya_yolu: str | Path, saat: Saat = gercek_saat) -> None:
        """Ortak veriyi açar.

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

    def fatura_vadesi(self, siparis_no: str) -> int:
        """Faturada vade yazılmazsa kullanılacak gün: siparişin vadesi (E173).

        Menü bunu "Enter = …" diye gösterir. Sürüm 4'ten önce açılmış
        siparişte vade yoksa VARSAYILAN_VADE_GUN.

        Args:
            siparis_no: Sipariş, ör. "SAS-0001".

        Returns:
            Vade (gün).

        Raises:
            KayitBulunamadiError: Sipariş yoksa (27a).
        """
        siparis_vadesi = self.siparis_bul(siparis_no).vade_gun
        return siparis_vadesi if siparis_vadesi is not None else VARSAYILAN_VADE_GUN

    def mal_kabul_bul(self, mal_kabul_no: str) -> MalKabul:
        """Mal kabulü numarasıyla bulur ve döndürür (E112).

        Args:
            mal_kabul_no: Mal kabul numarası, ör. "MKB-0001".

        Returns:
            Bulunan MalKabul.

        Raises:
            KayitBulunamadiError: Numara yoksa (27b).
        """
        return self._veri.kayit_bul(self._veri.mal_kabuller, mal_kabul_no, kod="27b")

    def fatura_bul(self, fatura_no: str) -> Fatura:
        """Faturayı numarasıyla bulur ve döndürür (E112).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            Bulunan Fatura.

        Raises:
            KayitBulunamadiError: Numara yoksa (27c).
        """
        return self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="27c")

    def _mal_kabul_yapilabilir_siparis(self, siparis_no: str) -> Siparis:
        """Mal kabulü yapılacak siparişi bulur; uygun değilse durdurur.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (4a).
            IslemYapilamazError: Sipariş iptal edilmiş ya da onaylı değilse
                (4b); siparişin aktif mal kabulü zaten varsa (4c).
        """
        siparis = self._veri.kayit_bul(self._veri.siparisler, siparis_no, kod="4a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş iptal edilmiş, mal kabul yapılamaz",
                kod="4b",
            )
        if siparis.durum != SiparisDurumu.ONAYLANDI:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş onaylı değil, mal kabul yapılamaz",
                kod="4b",
            )
        if self._veri.aktif_mal_kabuller(siparis_no):
            raise IslemYapilamazError(
                f"{siparis_no}: siparişin iptal edilmemiş bir mal kabulü zaten var",
                kod="4c",
            )
        return siparis

    def _mal_kabul_miktarlarini_dogrula(
        self, kalem: KalemGirdisi
    ) -> tuple[Decimal, Decimal]:
        """Mal kabul satırının gelen ve yanlış ürün miktarlarını kontrol eder.

        Returns:
            (gelen miktar, yanlış ürün miktarı); yanlış ürün verilmediyse 0.

        Raises:
            GecersizGirisError: Miktar Decimal değilse (4e), negatifse (4f),
                yanlış ürün gelen miktardan büyükse (4h).
        """
        gelen_miktar = kalem["gelen_miktar"]
        yanlis_urun_miktari = kalem.get("yanlis_urun_miktari", Decimal("0"))

        if not isinstance(gelen_miktar, Decimal) or not isinstance(
            yanlis_urun_miktari, Decimal
        ):
            raise GecersizGirisError(
                f"Kalem {kalem['siparis_kalem_no']}: gelen ve yanlış ürün "
                f"miktarı sayı olmalı",
                kod="4e",
            )

        if gelen_miktar < 0 or yanlis_urun_miktari < 0:
            raise GecersizGirisError("Miktar negatif olamaz", kod="4f")
        if yanlis_urun_miktari > gelen_miktar:
            raise GecersizGirisError(
                f"Yanlış ürün miktarı ({yanlis_urun_miktari}) gelen "
                f"miktardan ({gelen_miktar}) büyük olamaz",
                kod="4h",
            )
        return gelen_miktar, yanlis_urun_miktari

    def _mal_kabul_kalemi_kur(
        self,
        siparis_kalemi: SiparisKalemi,
        kalem_no: int,
        gelen_miktar: Decimal,
        yanlis_urun_miktari: Decimal,
        tir_kapida: bool,
    ) -> tuple[MalKabulKalemi, KovaSonucu]:
        """Doğru ürünü kovalara ayırır, yanlış ürünü kapıda redde ekler.

        Returns:
            (MalKabulKalemi, kova sonucu); kova sonucu menüde sınırı göstermek
            için MalKabulSonucu'na girer.
        """
        net_birim_fiyat = net_fiyat_hesapla(
            birim_fiyat=siparis_kalemi.birim_fiyat,
            iskonto_turu=siparis_kalemi.iskonto_turu,
            iskonto_degeri=siparis_kalemi.iskonto_degeri,
        )
        kova = kovalara_ayir(
            siparis_miktari=siparis_kalemi.miktar,
            gelen_miktar=gelen_miktar - yanlis_urun_miktari,
            tolerans=siparis_kalemi.tolerans,
            miktar_tavani=siparis_kalemi.miktar_tavani,
            birim=siparis_kalemi.birim,
            net_birim_fiyat=net_birim_fiyat,
            tir_kapida=tir_kapida,
        )
        kapida_redler = kova.kapida_redler
        if yanlis_urun_miktari > 0:
            kapida_redler = kapida_redler + [
                NedenliMiktar(
                    neden=KapidaRedNedeni.YANLIS_URUN, miktar=yanlis_urun_miktari
                )
            ]
        mal_kabul_kalemi = MalKabulKalemi(
            kalem_no=kalem_no,
            siparis_kalem_no=siparis_kalemi.kalem_no,
            kabul_edilen_miktar=kova.kabul,
            karantinalar=kova.karantinalar,
            kapida_redler=kapida_redler,
        )
        return mal_kabul_kalemi, kova

    def _bekleyen_faturalari_eslestir(
        self, siparis_no: str, simdi: datetime
    ) -> list[str]:
        """Siparişin eşleşme bekleyen aktif faturalarını eşleştirir (R2).

        simdi, mal kabulün anıdır; eşleştirme aynı anla yazılır (E157).

        Returns:
            Eşleştirilen fatura numaraları; yoksa boş liste.
        """
        eslesen_faturalar = []
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.ESLESME_BEKLIYOR
                and not fatura.iptal_bilgisi.iptal_edildi
                and fatura.siparis_no == siparis_no
            ):
                self.eslestir(fatura.fatura_no, simdi=simdi)
                eslesen_faturalar.append(fatura.fatura_no)
        return eslesen_faturalar

    def mal_kabul_kaydet(
        self,
        siparis_no: str,
        kalemler: list[KalemGirdisi],
        tir_kapida: bool = True,
        mal_kabul_notu: str | None = None,
        belge_tarihi: date | None = None,
        irsaliye_no: str | None = None,
        tarih: date | None = None,
    ) -> MalKabulSonucu:
        """Onaylı siparişe mal kabul kaydeder ve sonucu döndürür.

        Her kalemde yanlış ürün gelen miktardan düşülür, kalan miktar
        kovalara_ayir ile kabul / karantina / kapıda red olarak bölünür;
        yanlış ürün kapıda red listesine YANLIS_URUN olarak eklenir (E110).
        Gelen ve yanlış ürünü 0 olan kalem oluşturulmaz. Numara
        kontrollerden sonra alınır; hatalı girişte sayaç artmaz. Kayıttan
        sonra siparişin bekleyen faturaları otomatik eşleştirilir (R2).

        Args:
            siparis_no: Onaylı siparişin numarası, ör. "SAS-0001".
            kalemler: Sözlük listesi. Her sözlükte "siparis_kalem_no" (int)
                ve "gelen_miktar" (Decimal); isteğe bağlı
                "yanlis_urun_miktari" (Decimal, yoksa 0).
            tir_kapida: Aşırı fazlalık kapıda geri verilebilir mi.
            mal_kabul_notu: İsteğe bağlı not.
            belge_tarihi: İrsaliye tarihi; verilmezse kayıt tarihi (E156).
            irsaliye_no: Tedarikçinin irsaliye numarası; isteğe bağlı.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            MalKabulSonucu: kaydedilen MalKabul, {sipariş kalem no:
            KovaSonucu} ve eşleşen fatura numaraları.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (4a).
            IslemYapilamazError: Sipariş onaylı değilse ya da iptal
                edilmişse (4b), siparişin aktif mal kabulü zaten varsa (4c),
                kalem siparişte yoksa (4d).
            GecersizGirisError: Miktar Decimal değilse (4e), negatifse (4f),
                yanlış ürün gelen miktardan büyükse (4h), hiç kalem
                oluşmadıysa (4g), aynı sipariş kalemi iki kez girildiyse (4i),
                irsaliye tarihi kayıt tarihinden ya da bugünden ileriyse (4j),
                kayıt tarihi siparişten önceyse (4k).
        """
        simdi = self._veri.saat()
        siparis = self._mal_kabul_yapilabilir_siparis(siparis_no)
        if tarih is None:
            tarih = yerel_gun(simdi)
        if belge_tarihi is None:
            belge_tarihi = tarih
        belge_tarihini_dogrula(
            belge_tarihi, tarih, yerel_gun(simdi), "İrsaliye tarihi", kod="4j"
        )
        siparisten_once_olamaz(tarih, siparis, kod="4k")

        siparis_kalemleri = {}
        for siparis_kalemi in siparis.siparis_kalemleri:
            siparis_kalemleri[siparis_kalemi.kalem_no] = siparis_kalemi

        mal_kabul_kalemleri = []
        kova_sonuclari = {}
        kalem_no = KALEM_NO_ARTISI
        for kalem in kalemler:
            gelen_miktar, yanlis_urun_miktari = self._mal_kabul_miktarlarini_dogrula(
                kalem
            )
            if gelen_miktar == 0 and yanlis_urun_miktari == 0:
                continue
            if kalem["siparis_kalem_no"] not in siparis_kalemleri:
                raise IslemYapilamazError(
                    f"{siparis_no}: {kalem['siparis_kalem_no']} numaralı "
                    f"kalem siparişte yok",
                    kod="4d",
                )
            if kalem["siparis_kalem_no"] in kova_sonuclari:
                raise GecersizGirisError(
                    f"{siparis_no}: {kalem['siparis_kalem_no']} numaralı "
                    f"kalem mal kabulde iki kez girilmiş",
                    kod="4i",
                )

            mal_kabul_kalemi, kova = self._mal_kabul_kalemi_kur(
                siparis_kalemleri[kalem["siparis_kalem_no"]],
                kalem_no,
                gelen_miktar,
                yanlis_urun_miktari,
                tir_kapida,
            )
            mal_kabul_kalemleri.append(mal_kabul_kalemi)
            kova_sonuclari[kalem["siparis_kalem_no"]] = kova
            kalem_no += KALEM_NO_ARTISI

        if not mal_kabul_kalemleri:
            raise GecersizGirisError(
                "Mal kabulde en az bir kalem olmalı",
                kod="4g",
            )

        mal_kabul_no = self._veri.numara_ver(ONEKLER["mal_kabul"])
        mal_kabul = MalKabul(
            mal_kabul_no=mal_kabul_no,
            siparis_no=siparis_no,
            mal_kabul_kalemleri=mal_kabul_kalemleri,
            kayit_tarihi=tarih,
            mal_kabul_notu=mal_kabul_notu,
            belge_tarihi=belge_tarihi,
            irsaliye_no=irsaliye_no,
            olusturma_zamani=simdi,
        )
        self._veri.mal_kabuller[mal_kabul_no] = mal_kabul
        self._veri.kaydet(simdi)

        return MalKabulSonucu(
            mal_kabul=mal_kabul,
            kova_sonuclari=kova_sonuclari,
            eslesen_faturalar=self._bekleyen_faturalari_eslestir(siparis_no, simdi),
        )

    def _faturalanabilir_siparis(self, siparis_no: str) -> Siparis:
        """Faturası girilecek siparişi bulur; onaylı ve aktif değilse durdurur.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (5a).
            IslemYapilamazError: Sipariş iptal edilmiş ya da onaylı değilse (5b).
        """
        siparis = self._veri.kayit_bul(self._veri.siparisler, siparis_no, kod="5a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş iptal edilmiş, fatura kaydedilemez",
                kod="5b",
            )
        if siparis.durum != SiparisDurumu.ONAYLANDI:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş onaylı değil, fatura kaydedilemez",
                kod="5b",
            )
        return siparis

    def _aktif_fatura_cakismasini_kontrol_et(
        self, siparis: Siparis, tedarikci_fatura_no: str
    ) -> None:
        """Aktif faturalarla çakışmayı kontrol eder (mükerrer no, ikinci fatura).

        Reddedilen ve iptal edilen faturalar sayılmaz.

        Raises:
            IslemYapilamazError: Aynı tedarikçinin aynı numaralı aktif
                faturası varsa (14a); siparişin aktif faturası varsa (5c).
        """
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.REDDEDILDI
                or fatura.iptal_bilgisi.iptal_edildi
            ):
                continue
            faturanin_siparisi = self._veri.kayit_bul(
                self._veri.siparisler, fatura.siparis_no, kod="26c"
            )
            if (
                faturanin_siparisi.tedarikci_kodu == siparis.tedarikci_kodu
                and fatura.tedarikci_fatura_no.strip().upper() == tedarikci_fatura_no
            ):
                raise IslemYapilamazError(
                    f"Bu tedarikçinin {tedarikci_fatura_no} numaralı faturası "
                    f"zaten {fatura.fatura_no} olarak kayıtlı",
                    kod="14a",
                )
            if fatura.siparis_no == siparis.siparis_no:
                raise IslemYapilamazError(
                    f"{siparis.siparis_no}: siparişin aktif faturası zaten var "
                    f"({fatura.fatura_no})",
                    kod="5c",
                )

    def _fatura_kalemlerini_kur(
        self, siparis: Siparis, kalemler: list[KalemGirdisi]
    ) -> list[FaturaKalemi]:
        """Giriş kalemlerini doğrulayıp FaturaKalemi listesine çevirir.

        Miktarı 0 olan kalem atlanır; numara 10, 20, ... diye verilir.

        Raises:
            GecersizGirisError: Miktar / fiyat Decimal değilse (5f), miktar
                negatif ya da fiyat ≤ 0 ise (5g), iskonto geçersizse (13a),
                aynı kalem iki kez girildiyse (5i), hiç kalem kalmadıysa (5h).
            IslemYapilamazError: Kalem siparişte yoksa (5e).
            KayitBulunamadiError: Faturadaki malzeme kodu kayıtlı değilse
                (5o).
        """
        siparis_kalemleri = {}
        for siparis_kalemi in siparis.siparis_kalemleri:
            siparis_kalemleri[siparis_kalemi.kalem_no] = siparis_kalemi

        fatura_kalemleri: list[FaturaKalemi] = []
        kalem_no = KALEM_NO_ARTISI
        for kalem in kalemler:
            if not isinstance(kalem["miktar"], Decimal) or not isinstance(
                kalem["birim_fiyat"], Decimal
            ):
                raise GecersizGirisError(
                    f"Kalem {kalem['siparis_kalem_no']}: miktar ve birim fiyat "
                    f"sayı olmalı",
                    kod="5f",
                )
            if kalem["miktar"] < 0:
                raise GecersizGirisError("Miktar negatif olamaz", kod="5g")
            if kalem["miktar"] == 0:
                continue
            self._fatura_kalemini_dogrula(
                siparis, kalem, siparis_kalemleri, fatura_kalemleri
            )
            fatura_kalemleri.append(
                FaturaKalemi(
                    kalem_no=kalem_no,
                    siparis_kalem_no=kalem["siparis_kalem_no"],
                    miktar=kalem["miktar"],
                    birim_fiyat=kalem["birim_fiyat"],
                    mal_kabul_dagitimi=[],
                    iskonto_turu=IskontoTuru(
                        kalem.get("iskonto_turu", IskontoTuru.ORAN)
                    ),
                    iskonto_degeri=kalem.get("iskonto_degeri", Decimal("0")),
                    faturadaki_malzeme_kodu=self._faturadaki_malzeme(kalem),
                )
            )
            kalem_no += KALEM_NO_ARTISI

        if not fatura_kalemleri:
            raise GecersizGirisError(
                "Faturada en az bir kalem olmalı",
                kod="5h",
            )
        return fatura_kalemleri

    def _faturadaki_malzeme(self, kalem: KalemGirdisi) -> str | None:
        """Faturada yazan malzeme kodunu (beyan) temizler ve kontrol eder.

        Boş ya da verilmemişse None: kontrol edilmedi, MalzemeKurali
        atlanır. Siparişle karşılaştırma eşleştirmede yapılır; fark hata
        değil bulgudur (MALZEME_FARKLI → BLOKE).

        Raises:
            KayitBulunamadiError: Kod kayıtlı değilse (5o).
        """
        beyan = kalem.get("faturadaki_malzeme_kodu")
        if beyan is None or not str(beyan).strip():
            return None
        malzeme = self._veri.kayit_bul(
            self._veri.malzemeler, str(beyan).strip().upper(), kod="5o"
        )
        return malzeme.malzeme_kodu

    def _fatura_kalemini_dogrula(
        self,
        siparis: Siparis,
        kalem: KalemGirdisi,
        siparis_kalemleri: dict[int, SiparisKalemi],
        fatura_kalemleri: list[FaturaKalemi],
    ) -> None:
        """Miktarı 0'dan büyük bir fatura kalemini kurallara göre kontrol eder.

        Raises:
            GecersizGirisError: Fiyat ≤ 0 ise (5g), kalem iki kez girildiyse
                (5i), iskonto geçersizse (13a).
            IslemYapilamazError: Kalem siparişte yoksa (5e).
        """
        if kalem["birim_fiyat"] <= 0:
            raise GecersizGirisError(
                "Birim fiyat 0'dan büyük olmalı",
                kod="5g",
            )
        if kalem["siparis_kalem_no"] not in siparis_kalemleri:
            raise IslemYapilamazError(
                f"{siparis.siparis_no}: {kalem['siparis_kalem_no']} numaralı "
                f"kalem siparişte yok",
                kod="5e",
            )
        for onceki_kalem in fatura_kalemleri:
            if onceki_kalem.siparis_kalem_no == kalem["siparis_kalem_no"]:
                raise GecersizGirisError(
                    f"{siparis.siparis_no}: {kalem['siparis_kalem_no']} numaralı "
                    f"kalem faturada iki kez girilmiş",
                    kod="5i",
                )
        iskontoyu_dogrula(
            kalem["birim_fiyat"],
            kalem.get("iskonto_turu", IskontoTuru.ORAN),
            kalem.get("iskonto_degeri", Decimal("0")),
        )

    def fatura_kaydet(
        self,
        siparis_no: str,
        tedarikci_fatura_no: str,
        kalemler: list[KalemGirdisi],
        belge_tarihi: date,
        vade_gun: int | None = None,
        tarih: date | None = None,
        tedarikci_vkn: str | None = None,
    ) -> Fatura:
        """Onaylı siparişe fatura kaydeder; mal geldiyse eşleştirir.

        Miktarı 0 olan kalem oluşturulmaz. Numara kontrollerden sonra
        alınır; hatalı girişte sayaç artmaz. Siparişin aktif mal kabulü
        varsa eslestir çağrılır (o kaydeder); yoksa fatura
        ESLESME_BEKLIYOR olarak bekler, mal gelince eşleşir (R2).

        Args:
            siparis_no: Onaylı siparişin numarası, ör. "SAS-0001".
            tedarikci_fatura_no: Tedarikçinin kendi fatura numarası;
                boşlukları atılıp büyük harfe çevrilerek saklanır ve
                karşılaştırılır (14a).
            kalemler: Sözlük listesi. Her sözlükte "siparis_kalem_no" (int),
                "miktar" ve "birim_fiyat" (Decimal); isteğe bağlı
                "iskonto_turu", "iskonto_degeri" ve
                "faturadaki_malzeme_kodu" (beyan; siparişinkinden farklıysa
                MALZEME_FARKLI → BLOKE, kayıtlı değilse 5o).
            belge_tarihi: Faturanın üstündeki tarih; zorunlu, vadenin baz
                tarihi (E156).
            vade_gun: Ödeme vadesi (gün); verilmezse siparişin vadesi,
                eski siparişte vade yoksa VARSAYILAN_VADE_GUN (E166, E173).
            tarih: Kayıt tarihi; verilmezse bugün (E165).
            tedarikci_vkn: Faturanın üstündeki vergi numarası (beyan);
                isteğe bağlı. Yazılmışsa doğrulanır (1b, 1c) ve kartta VKN
                varsa onunla karşılaştırılır (5n, E167, E173).

        Returns:
            Oluşturulan Fatura.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (5a), faturadaki malzeme
                kodu kayıtlı değilse (5o).
            IslemYapilamazError: Sipariş onaylı değilse ya da iptal
                edilmişse (5b), siparişin aktif faturası zaten varsa (5c),
                kalem siparişte yoksa (5e), aynı tedarikçinin aynı numaralı
                aktif faturası varsa (14a).
            GecersizGirisError: Tedarikçi fatura no boşsa (5d), miktar ya
                da fiyat Decimal değilse (5f), miktar negatifse ya da fiyat
                ≤ 0 ise (5g), iskonto geçersizse
                (13a), hiç kalem oluşmadıysa (5h), aynı sipariş kalemi
                iki kez girildiyse (5i), fatura tarihi kayıt tarihinden ya da
                bugünden ileriyse (5j), vade günü 0 ile AZAMI_VADE_GUN
                arasında değilse (5k), kayıt tarihi siparişten önceyse (5l).
        """
        simdi = self._veri.saat()
        siparis = self._faturalanabilir_siparis(siparis_no)
        self._tedarikci.tedarikci_kullanilabilir(
            siparis.tedarikci_kodu, (TedarikciDurumu.BLOKE,), "5m"
        )
        if not tedarikci_fatura_no or not tedarikci_fatura_no.strip():
            raise GecersizGirisError(
                "Tedarikçi fatura no boş olamaz",
                kod="5d",
            )
        tedarikci_fatura_no = tedarikci_fatura_no.strip().upper()

        self._aktif_fatura_cakismasini_kontrol_et(siparis, tedarikci_fatura_no)

        if tarih is None:
            tarih = yerel_gun(simdi)
        belge_tarihini_dogrula(
            belge_tarihi, tarih, yerel_gun(simdi), "Fatura tarihi", kod="5j"
        )
        siparisten_once_olamaz(tarih, siparis, kod="5l")
        if vade_gun is None:
            vade_gun = self.fatura_vadesi(siparis.siparis_no)
        if not 0 <= vade_gun <= AZAMI_VADE_GUN:
            raise GecersizGirisError(
                f"Vade günü 0 ile {AZAMI_VADE_GUN} arasında olmalı: {vade_gun}",
                kod="5k",
            )

        if tedarikci_vkn is not None:
            tedarikci_vkn = self._tedarikci.vkn_beyanini_dogrula(
                tedarikci_vkn, siparis.tedarikci_kodu
            )
        fatura_kalemleri = self._fatura_kalemlerini_kur(siparis, kalemler)

        fatura_no = self._veri.numara_ver(ONEKLER["fatura"])
        fatura = Fatura(
            fatura_no=fatura_no,
            tedarikci_fatura_no=tedarikci_fatura_no,
            siparis_no=siparis_no,
            fatura_kalemleri=fatura_kalemleri,
            kayit_tarihi=tarih,
            belge_tarihi=belge_tarihi,
            vade_gun=vade_gun,
            olusturma_zamani=simdi,
            tedarikci_vkn=tedarikci_vkn,
        )
        self._veri.faturalar[fatura_no] = fatura

        if self._veri.aktif_mal_kabuller(siparis_no):
            self.eslestir(fatura_no, simdi=simdi)
        else:
            self._veri.kaydet(simdi)
        return fatura

    def _eslestirme_sonucu_hesapla(self, fatura: Fatura) -> EslestirmeSonucu:
        """Faturanın eşleştirme sonucunu hesaplar; hiçbir şeyi değiştirmez.

        Faturadaki her sipariş kalemi için aktif mal kabullerde kabul
        edilen ve aktif faturalarda faturalanan toplamları kurar, sonra
        kurallari_uygula'yı çağırır. Aktif mal kabul: iptal edilmemiş;
        aktif fatura: iptal edilmemiş ve REDDEDILDI olmayan.

        Args:
            fatura: Eşleştirilecek Fatura nesnesi.

        Returns:
            EslestirmeSonucu.
        """
        siparis_bul = self._veri.kayit_bul(
            self._veri.siparisler, fatura.siparis_no, kod="26c"
        )
        kabul_toplamlari = {}
        faturalanan_toplamlar = {}

        for kalem in fatura.fatura_kalemleri:
            kabul_toplamlari[kalem.siparis_kalem_no] = Decimal("0")
            faturalanan_toplamlar[kalem.siparis_kalem_no] = Decimal("0")

        for mal_kabul in self._veri.aktif_mal_kabuller(fatura.siparis_no):
            for mal_kabul_kalemi in mal_kabul.mal_kabul_kalemleri:
                if mal_kabul_kalemi.siparis_kalem_no in kabul_toplamlari:
                    kabul_toplamlari[mal_kabul_kalemi.siparis_kalem_no] += (
                        mal_kabul_kalemi.kabul_edilen_miktar
                    )

        for diger_fatura in self._veri.faturalar.values():
            if (
                diger_fatura.siparis_no == fatura.siparis_no
                and not diger_fatura.iptal_bilgisi.iptal_edildi
                and diger_fatura.durum != FaturaDurumu.REDDEDILDI
            ):
                for fatura_kalemi in diger_fatura.fatura_kalemleri:
                    if fatura_kalemi.siparis_kalem_no in faturalanan_toplamlar:
                        faturalanan_toplamlar[fatura_kalemi.siparis_kalem_no] += (
                            fatura_kalemi.miktar
                        )

        kurallar = kurallari_uygula(
            siparis=siparis_bul,
            fatura=fatura,
            kabul_toplamlari=kabul_toplamlari,
            faturalanan_toplamlar=faturalanan_toplamlar,
        )
        return kurallar

    def eslestir(
        self, fatura_no: str, simdi: datetime | None = None
    ) -> EslestirmeSonucu:
        """Faturayı eşleştirir; sonucu faturaya yazar ve kaydeder.

        Önce bütün kontroller, sonra yazma (E114): fatura ESLESME_BEKLIYOR
        ve iptal edilmemiş olmalı, siparişin aktif mal kabulü olmalı.
        Hesabı _eslestirme_sonucu_hesapla yapar. v1a'da siparişin tek aktif
        mal kabulü olduğu için her fatura kalemi o mal kabulden kendi
        miktarı kadar kapanır (dağıtım, E107); dağıtım durumdan önce yazılır,
        6c olursa durum değişmemiş kalır. Menüde yok; fatura_kaydet ve
        mal_kabul_kaydet çağırır (E74).

        Args:
            fatura_no: Eşleştirilecek faturanın numarası, ör. "FTR-0001".
            simdi: İşlemin anı; fatura_kaydet ve mal_kabul_kaydet kendi
                anını verir (tek işlem, tek an, E157). Verilmezse saat okunur.

        Returns:
            EslestirmeSonucu.

        Raises:
            KayitBulunamadiError: Fatura yoksa (6a).
            IslemYapilamazError: Fatura ESLESME_BEKLIYOR değilse ya da iptal
                edilmişse (6b), siparişin aktif mal kabulü yoksa (6d).
            GecersizGirisError: Dağıtım fatura miktarını tutmazsa (6c).
        """
        if simdi is None:
            simdi = self._veri.saat()
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="6a")
        if fatura.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura iptal edilmiş, eşleştirilemez",
                kod="6b",
            )
        if fatura.durum != FaturaDurumu.ESLESME_BEKLIYOR:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura eşleşme beklemiyor (şu an {fatura.durum})",
                kod="6b",
            )
        aktif_mal_kabuller = self._veri.aktif_mal_kabuller(fatura.siparis_no)
        if not aktif_mal_kabuller:
            raise IslemYapilamazError(
                f"{fatura_no}: siparişin mal kabulü yok; fatura mal gelince "
                f"kendiliğinden eşleşir",
                kod="6d",
            )

        sonuc = self._eslestirme_sonucu_hesapla(fatura)
        mal_kabul = aktif_mal_kabuller[0]
        for kalem in fatura.fatura_kalemleri:
            kalem.dagitimi_yaz(
                [
                    MalKabulDagitimi(
                        mal_kabul_no=mal_kabul.mal_kabul_no,
                        miktar=kalem.miktar,
                    )
                ]
            )
        fatura.durum_degistir(sonuc.durum())
        fatura.bloke_neden_kodlari = sonuc.neden_kodlari()
        self._veri.kaydet(simdi)
        return sonuc

    def serbest_birak(
        self,
        fatura_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """BLOKE faturayı gerekçeyle serbest bırakır (BLOKE → SERBEST).

        Bloke nedenleri faturada kalır; karar gerekçesi, notu ve tarihi
        faturaya yazılır (E113). Değer döndürmez.

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".
            gerekce: KARAR_GEREKCELERI["SERBEST"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Fatura yoksa (7a).
            IslemYapilamazError: Fatura BLOKE değilse (7b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (7c).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="7a")
        if fatura.durum != FaturaDurumu.BLOKE:
            raise IslemYapilamazError(
                f"{fatura_no}: sadece BLOKE fatura serbest bırakılabilir "
                f"(şu an {fatura.durum})",
                kod="7b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["SERBEST"],
            kod="7c",
        )
        fatura.durum_degistir(FaturaDurumu.SERBEST)
        fatura.karar_gerekcesi = gerekce
        fatura.karar_notu = notu
        fatura.karar_tarihi = tarih
        self._veri.kaydet(simdi)

    def reddet(
        self,
        fatura_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Faturayı gerekçeyle reddeder (BLOKE / ESLESME_BEKLIYOR → REDDEDILDI).

        Reddedilen fatura aktif sayılmaz: siparişe yeni fatura girilebilir,
        mal kabul ve sipariş iptal edilebilir (E27). Karar gerekçesi, notu
        ve tarihi faturaya yazılır (E113). Değer döndürmez.

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".
            gerekce: KARAR_GEREKCELERI["REDDEDILDI"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Fatura yoksa (7a).
            IslemYapilamazError: Fatura BLOKE ya da ESLESME_BEKLIYOR
                değilse (7b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (7c).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="7a")
        if fatura.durum not in (FaturaDurumu.BLOKE, FaturaDurumu.ESLESME_BEKLIYOR):
            raise IslemYapilamazError(
                f"{fatura_no}: sadece BLOKE ya da ESLESME_BEKLIYOR fatura "
                f"reddedilebilir (şu an {fatura.durum})",
                kod="7b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["REDDEDILDI"],
            kod="7c",
        )
        fatura.durum_degistir(FaturaDurumu.REDDEDILDI)
        fatura.karar_gerekcesi = gerekce
        fatura.karar_notu = notu
        fatura.karar_tarihi = tarih
        self._veri.kaydet(simdi)

    def fatura_iptal_et(
        self,
        fatura_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Faturayı gerekçeyle iptal eder; iptal geri alınmaz.

        Fatura silinmez, iptal_bilgisi kartına yazılır; durum değişmez.
        Zincirin son halkası olduğu için önce o iptal edilir (R3); aktif
        ödemesi olan fatura iptal edilmez, önce ödeme iptal edilir (O5). İptal
        edilen fatura 5c, 14a ve R2'de sayılmaz. Değer döndürmez.

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".
            gerekce: IPTAL_GEREKCELERI["FATURA"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Fatura yoksa (9a).
            IslemYapilamazError: Fatura zaten iptal edilmişse (9b), aktif
                ödemesi varsa (9c).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="9a")
        if fatura.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura zaten iptal edilmiş",
                kod="9b",
            )
        if self._faturaya_odenen(fatura_no) > 0:
            raise IslemYapilamazError(
                f"{fatura_no}: faturanın aktif ödemesi var, önce ödemeyi iptal edin",
                kod="9c",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["FATURA"],
            kod="12a",
        )
        fatura.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)

    def mal_kabul_iptal_et(
        self,
        mal_kabul_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Mal kabulü gerekçeyle iptal eder; iptal geri alınmaz.

        Zincir tersten çözülür (R3): mal kabule dayanan aktif fatura ya da
        bu mal kabule ait karantina kararı varsa iptal edilmez. İptal edilen
        mal kabul 4c'de sayılmaz; aynı siparişe yeni mal kabul girilebilir.
        Değer döndürmez.

        Args:
            mal_kabul_no: Mal kabul numarası, ör. "MKB-0001".
            gerekce: IPTAL_GEREKCELERI["MAL_KABUL"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Mal kabul yoksa (8a).
            IslemYapilamazError: Zaten iptal edilmişse (8b), dayanan aktif
                fatura varsa (8c), karantina kararı varsa (8d).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        mal_kabul = self._veri.kayit_bul(
            self._veri.mal_kabuller, mal_kabul_no, kod="8a"
        )
        if mal_kabul.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{mal_kabul_no}: mal kabul zaten iptal edilmiş",
                kod="8b",
            )
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.REDDEDILDI
                or fatura.iptal_bilgisi.iptal_edildi
            ):
                continue
            for kalem in fatura.fatura_kalemleri:
                for dagitim in kalem.mal_kabul_dagitimi:
                    if dagitim.mal_kabul_no == mal_kabul_no:
                        raise IslemYapilamazError(
                            f"{mal_kabul_no}: bu mal kabule dayanan aktif "
                            f"fatura var ({fatura.fatura_no}), önce faturayı "
                            f"iptal edin",
                            kod="8c",
                        )
        for karar in self._veri.karantina_kararlari:
            if karar.mal_kabul_no == mal_kabul_no:
                raise IslemYapilamazError(
                    f"{mal_kabul_no}: mal kabulün {karar.mal_kabul_kalem_no}. "
                    f"kalemine karantina kararı verilmiş, iptal edilemez",
                    kod="8d",
                )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["MAL_KABUL"],
            kod="12a",
        )
        mal_kabul.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)

    def karantina_karari_ver(
        self,
        mal_kabul_no: str,
        mal_kabul_kalem_no: int,
        karar: str,
        miktar: Decimal,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> KarantinaKarari:
        """Karantinadaki mal için karar kaydeder ve kaydı döndürür.

        Mal kabul belgesi değişmez; karar ayrı KarantinaKarari olarak
        listeye eklenir. Kalan karantina saklanmaz, hesaplanır: kalemin
        karantina toplamı − bu kaleme verilmiş kararların toplamı. Karar
        kısmi olabilir. v1a'da karar sadece "IADE" (v2: "KABUL").

        Args:
            mal_kabul_no: Mal kabul numarası, ör. "MKB-0001".
            mal_kabul_kalem_no: Mal kabul kaleminin numarası, ör. 10.
            karar: KARANTINA_KARAR_GEREKCELERI anahtarı, ör. "IADE".
            miktar: Karar verilen miktar (Decimal, > 0, ≤ kalan).
            gerekce: KARANTINA_KARAR_GEREKCELERI[karar] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan KarantinaKarari.

        Raises:
            KayitBulunamadiError: Mal kabul yoksa (15a).
            IslemYapilamazError: Mal kabul iptal edilmişse, kalem yoksa ya da
                kalemde karar bekleyen karantina kalmadıysa (15b).
            GecersizGirisError: Karar türü geçersizse, miktar ≤ 0 ya da
                kalandan fazlaysa, gerekçe geçersizse ya da DIGER notsuzsa
                (15c, E116).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        mal_kabul = self._veri.kayit_bul(
            self._veri.mal_kabuller, mal_kabul_no, kod="15a"
        )
        if mal_kabul.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{mal_kabul_no}: mal kabul iptal edilmiş, karar verilemez",
                kod="15b",
            )
        if karar not in KARANTINA_KARAR_GEREKCELERI:
            raise GecersizGirisError(
                f"Geçersiz karar: {karar}; geçerli olanlar: "
                f"{', '.join(KARANTINA_KARAR_GEREKCELERI)}",
                kod="15c",
            )

        bulunan_kalem = None
        for kalem in mal_kabul.mal_kabul_kalemleri:
            if kalem.kalem_no == mal_kabul_kalem_no:
                bulunan_kalem = kalem
        if bulunan_kalem is None:
            raise IslemYapilamazError(
                f"{mal_kabul_no}: {mal_kabul_kalem_no} numaralı kalem yok",
                kod="15b",
            )

        kalan = bulunan_kalem.karantina_miktari() - self._karantina_karar_toplami(
            mal_kabul_no, mal_kabul_kalem_no
        )
        if kalan == 0:
            raise IslemYapilamazError(
                f"{mal_kabul_no} kalem {mal_kabul_kalem_no}: karar bekleyen "
                f"karantina yok",
                kod="15b",
            )
        if miktar <= 0 or miktar > kalan:
            raise GecersizGirisError(
                f"Karar miktarı 0'dan büyük ve kalan karantinadan ({kalan}) "
                f"fazla olmamalı; girilen: {miktar}",
                kod="15c",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARANTINA_KARAR_GEREKCELERI[karar],
            kod="15c",
        )

        karantina_karari = KarantinaKarari(
            mal_kabul_no=mal_kabul_no,
            mal_kabul_kalem_no=mal_kabul_kalem_no,
            karar=karar,
            miktar=miktar,
            karar_gerekcesi=gerekce,
            kayit_tarihi=tarih,
            karar_notu=notu,
            olusturma_zamani=simdi,
        )
        self._veri.karantina_kararlari.append(karantina_karari)
        self._veri.kaydet(simdi)
        return karantina_karari

    def _faturaya_odenen(self, fatura_no: str) -> Decimal:
        """Faturaya iptal edilmemiş ödemelerle ödenen toplamı hesaplar (R4).

        Kalan borç saklanmaz, her seferinde ödeme kalemlerinden hesaplanır;
        iptal edilen ödeme sayılmaz (ters kayıt). Hiçbir şeyi değiştirmez.

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            Ödenen toplam (Decimal); ödeme yoksa Decimal("0").
        """
        odenen = Decimal("0")
        for odeme in self._veri.odemeler.values():
            if odeme.iptal_bilgisi.iptal_edildi:
                continue
            for odeme_kalemi in odeme.odeme_kalemleri:
                if odeme_kalemi.fatura_no == fatura_no:
                    odenen += odeme_kalemi.tutar
        return odenen

    def fatura_kalan_borc(self, fatura_no: str) -> Decimal:
        """Faturanın kalan borcunu döndürür: genel toplam − ödenen (R4).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            Kalan borç (Decimal), ör. 2000 − 600 → Decimal("1400").

        Raises:
            KayitBulunamadiError: Fatura yoksa (27c).
        """
        fatura = self.fatura_bul(fatura_no)
        return fatura.genel_toplam() - self._faturaya_odenen(fatura_no)

    def _odeme_kalemini_dogrula(
        self,
        tedarikci_kodu: str,
        kalem: KalemGirdisi,
        gorulen_faturalar: list[str],
    ) -> str:
        """Ödeme kalemini kontrol eder, fatura numarasını döndürür.

        Returns:
            Kalemin fatura numarası; çağıran görülen faturalara ekler.

        Raises:
            KayitBulunamadiError: Fatura yoksa (23a).
            GecersizGirisError: Tutar Decimal değilse, ≤ 0 ise, kalan borcu
                aşıyorsa ya da aynı fatura iki kalemde varsa (23e, O4).
            IslemYapilamazError: Fatura iptal edilmişse ya da ONAYLANDI /
                SERBEST değilse (23c, O1); başka tedarikçininse (23d, O2).
        """
        fatura_no: str = kalem["fatura_no"]
        tutar = kalem["tutar"]
        if not isinstance(tutar, Decimal):
            raise GecersizGirisError(
                f"{fatura_no}: tutar sayı olmalı",
                kod="23e",
            )
        if tutar <= 0:
            raise GecersizGirisError(
                f"{fatura_no}: tutar 0'dan büyük olmalı",
                kod="23e",
            )
        if fatura_no in gorulen_faturalar:
            raise GecersizGirisError(
                f"{fatura_no}: aynı fatura ödemede iki kez girilmiş",
                kod="23e",
            )
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="23a")
        if fatura.iptal_bilgisi.iptal_edildi or fatura.durum not in (
            FaturaDurumu.ONAYLANDI,
            FaturaDurumu.SERBEST,
        ):
            raise IslemYapilamazError(
                f"{fatura_no}: sadece iptal edilmemiş ONAYLANDI ya da "
                f"SERBEST fatura ödenir (şu an {fatura.durum})",
                kod="23c",
            )
        fatura_tedarikcisi = self._veri.kayit_bul(
            self._veri.siparisler, fatura.siparis_no, kod="26c"
        ).tedarikci_kodu
        if fatura_tedarikcisi != tedarikci_kodu:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura başka tedarikçinin ({fatura_tedarikcisi})",
                kod="23d",
            )
        kalan_borc = self.fatura_kalan_borc(fatura_no)
        if tutar > kalan_borc:
            raise GecersizGirisError(
                f"{fatura_no}: tutar ({tutar}) kalan borcu ({kalan_borc}) aşıyor",
                kod="23e",
            )
        return fatura_no

    def odeme_kaydet(
        self,
        tedarikci_kodu: str,
        kalemler: list[KalemGirdisi],
        odeme_yontemi: str | OdemeYontemi,
        odeme_notu: str | None = None,
        tarih: date | None = None,
    ) -> Odeme:
        """Tedarikçiye yapılan ödemeyi kaydeder ve döndürür (E123).

        Tek ödeme aynı tedarikçinin birden çok faturasını kapatabilir (O2).
        Sadece iptal edilmemiş ONAYLANDI ya da SERBEST fatura ödenir (O1);
        tutar kalan borcu aşamaz, kısmi ödeme olabilir (O3). Ödeme numarası
        bütün kontrollerden sonra alınır; hatalı girişte sayaç artmaz.

        Args:
            tedarikci_kodu: Ödenen tedarikçi, ör. "TED-0001".
            kalemler: Kalem sözlüklerinin listesi: fatura_no, tutar
                (Decimal), ör. [{"fatura_no": "FTR-0001",
                "tutar": Decimal("600")}].
            odeme_yontemi: ODEME_YONTEMLERI'nden biri, ör. "HAVALE_EFT".
            odeme_notu: Açıklama; isteğe bağlı.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan Odeme.

        Raises:
            KayitBulunamadiError: Tedarikçi ya da fatura yoksa (23a).
            GecersizGirisError: Kalem yoksa ya da ödeme yöntemi geçersizse
                (23b); tutar Decimal değilse, ≤ 0 ise, kalan borcu aşıyorsa
                ya da aynı fatura iki kalemde varsa (23e, O4).
            IslemYapilamazError: Fatura iptal edilmişse ya da ONAYLANDI /
                SERBEST değilse (23c, O1); başka tedarikçininse (23d, O2).
        """
        simdi = self._veri.saat()
        self._veri.kayit_bul(self._veri.tedarikciler, tedarikci_kodu, kod="23a")
        if not kalemler:
            raise GecersizGirisError("Ödemede en az bir kalem olmalı", kod="23b")
        if odeme_yontemi not in ODEME_YONTEMLERI:
            raise GecersizGirisError(
                f"Geçersiz ödeme yöntemi: {odeme_yontemi}; geçerli olanlar: "
                f"{', '.join(ODEME_YONTEMLERI)}",
                kod="23b",
            )

        gorulen_faturalar: list[str] = []
        for kalem in kalemler:
            gorulen_faturalar.append(
                self._odeme_kalemini_dogrula(tedarikci_kodu, kalem, gorulen_faturalar)
            )

        if tarih is None:
            tarih = yerel_gun(simdi)

        odeme_kalemleri = []
        kalem_no = KALEM_NO_ARTISI
        for kalem in kalemler:
            odeme_kalemleri.append(
                OdemeKalemi(
                    kalem_no=kalem_no,
                    fatura_no=kalem["fatura_no"],
                    tutar=kalem["tutar"],
                )
            )
            kalem_no += KALEM_NO_ARTISI

        odeme_no = self._veri.numara_ver(ONEKLER["odeme"])
        yeni_odeme = Odeme(
            odeme_no=odeme_no,
            tedarikci_kodu=tedarikci_kodu,
            odeme_yontemi=OdemeYontemi(odeme_yontemi),
            odeme_kalemleri=odeme_kalemleri,
            kayit_tarihi=tarih,
            odeme_notu=odeme_notu,
            olusturma_zamani=simdi,
        )
        self._veri.odemeler[odeme_no] = yeni_odeme
        self._veri.kaydet(simdi)
        return yeni_odeme

    def odeme_bul(self, odeme_no: str) -> Odeme:
        """Ödemeyi numarasıyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Args:
            odeme_no: Ödeme numarası, ör. "ODM-0001".

        Returns:
            Bulunan Odeme.

        Raises:
            KayitBulunamadiError: Numara yoksa (24a).
        """
        return self._veri.kayit_bul(self._veri.odemeler, odeme_no, kod="24a")

    def odeme_iptal_et(
        self,
        odeme_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Ödemeyi gerekçeyle iptal eder (ters kayıt, SAP reversal).

        Ödeme silinmez; iptal edilen ödeme kalan borçta sayılmaz, fatura
        yeniden ödeme bekler. Değer döndürmez.

        Args:
            odeme_no: Ödeme numarası, ör. "ODM-0001".
            gerekce: IPTAL_GEREKCELERI["ODEME"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Ödeme yoksa (24a).
            IslemYapilamazError: Ödeme zaten iptal edilmişse (24b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        odeme = self.odeme_bul(odeme_no)
        if odeme.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{odeme_no}: ödeme zaten iptal edilmiş",
                kod="24b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["ODEME"],
            kod="12a",
        )
        odeme.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)

    def odeme_bekleyen_faturalari_listele(self) -> list[Fatura]:
        """Kalan borcu olan ödenebilir faturalar (ilke 10, O6).

        Sadece iptal edilmemiş ONAYLANDI ya da SERBEST faturalar girer;
        kalan borcu 0 olan (tam ödenmiş) çıkar.

        Returns:
            Fatura listesi; yoksa boş.
        """
        bekleyenler = []
        for fatura in self._veri.faturalar.values():
            if fatura.iptal_bilgisi.iptal_edildi:
                continue
            if fatura.durum not in (FaturaDurumu.ONAYLANDI, FaturaDurumu.SERBEST):
                continue
            if self.fatura_kalan_borc(fatura.fatura_no) > 0:
                bekleyenler.append(fatura)
        return bekleyenler

    def fatura_yaslandirma(self) -> list[YaslandirmaSatiri]:
        """Ödeme bekleyen faturaları vadeye göre yaşlandırır (E167).

        Gecikme = bugün − vade tarihi (gün). En çok geciken en üstte;
        vadesi bilinmeyen eski faturalar en sonda.

        Returns:
            YaslandirmaSatiri listesi; ödeme bekleyen fatura yoksa boş.
        """
        bugun = self._veri.bugun()
        satirlar = []
        for fatura in self.odeme_bekleyen_faturalari_listele():
            vade_tarihi = fatura.vade_tarihi()
            gecikme_gun = None
            if vade_tarihi is not None:
                gecikme_gun = (bugun - vade_tarihi).days
            satirlar.append(
                YaslandirmaSatiri(
                    fatura_no=fatura.fatura_no,
                    siparis_no=fatura.siparis_no,
                    vade_tarihi=vade_tarihi,
                    gecikme_gun=gecikme_gun,
                    kalan_borc=self.fatura_kalan_borc(fatura.fatura_no),
                    dilim=yaslandirma_dilimi(gecikme_gun),
                )
            )
        satirlar.sort(
            key=lambda satir: (satir.gecikme_gun is None, -(satir.gecikme_gun or 0))
        )
        return satirlar

    def fatura_ayrintisini_hesapla(self, fatura_no: str) -> EslestirmeSonucu:
        """Faturanın bloke ayrıntısını (Bulgu'ları) yeniden hesaplar.

        Faturada sadece neden kodları saklanır; ayrıntı her açılışta kayıtlı
        veriden hesaplanır, hiçbir şey yazılmaz (E63). Sadece eşleşmiş ve
        aktif faturada (BLOKE, ONAYLANDI, SERBEST); bekleyen faturada mal
        olmadığı için sonuç yanıltıcı olurdu (E117).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            EslestirmeSonucu; menü bulgular() ile satırları yazar.

        Raises:
            KayitBulunamadiError: Fatura yoksa (16a).
            IslemYapilamazError: Fatura eşleşmemiş, reddedilmiş ya da iptal
                edilmişse (16b).
        """
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="16a")
        if fatura.iptal_bilgisi.iptal_edildi or fatura.durum not in (
            FaturaDurumu.BLOKE,
            FaturaDurumu.ONAYLANDI,
            FaturaDurumu.SERBEST,
        ):
            raise IslemYapilamazError(
                f"{fatura_no}: ayrıntı sadece eşleşmiş ve aktif faturada "
                f"gösterilir (şu an {fatura.durum})",
                kod="16b",
            )
        return self._eslestirme_sonucu_hesapla(fatura)

    def bekleyen_faturalari_listele(self) -> list[Fatura]:
        """Malı gelmemiş, eşleşme bekleyen faturalar (ilke 10, E118).

        Returns:
            ESLESME_BEKLIYOR ve iptal edilmemiş Fatura listesi; yoksa boş.
        """
        bekleyenler = []
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.ESLESME_BEKLIYOR
                and not fatura.iptal_bilgisi.iptal_edildi
            ):
                bekleyenler.append(fatura)
        return bekleyenler

    def bloke_faturalari_listele(self) -> list[Fatura]:
        """Serbest bırak / reddet kararı bekleyen faturalar (ilke 10, E118).

        Returns:
            BLOKE ve iptal edilmemiş Fatura listesi; yoksa boş.
        """
        blokeler = []
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.BLOKE
                and not fatura.iptal_bilgisi.iptal_edildi
            ):
                blokeler.append(fatura)
        return blokeler

    def _karantina_karar_toplami(self, mal_kabul_no: str, kalem_no: int) -> Decimal:
        """Bir mal kabul kalemi için verilmiş karantina kararlarının toplamı.

        Returns:
            Karar miktarlarının toplamı; karar yoksa 0.
        """
        karar_toplami = Decimal("0")
        for karar in self._veri.karantina_kararlari:
            if (
                karar.mal_kabul_no == mal_kabul_no
                and karar.mal_kabul_kalem_no == kalem_no
            ):
                karar_toplami += karar.miktar
        return karar_toplami

    def _karantina_kalanlari(
        self, mal_kabul_no: str, kalem: MalKabulKalemi
    ) -> list[NedenliMiktar]:
        """Kalemin karar bekleyen karantina miktarlarını nedene göre bulur.

        Karar toplamı önce IADE_BEKLIYOR'dan, sonra diğer nedenlerden
        düşülür (C7 sıra kuralı).

        Returns:
            Kalanı > 0 olan NedenliMiktar listesi; hepsine karar verildiyse boş.
        """
        karar_toplami = self._karantina_karar_toplami(mal_kabul_no, kalem.kalem_no)
        sirali = []
        for karantina in kalem.karantinalar:
            if karantina.neden == KarantinaNedeni.IADE_BEKLIYOR:
                sirali.append(karantina)
        for karantina in kalem.karantinalar:
            if karantina.neden != KarantinaNedeni.IADE_BEKLIYOR:
                sirali.append(karantina)
        kalanlar = []
        for karantina in sirali:
            dusulen = min(karantina.miktar, karar_toplami)
            karar_toplami -= dusulen
            if karantina.miktar - dusulen > 0:
                kalanlar.append(
                    NedenliMiktar(
                        neden=karantina.neden, miktar=karantina.miktar - dusulen
                    )
                )
        return kalanlar

    def karantinadakileri_listele(self) -> list[KarantinaSatiri]:
        """Karar bekleyen karantinadaki mal, nedene göre (ilke 10, E118).

        Sadece iptal edilmemiş mal kabuller ve kalanı > 0 olan kalemler
        girer. Kalemin karar toplamı önce IADE_BEKLIYOR'dan, sonra diğer
        nedenlerden düşülür (C7 sıra kuralı).

        Returns:
            KarantinaSatiri listesi; yoksa boş.
        """
        satirlar = []
        for mal_kabul in self._veri.mal_kabuller.values():
            if mal_kabul.iptal_bilgisi.iptal_edildi:
                continue
            for kalem in mal_kabul.mal_kabul_kalemleri:
                if not kalem.karantinalar:
                    continue
                kalanlar = self._karantina_kalanlari(mal_kabul.mal_kabul_no, kalem)
                if kalanlar:
                    satirlar.append(
                        KarantinaSatiri(
                            mal_kabul_no=mal_kabul.mal_kabul_no,
                            mal_kabul_kalem_no=kalem.kalem_no,
                            siparis_no=mal_kabul.siparis_no,
                            kalanlar=kalanlar,
                        )
                    )
        return satirlar
