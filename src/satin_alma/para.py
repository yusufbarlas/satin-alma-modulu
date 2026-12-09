from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from satin_alma.ayarlar import ISKONTO_TURLERI, IskontoTuru
from satin_alma.hatalar import GecersizGirisError


def _binlik_gruplarini_dogrula(metin: str, tam_kisim: str) -> None:
    """Tutarın virgülden önceki kısmının binlik ayracı kuralını kontrol eder.

    Nokta yoksa tam kısım sadece rakamdır; nokta varsa ilk grup 1-3,
    sonraki her grup tam 3 rakamdır (E105).

    Args:
        metin: Kullanıcının yazdığı asıl metin; hata mesajında gösterilir.
        tam_kisim: Virgülden önceki kısım, ör. "1.250".

    Raises:
        GecersizGirisError: Kurala uymuyorsa (25a).
    """
    gruplar = tam_kisim.split(".")
    if len(gruplar) == 1 and not gruplar[0].isdigit():
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        )
    if len(gruplar) > 1 and (not 1 <= len(gruplar[0]) <= 3 or not gruplar[0].isdigit()):
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        )
    for grup in gruplar[1:]:
        if len(grup) != 3 or not grup.isdigit():
            raise GecersizGirisError(
                f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
                kod="25a",
            )


def tutara_cevir(metin: str) -> Decimal:
    """Türkçe biçimde yazılmış tutarı Decimal'e çevirir (E105).

    Virgül ondalık ayracıdır (en fazla bir tane); nokta sadece binlik
    ayracıdır: ilk grup 1-3 rakam, sonraki her grup tam 3 rakam. Baştaki
    ve sondaki boşluklar atılır; başta tek bir eksi işareti kabul edilir
    (eksi tutarın reddi servisin işidir). Başka karakter kabul edilmez.

    Örnek: "1.250,50" → Decimal("1250.50"), "1.000" → Decimal("1000"),
    "12.50" → GecersizGirisError. Hata mesajı doğru biçimden bir örnek
    gösterir (E132).

    Args:
        metin: Kullanıcının yazdığı metin, ör. " 1.250,50 ".

    Returns:
        Tutar (Decimal).

    Raises:
        GecersizGirisError: Metin Türkçe sayı biçimine uymuyorsa.
    """
    temiz_metin = metin.strip()
    eksi_var = False
    if temiz_metin.startswith("-"):
        eksi_var = True
        temiz_metin = temiz_metin[1:]

    if temiz_metin.count(",") > 1:
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        )

    virgul_parcalari = temiz_metin.split(",")
    if virgul_parcalari[0] == "":
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        )
    if "," in temiz_metin and not virgul_parcalari[1].isdigit():
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        )

    _binlik_gruplarini_dogrula(metin, virgul_parcalari[0])

    noktasiz_metin = temiz_metin.replace(".", "")
    python_bicimi = noktasiz_metin.replace(",", ".")
    try:
        tutar = Decimal(python_bicimi)
    except InvalidOperation as hata:
        raise GecersizGirisError(
            f"Geçersiz tutar: {metin} (örnek: 120,50 ya da 1.250,50)",
            kod="25a",
        ) from hata
    if eksi_var:
        tutar = -tutar
    return tutar


def tutar_yuvarla(tutar: Decimal) -> Decimal:
    """Tutarı 2 haneye yuvarlar; 5 ve üstü yukarı (ROUND_HALF_UP)."""
    yuvarlanmis_tutar = tutar.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return yuvarlanmis_tutar


def net_fiyat_hesapla(
    birim_fiyat: Decimal, iskonto_turu: IskontoTuru, iskonto_degeri: Decimal
) -> Decimal:
    """İskontolu (net) birim fiyatı hesaplar; yuvarlamaz (E30).

    Args:
        birim_fiyat: İskonto öncesi birim fiyat (Decimal), ör. Decimal("100").
        iskonto_turu: "ORAN" (yüzde) ya da "TUTAR" (TL).
        iskonto_degeri: İskonto değeri (Decimal), ör. Decimal("20").

    Returns:
        Net birim fiyat (Decimal), ör. ORAN 20 → Decimal("80").

    Raises:
        GecersizGirisError: İskonto türü ISKONTO_TURLERI'nde yoksa.
    """
    if iskonto_turu not in ISKONTO_TURLERI:
        raise GecersizGirisError(
            f"Geçersiz iskonto türü: {iskonto_turu}",
            kod="13a",
        )
    if iskonto_turu == "ORAN":
        indirim = birim_fiyat * iskonto_degeri / 100
    else:
        indirim = iskonto_degeri
    net_fiyat = birim_fiyat - indirim
    return net_fiyat


def iskontoyu_dogrula(
    birim_fiyat: Decimal, iskonto_turu: str | IskontoTuru, iskonto_degeri: Decimal
) -> None:
    """İskontonun kurala uyduğunu kontrol eder; net fiyat her zaman > 0 kalır (E32).

    Kural: ORAN için 0 ≤ değer < 100, TUTAR için 0 ≤ değer < birim fiyat.
    Kural bozuksa hata fırlatır; uyuyorsa değer döndürmez.

    Args:
        birim_fiyat: İskonto öncesi birim fiyat (Decimal), ör. Decimal("100").
        iskonto_turu: "ORAN" (yüzde) ya da "TUTAR" (TL).
        iskonto_degeri: İskonto değeri (Decimal), ör. Decimal("20").

    Raises:
        GecersizGirisError: Tür ISKONTO_TURLERI'nde yoksa ya da değer
            türünün aralığı dışındaysa (hata tablosu 13a).
    """
    if iskonto_turu not in ISKONTO_TURLERI:
        raise GecersizGirisError(
            f"Geçersiz iskonto türü: {iskonto_turu}",
            kod="13a",
        )
    if iskonto_turu == "ORAN" and not 0 <= iskonto_degeri < 100:
        raise GecersizGirisError(
            f"Geçersiz iskonto oranı: {iskonto_degeri} "
            "(0 ile 100 arasında olmalı, 100 hariç)",
            kod="13a",
        )
    if iskonto_turu == "TUTAR" and not 0 <= iskonto_degeri < birim_fiyat:
        raise GecersizGirisError(
            f"Geçersiz iskonto tutarı: {iskonto_degeri} "
            f"(0 ile birim fiyat {birim_fiyat} arasında olmalı, "
            "birim fiyat hariç)",
            kod="13a",
        )
