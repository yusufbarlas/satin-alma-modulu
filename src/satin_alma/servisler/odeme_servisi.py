"""Ödeme servisi: ödeme kaydı ve iptali."""

from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    ODEME_YONTEMLERI,
    ONEKLER,
    OdemeYontemi,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import FaturaDurumu, Odeme, OdemeKalemi
from satin_alma.servisler.fatura_servisi import FaturaServisi
from satin_alma.servisler.ortak_kurallar import KalemGirdisi, gerekceyi_dogrula
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.tarihler import yerel_gun


class OdemeServisi:
    """Tedarikçi ödemelerini yönetir."""

    def __init__(self, veri: OrtakVeri, fatura: FaturaServisi) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            fatura: Fatura servisi.
        """
        self._veri = veri
        self._fatura = fatura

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
        kalan_borc = self._fatura.fatura_kalan_borc(fatura_no)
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
