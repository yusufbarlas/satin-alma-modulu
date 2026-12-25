"""Büyüme bekçisi: sınıflar ve dosyalar fark edilmeden şişmesin (E179).

servis.py bir zamanlar tek sınıfta 98 metoda ulaştı; ruff metot
karmaşıklığını ölçüyor ama sınıf büyüklüğünü ölçmüyordu. Bu testler sınır
aşılınca CI'ı kırmızı yapar: çözüm sınırı yükseltmek değil, konuyu bölmektir.
"""

import ast
from pathlib import Path

import satin_alma

KAYNAK_KLASORU = Path(satin_alma.__file__).parent
AZAMI_ACIK_METOT = 20
AZAMI_SATIR = 800
# ana.py: v3b'de yerine ekran gelecek. modeller.py: tek büyük sınıf değil,
# çok sayıda küçük veri sınıfı; yarısı açıklama.
SATIR_ISTISNALARI = {"ana.py", "modeller.py"}


def _acik_metot_sayisi(sinif: ast.ClassDef) -> int:
    """Sınıfın dışarıya açık metotlarını sayar; @property alan sayılır."""
    sayi = 0
    for parca in sinif.body:
        if not isinstance(parca, ast.FunctionDef) or parca.name.startswith("_"):
            continue
        if any(ast.unparse(isaret) == "property" for isaret in parca.decorator_list):
            continue
        sayi += 1
    return sayi


def test_siniflar_acik_metot_sinirini_asmaz():
    """Hiçbir sınıfta AZAMI_ACIK_METOT'tan fazla açık metot yok."""
    asanlar = {}
    for dosya in KAYNAK_KLASORU.rglob("*.py"):
        for parca in ast.walk(ast.parse(dosya.read_text(encoding="utf-8"))):
            if isinstance(parca, ast.ClassDef):
                sayi = _acik_metot_sayisi(parca)
                if sayi > AZAMI_ACIK_METOT:
                    asanlar[parca.name] = sayi
    assert asanlar == {}


def test_dosyalar_satir_sinirini_asmaz():
    """İstisnalar dışında hiçbir dosya AZAMI_SATIR'ı geçmez."""
    asanlar = {}
    for dosya in KAYNAK_KLASORU.rglob("*.py"):
        satir_sayisi = len(dosya.read_text(encoding="utf-8").splitlines())
        if dosya.name not in SATIR_ISTISNALARI and satir_sayisi > AZAMI_SATIR:
            asanlar[dosya.name] = satir_sayisi
    assert asanlar == {}
