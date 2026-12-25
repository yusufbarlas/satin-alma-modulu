"""Satın Alma Modülü'nün terminal menüsü: kullanıcıyla konuşan tek modül.

Menü hiçbir iş kuralı kontrol etmez (E62): metni para.py çevirir,
kuralları servis kontrol eder. Menü sadece soruyu sorar, hatayı yakalar ve
hata sınıfına göre davranır (hatalar tabındaki "Menü ne yapar" sütunu):
GecersizGirisError ve KayitBulunamadiError gelince alan tekrar sorulur;
IslemYapilamazError ana menüde yakalanır, mesaj gösterilip menüye dönülür.
Hata mesajları "Hata: " ile başlar (E132). Numara sorulan her ekranda boş
Enter ile vazgeçilir: Vazgecildi ana menüde yakalanır, hiçbir şey
kaydedilmez. Menü servisin iç verisine dokunmaz; okumak için genel
metotları çağırır (E100, E112).
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Literal, TypeVar, overload

from satin_alma.ayarlar import (
    IPTAL_GEREKCELERI,
    KARANTINA_KARAR_GEREKCELERI,
    KARAR_GEREKCELERI,
    ODEME_YONTEMLERI,
    TEDARIKCI_DURUM_GEREKCELERI,
    VARSAYILAN_VADE_GUN,
    VERI_DOSYASI,
    Gerekce,
    Kategori,
)
from satin_alma.eslestirme import EslestirmeSonucu
from satin_alma.hatalar import (
    DepolamaError,
    GecersizGirisError,
    KayitBulunamadiError,
    SatinAlmaError,
)
from satin_alma.modeller import (
    TEDARIKCI_DURUM_GECISLERI,
    FaturaDurumu,
    Malzeme,
    NedenliMiktar,
    OzelTolerans,
    Talep,
    Tedarikci,
)
from satin_alma.para import tutara_cevir
from satin_alma.servis import KalemGirdisi, SatinAlmaServisi
from satin_alma.tarihler import tarihe_cevir, tarihi_yaz

# Yardımcıların döndürdüğü tür, kendisine verilen sözlüğe / fonksiyona göre değişir.
K = TypeVar("K")
T = TypeVar("T")


class Vazgecildi(Exception):
    """Kullanıcı numara sorusunu boş geçti: ana menüye dönülür.

    İş hatası değil, kullanıcının kararıdır; bu yüzden SatinAlmaError
    ailesinden değil Exception'dan türer ve sadece menüde yaşar (E132).
    Fırlatan: belge_numarasi_sor, tedarikci_sec. Yakalayan: menuyu_baslat.
    """


def hata_yaz(
    hata: str | SatinAlmaError,
) -> None:
    """Hata mesajını başına "Hata: " koyarak yazar (E132).

    Başarı satırlarından ayırt edilsin diye bütün hata mesajları buradan
    geçer.

    Args:
        hata: Yakalanan hata ya da mesaj metni.
    """
    print(f"Hata: {hata}")


# ---------------------------------------------------------------------------
# Giriş yardımcıları
# ---------------------------------------------------------------------------


def bos_ise_none(metin: str) -> str | None:
    """Boş ya da sadece boşluk olan girişi None'a, diğerini olduğu gibi döndürür."""
    if not metin.strip():
        return None
    return metin


@overload
def tutar_sor(soru: str, bos_olabilir: Literal[False] = False) -> Decimal: ...


@overload
def tutar_sor(soru: str, bos_olabilir: Literal[True]) -> Decimal | None: ...


def tutar_sor(soru: str, bos_olabilir: bool = False) -> Decimal | None:
    """Kullanıcıdan tutar alır; geçerli sayı yazılana kadar tekrar sorar.

    Metni tutara_cevir çevirir (virgül kabul edilir). Çevrilemezse hata
    mesajı gösterilir ve aynı soru yeniden sorulur. Eksi ya da sıfır
    kontrolü burada yapılmaz; o servisin işidir.

    Args:
        soru: Ekrana yazılacak soru, ör. "Miktar: ".
        bos_olabilir: True ise boş Enter kabul edilir ve None döner
            (isteğe bağlı alanlar: iskonto, miktar tavanı, yanlış ürün).

    Returns:
        Girilen tutar (Decimal); bos_olabilir ise boş girişte None.
    """
    while True:
        metin = input(soru)
        if bos_olabilir and not metin.strip():
            return None
        try:
            return tutara_cevir(metin)
        except GecersizGirisError as hata:
            hata_yaz(hata)


def tam_sayi_sor(soru: str) -> int:
    """Kullanıcıdan tam sayı alır; sayı yazılana kadar tekrar sorar.

    Args:
        soru: Ekrana yazılacak soru, ör. "Kalem no: ".

    Returns:
        Girilen sayı (int).
    """
    while True:
        metin = input(soru)
        try:
            return int(metin)
        except ValueError:
            hata_yaz(f"'{metin}' geçersiz; bir sayı yazın.")


def tarih_sor(soru: str, varsayilan: date | None = None) -> date:
    """Zorunlu tarihi GG.AA.YYYY olarak sorar; geçerli olana kadar tekrar.

    varsayilan verilmişse boş Enter onu seçer ("Enter = bugün", E164);
    verilmemişse boş giriş geçersizdir ve soru tekrarlanır.

    Args:
        soru: Ekrana yazılacak soru, ör. "Fatura tarihi (GG.AA.YYYY): ".
        varsayilan: Boş Enter'ın değeri ya da None (zorunlu alan).

    Returns:
        Girilen tarih.
    """
    while True:
        metin = input(soru)
        if not metin.strip() and varsayilan is not None:
            return varsayilan
        try:
            return tarihe_cevir(metin)
        except GecersizGirisError as hata:
            hata_yaz(hata)


def bos_olabilir_tarih_sor(soru: str) -> date | None:
    """İsteğe bağlı tarihi sorar; boş Enter None döndürür (E164).

    Args:
        soru: Ekrana yazılacak soru.

    Returns:
        Girilen tarih ya da None.
    """
    while True:
        metin = input(soru)
        if not metin.strip():
            return None
        try:
            return tarihe_cevir(metin)
        except GecersizGirisError as hata:
            hata_yaz(hata)


def vade_gunu_sor(varsayilan: int = VARSAYILAN_VADE_GUN) -> int | None:
    """Vade gününü sorar (fatura, tedarikçi kartı); boş Enter varsayılanı
    seçer (E166, E173).

    Args:
        varsayilan: Soruda gösterilen gün; faturada siparişin vadesi.

    Returns:
        Girilen gün sayısı ya da None (servis varsayılanı kullanır).
    """
    while True:
        metin = input(f"Vade günü (Enter = {varsayilan}): ")
        if not metin.strip():
            return None
        try:
            return int(metin)
        except ValueError:
            hata_yaz(f"'{metin}' geçersiz; bir sayı yazın.")


def secenek_sor(secenekler: dict[K, str], soru: str) -> K:
    """Sözlüğün değerlerini numaralı listeler, seçilenin anahtarını döndürür.

    Ekranda numara 1'den başlar, listede indeks 0'dan; bu yüzden seçilen
    numaradan 1 çıkarılır. Sayı değilse ya da aralık dışındaysa tekrar
    sorulur.

    Args:
        secenekler: {kod: ekranda görünecek açıklama} sözlüğü.
        soru: Ekrana yazılacak soru, ör. "Gerekçe numarası: ".

    Returns:
        Seçilen kod, ör. "MUKERRER_GIRIS".
    """
    kodlar = list(secenekler.keys())
    sira = 1
    for kod in kodlar:
        print(f"  {sira} - {secenekler[kod]}")
        sira += 1

    while True:
        numara = tam_sayi_sor(soru)
        if 1 <= numara <= len(kodlar):
            return kodlar[numara - 1]
        hata_yaz(f"Geçersiz numara; 1 ile {len(kodlar)} arasında olmalı.")


def gerekce_sor(gerekceler: tuple[Gerekce, ...]) -> tuple[Gerekce, str | None]:
    """Gerekçeyi numarayla seçtirir, sonra isteğe bağlı not sorar.

    Ekranda her kodun Türkçe etiketi görünür (E141). "DIGER seçildiyse not
    zorunlu" kuralını servis kontrol eder (E62); burada sadece sorulur.

    Args:
        gerekceler: O işlemin izinli gerekçeleri, ör. IPTAL_GEREKCELERI["FATURA"].

    Returns:
        (gerekçe kodu, not) ikilisi; not boşsa None.
    """
    secenekler = {gerekce: gerekce.etiket for gerekce in gerekceler}
    kod = secenek_sor(secenekler, "Gerekçe numarası: ")
    notu = bos_ise_none(input("Not (boş bırakılabilir): "))
    return kod, notu


def belge_numarasi_sor(bul: Callable[[str], T], soru: str) -> T:
    """Belge numarasını kayıt bulunana kadar sorar (7a, 8a, 9a, 11a, 15a, 16a).

    Numara büyük harfe çevrilir ("ftr-0001" de bulunur). Boş Enter
    vazgeçmektir: Vazgecildi fırlatılır, ana menü yakalar (E132).

    Args:
        bul: Servisin okuma metodu, ör. servis.fatura_bul.
        soru: Ekrana yazılacak soru, ör. "Fatura numarası: ".

    Returns:
        Bulunan belge nesnesi.

    Raises:
        Vazgecildi: Numara boş bırakıldıysa.
    """
    while True:
        numara = input(soru).strip().upper()
        if not numara:
            raise Vazgecildi
        try:
            return bul(numara)
        except KayitBulunamadiError as hata:
            hata_yaz(f"{hata} (vazgeçmek için boş Enter)")


