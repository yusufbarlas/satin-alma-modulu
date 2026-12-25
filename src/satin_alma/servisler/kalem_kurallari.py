"""Kalem kuralları: talep, teklif ve siparişin ortak kalem kontrolleri."""

from decimal import Decimal

from satin_alma.ayarlar import KALEM_NO_ARTISI, TOLERANSLAR, IskontoTuru
from satin_alma.hatalar import GecersizGirisError, IslemYapilamazError
from satin_alma.modeller import Malzeme, TalepDurumu, TalepKalemi
from satin_alma.para import iskontoyu_dogrula
from satin_alma.servisler.ortak_kurallar import KalemGirdisi
from satin_alma.servisler.ortak_veri import OrtakVeri


class KalemKurallari:
    """Kalem girdisini doğrular, malzeme kartından doldurur, talep bağını kurar."""

    def __init__(self, veri: OrtakVeri) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
        """
        self._veri = veri

    def _kalemi_dogrula(
        self,
        kalem: KalemGirdisi,
        kalem_no: int,
        fiyat_alani: str,
        fiyat_zorunlu: bool,
    ) -> None:
        """Tek bir kalem sözlüğünü ortak kurallara göre kontrol eder.

        Hata kodları ve sıra kalemleri_dogrula'daki gibidir; kalem_no
        sadece hata mesajı içindir.
        """
        fiyat = kalem.get(fiyat_alani)

        if not kalem["malzeme_adi"] or not kalem["malzeme_adi"].strip():
            raise GecersizGirisError(
                f"Kalem {kalem_no}: malzeme adı boş olamaz",
                kod="2c",
            )
        if not kalem["birim"] or not kalem["birim"].strip():
            raise GecersizGirisError(
                f"Kalem {kalem_no}: birim boş olamaz",
                kod="2c",
            )
        if not isinstance(kalem["miktar"], Decimal):
            raise GecersizGirisError(
                f"Kalem {kalem_no}: miktar sayı olmalı",
                kod="2d",
            )
        if (fiyat is not None or fiyat_zorunlu) and not isinstance(fiyat, Decimal):
            raise GecersizGirisError(
                f"Kalem {kalem_no}: birim fiyat sayı olmalı",
                kod="2d",
            )
        if kalem["miktar"] <= 0:
            raise GecersizGirisError(
                f"Kalem {kalem_no}: miktar 0'dan büyük olmalı",
                kod="2e",
            )
        if fiyat is not None and fiyat <= 0:
            raise GecersizGirisError(
                f"Kalem {kalem_no}: birim fiyat 0'dan büyük olmalı",
                kod="2e",
            )
        if kalem["kategori"] not in TOLERANSLAR:
            raise GecersizGirisError(
                f"Kalem {kalem_no}: geçersiz kategori: {kalem['kategori']}",
                kod="2f",
            )
        miktar_tavani = kalem.get("miktar_tavani")
        if miktar_tavani is not None and miktar_tavani < 0:
            raise GecersizGirisError(
                f"Kalem {kalem_no}: miktar tavanı negatif olamaz",
                kod="2g",
            )
        if fiyat is not None:
            iskontoyu_dogrula(
                fiyat,
                kalem.get("iskonto_turu", IskontoTuru.ORAN),
                kalem.get("iskonto_degeri", Decimal("0")),
            )

    def kalemi_karttan_doldur(self, kalem: KalemGirdisi, kalem_no: int) -> KalemGirdisi:
        """Talepsiz kalemi malzeme kartından tamamlar (v2b Malzeme, E158).

        Kalemde malzeme kodu zorunludur; ad, kategori ve dönüşüm katsayısı
        karttan kopyalanır, elle verilmez (ajan kalemi koddan tanır). Birim
        verilmezse temel birim; verilirse kartın temel birimi ya da dönüşüm
        birimlerinden biri olmalıdır. Gelen sözlük değişmez; yeni sözlük
        döner.

        Args:
            kalem: Menüden / API'den gelen kalem sözlüğü; malzeme_kodu,
                isteğe bağlı birim.
            kalem_no: Hata mesajı için kalemin sırası (10, 20 …).

        Returns:
            malzeme_kodu, malzeme_adi, birim, kategori, donusum_katsayisi
            doldurulmuş yeni kalem sözlüğü.

        Raises:
            GecersizGirisError: Ad / kategori / miktar tavanı elle
                verilmişse (2l), kod yoksa (2i), birim kartta yoksa (2k).
            KayitBulunamadiError: Malzeme kayıtlı değilse (2j).
        """
        elle_verilenler = [
            alan
            for alan in ("malzeme_adi", "kategori", "miktar_tavani")
            if alan in kalem
        ]
        if elle_verilenler:
            raise GecersizGirisError(
                f"Kalem {kalem_no}: {', '.join(elle_verilenler)} malzeme "
                f"kartından gelir, ayrıca verilmez",
                kod="2l",
            )
        malzeme_kodu = kalem.get("malzeme_kodu")
        if not isinstance(malzeme_kodu, str) or not malzeme_kodu.strip():
            raise GecersizGirisError(
                f"Kalem {kalem_no}: malzeme kodu zorunlu", kod="2i"
            )
        malzeme = self._veri.kayit_bul(
            self._veri.malzemeler, malzeme_kodu.strip().upper(), kod="2j"
        )
        birim, katsayi = self._kalem_birimi(malzeme, kalem.get("birim"), kalem_no)
        hazir_kalem = dict(kalem)
        hazir_kalem["malzeme_kodu"] = malzeme.malzeme_kodu
        hazir_kalem["malzeme_adi"] = malzeme.malzeme_adi
        hazir_kalem["birim"] = birim
        hazir_kalem["kategori"] = malzeme.kategori
        hazir_kalem["donusum_katsayisi"] = katsayi
        return hazir_kalem

    @staticmethod
    def _kalem_birimi(
        malzeme: Malzeme, birim: str | None, kalem_no: int
    ) -> tuple[str, Decimal]:
        """Kalemin birimini ve dönüşüm katsayısını verir.

        Ör. temel birim "adet", {"koli": 12}: None → ("adet", 1);
        "Koli" → ("koli", 12).

        Raises:
            GecersizGirisError: Birim kartta tanımlı değilse (2k).
        """
        if birim is None or not str(birim).strip():
            return malzeme.temel_birim, Decimal("1")
        birim = str(birim).strip().lower()
        if birim == malzeme.temel_birim:
            return birim, Decimal("1")
        if birim in malzeme.birim_donusumleri:
            return birim, malzeme.birim_donusumleri[birim]
        izinli = [malzeme.temel_birim, *malzeme.birim_donusumleri]
        raise GecersizGirisError(
            f"Kalem {kalem_no}: {malzeme.malzeme_kodu} için birim "
            f"{', '.join(izinli)} olabilir: {birim}",
            kod="2k",
        )

    def kalemleri_dogrula(
        self,
        kalemler: list[KalemGirdisi],
        fiyat_alani: str = "birim_fiyat",
        fiyat_zorunlu: bool = True,
    ) -> None:
        """Kalem sözlüklerinin ortak kurallarını kontrol eder.

        Sipariş, talep ve teklif kalemlerinin ortak yardımcısı; hiçbir
        şeyi değiştirmez, kaydetmez. Kalem nesnesini çağıran metot kurar.
        Tür kontrolü (2d) karşılaştırmalardan (2e) önce yapılır; yoksa
        metin bir değer TypeError verir.

        Args:
            kalemler: Karttan tamamlanmış kalem sözlükleri
                (kalemi_karttan_doldur): malzeme_adi, miktar, birim,
                kategori. İsteğe bağlı: fiyat (adı fiyat_alani'nda),
                iskonto_turu, iskonto_degeri.
            fiyat_alani: Fiyatın anahtarı: siparişte ve teklifte
                "birim_fiyat", talepte "tahmini_birim_fiyat".
            fiyat_zorunlu: True ise fiyat girilmemiş kalem 2d hatası
                verir; False ise (talep) fiyatsız kalem kabul edilir.

        Raises:
            GecersizGirisError: Kalem yoksa (2b), malzeme adı ya da birim
                boşsa (2c), miktar ya da fiyat Decimal değilse (2d, B8),
                miktar ya da fiyat ≤ 0 ise (2e), kategori geçersizse (2f),
                iskonto geçersizse (13a, para.py). 2f ve 2g v2b Malzeme'den
                beri girişten gelmez (kategori ve tavan karttan).
        """
        if not kalemler:
            raise GecersizGirisError("En az bir kalem olmalı", kod="2b")

        kalem_no = KALEM_NO_ARTISI
        for kalem in kalemler:
            self._kalemi_dogrula(kalem, kalem_no, fiyat_alani, fiyat_zorunlu)
            kalem_no += KALEM_NO_ARTISI

    @staticmethod
    def talepten_kopyala(
        kalem: KalemGirdisi, talep_kalemi: TalepKalemi
    ) -> KalemGirdisi:
        """Talebe bağlı kalemin malzeme bilgisini talep kaleminden kopyalar (B6).

        Talep sürüm 5'ten önce açıldıysa malzeme kodu None kalır.
        """
        hazir_kalem = dict(kalem)
        hazir_kalem["malzeme_kodu"] = talep_kalemi.malzeme_kodu
        hazir_kalem["malzeme_adi"] = talep_kalemi.malzeme_adi
        hazir_kalem["birim"] = talep_kalemi.birim
        hazir_kalem["kategori"] = talep_kalemi.kategori
        hazir_kalem["donusum_katsayisi"] = talep_kalemi.donusum_katsayisi
        return hazir_kalem

    def bag_dogrula(
        self,
        kalem: KalemGirdisi,
        bulunamadi_kodu: str,
        onay_kodu: str,
        yarim_kodu: str,
        kopya_kodu: str,
    ) -> TalepKalemi | None:
        """Kalemin talep bağını kontrol eder, bağlı talep kalemini döndürür.

        Sipariş ve teklif kalemlerinin ortak yardımcısı (E120); hiçbir
        şeyi değiştirmez. Kodları çağıran metot verir (E129): teklifte
        19a / 19b / 19d / 19e, siparişte 18a / 20d / 20f / 20h. "Kalem o
        talepte yok" iki işlemde de aynıdır (19c). Bağlı kalemde malzeme,
        birim ve kategori talepten kopyalanır, ayrıca verilmez (B6).

        Args:
            kalem: Kalem sözlüğü; bağ için talep_no ve talep_kalem_no.
            bulunamadi_kodu: Talep bulunamazsa verilecek kod.
            onay_kodu: Talep iptal edilmiş ya da onaysızsa verilecek kod.
            yarim_kodu: Bağın tek alanı verilmişse verilecek kod.
            kopya_kodu: Bağlı kalemde malzeme / birim / kategori de
                verilmişse verilecek kod.

        Returns:
            Bağlı TalepKalemi; kalem talebe bağlı değilse None.

        Raises:
            GecersizGirisError: Bağ yarımsa (yarim_kodu), bağlı kalemde
                malzeme / birim / kategori verilmişse (kopya_kodu).
            KayitBulunamadiError: Talep yoksa (bulunamadi_kodu).
            IslemYapilamazError: Talep iptal edilmiş ya da ONAYLANDI
                değilse (onay_kodu, K2); kalem o talepte yoksa (19c).
        """
        talep_no = kalem.get("talep_no")
        talep_kalem_no = kalem.get("talep_kalem_no")
        if talep_no is None and talep_kalem_no is None:
            return None
        if talep_no is None or talep_kalem_no is None:
            raise GecersizGirisError(
                "Talep bağı yarım: talep_no ve talep_kalem_no birlikte verilmeli",
                kod=yarim_kodu,
            )
        kopya_alanlari = ("malzeme_kodu", "malzeme_adi", "birim", "kategori")
        if any(alan in kalem for alan in kopya_alanlari):
            raise GecersizGirisError(
                f"{talep_no} / {talep_kalem_no}: talebe bağlı kalemde "
                f"malzeme ve birim talepten gelir, ayrıca "
                f"verilmez",
                kod=kopya_kodu,
            )

        talep = self._veri.kayit_bul(self._veri.talepler, talep_no, kod=bulunamadi_kodu)
        if talep.iptal_bilgisi.iptal_edildi or talep.durum != TalepDurumu.ONAYLANDI:
            raise IslemYapilamazError(
                f"{talep_no}: sadece iptal edilmemiş ONAYLANDI talebe "
                f"bağlanılır (şu an {talep.durum})",
                kod=onay_kodu,
            )

        for talep_kalemi in talep.talep_kalemleri:
            if talep_kalemi.kalem_no == talep_kalem_no:
                return talep_kalemi
        raise IslemYapilamazError(
            f"{talep_no}: {talep_kalem_no} numaralı kalem talepte yok",
            kod="19c",
        )
