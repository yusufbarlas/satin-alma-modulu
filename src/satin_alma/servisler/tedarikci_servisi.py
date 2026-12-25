"""Tedarikçi servisi: tedarikçi kartının işlemleri."""

from satin_alma.ayarlar import (
    AZAMI_VADE_GUN,
    ONEKLER,
    TEDARIKCI_DURUM_GEREKCELERI,
    VARSAYILAN_VADE_GUN,
)
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import (
    TEDARIKCI_DURUM_GECISLERI,
    IrtibatKisisi,
    OzelTolerans,
    Tedarikci,
    TedarikciDurumu,
)
from satin_alma.servisler.ortak_kurallar import (
    ad_anahtari,
    gerekceyi_dogrula,
    toleransi_dogrula,
)
from satin_alma.servisler.ortak_veri import OrtakVeri
from satin_alma.vergi_no import vergi_no_dogrula


class TedarikciServisi:
    """Tedarikçi kartlarını yönetir; belgelere OrtakVeri üzerinden ulaşır."""

    def __init__(self, veri: OrtakVeri) -> None:
        """Ortak veriyi alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
        """
        self._veri = veri

    def tedarikci_ekle(
        self,
        tedarikci_adi: str,
        vkn: str,
        firma_adi: str | None = None,
        vade_gun: int | None = None,
    ) -> Tedarikci:
        """Yeni tedarikçiyi kaydeder ve döndürür.

        Kod kullanıcıdan alınmaz, sayaçtan üretilir. Bütün kontroller numara
        alınmadan önce yapılır; hatalı girişte sayaç artmaz. Aynı VKN başka
        kartta varsa kayıt reddedilir; benzer ad sadece menüde uyarılır
        (benzer_adli_tedarikciler, E173).

        Args:
            tedarikci_adi: Zorunlu; boş ya da sadece boşluk olamaz.
            vkn: 10 haneli VKN ya da 11 haneli TCKN; boşluklar silinir.
            firma_adi: İsteğe bağlı.
            vade_gun: Ödeme vadesi (gün); verilmezse VARSAYILAN_VADE_GUN.

        Returns:
            Oluşturulan Tedarikci.

        Raises:
            GecersizGirisError: Ad boşsa (1a), vergi numarası geçersizse
                (1b, 1c), vade 0 ile AZAMI_VADE_GUN arasında değilse (1e).
            IslemYapilamazError: Aynı VKN başka kartta kayıtlıysa (1d).
        """
        simdi = self._veri.saat()
        if not tedarikci_adi or not tedarikci_adi.strip():
            raise GecersizGirisError("Tedarikçi adı boş olamaz", kod="1a")
        vkn = vergi_no_dogrula(vkn)
        self._vkn_baska_kartta_yok(vkn)
        if vade_gun is None:
            vade_gun = VARSAYILAN_VADE_GUN
        self._kart_vadesini_dogrula(vade_gun)

        tedarikci_kodu = self._veri.numara_ver(ONEKLER["tedarikci"])
        yeni_tedarikci = Tedarikci(
            tedarikci_kodu=tedarikci_kodu,
            tedarikci_adi=tedarikci_adi.strip(),
            firma_adi=firma_adi,
            olusturma_zamani=simdi,
            vkn=vkn,
            vade_gun=vade_gun,
        )
        self._veri.tedarikciler[tedarikci_kodu] = yeni_tedarikci
        self._veri.kaydet(simdi)
        return yeni_tedarikci

    def _vkn_baska_kartta_yok(self, vkn: str, haric_kod: str | None = None) -> None:
        """Aynı VKN'nin başka bir kartta kayıtlı olmadığını kontrol eder.

        Args:
            vkn: Temizlenmiş vergi numarası.
            haric_kod: Güncellenen kartın kodu; kendisiyle karşılaştırılmaz.

        Raises:
            IslemYapilamazError: Başka kartta aynı VKN varsa (1d).
        """
        for tedarikci in self._veri.tedarikciler.values():
            if tedarikci.vkn == vkn and tedarikci.tedarikci_kodu != haric_kod:
                raise IslemYapilamazError(
                    f"Bu vergi numarası zaten {tedarikci.tedarikci_kodu} "
                    f"({tedarikci.tedarikci_adi}) kartında kayıtlı: {vkn}",
                    kod="1d",
                )

    @staticmethod
    def _kart_vadesini_dogrula(vade_gun: int) -> None:
        """Kart vadesinin 0 ile AZAMI_VADE_GUN arasında olduğunu kontrol eder.

        Raises:
            GecersizGirisError: Aralık dışındaysa (1e).
        """
        if not 0 <= vade_gun <= AZAMI_VADE_GUN:
            raise GecersizGirisError(
                f"Vade günü 0 ile {AZAMI_VADE_GUN} arasında olmalı: {vade_gun}",
                kod="1e",
            )

    def benzer_adli_tedarikciler(self, tedarikci_adi: str) -> list[Tedarikci]:
        """Adı büyük-küçük harf ve noktalama dışında aynı olan kartları verir.

        "ABC Ltd" ile "abc ltd." benzer sayılır. Kayıt engellenmez; menü
        uyarır, kullanıcı karar verir (E173).

        Args:
            tedarikci_adi: Eklenmek istenen ad.

        Returns:
            Benzer adlı tedarikçiler; yoksa boş liste.
        """
        aranan = ad_anahtari(tedarikci_adi)
        benzerler: list[Tedarikci] = []
        for tedarikci in self._veri.tedarikciler.values():
            if ad_anahtari(tedarikci.tedarikci_adi) == aranan:
                benzerler.append(tedarikci)
        return benzerler

    def tedarikci_bul(self, tedarikci_kodu: str) -> Tedarikci:
        """Tedarikçi kartını koduyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Args:
            tedarikci_kodu: Kart kodu, ör. "TED-0001".

        Returns:
            Bulunan Tedarikci.

        Raises:
            KayitBulunamadiError: Kod yoksa (29a).
        """
        return self._veri.kayit_bul(self._veri.tedarikciler, tedarikci_kodu, kod="29a")

    def tedarikci_guncelle(
        self,
        tedarikci_kodu: str,
        *,
        tedarikci_adi: str | None = None,
        firma_adi: str | None = None,
        vkn: str | None = None,
        vade_gun: int | None = None,
        ozel_tolerans: OzelTolerans | None = None,
    ) -> Tedarikci:
        """Kartın ad, firma adı, VKN, vade ve özel toleransını günceller (E173).

        None verilen alan değişmez. Önce bütün kontroller yapılır, sonra
        alanlar birlikte yazılır; bir alan hatalıysa hiçbiri değişmez. Vade
        değişikliği sadece bundan sonra açılan siparişleri etkiler, eski
        siparişlerdeki kopya kalır (E59 kalıbı).

        Args:
            tedarikci_kodu: Güncellenecek kart, ör. "TED-0001".
            tedarikci_adi: Yeni ad; boş olamaz.
            firma_adi: Yeni resmi unvan.
            vkn: Yeni VKN / TCKN; başka kartta olamaz.
            vade_gun: Yeni vade (gün), 0 ile AZAMI_VADE_GUN arasında.
            ozel_tolerans: Yeni özel tolerans (tamamı); eski siparişler
                kendi kopyasını korur.

        Returns:
            Güncellenmiş Tedarikci.

        Raises:
            KayitBulunamadiError: Kart yoksa (29a).
            GecersizGirisError: Ad boşsa (1a), VKN geçersizse (1b, 1c),
                vade aralık dışındaysa (1e), tolerans negatifse (1h).
            IslemYapilamazError: VKN başka kartta kayıtlıysa (1d).
        """
        simdi = self._veri.saat()
        tedarikci = self.tedarikci_bul(tedarikci_kodu)
        if tedarikci_adi is not None and not tedarikci_adi.strip():
            raise GecersizGirisError("Tedarikçi adı boş olamaz", kod="1a")
        if vkn is not None:
            vkn = vergi_no_dogrula(vkn)
            self._vkn_baska_kartta_yok(vkn, haric_kod=tedarikci.tedarikci_kodu)
        if vade_gun is not None:
            self._kart_vadesini_dogrula(vade_gun)
        if ozel_tolerans is not None:
            toleransi_dogrula(ozel_tolerans, kod="1h")
            tedarikci.ozel_tolerans = ozel_tolerans

        if tedarikci_adi is not None:
            tedarikci.tedarikci_adi = tedarikci_adi.strip()
        if firma_adi is not None:
            tedarikci.firma_adi = firma_adi
        if vkn is not None:
            tedarikci.vkn = vkn
        if vade_gun is not None:
            tedarikci.vade_gun = vade_gun
        self._veri.kaydet(simdi)
        return tedarikci

    def irtibat_kisisi_ekle(
        self,
        tedarikci_kodu: str,
        ad: str,
        soyad: str,
        telefon: str | None = None,
        eposta: str | None = None,
    ) -> IrtibatKisisi:
        """Karta irtibat kişisi ekler ve döndürür (E173).

        E-posta yazılmışsa basit biçim kontrolü yapılır: "@" işaretinin iki
        yanı dolu, alan adında nokta var (ör. "ayse@abc.com.tr").

        Args:
            tedarikci_kodu: Kart, ör. "TED-0001".
            ad: Zorunlu.
            soyad: Zorunlu.
            telefon: İsteğe bağlı.
            eposta: İsteğe bağlı.

        Returns:
            Eklenen IrtibatKisisi.

        Raises:
            KayitBulunamadiError: Kart yoksa (29a).
            GecersizGirisError: Ad ya da soyad boşsa (1f), e-posta biçimi
                hatalıysa (1g).
        """
        simdi = self._veri.saat()
        tedarikci = self.tedarikci_bul(tedarikci_kodu)
        if not ad.strip() or not soyad.strip():
            raise GecersizGirisError(
                "İrtibat kişisinin adı ve soyadı boş olamaz", kod="1f"
            )
        if eposta is not None:
            eposta = eposta.strip()
            kullanici, at_isareti, alan_adi = eposta.partition("@")
            if not kullanici or not at_isareti or "." not in alan_adi.strip("."):
                raise GecersizGirisError(
                    f"E-posta biçimi hatalı (örnek: ayse@abc.com.tr): {eposta}",
                    kod="1g",
                )
        kisi = IrtibatKisisi(
            ad=ad.strip(),
            soyad=soyad.strip(),
            telefon=telefon.strip() if telefon else None,
            eposta=eposta,
        )
        tedarikci.irtibat_kisileri.append(kisi)
        self._veri.kaydet(simdi)
        return kisi

    def tedarikci_durumu_degistir(
        self,
        tedarikci_kodu: str,
        yeni_durum: TedarikciDurumu,
        gerekce: str,
        notu: str | None = None,
    ) -> Tedarikci:
        """Kartı bloke eder, pasife alır ya da yeniden aktif yapar (E173).

        BLOKE yeni teklif, sipariş ve faturayı; PASIF yeni teklif ve
        siparişi engeller. Açık siparişin mal kabulü ve ödeme serbesttir.
        Gerekçe kartta durur; değişikliğin zamanı olaylar.jsonl'a yazılır.

        Args:
            tedarikci_kodu: Kart, ör. "TED-0001".
            yeni_durum: Hedef durum.
            gerekce: TEDARIKCI_DURUM_GEREKCELERI[yeni_durum] içinden kod.
            notu: Açıklama; DIGER seçildiyse zorunlu.

        Returns:
            Durumu değişmiş Tedarikci.

        Raises:
            KayitBulunamadiError: Kart yoksa (29a).
            IslemYapilamazError: Geçişe izin yoksa, ör. zaten BLOKE (29b).
            GecersizGirisError: Gerekçe izinli değilse ya da DIGER'de not
                boşsa (29c).
        """
        simdi = self._veri.saat()
        tedarikci = self.tedarikci_bul(tedarikci_kodu)
        if yeni_durum not in TEDARIKCI_DURUM_GECISLERI[tedarikci.durum]:
            raise IslemYapilamazError(
                f"{tedarikci.tedarikci_kodu}: {tedarikci.durum.etiket} → "
                f"{yeni_durum.etiket} geçişine izin yok",
                kod="29b",
            )
        gerekceyi_dogrula(
            gerekce, notu, TEDARIKCI_DURUM_GEREKCELERI[yeni_durum], kod="29c"
        )
        tedarikci.durum_degistir(yeni_durum)
        tedarikci.durum_gerekcesi = gerekce
        tedarikci.durum_notu = notu
        self._veri.kaydet(simdi)
        return tedarikci

    def vkn_beyanini_dogrula(self, beyan: str, tedarikci_kodu: str) -> str:
        """Faturadaki vergi numarasını doğrular ve kartla karşılaştırır.

        Yanlış tedarikçiye yazılmış faturayı yakalar (E167, E173). Kartta
        VKN yoksa (dönüşümden gelen eski kart) karşılaştırma yapılmaz,
        beyan saklanır.

        Args:
            beyan: Faturada yazan numara, ör. "484 084 7211".
            tedarikci_kodu: Siparişin tedarikçisi.

        Returns:
            Temizlenmiş numara.

        Raises:
            GecersizGirisError: Biçim (1b) ya da kontrol hanesi (1c) hatalı.
            IslemYapilamazError: Kartta başka VKN kayıtlıysa (5n).
        """
        beyan = vergi_no_dogrula(beyan)
        tedarikci = self._veri.tedarikciler[tedarikci_kodu]
        if tedarikci.vkn is not None and beyan != tedarikci.vkn:
            raise IslemYapilamazError(
                f"Faturadaki vergi numarası ({beyan}) {tedarikci.tedarikci_kodu} "
                f"kartındakiyle ({tedarikci.vkn}) aynı değil; fatura başka "
                f"firmaya ait olabilir",
                kod="5n",
            )
        return beyan

    def tedarikci_kullanilabilir(
        self,
        tedarikci_kodu: str,
        engelli_durumlar: tuple[TedarikciDurumu, ...],
        kod: str,
    ) -> None:
        """Kartın durumu bu işleme izin veriyor mu? Vermiyorsa durdurur.

        Kodu çağıran metot verir (E129): siparis_ac 2h, teklif_kaydet 19i,
        fatura_kaydet 5m.

        Raises:
            IslemYapilamazError: Kartın durumu engelli_durumlar'daysa.
        """
        tedarikci = self._veri.tedarikciler[tedarikci_kodu]
        if tedarikci.durum in engelli_durumlar:
            raise IslemYapilamazError(
                f"{tedarikci.tedarikci_kodu} ({tedarikci.tedarikci_adi}) "
                f"{tedarikci.durum.etiket.lower()}; bu işlem yapılamaz",
                kod=kod,
            )

    def tedarikcileri_listele(self) -> list[Tedarikci]:
        """Bütün tedarikçileri kayıt sırasıyla verir (E112).

        Menü sipariş açarken tedarikçi seçtirmek için kullanır.

        Returns:
            Tedarikci listesi; tedarikçi yoksa boş liste.
        """
        return list(self._veri.tedarikciler.values())