def bos_olabilir_belge_sor(bul: Callable[[str], T], soru: str) -> T | None:
    """Belge numarasını sorar; boş Enter ile "yok" denebilir (v1b).

    Talepten sipariş / teklif açarken talep bağı isteğe bağlıdır. Numara
    yazılırsa büyük harfe çevrilir ve kayıt bulunana kadar tekrar sorulur
    (18a).

    Args:
        bul: Servisin okuma metodu, ör. servis.talep_bul.
        soru: Ekrana yazılacak soru.

    Returns:
        Bulunan belge nesnesi; boş girişte None.
    """
    while True:
        numara = input(soru).strip().upper()
        if not numara:
            return None
        try:
            return bul(numara)
        except KayitBulunamadiError as hata:
            hata_yaz(hata)


def nedenli_metin(nedenli_miktarlar: list[NedenliMiktar]) -> str:
    """NedenliMiktar listesini "2 IADE_BEKLIYOR, 2 KARAR_BEKLIYOR" yapar.

    Args:
        nedenli_miktarlar: NedenliMiktar listesi.

    Returns:
        Birleşik metin; liste boşsa "yok".
    """
    parcalar = []
    for nedenli in nedenli_miktarlar:
        parcalar.append(f"{nedenli.miktar} {nedenli.neden}")
    if not parcalar:
        return "yok"
    return ", ".join(parcalar)


def bulgulari_yazdir(sonuc: EslestirmeSonucu) -> None:
    """Eşleştirme sonucunun bulgularını kalem kalem yazar (E63).

    Args:
        sonuc: EslestirmeSonucu.
    """
    bulgular = sonuc.bulgular()
    if not bulgular:
        print("Sapma yok.")
        return
    for bulgu in bulgular:
        satir = (
            f"Kalem {bulgu.kalem_no}: {bulgu.neden_kodu} · "
            f"beklenen {bulgu.beklenen} · gelen {bulgu.gerceklesen} · "
            f"izin {bulgu.izin_verilen_sapma}"
        )
        if bulgu.belirleyici_sinir is not None:
            satir += f" ({bulgu.belirleyici_sinir})"
        print(satir)


# ---------------------------------------------------------------------------
# Tedarikçi, sipariş, mal kabul, fatura
# ---------------------------------------------------------------------------


def menu_tedarikci_ekle(servis: SatinAlmaServisi) -> Tedarikci:
    """Yeni tedarikçiyi kullanıcıdan alıp kaydettirir ve döndürür.

    Sırayla ad, firma adı (boş bırakılabilir), vergi numarası ve vade günü
    (Enter = varsayılan) sorulur. Aynı ya da benzer adlı kart varsa
    listelenir ve "E" yazılmazsa vazgeçilir (Vazgecildi). Ad boşsa (1a),
    vergi numarası geçersizse (1b, 1c) ya da vade aralık dışındaysa (1e)
    bilgiler yeniden sorulur; aynı VKN başka kartta varsa (1d) alt menü
    hatayı gösterir (E173).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Eklenen Tedarikci (sipariş ekranındaki kısayol kullanır, E65).

    Raises:
        Vazgecildi: Benzer ad uyarısında kullanıcı devam etmezse.
    """
    while True:
        tedarikci_adi = input("Tedarikçi adı: ")
        firma_adi = bos_ise_none(input("Firma adı (boş bırakılabilir): "))
        vkn = input("Vergi numarası (VKN 10 hane / TCKN 11 hane): ")
        vade_gun = vade_gunu_sor()
        benzerler = servis.benzer_adli_tedarikciler(tedarikci_adi)
        if benzerler:
            print("Uyarı: benzer adlı tedarikçi var:")
            for benzer in benzerler:
                print(f"  {benzer.tedarikci_kodu} - {benzer.tedarikci_adi}")
            if input("Yine de eklensin mi? (E / H): ").strip().upper() != "E":
                raise Vazgecildi
        try:
            tedarikci = servis.tedarikci_ekle(
                tedarikci_adi=tedarikci_adi,
                vkn=vkn,
                firma_adi=firma_adi,
                vade_gun=vade_gun,
            )
            print(f"Tedarikçi eklendi: {tedarikci.tedarikci_kodu}")
            return tedarikci
        except GecersizGirisError as hata:
            hata_yaz(hata)


def tedarikci_sec(servis: SatinAlmaServisi) -> str:
    """Tedarikçileri listeler, kodu sorar; "Y" ile yeni tedarikçi ekletir (E65).

    Kod büyük harfe çevrilir. Kodun kayıtlı olup olmadığını servis kontrol
    eder (2a). Boş Enter vazgeçmektir (E132).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Seçilen ya da yeni eklenen tedarikçinin kodu.

    Raises:
        Vazgecildi: Kod boş bırakıldıysa.
    """
    for tedarikci in servis.tedarikcileri_listele():
        print(f"  {tedarikci.tedarikci_kodu} - {tedarikci.tedarikci_adi}")
    secim = (
        input("Tedarikçi kodu (yeni tedarikçi için Y, vazgeçmek için boş Enter): ")
        .strip()
        .upper()
    )
    if not secim:
        raise Vazgecildi
    if secim == "Y":
        return menu_tedarikci_ekle(servis).tedarikci_kodu
    return secim


def tedarikci_karti_yazdir(tedarikci: Tedarikci) -> None:
    """Kartın bütün alanlarını ve irtibat kişilerini ekrana yazar (E173)."""
    print(f"{tedarikci.tedarikci_kodu} · {tedarikci.tedarikci_adi}")
    print(f"  Firma adı: {tedarikci.firma_adi or '—'}")
    print(f"  Vergi no: {tedarikci.vkn or '— (eski kart, güncelleyin)'}")
    print(f"  Durum: {tedarikci.durum.etiket}")
    if tedarikci.durum_gerekcesi:
        gerekce = Gerekce(tedarikci.durum_gerekcesi).etiket
        notu = f" ({tedarikci.durum_notu})" if tedarikci.durum_notu else ""
        print(f"  Durum gerekçesi: {gerekce}{notu}")
    vade = tedarikci.vade_gun if tedarikci.vade_gun is not None else "—"
    print(f"  Vade (gün): {vade}")
    if not tedarikci.irtibat_kisileri:
        print("  İrtibat kişisi yok.")
    for kisi in tedarikci.irtibat_kisileri:
        print(
            f"  İrtibat: {kisi.ad} {kisi.soyad} · {kisi.telefon or '—'} "
            f"· {kisi.eposta or '—'}"
        )
    ozel_tolerans_yazdir(tedarikci.ozel_tolerans)


def menu_tedarikci_karti(servis: SatinAlmaServisi) -> None:
    """Kodu sorulan tedarikçinin kartını gösterir; kod yoksa tekrar sorar."""
    tedarikci = belge_numarasi_sor(servis.tedarikci_bul, "Tedarikçi kodu: ")
    tedarikci_karti_yazdir(tedarikci)


def menu_tedarikci_listesi(servis: SatinAlmaServisi) -> None:
    """Bütün tedarikçileri kod, ad, durum ve VKN ile listeler."""
    tedarikciler = servis.tedarikcileri_listele()
    if not tedarikciler:
        print("Kayıtlı tedarikçi yok.")
    for tedarikci in tedarikciler:
        print(
            f"  {tedarikci.tedarikci_kodu} · {tedarikci.tedarikci_adi} · "
            f"{tedarikci.durum.etiket} · VKN {tedarikci.vkn or '—'}"
        )


