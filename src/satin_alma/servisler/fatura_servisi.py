"""Fatura servisi: fatura kaydı, kararları, iptali ve borç takibi."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import (
    AZAMI_VADE_GUN,
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARAR_GEREKCELERI,
    ONEKLER,
    VARSAYILAN_VADE_GUN,
    YASLANDIRMA_DILIMLERI,
    IskontoTuru,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import (
    Fatura,
    FaturaDurumu,
    FaturaKalemi,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
    TedarikciDurumu,
)
from satin_alma.para import iskontoyu_dogrula
from satin_alma.servisler.eslestirme_servisi import EslestirmeServisi
from satin_alma.servisler.ortak_kurallar import (
    KalemGirdisi,
    belge_tarihini_dogrula,
    gerekceyi_dogrula,
    siparisten_once_olamaz,
)
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.servisler.siparis_servisi import SiparisServisi
from satin_alma.servisler.tedarikci_servisi import TedarikciServisi
from satin_alma.tarihler import yerel_gun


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


class FaturaServisi:
    """Tedarikçi faturalarını yönetir."""

    def __init__(
        self,
        veri: OrtakVeri,
        tedarikci: TedarikciServisi,
        siparis: SiparisServisi,
        eslestirme: EslestirmeServisi,
    ) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            tedarikci: Tedarikçi servisi.
            siparis: Sipariş servisi.
            eslestirme: Eşleştirme servisi.
        """
        self._veri = veri
        self._tedarikci = tedarikci
        self._siparis = siparis
        self._eslestirme = eslestirme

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
        siparis_vadesi = self._siparis.siparis_bul(siparis_no).vade_gun
        return siparis_vadesi if siparis_vadesi is not None else VARSAYILAN_VADE_GUN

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
            self._eslestirme.eslestir(fatura_no, simdi=simdi)
        else:
            self._veri.kaydet(simdi)
        return fatura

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
