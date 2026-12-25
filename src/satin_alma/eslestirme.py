"""Üçlü eşleştirme: sipariş, mal kabul ve fatura kalemlerini karşılaştırır.

Kurallar sapma bulursa Bulgu üretir. Bu dosya sadece hesap yapar;
ekrana yazmaz, dosyaya dokunmaz.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from satin_alma.ayarlar import (
    BulguNedeni,
    EtiketliEnum,
    KapidaRedNedeni,
    KarantinaNedeni,
)
from satin_alma.modeller import (
    Fatura,
    FaturaDurumu,
    FaturaKalemi,
    NedenliMiktar,
    Siparis,
    SiparisKalemi,
    ToleransKopyasi,
)
from satin_alma.para import net_fiyat_hesapla


class SinirTuru(EtiketliEnum):
    """İzni belirleyen (en küçük) sınırın türü."""

    YUZDE = "YUZDE", "Yüzde sınırı"
    TL_TAVANI = "TL_TAVANI", "TL tavanı"
    MIKTAR_TAVANI = "MIKTAR_TAVANI", "Miktar tavanı"
    KUCUK_FARK = "KUCUK_FARK", "Küçük fark eşiği"


@dataclass
class Bulgu:
    """Bir fatura kaleminde bulunan tek bir sapmanın kaydı.

    Kural sorun bulursa bir Bulgu üretir; sorun yoksa Bulgu oluşmaz.
    Bulgu saklanmaz: fatura BLOKE olunca sadece neden_kodu faturaya
    yazılır, ayrıntı gerektiğinde yeniden hesaplanır.

    Attributes:
        kalem_no: Fatura kaleminin numarası (10, 20, 30...).
        neden_kodu: Sapmanın kodu: "MIKTAR_FAZLA", "FIYAT_YUKSEK",
            "FIYAT_DUSUK" veya "MALZEME_FARKLI".
        beklenen: Olması gereken değer. Miktar kuralında kabul edilen
            toplam miktar, fiyat kuralında sipariş net birim fiyatı,
            malzeme kuralında siparişin malzeme kodu (metin).
        gerceklesen: Faturada gelen değer. Miktar kuralında faturalanan
            toplam miktar, fiyat kuralında fatura net birim fiyatı,
            malzeme kuralında faturadaki malzeme kodu (metin).
        izin_verilen_sapma: Toleransın izin verdiği en büyük fark.
            Miktar kuralında tolerans yok, Decimal("0").
        belirleyici_sinir: İzni belirleyen sınır: "YUZDE", "TL_TAVANI"
            veya "KUCUK_FARK". Miktar kuralında None.
    """

    kalem_no: int
    neden_kodu: BulguNedeni
    beklenen: Decimal | str
    gerceklesen: Decimal | str
    izin_verilen_sapma: Decimal
    belirleyici_sinir: str | None


@dataclass
class KalemSonucu:
    """Bir fatura kaleminin eşleştirme sonucu.

    Sorunsuz kalem de sonuçta görünür; bulgular listesi boş kalır.
    Saklanmaz, gerektiğinde yeniden hesaplanır.

    Attributes:
        kalem_no: Fatura kaleminin numarası (10, 20, 30...).
        bulgular: O kalemde bulunan Bulgu'lar; boş liste = sorun yok.
    """

    kalem_no: int
    bulgular: list[Bulgu]


@dataclass
class EslestirmeSonucu:
    """Eşleştirmenin tek sonucu: faturanın kalem kalem karnesi.

    Sadece kalem sonuçlarını saklar. Durum, neden kodları ve bulgu
    listesi her çağrıda bunlardan hesaplanır, saklanmaz.

    Attributes:
        kalem_sonuclari: Her fatura kalemi için bir KalemSonucu.
    """

    kalem_sonuclari: list[KalemSonucu]

    def bulgular(self) -> list[Bulgu]:
        """Bütün kalemlerin bulgularını tek düz listede toplar.

        Returns:
            Kalem sırasıyla Bulgu listesi; sorun yoksa boş liste.
        """
        tum_bulgular = []
        for kalem_sonucu in self.kalem_sonuclari:
            tum_bulgular.extend(kalem_sonucu.bulgular)
        return tum_bulgular

    def neden_kodlari(self) -> list[BulguNedeni]:
        """Bulgulardaki neden kodlarını tekrarsız olarak verir.

        Sıra, kodların ilk görüldüğü sıradır; böylece aynı fatura
        her seferinde aynı listeyi verir. BLOKE olunca servis bu
        listeyi faturanın bloke_neden_kodlari alanına yazar.

        Returns:
            Neden kodu listesi; sorun yoksa boş liste.
        """
        kodlar = []
        for bulgu in self.bulgular():
            if bulgu.neden_kodu not in kodlar:
                kodlar.append(bulgu.neden_kodu)
        return kodlar

    def durum(self) -> FaturaDurumu:
        """Faturanın eşleştirme sonucunu verir.

        Tek kalemde bile Bulgu varsa bütün fatura bloke olur.

        Returns:
            Bulgu yoksa "ONAYLANDI", en az bir Bulgu varsa "BLOKE".
        """
        if not self.bulgular():
            return FaturaDurumu.ONAYLANDI
        return FaturaDurumu.BLOKE


class EslestirmeKurali(ABC):
    """Bütün eşleştirme kurallarının şablonu.

    Her kural kontrol_et metodunu kendi mantığıyla yazmak zorundadır.
    Bu sınıftan nesne oluşturulamaz (TypeError).
    """

    @abstractmethod
    def kontrol_et(
        self,
        siparis_kalemi: SiparisKalemi,
        fatura_kalemi: FaturaKalemi,
        kabul_toplami: Decimal,
        faturalanan_toplam: Decimal,
    ) -> list[Bulgu]:
        """Bir fatura kalemini kontrol eder.

        Args:
            siparis_kalemi: Faturalanan sipariş kalemi (SiparisKalemi).
            fatura_kalemi: Kontrol edilen fatura kalemi (FaturaKalemi).
            kabul_toplami: O sipariş kalemi için aktif mal kabullerde
                kabul edilen toplam miktar (Decimal).
            faturalanan_toplam: O sipariş kalemi için aktif faturalarda
                faturalanan toplam miktar (Decimal).

        Returns:
            Bulgu listesi; boş liste = sorun yok.
        """


class MiktarKurali(EslestirmeKurali):
    """Faturalanan miktarın kabul edilen miktarı aşıp aşmadığına bakar.

    Almadığın malın parası ödenmez: tolerans yok, tek birim fazla
    bile MIKTAR_FAZLA verir. Karar toplamlarla verilir.
    """

    def kontrol_et(
        self,
        siparis_kalemi: SiparisKalemi,
        fatura_kalemi: FaturaKalemi,
        kabul_toplami: Decimal,
        faturalanan_toplam: Decimal,
    ) -> list[Bulgu]:
        """Faturalanan toplam kabul edilen toplamı aşarsa Bulgu verir.

        siparis_kalemi kullanılmaz; imza ortak olduğu için durur.

        Returns:
            Fazla varsa tek Bulgu'lu liste, yoksa boş liste.
        """
        bulgular = []
        if faturalanan_toplam > kabul_toplami:
            bulgular.append(
                Bulgu(
                    kalem_no=fatura_kalemi.kalem_no,
                    neden_kodu=BulguNedeni.MIKTAR_FAZLA,
                    beklenen=kabul_toplami,
                    gerceklesen=faturalanan_toplam,
                    izin_verilen_sapma=Decimal("0"),
                    belirleyici_sinir=None,
                )
            )
        return bulgular


def en_kucuk_siniri_bul(
    sinirlar: dict[SinirTuru, Decimal | None],
) -> tuple[Decimal | None, SinirTuru | None]:
    """Tanımlı sınırlar arasından en küçüğünü ve adını bulur.

    Değeri None olan sınır tanımsızdır, atlanır. Eşitlikte sözlükte
    önce gelen kazanır. Fiyat kuralı ve üç kova hesabı ortak kullanır.

    Args:
        sinirlar: Sınır adı → Decimal ya da None sözlüğü,
            ör. {"YUZDE": Decimal("5"), "TL_TAVANI": Decimal("2.5")}.

    Returns:
        (en küçük değer, sınırın adı); hiç tanımlı sınır yoksa
        (None, None).
    """
    en_kucuk_anahtar: SinirTuru | None = None
    en_kucuk_deger: Decimal | None = None
    for anahtar, deger in sinirlar.items():
        if deger is None:
            continue
        if en_kucuk_deger is None or deger < en_kucuk_deger:
            en_kucuk_anahtar = anahtar
            en_kucuk_deger = deger
    return en_kucuk_deger, en_kucuk_anahtar


def gecerli_siniri_bul(
    genel: Decimal, ozel_sinirlar: list[tuple[Decimal | None, str | None]]
) -> Decimal:
    """Genel sınır ile kartlardaki özel sınırlardan geçerli olanı bulur (E44).

    Özel sınır yoksa genel; varsa en küçük özel sınır geçerlidir. Genelden
    büyük özel sınır sadece anlaşma notu varsa sayılır; notu yoksa
    yazılmamış gibi davranılır.

    Args:
        genel: Kategorinin sınırı, ör. Decimal("5").
        ozel_sinirlar: Kart başına bir (sınır, anlaşma notu) ikilisi, ör.
            [(Decimal("3"), None), (None, None)].

    Returns:
        Kalemin tolerans kopyasına yazılacak sınır.
    """
    girenler = []
    for sinir, not_ in ozel_sinirlar:
        if sinir is None:
            continue

        if (sinir > genel) and (not_ is None):
            continue
        girenler.append(sinir)
    if len(girenler) == 0:
        return genel
    else:
        return min(girenler)


class FiyatKurali(EslestirmeKurali):
    """Fatura net fiyatı ile sipariş net fiyatını karşılaştırır.

    Fatura pahalıysa FIYAT_YUKSEK, ucuzsa FIYAT_DUSUK verir. Üst ve
    alt sınır ayrı hesaplanır. Boş üst sınır otomatik onay vermez
    (izin 0); boş alt sınıra bakılmaz (E111). Sınır dahildir: tam
    sınırdaki fiyat geçer.
    """

    def kontrol_et(
        self,
        siparis_kalemi: SiparisKalemi,
        fatura_kalemi: FaturaKalemi,
        kabul_toplami: Decimal,
        faturalanan_toplam: Decimal,
    ) -> list[Bulgu]:
        """Fiyat izin verilen aralığın dışındaysa Bulgu verir.

        İzin = en büyüğü(en küçüğü(yüzde izni, TL izni), eşik izni).
        Değerler sipariş kaleminin tolerans kopyasından okunur; TL
        tavanı ve eşik fatura kalemi miktarına bölünür. Net fiyatlar
        yuvarlanmaz. kabul_toplami ve faturalanan_toplam kullanılmaz.
        Üst sınırın iki sınırı da boşsa izin 0 olur, sadece eşik
        geçerlidir; alt sınırın iki sınırı da boşsa alta bakılmaz (E111).

        Returns:
            Sapma varsa tek Bulgu'lu liste, yoksa boş liste.
        """
        siparis_net = net_fiyat_hesapla(
            siparis_kalemi.birim_fiyat,
            siparis_kalemi.iskonto_turu,
            siparis_kalemi.iskonto_degeri,
        )
        fatura_net = net_fiyat_hesapla(
            fatura_kalemi.birim_fiyat,
            fatura_kalemi.iskonto_turu,
            fatura_kalemi.iskonto_degeri,
        )
        fiyat_ust_yuzde = siparis_kalemi.tolerans.fiyat_ust_yuzde
        fiyat_ust_tl = siparis_kalemi.tolerans.fiyat_ust_tl
        fiyat_alt_yuzde = siparis_kalemi.tolerans.fiyat_alt_yuzde
        fiyat_alt_tl = siparis_kalemi.tolerans.fiyat_alt_tl
        kucuk_fark_esigi = siparis_kalemi.tolerans.kucuk_fark_esigi

        esik_izni = kucuk_fark_esigi / fatura_kalemi.miktar
        bulgular = []

        # Üst sınır: FIYAT_YUKSEK
        if fiyat_ust_yuzde is None:
            yuzde_izni = None
        else:
            yuzde_izni = fiyat_ust_yuzde / 100 * siparis_net

        tl_izni = None if fiyat_ust_tl is None else fiyat_ust_tl / fatura_kalemi.miktar

        izin, sinir = en_kucuk_siniri_bul(
            {SinirTuru.YUZDE: yuzde_izni, SinirTuru.TL_TAVANI: tl_izni}
        )
        if izin is None:
            izin = Decimal("0")

        if izin < esik_izni:
            izin = esik_izni
            sinir = SinirTuru.KUCUK_FARK

        if fatura_net > siparis_net + izin:
            bulgular.append(
                Bulgu(
                    kalem_no=fatura_kalemi.kalem_no,
                    neden_kodu=BulguNedeni.FIYAT_YUKSEK,
                    beklenen=siparis_net,
                    gerceklesen=fatura_net,
                    izin_verilen_sapma=izin,
                    belirleyici_sinir=sinir,
                )
            )

        # Alt sınır: FIYAT_DUSUK
        if fiyat_alt_yuzde is None:
            yuzde_izni = None
        else:
            yuzde_izni = fiyat_alt_yuzde / 100 * siparis_net

        tl_izni = None if fiyat_alt_tl is None else fiyat_alt_tl / fatura_kalemi.miktar

        izin, sinir = en_kucuk_siniri_bul(
            {SinirTuru.YUZDE: yuzde_izni, SinirTuru.TL_TAVANI: tl_izni}
        )

        if (izin is not None) and (izin < esik_izni):
            izin = esik_izni
            sinir = SinirTuru.KUCUK_FARK

        if (izin is not None) and (fatura_net < siparis_net - izin):
            bulgular.append(
                Bulgu(
                    kalem_no=fatura_kalemi.kalem_no,
                    neden_kodu=BulguNedeni.FIYAT_DUSUK,
                    beklenen=siparis_net,
                    gerceklesen=fatura_net,
                    izin_verilen_sapma=izin,
                    belirleyici_sinir=sinir,
                )
            )

        return bulgular


class MalzemeKurali(EslestirmeKurali):
    """Faturadaki malzeme siparişteki malzemeyle aynı mı (E29, v2b Malzeme)?

    Fiyat kontrolü yanlış ürünü kanıtlamaz: A4 yerine A3 kağıt aynı fiyata
    faturalanabilir. Faturayı giren kişi (v4'te PDF okuyan ajan) faturadaki
    malzemenin kodunu yazar; siparişinkinden farklıysa fatura BLOKE olur,
    karar serbest bırak / reddet akışıyla verilir. Faturadaki kod boşsa
    (kontrol edilmedi) ya da sipariş kalemi sürüm 5'ten önceyse (kod yok)
    kural atlanır.
    """

    def kontrol_et(
        self,
        siparis_kalemi: SiparisKalemi,
        fatura_kalemi: FaturaKalemi,
        kabul_toplami: Decimal,
        faturalanan_toplam: Decimal,
    ) -> list[Bulgu]:
        """Kodlar farklıysa Bulgu verir; toplamlar kullanılmaz.

        Returns:
            Fark varsa tek Bulgu'lu liste, yoksa boş liste.
        """
        faturadaki = fatura_kalemi.faturadaki_malzeme_kodu
        sipariste = siparis_kalemi.malzeme_kodu
        if faturadaki is None or sipariste is None or faturadaki == sipariste:
            return []
        return [
            Bulgu(
                kalem_no=fatura_kalemi.kalem_no,
                neden_kodu=BulguNedeni.MALZEME_FARKLI,
                beklenen=sipariste,
                gerceklesen=faturadaki,
                izin_verilen_sapma=Decimal("0"),
                belirleyici_sinir=None,
            )
        ]


def kurallari_uygula(
    siparis: Siparis,
    fatura: Fatura,
    kabul_toplamlari: dict[int, Decimal],
    faturalanan_toplamlar: dict[int, Decimal],
) -> EslestirmeSonucu:
    """Faturanın her kalemini bütün kurallardan geçirir.

    Her fatura kalemi, bağlı olduğu sipariş kalemiyle eşlenir ve
    sırayla MiktarKurali, FiyatKurali ve MalzemeKurali'ndan geçirilir. Toplamları
    servis hesaplayıp verir; bu fonksiyon belge aramaz.

    Args:
        siparis: Faturanın bağlı olduğu sipariş (Siparis).
        fatura: Kontrol edilen fatura (Fatura).
        kabul_toplamlari: Sipariş kalem no → kabul edilen toplam
            miktar sözlüğü, ör. {10: Decimal("100")}.
        faturalanan_toplamlar: Sipariş kalem no → faturalanan toplam
            miktar sözlüğü, ör. {10: Decimal("100")}.

    Returns:
        Her fatura kalemi için bir KalemSonucu içeren EslestirmeSonucu.
    """
    kalem_sonuclari = []
    for fatura_kalemi in fatura.fatura_kalemleri:
        bulgular = []
        for siparis_kalemi in siparis.siparis_kalemleri:
            if siparis_kalemi.kalem_no == fatura_kalemi.siparis_kalem_no:
                kabul_toplami = kabul_toplamlari[siparis_kalemi.kalem_no]
                faturalanan_toplam = faturalanan_toplamlar[siparis_kalemi.kalem_no]
                miktar_bulgulari = MiktarKurali().kontrol_et(
                    siparis_kalemi, fatura_kalemi, kabul_toplami, faturalanan_toplam
                )
                fiyat_bulgulari = FiyatKurali().kontrol_et(
                    siparis_kalemi, fatura_kalemi, kabul_toplami, faturalanan_toplam
                )
                malzeme_bulgulari = MalzemeKurali().kontrol_et(
                    siparis_kalemi, fatura_kalemi, kabul_toplami, faturalanan_toplam
                )
                bulgular.extend(miktar_bulgulari)
                bulgular.extend(fiyat_bulgulari)
                bulgular.extend(malzeme_bulgulari)
        kalem_sonucu = KalemSonucu(kalem_no=fatura_kalemi.kalem_no, bulgular=bulgular)
        kalem_sonuclari.append(kalem_sonucu)
    return EslestirmeSonucu(kalem_sonuclari=kalem_sonuclari)


@dataclass
class KovaSonucu:
    """Gelen miktarın üç kovaya ayrılmış hali.

    Belirleyici sınır saklanmaz; servis menüye ve senaryolara verir.

    Attributes:
        kabul: Depoya kabul edilen miktar.
        karantinalar: Karar bekleyen fazla, nedenine göre
            (KARAR_BEKLIYOR, IADE_BEKLIYOR). Yoksa boş liste.
        kapida_redler: Kapıda geri çevrilen fazla, nedenine göre
            (ASIRI_TESLIMAT). Yoksa boş liste.
        belirleyici_sinir: Tolerans eşiğini belirleyen sınır:
            "YUZDE", "TL_TAVANI" veya "MIKTAR_TAVANI". Fazla
            teslimat yoksa ya da tolerans tanımsızsa None.
    """

    kabul: Decimal
    karantinalar: list[NedenliMiktar]
    kapida_redler: list[NedenliMiktar]
    belirleyici_sinir: str | None


def _tolerans_izni(
    siparis_miktari: Decimal,
    tolerans: ToleransKopyasi,
    miktar_tavani: Decimal | None,
    birim: str,
    net_birim_fiyat: Decimal,
) -> tuple[Decimal, SinirTuru | None]:
    """Otomatik kabul edilen fazlanın üst sınırını (izin) bulur.

    İzin, yüzde, TL ve miktar tavanının en küçüğüdür; hepsi boşsa 0
    (E111). "adet" biriminde aşağı yuvarlanır.

    Returns:
        (izin, belirleyici sınır türü); sınır yoksa tür None.
    """
    if tolerans.fazla_teslimat_yuzde is None:
        yuzde_izni = None
    else:
        yuzde_izni = tolerans.fazla_teslimat_yuzde / 100 * siparis_miktari
    if tolerans.fazla_teslimat_tl is None:
        tl_izni = None
    else:
        tl_izni = tolerans.fazla_teslimat_tl / net_birim_fiyat
    izin, sinir = en_kucuk_siniri_bul(
        {
            SinirTuru.YUZDE: yuzde_izni,
            SinirTuru.TL_TAVANI: tl_izni,
            SinirTuru.MIKTAR_TAVANI: miktar_tavani,
        }
    )
    if izin is None:
        izin = Decimal("0")
    if birim == "adet":
        izin = izin.quantize(Decimal("1"), rounding=ROUND_DOWN)
    return izin, sinir


def _asiri_sinir(
    siparis_miktari: Decimal,
    tolerans: ToleransKopyasi,
    birim: str,
    net_birim_fiyat: Decimal,
    izin: Decimal,
) -> Decimal | None:
    """Karantinaya alınabilecek en büyük fazlayı (aşırı sınır) bulur.

    Yüzde ve TL sınırının küçüğüdür; "adet" biriminde aşağı yuvarlanır,
    izinden küçükse izin alınır (E111).

    Returns:
        Aşırı sınır; iki sınır da boşsa None (aşırı sınıra bakılmaz).
    """
    if tolerans.asiri_sinir_yuzde is None:
        yuzde_siniri = None
    else:
        yuzde_siniri = tolerans.asiri_sinir_yuzde / 100 * siparis_miktari
    if tolerans.asiri_sinir_tl is None:
        tl_siniri = None
    else:
        tl_siniri = tolerans.asiri_sinir_tl / net_birim_fiyat
    asiri_sinir, _ = en_kucuk_siniri_bul(
        {SinirTuru.YUZDE: yuzde_siniri, SinirTuru.TL_TAVANI: tl_siniri}
    )
    if asiri_sinir is not None:
        if birim == "adet":
            asiri_sinir = asiri_sinir.quantize(Decimal("1"), rounding=ROUND_DOWN)
        asiri_sinir = max(asiri_sinir, izin)
    return asiri_sinir


def kovalara_ayir(
    siparis_miktari: Decimal,
    gelen_miktar: Decimal,
    tolerans: ToleransKopyasi,
    miktar_tavani: Decimal | None,
    birim: str,
    net_birim_fiyat: Decimal,
    tir_kapida: bool,
) -> KovaSonucu:
    """Gelen miktarı kabul, karantina ve kapıda red kovalarına ayırır.

    Fazla teslimat üç basamakta ayrılır: tolerans iznine kadar kabul,
    izinden aşırı sınıra kadar karantina (KARAR_BEKLIYOR), aşırı sınırın
    üstü tır kapıdaysa kapıda red (ASIRI_TESLIMAT), tır gittiyse
    karantina (IADE_BEKLIYOR). İzin ve aşırı sınır, tanımlı sınırların
    en küçüğüdür; "adet" biriminde aşağı yuvarlanır. Miktarı 0 olan
    eleman listeye eklenmez.

    Boş sınır kuralı (E111): tolerans sınırlarının hepsi boşsa izin 0;
    aşırı sınırın iki sınırı da boşsa aşırı sınıra bakılmaz (toleransı
    aşan her şey karantinaya); aşırı sınır izinden küçükse ikisinin
    büyüğü alınır.

    Args:
        siparis_miktari: Sipariş kalemindeki miktar (Decimal).
        gelen_miktar: Kapıya gelen doğru ürün miktarı (Decimal).
        tolerans: Sipariş kaleminin tolerans kopyası (ToleransKopyasi).
        miktar_tavani: Fazla teslimat miktar tavanı (Decimal ya da None).
        birim: Kalemin birimi, küçük harf ("adet", "kg").
        net_birim_fiyat: Sipariş net birim fiyatı; TL sınırlarını
            miktara çevirmek için kullanılır (Decimal).
        tir_kapida: Tır kapıdaysa True, gittiyse False.

    Returns:
        KovaSonucu. Fazla yoksa iki liste boş, belirleyici_sinir None.
    """
    if gelen_miktar <= siparis_miktari:
        return KovaSonucu(
            kabul=gelen_miktar,
            karantinalar=[],
            kapida_redler=[],
            belirleyici_sinir=None,
        )

    # Tolerans izni: otomatik kabul edilen fazla
    izin, sinir = _tolerans_izni(
        siparis_miktari, tolerans, miktar_tavani, birim, net_birim_fiyat
    )

    # Aşırı sınır: karantinaya alınabilecek en büyük fazla
    asiri_sinir = _asiri_sinir(siparis_miktari, tolerans, birim, net_birim_fiyat, izin)

    # Üç kova
    fazla = gelen_miktar - siparis_miktari
    kabul_edilen_fazla = min(fazla, izin)
    asiri_alti = fazla if asiri_sinir is None else min(fazla, asiri_sinir)
    karar_bekleyen = asiri_alti - kabul_edilen_fazla
    asiri_fazla = fazla - asiri_alti

    karantinalar = []
    kapida_redler = []
    if karar_bekleyen > 0:
        karantinalar.append(
            NedenliMiktar(KarantinaNedeni.KARAR_BEKLIYOR, karar_bekleyen)
        )
    if asiri_fazla > 0:
        if tir_kapida:
            kapida_redler.append(
                NedenliMiktar(KapidaRedNedeni.ASIRI_TESLIMAT, asiri_fazla)
            )
        else:
            karantinalar.append(
                NedenliMiktar(KarantinaNedeni.IADE_BEKLIYOR, asiri_fazla)
            )

    return KovaSonucu(
        kabul=siparis_miktari + kabul_edilen_fazla,
        karantinalar=karantinalar,
        kapida_redler=kapida_redler,
        belirleyici_sinir=sinir,
    )