def menu_tedarikci_guncelle(servis: SatinAlmaServisi) -> None:
    """Kartın adını, firma adını, VKN'sini ve vadesini günceller (E173).

    Her soruda boş Enter o alanı değiştirmez; geçersiz VKN ya da vade
    (1b, 1c, 1e) bilgileri yeniden sordurur; başka kartın VKN'si (1d) alt
    menüde hata olarak görünür.
    """
    tedarikci = belge_numarasi_sor(servis.tedarikci_bul, "Tedarikçi kodu: ")
    tedarikci_karti_yazdir(tedarikci)
    print("Değiştirmek istemediğiniz alanı boş bırakın.")
    while True:
        tedarikci_adi = bos_ise_none(input("Yeni ad: "))
        firma_adi = bos_ise_none(input("Yeni firma adı: "))
        vkn = bos_ise_none(input("Yeni vergi numarası: "))
        mevcut_vade = tedarikci.vade_gun
        if mevcut_vade is None:
            mevcut_vade = VARSAYILAN_VADE_GUN
        vade_gun = vade_gunu_sor(mevcut_vade)
        try:
            servis.tedarikci_guncelle(
                tedarikci.tedarikci_kodu,
                tedarikci_adi=tedarikci_adi,
                firma_adi=firma_adi,
                vkn=vkn,
                vade_gun=vade_gun,
            )
            print(f"Kart güncellendi: {tedarikci.tedarikci_kodu}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


def menu_irtibat_kisisi_ekle(servis: SatinAlmaServisi) -> None:
    """Karta irtibat kişisi ekler; ad / soyad boşsa ya da e-posta hatalıysa
    (1f, 1g) bilgiler yeniden sorulur."""
    tedarikci = belge_numarasi_sor(servis.tedarikci_bul, "Tedarikçi kodu: ")
    while True:
        ad = input("Ad: ")
        soyad = input("Soyad: ")
        telefon = bos_ise_none(input("Telefon (boş bırakılabilir): "))
        eposta = bos_ise_none(input("E-posta (boş bırakılabilir): "))
        try:
            servis.irtibat_kisisi_ekle(
                tedarikci.tedarikci_kodu, ad, soyad, telefon=telefon, eposta=eposta
            )
            print(f"İrtibat kişisi eklendi: {tedarikci.tedarikci_kodu}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


def menu_tedarikci_durumu(servis: SatinAlmaServisi) -> None:
    """Kartı bloke eder, pasife alır ya da aktif yapar (E173).

    Sadece izinli hedef durumlar listelenir (TEDARIKCI_DURUM_GECISLERI);
    gerekçe hedef duruma göre sorulur. DIGER notsuzsa (29c) gerekçe yeniden
    sorulur.
    """
    tedarikci = belge_numarasi_sor(servis.tedarikci_bul, "Tedarikçi kodu: ")
    print(f"Şu anki durum: {tedarikci.durum.etiket}")
    hedefler = {
        durum: durum.etiket for durum in TEDARIKCI_DURUM_GECISLERI[tedarikci.durum]
    }
    yeni_durum = secenek_sor(hedefler, "Yeni durum numarası: ")
    while True:
        gerekce, notu = gerekce_sor(TEDARIKCI_DURUM_GEREKCELERI[yeni_durum])
        try:
            servis.tedarikci_durumu_degistir(
                tedarikci.tedarikci_kodu, yeni_durum, gerekce, notu=notu
            )
            print(f"Durum değişti: {tedarikci.tedarikci_kodu} · {yeni_durum.etiket}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


# ---------------------------------------------------------------------------
# Malzeme kartı (v2b Malzeme, E158)
# ---------------------------------------------------------------------------


def birim_donusumlerini_sor(temel_birim: str) -> dict[str, Decimal]:
    """Ek birimleri ve katsayılarını birim adı boş bırakılana kadar sorar.

    Ör. "koli" + 12 → {"koli": Decimal("12")} (1 koli = 12 temel birim).
    Kontrolü servis yapar (30e).
    """
    donusumler: dict[str, Decimal] = {}
    while True:
        birim = input("Ek birim, ör. koli (yoksa boş Enter): ")
        if not birim.strip():
            return donusumler
        donusumler[birim] = tutar_sor(f"  1 {birim.strip()} kaç {temel_birim}: ")


def menu_malzeme_ekle(servis: SatinAlmaServisi) -> Malzeme:
    """Yeni malzeme kartını kullanıcıdan alıp kaydettirir ve döndürür.

    Sırayla ad, temel birim, kategori (numarayla), miktar tavanı (boş
    bırakılabilir) ve ek birimler sorulur. Benzer adlı kart varsa
    listelenir ve "E" yazılmazsa vazgeçilir (Vazgecildi). Giriş hatasında
    (30a-30e) bilgiler yeniden sorulur.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Eklenen Malzeme (kalem girişindeki "Y" kısayolu kullanır, E65).

    Raises:
        Vazgecildi: Benzer ad uyarısında kullanıcı devam etmezse.
    """
    while True:
        malzeme_adi = input("Malzeme adı: ")
        temel_birim = input("Temel birim, ör. adet / kg / metre: ")
        kategori = secenek_sor(
            {kategori: kategori.etiket for kategori in Kategori},
            "Kategori numarası: ",
        )
        miktar_tavani = tutar_sor(
            "Miktar tavanı, fazla teslimatta (yoksa boş): ", bos_olabilir=True
        )
        donusumler = birim_donusumlerini_sor(temel_birim.strip().lower())
        benzerler = servis.benzer_adli_malzemeler(malzeme_adi)
        if benzerler:
            print("Uyarı: benzer adlı malzeme var:")
            for benzer in benzerler:
                print(f"  {benzer.malzeme_kodu} - {benzer.malzeme_adi}")
            if input("Yine de eklensin mi? (E / H): ").strip().upper() != "E":
                raise Vazgecildi
        try:
            malzeme = servis.malzeme_ekle(
                malzeme_adi,
                temel_birim,
                kategori,
                miktar_tavani=miktar_tavani,
                birim_donusumleri=donusumler,
            )
            print(f"Malzeme eklendi: {malzeme.malzeme_kodu}")
            return malzeme
        except GecersizGirisError as hata:
            hata_yaz(hata)


TOLERANS_SORULARI = (
    ("fiyat_ust_yuzde", "Fiyat üst sınırı, yüzde"),
    ("fiyat_ust_tl", "Fiyat üst sınırı, kalem toplamında TL"),
    ("fiyat_alt_yuzde", "Fiyat alt sınırı, yüzde"),
    ("fiyat_alt_tl", "Fiyat alt sınırı, kalem toplamında TL"),
    ("fazla_teslimat_yuzde", "Fazla teslimat, yüzde"),
    ("fazla_teslimat_tl", "Fazla teslimat, TL"),
    ("asiri_sinir_yuzde", "Aşırı teslimat sınırı, yüzde"),
    ("asiri_sinir_tl", "Aşırı teslimat sınırı, TL"),
)


def ozel_tolerans_sor() -> OzelTolerans:
    """Karta özel sekiz sınırı ve anlaşma notunu sorar; hepsi boş geçilebilir.

    Boş = bu alanda özel kural yok, 0 = hiç fark kabul edilmez. Eski özel
    tolerans tamamen bununla değişir; hepsi boşsa özel kural kalkar.
    """
    print("Boş Enter = özel kural yok; 0 = hiç fark kabul etme.")
    sinirlar = {
        alan: tutar_sor(f"  {aciklama}: ", bos_olabilir=True)
        for alan, aciklama in TOLERANS_SORULARI
    }
    print("Genel kuraldan gevşek sınır sadece anlaşma notu varsa geçerli olur.")
    anlasma_notu = bos_ise_none(input("  Anlaşma notu (yoksa boş): "))
    return OzelTolerans(**sinirlar, anlasma_notu=anlasma_notu)


def ozel_tolerans_yazdir(ozel_tolerans: OzelTolerans) -> None:
    """Kartın dolu özel sınırlarını ve anlaşma notunu yazar."""
    if ozel_tolerans == OzelTolerans():
        print("  Özel tolerans yok (genel kural).")
        return
    for alan, aciklama in TOLERANS_SORULARI:
        deger = getattr(ozel_tolerans, alan)
        if deger is not None:
            print(f"  {aciklama}: {deger}")
    print(f"  Anlaşma notu: {ozel_tolerans.anlasma_notu or '—'}")


def menu_tedarikci_toleransi(servis: SatinAlmaServisi) -> None:
    """Tedarikçi kartındaki özel toleransı gösterir ve yeniden girdirir (1h)."""
    tedarikci = belge_numarasi_sor(servis.tedarikci_bul, "Tedarikçi kodu: ")
    ozel_tolerans_yazdir(tedarikci.ozel_tolerans)
    while True:
        try:
            servis.tedarikci_guncelle(
                tedarikci.tedarikci_kodu, ozel_tolerans=ozel_tolerans_sor()
            )
            print(f"Tolerans güncellendi: {tedarikci.tedarikci_kodu}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


def menu_malzeme_toleransi(servis: SatinAlmaServisi) -> None:
    """Malzeme kartındaki özel toleransı gösterir ve yeniden girdirir (30f)."""
    malzeme = belge_numarasi_sor(servis.malzeme_bul, "Malzeme kodu: ")
    ozel_tolerans_yazdir(malzeme.ozel_tolerans)
    while True:
        try:
            servis.malzeme_guncelle(
                malzeme.malzeme_kodu, ozel_tolerans=ozel_tolerans_sor()
            )
            print(f"Tolerans güncellendi: {malzeme.malzeme_kodu}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


def malzeme_karti_yazdir(malzeme: Malzeme) -> None:
    """Kartın bütün alanlarını ekrana yazar."""
    print(f"{malzeme.malzeme_kodu} · {malzeme.malzeme_adi}")
    print(f"  Temel birim: {malzeme.temel_birim}")
    print(f"  Kategori: {malzeme.kategori.etiket}")
    tavan = malzeme.miktar_tavani if malzeme.miktar_tavani is not None else "—"
    print(f"  Miktar tavanı: {tavan}")
    if not malzeme.birim_donusumleri:
        print("  Ek birim yok.")
    for birim, katsayi in malzeme.birim_donusumleri.items():
        print(f"  1 {birim} = {katsayi} {malzeme.temel_birim}")
    ozel_tolerans_yazdir(malzeme.ozel_tolerans)


def menu_malzeme_karti(servis: SatinAlmaServisi) -> None:
    """Kodu sorulan malzemenin kartını gösterir; kod yoksa tekrar sorar."""
    malzeme = belge_numarasi_sor(servis.malzeme_bul, "Malzeme kodu: ")
    malzeme_karti_yazdir(malzeme)


def menu_malzeme_listesi(servis: SatinAlmaServisi) -> None:
    """Bütün malzemeleri kod, ad, temel birim ve kategoriyle listeler."""
    malzemeler = servis.malzemeleri_listele()
    if not malzemeler:
        print("Kayıtlı malzeme yok.")
    for malzeme in malzemeler:
        print(
            f"  {malzeme.malzeme_kodu} · {malzeme.malzeme_adi} · "
            f"{malzeme.temel_birim} · {malzeme.kategori.etiket}"
        )


def menu_malzeme_guncelle(servis: SatinAlmaServisi) -> None:
    """Kartın adını, kategorisini, temel birimini, tavanını ve ek birimlerini
    günceller.

    Her soruda boş Enter o alanı değiştirmez; ek birimler "E" denirse
    baştan girilir. Geçersiz girişte (30a-30e) bilgiler yeniden sorulur;
    kullanılmış malzemenin birimi (31b) alt menüde hata olarak görünür.
    """
    malzeme = belge_numarasi_sor(servis.malzeme_bul, "Malzeme kodu: ")
    malzeme_karti_yazdir(malzeme)
    print("Değiştirmek istemediğiniz alanı boş bırakın.")
    while True:
        malzeme_adi = bos_ise_none(input("Yeni ad: "))
        temel_birim = bos_ise_none(input("Yeni temel birim: "))
        kategori = None
        if input("Kategori değişsin mi? (E / H): ").strip().upper() == "E":
            kategori = secenek_sor(
                {kategori: kategori.etiket for kategori in Kategori},
                "Kategori numarası: ",
            )
        miktar_tavani = tutar_sor("Yeni miktar tavanı: ", bos_olabilir=True)
        donusumler = None
        if input("Ek birimler yeniden girilsin mi? (E / H): ").strip().upper() == ("E"):
            donusumler = birim_donusumlerini_sor(
                (temel_birim or malzeme.temel_birim).strip().lower()
            )
        try:
            servis.malzeme_guncelle(
                malzeme.malzeme_kodu,
                malzeme_adi=malzeme_adi,
                kategori=kategori,
                temel_birim=temel_birim,
                miktar_tavani=miktar_tavani,
                birim_donusumleri=donusumler,
            )
            print(f"Kart güncellendi: {malzeme.malzeme_kodu}")
            return
        except GecersizGirisError as hata:
            hata_yaz(hata)


def malzeme_sec(servis: SatinAlmaServisi) -> Malzeme | None:
    """Kalem girişinde malzeme kodunu sorar; "Y" ile yeni kart açtırır (E65).

    Kod yazıldığı an kontrol edilir; kayıtlı değilse aynı soru tekrar
    sorulur (bütün kalemler bittikten sonra hata çıkmaz). Bulunan
    malzemenin adı ve birimi ekrana yazılır. Yeni kart açmaktan
    vazgeçilirse (Vazgecildi) aynı soruya dönülür; daha önce girilen
    kalemler kaybolmaz. Boş Enter kalem girişini bitirir.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Seçilen ya da yeni açılan Malzeme; boş Enter'de None.
    """
    while True:
        secim = (
            input("Malzeme kodu (yeni malzeme için Y, bitirmek için boş Enter): ")
            .strip()
            .upper()
        )
        if not secim:
            return None
        if secim == "Y":
            try:
                return menu_malzeme_ekle(servis)
            except Vazgecildi:
                print("Yeni malzeme eklenmedi.")
                continue
        try:
            malzeme = servis.malzeme_bul(secim)
        except KayitBulunamadiError as hata:
            hata_yaz(hata)
            continue
        print(f"  {malzeme.malzeme_adi} ({malzeme.temel_birim})")
        return malzeme


def kalem_birimi_sor(malzeme: Malzeme) -> str | None:
    """Kalemin birimini sorar; Enter temel birim (None döner, servis seçer).

    Sadece kartın temel birimi ya da ek birimleri kabul edilir; başka bir
    birim yazılırsa aynı soru tekrar sorulur (2k servise gitmeden).
    """
    izinli = [malzeme.temel_birim, *malzeme.birim_donusumleri]
    while True:
        birim = bos_ise_none(
            input(f"  Birim ({' / '.join(izinli)}; Enter = {malzeme.temel_birim}): ")
        )
        if birim is None:
            return None
        if birim.strip().lower() in izinli:
            return birim
        hata_yaz(f"Birim {', '.join(izinli)} olabilir: {birim}")


def siparis_kalemlerini_sor(servis: SatinAlmaServisi) -> list[KalemGirdisi]:
    """Talepsiz kalemleri malzeme kodu boş bırakılana kadar sorar.

    Ad, kategori ve miktar tavanı sorulmaz: servis malzeme kartından
    kopyalar (E48, E158). Birim boş bırakılırsa temel birim; iskonto
    isteğe bağlıdır. Boş bırakılan alan sözlüğe konmaz. Sipariş ve teklif
    ortak kullanır.

    Args:
        servis: Açık SatinAlmaServisi nesnesi (malzeme kodu kontrolü).

    Returns:
        Kalem sözlüklerinin listesi (siparis_ac / teklif_kaydet biçimi).
    """
    kalemler: list[KalemGirdisi] = []
    while True:
        malzeme = malzeme_sec(servis)
        if malzeme is None:
            return kalemler
        kalem: KalemGirdisi = {"malzeme_kodu": malzeme.malzeme_kodu}
        birim = kalem_birimi_sor(malzeme)
        if birim is not None:
            kalem["birim"] = birim
        kalem["miktar"] = tutar_sor("  Miktar: ")
        kalem["birim_fiyat"] = tutar_sor("  Birim fiyat: ")
        iskonto_turu = input("  İskonto türü (ORAN / TUTAR, yoksa boş): ")
        if iskonto_turu.strip():
            kalem["iskonto_turu"] = iskonto_turu.strip().upper()
            kalem["iskonto_degeri"] = tutar_sor("  İskonto değeri: ")
        kalemler.append(kalem)


def talepten_kalemleri_sor(talep: Talep) -> list[KalemGirdisi]:
    """Talebin satırlarını gösterip her biri için miktar ve fiyat sorar (v1b).

    Malzeme adı, birim ve kategori sorulmaz: servis talepten kopyalar (B6).
    Miktarı 0 girilen satır alınmaz. Sipariş ve teklif ekranı kullanır.

    Args:
        talep: Bağlanacak Talep.

    Returns:
        Bağlı kalem sözlüklerinin listesi (talep_no, talep_kalem_no,
        miktar, birim_fiyat; isteğe bağlı iskonto).
    """
    kalemler: list[KalemGirdisi] = []
    for talep_kalemi in talep.talep_kalemleri:
        tahmin = ""
        if talep_kalemi.tahmini_birim_fiyat is not None:
            tahmin = f", tahmini {talep_kalemi.tahmini_birim_fiyat}"
        print(
            f"Talep kalemi {talep_kalemi.kalem_no} · "
            f"{talep_kalemi.malzeme_adi} ({talep_kalemi.miktar} "
            f"{talep_kalemi.birim}{tahmin})"
        )
        miktar = tutar_sor("  Miktar (almamak için 0): ")
        if miktar == 0:
            continue
        kalem = {
            "talep_no": talep.talep_no,
            "talep_kalem_no": talep_kalemi.kalem_no,
            "miktar": miktar,
            "birim_fiyat": tutar_sor("  Birim fiyat: "),
        }
        iskonto_turu = input("  İskonto türü (ORAN / TUTAR, yoksa boş): ")
        if iskonto_turu.strip():
            kalem["iskonto_turu"] = iskonto_turu.strip().upper()
            kalem["iskonto_degeri"] = tutar_sor("  İskonto değeri: ")
        kalemler.append(kalem)
    return kalemler


def kalemleri_sor(servis: SatinAlmaServisi) -> list[KalemGirdisi]:
    """Önce isteğe bağlı talep bağını, sonra talepsiz ek kalemleri sorar (v1b).

    Talep numarası boş bırakılırsa bütün kalemler talepsizdir (v1a gibi).
    Talep yazılırsa onun satırları sorulur; ardından talepte olmayan ek
    kalem eklenebilir.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Kalem sözlüklerinin listesi.
    """
    talep = bos_olabilir_belge_sor(
        servis.talep_bul, "Talep numarası (talepsiz için boş Enter): "
    )
    kalemler: list[KalemGirdisi] = []
    if talep is not None:
        kalemler = talepten_kalemleri_sor(talep)
        print("Talepte olmayan ek kalem varsa girin.")
    kalemler += siparis_kalemlerini_sor(servis)
    return kalemler


def menu_siparis_ac(servis: SatinAlmaServisi) -> None:
    """Tedarikçi ve kalemleri alıp yeni sipariş açtırır.

    Kalemler bir talebe bağlanabilir (v1b, E120): talep numarası verilirse
    onun satırları sorulur. Tedarikçi bulunamazsa (2a) sadece tedarikçi,
    kalem ya da bağ giriş hatasında (2b-2g, 13a, 20f, 20h, 20i) sadece
    kalemler yeniden sorulur. Talep onaysızsa, kalemi başka siparişteyse ya
    da miktar talebi aşıyorsa (20d, 20c, 20g) ana menü yakalar. Kalem no,
    tolerans ve tarih servisten gelir.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    tedarikci_kodu = tedarikci_sec(servis)
    kalemler = kalemleri_sor(servis)
    while True:
        try:
            siparis = servis.siparis_ac(tedarikci_kodu, kalemler)
            print(
                f"Sipariş açıldı: {siparis.siparis_no} · {siparis.durum} "
                f"· toplam {siparis.genel_toplam()}"
            )
            return
        except KayitBulunamadiError as hata:
            hata_yaz(hata)
            tedarikci_kodu = tedarikci_sec(servis)
        except GecersizGirisError as hata:
            hata_yaz(hata)
            print("Kalemleri yeniden girin.")
            kalemler = kalemleri_sor(servis)


def menu_tekliften_siparis_ac(servis: SatinAlmaServisi) -> None:
    """Teklif numarasını alıp tekliften sipariş açtırır (v1b, E122).

    Kalemler, tedarikçi ve fiyatlar tekliften gelir; hiçbir şey sorulmaz.
    Teklif açık değilse ya da siparişe dönüşmüşse (20b), talep kalemi başka
    siparişteyse (20c) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    teklif = belge_numarasi_sor(servis.teklif_bul, "Teklif numarası: ")
    siparis = servis.tekliften_siparis_ac(teklif.teklif_no)
    print(
        f"Sipariş açıldı: {siparis.siparis_no} · {siparis.durum} "
        f"· toplam {siparis.genel_toplam()} · teklif {teklif.teklif_no}"
    )


def menu_siparis_onayla(servis: SatinAlmaServisi) -> None:
    """Sipariş numarasını alıp siparişi onaylatır.

    Numara bulunamazsa tekrar sorulur (3a). Sipariş iptal edilmiş ya da
    zaten onaylıysa (3b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    siparis = belge_numarasi_sor(servis.siparis_bul, "Sipariş numarası: ")
    servis.siparis_onayla(siparis.siparis_no)
    print(f"Sipariş onaylandı: {siparis.siparis_no}")


def menu_mal_kabul(servis: SatinAlmaServisi) -> None:
    """Siparişin satırlarını gösterip gelen miktarları alır, mal kabul kaydettirir.

    Önce irsaliye tarihi (Enter = bugün) ve numarası sorulur (E156).
    Satırlar siparişten sırayla gelir (kalem no sistemden, E3). Miktar ya
    da tarih hatasında (4f, 4g, 4h, 4j, 4k) tarih ve satırlar yeniden
    sorulur. Sonuçta her satırın
    kabul / karantina / kapıda red miktarı ve belirleyici sınır (E75), bekleyen
    fatura eşleştiyse numarası (R2) gösterilir. Sipariş onaylı değilse, iptal
    edilmişse ya da aktif mal kabulü varsa (4b, 4c) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    siparis = belge_numarasi_sor(servis.siparis_bul, "Sipariş numarası: ")
    tir_cevabi = input("Tır hâlâ kapıda mı? (E / H, boş = E): ").strip().upper()
    tir_kapida = tir_cevabi != "H"

    while True:
        belge_tarihi = tarih_sor(
            "İrsaliye tarihi (GG.AA.YYYY, Enter = bugün): ",
            varsayilan=servis.bugun(),
        )
        irsaliye_no = bos_ise_none(input("İrsaliye no (boş bırakılabilir): "))
        kalemler: list[KalemGirdisi] = []
        for siparis_kalemi in siparis.siparis_kalemleri:
            print(
                f"Kalem {siparis_kalemi.kalem_no} · {siparis_kalemi.malzeme_adi} "
                f"(sipariş {siparis_kalemi.miktar} {siparis_kalemi.birim})"
            )
            kalem = {
                "siparis_kalem_no": siparis_kalemi.kalem_no,
                "gelen_miktar": tutar_sor("  Gelen miktar: "),
            }
            yanlis_urun = tutar_sor(
                "  Yanlış ürün miktarı (yoksa boş): ", bos_olabilir=True
            )
            if yanlis_urun is not None:
                kalem["yanlis_urun_miktari"] = yanlis_urun
            kalemler.append(kalem)
        try:
            sonuc = servis.mal_kabul_kaydet(
                siparis.siparis_no,
                kalemler,
                tir_kapida=tir_kapida,
                belge_tarihi=belge_tarihi,
                irsaliye_no=irsaliye_no,
            )
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)

    print(f"Mal kabul kaydedildi: {sonuc.mal_kabul.mal_kabul_no}")
    for mal_kabul_kalemi in sonuc.mal_kabul.mal_kabul_kalemleri:
        satir = (
            f"Kalem {mal_kabul_kalemi.siparis_kalem_no}: kabul "
            f"{mal_kabul_kalemi.kabul_edilen_miktar} · karantina "
            f"{nedenli_metin(mal_kabul_kalemi.karantinalar)} · kapıda red "
            f"{nedenli_metin(mal_kabul_kalemi.kapida_redler)}"
        )
        kova = sonuc.kova_sonuclari[mal_kabul_kalemi.siparis_kalem_no]
        if kova.belirleyici_sinir is not None:
            satir += f" · sınır: {kova.belirleyici_sinir}"
        print(satir)
    for fatura_no in sonuc.eslesen_faturalar:
        fatura = servis.fatura_bul(fatura_no)
        print(f"Bekleyen fatura eşleşti: {fatura_no} · {fatura.durum}")


def faturadaki_malzeme_sor(servis: SatinAlmaServisi) -> str | None:
    """Faturada yazan malzemenin kodunu sorar; kayıtlı değilse hemen tekrar sorar.

    Boş Enter = kontrol etme (None); eşleştirme MalzemeKurali'nı atlar.
    Kod yazıldığı an kontrol edilir; 5o bütün fatura girildikten sonra
    çıkmaz (açık soru 60 madde 5'teki sorunun kalıbı).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Büyük harfli malzeme kodu ya da None.
    """
    while True:
        kod = bos_ise_none(input("  Faturadaki malzeme kodu (Enter = kontrol etme): "))
        if kod is None:
            return None
        try:
            return servis.malzeme_bul(kod.strip().upper()).malzeme_kodu
        except KayitBulunamadiError as hata:
            hata_yaz(hata)


def menu_fatura(servis: SatinAlmaServisi) -> None:
    """Sipariş satırlarını gösterir, fatura miktar ve fiyatlarını alıp kaydettirir.

    Satırlar siparişten sırayla gelir (E3); miktarı 0 girilen satırın fiyatı
    sorulmaz ve satır oluşmaz (E10). Fatura tarihi zorunludur, varsayılanı
    yoktur; vade günü boşsa siparişin vadesi; faturadaki vergi numarası
    isteğe bağlı, kartla karşılaştırılır (E156, E166, E173). Giriş
    hatasında (1b, 1c, 5d, 5g, 5h, 5j, 5k, 5l, 13a) fatura no, vergi
    numarası, tarih ve satırlar yeniden sorulur. Mal kabul varsa servis
    faturayı hemen eşleştirir; sonuçta durum, toplam, vade ve varsa bloke
    nedenleri gösterilir. Sipariş onaylı değilse, iptal edilmişse, aktif
    faturası varsa, mükerrerse ya da vergi numarası kartla uyuşmuyorsa
    (5b, 5c, 5n, 14a) alt menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    siparis = belge_numarasi_sor(servis.siparis_bul, "Sipariş numarası: ")

    while True:
        tedarikci_fatura_no = input("Tedarikçinin fatura numarası: ")
        tedarikci_vkn = bos_ise_none(
            input("Faturadaki vergi numarası (boş bırakılabilir): ")
        )
        belge_tarihi = tarih_sor("Fatura tarihi (GG.AA.YYYY): ")
        vade_gun = vade_gunu_sor(servis.fatura_vadesi(siparis.siparis_no))
        kalemler: list[KalemGirdisi] = []
        for siparis_kalemi in siparis.siparis_kalemleri:
            print(
                f"Kalem {siparis_kalemi.kalem_no} · "
                f"{siparis_kalemi.malzeme_kodu or '—'} "
                f"{siparis_kalemi.malzeme_adi} (sipariş "
                f"{siparis_kalemi.miktar} {siparis_kalemi.birim} × "
                f"{siparis_kalemi.birim_fiyat})"
            )
            miktar = tutar_sor("  Faturadaki miktar: ")
            if miktar == 0:
                continue
            kalem = {
                "siparis_kalem_no": siparis_kalemi.kalem_no,
                "miktar": miktar,
                "birim_fiyat": tutar_sor("  Faturadaki birim fiyat: "),
            }
            faturadaki_malzeme = faturadaki_malzeme_sor(servis)
            if faturadaki_malzeme is not None:
                kalem["faturadaki_malzeme_kodu"] = faturadaki_malzeme
            iskonto_turu = input("  İskonto türü (ORAN / TUTAR, yoksa boş): ")
            if iskonto_turu.strip():
                kalem["iskonto_turu"] = iskonto_turu.strip().upper()
                kalem["iskonto_degeri"] = tutar_sor("  İskonto değeri: ")
            kalemler.append(kalem)
        try:
            fatura = servis.fatura_kaydet(
                siparis.siparis_no,
                tedarikci_fatura_no,
                kalemler,
                belge_tarihi=belge_tarihi,
                vade_gun=vade_gun,
                tedarikci_vkn=tedarikci_vkn,
            )
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)

    print(
        f"Fatura kaydedildi: {fatura.fatura_no} · {fatura.durum} "
        f"· toplam {fatura.genel_toplam()} · vade {tarihi_yaz(fatura.vade_tarihi())}"
    )
    if fatura.bloke_neden_kodlari:
        print(f"Bloke nedeni: {', '.join(fatura.bloke_neden_kodlari)}")
    if fatura.durum == FaturaDurumu.ESLESME_BEKLIYOR:
        print("Mal kabul bekleniyor; mal gelince eşleştirilecek.")


# ---------------------------------------------------------------------------
# Talep ve teklif (v1b)
# ---------------------------------------------------------------------------


def talep_kalemlerini_sor(servis: SatinAlmaServisi) -> list[KalemGirdisi]:
    """Talep kalemlerini malzeme kodu boş bırakılana kadar sorar.

    Malzeme kodu zorunlu; ad ve kategori karttan gelir (E158). Birim boşsa
    temel birim. Tahmini birim fiyat ve istenen teslim tarihi isteğe
    bağlıdır (E121, E167).

    Args:
        servis: Açık SatinAlmaServisi nesnesi (malzeme kodu kontrolü).

    Returns:
        Kalem sözlüklerinin listesi (talep_ac'ın beklediği biçim).
    """
    kalemler: list[KalemGirdisi] = []
    while True:
        malzeme = malzeme_sec(servis)
        if malzeme is None:
            return kalemler
        kalem: KalemGirdisi = {"malzeme_kodu": malzeme.malzeme_kodu}
        birim = kalem_birimi_sor(malzeme)
        if birim is not None:
            kalem["birim"] = birim
        kalem["miktar"] = tutar_sor("  Miktar: ")
        tahmini = tutar_sor("  Tahmini birim fiyat (yoksa boş): ", bos_olabilir=True)
        if tahmini is not None:
            kalem["tahmini_birim_fiyat"] = tahmini
        istenen = bos_olabilir_tarih_sor(
            "  İstenen teslim tarihi (GG.AA.YYYY, yoksa boş): "
        )
        if istenen is not None:
            kalem["istenen_teslim_tarihi"] = istenen
        kalemler.append(kalem)


def menu_talep_ac(servis: SatinAlmaServisi) -> None:
    """Talep edeni ve kalemleri alıp satın alma talebi açtırır (E121).

    Giriş hatasında (17a, 17b, 2b-2g) talep eden ve kalemler yeniden
    sorulur.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    while True:
        talep_eden = input("Talep eden (kişi ya da birim): ")
        kalemler = talep_kalemlerini_sor(servis)
        try:
            talep = servis.talep_ac(talep_eden, kalemler)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(
        f"Talep açıldı: {talep.talep_no} · {talep.durum} · "
        f"{len(talep.talep_kalemleri)} kalem"
    )


def menu_talep_onayla(servis: SatinAlmaServisi) -> None:
    """Talep numarasını alıp talebi onaylatır (gerekçe sorulmaz, T2).

    Talep TASLAK değilse ya da iptal edilmişse (18b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    talep = belge_numarasi_sor(servis.talep_bul, "Talep numarası: ")
    servis.talep_onayla(talep.talep_no)
    print(f"Talep onaylandı: {talep.talep_no}")


def menu_talep_reddet(servis: SatinAlmaServisi) -> None:
    """Talebi gerekçeyle reddettirir.

    Gerekçe hatasında (7c) gerekçe yeniden sorulur. Talep TASLAK değilse
    ya da iptal edilmişse (18b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    talep = belge_numarasi_sor(servis.talep_bul, "Talep numarası: ")
    while True:
        gerekce, notu = gerekce_sor(KARAR_GEREKCELERI["TALEP_RED"])
        try:
            servis.talep_reddet(talep.talep_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Talep reddedildi: {talep.talep_no}")


def teklif_tarihlerini_sor() -> tuple[date | None, date | None]:
    """Teklifin isteğe bağlı iki tarihini sorar (E156, E167).

    Returns:
        (teklif tarihi, geçerlilik tarihi); boş geçilen None.
    """
    belge_tarihi = bos_olabilir_tarih_sor(
        "Teklif tarihi (GG.AA.YYYY, boş bırakılabilir): "
    )
    gecerlilik_tarihi = bos_olabilir_tarih_sor(
        "Geçerlilik tarihi (GG.AA.YYYY, boş bırakılabilir): "
    )
    return belge_tarihi, gecerlilik_tarihi


def menu_teklif_kaydet(servis: SatinAlmaServisi) -> None:
    """Tedarikçinin teklifini alıp kaydettirir (E122).

    Kalemler bir talebe bağlanabilir; talep numarası verilirse onun
    satırları sorulur. Tedarikçi ya da bağlı talep bulunamazsa (19a)
    tedarikçi ve kalemler, tarih hatasında (19g, 19h) iki tarih, giriş
    hatasında (2b-2g, 13a, 19d, 19e, 19f) kalemler yeniden sorulur. Talep
    onaysızsa ya da kalem talepte yoksa (19b, 19c) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    tedarikci_kodu = tedarikci_sec(servis)
    tedarikci_teklif_no = bos_ise_none(
        input("Tedarikçinin teklif numarası (boş bırakılabilir): ")
    )
    belge_tarihi, gecerlilik_tarihi = teklif_tarihlerini_sor()
    kalemler = kalemleri_sor(servis)
    while True:
        try:
            teklif = servis.teklif_kaydet(
                tedarikci_kodu,
                kalemler,
                tedarikci_teklif_no=tedarikci_teklif_no,
                belge_tarihi=belge_tarihi,
                gecerlilik_tarihi=gecerlilik_tarihi,
            )
            break
        except KayitBulunamadiError as hata:
            hata_yaz(hata)
            tedarikci_kodu = tedarikci_sec(servis)
            kalemler = kalemleri_sor(servis)
        except GecersizGirisError as hata:
            hata_yaz(hata)
            if hata.kod in ("19g", "19h"):
                belge_tarihi, gecerlilik_tarihi = teklif_tarihlerini_sor()
                continue
            print("Kalemleri yeniden girin.")
            kalemler = kalemleri_sor(servis)
    print(
        f"Teklif kaydedildi: {teklif.teklif_no} · {teklif.durum} "
        f"· toplam {teklif.genel_toplam()}"
    )


def menu_teklif_reddet(servis: SatinAlmaServisi) -> None:
    """Teklifi gerekçeyle reddettirir.

    Gerekçe hatasında (7c) gerekçe yeniden sorulur. Teklif açık değilse ya
    da siparişe dönüşmüşse (21b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    teklif = belge_numarasi_sor(servis.teklif_bul, "Teklif numarası: ")
    while True:
        gerekce, notu = gerekce_sor(KARAR_GEREKCELERI["TEKLIF_RED"])
        try:
            servis.teklif_reddet(teklif.teklif_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Teklif reddedildi: {teklif.teklif_no}")


# ---------------------------------------------------------------------------
# Ödeme (v1b)
# ---------------------------------------------------------------------------


def odeme_bekleyenleri_yazdir(
    servis: SatinAlmaServisi, tedarikci_kodu: str | None = None
) -> int:
    """Ödeme bekleyen faturaları kalan borçlarıyla yazar (O6).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
        tedarikci_kodu: Verilirse sadece o tedarikçinin faturaları.

    Returns:
        Yazılan fatura sayısı.
    """
    sayi = 0
    for fatura in servis.odeme_bekleyen_faturalari_listele():
        siparis = servis.siparis_bul(fatura.siparis_no)
        if tedarikci_kodu is not None and siparis.tedarikci_kodu != tedarikci_kodu:
            continue
        print(
            f"  {fatura.fatura_no} · {siparis.tedarikci_kodu} · toplam "
            f"{fatura.genel_toplam()} · kalan "
            f"{servis.fatura_kalan_borc(fatura.fatura_no)}"
        )
        sayi += 1
    return sayi


def odeme_kalemlerini_sor(servis: SatinAlmaServisi) -> list[KalemGirdisi]:
    """Ödenecek faturaları fatura numarası boş bırakılana kadar sorar.

    Numara büyük harfe çevrilir ve yazıldığı an kontrol edilir: kayıtlı
    değilse hata gösterilip aynı soru yeniden sorulur, tutar sorulmaz
    (E132). Faturanın ödenebilir olup olmadığını ve tedarikçisini servis
    kontrol eder (23c, 23d).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.

    Returns:
        Kalem sözlüklerinin listesi (fatura_no, tutar).
    """
    kalemler: list[KalemGirdisi] = []
    while True:
        fatura_no = input("Fatura numarası (bitirmek için boş Enter): ").strip().upper()
        if not fatura_no:
            return kalemler
        try:
            servis.fatura_bul(fatura_no)
        except KayitBulunamadiError as hata:
            hata_yaz(hata)
            continue
        kalemler.append(
            {
                "fatura_no": fatura_no,
                "tutar": tutar_sor("  Ödenen tutar: "),
            }
        )


def menu_odeme_kaydet(servis: SatinAlmaServisi) -> None:
    """Tedarikçiye yapılan ödemeyi kaydettirir (E123).

    Önce o tedarikçinin ödeme bekleyen faturaları kalan borçlarıyla
    listelenir; tek ödeme birden çok faturayı kapatabilir (O2). Tedarikçi
    ya da fatura bulunamazsa (23a) tedarikçi ve kalemler, giriş hatasında
    (23b, 23e) yöntem ve kalemler yeniden sorulur. Fatura ödenemez durumdaysa
    ya da başka tedarikçininse (23c, 23d) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    tedarikci_kodu = tedarikci_sec(servis)
    while True:
        if odeme_bekleyenleri_yazdir(servis, tedarikci_kodu) == 0:
            print("Bu tedarikçinin ödeme bekleyen faturası yok.")
            return
        kalemler = odeme_kalemlerini_sor(servis)
        yontemler = {}
        for yontem in ODEME_YONTEMLERI:
            yontemler[yontem] = yontem.etiket
        odeme_yontemi = secenek_sor(yontemler, "Ödeme yöntemi numarası: ")
        odeme_notu = bos_ise_none(input("Not (boş bırakılabilir): "))
        try:
            odeme = servis.odeme_kaydet(
                tedarikci_kodu, kalemler, odeme_yontemi, odeme_notu=odeme_notu
            )
            break
        except KayitBulunamadiError as hata:
            hata_yaz(hata)
            tedarikci_kodu = tedarikci_sec(servis)
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(
        f"Ödeme kaydedildi: {odeme.odeme_no} · {odeme.odeme_yontemi} "
        f"· toplam {odeme.toplam()}"
    )
    for kalem in odeme.odeme_kalemleri:
        print(
            f"  {kalem.fatura_no}: ödenen {kalem.tutar} · kalan "
            f"{servis.fatura_kalan_borc(kalem.fatura_no)}"
        )


def menu_odeme_bekleyen_faturalar(servis: SatinAlmaServisi) -> None:
    """Kalan borcu olan ödenebilir faturaları listeler (ilke 10, O6).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    if odeme_bekleyenleri_yazdir(servis) == 0:
        print("Ödeme bekleyen fatura yok.")


# ---------------------------------------------------------------------------
# Kararlar
# ---------------------------------------------------------------------------


def menu_fatura_ayrintisi(servis: SatinAlmaServisi) -> None:
    """Faturanın bloke ayrıntısını kalem kalem gösterir (E63).

    Fatura eşleşmemiş, reddedilmiş ya da iptal edilmişse (16b) ana menü
    yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    fatura = belge_numarasi_sor(servis.fatura_bul, "Fatura numarası: ")
    sonuc = servis.fatura_ayrintisini_hesapla(fatura.fatura_no)
    print(f"{fatura.fatura_no} · {fatura.durum}")
    bulgulari_yazdir(sonuc)


def menu_serbest_birak(servis: SatinAlmaServisi) -> None:
    """BLOKE faturanın nedenini gösterip gerekçeyle serbest bıraktırır.

    Gerekçe hatasında (7c) gerekçe yeniden sorulur. Fatura BLOKE değilse
    (7b, 16b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    fatura = belge_numarasi_sor(servis.fatura_bul, "Fatura numarası: ")
    bulgulari_yazdir(servis.fatura_ayrintisini_hesapla(fatura.fatura_no))

    while True:
        gerekce, notu = gerekce_sor(KARAR_GEREKCELERI["SERBEST"])
        try:
            servis.serbest_birak(fatura.fatura_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)

    print(f"Fatura serbest bırakıldı: {fatura.fatura_no}")


def menu_reddet(servis: SatinAlmaServisi) -> None:
    """Faturayı gerekçeyle reddettirir; BLOKE ise önce nedenini gösterir.

    ESLESME_BEKLIYOR fatura da reddedilebilir (mal gelmediyse); onun
    ayrıntısı olmadığı için gösterilmez. Gerekçe hatasında (7c) gerekçe
    yeniden sorulur. Fatura başka durumdaysa (7b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    fatura = belge_numarasi_sor(servis.fatura_bul, "Fatura numarası: ")
    if fatura.durum == FaturaDurumu.BLOKE:
        bulgulari_yazdir(servis.fatura_ayrintisini_hesapla(fatura.fatura_no))

    while True:
        gerekce, notu = gerekce_sor(KARAR_GEREKCELERI["REDDEDILDI"])
        try:
            servis.reddet(fatura.fatura_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)

    print(f"Fatura reddedildi: {fatura.fatura_no}")


def menu_karantina_karari(servis: SatinAlmaServisi) -> None:
    """Karantinadaki mal için karar (v1a: İADE) kaydettirir.

    Önce karantinadakiler listelenir. Miktar ya da gerekçe hatasında (15c)
    karar yeniden sorulur. Mal kabul iptal edilmişse, kalem yoksa ya da
    karar bekleyen miktar kalmadıysa (15b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    menu_karantinadakiler(servis)
    if not servis.karantinadakileri_listele():
        return
    mal_kabul = belge_numarasi_sor(servis.mal_kabul_bul, "Mal kabul numarası: ")
    kalem_no = tam_sayi_sor("Kalem no: ")

    while True:
        kararlar = {}
        for karar_turu in KARANTINA_KARAR_GEREKCELERI:
            kararlar[karar_turu] = karar_turu
        karar = secenek_sor(kararlar, "Karar numarası: ")
        miktar = tutar_sor("Miktar: ")
        gerekce, notu = gerekce_sor(KARANTINA_KARAR_GEREKCELERI[karar])
        try:
            kayit = servis.karantina_karari_ver(
                mal_kabul.mal_kabul_no, kalem_no, karar, miktar, gerekce, notu
            )
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)

    print(
        f"Karar kaydedildi: {kayit.mal_kabul_no} kalem "
        f"{kayit.mal_kabul_kalem_no} · {kayit.karar} {kayit.miktar}"
    )


# ---------------------------------------------------------------------------
# İptaller (zincir tersten: ödeme → fatura → mal kabul → sipariş → teklif
# → talep, R3)
# ---------------------------------------------------------------------------


def menu_odeme_iptal(servis: SatinAlmaServisi) -> None:
    """Ödemeyi gerekçeyle iptal ettirir (ters kayıt, v1b).

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Ödeme zaten iptal
    edilmişse (24b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    odeme = belge_numarasi_sor(servis.odeme_bul, "Ödeme numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["ODEME"])
        try:
            servis.odeme_iptal_et(odeme.odeme_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Ödeme iptal edildi: {odeme.odeme_no}")


def menu_fatura_iptal(servis: SatinAlmaServisi) -> None:
    """Faturayı gerekçeyle iptal ettirir.

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Fatura zaten iptal
    edilmişse ya da aktif ödemesi varsa (9b, 9c) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    fatura = belge_numarasi_sor(servis.fatura_bul, "Fatura numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["FATURA"])
        try:
            servis.fatura_iptal_et(fatura.fatura_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Fatura iptal edildi: {fatura.fatura_no}")


def menu_mal_kabul_iptal(servis: SatinAlmaServisi) -> None:
    """Mal kabulü gerekçeyle iptal ettirir.

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Zaten iptalse, dayanan
    aktif fatura ya da karantina kararı varsa (8b-8d) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    mal_kabul = belge_numarasi_sor(servis.mal_kabul_bul, "Mal kabul numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["MAL_KABUL"])
        try:
            servis.mal_kabul_iptal_et(mal_kabul.mal_kabul_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Mal kabul iptal edildi: {mal_kabul.mal_kabul_no}")


def menu_siparis_iptal(servis: SatinAlmaServisi) -> None:
    """Siparişi gerekçeyle iptal ettirir.

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Zaten iptalse ya da
    aktif mal kabulü veya faturası varsa (11b, 11c) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    siparis = belge_numarasi_sor(servis.siparis_bul, "Sipariş numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["SIPARIS"])
        try:
            servis.siparis_iptal_et(siparis.siparis_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Sipariş iptal edildi: {siparis.siparis_no}")


def menu_teklif_iptal(servis: SatinAlmaServisi) -> None:
    """Teklifi gerekçeyle iptal ettirir (v1b).

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Zaten iptalse ya da
    bağlı aktif siparişi varsa (22c, 22b) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    teklif = belge_numarasi_sor(servis.teklif_bul, "Teklif numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["TEKLIF"])
        try:
            servis.teklif_iptal_et(teklif.teklif_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Teklif iptal edildi: {teklif.teklif_no}")


def menu_talep_iptal(servis: SatinAlmaServisi) -> None:
    """Talebi gerekçeyle iptal ettirir (v1b).

    Gerekçe hatasında (12a) gerekçe yeniden sorulur. Zaten iptalse ya da
    bağlı aktif teklifi veya siparişi varsa (22c, 22a) ana menü yakalar.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    talep = belge_numarasi_sor(servis.talep_bul, "Talep numarası: ")
    while True:
        gerekce, notu = gerekce_sor(IPTAL_GEREKCELERI["TALEP"])
        try:
            servis.talep_iptal_et(talep.talep_no, gerekce, notu)
            break
        except GecersizGirisError as hata:
            hata_yaz(hata)
    print(f"Talep iptal edildi: {talep.talep_no}")


# ---------------------------------------------------------------------------
# Bekleyen işler listeleri (ilke 10)
# ---------------------------------------------------------------------------


def menu_bekleyen_faturalar(servis: SatinAlmaServisi) -> None:
    """Malı gelmemiş, eşleşme bekleyen faturaları listeler.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    faturalar = servis.bekleyen_faturalari_listele()
    if not faturalar:
        print("Eşleşme bekleyen fatura yok.")
        return
    for fatura in faturalar:
        print(
            f"{fatura.fatura_no} · {fatura.siparis_no} · tedarikçi no "
            f"{fatura.tedarikci_fatura_no} · toplam {fatura.genel_toplam()}"
        )


def menu_bloke_faturalar(servis: SatinAlmaServisi) -> None:
    """Serbest bırak / reddet kararı bekleyen faturaları listeler.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    faturalar = servis.bloke_faturalari_listele()
    if not faturalar:
        print("Bloke fatura yok.")
        return
    for fatura in faturalar:
        print(
            f"{fatura.fatura_no} · {fatura.siparis_no} · toplam "
            f"{fatura.genel_toplam()} · neden: "
            f"{', '.join(fatura.bloke_neden_kodlari)}"
        )


def menu_karantinadakiler(servis: SatinAlmaServisi) -> None:
    """Karar bekleyen karantinadaki malı nedene göre listeler (E118).

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    satirlar = servis.karantinadakileri_listele()
    if not satirlar:
        print("Karantinada bekleyen mal yok.")
        return
    for satir in satirlar:
        print(
            f"{satir.mal_kabul_no} kalem {satir.mal_kabul_kalem_no} "
            f"({satir.siparis_no}): {nedenli_metin(satir.kalanlar)} "
            f"· toplam {satir.kalan_miktar()}"
        )


def menu_yaslandirma(servis: SatinAlmaServisi) -> None:
    """Ödeme bekleyen faturaları vadeye göre yaşlandırıp listeler (E167).

    Vadesi geçen satır "!" ile işaretlenir (uyarı); en çok geciken üstte.

    Args:
        servis: Açık SatinAlmaServisi nesnesi.
    """
    satirlar = servis.fatura_yaslandirma()
    if not satirlar:
        print("Ödeme bekleyen fatura yok.")
        return
    for satir in satirlar:
        isaret = "!" if satir.gecikme_gun is not None and satir.gecikme_gun > 0 else " "
        gecikme = "—" if satir.gecikme_gun is None else f"{satir.gecikme_gun} gün"
        print(
            f"{isaret} {satir.fatura_no} · {satir.siparis_no} · vade "
            f"{tarihi_yaz(satir.vade_tarihi)} · gecikme {gecikme} · "
            f"{satir.dilim} · kalan {satir.kalan_borc}"
        )


# ---------------------------------------------------------------------------
# Ana menü
# ---------------------------------------------------------------------------

MENU_AYRACI = "=" * 40

MenuFonksiyonu = Callable[[SatinAlmaServisi], object]

MENU_AGACI: list[tuple[str, str, list[tuple[str, str, MenuFonksiyonu]]]] = [
    (
        "1",
        "Ana veri",
        [
            ("1", "Tedarikçi ekle", menu_tedarikci_ekle),
            ("2", "Tedarikçi kartı", menu_tedarikci_karti),
            ("3", "Tedarikçi güncelle", menu_tedarikci_guncelle),
            ("4", "İrtibat kişisi ekle", menu_irtibat_kisisi_ekle),
            ("5", "Tedarikçi durumu (bloke / pasif / aktif)", menu_tedarikci_durumu),
            ("6", "Tedarikçi listesi", menu_tedarikci_listesi),
            ("7", "Malzeme ekle", menu_malzeme_ekle),
            ("8", "Malzeme kartı", menu_malzeme_karti),
            ("9", "Malzeme güncelle", menu_malzeme_guncelle),
            ("10", "Malzeme listesi", menu_malzeme_listesi),
            ("11", "Tedarikçi toleransı", menu_tedarikci_toleransi),
            ("12", "Malzeme toleransı", menu_malzeme_toleransi),
        ],
    ),
    (
        "2",
        "Satın alma",
        [
            ("1", "Talep aç", menu_talep_ac),
            ("2", "Talep onayla", menu_talep_onayla),
            ("3", "Talep reddet", menu_talep_reddet),
            ("4", "Teklif kaydet", menu_teklif_kaydet),
            ("5", "Teklif reddet", menu_teklif_reddet),
            ("6", "Sipariş aç (talepten ya da talepsiz)", menu_siparis_ac),
            ("7", "Tekliften sipariş aç", menu_tekliften_siparis_ac),
            ("8", "Sipariş onayla", menu_siparis_onayla),
            ("9", "Sipariş iptal", menu_siparis_iptal),
            ("10", "Teklif iptal", menu_teklif_iptal),
            ("11", "Talep iptal", menu_talep_iptal),
        ],
    ),
    (
        "3",
        "Teslimat",
        [
            ("1", "Mal kabul", menu_mal_kabul),
            ("2", "Karantina kararı", menu_karantina_karari),
            ("3", "Mal kabul iptal", menu_mal_kabul_iptal),
        ],
    ),
    (
        "4",
        "Fatura ve ödeme",
        [
            ("1", "Fatura", menu_fatura),
            ("2", "Fatura ayrıntısı / bloke nedeni", menu_fatura_ayrintisi),
            ("3", "Faturayı serbest bırak", menu_serbest_birak),
            ("4", "Faturayı reddet", menu_reddet),
            ("5", "Ödeme kaydet", menu_odeme_kaydet),
            ("6", "Ödeme iptal", menu_odeme_iptal),
            ("7", "Fatura iptal", menu_fatura_iptal),
        ],
    ),
    (
        "6",
        "Listeler",
        [
            ("1", "Bekleyen faturalar (mal bekleyen)", menu_bekleyen_faturalar),
            ("2", "Bloke faturalar", menu_bloke_faturalar),
            ("3", "Karantinadakiler", menu_karantinadakiler),
            ("4", "Ödeme bekleyen faturalar", menu_odeme_bekleyen_faturalar),
            ("5", "Vadesi geçen faturalar (yaşlandırma)", menu_yaslandirma),
        ],
    ),
]


def menuyu_yazdir(
    baslik: str, secenekler: list[tuple[str, str]], sifir_metni: str
) -> None:
    """Bir menüyü ayraç, başlık ve numaralı seçeneklerle ekrana yazar.

    Ana menü de alt menüler de bunu kullanır; en alttaki 0 satırının
    metnini çağıran verir ("Çıkış" ya da "Ana menüye dön").

    Args:
        baslik: Menünün adı, ör. "Satın alma".
        secenekler: (numara, ad) çiftleri, ör. [("1", "Talep aç")].
        sifir_metni: 0 seçeneğinin metni.
    """
    print()
    print(MENU_AYRACI)
    print(f"— {baslik} —")
    for numara, ad in secenekler:
        print(f"{numara:>2} - {ad}")
    print(f" 0 - {sifir_metni}")


def alt_menuyu_calistir(
    servis: SatinAlmaServisi,
    baslik: str,
    secenekler: list[tuple[str, str, MenuFonksiyonu]],
) -> None:
    """Bir grubun alt menüsünü "0" seçilene kadar döndürür.

    İşlem bitince aynı alt menüde kalınır. İşlemin hatası (SatinAlmaError)
    ya da vazgeçme (Vazgecildi) burada yakalanır; "0" ana menüye döner.
    """
    yazdirilacaklar: list[tuple[str, str]] = []
    for numara, ad, _ in secenekler:
        yazdirilacaklar.append((numara, ad))

    while True:
        menuyu_yazdir(baslik, yazdirilacaklar, "Ana menüye dön")
        secim = input("Seçiminiz: ").strip()
        if secim == "0":
            return

        secilen = None
        for numara, _, menu_fonksiyonu in secenekler:
            if numara == secim:
                secilen = menu_fonksiyonu
        if secilen is None:
            hata_yaz("Geçersiz seçim.")
            continue

        try:
            secilen(servis)
        except SatinAlmaError as hata:
            hata_yaz(hata)
        except Vazgecildi:
            print("Menüye dönülüyor.")


def menuyu_baslat() -> None:
    """Programı açar ve ana menüyü "0" seçilene kadar döndürür.

    Açılışta veri dosyası okunamazsa (DepolamaError, 10a, 10c) mesaj verip
    durur. Ana menüde sadece gruplar (MENU_AGACI) durur; seçilen grubun
    alt menüsünü alt_menuyu_calistir açar, işlem hataları ve vazgeçme
    orada yakalanır (E99, E132). Genel except Exception yok. Her menünün
    üstünde ayraç çizgisi durur (E132 bulgu 7). Alt menüler E164 / E174.
    """
    try:
        servis = SatinAlmaServisi(VERI_DOSYASI)
    except DepolamaError as hata:
        hata_yaz(hata)
        return

    gruplar: list[tuple[str, str]] = []
    for numara, baslik, _ in MENU_AGACI:
        gruplar.append((numara, baslik))

    while True:
        menuyu_yazdir("Ana menü", gruplar, "Çıkış")
        secim = input("Seçiminiz: ").strip()
        if secim == "0":
            print("Çıkış yapılıyor...")
            return

        secilen_grup = None
        for numara, baslik, secenekler in MENU_AGACI:
            if numara == secim:
                secilen_grup = (baslik, secenekler)
        if secilen_grup is None:
            hata_yaz("Geçersiz seçim.")
            continue

        alt_menuyu_calistir(servis, secilen_grup[0], secilen_grup[1])
