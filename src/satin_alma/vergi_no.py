"""Vergi numarası doğrulama: 10 haneli VKN ve 11 haneli TCKN (E173).

para.py ve tarihler.py gibi küçük, saf bir yardımcı dosya: dosya ve
servis işi yoktur. Servis tedarikçi kartında ve faturadaki beyanda
kullanır.
"""

from satin_alma.hatalar import GecersizGirisError


def _vkn_gecerli_mi(vkn: str) -> bool:
    """10 haneli VKN'nin son hanesi (kontrol hanesi) tutuyor mu?

    Gelir İdaresi'nin kuralı: ilk 9 hanenin her biri sırasına göre
    dönüştürülüp toplanır; toplamdan bulunan kontrol hanesi son haneye
    eşitse numara geçerlidir.

    Args:
        vkn: Sadece rakamdan oluşan 10 karakterlik metin.

    Returns:
        Kontrol hanesi tutuyorsa True.
    """
    toplam = 0
    for i in range(9):
        t = (int(vkn[i]) + 9 - i) % 10
        if t == 0:
            continue
        v = (t * 2 ** (9 - i)) % 9
        if v == 0:
            v = 9
        toplam += v
    kontrol = (10 - toplam % 10) % 10
    return kontrol == int(vkn[9])


def _tckn_gecerli_mi(tckn: str) -> bool:
    """11 haneli TCKN'nin son iki hanesi (kontrol haneleri) tutuyor mu?

    Kurallar: ilk hane 0 olamaz; 10. hane = (tek sıradakilerin toplamı × 7
    − çift sıradakilerin toplamı) % 10; 11. hane = ilk 10 hanenin
    toplamı % 10.

    Args:
        tckn: Sadece rakamdan oluşan 11 karakterlik metin.

    Returns:
        Kurallar tutuyorsa True.
    """
    hane = [int(rakam) for rakam in tckn]
    if hane[0] == 0:
        return False
    tekler = hane[0] + hane[2] + hane[4] + hane[6] + hane[8]
    ciftler = hane[1] + hane[3] + hane[5] + hane[7]
    onuncu_tutar = (tekler * 7 - ciftler) % 10 == hane[9]
    on_birinci_tutar = sum(hane[:10]) % 10 == hane[10]
    return onuncu_tutar and on_birinci_tutar


def vergi_no_dogrula(metin: str) -> str:
    """Vergi numarasını temizler ve doğrular; geçerliyse temiz hâlini döndürür.

    Bütün boşluklar silinir ("484 084 7211" → "4840847211"). 10 hane VKN,
    11 hane TCKN (şahıs firması) kuralıyla kontrol edilir.

    Args:
        metin: Kullanıcının yazdığı numara, ör. " 484 084 7211 ".

    Returns:
        Boşluksuz numara, ör. "4840847211".

    Raises:
        GecersizGirisError: Rakam değilse ya da 10 / 11 hane değilse (1b);
            kontrol hanesi tutmuyorsa (1c).
    """
    temiz = metin.replace(" ", "")
    if not temiz.isdigit() or len(temiz) not in (10, 11):
        raise GecersizGirisError(
            f"Vergi numarası 10 (VKN) ya da 11 (TCKN) rakam olmalı: {metin!r}",
            kod="1b",
        )
    gecerli = _vkn_gecerli_mi(temiz) if len(temiz) == 10 else _tckn_gecerli_mi(temiz)
    if not gecerli:
        raise GecersizGirisError(
            f"Vergi numarası geçersiz (kontrol hanesi tutmuyor): {temiz}",
            kod="1c",
        )
    return temiz
