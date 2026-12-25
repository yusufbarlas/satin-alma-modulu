"""Satın alma servisi: belgeleri bellekte tutar, iş kurallarını uygular.

Menü (ana.py) ve senaryolar sadece SatinAlmaServisi'nin metotlarını
çağırır; belgeleri kendileri değiştirmez. Her başarılı işlemden sonra
veri dosyaya kaydedilir (E61).
"""

from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, TypeVar

from satin_alma.ayarlar import (
    AZAMI_VADE_GUN,
    BENZER_AD_ESIGI,
    IPTAL_GEREKCELERI,
    KALEM_NO_ARTISI,
    KARANTINA_KARAR_GEREKCELERI,
    KARAR_GEREKCELERI,
    KUCUK_FARK_ESIGI,
    ODEME_YONTEMLERI,
    OLAY_DOSYASI_ADI,
    ONEKLER,
    TEDARIKCI_DURUM_GEREKCELERI,
    TOLERANSLAR,
    VARSAYILAN_VADE_GUN,
    YASLANDIRMA_DILIMLERI,
    Gerekce,
    IskontoTuru,
    KapidaRedNedeni,
    KarantinaNedeni,
    Kategori,
    OdemeYontemi,
)
from satin_alma.depolama import kaydet, yukle
from satin_alma.eslestirme import (
    EslestirmeSonucu,
    KovaSonucu,
    gecerli_siniri_bul,
    kovalara_ayir,
    kurallari_uygula,
)
from satin_alma.hatalar import (
    DepolamaError,
    GecersizGirisError,
    IslemYapilamazError,
    KayitBulunamadiError,
)
from satin_alma.modeller import (
    TEDARIKCI_DURUM_GECISLERI,
    Fatura,
    FaturaDurumu,
    FaturaKalemi,
    IrtibatKisisi,
    KarantinaKarari,
    MalKabul,
    MalKabulDagitimi,
    MalKabulKalemi,
    Malzeme,
    NedenliMiktar,
    Odeme,
    OdemeKalemi,
    OzelTolerans,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
    Talep,
    TalepDurumu,
    TalepKalemi,
    Tedarikci,
    TedarikciDurumu,
    Teklif,
    TeklifDurumu,
    TeklifKalemi,
    ToleransKopyasi,
)
from satin_alma.olaylar import DurumOzeti, olaylari_bul, olaylari_yaz
from satin_alma.para import iskontoyu_dogrula, net_fiyat_hesapla
from satin_alma.tarihler import gercek_saat, tarihi_yaz, yerel_gun
from satin_alma.vergi_no import vergi_no_dogrula

# Menüden (ve v3a'da API'den) gelen kalem sözlüğü; alanlar servis içinde
# doğrulanır. v3a'da Pydantic modeli bunun yerini alır (E140).
KalemGirdisi = dict[str, Any]

# _kayit_bul hangi sözlükte ararsa o belge türünü döndürür (Siparis, Fatura...).
T = TypeVar("T")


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


# _kayit_bul'un hata mesajında kullanılan belge türü adları (E132):
# (servisteki sözlüğün adı, ekranda görünen tür).
BELGE_TURLERI = (
    ("tedarikciler", "Tedarikçi"),
    ("talepler", "Talep"),
    ("teklifler", "Teklif"),
    ("siparisler", "Sipariş"),
    ("mal_kabuller", "Mal kabul"),
    ("faturalar", "Fatura"),
    ("odemeler", "Ödeme"),
    ("malzemeler", "Malzeme"),
)


def _belge_tarihini_dogrula(
    belge_tarihi: date, kayit_tarihi: date, bugun: date, belge_adi: str, kod: str
) -> None:
    """Dışarıdan gelen kâğıdın tarihini kontrol eder (E156, E167).

    Belge tarihi (SAP BLDAT) kayıt tarihinden (BUDAT) ve bugünden ileri
    olamaz; kayıt tarihinin kendisi ileri olabilir (dönem kontrolü v3
    sonrası).

    Args:
        belge_tarihi: Kâğıttaki tarih.
        kayit_tarihi: Belgenin kayıt tarihi.
        bugun: İşlemin yerel günü.
        belge_adi: Mesajda görünen ad, ör. "Fatura tarihi".
        kod: Hata kodu; çağıran verir (4j, 5j, 19g).

    Raises:
        GecersizGirisError: Belge tarihi ileriyse.
    """
    if belge_tarihi > min(kayit_tarihi, bugun):
        raise GecersizGirisError(
            f"{belge_adi} ({tarihi_yaz(belge_tarihi)}) kayıt tarihinden "
            f"({tarihi_yaz(kayit_tarihi)}) ve bugünden ileri olamaz",
            kod=kod,
        )


def _siparisten_once_olamaz(kayit_tarihi: date, siparis: Siparis, kod: str) -> None:
    """Siparişe bağlı belgenin kayıt tarihi siparişten önce olamaz (E53).

    Args:
        kayit_tarihi: Mal kabulün ya da faturanın kayıt tarihi.
        siparis: Bağlı sipariş.
        kod: Hata kodu; çağıran verir (4k, 5l).

    Raises:
        GecersizGirisError: Kayıt tarihi siparişin kayıt tarihinden önceyse.
    """
    if kayit_tarihi < siparis.kayit_tarihi:
        raise GecersizGirisError(
            f"Kayıt tarihi ({tarihi_yaz(kayit_tarihi)}) {siparis.siparis_no} "
            f"siparişinin kayıt tarihinden ({tarihi_yaz(siparis.kayit_tarihi)}) "
            f"önce olamaz",
            kod=kod,
        )


# Saat: çağrılınca zaman dilimli şu anı döndüren fonksiyon (E157).
# Türkçe harfleri karşılaştırma için sade karşılıklarına çevirir.
SADE_HARFLER = str.maketrans("ığşçöüâîû", "igscouaiu")


def _ad_anahtari(ad: str) -> str:
    """Adı karşılaştırma anahtarına çevirir: küçük, sade harf ve rakam.

    Örnek: "ABC Ltd." → "abcltd"; "A4 KAĞIT", "a4 kagit" → "a4kagit"
    (benzer ad uyarısı, E173). Sadece karşılaştırmada kullanılır; kartta ad
    yazıldığı gibi kalır.
    """
    ad = ad.replace("İ", "i").replace("I", "i").casefold().translate(SADE_HARFLER)
    return "".join(karakter for karakter in ad if karakter.isalnum())


def _ad_benzerligi(ad: str, diger_ad: str) -> float:
    """İki adın benzerliğini 0 (hiç) ile 1 (aynı) arasında verir."""
    return SequenceMatcher(None, _ad_anahtari(ad), _ad_anahtari(diger_ad)).ratio()


