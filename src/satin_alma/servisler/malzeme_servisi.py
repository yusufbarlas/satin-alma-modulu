"""Malzeme servisi: malzeme kartının işlemleri."""

from decimal import Decimal

from satin_alma.ayarlar import BENZER_AD_ESIGI, ONEKLER, TOLERANSLAR, Kategori
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import Malzeme, OzelTolerans
from satin_alma.servisler.ortak_kurallar import ad_benzerligi, toleransi_dogrula
from satin_alma.servisler.ortak_veri import OrtakVeri


class MalzemeServisi:
    """Malzeme kartlarını yönetir; belgelere OrtakVeri üzerinden ulaşır."""

    def __init__(self, veri: OrtakVeri) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
        """
        self._veri = veri

    def malzeme_ekle(
        self,
        malzeme_adi: str,
        temel_birim: str,
        kategori: Kategori | str,
        miktar_tavani: Decimal | None = None,
        birim_donusumleri: dict[str, Decimal] | None = None,
        ozel_tolerans: OzelTolerans | None = None,
    ) -> Malzeme:
        """Yeni malzeme kartını kaydeder ve döndürür (v2b Malzeme, E158).

        Kod kullanıcıdan alınmaz, sayaçtan üretilir (MLZ-0001). Bütün
        kontroller numara alınmadan önce yapılır; hatalı girişte sayaç
        artmaz. Benzer ad sadece menüde uyarılır (benzer_adli_malzemeler).
        Birim adları boşlukları atılıp küçük harfle saklanır (B9).

        Args:
            malzeme_adi: Zorunlu, ör. "A4 Fotokopi Kağıdı".
            temel_birim: Zorunlu, ör. "adet".
            kategori: "SARF" ya da "STRATEJIK".
            miktar_tavani: Fazla teslimat toleransına adet tavanı (E48).
            birim_donusumleri: Ek birim → kaç temel birim, ör.
                {"koli": Decimal("12")}.
            ozel_tolerans: Malzemeye özel tolerans; verilmezse boş.

        Returns:
            Oluşturulan Malzeme.

        Raises:
            GecersizGirisError: Ad boşsa (30a), temel birim boşsa (30b),
                kategori geçersizse (30c), miktar tavanı negatifse (30d),
                dönüşüm hatalıysa (30e), tolerans negatifse (30f).
        """
        simdi = self._veri.saat()
        malzeme_adi = self._malzeme_adini_dogrula(malzeme_adi)
        temel_birim = self._temel_birimi_dogrula(temel_birim)
        kategori = self._malzeme_kategorisini_dogrula(kategori)
        self._miktar_tavanini_dogrula(miktar_tavani)
        donusumler = self._donusumleri_dogrula(birim_donusumleri or {}, temel_birim)
        if ozel_tolerans is None:
            ozel_tolerans = OzelTolerans()
        toleransi_dogrula(ozel_tolerans, kod="30f")
        malzeme_kodu = self._veri.numara_ver(ONEKLER["malzeme"])
        yeni_malzeme = Malzeme(
            malzeme_kodu=malzeme_kodu,
            malzeme_adi=malzeme_adi,
            temel_birim=temel_birim,
            kategori=kategori,
            olusturma_zamani=simdi,
            miktar_tavani=miktar_tavani,
            birim_donusumleri=donusumler,
            ozel_tolerans=ozel_tolerans,
        )
        self._veri.malzemeler[malzeme_kodu] = yeni_malzeme
        self._veri.kaydet(simdi)
        return yeni_malzeme

    @staticmethod
    def _malzeme_adini_dogrula(malzeme_adi: str) -> str:
        """Adın boş olmadığını kontrol eder, boşlukları atılmış hâlini verir.

        Raises:
            GecersizGirisError: Ad boşsa (30a).
        """
        if not malzeme_adi or not malzeme_adi.strip():
            raise GecersizGirisError("Malzeme adı boş olamaz", kod="30a")
        return malzeme_adi.strip()

    @staticmethod
    def _temel_birimi_dogrula(temel_birim: str) -> str:
        """Temel birimin boş olmadığını kontrol eder; küçük harfle verir.

        Raises:
            GecersizGirisError: Birim boşsa (30b).
        """
        if not temel_birim or not temel_birim.strip():
            raise GecersizGirisError("Temel birim boş olamaz", kod="30b")
        return temel_birim.strip().lower()

    @staticmethod
    def _malzeme_kategorisini_dogrula(kategori: Kategori | str) -> Kategori:
        """Kategorinin tanımlı olduğunu kontrol eder ve enum olarak verir.

        Raises:
            GecersizGirisError: Kategori geçersizse (30c).
        """
        if kategori not in TOLERANSLAR:
            raise GecersizGirisError(f"Geçersiz kategori: {kategori}", kod="30c")
        return Kategori(kategori)

    @staticmethod
    def _miktar_tavanini_dogrula(miktar_tavani: Decimal | None) -> None:
        """Miktar tavanı verildiyse sayı ve 0 ya da büyük olmalı.

        Raises:
            GecersizGirisError: Sayı değilse ya da negatifse (30d).
        """
        if miktar_tavani is None:
            return
        if not isinstance(miktar_tavani, Decimal) or miktar_tavani < 0:
            raise GecersizGirisError(
                f"Miktar tavanı 0 ya da büyük bir sayı olmalı: {miktar_tavani}",
                kod="30d",
            )

    @staticmethod
    def _donusumleri_dogrula(
        birim_donusumleri: dict[str, Decimal], temel_birim: str
    ) -> dict[str, Decimal]:
        """Ek birimleri kontrol eder; adları küçük harfe çevrilmiş yeni sözlük verir.

        Ör. {" Koli ": Decimal("12")} → {"koli": Decimal("12")}.

        Raises:
            GecersizGirisError: Birim adı boşsa ya da temel birimle aynıysa,
                katsayı sayı değilse ya da 0'dan büyük değilse (30e).
        """
        temiz: dict[str, Decimal] = {}
        for birim, katsayi in birim_donusumleri.items():
            birim = birim.strip().lower()
            if not birim or birim == temel_birim:
                raise GecersizGirisError(
                    f"Dönüşüm birimi boş ya da temel birimle aynı olamaz: {birim}",
                    kod="30e",
                )
            if not isinstance(katsayi, Decimal) or katsayi <= 0:
                raise GecersizGirisError(
                    f"{birim} için katsayı 0'dan büyük bir sayı olmalı: {katsayi}",
                    kod="30e",
                )
            temiz[birim] = katsayi
        return temiz

    def malzeme_bul(self, malzeme_kodu: str) -> Malzeme:
        """Malzeme kartını koduyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Args:
            malzeme_kodu: Kart kodu, ör. "MLZ-0001".

        Returns:
            Bulunan Malzeme.

        Raises:
            KayitBulunamadiError: Kod yoksa (31a).
        """
        return self._veri.kayit_bul(self._veri.malzemeler, malzeme_kodu, kod="31a")

    def malzemeleri_listele(self) -> list[Malzeme]:
        """Bütün malzemeleri kayıt sırasıyla verir.

        Returns:
            Malzeme listesi; malzeme yoksa boş liste.
        """
        return list(self._veri.malzemeler.values())

    def benzer_adli_malzemeler(self, malzeme_adi: str) -> list[Malzeme]:
        """Adı yeni ada benzeyen kartları en benzerden başlayarak verir.

        Yazım farkını ("A4 KAĞIT", "A4 Kagıdı") ve yakın adları ("A3 Kağıt")
        yakalar; ölçü BENZER_AD_ESIGI. Kayıt engellenmez; menü uyarır,
        kullanıcı karar verir. Tedarikçiye bakılmaz: kart tedarikçiden
        bağımsızdır, kimden alındığı siparişte yazar.

        Args:
            malzeme_adi: Eklenmek istenen ad.

        Returns:
            Benzer adlı malzemeler; yoksa boş liste.
        """
        puanlilar: list[tuple[float, Malzeme]] = []
        for malzeme in self._veri.malzemeler.values():
            puan = ad_benzerligi(malzeme_adi, malzeme.malzeme_adi)
            if puan >= BENZER_AD_ESIGI:
                puanlilar.append((puan, malzeme))
        puanlilar.sort(key=lambda puanli: puanli[0], reverse=True)
        return [malzeme for _, malzeme in puanlilar]

    def _malzeme_kullanildi_mi(self, malzeme_kodu: str) -> bool:
        """Malzeme herhangi bir talep, teklif ya da sipariş kaleminde geçiyor mu?

        İptal edilmiş belgeler de sayılır: kalemleri kayıtta durur.
        """
        for talep in self._veri.talepler.values():
            for talep_kalemi in talep.talep_kalemleri:
                if talep_kalemi.malzeme_kodu == malzeme_kodu:
                    return True
        for teklif in self._veri.teklifler.values():
            for teklif_kalemi in teklif.teklif_kalemleri:
                if teklif_kalemi.malzeme_kodu == malzeme_kodu:
                    return True
        for siparis in self._veri.siparisler.values():
            for siparis_kalemi in siparis.siparis_kalemleri:
                if siparis_kalemi.malzeme_kodu == malzeme_kodu:
                    return True
        return False

    def _yeni_temel_birim(self, malzeme: Malzeme, temel_birim: str | None) -> str:
        """Güncellemede kartın temel birimi ne olacak? Değişmiyorsa eskisi.

        Raises:
            GecersizGirisError: Birim boşsa (30b).
            IslemYapilamazError: Kullanılmış malzemenin birimi değişirse (31b).
        """
        if temel_birim is None:
            return malzeme.temel_birim
        temel_birim = self._temel_birimi_dogrula(temel_birim)
        if temel_birim != malzeme.temel_birim and self._malzeme_kullanildi_mi(
            malzeme.malzeme_kodu
        ):
            raise IslemYapilamazError(
                f"{malzeme.malzeme_kodu} kalemlerde kullanıldı; temel birimi "
                f"({malzeme.temel_birim}) değiştirilemez",
                kod="31b",
            )
        return temel_birim

    def malzeme_guncelle(
        self,
        malzeme_kodu: str,
        *,
        malzeme_adi: str | None = None,
        kategori: Kategori | str | None = None,
        temel_birim: str | None = None,
        miktar_tavani: Decimal | None = None,
        birim_donusumleri: dict[str, Decimal] | None = None,
        ozel_tolerans: OzelTolerans | None = None,
    ) -> Malzeme:
        """Malzeme kartını günceller (v2b Malzeme).

        None verilen alan değişmez. Önce bütün kontroller yapılır, sonra
        alanlar birlikte yazılır; bir alan hatalıysa hiçbiri değişmez.
        Değişiklik sadece bundan sonra açılan kalemleri etkiler; eski
        kalemlerdeki kopya kalır (E59 kalıbı). Kullanılmış malzemenin temel
        birimi değişmez: eski miktarlar yanlış birimle okunurdu (SAP'de de
        stoklu malzemenin temel birimi değişmez).

        Args:
            malzeme_kodu: Güncellenecek kart, ör. "MLZ-0001".
            malzeme_adi: Yeni ad.
            kategori: Yeni kategori.
            temel_birim: Yeni temel birim; sadece kullanılmamış kartta.
            miktar_tavani: Yeni miktar tavanı.
            birim_donusumleri: Ek birimlerin yeni tam listesi.
            ozel_tolerans: Yeni özel tolerans (tamamı).

        Returns:
            Güncellenmiş Malzeme.

        Raises:
            KayitBulunamadiError: Kart yoksa (31a).
            IslemYapilamazError: Kullanılmış malzemenin temel birimi
                değiştirilmek istenirse (31b).
            GecersizGirisError: 30a-30f.
        """
        simdi = self._veri.saat()
        malzeme = self.malzeme_bul(malzeme_kodu)
        if malzeme_adi is not None:
            malzeme_adi = self._malzeme_adini_dogrula(malzeme_adi)
        if kategori is not None:
            kategori = self._malzeme_kategorisini_dogrula(kategori)
        yeni_temel_birim = self._yeni_temel_birim(malzeme, temel_birim)
        self._miktar_tavanini_dogrula(miktar_tavani)
        if birim_donusumleri is None:
            birim_donusumleri = malzeme.birim_donusumleri
        birim_donusumleri = self._donusumleri_dogrula(
            birim_donusumleri, yeni_temel_birim
        )
        if ozel_tolerans is not None:
            toleransi_dogrula(ozel_tolerans, kod="30f")
        if malzeme_adi is not None:
            malzeme.malzeme_adi = malzeme_adi
        if kategori is not None:
            malzeme.kategori = Kategori(kategori)
        malzeme.temel_birim = yeni_temel_birim
        if miktar_tavani is not None:
            malzeme.miktar_tavani = miktar_tavani
        malzeme.birim_donusumleri = birim_donusumleri
        if ozel_tolerans is not None:
            malzeme.ozel_tolerans = ozel_tolerans
        self._veri.kaydet(simdi)
        return malzeme
