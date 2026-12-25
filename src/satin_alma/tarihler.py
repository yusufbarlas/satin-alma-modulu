"""Tarih ve saat yardımcıları (E155, E157).

para.py'nin tarih karşılığı: saf fonksiyonlar, dosya ve servis işi yok.
Zaman UTC saklanır; iş tarihi (kayıt günü) SAAT_DILIMI'ndeki gündür.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from satin_alma.ayarlar import SAAT_DILIMI
from satin_alma.hatalar import GecersizGirisError


def gercek_saat() -> datetime:
    """Şu anı zaman dilimli (UTC) döndürür; servisin varsayılan saati.

    Returns:
        Örn. datetime(2026, 11, 2, 6, 0, tzinfo=UTC).
    """
    return datetime.now(UTC)


def yerel_gun(an: datetime) -> date:
    """Zaman dilimli bir anın SAAT_DILIMI'ndeki gününü döndürür.

    UTC 21:30 İstanbul'da ertesi günün 00:30'udur; kayıt tarihi yerel
    güne göre yazılır (E157).

    Args:
        an: Zaman dilimli an, ör. datetime(2026, 11, 2, 21, 30, tzinfo=UTC).

    Returns:
        Yerel gün, ör. date(2026, 11, 3).
    """
    return an.astimezone(ZoneInfo(SAAT_DILIMI)).date()


def kayit_gunu(tarih: date | None, simdi: datetime) -> date:
    """Kayıt tarihini belirler: verilen tarih, verilmediyse bugün (E165).

    Args:
        tarih: Kullanıcının verdiği kayıt tarihi ya da None.
        simdi: İşlemin anı (UTC, zaman dilimli).

    Returns:
        Kayıt tarihi.
    """
    if tarih is None:
        return yerel_gun(simdi)
    return tarih


def tarihi_yaz(tarih: date | None) -> str:
    """Tarihi ekranda ve mesajlarda gösterilen biçime çevirir (E164).

    Args:
        tarih: Gösterilecek gün ya da None (eski kayıt: bilinmiyor).

    Returns:
        "GG.AA.YYYY" metni, ör. "05.12.2026"; None ise "—".
    """
    if tarih is None:
        return "—"
    return tarih.strftime("%d.%m.%Y")


def tarihe_cevir(metin: str) -> date:
    """Kullanıcının yazdığı GG.AA.YYYY metnini tarihe çevirir (E164).

    Baştaki ve sondaki boşluklar atılır. Takvimde olmayan gün (31.02) ve
    başka biçimler ("2026-12-05", "5/12/2026") geçersizdir.

    Args:
        metin: Ör. "05.12.2026".

    Returns:
        date(2026, 12, 5).

    Raises:
        GecersizGirisError: Biçim ya da gün geçersizse (28a).
    """
    try:
        return datetime.strptime(metin.strip(), "%d.%m.%Y").date()
    except ValueError as hata:
        raise GecersizGirisError(
            f"Geçersiz tarih: {metin} (örnek: 05.12.2026)", kod="28a"
        ) from hata