Saat = Callable[[], datetime]


class SatinAlmaServisi:
    """Satın alma sürecinin bütün işlemleri: talep, teklif, sipariş, mal
    kabul, fatura, ödeme.

    Belgeler numarayla anahtarlı sözlüklerde tutulur (ör. "SAS-0001" →
    Siparis). Her başarılı işlem sonunda _kaydet çağrılır; hata veren
    işlem hiçbir şeyi kaydetmez (E61).
    """

    def __init__(self, dosya_yolu: str | Path, saat: Saat = gercek_saat) -> None:
        """Veri dosyasını açar ve belgeleri sözlüklere yerleştirir.

        Saat dışarıdan verilir (bağımlılık enjeksiyonu, E157): programda
        gerçek saat, testlerde SabitSaat. Her işlem saati bir kez okur
        (simdi); o işlemdeki kayıt tarihi ve olay zamanı bu tek andan türer.

        Args:
            dosya_yolu: Veri dosyasının yolu (programda VERI_DOSYASI,
                testlerde tmp_path altındaki geçici dosya).
            saat: Çağrılınca zaman dilimli şu anı (UTC) döndüren fonksiyon.

        Raises:
            DepolamaError: Dosya bozuksa ya da sürümü uyumsuzsa (10a, 10c).
        """
        self.dosya_yolu = dosya_yolu
        self.saat = saat
        self.olay_dosyasi = Path(dosya_yolu).with_name(OLAY_DOSYASI_ADI)
        self._yukle()

    def bugun(self) -> date:
        """Saatin şu anki gününü yerel saat diliminde döndürür.

        Menünün "Enter = bugün" varsayılanı içindir (E164).

        Returns:
            SAAT_DILIMI'ndeki bugünün tarihi.
        """
        return yerel_gun(self.saat())

    def _yukle(self) -> None:
        """Veri dosyasını okur ve belgeleri sözlüklere yerleştirir.

        __init__ açılışta, _kaydet kayıt hata verince çağırır (B4): bellek
        dosyanın son sağlam hâline döner. Dosya yoksa boş veriyle başlar.

        Raises:
            DepolamaError: Dosya bozuksa ya da sürümü uyumsuzsa (10a, 10c).
        """
        veri = yukle(self.dosya_yolu)

        self.veri_surumu = veri["veri_surumu"]
        self.sayaclar = veri["sayaclar"]
        self.karantina_kararlari = veri["karantina_kararlari"]

        self.tedarikciler: dict[str, Tedarikci] = {}
        for tedarikci in veri["tedarikciler"]:
            self.tedarikciler[tedarikci.tedarikci_kodu] = tedarikci

        self.siparisler: dict[str, Siparis] = {}
        for siparis in veri["siparisler"]:
            self.siparisler[siparis.siparis_no] = siparis

        self.mal_kabuller: dict[str, MalKabul] = {}
        for mal_kabul in veri["mal_kabuller"]:
            self.mal_kabuller[mal_kabul.mal_kabul_no] = mal_kabul

        self.faturalar: dict[str, Fatura] = {}
        for fatura in veri["faturalar"]:
            self.faturalar[fatura.fatura_no] = fatura

        self.talepler: dict[str, Talep] = {}
        for talep in veri["talepler"]:
            self.talepler[talep.talep_no] = talep

        self.teklifler: dict[str, Teklif] = {}
        for teklif in veri["teklifler"]:
            self.teklifler[teklif.teklif_no] = teklif

        self.odemeler: dict[str, Odeme] = {}
        for odeme in veri["odemeler"]:
            self.odemeler[odeme.odeme_no] = odeme

        self.malzemeler: dict[str, Malzeme] = {}
        for malzeme in veri["malzemeler"]:
            self.malzemeler[malzeme.malzeme_kodu] = malzeme

        self._son_ozet = self._durum_ozeti()

    def _kaydet(self, simdi: datetime) -> None:
        """Bellekteki bütün veriyi dosyaya yazar.

        Sözlükler listeye çevrilir, depolama.kaydet çağrılır; kayıt başarılıysa
        önceki durum özetiyle farklar olaylar.jsonl'a yazılır (E143). Her başarılı
        işlemin son adımıdır (E61, E91). Yazma hata verirse bellek dosyadan
        yeniden yüklenir, sonra hata yukarı iletilir (B4): bellekte dosyada
        olmayan bir "hayalet" belge ya da artmış sayaç kalmaz. Dosyanın son
        sağlam hâlini güvenli yazma korur (B3).

        Args:
            simdi: İşlemin anı; olay zamanı olarak yazılır (E157).

        Raises:
            DepolamaError: Dosya yazılamazsa (10b).
        """
        veri = {
            "veri_surumu": self.veri_surumu,
            "sayaclar": self.sayaclar,
            "tedarikciler": list(self.tedarikciler.values()),
            "siparisler": list(self.siparisler.values()),
            "mal_kabuller": list(self.mal_kabuller.values()),
            "faturalar": list(self.faturalar.values()),
            "karantina_kararlari": self.karantina_kararlari,
            "talepler": list(self.talepler.values()),
            "teklifler": list(self.teklifler.values()),
            "odemeler": list(self.odemeler.values()),
            "malzemeler": list(self.malzemeler.values()),
        }
        try:
            kaydet(veri, self.dosya_yolu)
        except DepolamaError:
            self._yukle()
            raise
        simdiki = self._durum_ozeti()
        olaylari_yaz(self.olay_dosyasi, olaylari_bul(self._son_ozet, simdiki), simdi)
        self._son_ozet = simdiki

    def _durum_ozeti(self) -> DurumOzeti:
        """Bütün belgelerin durumunu ve iptal bilgisini tek sözlükte toplar.

        _kaydet bir önceki özetle karşılaştırıp olayları bulur (E143);
        hangi metot neyi değiştirdiyse hepsi yakalanır.

        Returns:
            (belge türü, belge no) → (durum ya da None, iptal edildi mi).
        """
        ozet: DurumOzeti = {}
        for tedarikci_kodu, tedarikci in self.tedarikciler.items():
            ozet[("tedarikci", tedarikci_kodu)] = (tedarikci.durum, False)
        for malzeme_kodu in self.malzemeler:
            ozet[("malzeme", malzeme_kodu)] = (None, False)
        for no, talep in self.talepler.items():
            ozet[("talep", no)] = (talep.durum, talep.iptal_bilgisi.iptal_edildi)
        for no, teklif in self.teklifler.items():
            ozet[("teklif", no)] = (teklif.durum, teklif.iptal_bilgisi.iptal_edildi)
        for no, siparis in self.siparisler.items():
            ozet[("siparis", no)] = (
                siparis.durum,
                siparis.iptal_bilgisi.iptal_edildi,
            )
        for no, mal_kabul in self.mal_kabuller.items():
            ozet[("mal_kabul", no)] = (None, mal_kabul.iptal_bilgisi.iptal_edildi)
        for no, fatura in self.faturalar.items():
            ozet[("fatura", no)] = (fatura.durum, fatura.iptal_bilgisi.iptal_edildi)
        for no, odeme in self.odemeler.items():
            ozet[("odeme", no)] = (None, odeme.iptal_bilgisi.iptal_edildi)
        return ozet

    def _numara_ver(self, onek: str) -> str:
        """Önekin sayacını bir artırır ve sıradaki belge numarasını döndürür.

        Sayaç önce artar, sonra numara üretilir (sayaç 0 ise ilk numara
        "SAS-0001"). Dosyaya yazmaz; işlemi yapan metot sonunda _kaydet'i
        çağırır.

        Args:
            onek: "TED", "SAS", "MKB" ya da "FTR".

        Returns:
            "SAS-0002" biçiminde numara.
        """
        self.sayaclar[onek] += 1
        return f"{onek}-{self.sayaclar[onek]:04d}"

    def _kayit_bul(self, kayitlar: dict[str, T], numara: str, kod: str) -> T:
        """Numarası verilen belgeyi verilen sözlükte bulur.

        Bütün belge türleri için tek yardımcı: hangi sözlükte aranacağını
        çağıran söyler (ör. self.siparisler). Bulunamazsa mesaj kaydın
        türünü söyler ("Fatura bulunamadı: FTR-0009"); numara boşsa
        "Fatura numarası girilmedi" der (E132). Tür, sözlüğün kendisinden
        çıkarılır; çağıranların değişmesi gerekmez.

        Args:
            kayitlar: Numarayla anahtarlı belge sözlüğü.
            numara: Aranan numara, ör. "SAS-0001".
            kod: Bulunamazsa verilecek hata kodu; çağıran metot işlemini
                bildiği için kodu o verir (E129), ör. "9a".

        Returns:
            Bulunan belge nesnesi.

        Raises:
            KayitBulunamadiError: Numara sözlükte yoksa (kod: çağıranın
                verdiği).
        """
        if numara not in kayitlar:
            belge_turu = "Kayıt"
            for alan_adi, tur_adi in BELGE_TURLERI:
                if getattr(self, alan_adi) is kayitlar:
                    belge_turu = tur_adi
            if not str(numara).strip():
                mesaj = f"{belge_turu} numarası girilmedi"
            else:
                mesaj = f"{belge_turu} bulunamadı: {numara}"
            raise KayitBulunamadiError(mesaj, kod=kod)
        return kayitlar[numara]

    def _aktif_mal_kabuller(self, siparis_no: str) -> list[MalKabul]:
        """Siparişin iptal edilmemiş mal kabullerini verir.

        Args:
            siparis_no: Sipariş numarası, ör. "SAS-0001".

        Returns:
            MalKabul listesi, kayıt sırasıyla; yoksa boş liste.
        """
        aktif_mal_kabuller = []
        for mal_kabul in self.mal_kabuller.values():
            if (
                mal_kabul.siparis_no == siparis_no
                and not mal_kabul.iptal_bilgisi.iptal_edildi
            ):
                aktif_mal_kabuller.append(mal_kabul)
        return aktif_mal_kabuller

    def _gerekceyi_dogrula(
        self,
        gerekce: str,
        notu: str | None,
        gecerli_gerekceler: tuple[Gerekce, ...],
        kod: str,
    ) -> None:
        """Gerekçe kodunu ve DIGER'in notunu kontrol eder.

        Karar, iptal ve karantina kararı metotlarının ortak yardımcısı
        (E113); hiçbir şeyi değiştirmez.

        Args:
            gerekce: Seçilen gerekçe kodu, ör. "MUKERRER_GIRIS".
            notu: Açıklama; gerekçe DIGER ise zorunlu.
            gecerli_gerekceler: O işlemin izinli gerekçeleri,
                ör. IPTAL_GEREKCELERI["FATURA"].
            kod: Hata kodu; çağıran metot verir (E129): 7c, 12a, 15c.

        Raises:
            GecersizGirisError: Gerekçe listede yoksa ya da DIGER seçilip
                not boşsa (kod: çağıranın verdiği).
        """
        if gerekce not in gecerli_gerekceler:
            raise GecersizGirisError(
                f"Geçersiz gerekçe: {gerekce}; geçerli olanlar: "
                f"{', '.join(gecerli_gerekceler)}",
                kod=kod,
            )
        if gerekce == "DIGER" and (not notu or not notu.strip()):
            raise GecersizGirisError(
                "DIGER seçildiğinde açıklama notu zorunlu",
                kod=kod,
            )

    def _kalemi_dogrula(
        self,
        kalem: KalemGirdisi,
        kalem_no: int,
        fiyat_alani: str,
        fiyat_zorunlu: bool,
    ) -> None:
        """Tek bir kalem sözlüğünü ortak kurallara göre kontrol eder.

        Hata kodları ve sıra _kalemleri_dogrula'daki gibidir; kalem_no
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

    def _kalemi_karttan_doldur(
        self, kalem: KalemGirdisi, kalem_no: int
    ) -> KalemGirdisi:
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
        malzeme = self._kayit_bul(
            self.malzemeler, malzeme_kodu.strip().upper(), kod="2j"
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

    def _kalemleri_dogrula(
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
                (_kalemi_karttan_doldur): malzeme_adi, miktar, birim,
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
        for siparis in self.siparisler.values():
            if siparis.iptal_bilgisi.iptal_edildi:
                continue
            for siparis_kalemi in siparis.siparis_kalemleri:
                if (
                    siparis_kalemi.talep_no == talep_no
                    and siparis_kalemi.talep_kalem_no == talep_kalem_no
                ):
                    return siparis
        return None

    @staticmethod
    def _talepten_kopyala(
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

    def _bag_dogrula(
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

        talep = self._kayit_bul(self.talepler, talep_no, kod=bulunamadi_kodu)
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
        simdi = self.saat()
        if not tedarikci_adi or not tedarikci_adi.strip():
            raise GecersizGirisError("Tedarikçi adı boş olamaz", kod="1a")
        vkn = vergi_no_dogrula(vkn)
        self._vkn_baska_kartta_yok(vkn)
        if vade_gun is None:
            vade_gun = VARSAYILAN_VADE_GUN
        self._kart_vadesini_dogrula(vade_gun)

        tedarikci_kodu = self._numara_ver(ONEKLER["tedarikci"])
        yeni_tedarikci = Tedarikci(
            tedarikci_kodu=tedarikci_kodu,
            tedarikci_adi=tedarikci_adi.strip(),
            firma_adi=firma_adi,
            olusturma_zamani=simdi,
            vkn=vkn,
            vade_gun=vade_gun,
        )
        self.tedarikciler[tedarikci_kodu] = yeni_tedarikci
        self._kaydet(simdi)
        return yeni_tedarikci

    def _vkn_baska_kartta_yok(self, vkn: str, haric_kod: str | None = None) -> None:
        """Aynı VKN'nin başka bir kartta kayıtlı olmadığını kontrol eder.

        Args:
            vkn: Temizlenmiş vergi numarası.
            haric_kod: Güncellenen kartın kodu; kendisiyle karşılaştırılmaz.

        Raises:
            IslemYapilamazError: Başka kartta aynı VKN varsa (1d).
        """
        for tedarikci in self.tedarikciler.values():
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
        aranan = _ad_anahtari(tedarikci_adi)
        benzerler: list[Tedarikci] = []
        for tedarikci in self.tedarikciler.values():
            if _ad_anahtari(tedarikci.tedarikci_adi) == aranan:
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
        return self._kayit_bul(self.tedarikciler, tedarikci_kodu, kod="29a")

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
        simdi = self.saat()
        tedarikci = self.tedarikci_bul(tedarikci_kodu)
        if tedarikci_adi is not None and not tedarikci_adi.strip():
            raise GecersizGirisError("Tedarikçi adı boş olamaz", kod="1a")
        if vkn is not None:
            vkn = vergi_no_dogrula(vkn)
            self._vkn_baska_kartta_yok(vkn, haric_kod=tedarikci.tedarikci_kodu)
        if vade_gun is not None:
            self._kart_vadesini_dogrula(vade_gun)
        if ozel_tolerans is not None:
            self._toleransi_dogrula(ozel_tolerans, kod="1h")
            tedarikci.ozel_tolerans = ozel_tolerans

        if tedarikci_adi is not None:
            tedarikci.tedarikci_adi = tedarikci_adi.strip()
        if firma_adi is not None:
            tedarikci.firma_adi = firma_adi
        if vkn is not None:
            tedarikci.vkn = vkn
        if vade_gun is not None:
            tedarikci.vade_gun = vade_gun
        self._kaydet(simdi)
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
        simdi = self.saat()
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
        self._kaydet(simdi)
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
        simdi = self.saat()
        tedarikci = self.tedarikci_bul(tedarikci_kodu)
        if yeni_durum not in TEDARIKCI_DURUM_GECISLERI[tedarikci.durum]:
            raise IslemYapilamazError(
                f"{tedarikci.tedarikci_kodu}: {tedarikci.durum.etiket} → "
                f"{yeni_durum.etiket} geçişine izin yok",
                kod="29b",
            )
        self._gerekceyi_dogrula(
            gerekce, notu, TEDARIKCI_DURUM_GEREKCELERI[yeni_durum], kod="29c"
        )
        tedarikci.durum_degistir(yeni_durum)
        tedarikci.durum_gerekcesi = gerekce
        tedarikci.durum_notu = notu
        self._kaydet(simdi)
        return tedarikci

    def _vkn_beyanini_dogrula(self, beyan: str, tedarikci_kodu: str) -> str:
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
        tedarikci = self.tedarikciler[tedarikci_kodu]
        if tedarikci.vkn is not None and beyan != tedarikci.vkn:
            raise IslemYapilamazError(
                f"Faturadaki vergi numarası ({beyan}) {tedarikci.tedarikci_kodu} "
                f"kartındakiyle ({tedarikci.vkn}) aynı değil; fatura başka "
                f"firmaya ait olabilir",
                kod="5n",
            )
        return beyan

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
        kart_vadesi = self.tedarikciler[tedarikci_kodu].vade_gun
        return kart_vadesi if kart_vadesi is not None else VARSAYILAN_VADE_GUN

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
        siparis_vadesi = self.siparis_bul(siparis_no).vade_gun
        return siparis_vadesi if siparis_vadesi is not None else VARSAYILAN_VADE_GUN

    def _tedarikci_kullanilabilir(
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
        tedarikci = self.tedarikciler[tedarikci_kodu]
        if tedarikci.durum in engelli_durumlar:
            raise IslemYapilamazError(
                f"{tedarikci.tedarikci_kodu} ({tedarikci.tedarikci_adi}) "
                f"{tedarikci.durum.etiket.lower()}; bu işlem yapılamaz",
                kod=kod,
            )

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
        simdi = self.saat()
        malzeme_adi = self._malzeme_adini_dogrula(malzeme_adi)
        temel_birim = self._temel_birimi_dogrula(temel_birim)
        kategori = self._malzeme_kategorisini_dogrula(kategori)
        self._miktar_tavanini_dogrula(miktar_tavani)
        donusumler = self._donusumleri_dogrula(birim_donusumleri or {}, temel_birim)
        if ozel_tolerans is None:
            ozel_tolerans = OzelTolerans()
        self._toleransi_dogrula(ozel_tolerans, kod="30f")
        malzeme_kodu = self._numara_ver(ONEKLER["malzeme"])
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
        self.malzemeler[malzeme_kodu] = yeni_malzeme
        self._kaydet(simdi)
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

    @staticmethod
    def _toleransi_dogrula(ozel_tolerans: OzelTolerans, kod: str) -> None:
        """Özel toleransın dolu alanlarının 0 ya da büyük sayı olduğunu
        kontrol eder. Kodu çağıran verir (E129): malzeme 30f, tedarikçi 1h.

        Raises:
            GecersizGirisError: Bir alan sayı değilse ya da negatifse.
        """
        for alan in fields(ozel_tolerans):
            deger = getattr(ozel_tolerans, alan.name)
            if deger is None or alan.name == "anlasma_notu":
                continue
            if not isinstance(deger, Decimal) or deger < 0:
                raise GecersizGirisError(
                    f"Tolerans değeri 0 ya da büyük bir sayı olmalı: "
                    f"{alan.name} = {deger}",
                    kod=kod,
                )

    def malzeme_bul(self, malzeme_kodu: str) -> Malzeme:
        """Malzeme kartını koduyla bulur ve döndürür; hiçbir şeyi değiştirmez.

        Args:
            malzeme_kodu: Kart kodu, ör. "MLZ-0001".

        Returns:
            Bulunan Malzeme.

        Raises:
            KayitBulunamadiError: Kod yoksa (31a).
        """
        return self._kayit_bul(self.malzemeler, malzeme_kodu, kod="31a")

    def malzemeleri_listele(self) -> list[Malzeme]:
        """Bütün malzemeleri kayıt sırasıyla verir.

        Returns:
            Malzeme listesi; malzeme yoksa boş liste.
        """
        return list(self.malzemeler.values())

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
        for malzeme in self.malzemeler.values():
            puan = _ad_benzerligi(malzeme_adi, malzeme.malzeme_adi)
            if puan >= BENZER_AD_ESIGI:
                puanlilar.append((puan, malzeme))
        puanlilar.sort(key=lambda puanli: puanli[0], reverse=True)
        return [malzeme for _, malzeme in puanlilar]

    def _malzeme_kullanildi_mi(self, malzeme_kodu: str) -> bool:
        """Malzeme herhangi bir talep, teklif ya da sipariş kaleminde geçiyor mu?

        İptal edilmiş belgeler de sayılır: kalemleri kayıtta durur.
        """
        for talep in self.talepler.values():
            for talep_kalemi in talep.talep_kalemleri:
                if talep_kalemi.malzeme_kodu == malzeme_kodu:
                    return True
        for teklif in self.teklifler.values():
            for teklif_kalemi in teklif.teklif_kalemleri:
                if teklif_kalemi.malzeme_kodu == malzeme_kodu:
                    return True
        for siparis in self.siparisler.values():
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
        simdi = self.saat()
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
            self._toleransi_dogrula(ozel_tolerans, kod="30f")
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
        self._kaydet(simdi)
        return malzeme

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
        simdi = self.saat()
        if not talep_eden or not talep_eden.strip():
            raise GecersizGirisError("Talep eden boş olamaz", kod="17a")
        kalemler = [
            self._kalemi_karttan_doldur(kalem, (sira + 1) * KALEM_NO_ARTISI)
            for sira, kalem in enumerate(kalemler)
        ]
        self._kalemleri_dogrula(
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

        talep_no = self._numara_ver(ONEKLER["talep"])
        yeni_talep = Talep(
            talep_no=talep_no,
            talep_eden=talep_eden.strip(),
            talep_kalemleri=talep_kalemleri,
            kayit_tarihi=tarih,
            olusturma_zamani=simdi,
        )
        self.talepler[talep_no] = yeni_talep
        self._kaydet(simdi)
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
        return self._kayit_bul(self.talepler, talep_no, kod="18a")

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
        simdi = self.saat()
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
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        talep = self.talep_bul(talep_no)
        if talep.iptal_bilgisi.iptal_edildi or talep.durum != TalepDurumu.TASLAK:
            raise IslemYapilamazError(
                f"{talep_no}: sadece iptal edilmemiş TASLAK talep reddedilir "
                f"(şu an {talep.durum})",
                kod="18b",
            )
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["TALEP_RED"],
            kod="7c",
        )
        talep.durum_degistir(TalepDurumu.REDDEDILDI)
        talep.karar_gerekcesi = gerekce
        talep.karar_notu = notu
        talep.karar_tarihi = tarih
        self._kaydet(simdi)

    def _talebe_bagli_aktif_belgeleri_kontrol_et(self, talep_no: str) -> None:
        """Talebe bağlı aktif teklif ya da sipariş varsa iptali durdurur (R3).

        Aktif teklif: iptal edilmemiş ve reddedilmemiş. Aktif sipariş:
        iptal edilmemiş.

        Raises:
            IslemYapilamazError: Bağlı aktif teklif ya da sipariş varsa (22a).
        """
        for teklif in self.teklifler.values():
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
        for siparis in self.siparisler.values():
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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        talep = self.talep_bul(talep_no)
        if talep.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{talep_no}: talep zaten iptal edilmiş",
                kod="22c",
            )
        self._talebe_bagli_aktif_belgeleri_kontrol_et(talep_no)
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["TALEP"],
            kod="12a",
        )
        talep.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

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
        simdi = self.saat()
        self._kayit_bul(self.tedarikciler, tedarikci_kodu, kod="19a")
        self._tedarikci_kullanilabilir(
            tedarikci_kodu, (TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF), "19i"
        )

        hazir_kalemler: list[KalemGirdisi] = []
        bagli_talep_kalemleri = []
        for kalem in kalemler:
            talep_kalemi = self._bag_dogrula(kalem, "19a", "19b", "19d", "19e")
            kalem_no = (len(hazir_kalemler) + 1) * KALEM_NO_ARTISI
            if talep_kalemi is not None:
                hazir_kalem = self._talepten_kopyala(kalem, talep_kalemi)
            else:
                hazir_kalem = self._kalemi_karttan_doldur(kalem, kalem_no)
            hazir_kalemler.append(hazir_kalem)
            bagli_talep_kalemleri.append(talep_kalemi)

        self._kalemleri_dogrula(hazir_kalemler)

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

        teklif_no = self._numara_ver(ONEKLER["teklif"])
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
        self.teklifler[teklif_no] = yeni_teklif
        self._kaydet(simdi)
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
            _belge_tarihini_dogrula(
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
        return self._kayit_bul(self.teklifler, teklif_no, kod="21a")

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
        for siparis in self.siparisler.values():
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
        simdi = self.saat()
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
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["TEKLIF_RED"],
            kod="7c",
        )
        teklif.durum_degistir(TeklifDurumu.REDDEDILDI)
        teklif.karar_gerekcesi = gerekce
        teklif.karar_notu = notu
        teklif.karar_tarihi = tarih
        self._kaydet(simdi)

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
        simdi = self.saat()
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
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["TEKLIF"],
            kod="12a",
        )
        teklif.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

    def _siparis_teklifini_kontrol_et(
        self, teklif_no: str, tedarikci_kodu: str
    ) -> None:
        """Kalemin bağlı olduğu teklif siparişe dönüşebilir mi, kontrol eder.

        Raises:
            KayitBulunamadiError: Teklif yoksa (20a).
            IslemYapilamazError: Teklif iptal edilmiş ya da ACIK değilse (20b),
                başka tedarikçinin teklifiyse (20e).
        """
        teklif = self._kayit_bul(self.teklifler, teklif_no, kod="20a")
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
        kartlar = [self.tedarikciler[tedarikci_kodu].ozel_tolerans]
        if malzeme_kodu is not None:
            kartlar.append(self.malzemeler[malzeme_kodu].ozel_tolerans)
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
        malzeme = self.malzemeler[kalem["malzeme_kodu"]]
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
        simdi = self.saat()
        self._kayit_bul(self.tedarikciler, tedarikci_kodu, kod="2a")
        self._tedarikci_kullanilabilir(
            tedarikci_kodu, (TedarikciDurumu.BLOKE, TedarikciDurumu.PASIF), "2h"
        )

        hazir_kalemler: list[KalemGirdisi] = []
        bagli_talep_kalemleri = []
        for kalem in kalemler:
            talep_kalemi = self._bag_dogrula(kalem, "18a", "20d", "20f", "20h")
            kalem_no = (len(hazir_kalemler) + 1) * KALEM_NO_ARTISI
            if talep_kalemi is not None:
                hazir_kalem = self._talepten_kopyala(kalem, talep_kalemi)
            else:
                hazir_kalem = self._kalemi_karttan_doldur(kalem, kalem_no)
            hazir_kalemler.append(hazir_kalem)
            bagli_talep_kalemleri.append(talep_kalemi)

        self._kalemleri_dogrula(hazir_kalemler)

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

        siparis_no = self._numara_ver(ONEKLER["siparis"])
        yeni_siparis = Siparis(
            siparis_no=siparis_no,
            tedarikci_kodu=tedarikci_kodu,
            siparis_kalemleri=siparis_kalemleri,
            kayit_tarihi=tarih,
            olusturma_zamani=simdi,
            vade_gun=self.siparis_vadesi(tedarikci_kodu),
        )
        self.siparisler[siparis_no] = yeni_siparis
        self._kaydet(simdi)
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
        teklif = self._kayit_bul(self.teklifler, teklif_no, kod="20a")
        if tarih is None:
            tarih = self.bugun()
        if teklif.gecerlilik_tarihi is not None and tarih > teklif.gecerlilik_tarihi:
            raise IslemYapilamazError(
                f"{teklif_no}: teklifin geçerlilik süresi "
                f"{tarihi_yaz(teklif.gecerlilik_tarihi)} tarihinde dolmuş",
                kod="20j",
            )
        if self.teklif_siparise_donustu_mu(teklif_no):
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
        simdi = self.saat()
        siparis = self._kayit_bul(self.siparisler, siparis_no, kod="3a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş iptal edilmiş, onaylanamaz",
                kod="3b",
            )
        siparis.durum_degistir(SiparisDurumu.ONAYLANDI)
        self._kaydet(simdi)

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
        return self._kayit_bul(self.siparisler, siparis_no, kod="27a")

    def mal_kabul_bul(self, mal_kabul_no: str) -> MalKabul:
        """Mal kabulü numarasıyla bulur ve döndürür (E112).

        Args:
            mal_kabul_no: Mal kabul numarası, ör. "MKB-0001".

        Returns:
            Bulunan MalKabul.

        Raises:
            KayitBulunamadiError: Numara yoksa (27b).
        """
        return self._kayit_bul(self.mal_kabuller, mal_kabul_no, kod="27b")

    def fatura_bul(self, fatura_no: str) -> Fatura:
        """Faturayı numarasıyla bulur ve döndürür (E112).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            Bulunan Fatura.

        Raises:
            KayitBulunamadiError: Numara yoksa (27c).
        """
        return self._kayit_bul(self.faturalar, fatura_no, kod="27c")

    def tedarikcileri_listele(self) -> list[Tedarikci]:
        """Bütün tedarikçileri kayıt sırasıyla verir (E112).

        Menü sipariş açarken tedarikçi seçtirmek için kullanır.

        Returns:
            Tedarikci listesi; tedarikçi yoksa boş liste.
        """
        return list(self.tedarikciler.values())

    def _mal_kabul_yapilabilir_siparis(self, siparis_no: str) -> Siparis:
        """Mal kabulü yapılacak siparişi bulur; uygun değilse durdurur.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (4a).
            IslemYapilamazError: Sipariş iptal edilmiş ya da onaylı değilse
                (4b); siparişin aktif mal kabulü zaten varsa (4c).
        """
        siparis = self._kayit_bul(self.siparisler, siparis_no, kod="4a")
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
        if self._aktif_mal_kabuller(siparis_no):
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

    def _bekleyen_faturalari_eslestir(
        self, siparis_no: str, simdi: datetime
    ) -> list[str]:
        """Siparişin eşleşme bekleyen aktif faturalarını eşleştirir (R2).

        simdi, mal kabulün anıdır; eşleştirme aynı anla yazılır (E157).

        Returns:
            Eşleştirilen fatura numaraları; yoksa boş liste.
        """
        eslesen_faturalar = []
        for fatura in self.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.ESLESME_BEKLIYOR
                and not fatura.iptal_bilgisi.iptal_edildi
                and fatura.siparis_no == siparis_no
            ):
                self.eslestir(fatura.fatura_no, simdi=simdi)
                eslesen_faturalar.append(fatura.fatura_no)
        return eslesen_faturalar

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
        simdi = self.saat()
        siparis = self._mal_kabul_yapilabilir_siparis(siparis_no)
        if tarih is None:
            tarih = yerel_gun(simdi)
        if belge_tarihi is None:
            belge_tarihi = tarih
        _belge_tarihini_dogrula(
            belge_tarihi, tarih, yerel_gun(simdi), "İrsaliye tarihi", kod="4j"
        )
        _siparisten_once_olamaz(tarih, siparis, kod="4k")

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

        mal_kabul_no = self._numara_ver(ONEKLER["mal_kabul"])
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
        self.mal_kabuller[mal_kabul_no] = mal_kabul
        self._kaydet(simdi)

        return MalKabulSonucu(
            mal_kabul=mal_kabul,
            kova_sonuclari=kova_sonuclari,
            eslesen_faturalar=self._bekleyen_faturalari_eslestir(siparis_no, simdi),
        )

    def _faturalanabilir_siparis(self, siparis_no: str) -> Siparis:
        """Faturası girilecek siparişi bulur; onaylı ve aktif değilse durdurur.

        Raises:
            KayitBulunamadiError: Sipariş yoksa (5a).
            IslemYapilamazError: Sipariş iptal edilmiş ya da onaylı değilse (5b).
        """
        siparis = self._kayit_bul(self.siparisler, siparis_no, kod="5a")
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
        for fatura in self.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.REDDEDILDI
                or fatura.iptal_bilgisi.iptal_edildi
            ):
                continue
            faturanin_siparisi = self._kayit_bul(
                self.siparisler, fatura.siparis_no, kod="26c"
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
        malzeme = self._kayit_bul(self.malzemeler, str(beyan).strip().upper(), kod="5o")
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
        simdi = self.saat()
        siparis = self._faturalanabilir_siparis(siparis_no)
        self._tedarikci_kullanilabilir(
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
        _belge_tarihini_dogrula(
            belge_tarihi, tarih, yerel_gun(simdi), "Fatura tarihi", kod="5j"
        )
        _siparisten_once_olamaz(tarih, siparis, kod="5l")
        if vade_gun is None:
            vade_gun = self.fatura_vadesi(siparis.siparis_no)
        if not 0 <= vade_gun <= AZAMI_VADE_GUN:
            raise GecersizGirisError(
                f"Vade günü 0 ile {AZAMI_VADE_GUN} arasında olmalı: {vade_gun}",
                kod="5k",
            )

        if tedarikci_vkn is not None:
            tedarikci_vkn = self._vkn_beyanini_dogrula(
                tedarikci_vkn, siparis.tedarikci_kodu
            )
        fatura_kalemleri = self._fatura_kalemlerini_kur(siparis, kalemler)

        fatura_no = self._numara_ver(ONEKLER["fatura"])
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
        self.faturalar[fatura_no] = fatura

        if self._aktif_mal_kabuller(siparis_no):
            self.eslestir(fatura_no, simdi=simdi)
        else:
            self._kaydet(simdi)
        return fatura

    def _eslestirme_sonucu_hesapla(self, fatura: Fatura) -> EslestirmeSonucu:
        """Faturanın eşleştirme sonucunu hesaplar; hiçbir şeyi değiştirmez.

        Faturadaki her sipariş kalemi için aktif mal kabullerde kabul
        edilen ve aktif faturalarda faturalanan toplamları kurar, sonra
        kurallari_uygula'yı çağırır. Aktif mal kabul: iptal edilmemiş;
        aktif fatura: iptal edilmemiş ve REDDEDILDI olmayan.

        Args:
            fatura: Eşleştirilecek Fatura nesnesi.

        Returns:
            EslestirmeSonucu.
        """
        siparis_bul = self._kayit_bul(self.siparisler, fatura.siparis_no, kod="26c")
        kabul_toplamlari = {}
        faturalanan_toplamlar = {}

        for kalem in fatura.fatura_kalemleri:
            kabul_toplamlari[kalem.siparis_kalem_no] = Decimal("0")
            faturalanan_toplamlar[kalem.siparis_kalem_no] = Decimal("0")

        for mal_kabul in self._aktif_mal_kabuller(fatura.siparis_no):
            for mal_kabul_kalemi in mal_kabul.mal_kabul_kalemleri:
                if mal_kabul_kalemi.siparis_kalem_no in kabul_toplamlari:
                    kabul_toplamlari[mal_kabul_kalemi.siparis_kalem_no] += (
                        mal_kabul_kalemi.kabul_edilen_miktar
                    )

        for diger_fatura in self.faturalar.values():
            if (
                diger_fatura.siparis_no == fatura.siparis_no
                and not diger_fatura.iptal_bilgisi.iptal_edildi
                and diger_fatura.durum != FaturaDurumu.REDDEDILDI
            ):
                for fatura_kalemi in diger_fatura.fatura_kalemleri:
                    if fatura_kalemi.siparis_kalem_no in faturalanan_toplamlar:
                        faturalanan_toplamlar[fatura_kalemi.siparis_kalem_no] += (
                            fatura_kalemi.miktar
                        )

        kurallar = kurallari_uygula(
            siparis=siparis_bul,
            fatura=fatura,
            kabul_toplamlari=kabul_toplamlari,
            faturalanan_toplamlar=faturalanan_toplamlar,
        )
        return kurallar

    def eslestir(
        self, fatura_no: str, simdi: datetime | None = None
    ) -> EslestirmeSonucu:
        """Faturayı eşleştirir; sonucu faturaya yazar ve kaydeder.

        Önce bütün kontroller, sonra yazma (E114): fatura ESLESME_BEKLIYOR
        ve iptal edilmemiş olmalı, siparişin aktif mal kabulü olmalı.
        Hesabı _eslestirme_sonucu_hesapla yapar. v1a'da siparişin tek aktif
        mal kabulü olduğu için her fatura kalemi o mal kabulden kendi
        miktarı kadar kapanır (dağıtım, E107); dağıtım durumdan önce yazılır,
        6c olursa durum değişmemiş kalır. Menüde yok; fatura_kaydet ve
        mal_kabul_kaydet çağırır (E74).

        Args:
            fatura_no: Eşleştirilecek faturanın numarası, ör. "FTR-0001".
            simdi: İşlemin anı; fatura_kaydet ve mal_kabul_kaydet kendi
                anını verir (tek işlem, tek an, E157). Verilmezse saat okunur.

        Returns:
            EslestirmeSonucu.

        Raises:
            KayitBulunamadiError: Fatura yoksa (6a).
            IslemYapilamazError: Fatura ESLESME_BEKLIYOR değilse ya da iptal
                edilmişse (6b), siparişin aktif mal kabulü yoksa (6d).
            GecersizGirisError: Dağıtım fatura miktarını tutmazsa (6c).
        """
        if simdi is None:
            simdi = self.saat()
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="6a")
        if fatura.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura iptal edilmiş, eşleştirilemez",
                kod="6b",
            )
        if fatura.durum != FaturaDurumu.ESLESME_BEKLIYOR:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura eşleşme beklemiyor (şu an {fatura.durum})",
                kod="6b",
            )
        aktif_mal_kabuller = self._aktif_mal_kabuller(fatura.siparis_no)
        if not aktif_mal_kabuller:
            raise IslemYapilamazError(
                f"{fatura_no}: siparişin mal kabulü yok; fatura mal gelince "
                f"kendiliğinden eşleşir",
                kod="6d",
            )

        sonuc = self._eslestirme_sonucu_hesapla(fatura)
        mal_kabul = aktif_mal_kabuller[0]
        for kalem in fatura.fatura_kalemleri:
            kalem.dagitimi_yaz(
                [
                    MalKabulDagitimi(
                        mal_kabul_no=mal_kabul.mal_kabul_no,
                        miktar=kalem.miktar,
                    )
                ]
            )
        fatura.durum_degistir(sonuc.durum())
        fatura.bloke_neden_kodlari = sonuc.neden_kodlari()
        self._kaydet(simdi)
        return sonuc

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="7a")
        if fatura.durum != FaturaDurumu.BLOKE:
            raise IslemYapilamazError(
                f"{fatura_no}: sadece BLOKE fatura serbest bırakılabilir "
                f"(şu an {fatura.durum})",
                kod="7b",
            )
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["SERBEST"],
            kod="7c",
        )
        fatura.durum_degistir(FaturaDurumu.SERBEST)
        fatura.karar_gerekcesi = gerekce
        fatura.karar_notu = notu
        fatura.karar_tarihi = tarih
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="7a")
        if fatura.durum not in (FaturaDurumu.BLOKE, FaturaDurumu.ESLESME_BEKLIYOR):
            raise IslemYapilamazError(
                f"{fatura_no}: sadece BLOKE ya da ESLESME_BEKLIYOR fatura "
                f"reddedilebilir (şu an {fatura.durum})",
                kod="7b",
            )
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=KARAR_GEREKCELERI["REDDEDILDI"],
            kod="7c",
        )
        fatura.durum_degistir(FaturaDurumu.REDDEDILDI)
        fatura.karar_gerekcesi = gerekce
        fatura.karar_notu = notu
        fatura.karar_tarihi = tarih
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="9a")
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
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["FATURA"],
            kod="12a",
        )
        fatura.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        mal_kabul = self._kayit_bul(self.mal_kabuller, mal_kabul_no, kod="8a")
        if mal_kabul.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{mal_kabul_no}: mal kabul zaten iptal edilmiş",
                kod="8b",
            )
        for fatura in self.faturalar.values():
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
        for karar in self.karantina_kararlari:
            if karar.mal_kabul_no == mal_kabul_no:
                raise IslemYapilamazError(
                    f"{mal_kabul_no}: mal kabulün {karar.mal_kabul_kalem_no}. "
                    f"kalemine karantina kararı verilmiş, iptal edilemez",
                    kod="8d",
                )
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["MAL_KABUL"],
            kod="12a",
        )
        mal_kabul.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        siparis = self._kayit_bul(self.siparisler, siparis_no, kod="11a")
        if siparis.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{siparis_no}: sipariş zaten iptal edilmiş",
                kod="11b",
            )
        if self._aktif_mal_kabuller(siparis_no):
            raise IslemYapilamazError(
                f"{siparis_no}: siparişin iptal edilmemiş mal kabulü var, "
                f"önce mal kabulü iptal edin",
                kod="11c",
            )
        for fatura in self.faturalar.values():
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
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["SIPARIS"],
            kod="12a",
        )
        siparis.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        mal_kabul = self._kayit_bul(self.mal_kabuller, mal_kabul_no, kod="15a")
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
        self._gerekceyi_dogrula(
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
        self.karantina_kararlari.append(karantina_karari)
        self._kaydet(simdi)
        return karantina_karari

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
        for odeme in self.odemeler.values():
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
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="23a")
        if fatura.iptal_bilgisi.iptal_edildi or fatura.durum not in (
            FaturaDurumu.ONAYLANDI,
            FaturaDurumu.SERBEST,
        ):
            raise IslemYapilamazError(
                f"{fatura_no}: sadece iptal edilmemiş ONAYLANDI ya da "
                f"SERBEST fatura ödenir (şu an {fatura.durum})",
                kod="23c",
            )
        fatura_tedarikcisi = self._kayit_bul(
            self.siparisler, fatura.siparis_no, kod="26c"
        ).tedarikci_kodu
        if fatura_tedarikcisi != tedarikci_kodu:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura başka tedarikçinin ({fatura_tedarikcisi})",
                kod="23d",
            )
        kalan_borc = self.fatura_kalan_borc(fatura_no)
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
        simdi = self.saat()
        self._kayit_bul(self.tedarikciler, tedarikci_kodu, kod="23a")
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

        odeme_no = self._numara_ver(ONEKLER["odeme"])
        yeni_odeme = Odeme(
            odeme_no=odeme_no,
            tedarikci_kodu=tedarikci_kodu,
            odeme_yontemi=OdemeYontemi(odeme_yontemi),
            odeme_kalemleri=odeme_kalemleri,
            kayit_tarihi=tarih,
            odeme_notu=odeme_notu,
            olusturma_zamani=simdi,
        )
        self.odemeler[odeme_no] = yeni_odeme
        self._kaydet(simdi)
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
        return self._kayit_bul(self.odemeler, odeme_no, kod="24a")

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
        simdi = self.saat()
        if tarih is None:
            tarih = yerel_gun(simdi)
        odeme = self.odeme_bul(odeme_no)
        if odeme.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{odeme_no}: ödeme zaten iptal edilmiş",
                kod="24b",
            )
        self._gerekceyi_dogrula(
            gerekce=gerekce,
            notu=notu,
            gecerli_gerekceler=IPTAL_GEREKCELERI["ODEME"],
            kod="12a",
        )
        odeme.iptal_bilgisi.iptal_et(gerekce, notu, tarih)
        self._kaydet(simdi)

    def odeme_bekleyen_faturalari_listele(self) -> list[Fatura]:
        """Kalan borcu olan ödenebilir faturalar (ilke 10, O6).

        Sadece iptal edilmemiş ONAYLANDI ya da SERBEST faturalar girer;
        kalan borcu 0 olan (tam ödenmiş) çıkar.

        Returns:
            Fatura listesi; yoksa boş.
        """
        bekleyenler = []
        for fatura in self.faturalar.values():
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
        bugun = self.bugun()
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

    def fatura_ayrintisini_hesapla(self, fatura_no: str) -> EslestirmeSonucu:
        """Faturanın bloke ayrıntısını (Bulgu'ları) yeniden hesaplar.

        Faturada sadece neden kodları saklanır; ayrıntı her açılışta kayıtlı
        veriden hesaplanır, hiçbir şey yazılmaz (E63). Sadece eşleşmiş ve
        aktif faturada (BLOKE, ONAYLANDI, SERBEST); bekleyen faturada mal
        olmadığı için sonuç yanıltıcı olurdu (E117).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            EslestirmeSonucu; menü bulgular() ile satırları yazar.

        Raises:
            KayitBulunamadiError: Fatura yoksa (16a).
            IslemYapilamazError: Fatura eşleşmemiş, reddedilmiş ya da iptal
                edilmişse (16b).
        """
        fatura = self._kayit_bul(self.faturalar, fatura_no, kod="16a")
        if fatura.iptal_bilgisi.iptal_edildi or fatura.durum not in (
            FaturaDurumu.BLOKE,
            FaturaDurumu.ONAYLANDI,
            FaturaDurumu.SERBEST,
        ):
            raise IslemYapilamazError(
                f"{fatura_no}: ayrıntı sadece eşleşmiş ve aktif faturada "
                f"gösterilir (şu an {fatura.durum})",
                kod="16b",
            )
        return self._eslestirme_sonucu_hesapla(fatura)

    def bekleyen_faturalari_listele(self) -> list[Fatura]:
        """Malı gelmemiş, eşleşme bekleyen faturalar (ilke 10, E118).

        Returns:
            ESLESME_BEKLIYOR ve iptal edilmemiş Fatura listesi; yoksa boş.
        """
        bekleyenler = []
        for fatura in self.faturalar.values():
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
        for fatura in self.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.BLOKE
                and not fatura.iptal_bilgisi.iptal_edildi
            ):
                blokeler.append(fatura)
        return blokeler

    def _karantina_karar_toplami(self, mal_kabul_no: str, kalem_no: int) -> Decimal:
        """Bir mal kabul kalemi için verilmiş karantina kararlarının toplamı.

        Returns:
            Karar miktarlarının toplamı; karar yoksa 0.
        """
        karar_toplami = Decimal("0")
        for karar in self.karantina_kararlari:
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
        for mal_kabul in self.mal_kabuller.values():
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
