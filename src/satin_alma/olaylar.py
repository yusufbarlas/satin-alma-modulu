"""Denetim izi: belgelerin oluşma, durum değişikliği ve iptal olayları (E143).

Her olay olaylar.jsonl dosyasına tek satır JSON olarak eklenir (JSON
Lines). Dosya veri dosyasının yanında durur; veri.json değişmez. Olay,
v4'te ajanın tetiğidir; v3a'da veritabanı tablosuna taşınır.
"""

import json
import logging
from datetime import datetime
from pathlib import Path

from satin_alma.ayarlar import EtiketliEnum

logger = logging.getLogger(__name__)

# Durum özeti: (belge türü, belge no) → (durum ya da None, iptal edildi mi)
DurumOzeti = dict[tuple[str, str], tuple[str | None, bool]]


class OlayTuru(EtiketliEnum):
    """Denetim izine yazılan olayın türü."""

    OLUSTURULDU = "OLUSTURULDU", "Belge oluşturuldu"
    DURUM_DEGISTI = "DURUM_DEGISTI", "Durum değişti"
    IPTAL_EDILDI = "IPTAL_EDILDI", "Belge iptal edildi"


def olaylari_bul(onceki: DurumOzeti, simdiki: DurumOzeti) -> list[dict[str, object]]:
    """İki durum özeti arasındaki farkları olay sözlüklerine çevirir.

    Saf fonksiyondur: dosyaya dokunmaz, zamanı eklemez.

    Args:
        onceki: Son başarılı kayıttaki durum özeti.
        simdiki: Şu anki durum özeti.

    Returns:
        Olay sözlükleri listesi (olay, belge_turu, belge_no, eski_durum,
        yeni_durum); fark yoksa boş liste.
    """
    olaylar: list[dict[str, object]] = []
    for (belge_turu, belge_no), (durum, iptal) in simdiki.items():
        anahtar = (belge_turu, belge_no)
        if anahtar not in onceki:
            olaylar.append(
                {
                    "olay": OlayTuru.OLUSTURULDU,
                    "belge_turu": belge_turu,
                    "belge_no": belge_no,
                    "eski_durum": None,
                    "yeni_durum": durum,
                }
            )
            continue
        eski_durum, eski_iptal = onceki[anahtar]
        if durum != eski_durum:
            olaylar.append(
                {
                    "olay": OlayTuru.DURUM_DEGISTI,
                    "belge_turu": belge_turu,
                    "belge_no": belge_no,
                    "eski_durum": eski_durum,
                    "yeni_durum": durum,
                }
            )
        if iptal and not eski_iptal:
            olaylar.append(
                {
                    "olay": OlayTuru.IPTAL_EDILDI,
                    "belge_turu": belge_turu,
                    "belge_no": belge_no,
                    "eski_durum": durum,
                    "yeni_durum": durum,
                }
            )
    return olaylar


def olaylari_yaz(
    dosya_yolu: Path,
    olaylar: list[dict[str, object]],
    zaman: datetime,
    kullanici: str | None = None,
) -> None:
    """Olayları zaman ve kullanıcı alanıyla dosyanın sonuna ekler.

    Zaman servisten gelir (işlemin tek anı, E157); fonksiyon saati kendisi
    okumaz. Zaman dilimli yazılır, ör. "2026-11-02T06:00:00+00:00" (E155).

    Veri zaten kaydedildiği için yazma hatası işlemi geri almaz; hata
    loglanır (logger.exception) ve program devam eder.

    Args:
        dosya_yolu: olaylar.jsonl dosyasının yolu.
        olaylar: olaylari_bul'un döndürdüğü liste.
        zaman: İşlemin anı (UTC, zaman dilimli).
        kullanici: İşlemi yapan; v3a'daki rollere kadar None.
    """
    if not olaylar:
        return
    zaman_metni = zaman.isoformat(timespec="seconds")
    try:
        with open(dosya_yolu, "a", encoding="utf-8") as dosya:
            for olay in olaylar:
                satir = {"zaman": zaman_metni, **olay, "kullanici": kullanici}
                dosya.write(json.dumps(satir, ensure_ascii=False) + "\n")
    except OSError:
        logger.exception("Olay kaydı yazılamadı: %s", dosya_yolu)
        return
    for olay in olaylar:
        logger.info(
            "%s %s %s: %s -> %s",
            olay["olay"],
            olay["belge_turu"],
            olay["belge_no"],
            olay["eski_durum"],
            olay["yeni_durum"],
        )
