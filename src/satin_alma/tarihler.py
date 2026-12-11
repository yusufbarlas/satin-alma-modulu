"""Tarih ve saat yardımcıları (E155, E157).

para.py'nin tarih karşılığı: saf fonksiyonlar, dosya ve servis işi yok.
Zaman UTC saklanır; iş tarihi (kayıt günü) SAAT_DILIMI'ndeki gündür.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from satin_alma.ayarlar import SAAT_DILIMI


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
