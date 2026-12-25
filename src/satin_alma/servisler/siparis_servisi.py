"""Sipariş servisi: sipariş açma, onay ve iptal."""

from datetime import date
from decimal import Decimal

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KUCUK_FARK_ESIGI,
    ONEKLER,
    TOLERANSLAR,
    VARSAYILAN_VADE_GUN,
    IskontoTuru,
    Kategori,
)
from satin_alma.eslestirme import gecerli_siniri_bul
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import (
    FaturaDurumu,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
    TalepKalemi,
    TedarikciDurumu,
    TeklifDurumu,
    ToleransKopyasi,
)
from satin_alma.servisler.kalem_kurallari import KalemKurallari
from satin_alma.servisler.ortak_kurallar import KalemGirdisi, gerekceyi_dogrula
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.servisler.tedarikci_servisi import TedarikciServisi
from satin_alma.servisler.teklif_servisi import TeklifServisi
from satin_alma.tarihler import tarihi_yaz, yerel_gun


class SiparisServisi:
    """Satın alma siparişlerini yönetir."""

    def __init__(
        self,
        veri: OrtakVeri,
        kalem: KalemKurallari,
        tedarikci: TedarikciServisi,
        teklif: TeklifServisi,
    ) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            kalem: Kalem kuralları.
            tedarikci: Tedarikçi servisi.
            teklif: Teklif servisi.
        """
        self._veri = veri
        self._kalem = kalem
        self._tedarikci = tedarikci
        self._teklif = teklif

    def _aktif_siparis_kalemi_bul(
        self, talep_no: str, talep_kalem_no: int
    ) -> Siparis | None:
        """Talep kalemine bağlı iptal edilmemiş siparişi bulur (K3).

        Aynı talep kalemi aynı anda tek bir aktif siparişte olabilir.
        Hata atmaz: hangi işlemden çağrıldığını bilmez, hatayı çağıran
        verir (20c, E129). Hiçbir şeyi değiştirmez.

        Args:
            talep_no: Talep numarası, ör. "TLP-0001".
            talep_kalem_no: Talep kalemi numarası, ör. 10.

        Returns:
            Bağlı kalemin bulunduğu Siparis; yoksa None.
        """
        for siparis in self._veri.siparisler.values():
            if siparis.iptal_bilgisi.iptal_edildi:
                continue
            for siparis_kalemi in siparis.siparis_kalemleri:
                if (
                    siparis_kalemi.talep_no == talep_no
                    and siparis_kalemi.talep_kalem_no == talep_kalem_no
                ):
                    return siparis
        return None

    def siparis_vadesi(self, tedarikci_kodu: str) -> int:
        """Yeni siparişe kopyalanacak vade: kartın vadesi (E173).

        Kart dönüşümden geldiyse ve vadesi bilinmiyorsa VARSAYILAN_VADE_GUN.
        Sipariş o günün fotoğrafını tutar; kart sonradan değişse de açılmış
        sipariş değişmez (E59 kalıbı).

        Args:
            tedarikci_kodu: Kayıtlı kart, ör. "TED-0001".

        Returns:
            Vade (gün), ör. 45.
        """
        kart_vadesi = self._veri.tedarikciler[tedarikci_kodu].vade_gun
        return kart_vadesi if kart_vadesi is not None else VARSAYILAN_VADE_GUN

    def _siparis_teklifini_kontrol_et(
        self, teklif_no: str, tedarikci_kodu: str
    ) -> None:
        """Kalemin bağlı olduğu teklif siparişe dönüşebilir mi, kontrol eder.

        Raises:
            KayitBulunamadiError: Teklif yoksa (20a).
            IslemYapilamazError: Teklif iptal edilmiş ya da ACIK değilse (20b),
                başka tedarikçinin teklifiyse (20e).
        """
        teklif = self._veri.kayit_bul(self._veri.teklifler, teklif_no, kod="20a")
        if teklif.iptal_bilgisi.iptal_edildi or teklif.durum != TeklifDurumu.ACIK:
            raise IslemYapilamazError(
                f"{teklif_no}: sadece iptal edilmemiş ACIK tekliften "
                f"sipariş açılır (şu an {teklif.durum})",
                kod="20b",
            )
        if teklif.tedarikci_kodu != tedarikci_kodu:
            raise IslemYapilamazError(
                f"{teklif_no}: teklif başka tedarikçinin ({teklif.tedarikci_kodu})",
                kod="20e",
            )

    def _siparis_talep_bagini_dogrula(
        self,
        hazir_kalem: KalemGirdisi,
        talep_kalemi: TalepKalemi,
        gorulen_baglar: list[tuple[str, int]],
    ) -> tuple[str, int]:
        """Sipariş kaleminin talep bağını kontrol eder, bağı döndürür.

        Returns:
            (talep no, talep kalem no); çağıran görülen bağlara ekler.

        Raises:
            GecersizGirisError: Aynı talep kalemi siparişte iki kez girildiyse
                (20i).
            IslemYapilamazError: Talep kalemi başka aktif siparişe bağlıysa
                (20c), sipariş miktarı talep miktarından büyükse (20g).
        """
        bag = (hazir_kalem["talep_no"], hazir_kalem["talep_kalem_no"])
        if bag in gorulen_baglar:
            raise GecersizGirisError(
                f"{bag[0]} / {bag[1]}: aynı talep kalemi siparişte iki kez girilmiş",
                kod="20i",
            )
        bagli_siparis = self._aktif_siparis_kalemi_bul(bag[0], bag[1])
        if bagli_siparis is not None:
            raise IslemYapilamazError(
                f"{bag[0]} / {bag[1]}: talep kalemi zaten "
                f"{bagli_siparis.siparis_no} siparişine bağlı",
                kod="20c",
            )
        if hazir_kalem["miktar"] > talep_kalemi.miktar:
            raise IslemYapilamazError(
                f"{bag[0]} / {bag[1]}: sipariş miktarı "
                f"({hazir_kalem['miktar']}) talep miktarından "
                f"({talep_kalemi.miktar}) büyük olamaz",
                kod="20g",
            )
        return bag

    def _toleransi_coz(
        self, kategori: Kategori, tedarikci_kodu: str, malzeme_kodu: str | None
    ) -> ToleransKopyasi:
        """Kalemin toleransını kategori, tedarikçi ve malzemeden bulur (E44).

        Sekiz sınır tek tek gecerli_siniri_bul'dan geçer: fiyatı tedarikçi,
        miktarı malzeme kartı belirleyebilir. Malzeme kodu olmayan eski
        kalemde sadece kategori ve tedarikçi kullanılır.
        """
        kartlar = [self._veri.tedarikciler[tedarikci_kodu].ozel_tolerans]
        if malzeme_kodu is not None:
            kartlar.append(self._veri.malzemeler[malzeme_kodu].ozel_tolerans)
        sinirlar: dict[str, Decimal] = {}
        for alan, genel in TOLERANSLAR[kategori].items():
            ozel_sinirlar = [
                (getattr(kart, alan), kart.anlasma_notu) for kart in kartlar
            ]
            sinirlar[alan] = gecerli_siniri_bul(genel, ozel_sinirlar)
        return ToleransKopyasi(**sinirlar, kucuk_fark_esigi=KUCUK_FARK_ESIGI)

    def _siparis_kalemi_kur(
        self,
        kalem: KalemGirdisi,
        kalem_no: int,
        tedarikci_kodu: str,
        tolerans: ToleransKopyasi | None,
    ) -> SiparisKalemi:
        """Doğrulanmış giriş kaleminden SiparisKalemi kurar.

        Tolerans verilmediyse _toleransi_coz bulur ve kaleme kopyalanır
        (E59); birim boşluksuz ve küçük harfle saklanır (E126).
        """
        if tolerans is not None:
            kalem_toleransi = tolerans
        else:
            kalem_toleransi = self._toleransi_coz(
                Kategori(kalem["kategori"]), tedarikci_kodu, kalem["malzeme_kodu"]
            )
        return SiparisKalemi(
            kalem_no=kalem_no,
            malzeme_adi=kalem["malzeme_adi"],
            miktar=kalem["miktar"],
            birim=kalem["birim"].strip().lower(),
            birim_fiyat=kalem["birim_fiyat"],
            kategori=Kategori(kalem["kategori"]),
            tolerans=kalem_toleransi,
            iskonto_turu=IskontoTuru(kalem.get("iskonto_turu", IskontoTuru.ORAN)),
            iskonto_degeri=kalem.get("iskonto_degeri", Decimal("0")),
            miktar_tavani=self._kalem_miktar_tavani(kalem),
            talep_no=kalem.get("talep_no"),
            talep_kalem_no=kalem.get("talep_kalem_no"),
            teklif_no=kalem.get("teklif_no"),
            teklif_kalem_no=kalem.get("teklif_kalem_no"),
            malzeme_kodu=kalem["malzeme_kodu"],
            donusum_katsayisi=kalem["donusum_katsayisi"],
        )

    def _kalem_miktar_tavani(self, kalem: KalemGirdisi) -> Decimal | None:
        """Sipariş kaleminin miktar tavanı: kartın tavanı, kalem biriminde (E48).

        Kartta tavan temel birimdedir; kalem koli ise katsayıya bölünür
        (tavan 24 adet, 1 koli = 12 adet → 2 koli). Kalemde malzeme kodu
        yoksa (sürüm 5 öncesi talep) ya da kartta tavan yoksa None.
        """
        if kalem["malzeme_kodu"] is None:
            return None
        malzeme = self._veri.malzemeler[kalem["malzeme_kodu"]]
        if malzeme.miktar_tavani is None:
            return None
        katsayi: Decimal = kalem["donusum_katsayisi"]
        return malzeme.miktar_tavani / katsayi

    def siparis_ac(
        self,
        tedarikci_kodu: str,
        kalemler: list[KalemGirdisi],
        tolerans: ToleransKopyasi | None = None,
        tarih: date | None = None,
    ) -> Siparis:
        """Yeni siparişi TASLAK olarak açar, kaydeder ve döndürür.

        Kalem numarasını ve tolerans kopyasını servis verir. Sipariş
        numarası bütün kontrollerden sonra alınır; hatalı girişte sayaç
        artmaz. Birim boşlukları atılıp küçük harfle saklanır.

        Kalem bir talep kalemine bağlanabilir (E120): o zaman malzeme adı,
        birim ve kategori talepten kopyalanır (B6). Kalem bir teklif
        kalemine de bağlanabilir (E122); bağ burada kontrol edilir, böylece
        elle verilen yanlış teklif bağı da yakalanır. Sıra: talep bağı +
        kopya → kalem kuralları (_kalemleri_dogrula) → teklif bağı (20a,
        20b, 20e) ve talep bağı kuralları (20i, 20c, 20g) → kalemler
        kurulur. Miktar kontrolü 2d'den sonra gelir; metin
        bir miktar TypeError değil 2d verir. Kullanıcının sözlükleri
        değişmez, kopyaları üzerinde çalışılır.

        Args:
            tedarikci_kodu: Kayıtlı tedarikçi kodu, ör. "TED-0001".
            kalemler: Kalem sözlüklerinin listesi. Talepsiz kalemde zorunlu:
                malzeme_kodu, miktar, birim_fiyat; birim isteğe bağlı
                (boşsa temel birim). Ad, kategori, katsayı ve miktar tavanı
                karttan gelir (E48, E158). Talebe bağlı kalemde: talep_no,
                talep_kalem_no, miktar, birim_fiyat (malzeme ve birim
                talepten). İsteğe bağlı: iskonto_turu, iskonto_degeri.
                Tekliften gelen
                kalemde ayrıca teklif_no, teklif_kalem_no
                (tekliften_siparis_ac verir).
            tolerans: Verilirse bütün kalemlere bu ToleransKopyasi
                kopyalanır; None ise kategorinin ayarları kullanılır.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan Siparis.

        Raises:
            KayitBulunamadiError: Tedarikçi (2a), bağlı talep (18a) ya da
                bağlı teklif (20a) kayıtlı değilse.
            GecersizGirisError: Kalem kuralları bozulursa (2b-2g, 13a); bağ
                yarımsa (20f); bağlı kalemde malzeme / birim / kategori de
                verilmişse (20h); aynı talep kalemi siparişte iki kez
                varsa (20i).
            IslemYapilamazError: Bağlı talep onaylı değilse ya da iptal
                edilmişse (20d); kalem o talepte yoksa (19c); talep kalemi
                başka bir aktif siparişe bağlıysa (20c, K3); miktar talep
                miktarından büyükse (20g, B5); bağlı teklif ACIK değilse ya
                da iptal edilmişse (20b), başka tedarikçininse (20e).
        """
        simdi = self._veri.saat()
        self._veri.kayit_bul(self._veri.tedarikciler, tedarikci_kodu, kod="2a")
        self._tedarikci.tedarikci_kullanilabilir(
            tedarikci_kodu, (TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF), "2h"
        )

        hazir_kalemler: list[KalemGirdisi] = []
        bagli_talep_kalemleri = []
        for kalem in kalemler:
            talep_kalemi = self._kalem.bag_dogrula(kalem, "18a", "20d", "20f", "20h")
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
            teklif_no = hazir_kalem.get("teklif_no")
            if teklif_no is not None:
                self._siparis_teklifini_kontrol_et(teklif_no, tedarikci_kodu)
            if talep_kalemi is None:
                continue
            gorulen_baglar.append(
                self._siparis_talep_bagini_dogrula(
                    hazir_kalem, talep_kalemi, gorulen_baglar
                )
            )

        if tarih is None:
            tarih = yerel_gun(simdi)

        siparis_kalemleri = []
        kalem_no = KALEM_NO_ARTISI
        for kalem in hazir_kalemler:
            siparis_kalemleri.append(
                self._siparis_kalemi_kur(kalem, kalem_no, tedarikci_kodu, tolerans)
            )
            kalem_no += KALEM_NO_ARTISI

        siparis_no = self._veri.numara_ver(ONEKLER["siparis"])
        yeni_siparis = Siparis(
            siparis_no=siparis_no,
            tedarikci_kodu=tedarikci_kodu,
            siparis_kalemleri=siparis_kalemleri,
            kayit_tarihi=tarih,
            olusturma_zamani=simdi,
            vade_gun=self.siparis_vadesi(tedarikci_kodu),
        )
        self._veri.siparisler[siparis_no] = yeni_siparis
        self._veri.kaydet(simdi)
        return yeni_siparis

    def tekliften_siparis_ac(
        self,
        teklif_no: str,
        tolerans: ToleransKopyasi | None = None,
        tarih: date | None = None,
    ) -> Siparis:
        """ACIK tekliften sipariş açar ve döndürür (E122).

        Teklifin her kalemi bir sipariş kalemi sözlüğüne çevrilir ve
        siparis_ac çağrılır; bütün kontroller (teklif bağı 20a / 20b /
        20e, talep bağı, kalem kuralları) orada yapılır. Siparişin
        tedarikçisi teklifin tedarikçisidir. Talebe bağlı teklif kaleminde
        malzeme adı, birim ve kategori verilmez, siparis_ac talepten
        kopyalar (B6); bağsız kalemde teklif kaleminden alınır.

        Args:
            teklif_no: Teklif numarası, ör. "TKL-0001".
            tolerans: siparis_ac'a aynen geçer; None ise kategori ayarları.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan Siparis.

        Raises:
            KayitBulunamadiError: Teklif yoksa (20a).
            IslemYapilamazError: Teklif zaten siparişe dönüşmüşse ya da
                ACIK değilse (20b), geçerlilik süresi dolmuşsa (20j);
                siparis_ac'ın diğer hataları.
        """
        teklif = self._veri.kayit_bul(self._veri.teklifler, teklif_no, kod="20a")
        if tarih is None:
            tarih = self._veri.bugun()
        if teklif.gecerlilik_tarihi is not None and tarih > teklif.gecerlilik_tarihi:
            raise IslemYapilamazError(
                f"{teklif_no}: teklifin geçerlilik süresi "
                f"{tarihi_yaz(teklif.gecerlilik_tarihi)} tarihinde dolmuş",
                kod="20j",
            )
        if self._teklif.teklif_siparise_donustu_mu(teklif_no):
            raise IslemYapilamazError(
                f"{teklif_no}: teklif zaten siparişe dönüşmüş",
                kod="20b",
            )

        kalemler = []
        for teklif_kalemi in teklif.teklif_kalemleri:
            yeni_kalem = {
                "miktar": teklif_kalemi.miktar,
                "birim_fiyat": teklif_kalemi.birim_fiyat,
                "iskonto_turu": teklif_kalemi.iskonto_turu,
                "iskonto_degeri": teklif_kalemi.iskonto_degeri,
                "talep_no": teklif_kalemi.talep_no,
                "talep_kalem_no": teklif_kalemi.talep_kalem_no,
                "teklif_no": teklif_no,
                "teklif_kalem_no": teklif_kalemi.kalem_no,
            }
            if teklif_kalemi.talep_no is None:
                yeni_kalem["malzeme_kodu"] = teklif_kalemi.malzeme_kodu
                yeni_kalem["birim"] = teklif_kalemi.birim
            kalemler.append(yeni_kalem)

        return self.siparis_ac(
            teklif.tedarikci_kodu,
            kalemler,
            tolerans=tolerans,
            tarih=tarih,
        )

    def siparis_onayla(self, siparis_no: str) -> None:
        """TASLAK siparişi onaylar ve kaydeder.

        Durum elle değil durum_degistir ile değişir; izinli geçiş kontrolü
        orada yapılır. İptal edilmiş sipariş onaylanmaz (E115). Hata
        çıkarsa kaydedilmez.

        Args:
            siparis_no: Onaylanacak siparişin numarası, ör. "SAS-0001".

        Raises:
            KayitBulunamadiError: Numara yoksa (3a).
            IslemYapilamazError: Sipariş iptal edilmişse ya da TASLAK
                değilse (3b).
        """
        simdi = self._veri.saat()
        siparis = self._veri.kayit_bul(self._veri.siparisler, siparis_no, kod="3a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş iptal edilmiş, onaylanamaz",
                kod="3b",
            )
        siparis.durum_degistir(SiparisDurumu.ONAYLANDI)
        self._veri.kaydet(simdi)

    def siparis_bul(self, siparis_no: str) -> Siparis:
        """Siparişi numarasıyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Menü (ve v3'te API) siparişin satırlarını göstermek için kullanır;
        servisin iç sözlüğüne doğrudan dokunmaz (E100).

        Args:
            siparis_no: Sipariş numarası, ör. "SAS-0001".

        Returns:
            Bulunan Siparis.

        Raises:
            KayitBulunamadiError: Numara yoksa (27a).
        """
        return self._veri.kayit_bul(self._veri.siparisler, siparis_no, kod="27a")

    def siparis_iptal_et(
        self,
        siparis_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Siparişi gerekçeyle iptal eder; iptal geri alınmaz.

        Zincirin ilk halkası olduğu için en son iptal edilir (R3):
        iptal edilmemiş mal kabulü ya da aktif faturası varsa iptal
        edilmez. Durum değişmez; iptal edilen siparişle onay, mal kabul ve
        fatura yapılamaz (E115). Değer döndürmez.

        Args:
            siparis_no: Sipariş numarası, ör. "SAS-0001".
            gerekce: IPTAL_GEREKCELERI["SIPARIS"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Sipariş yoksa (11a).
            IslemYapilamazError: Zaten iptal edilmişse (11b), aktif mal
                kabulü ya da aktif faturası varsa (11c).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        siparis = self._veri.kayit_bul(self._veri.siparisler, siparis_no, kod="11a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş zaten iptal edilmiş",
                kod="11b",
            )
        if self._veri.aktif_mal_kabuller(siparis_no):
            raise IslemYapilamazError(
                f"{siparis_no}: siparişin iptal edilmemiş mal kabulü var, "
                f"önce mal kabulü iptal edin",
                kod="11c",
            )
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.REDDEDILDI
                or fatura.iptal_bilgisi.iptal_edildi
            ):
                continue
            if fatura.siparis_no == siparis_no:
                raise IslemYapilamazError(
                    f"{siparis_no}: siparişin aktif faturası var "
                    f"({fatura.fatura_no}), önce faturayı iptal edin",
                    kod="11c",
                )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["SIPARIS"],
            kod="12a",
        )
        siparis.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)
