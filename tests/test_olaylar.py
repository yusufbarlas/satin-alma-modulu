"""Denetim izi testleri (E143): olaylar.jsonl'a yazılan olaylar.

Başlangıç verisi ve yardımcılar conftest.py'de (servis fixture'ı). Test adı
davranışı anlatır; docstring'deki kod (A1, C2…) D madde 8 senaryo
tablosuna bağlar (E144).
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from satin_alma.hatalar import (
    DepolamaError,
)


def test_olay_kaydi_olusma_durum_degisikligi_ve_iptali_yazar(servis, tmp_path):
    """E143 — her başarılı kayıtta değişen belgeler olaylar.jsonl'a yazılır.

    Başlangıç verisi tedarikçi ve siparişleri oluşturur; sonra bir talep
    açılıp onaylanır ve iptal edilir. Dosyada OLUSTURULDU, DURUM_DEGISTI
    (TASLAK → ONAYLANDI) ve IPTAL_EDILDI satırları olmalı; veri.json'ın
    yanında durmalı. Zaman sabit saatten gelir, UTC ve zaman dilimli
    yazılır (E155, E157).
    """
    talep = servis.talep_ac(
        "Ahmet",
        [
            {
                "malzeme_adi": "Toner",
                "miktar": Decimal("2"),
                "birim": "adet",
                "kategori": "SARF",
            }
        ],
        tarih=date(2026, 11, 2),
    )
    servis.talep_onayla(talep.talep_no, tarih=date(2026, 11, 2))
    servis.talep_iptal_et(talep.talep_no, "VAZGECILDI", tarih=date(2026, 11, 3))

    olay_dosyasi = tmp_path / "olaylar.jsonl"
    olaylar = [
        json.loads(satir)
        for satir in olay_dosyasi.read_text(encoding="utf-8").splitlines()
    ]
    talep_olaylari = [
        (olay["olay"], olay["eski_durum"], olay["yeni_durum"])
        for olay in olaylar
        if olay["belge_no"] == talep.talep_no
    ]
    assert talep_olaylari == [
        ("OLUSTURULDU", None, "TASLAK"),
        ("DURUM_DEGISTI", "TASLAK", "ONAYLANDI"),
        ("IPTAL_EDILDI", "ONAYLANDI", "ONAYLANDI"),
    ]
    assert all(olay["kullanici"] is None for olay in olaylar)
    assert all(olay["zaman"] == "2026-11-02T06:00:00+00:00" for olay in olaylar)


def test_kayit_hata_verince_olay_yazilmaz(servis, tmp_path, monkeypatch):
    """E143 + B4 — veri kaydedilemezse olay da yazılmaz.

    Disk dolu taklidiyle kayıt 10b verir; bellek geri yüklenir ve olay
    dosyasına yeni satır eklenmez.
    """
    olay_dosyasi = tmp_path / "olaylar.jsonl"
    onceki_satirlar = olay_dosyasi.read_text(encoding="utf-8")

    def sahte_kaydet(veri, dosya_yolu):
        """Disk dolu taklidi: her çağrıda 10b atar."""
        raise DepolamaError("Kaydedilemedi: disk dolu (test)", kod="10b")

    monkeypatch.setattr("satin_alma.servis.kaydet", sahte_kaydet)
    with pytest.raises(DepolamaError):
        servis.tedarikci_ekle("Yeni Tedarikçi", vkn="10000000146")
    assert olay_dosyasi.read_text(encoding="utf-8") == onceki_satirlar
