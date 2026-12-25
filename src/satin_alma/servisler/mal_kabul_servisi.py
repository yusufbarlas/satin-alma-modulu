"""Mal kabul servisi: mal kabul, iptali ve karantina kararları."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARANTINA_KARAR_GEREKCELERI,
    ONEKLER,
    KapidaRedNedeni,
    KarantinaNedeni,
)
from satin_alma.eslestirme import KovaSonucu, kovalara_ayir
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import (
    FaturaDurumu,
    KarantinaKarari,
    MalKabul,
    MalKabulKalemi,
    NedenliMiktar,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
)
from satin_alma.para import net_fiyat_hesapla
from satin_alma.servisler.eslestirme_servisi import EslestirmeServisi
from satin_alma.servisler.ortak_kurallar import (
    KalemGirdisi,
    belge_tarihini_dogrula,
    gerekceyi_dogrula,
    siparisten_once_olamaz,
)
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.tarihler import yerel_gun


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


class MalKabulServisi:
    """Mal kabulleri ve karantinayı yönetir."""

    def __init__(self, veri: OrtakVeri, eslestirme: EslestirmeServisi) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            eslestirme: Eşleştirme servisi.
        """
        self._veri = veri
        self._eslestirme = eslestirme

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
            eslesen_faturalar=self._eslestirme.bekleyen_faturalari_eslestir(
                siparis_no, simdi
            ),
        )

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
