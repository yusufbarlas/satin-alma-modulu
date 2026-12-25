"""Teklif servisi: teklif kaydetme, red ve iptal."""

from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARAR_GEREKCELERI,
    ONEKLER,
    IskontoTuru,
    Kategori,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import TedarikciDurumu, Teklif, TeklifDurumu, TeklifKalemi
from satin_alma.servisler.kalem_kurallari import KalemKurallari
from satin_alma.servisler.ortak_kurallar import (
    KalemGirdisi,
    belge_tarihini_dogrula,
    gerekceyi_dogrula,
)
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.servisler.tedarikci_servisi import TedarikciServisi
from satin_alma.tarihler import tarihi_yaz, yerel_gun


class TeklifServisi:
    """Tedarikçi tekliflerini yönetir."""

    def __init__(
        self, veri: OrtakVeri, kalem: KalemKurallari, tedarikci: TedarikciServisi
    ) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            kalem: Kalem kuralları.
            tedarikci: Tedarikçi servisi.
        """
        self._veri = veri
        self._kalem = kalem
        self._tedarikci = tedarikci

    def teklif_kaydet(
        self,
        tedarikci_kodu: str,
        kalemler: list[KalemGirdisi],
        tedarikci_teklif_no: str | None = None,
        belge_tarihi: date | None = None,
        gecerlilik_tarihi: date | None = None,
        tarih: date | None = None,
    ) -> Teklif:
        """Tedarikçinin teklifini ACIK olarak kaydeder ve döndürür (E122).

        siparis_ac'ın kalıbı: kalem bir talep kalemine bağlanabilir; o
        zaman malzeme adı, birim ve kategori talepten kopyalanır (B6).
        Sıra: bağ + kopya → kalem kuralları (_kalemleri_dogrula) → aynı
        talep kalemi iki kez mi (19f) → kalemler kurulur. Aynı talep
        kalemine birden çok tedarikçinin teklifi olabilir (karşılaştırma
        için), bu yüzden K3 ve miktar sınırı yalnızca siparişte vardır.
        Teklif numarası bütün kontrollerden sonra alınır.

        Args:
            tedarikci_kodu: Teklifi veren kayıtlı tedarikçi, ör. "TED-0001".
            kalemler: Kalem sözlüklerinin listesi. Talepsiz kalemde zorunlu:
                malzeme_kodu, miktar, birim_fiyat; birim isteğe bağlı
                (boşsa temel birim). Talebe bağlı kalemde: talep_no,
                talep_kalem_no, miktar, birim_fiyat. İsteğe bağlı:
                iskonto_turu, iskonto_degeri.
            tedarikci_teklif_no: Tedarikçinin kendi teklif numarası.
            belge_tarihi: Tedarikçinin teklif tarihi; isteğe bağlı (E156).
            gecerlilik_tarihi: Teklifin son geçerli günü; isteğe bağlı (E167).
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan Teklif.

        Raises:
            KayitBulunamadiError: Tedarikçi ya da bağlı talep yoksa (19a).
            GecersizGirisError: Kalem kuralları bozulursa (2b-2g, 13a); bağ
                yarımsa (19d); bağlı kalemde malzeme / birim / kategori de
                verilmişse (19e); aynı talep kalemi iki kez varsa (19f).
            IslemYapilamazError: Bağlı talep onaylı değilse ya da iptal
                edilmişse (19b, K2); kalem o talepte yoksa (19c).
        """
        simdi = self._veri.saat()
        self._veri.kayit_bul(self._veri.tedarikciler, tedarikci_kodu, kod="19a")
        self._tedarikci.tedarikci_kullanilabilir(
            tedarikci_kodu, (TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF), "19i"
        )

        hazir_kalemler: list[KalemGirdisi] = []
        bagli_talep_kalemleri = []
        for kalem in kalemler:
            talep_kalemi = self._kalem.bag_dogrula(kalem, "19a", "19b", "19d", "19e")
            kalem_no = (len(hazir_kalemler) + 1) * KALEM_NO_ARTISI
            if talep_kalemi is not None:
                hazir_kalem = self._kalem.talepten_kopyala(kalem, talep_kalemi)
            else:
                hazir_kalem = self._kalem.kalemi_karttan_doldur(kalem, kalem_no)
            hazir_kalemler.append(hazir_kalem)
            bagli_talep_kalemleri.append(talep_kalemi)

        self._kalem.kalemleri_dogrula(hazir_kalemler)

        gorulen_baglar: list[tuple[str, int]] = []
        for hazir_kalem, talep_kalemi in zip(
            hazir_kalemler, bagli_talep_kalemleri, strict=True
        ):
            if talep_kalemi is None:
                continue
            bag = (hazir_kalem["talep_no"], hazir_kalem["talep_kalem_no"])
            if bag in gorulen_baglar:
                raise GecersizGirisError(
                    f"{bag[0]} / {bag[1]}: aynı talep kalemi teklifte iki kez girilmiş",
                    kod="19f",
                )
            gorulen_baglar.append(bag)

        if tarih is None:
            tarih = yerel_gun(simdi)
        self._teklif_tarihlerini_dogrula(
            belge_tarihi, gecerlilik_tarihi, tarih, yerel_gun(simdi)
        )
        if tedarikci_teklif_no is not None:
            tedarikci_teklif_no = tedarikci_teklif_no.strip() or None

        teklif_kalemleri = []
        kalem_no = KALEM_NO_ARTISI
        for kalem in hazir_kalemler:
            teklif_kalemleri.append(
                TeklifKalemi(
                    kalem_no=kalem_no,
                    malzeme_adi=kalem["malzeme_adi"],
                    miktar=kalem["miktar"],
                    birim=kalem["birim"].strip().lower(),
                    kategori=Kategori(kalem["kategori"]),
                    birim_fiyat=kalem["birim_fiyat"],
                    iskonto_turu=IskontoTuru(
                        kalem.get("iskonto_turu", IskontoTuru.ORAN)
                    ),
                    iskonto_degeri=kalem.get("iskonto_degeri", Decimal("0")),
                    talep_no=kalem.get("talep_no"),
                    talep_kalem_no=kalem.get("talep_kalem_no"),
                    malzeme_kodu=kalem["malzeme_kodu"],
                    donusum_katsayisi=kalem["donusum_katsayisi"],
                )
            )
            kalem_no += KALEM_NO_ARTISI

        teklif_no = self._veri.numara_ver(ONEKLER["teklif"])
        yeni_teklif = Teklif(
            teklif_no=teklif_no,
            tedarikci_kodu=tedarikci_kodu,
            teklif_kalemleri=teklif_kalemleri,
            kayit_tarihi=tarih,
            tedarikci_teklif_no=tedarikci_teklif_no,
            belge_tarihi=belge_tarihi,
            gecerlilik_tarihi=gecerlilik_tarihi,
            olusturma_zamani=simdi,
        )
        self._veri.teklifler[teklif_no] = yeni_teklif
        self._veri.kaydet(simdi)
        return yeni_teklif

    def _teklif_tarihlerini_dogrula(
        self,
        belge_tarihi: date | None,
        gecerlilik_tarihi: date | None,
        kayit_tarihi: date,
        bugun: date,
    ) -> None:
        """Teklifin isteğe bağlı iki tarihini kontrol eder (E156, E167).

        Args:
            belge_tarihi: Tedarikçinin teklif tarihi ya da None.
            gecerlilik_tarihi: Teklifin son geçerli günü ya da None.
            kayit_tarihi: Teklifin kayıt tarihi.
            bugun: İşlemin yerel günü.

        Raises:
            GecersizGirisError: Teklif tarihi kayıt tarihinden ya da
                bugünden ileriyse (19g), geçerlilik tarihi kayıt tarihinden
                önceyse (19h).
        """
        if belge_tarihi is not None:
            belge_tarihini_dogrula(
                belge_tarihi, kayit_tarihi, bugun, "Teklif tarihi", kod="19g"
            )
        if gecerlilik_tarihi is not None and gecerlilik_tarihi < kayit_tarihi:
            raise GecersizGirisError(
                f"Geçerlilik tarihi ({tarihi_yaz(gecerlilik_tarihi)}) kayıt "
                f"tarihinden ({tarihi_yaz(kayit_tarihi)}) önce olamaz",
                kod="19h",
            )

    def teklif_bul(self, teklif_no: str) -> Teklif:
        """Teklifi numarasıyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Menü, teklif kararları ve tekliften sipariş kullanır (E100).

        Args:
            teklif_no: Teklif numarası, ör. "TKL-0001".

        Returns:
            Bulunan Teklif.

        Raises:
            KayitBulunamadiError: Numara yoksa (21a).
        """
        return self._veri.kayit_bul(self._veri.teklifler, teklif_no, kod="21a")

    def teklif_siparise_donustu_mu(self, teklif_no: str) -> bool:
        """Teklife bağlı iptal edilmemiş sipariş var mı, söyler (E122).

        "Siparişe dönüştü" ayrı bir durum değildir; her seferinde sipariş
        kalemlerindeki teklif_no'dan hesaplanır. Siparişi iptal edilen
        teklif yeniden ACIK sayılır. Hiçbir şeyi değiştirmez.

        Args:
            teklif_no: Teklif numarası, ör. "TKL-0001".

        Returns:
            Bağlı aktif sipariş varsa True, yoksa False.

        Raises:
            KayitBulunamadiError: Teklif yoksa (21a).
        """
        self.teklif_bul(teklif_no)
        for siparis in self._veri.siparisler.values():
            if siparis.iptal_bilgisi.iptal_edildi:
                continue
            for siparis_kalemi in siparis.siparis_kalemleri:
                if siparis_kalemi.teklif_no == teklif_no:
                    return True
        return False

    def teklif_reddet(
        self,
        teklif_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """ACIK teklifi gerekçeyle reddeder; reddedilen teklif kilitlenir.

        Siparişe dönüşmüş teklif reddedilmez: önce sipariş iptal edilmeli.
        Karar gerekçesi, notu ve tarihi teklife yazılır (E113). Değer
        döndürmez.

        Args:
            teklif_no: Teklif numarası, ör. "TKL-0001".
            gerekce: KARAR_GEREKCELERI["TEKLIF_RED"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Teklif yoksa (21a).
            IslemYapilamazError: Teklif iptal edilmişse, ACIK değilse ya
                da siparişe dönüşmüşse (21b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (7c).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        teklif = self.teklif_bul(teklif_no)
        if teklif.iptal_bilgisi.iptal_edildi or teklif.durum != TeklifDurumu.ACIK:
            raise IslemYapilamazError(
                f"{teklif_no}: sadece iptal edilmemiş ACIK teklif reddedilir "
                f"(şu an {teklif.durum})",
                kod="21b",
            )
        if self.teklif_siparise_donustu_mu(teklif_no):
            raise IslemYapilamazError(
                f"{teklif_no}: teklif siparişe dönüşmüş, önce siparişi iptal edin",
                kod="21b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["TEKLIF_RED"],
            kod="7c",
        )
        teklif.durum_degistir(TeklifDurumu.REDDEDILDI)
        teklif.karar_gerekcesi = gerekce
        teklif.karar_notu = notu
        teklif.karar_tarihi = tarih
        self._veri.kaydet(simdi)

    def teklif_iptal_et(
        self,
        teklif_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Teklifi gerekçeyle iptal eder; iptal geri alınmaz.

        Zincir tersten iptal edilir (R3): teklife bağlı iptal edilmemiş
        sipariş varsa iptal edilmez. Durum değişmez. Değer döndürmez.

        Args:
            teklif_no: Teklif numarası, ör. "TKL-0001".
            gerekce: IPTAL_GEREKCELERI["TEKLIF"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Teklif yoksa (21a).
            IslemYapilamazError: Zaten iptal edilmişse (22c), bağlı aktif
                sipariş varsa (22b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        teklif = self.teklif_bul(teklif_no)
        if teklif.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{teklif_no}: teklif zaten iptal edilmiş",
                kod="22c",
            )
        if self.teklif_siparise_donustu_mu(teklif_no):
            raise IslemYapilamazError(
                f"{teklif_no}: teklife bağlı aktif sipariş var, önce "
                f"siparişi iptal edin",
                kod="22b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["TEKLIF"],
            kod="12a",
        )
        teklif.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)
