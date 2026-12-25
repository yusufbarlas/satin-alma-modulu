"""Servislerin ortak kuralları: birden çok konunun kullandığı kontroller.

Buradaki fonksiyonlar veri tutmaz ve hiçbir şeyi değiştirmez; girdiyi
kontrol eder, uygun değilse hata verir. Hata kodunu çağıran servis verir
(E129).
"""

from dataclasses import fields
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from satin_alma.ayarlar import Gerekce
from satin_alma.hatalar import GecersizGirisError
from satin_alma.modeller import OzelTolerans, Siparis
from satin_alma.tarihler import tarihi_yaz

# Menüden (ve v3a'da API'den) gelen kalem sözlüğü; alanlar servis içinde
# doğrulanır. v3a'da Pydantic modeli bunun yerini alır (E140).
KalemGirdisi = dict[str, Any]

# Türkçe harfleri karşılaştırma için sade karşılıklarına çevirir.
SADE_HARFLER = str.maketrans("ığşçöüâîû", "igscouaiu")


def belge_tarihini_dogrula(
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


def siparisten_once_olamaz(kayit_tarihi: date, siparis: Siparis, kod: str) -> None:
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


def ad_anahtari(ad: str) -> str:
    """Adı karşılaştırma anahtarına çevirir: küçük, sade harf ve rakam.

    Örnek: "ABC Ltd." → "abcltd"; "A4 KAĞIT", "a4 kagit" → "a4kagit"
    (benzer ad uyarısı, E173). Sadece karşılaştırmada kullanılır; kartta ad
    yazıldığı gibi kalır.
    """
    ad = ad.replace("İ", "i").replace("I", "i").casefold().translate(SADE_HARFLER)
    return "".join(karakter for karakter in ad if karakter.isalnum())


def ad_benzerligi(ad: str, diger_ad: str) -> float:
    """İki adın benzerliğini 0 (hiç) ile 1 (aynı) arasında verir."""
    return SequenceMatcher(None, ad_anahtari(ad), ad_anahtari(diger_ad)).ratio()


def gerekceyi_dogrula(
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


def toleransi_dogrula(ozel_tolerans: OzelTolerans, kod: str) -> None:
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
                f"Tolerans değeri 0 ya da büyük bir sayı olmalı: {alan.name} = {deger}",
                kod=kod,
            )
