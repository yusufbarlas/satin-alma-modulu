"""Talep servisi: talep açma, onay, red ve iptal."""

from datetime import date

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARAR_GEREKCELERI,
    ONEKLER,
    Kategori,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import Talep, TalepDurumu, TalepKalemi, TeklifDurumu
from satin_alma.servisler.kalem_kurallari import KalemKurallari
from satin_alma.servisler.ortak_kurallar import KalemGirdisi, gerekceyi_dogrula
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.tarihler import tarihi_yaz, yerel_gun


class TalepServisi:
    """Satın alma taleplerini yönetir."""

    def __init__(self, veri: OrtakVeri, kalem: KalemKurallari) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
            kalem: Kalem kuralları.
        """
        self._veri = veri
        self._kalem = kalem

    def talep_ac(
        self,
        talep_eden: str,
        kalemler: list[KalemGirdisi],
        tarih: date | None = None,
    ) -> Talep:
        """Yeni satın alma talebini TASLAK olarak açar, kaydeder ve döndürür.

        Kalem kuralları siparişle ortaktır (_kalemleri_dogrula); talepte
        fiyat zorunlu değildir, verildiyse > 0 olmalıdır (E121). Talep
        numarası bütün kontrollerden sonra alınır; hatalı girişte sayaç
        artmaz. Birim boşlukları atılıp küçük harfle saklanır.

        Args:
            talep_eden: Talebi yapan kişi ya da birim, ör. "Muhasebe".
            kalemler: Kalem sözlüklerinin listesi. Zorunlu: malzeme_kodu,
                miktar. İsteğe bağlı: birim (boşsa temel birim),
                tahmini_birim_fiyat, istenen_teslim_tarihi (date). Ad,
                kategori ve katsayı karttan gelir (E158).
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Returns:
            Oluşturulan Talep.

        Raises:
            GecersizGirisError: talep_eden boşsa (17a); istenen teslim tarihi
                kayıt tarihinden önceyse (17b); kalem kuralları bozulursa
                (2b-2g).
        """
        simdi = self._veri.saat()
        if not talep_eden or not talep_eden.strip():
            raise GecersizGirisError("Talep eden boş olamaz", kod="17a")
        kalemler = [
            self._kalem.kalemi_karttan_doldur(kalem, (sira + 1) * KALEM_NO_ARTISI)
            for sira, kalem in enumerate(kalemler)
        ]
        self._kalem.kalemleri_dogrula(
            kalemler,
            fiyat_alani="tahmini_birim_fiyat",
            fiyat_zorunlu=False,
        )
        if tarih is None:
            tarih = yerel_gun(simdi)
        for kalem in kalemler:
            istenen = kalem.get("istenen_teslim_tarihi")
            if istenen is not None and istenen < tarih:
                raise GecersizGirisError(
                    f"İstenen teslim tarihi ({tarihi_yaz(istenen)}) kayıt "
                    f"tarihinden ({tarihi_yaz(tarih)}) önce olamaz",
                    kod="17b",
                )

        talep_kalemleri = []
        kalem_no = KALEM_NO_ARTISI
        for kalem in kalemler:
            talep_kalemleri.append(
                TalepKalemi(
                    kalem_no=kalem_no,
                    malzeme_adi=kalem["malzeme_adi"],
                    miktar=kalem["miktar"],
                    birim=kalem["birim"].strip().lower(),
                    kategori=Kategori(kalem["kategori"]),
                    tahmini_birim_fiyat=kalem.get("tahmini_birim_fiyat"),
                    istenen_teslim_tarihi=kalem.get("istenen_teslim_tarihi"),
                    malzeme_kodu=kalem["malzeme_kodu"],
                    donusum_katsayisi=kalem["donusum_katsayisi"],
                )
            )
            kalem_no += KALEM_NO_ARTISI

        talep_no = self._veri.numara_ver(ONEKLER["talep"])
        yeni_talep = Talep(
            talep_no=talep_no,
            talep_eden=talep_eden.strip(),
            talep_kalemleri=talep_kalemleri,
            kayit_tarihi=tarih,
            olusturma_zamani=simdi,
        )
        self._veri.talepler[talep_no] = yeni_talep
        self._veri.kaydet(simdi)
        return yeni_talep

    def talep_bul(self, talep_no: str) -> Talep:
        """Talebi numarasıyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Menü ve talebe bağlanan teklif / sipariş kontrolü kullanır (E100).

        Args:
            talep_no: Talep numarası, ör. "TLP-0001".

        Returns:
            Bulunan Talep.

        Raises:
            KayitBulunamadiError: Numara yoksa (18a).
        """
        return self._veri.kayit_bul(self._veri.talepler, talep_no, kod="18a")

    def talep_onayla(self, talep_no: str, tarih: date | None = None) -> None:
        """TASLAK talebi onaylar; onay gerekçesizdir (T2). Değer döndürmez.

        Sadece onaylı talepten teklif ve sipariş açılabilir (K2).

        Args:
            talep_no: Talep numarası, ör. "TLP-0001".
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Talep yoksa (18a).
            IslemYapilamazError: Talep iptal edilmişse ya da TASLAK
                değilse (18b).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        talep = self.talep_bul(talep_no)
        if talep.iptal_bilgisi.iptal_edildi or talep.durum != TalepDurumu.TASLAK:
            raise IslemYapilamazError(
                f"{talep_no}: sadece iptal edilmemiş TASLAK talep onaylanır "
                f"(şu an {talep.durum})",
                kod="18b",
            )
        talep.durum_degistir(TalepDurumu.ONAYLANDI)
        talep.karar_tarihi = tarih
        self._veri.kaydet(simdi)

    def talep_reddet(
        self,
        talep_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """TASLAK talebi gerekçeyle reddeder; reddedilen talep kilitlenir (T3).

        Karar gerekçesi, notu ve tarihi talebe yazılır (E113). Değer
        döndürmez.

        Args:
            talep_no: Talep numarası, ör. "TLP-0001".
            gerekce: KARAR_GEREKCELERI["TALEP_RED"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Talep yoksa (18a).
            IslemYapilamazError: Talep iptal edilmişse ya da TASLAK
                değilse (18b).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (7c).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        talep = self.talep_bul(talep_no)
        if talep.iptal_bilgisi.iptal_edildi or talep.durum != TalepDurumu.TASLAK:
            raise IslemYapilamazError(
                f"{talep_no}: sadece iptal edilmemiş TASLAK talep reddedilir "
                f"(şu an {talep.durum})",
                kod="18b",
            )
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["TALEP_RED"],
            kod="7c",
        )
        talep.durum_degistir(TalepDurumu.REDDEDILDI)
        talep.karar_gerekcesi = gerekce
        talep.karar_notu = notu
        talep.karar_tarihi = tarih
        self._veri.kaydet(simdi)

    def _talebe_bagli_aktif_belgeleri_kontrol_et(self, talep_no: str) -> None:
        """Talebe bağlı aktif teklif ya da sipariş varsa iptali durdurur (R3).

        Aktif teklif: iptal edilmemiş ve reddedilmemiş. Aktif sipariş:
        iptal edilmemiş.

        Raises:
            IslemYapilamazError: Bağlı aktif teklif ya da sipariş varsa (22a).
        """
        for teklif in self._veri.teklifler.values():
            if (
                teklif.durum == TeklifDurumu.REDDEDILDI
                or teklif.iptal_bilgisi.iptal_edildi
            ):
                continue
            for teklif_kalemi in teklif.teklif_kalemleri:
                if teklif_kalemi.talep_no == talep_no:
                    raise IslemYapilamazError(
                        f"{talep_no}: talebe bağlı aktif teklif var "
                        f"({teklif.teklif_no}), önce teklifi iptal edin",
                        kod="22a",
                    )
        for siparis in self._veri.siparisler.values():
            if siparis.iptal_bilgisi.iptal_edildi:
                continue
            for siparis_kalemi in siparis.siparis_kalemleri:
                if siparis_kalemi.talep_no == talep_no:
                    raise IslemYapilamazError(
                        f"{talep_no}: talebe bağlı aktif sipariş var "
                        f"({siparis.siparis_no}), önce siparişi iptal edin",
                        kod="22a",
                    )

    def talep_iptal_et(
        self,
        talep_no: str,
        gerekce: str,
        notu: str | None = None,
        tarih: date | None = None,
    ) -> None:
        """Talebi gerekçeyle iptal eder; iptal geri alınmaz.

        Zincirin ilk halkası olduğu için en son iptal edilir (R3): ona bağlı
        aktif teklif (iptal edilmemiş, reddedilmemiş) ya da iptal edilmemiş
        sipariş varsa iptal edilmez. Durum değişmez. Değer döndürmez.

        Args:
            talep_no: Talep numarası, ör. "TLP-0001".
            gerekce: IPTAL_GEREKCELERI["TALEP"] kodu.
            notu: Açıklama; DIGER seçildiyse zorunlu.
            tarih: Kayıt tarihi; verilmezse bugün (E165).

        Raises:
            KayitBulunamadiError: Talep yoksa (18a).
            IslemYapilamazError: Zaten iptal edilmişse (22c), bağlı aktif
                teklif ya da sipariş varsa (22a).
            GecersizGirisError: Gerekçe geçersizse ya da DIGER notsuzsa (12a).
        """
        simdi = self._veri.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        talep = self.talep_bul(talep_no)
        if talep.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{talep_no}: talep zaten iptal edilmiş",
                kod="22c",
            )
        self._talebe_bagli_aktif_belgeleri_kontrol_et(talep_no)
        gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["TALEP"],
            kod="12a",
        )
        talep.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._veri.kaydet(simdi)
