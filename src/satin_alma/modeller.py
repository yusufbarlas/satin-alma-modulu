from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TypeVar

from satin_alma.ayarlar import (
    BulguNedeni,
    EtiketliEnum,
    IskontoTuru,
    KapidaRedNedeni,
    KarantinaNedeni,
    Kategori,
    OdemeYontemi,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.para import net_fiyat_hesapla, tutar_yuvarla


class SiparisDurumu(EtiketliEnum):
    """Siparişin durumu."""

    TASLAK = "TASLAK", "Taslak"
    ONAYLANDI = "ONAYLANDI", "Onaylandı"


class FaturaDurumu(EtiketliEnum):
    """Faturanın durumu (üçlü eşleştirme sonucu ve sonrası)."""

    ESLESME_BEKLIYOR = "ESLESME_BEKLIYOR", "Eşleşme bekliyor"
    ONAYLANDI = "ONAYLANDI", "Onaylandı"
    BLOKE = "BLOKE", "Bloke"
    SERBEST = "SERBEST", "Serbest bırakıldı"
    REDDEDILDI = "REDDEDILDI", "Reddedildi"


class TalepDurumu(EtiketliEnum):
    """Satın alma talebinin durumu (onay talebin durumudur, E121)."""

    TASLAK = "TASLAK", "Taslak"
    ONAYLANDI = "ONAYLANDI", "Onaylandı"
    REDDEDILDI = "REDDEDILDI", "Reddedildi"


class TedarikciDurumu(EtiketliEnum):
    """Tedarikçi kartının durumu (E173).

    BLOKE yeni teklif, sipariş ve faturayı engeller; PASIF yeni teklif ve
    siparişi engeller. Açık işlerin kapanışı (mal kabul, ödeme) serbesttir.
    """

    AKTIF = "AKTIF", "Aktif"
    BLOKE = "BLOKE", "Bloke"
    PASIF = "PASIF", "Pasif"


class TeklifDurumu(EtiketliEnum):
    """Teklifin durumu."""

    ACIK = "ACIK", "Açık"
    REDDEDILDI = "REDDEDILDI", "Reddedildi"


SIPARIS_DURUM_GECISLERI = {
    SiparisDurumu.TASLAK: [SiparisDurumu.ONAYLANDI],
    SiparisDurumu.ONAYLANDI: [],
}

FATURA_DURUM_GECISLERI = {
    FaturaDurumu.ESLESME_BEKLIYOR: [
        FaturaDurumu.ONAYLANDI,
        FaturaDurumu.BLOKE,
        FaturaDurumu.REDDEDILDI,
    ],
    FaturaDurumu.BLOKE: [FaturaDurumu.SERBEST, FaturaDurumu.REDDEDILDI],
    FaturaDurumu.ONAYLANDI: [],
    FaturaDurumu.SERBEST: [],
    FaturaDurumu.REDDEDILDI: [],
}

TALEP_DURUM_GECISLERI = {
    TalepDurumu.TASLAK: [TalepDurumu.ONAYLANDI, TalepDurumu.REDDEDILDI],
    TalepDurumu.ONAYLANDI: [],
    TalepDurumu.REDDEDILDI: [],
}

TEKLIF_DURUM_GECISLERI = {
    TeklifDurumu.ACIK: [TeklifDurumu.REDDEDILDI],
    TeklifDurumu.REDDEDILDI: [],
}

# Tedarikçi kartı: bloke ve pasif geri alınabilir; pasiften blokeye geçiş
# yok (kullanılmayan kart bloke edilmez, E173).
TEDARIKCI_DURUM_GECISLERI = {
    TedarikciDurumu.AKTIF: [TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF],
    TedarikciDurumu.BLOKE: [TedarikciDurumu.AKTIF, TedarikciDurumu.PASIF],
    TedarikciDurumu.PASIF: [TedarikciDurumu.AKTIF],
}
D = TypeVar("D", bound=EtiketliEnum)


def gecisi_dogrula(
    belge_no: str,
    mevcut_durum: D,
    yeni_durum: D,
    gecis_tablosu: Mapping[D, Sequence[D]],
) -> None:
    """Durum geçişinin geçiş tablosunda izinli olup olmadığını kontrol eder.

    Siparis, Fatura, Talep ve Teklif'in durum_degistir metotlarının ortak
    kontrolü (E163). Hiçbir şeyi değiştirmez; durumu çağıran sınıf yazar.
    D her çağrıda tek bir enum türüne bağlanır (ör. SiparisDurumu); iki
    farklı enum türünü karıştırmak mypy hatasıdır.

    Args:
        belge_no: Hata mesajında gösterilen belge, ör. "SAS-0001".
        mevcut_durum: Belgenin şu anki durumu.
        yeni_durum: Hedef durum.
        gecis_tablosu: Durum → izinli hedef durumlar, ör.
            SIPARIS_DURUM_GECISLERI.

    Raises:
        IslemYapilamazError: Geçişe izin yoksa (26b).
    """
    if yeni_durum not in gecis_tablosu[mevcut_durum]:
        raise IslemYapilamazError(
            f"{belge_no}: {mevcut_durum} → {yeni_durum} geçişine izin yok",
            kod="26b",
        )


@dataclass
class OzelTolerans:
    """Tedarikçi ya da malzeme kartındaki isteğe bağlı tolerans (v2b Malzeme).

    Sipariş açılırken kategorinin genel toleransıyla birlikte
    değerlendirilir (eslestirme.gecerli_siniri_bul, E44); sonuç kalemin
    ToleransKopyasi'na yazılır. None = bu kart o alana karışmaz; 0 = hiç
    fark kabul edilmez. Yüzde alanları yüzde olarak tutulur (10 = %10).

    Attributes:
        fazla_teslimat_yuzde: Fazla teslimat toleransı, yüzde.
        fazla_teslimat_tl: Fazla teslimat toleransı, TL tavanı.
        asiri_sinir_yuzde: Aşırı teslimat sınırı, yüzde.
        asiri_sinir_tl: Aşırı teslimat sınırı, TL tavanı.
        fiyat_ust_yuzde: Fiyat üst sınırı, yüzde.
        fiyat_ust_tl: Fiyat üst sınırı, TL tavanı.
        fiyat_alt_yuzde: Fiyat alt sınırı, yüzde.
        fiyat_alt_tl: Fiyat alt sınırı, TL tavanı.
        anlasma_notu: Genelden gevşek değerin dayanağı, ör. "2026
            sözleşmesi, madde 4"; None ise gevşek değerler sayılmaz.
    """

    fazla_teslimat_yuzde: Decimal | None = None
    fazla_teslimat_tl: Decimal | None = None
    asiri_sinir_yuzde: Decimal | None = None
    asiri_sinir_tl: Decimal | None = None
    fiyat_ust_yuzde: Decimal | None = None
    fiyat_ust_tl: Decimal | None = None
    fiyat_alt_yuzde: Decimal | None = None
    fiyat_alt_tl: Decimal | None = None
    anlasma_notu: str | None = None


@dataclass
class IrtibatKisisi:
    """Tedarikçideki irtibat kişisi; kartın içinde liste (has-a, B1 OCPR).

    Attributes:
        ad: Zorunlu, ör. "Ayşe".
        soyad: Zorunlu, ör. "Yılmaz".
        telefon: İsteğe bağlı, ör. "0212 555 00 00".
        eposta: İsteğe bağlı; ajan teklif isteğini buraya gönderir (E133).
    """

    ad: str
    soyad: str
    telefon: str | None = None
    eposta: str | None = None


@dataclass
class Tedarikci:
    """Tedarikçi ana verisi (iş ortağı kartı).

    Belge değil, ana veridir; bu yüzden kayit_tarihi yoktur. Durum
    değişikliklerinin gerekçesi ve zamanı olaylarda tutulur (E152, E173).

    Attributes:
        tedarikci_kodu: Sistemin verdiği kod, ör. "TED-0001".
        tedarikci_adi: Listede görünen kısa ad, ör. "ABC Kırtasiye".
        firma_adi: Resmi unvan; isteğe bağlı, verilmezse None.
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
        vkn: 10 haneli VKN ya da 11 haneli TCKN, ör. "1234567890"; yeni
            kartta zorunlu, eski kartlarda None (E173).
        durum: AKTIF, BLOKE ya da PASIF (TedarikciDurumu).
        vade_gun: Ödeme vadesi (gün); siparişe kopyalanır. Yeni kartta
            verilmezse VARSAYILAN_VADE_GUN, eski kartlarda None (E173).
        irtibat_kisileri: IrtibatKisisi listesi; boş başlar.
        durum_gerekcesi: Son durum değişikliğinin gerekçesi
            (TEDARIKCI_DURUM_GEREKCELERI), ör. "KALITE_SORUNU"; SAP'de
            satıcı kartındaki bloke nedeni. Değişikliğin zamanı olaylarda.
        durum_notu: Gerekçe açıklaması; DIGER seçildiyse zorunlu.
        ozel_tolerans: Bu tedarikçiye özel tolerans; boş = kategori geçerli.
    """

    tedarikci_kodu: str
    tedarikci_adi: str
    firma_adi: str | None = None
    olusturma_zamani: datetime | None = None
    vkn: str | None = None
    durum: TedarikciDurumu = TedarikciDurumu.AKTIF
    vade_gun: int | None = None
    irtibat_kisileri: list[IrtibatKisisi] = field(default_factory=list)
    durum_gerekcesi: str | None = None
    durum_notu: str | None = None
    ozel_tolerans: OzelTolerans = field(default_factory=OzelTolerans)

    def durum_degistir(self, yeni_durum: TedarikciDurumu) -> None:
        """Durumu TEDARIKCI_DURUM_GECISLERI'ndeki izinli geçişe göre değiştirir.

        Raises:
            IslemYapilamazError: Geçişe izin yoksa (26b; servis önce 29b ile
                kontrol eder, bu güvenlik ağıdır).
        """
        gecisi_dogrula(
            self.tedarikci_kodu, self.durum, yeni_durum, TEDARIKCI_DURUM_GECISLERI
        )
        self.durum = yeni_durum


@dataclass
class Malzeme:
    """Malzeme ana verisi (malzeme kartı; SAP MATNR, B1 OITM).

    Talep, teklif ve sipariş kalemi malzeme kodunu taşır; ad, birim,
    kategori, miktar tavanı ve dönüşüm katsayısı kalem açılırken karttan
    kopyalanır (E158). Belge değil, ana veridir; kayit_tarihi yoktur.

    Attributes:
        malzeme_kodu: Sistemin verdiği kod, ör. "MLZ-0001".
        malzeme_adi: Kısa ad, ör. "A4 Fotokopi Kağıdı".
        temel_birim: Stok ve dönüşüm birimi, ör. "adet"; küçük harf.
        kategori: SARF ya da STRATEJIK; tolerans buna göre seçilir.
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
        miktar_tavani: Fazla teslimat toleransına adet tavanı; None = yok
            (E48); kaleme kopyalanır.
        birim_donusumleri: Ek birim → kaç temel birim, ör.
            {"koli": Decimal("12")}; boş başlar.
        ozel_tolerans: Bu malzemeye özel tolerans; boş = kategori geçerli.
    """

    malzeme_kodu: str
    malzeme_adi: str
    temel_birim: str
    kategori: Kategori
    olusturma_zamani: datetime | None = None
    miktar_tavani: Decimal | None = None
    birim_donusumleri: dict[str, Decimal] = field(default_factory=dict)
    ozel_tolerans: OzelTolerans = field(default_factory=OzelTolerans)


@dataclass
class IptalBilgisi:
    """Belgenin iptal kartı; sipariş, mal kabul ve faturada birer tane (has-a).

    Belge açılırken boş kurulur; sadece iptal_et doldurur. İptal bir durum
    değil, ayrı bilgidir ve geri dönmez.

    Attributes:
        iptal_edildi: Belge iptal edildiyse True.
        iptal_gerekcesi: IPTAL_GEREKCELERI'ndeki kod, ör. "VAZGECILDI".
        iptal_notu: Serbest açıklama; DIGER seçildiyse zorunlu (servis kontrol eder).
        iptal_tarihi: İptal tarihi, ör. date(2026, 11, 2).
    """

    iptal_edildi: bool = False
    iptal_gerekcesi: str | None = None
    iptal_notu: str | None = None
    iptal_tarihi: date | None = None

    def iptal_et(self, gerekce: str, notu: str | None, tarih: date) -> None:
        """Belgeyi iptal edilmiş olarak işaretler; değer döndürmez.

        Gerekçenin listede olup olmadığını model kontrol etmez, servis
        kontrol eder (12a, E62, E71).

        Args:
            gerekce: İptal gerekçesi kodu, ör. "VAZGECILDI".
            notu: Açıklama ya da None (`not` ayrılmış kelime olduğu için notu).
            tarih: İptal tarihi, ör. date(2026, 11, 2); servis verir (E53).

        Raises:
            IslemYapilamazError: Belge zaten iptal edilmişse (8b, 9b, 11b).
        """
        if self.iptal_edildi:
            raise IslemYapilamazError(
                "Belge zaten iptal edilmiş; iptal geri alınamaz",
                kod="26a",
            )
        self.iptal_edildi = True
        self.iptal_gerekcesi = gerekce
        self.iptal_notu = notu
        self.iptal_tarihi = tarih


@dataclass
class ToleransKopyasi:
    """Sipariş açılırken ayardan kopyalanan tolerans değerleri (E59, E80).

    SiparisKalemi'nin içinde durur (has-a). Ayar sonradan değişse de eski
    siparişin kuralı değişmez (anlık görüntü, snapshot). Yüzde alanları
    yüzde olarak tutulur (10 = %10); None = tanımsız sınır.

    Attributes:
        fazla_teslimat_yuzde: Fazla teslimat toleransı, yüzde.
        fazla_teslimat_tl: Fazla teslimat toleransı, TL tavanı.
        asiri_sinir_yuzde: Aşırı teslimat sınırı, yüzde.
        asiri_sinir_tl: Aşırı teslimat sınırı, TL tavanı.
        fiyat_ust_yuzde: Fiyat üst sınırı, yüzde.
        fiyat_ust_tl: Fiyat üst sınırı, TL tavanı.
        fiyat_alt_yuzde: Fiyat alt sınırı, yüzde.
        fiyat_alt_tl: Fiyat alt sınırı, TL tavanı.
        kucuk_fark_esigi: Bu tutarın altındaki fark yok sayılır (E40); hiç None olmaz.
    """

    fazla_teslimat_yuzde: Decimal | None
    fazla_teslimat_tl: Decimal | None
    asiri_sinir_yuzde: Decimal | None
    asiri_sinir_tl: Decimal | None
    fiyat_ust_yuzde: Decimal | None
    fiyat_ust_tl: Decimal | None
    fiyat_alt_yuzde: Decimal | None
    fiyat_alt_tl: Decimal | None
    kucuk_fark_esigi: Decimal


@dataclass
class SiparisKalemi:
    """Siparişin bir satırı: ne, ne kadar, kaça (sipariş kalemi).

    Net fiyat saklanmaz, her seferinde hesaplanır (E30).

    Attributes:
        kalem_no: Sipariş içindeki numara: 10, 20, 30 (KALEM_NO_ARTISI).
        malzeme_adi: Ürün adı, ör. "Defter".
        miktar: Sipariş miktarı (> 0), ör. Decimal("10").
        birim: "adet", "kg" ya da "metre".
        birim_fiyat: İskonto öncesi birim fiyat, ör. Decimal("12.50").
        kategori: "SARF" ya da "STRATEJIK"; tolerans buna göre seçilir.
        tolerans: Açılış anındaki tolerans kopyası (ToleransKopyasi).
        iskonto_turu: "ORAN" (yüzde) ya da "TUTAR" (adet başına TL).
        iskonto_degeri: İskonto değeri; varsayılan 0.
        miktar_tavani: Fazla teslimat toleransına adet tavanı; None = yok (E48).
        talep_no: Bağlı talep, ör. "TLP-0001"; talepsiz siparişte None (E120).
        talep_kalem_no: Bağlı talep kalemi, ör. 10; talep_no ile birlikte.
        teklif_no: Bağlı teklif, ör. "TKL-0001"; teklifsiz siparişte None.
        teklif_kalem_no: Bağlı teklif kalemi, ör. 10; teklif_no ile birlikte.
        malzeme_kodu: Malzeme kartı, ör. "MLZ-0001"; eski kalemlerde None.
        donusum_katsayisi: 1 kalem birimi kaç temel birim (temel birimde 1);
            eski kalemlerde None.
    """

    kalem_no: int
    malzeme_adi: str
    miktar: Decimal
    birim: str
    birim_fiyat: Decimal
    kategori: Kategori
    tolerans: ToleransKopyasi
    iskonto_turu: IskontoTuru = IskontoTuru.ORAN
    iskonto_degeri: Decimal = Decimal("0")
    miktar_tavani: Decimal | None = None
    talep_no: str | None = None
    talep_kalem_no: int | None = None
    teklif_no: str | None = None
    teklif_kalem_no: int | None = None
    malzeme_kodu: str | None = None
    donusum_katsayisi: Decimal | None = None

    def tutar(self) -> Decimal:
        """Kalem tutarı: miktar × net birim fiyat; tek kez yuvarlanır (E35).

        Returns:
            Kalem tutarı (Decimal, 2 hane), ör. 10 × 11.25 → Decimal("112.50").
        """
        net_fiyat = net_fiyat_hesapla(
            self.birim_fiyat, self.iskonto_turu, self.iskonto_degeri
        )
        return tutar_yuvarla(net_fiyat * self.miktar)


@dataclass
class Siparis:
    """Satın alma siparişi (purchase order): tedarikçiye verilen söz.

    Durum TASLAK ile başlar, onayla ONAYLANDI olur; durumu sadece
    durum_degistir değiştirir (E86). İptal durum değil, iptal_bilgisi'dir.

    Attributes:
        siparis_no: Sistemin verdiği numara, ör. "SAS-0001".
        tedarikci_kodu: Tedarikçinin kodu, ör. "TED-0001"; sonradan değişmez (E42).
        siparis_kalemleri: SiparisKalemi listesi; en az 1 kalem.
        kayit_tarihi: Kayıt tarihi (posting date), ör. date(2026, 11, 2) (E53).
        durum: "TASLAK" ya da "ONAYLANDI".
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
        vade_gun: Tedarikçi kartından kopyalanan vade (gün); faturanın
            varsayılanı. Eski kayıtlarda None (E173).
    """

    siparis_no: str
    tedarikci_kodu: str
    siparis_kalemleri: list[SiparisKalemi]
    kayit_tarihi: date
    durum: SiparisDurumu = SiparisDurumu.TASLAK
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    olusturma_zamani: datetime | None = None
    vade_gun: int | None = None

    def genel_toplam(self) -> Decimal:
        """Bütün kalem tutarlarının toplamı.

        Returns:
            Sipariş toplamı (Decimal); her kalem kendi içinde yuvarlanmıştır.
        """
        toplam = Decimal("0")
        for kalem in self.siparis_kalemleri:
            toplam += kalem.tutar()
        return toplam

    def durum_degistir(self, yeni_durum: SiparisDurumu) -> None:
        """Durumu SIPARIS_DURUM_GECISLERI'ndeki izinli geçişe göre değiştirir.

        Args:
            yeni_durum: Hedef durum, ör. "ONAYLANDI".

        Raises:
            IslemYapilamazError: Geçişe izin yoksa (ör. ONAYLANDI → TASLAK).
        """
        gecisi_dogrula(self.siparis_no, self.durum, yeni_durum, SIPARIS_DURUM_GECISLERI)
        self.durum = yeni_durum


@dataclass
class NedenliMiktar:
    """Karantina ya da kapıda red için bir neden ve miktarı (E110).

    MalKabulKalemi'nin karantinalar / kapida_redler listelerinin elemanı;
    MalKabulDagitimi ile aynı kalıp.

    Attributes:
        neden: Neden kodu (KarantinaNedeni ya da KapidaRedNedeni),
            ör. "IADE_BEKLIYOR".
        miktar: O nedene düşen miktar (> 0), ör. Decimal("2").
    """

    neden: KarantinaNedeni | KapidaRedNedeni
    miktar: Decimal


@dataclass
class MalKabulKalemi:
    """Mal kabulün bir satırı: bir sipariş kalemine gelen malın üç kovası.

    Gelen = kabul + karantina toplamı + kapıda red toplamı (hesaplanır,
    saklanmaz). Eşleştirme sadece kabul_edilen_miktar'a bakar (Karar 4).
    Karantina ve kapıda red nedenli miktar listesidir; tek kalemde
    birden çok neden olabilir (E110).

    Attributes:
        kalem_no: Mal kabulün kendi satır numarası: 10, 20, 30 (R6).
        siparis_kalem_no: Hangi sipariş kalemine ait, ör. 10.
        kabul_edilen_miktar: Depoya kabul edilen miktar (≥ 0).
        karantinalar: NedenliMiktar listesi (KARAR_BEKLIYOR /
            IADE_BEKLIYOR); yoksa [].
        kapida_redler: NedenliMiktar listesi (ASIRI_TESLIMAT /
            YANLIS_URUN); yoksa [].
    """

    kalem_no: int
    siparis_kalem_no: int
    kabul_edilen_miktar: Decimal
    karantinalar: list[NedenliMiktar] = field(default_factory=list)
    kapida_redler: list[NedenliMiktar] = field(default_factory=list)

    def karantina_miktari(self) -> Decimal:
        """Karantinadaki toplam miktar (bütün nedenler).

        Returns:
            Decimal, ör. 2 KARAR_BEKLIYOR + 2 IADE_BEKLIYOR → Decimal("4").
        """
        toplam = Decimal("0")
        for karantina in self.karantinalar:
            toplam += karantina.miktar
        return toplam

    def kapida_red_miktari(self) -> Decimal:
        """Kapıda reddedilen toplam miktar (bütün nedenler).

        Returns:
            Decimal, ör. 2 YANLIS_URUN + 2 ASIRI_TESLIMAT → Decimal("4").
        """
        toplam = Decimal("0")
        for red in self.kapida_redler:
            toplam += red.miktar
        return toplam


@dataclass
class MalKabul:
    """Mal kabul belgesi (goods receipt): depoya gelen malın kaydı.

    Attributes:
        mal_kabul_no: Bizim iç numaramız, ör. "MKB-0001".
        siparis_no: Bağlı olduğu sipariş, ör. "SAS-0001".
        mal_kabul_kalemleri: MalKabulKalemi listesi.
        kayit_tarihi: Malın sisteme girildiği gün (E53).
        mal_kabul_notu: İsteğe bağlı açıklama.
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        belge_tarihi: İrsaliye tarihi (SAP BLDAT); verilmezse kayıt tarihi;
            eski kayıtlarda None (E156).
        irsaliye_no: Tedarikçinin irsaliye numarası (SAP LFSNR); isteğe
            bağlı (E156).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
    """

    mal_kabul_no: str
    siparis_no: str
    mal_kabul_kalemleri: list[MalKabulKalemi]
    kayit_tarihi: date
    mal_kabul_notu: str | None = None
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    belge_tarihi: date | None = None
    irsaliye_no: str | None = None
    olusturma_zamani: datetime | None = None


@dataclass
class KarantinaKarari:
    """Karantinadaki mal için verilen kararın ayrı kaydı (Karar 6-7, E86).

    Mal kabul belgesi değişmez; kalan karantina = karantina toplamı −
    kararlar (hesaplanır). v1a'da karar sadece "IADE"; "KABUL" v2'de.

    Attributes:
        mal_kabul_no: Hangi mal kabul, ör. "MKB-0001".
        mal_kabul_kalem_no: Hangi mal kabul kalemi, ör. 10.
        karar: "IADE" (v2: + "KABUL").
        miktar: Karar verilen miktar; kısmi olabilir, ör. Decimal("3").
        karar_gerekcesi: KARANTINA_KARAR_GEREKCELERI kodu,
            ör. "FAZLA_KABUL_EDILMEDI".
        kayit_tarihi: Kararın günü, ör. date(2026, 11, 2) (E53).
        karar_notu: Açıklama; DIGER seçildiyse zorunlu (servis kontrol eder).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
    """

    mal_kabul_no: str
    mal_kabul_kalem_no: int
    karar: str
    miktar: Decimal
    karar_gerekcesi: str
    kayit_tarihi: date
    karar_notu: str | None = None
    olusturma_zamani: datetime | None = None


@dataclass
class MalKabulDagitimi:
    """Fatura kaleminin bir mal kabulden kapattığı miktar (E41).

    "Bu fatura hangi teslimatı kapatıyor?" sorusunun cevabı; eşleştirme okumaz.

    Attributes:
        mal_kabul_no: Kapatılan mal kabul, ör. "MKB-0001".
        miktar: O mal kabulden kapatılan miktar (> 0), ör. Decimal("6").
    """

    mal_kabul_no: str
    miktar: Decimal


@dataclass
class FaturaKalemi:
    """Faturanın bir satırı: hangi sipariş kalemi, kaç adet, kaça.

    Dağıtım bekleyen faturada boştur; eşleşmede sadece dagitimi_yaz ile
    yazılır (E107).

    Attributes:
        kalem_no: Faturanın kendi satır numarası: 10, 20, 30 (R6).
        siparis_kalem_no: Faturalanan sipariş kalemi, ör. 10.
        miktar: Faturalanan miktar (> 0), ör. Decimal("10").
        birim_fiyat: Faturadaki iskonto öncesi birim fiyat.
        mal_kabul_dagitimi: MalKabulDagitimi listesi; bekleyen faturada [].
        iskonto_turu: "ORAN" (yüzde) ya da "TUTAR" (adet başına TL).
        iskonto_degeri: Tedarikçinin faturada yazdığı iskonto; varsayılan 0.
        faturadaki_malzeme_kodu: Faturadaki ürünün malzeme kodu (beyan);
            None = kontrol edilmedi. Sipariş kalemiyle karşılaştırılır.
    """

    kalem_no: int
    siparis_kalem_no: int
    miktar: Decimal
    birim_fiyat: Decimal
    mal_kabul_dagitimi: list[MalKabulDagitimi]
    iskonto_turu: IskontoTuru = IskontoTuru.ORAN
    iskonto_degeri: Decimal = Decimal("0")
    faturadaki_malzeme_kodu: str | None = None

    def tutar(self) -> Decimal:
        """Kalem tutarı: miktar × net birim fiyat; tek kez yuvarlanır (E35).

        Returns:
            Kalem tutarı (Decimal, 2 hane).
        """
        net_fiyat = net_fiyat_hesapla(
            self.birim_fiyat, self.iskonto_turu, self.iskonto_degeri
        )
        return tutar_yuvarla(net_fiyat * self.miktar)

    def dagitimi_yaz(self, dagitimlar: list[MalKabulDagitimi]) -> None:
        """Mal kabul dağıtımını kontrol edip yazar; değer döndürmez (E107).

        Hata olursa alan değişmez.

        Args:
            dagitimlar: MalKabulDagitimi listesi, ör.
                [MalKabulDagitimi("MKB-0001", Decimal("6")),
                 MalKabulDagitimi("MKB-0002", Decimal("4"))].

        Raises:
            GecersizGirisError: Liste boşsa, bir miktar 0 ya da eksiyse ya da
                miktarların toplamı fatura kalemi miktarına eşit değilse (6c).
        """
        if not dagitimlar:
            raise GecersizGirisError(
                f"Kalem {self.kalem_no}: mal kabul dağıtımı boş olamaz",
                kod="6c",
            )
        toplam = Decimal("0")
        for dagitim in dagitimlar:
            if dagitim.miktar <= 0:
                raise GecersizGirisError(
                    f"Kalem {self.kalem_no}: {dagitim.mal_kabul_no} dağıtım "
                    f"miktarı 0'dan büyük olmalı ({dagitim.miktar})",
                    kod="6c",
                )
            toplam += dagitim.miktar
        if toplam != self.miktar:
            raise GecersizGirisError(
                f"Kalem {self.kalem_no}: dağıtım toplamı {toplam}, "
                f"fatura kalemi miktarı {self.miktar}; eşit olmalı",
                kod="6c",
            )
        self.mal_kabul_dagitimi = dagitimlar


@dataclass
class Fatura:
    """Tedarikçi faturası (supplier invoice); eşleştirme sonucu durumunda tutulur.

    Durum ESLESME_BEKLIYOR ile başlar; durumu sadece durum_degistir
    değiştirir. İptal durum değil, iptal_bilgisi'dir.

    Attributes:
        fatura_no: Bizim iç numaramız, ör. "FTR-0001".
        tedarikci_fatura_no: Tedarikçinin kendi fatura numarası, ör. "F-1001".
        siparis_no: Faturanın bağlı olduğu sipariş, ör. "SAS-0001".
        fatura_kalemleri: FaturaKalemi listesi; en az 1 kalem.
        kayit_tarihi: Sisteme girildiği gün, ör. date(2026, 11, 2) (E53).
        durum: ESLESME_BEKLIYOR, ONAYLANDI, BLOKE, SERBEST ya da REDDEDILDI.
        bloke_neden_kodlari: Son eşleştirmenin neden kodları; boş başlar (E36).
        karar_gerekcesi: Serbest bırak / reddet gerekçesi (KARAR_GEREKCELERI).
        karar_notu: Karar açıklaması; DIGER seçildiyse zorunlu (servis kontrol eder).
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        karar_tarihi: Serbest bırak / reddet günü, ör. date(2026, 11, 2); karar
        verilene kadar None (E113).
        belge_tarihi: Faturanın üstündeki tarih (SAP BLDAT); vadenin baz
            tarihi; yeni faturada zorunlu, eski kayıtlarda None (E156).
        vade_gun: Ödeme vadesi (gün), faturaya kopya; eski kayıtlarda None
            (E166).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
        tedarikci_vkn: Faturanın üstündeki tedarikçi VKN'si (beyan);
            isteğe bağlı, kartla karşılaştırılır (E173).
    """

    fatura_no: str
    tedarikci_fatura_no: str
    siparis_no: str
    fatura_kalemleri: list[FaturaKalemi]
    kayit_tarihi: date
    durum: FaturaDurumu = FaturaDurumu.ESLESME_BEKLIYOR
    bloke_neden_kodlari: list[BulguNedeni] = field(default_factory=list)
    karar_gerekcesi: str | None = None
    karar_notu: str | None = None
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    karar_tarihi: date | None = None
    belge_tarihi: date | None = None
    vade_gun: int | None = None
    olusturma_zamani: datetime | None = None
    tedarikci_vkn: str | None = None

    def vade_tarihi(self) -> date | None:
        """Faturanın son ödeme gününü hesaplar: belge tarihi + vade günü.

        Vade elle yazılmaz, hesaplanır (E166); baz tarih faturanın üstündeki
        tarihtir (E156). Eski faturada ikisinden biri yoksa vade bilinmez.

        Returns:
            Vade tarihi, ör. 01.12.2026 + 30 gün → date(2026, 12, 31);
            belge_tarihi ya da vade_gun None ise None.
        """
        if self.belge_tarihi is None or self.vade_gun is None:
            return None
        return self.belge_tarihi + timedelta(days=self.vade_gun)

    def genel_toplam(self) -> Decimal:
        """Bütün kalem tutarlarının toplamı.

        Returns:
            Fatura toplamı (Decimal).
        """
        toplam = Decimal("0")
        for kalem in self.fatura_kalemleri:
            toplam += kalem.tutar()
        return toplam

    def durum_degistir(self, yeni_durum: FaturaDurumu) -> None:
        """Durumu FATURA_DURUM_GECISLERI'ndeki izinli geçişe göre değiştirir.

        Args:
            yeni_durum: Hedef durum, ör. "BLOKE".

        Raises:
            IslemYapilamazError: Geçişe izin yoksa (ör. ONAYLANDI → BLOKE).
        """
        gecisi_dogrula(self.fatura_no, self.durum, yeni_durum, FATURA_DURUM_GECISLERI)
        self.durum = yeni_durum


@dataclass
class TalepKalemi:
    """Talebin bir satırı: ne, ne kadar isteniyor (E121).

    Fiyat zorunlu değildir; tahmini fiyat bilgi içindir (SAP değerleme
    fiyatı; v3'te bütçe kontrolü).

    Attributes:
        kalem_no: Talep içindeki numara: 10, 20, 30 (KALEM_NO_ARTISI).
        malzeme_adi: Ürün adı, ör. "Defter".
        miktar: İstenen miktar (> 0), ör. Decimal("10").
        birim: "adet", "kg" ya da "metre".
        kategori: "SARF" ya da "STRATEJIK".
        tahmini_birim_fiyat: Tahmini birim fiyat; verilmezse None.
        istenen_teslim_tarihi: Malın istendiği gün; isteğe bağlı (E167).
        malzeme_kodu: Malzeme kartı, ör. "MLZ-0001"; eski kalemlerde None.
        donusum_katsayisi: 1 kalem birimi kaç temel birim; eski kalemlerde
            None.
    """

    kalem_no: int
    malzeme_adi: str
    miktar: Decimal
    birim: str
    kategori: Kategori
    tahmini_birim_fiyat: Decimal | None = None
    istenen_teslim_tarihi: date | None = None
    malzeme_kodu: str | None = None
    donusum_katsayisi: Decimal | None = None


@dataclass
class Talep:
    """Satın alma talebi (purchase requisition): "şu malzeme lazım" isteği.

    Durum TASLAK ile başlar; onaylanırsa ONAYLANDI, reddedilirse
    REDDEDILDI olur ve kilitlenir (T3). Durumu sadece durum_degistir
    değiştirir. İptal durum değil, iptal_bilgisi'dir (E121).

    Attributes:
        talep_no: Sistemin verdiği numara, ör. "TLP-0001".
        talep_eden: Talebi yapan kişi ya da birim (serbest metin, zorunlu;
            v3'te kullanıcı).
        talep_kalemleri: TalepKalemi listesi; en az 1 kalem.
        kayit_tarihi: Kayıt tarihi, ör. date(2026, 11, 2) (E53).
        durum: "TASLAK", "ONAYLANDI" ya da "REDDEDILDI".
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        karar_gerekcesi: Red gerekçesi (KARAR_GEREKCELERI["TALEP_RED"]);
            onay gerekçesizdir (T2).
        karar_notu: Karar açıklaması; DIGER seçildiyse zorunlu (servis kontrol eder).
        karar_tarihi: Onay / red günü; karar verilene kadar None (E113).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
    """

    talep_no: str
    talep_eden: str
    talep_kalemleri: list[TalepKalemi]
    kayit_tarihi: date
    durum: TalepDurumu = TalepDurumu.TASLAK
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    karar_gerekcesi: str | None = None
    karar_notu: str | None = None
    karar_tarihi: date | None = None
    olusturma_zamani: datetime | None = None

    def durum_degistir(self, yeni_durum: TalepDurumu) -> None:
        """Durumu TALEP_DURUM_GECISLERI'ndeki izinli geçişe göre değiştirir.

        Args:
            yeni_durum: Hedef durum, ör. "ONAYLANDI".

        Raises:
            IslemYapilamazError: Geçişe izin yoksa (ör. ONAYLANDI → REDDEDILDI;
                26b, servis önce 18b verir).
        """
        gecisi_dogrula(self.talep_no, self.durum, yeni_durum, TALEP_DURUM_GECISLERI)
        self.durum = yeni_durum


@dataclass
class TeklifKalemi:
    """Teklifin bir satırı: tedarikçinin bir malzeme için verdiği fiyat (E122).

    Alanlar sipariş kalemiyle aynıdır, tolerans yoktur (K4: toleransa
    siparişe geçerken kategoriden bakılır). Talebe bağlıysa malzeme,
    birim ve kategori talepten gelir (B6).

    Attributes:
        kalem_no: Teklif içindeki numara: 10, 20, 30.
        malzeme_adi: Ürün adı, ör. "Defter".
        miktar: Teklif edilen miktar (> 0).
        birim: "adet", "kg" ya da "metre".
        kategori: "SARF" ya da "STRATEJIK".
        birim_fiyat: İskonto öncesi birim fiyat, ör. Decimal("12.50").
        iskonto_turu: "ORAN" (yüzde) ya da "TUTAR" (adet başına TL).
        iskonto_degeri: İskonto değeri; varsayılan 0.
        talep_no: Bağlı talep, ör. "TLP-0001"; talepsiz teklifte None (K5).
        talep_kalem_no: Bağlı talep kalemi, ör. 10; talep_no ile birlikte.
        malzeme_kodu: Malzeme kartı, ör. "MLZ-0001"; eski kalemlerde None.
        donusum_katsayisi: 1 kalem birimi kaç temel birim; eski kalemlerde
            None.
    """

    kalem_no: int
    malzeme_adi: str
    miktar: Decimal
    birim: str
    kategori: Kategori
    birim_fiyat: Decimal
    iskonto_turu: IskontoTuru = IskontoTuru.ORAN
    iskonto_degeri: Decimal = Decimal("0")
    talep_no: str | None = None
    talep_kalem_no: int | None = None
    malzeme_kodu: str | None = None
    donusum_katsayisi: Decimal | None = None

    def tutar(self) -> Decimal:
        """Kalem tutarı: miktar × net birim fiyat; tek kez yuvarlanır (E35).

        Returns:
            Kalem tutarı (Decimal, 2 hane).
        """
        net_fiyat = net_fiyat_hesapla(
            self.birim_fiyat, self.iskonto_turu, self.iskonto_degeri
        )
        return tutar_yuvarla(net_fiyat * self.miktar)


@dataclass
class Teklif:
    """Tedarikçi teklifi (quotation): bir tedarikçinin fiyat ve şart önerisi.

    Durum ACIK ile başlar; reddedilirse REDDEDILDI olur. "Siparişe dönüştü"
    saklanmaz, servis hesaplar (R4). İptal durum değil, iptal_bilgisi'dir
    (E122).

    Attributes:
        teklif_no: Sistemin verdiği numara, ör. "TKL-0001".
        tedarikci_kodu: Teklifi veren tedarikçi, ör. "TED-0001".
        teklif_kalemleri: TeklifKalemi listesi; en az 1 kalem.
        kayit_tarihi: Kayıt tarihi, ör. date(2026, 11, 2) (E53).
        durum: "ACIK" ya da "REDDEDILDI".
        tedarikci_teklif_no: Tedarikçinin kendi teklif numarası; isteğe bağlı.
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        karar_gerekcesi: Red gerekçesi (KARAR_GEREKCELERI["TEKLIF_RED"]).
        karar_notu: Karar açıklaması; DIGER seçildiyse zorunlu (servis kontrol eder).
        karar_tarihi: Red günü; karar verilene kadar None (E113).
        belge_tarihi: Tedarikçinin teklif tarihi; isteğe bağlı (E156).
        gecerlilik_tarihi: Teklifin son geçerli günü; isteğe bağlı (E167).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
    """

    teklif_no: str
    tedarikci_kodu: str
    teklif_kalemleri: list[TeklifKalemi]
    kayit_tarihi: date
    durum: TeklifDurumu = TeklifDurumu.ACIK
    tedarikci_teklif_no: str | None = None
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    karar_gerekcesi: str | None = None
    karar_notu: str | None = None
    karar_tarihi: date | None = None
    belge_tarihi: date | None = None
    gecerlilik_tarihi: date | None = None
    olusturma_zamani: datetime | None = None

    def genel_toplam(self) -> Decimal:
        """Bütün kalem tutarlarının toplamı.

        Returns:
            Teklif toplamı (Decimal).
        """
        toplam = Decimal("0")
        for kalem in self.teklif_kalemleri:
            toplam += kalem.tutar()
        return toplam

    def durum_degistir(self, yeni_durum: TeklifDurumu) -> None:
        """Durumu TEKLIF_DURUM_GECISLERI'ndeki izinli geçişe göre değiştirir.

        Args:
            yeni_durum: Hedef durum, ör. "REDDEDILDI".

        Raises:
            IslemYapilamazError: Geçişe izin yoksa (ör. REDDEDILDI → ACIK;
                26b, servis önce 21b verir).
        """
        gecisi_dogrula(self.teklif_no, self.durum, yeni_durum, TEKLIF_DURUM_GECISLERI)
        self.durum = yeni_durum


@dataclass
class OdemeKalemi:
    """Ödemenin bir satırı: hangi faturaya ne kadar ödendi (E123).

    Bağ kalemdedir (E120); tek ödeme aynı tedarikçinin birden çok
    faturasını kapatabilir (O2).

    Attributes:
        kalem_no: Ödeme içindeki numara: 10, 20, 30.
        fatura_no: Ödenen fatura, ör. "FTR-0001".
        tutar: Bu faturaya ödenen tutar (> 0, kalan borcu aşamaz; O3),
            ör. Decimal("600").
    """

    kalem_no: int
    fatura_no: str
    tutar: Decimal


@dataclass
class Odeme:
    """Giden ödeme (outgoing payment): tedarikçiye yapılan ödeme (E123).

    Durum alanı yoktur; yanlış ödeme iptal_bilgisi ile ters kayda alınır
    (SAP reversal). Faturanın kalan borcu saklanmaz, servis hesaplar (R4).

    Attributes:
        odeme_no: Sistemin verdiği numara, ör. "ODM-0001".
        tedarikci_kodu: Ödenen tedarikçi, ör. "TED-0001".
        odeme_yontemi: ODEME_YONTEMLERI'nden biri: "HAVALE_EFT" ya da "NAKIT".
        odeme_kalemleri: OdemeKalemi listesi; en az 1 kalem.
        kayit_tarihi: Ödeme günü, ör. date(2026, 11, 2) (E53).
        odeme_notu: Açıklama; isteğe bağlı.
        iptal_bilgisi: Boş kurulan iptal kartı (IptalBilgisi).
        olusturma_zamani: Sistemin kaydı oluşturduğu an (UTC, zaman
            dilimli); eski kayıtlarda None = bilinmiyor (E155).
    """

    odeme_no: str
    tedarikci_kodu: str
    odeme_yontemi: OdemeYontemi
    odeme_kalemleri: list[OdemeKalemi]
    kayit_tarihi: date
    odeme_notu: str | None = None
    iptal_bilgisi: IptalBilgisi = field(default_factory=IptalBilgisi)
    olusturma_zamani: datetime | None = None

    def toplam(self) -> Decimal:
        """Bütün ödeme kalemlerinin toplamı.

        OdemeKalemi'nde tutar bir alandır (parantezsiz), sipariş ve fatura
        kalemlerindeki gibi metot değildir.

        Returns:
            Ödeme toplamı (Decimal), ör. 600 + 400 → Decimal("1000").
        """
        toplam = Decimal("0")
        for kalem in self.odeme_kalemleri:
            toplam += kalem.tutar
        return toplam
