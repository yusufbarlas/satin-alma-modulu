import json
import logging
import os
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from satin_alma.ayarlar import (
    VERI_SURUMU,
    BulguNedeni,
    IskontoTuru,
    KapidaRedNedeni,
    KarantinaNedeni,
    Kategori,
    OdemeYontemi,
)
from satin_alma.hatalar import DepolamaError
from satin_alma.modeller import (
    Fatura,
    FaturaDurumu,
    FaturaKalemi,
    IptalBilgisi,
    KarantinaKarari,
    MalKabul,
    MalKabulDagitimi,
    MalKabulKalemi,
    NedenliMiktar,
    Odeme,
    OdemeKalemi,
    Siparis,
    SiparisDurumu,
    SiparisKalemi,
    Talep,
    TalepDurumu,
    TalepKalemi,
    Tedarikci,
    Teklif,
    TeklifDurumu,
    TeklifKalemi,
    ToleransKopyasi,
)

logger = logging.getLogger(__name__)


def sozluge_cevir(veri: dict[str, Any]) -> dict[str, Any]:
    """Servisin verisini JSON'a yazılmaya hazır sözlüğe çevirir.

    veri_surumu ve sayaclar olduğu gibi kopyalanır; belge
    listelerindeki her nesne asdict ile sözlüğe döner. Decimal'lere
    dokunulmaz; onları kaydet metne çevirir. Gelen veri değişmez.

    Args:
        veri: Servisin verisi; anahtarlar veri_surumu, sayaclar ve
            sekiz belge listesi (tedarikciler, siparisler, mal_kabuller,
            faturalar, karantina_kararlari, talepler, teklifler,
            odemeler). Yeni liste eklenince bu fonksiyon değişmez.

    Returns:
        Aynı anahtarlarla, nesneleri sözlüğe çevrilmiş yeni sözlük.
    """
    yeni: dict[str, Any] = {}
    yeni["veri_surumu"] = veri["veri_surumu"]
    yeni["sayaclar"] = veri["sayaclar"]
    for anahtar, belgeler in veri.items():
        if anahtar not in yeni:
            belge_sozlukleri: list[dict[str, Any]] = []
            for belge in belgeler:
                belge_sozlukleri.append(asdict(belge))
            yeni[anahtar] = belge_sozlukleri
    return yeni


def kaydet(veri: dict[str, Any], dosya_yolu: str | Path) -> None:
    """Servisin verisini JSON dosyasına güvenli yazar (B3, E126).

    Önce nesneler sözlüğe çevrilir; Decimal'ler yazılırken metne döner
    (default=str). Veri önce yanındaki geçici dosyaya ("veri.json.tmp")
    yazılır ve diske indirilir (flush + fsync); yazma bitince os.replace
    geçici dosyayı tek hamlede asıl dosyanın yerine koyar (atomik). Yazma
    yarıda kalırsa asıl dosya eski hâliyle durur; geçici dosya silinir.

    Args:
        veri: Servisin verisi (sozluge_cevir'deki şema).
        dosya_yolu: Yazılacak dosya, ör. "veri.json" ya da Path.

    Raises:
        DepolamaError: Dosya yazılamazsa (klasör yok, izin yok, disk dolu;
            10b). Asıl dosya değişmez.
    """
    sozluk = sozluge_cevir(veri)
    gecici_yol = f"{dosya_yolu}.tmp"
    try:
        with open(gecici_yol, "w", encoding="utf-8") as dosya:
            json.dump(sozluk, dosya, default=str, ensure_ascii=False, indent=4)
            dosya.flush()
            os.fsync(dosya.fileno())
        os.replace(gecici_yol, dosya_yolu)
    except OSError as hata:
        logger.exception("Veri dosyası yazılamadı: %s", dosya_yolu)
        if os.path.exists(gecici_yol):
            os.remove(gecici_yol)
        raise DepolamaError(
            f"Kaydedilemedi: {dosya_yolu}",
            kod="10b",
        ) from hata


def _tarih_ya_da_none(deger: str | None) -> date | None:
    """JSON'daki ISO tarih metnini date'e çevirir; None ise None (E165).

    Args:
        deger: "2026-11-02" biçiminde metin ya da None.

    Returns:
        date nesnesi ya da None.
    """
    if deger is None:
        return None
    return date.fromisoformat(deger)


def _decimal_ya_da_none(deger: str | None) -> Decimal | None:
    """Metni Decimal'e çevirir; None ise None döndürür (tanımsız alan)."""
    return Decimal(deger) if deger is not None else None


def _iptal_bilgisi_cevir(sozluk: dict[str, Any]) -> IptalBilgisi:
    """Bütün belgelerde ortak iptal bilgisi sözlüğünü nesneye çevirir."""
    return IptalBilgisi(
        iptal_edildi=sozluk["iptal_edildi"],
        iptal_gerekcesi=sozluk["iptal_gerekcesi"],
        iptal_notu=sozluk["iptal_notu"],
        iptal_tarihi=_tarih_ya_da_none(sozluk["iptal_tarihi"]),
    )


def _tedarikci_cevir(sozluk: dict[str, Any]) -> Tedarikci:
    """Tedarikçi sözlüğünü nesneye çevirir."""
    return Tedarikci(
        tedarikci_kodu=sozluk["tedarikci_kodu"],
        tedarikci_adi=sozluk["tedarikci_adi"],
        firma_adi=sozluk["firma_adi"],
    )


def _tolerans_cevir(sozluk: dict[str, Any]) -> ToleransKopyasi:
    """Tolerans kopyasını çevirir; None olan sınır tanımsız kalır."""
    cevrilmis: dict[str, Any] = {}
    for alan, deger in sozluk.items():
        cevrilmis[alan] = _decimal_ya_da_none(deger)
    return ToleransKopyasi(**cevrilmis)


def _siparis_kalemi_cevir(sozluk: dict[str, Any]) -> SiparisKalemi:
    """Sipariş kalemi sözlüğünü (tolerans kopyasıyla) nesneye çevirir."""
    return SiparisKalemi(
        kalem_no=sozluk["kalem_no"],
        malzeme_adi=sozluk["malzeme_adi"],
        miktar=Decimal(sozluk["miktar"]),
        birim=sozluk["birim"],
        birim_fiyat=Decimal(sozluk["birim_fiyat"]),
        kategori=Kategori(sozluk["kategori"]),
        tolerans=_tolerans_cevir(sozluk["tolerans"]),
        iskonto_turu=IskontoTuru(sozluk["iskonto_turu"]),
        iskonto_degeri=Decimal(sozluk["iskonto_degeri"]),
        miktar_tavani=_decimal_ya_da_none(sozluk["miktar_tavani"]),
        talep_no=sozluk["talep_no"],
        talep_kalem_no=sozluk["talep_kalem_no"],
        teklif_no=sozluk["teklif_no"],
        teklif_kalem_no=sozluk["teklif_kalem_no"],
    )


def _siparis_cevir(sozluk: dict[str, Any]) -> Siparis:
    """Sipariş sözlüğünü kalemleri ve iptal bilgisiyle nesneye çevirir."""
    return Siparis(
        siparis_no=sozluk["siparis_no"],
        tedarikci_kodu=sozluk["tedarikci_kodu"],
        siparis_kalemleri=[
            _siparis_kalemi_cevir(kalem) for kalem in sozluk["siparis_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        durum=SiparisDurumu(sozluk["durum"]),
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
    )


def _mal_kabul_kalemi_cevir(sozluk: dict[str, Any]) -> MalKabulKalemi:
    """Mal kabul kalemini karantina ve kapıda red listeleriyle çevirir."""
    return MalKabulKalemi(
        kalem_no=sozluk["kalem_no"],
        siparis_kalem_no=sozluk["siparis_kalem_no"],
        kabul_edilen_miktar=Decimal(sozluk["kabul_edilen_miktar"]),
        karantinalar=[
            NedenliMiktar(
                neden=KarantinaNedeni(neden["neden"]), miktar=Decimal(neden["miktar"])
            )
            for neden in sozluk["karantinalar"]
        ],
        kapida_redler=[
            NedenliMiktar(
                neden=KapidaRedNedeni(neden["neden"]), miktar=Decimal(neden["miktar"])
            )
            for neden in sozluk["kapida_redler"]
        ],
    )


def _mal_kabul_cevir(sozluk: dict[str, Any]) -> MalKabul:
    """Mal kabul sözlüğünü kalemleri ve iptal bilgisiyle nesneye çevirir."""
    return MalKabul(
        mal_kabul_no=sozluk["mal_kabul_no"],
        siparis_no=sozluk["siparis_no"],
        mal_kabul_kalemleri=[
            _mal_kabul_kalemi_cevir(kalem) for kalem in sozluk["mal_kabul_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        mal_kabul_notu=sozluk["mal_kabul_notu"],
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
    )


def _fatura_kalemi_cevir(sozluk: dict[str, Any]) -> FaturaKalemi:
    """Fatura kalemini mal kabul dağıtımıyla nesneye çevirir."""
    return FaturaKalemi(
        kalem_no=sozluk["kalem_no"],
        siparis_kalem_no=sozluk["siparis_kalem_no"],
        miktar=Decimal(sozluk["miktar"]),
        birim_fiyat=Decimal(sozluk["birim_fiyat"]),
        mal_kabul_dagitimi=[
            MalKabulDagitimi(
                mal_kabul_no=dagitim["mal_kabul_no"],
                miktar=Decimal(dagitim["miktar"]),
            )
            for dagitim in sozluk["mal_kabul_dagitimi"]
        ],
        iskonto_turu=IskontoTuru(sozluk["iskonto_turu"]),
        iskonto_degeri=Decimal(sozluk["iskonto_degeri"]),
    )


def _fatura_cevir(sozluk: dict[str, Any]) -> Fatura:
    """Fatura sözlüğünü kalemleri, bloke nedenleri ve iptal bilgisiyle çevirir."""
    return Fatura(
        fatura_no=sozluk["fatura_no"],
        tedarikci_fatura_no=sozluk["tedarikci_fatura_no"],
        siparis_no=sozluk["siparis_no"],
        fatura_kalemleri=[
            _fatura_kalemi_cevir(kalem) for kalem in sozluk["fatura_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        durum=FaturaDurumu(sozluk["durum"]),
        bloke_neden_kodlari=[BulguNedeni(kod) for kod in sozluk["bloke_neden_kodlari"]],
        karar_gerekcesi=sozluk["karar_gerekcesi"],
        karar_notu=sozluk["karar_notu"],
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
        karar_tarihi=_tarih_ya_da_none(sozluk.get("karar_tarihi")),
    )


def _karantina_karari_cevir(sozluk: dict[str, Any]) -> KarantinaKarari:
    """Karantina kararı sözlüğünü nesneye çevirir."""
    return KarantinaKarari(
        mal_kabul_no=sozluk["mal_kabul_no"],
        mal_kabul_kalem_no=sozluk["mal_kabul_kalem_no"],
        karar=sozluk["karar"],
        miktar=Decimal(sozluk["miktar"]),
        karar_gerekcesi=sozluk["karar_gerekcesi"],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        karar_notu=sozluk["karar_notu"],
    )


def _talep_kalemi_cevir(sozluk: dict[str, Any]) -> TalepKalemi:
    """Talep kalemi sözlüğünü nesneye çevirir."""
    return TalepKalemi(
        kalem_no=sozluk["kalem_no"],
        malzeme_adi=sozluk["malzeme_adi"],
        miktar=Decimal(sozluk["miktar"]),
        birim=sozluk["birim"],
        kategori=Kategori(sozluk["kategori"]),
        tahmini_birim_fiyat=_decimal_ya_da_none(sozluk["tahmini_birim_fiyat"]),
    )


def _talep_cevir(sozluk: dict[str, Any]) -> Talep:
    """Talep sözlüğünü kalemleri, karar ve iptal bilgisiyle nesneye çevirir."""
    return Talep(
        talep_no=sozluk["talep_no"],
        talep_eden=sozluk["talep_eden"],
        talep_kalemleri=[
            _talep_kalemi_cevir(kalem) for kalem in sozluk["talep_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        durum=TalepDurumu(sozluk["durum"]),
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
        karar_gerekcesi=sozluk["karar_gerekcesi"],
        karar_notu=sozluk["karar_notu"],
        karar_tarihi=_tarih_ya_da_none(sozluk["karar_tarihi"]),
    )


def _teklif_kalemi_cevir(sozluk: dict[str, Any]) -> TeklifKalemi:
    """Teklif kalemi sözlüğünü nesneye çevirir."""
    return TeklifKalemi(
        kalem_no=sozluk["kalem_no"],
        malzeme_adi=sozluk["malzeme_adi"],
        miktar=Decimal(sozluk["miktar"]),
        birim=sozluk["birim"],
        kategori=Kategori(sozluk["kategori"]),
        birim_fiyat=Decimal(sozluk["birim_fiyat"]),
        iskonto_turu=IskontoTuru(sozluk["iskonto_turu"]),
        iskonto_degeri=Decimal(sozluk["iskonto_degeri"]),
        talep_no=sozluk["talep_no"],
        talep_kalem_no=sozluk["talep_kalem_no"],
    )


def _teklif_cevir(sozluk: dict[str, Any]) -> Teklif:
    """Teklif sözlüğünü kalemleri, karar ve iptal bilgisiyle nesneye çevirir."""
    return Teklif(
        teklif_no=sozluk["teklif_no"],
        tedarikci_kodu=sozluk["tedarikci_kodu"],
        teklif_kalemleri=[
            _teklif_kalemi_cevir(kalem) for kalem in sozluk["teklif_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        durum=TeklifDurumu(sozluk["durum"]),
        tedarikci_teklif_no=sozluk["tedarikci_teklif_no"],
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
        karar_gerekcesi=sozluk["karar_gerekcesi"],
        karar_notu=sozluk["karar_notu"],
        karar_tarihi=_tarih_ya_da_none(sozluk["karar_tarihi"]),
    )


def _odeme_cevir(sozluk: dict[str, Any]) -> Odeme:
    """Ödeme sözlüğünü kalemleri ve iptal bilgisiyle nesneye çevirir."""
    return Odeme(
        odeme_no=sozluk["odeme_no"],
        tedarikci_kodu=sozluk["tedarikci_kodu"],
        odeme_yontemi=OdemeYontemi(sozluk["odeme_yontemi"]),
        odeme_kalemleri=[
            OdemeKalemi(
                kalem_no=kalem["kalem_no"],
                fatura_no=kalem["fatura_no"],
                tutar=Decimal(kalem["tutar"]),
            )
            for kalem in sozluk["odeme_kalemleri"]
        ],
        kayit_tarihi=date.fromisoformat(sozluk["kayit_tarihi"]),
        odeme_notu=sozluk["odeme_notu"],
        iptal_bilgisi=_iptal_bilgisi_cevir(sozluk["iptal_bilgisi"]),
    )


def nesneye_cevir(ham_veri: dict[str, Any]) -> dict[str, Any]:
    """JSON'dan okunan sözlüğü servisin verisine (nesnelere) çevirir.

    Giriş kapısı (E70): önce veri sürümü kontrol edilir (E108), sonra
    metinler Decimal'e döner ve iç içe nesneler (ToleransKopyasi,
    IptalBilgisi, MalKabulDagitimi) yeniden kurulur. Her belge türünün
    çevirisi kendi _..._cevir yardımcısındadır (v2a refactoring, E147).

    Args:
        ham_veri: json.load'un döndürdüğü sözlük; anahtarlar veri_surumu,
            sayaclar ve beş belge listesi.

    Returns:
        Aynı anahtarlarla, belgeleri nesne olan sözlük.

    Raises:
        DepolamaError: veri_surumu programınkine eşit değilse (10d); sürüm 1
            dosyayı yukle buraya gelmeden dönüştürür, yani 10d sadece
            bilinmeyen ya da programdan yeni sürümde çıkar.
        KeyError, InvalidOperation, TypeError: Yapı bozuksa; yukle bunları
            DepolamaError'a çevirir (10c).
    """
    if ham_veri["veri_surumu"] != VERI_SURUMU:
        raise DepolamaError(
            f"Veri dosyasının sürümü {ham_veri['veri_surumu']}, "
            f"programın sürümü {VERI_SURUMU}; dosya okunamıyor",
            kod="10d",
        )
    return {
        "veri_surumu": ham_veri["veri_surumu"],
        "sayaclar": ham_veri["sayaclar"],
        "tedarikciler": [_tedarikci_cevir(s) for s in ham_veri["tedarikciler"]],
        "siparisler": [_siparis_cevir(s) for s in ham_veri["siparisler"]],
        "mal_kabuller": [_mal_kabul_cevir(s) for s in ham_veri["mal_kabuller"]],
        "faturalar": [_fatura_cevir(s) for s in ham_veri["faturalar"]],
        "karantina_kararlari": [
            _karantina_karari_cevir(s) for s in ham_veri["karantina_kararlari"]
        ],
        "talepler": [_talep_cevir(s) for s in ham_veri["talepler"]],
        "teklifler": [_teklif_cevir(s) for s in ham_veri["teklifler"]],
        "odemeler": [_odeme_cevir(s) for s in ham_veri["odemeler"]],
    }


def bos_veri_olustur() -> dict[str, Any]:
    """Hiç kayıt yokken veri dosyasının hâlini döndürür (boş şema).

    Boş verinin tek evi: yukle dosya yoksa bunu döndürür, senaryolar test
    dosyasını bununla temizler (E102). Sayaçlar 0 olduğu için ilk numara
    "-0001" olur.

    Returns:
        10 anahtarlı sözlük: veri_surumu, sayaclar (TED, SAS, MKB, FTR,
        TLP, TKL, ODM = 0) ve sekiz boş liste (tedarikciler, siparisler,
        mal_kabuller, faturalar, karantina_kararlari, talepler, teklifler,
        odemeler).
    """
    return {
        "veri_surumu": VERI_SURUMU,
        "sayaclar": {
            "TED": 0,
            "SAS": 0,
            "MKB": 0,
            "FTR": 0,
            "TLP": 0,
            "TKL": 0,
            "ODM": 0,
        },
        "tedarikciler": [],
        "siparisler": [],
        "mal_kabuller": [],
        "faturalar": [],
        "karantina_kararlari": [],
        "talepler": [],
        "teklifler": [],
        "odemeler": [],
    }


def surum_1den_2ye(ham_veri: dict[str, Any]) -> dict[str, Any]:
    """Sürüm 1 veri dosyasını sürüm 2 şekline getirir (v1b, E120, E131).

    Eski veriye dokunmaz, sadece eksikleri ekler: talep, teklif ve ödeme
    listeleri boş, sayaçları 0; her sipariş kalemine dört bağ alanı None
    (talepsiz sipariş). Etiket doğrudan 2 yazılır, VERI_SURUMU'ndan
    alınmaz: bu adım her zaman 1'den 2'ye. Dosyaya yazmaz; ilk kayıtta
    servis dosyayı sürüm 2 olarak yazar.

    Args:
        ham_veri: json.load'un döndürdüğü sürüm 1 sözlüğü.

    Returns:
        Aynı sözlük, sürüm 2 şeklinde.
    """
    ham_veri["veri_surumu"] = 2
    ham_veri["sayaclar"]["TLP"] = 0
    ham_veri["sayaclar"]["TKL"] = 0
    ham_veri["sayaclar"]["ODM"] = 0
    ham_veri["talepler"] = []
    ham_veri["teklifler"] = []
    ham_veri["odemeler"] = []
    for siparis in ham_veri["siparisler"]:
        for siparis_kalemi in siparis["siparis_kalemleri"]:
            siparis_kalemi["talep_no"] = None
            siparis_kalemi["talep_kalem_no"] = None
            siparis_kalemi["teklif_no"] = None
            siparis_kalemi["teklif_kalem_no"] = None
    return ham_veri


def yukle(dosya_yolu: str | Path) -> dict[str, Any]:
    """Veri dosyasını okuyup servisin verisine çevirir.

    Dosya yoksa boş veriyle başlar (ilk açılış, F4). Dosya bozuksa asla
    boş başlamaz, DepolamaError verir; dosyaya dokunulmaz (F2).
    Sürüm 1 dosya önce surum_1den_2ye ile sürüm 2 şekline getirilir
    (E131); v2'de altına "sürüm 2 ise 2'den 3'e" satırı eklenir.

    Args:
        dosya_yolu: Okunacak dosya, ör. "veri.json".

    Returns:
        Servisin verisi (nesneye_cevir'in döndürdüğü sözlük) ya da
        dosya yoksa bos_veri_olustur().

    Raises:
        DepolamaError: JSON okunamazsa (10a), yapısı bozuksa (10c) ya da
            veri sürümü uyumsuzsa (10d).
    """
    try:
        with open(dosya_yolu, encoding="utf-8") as dosya:
            ham_veri = json.load(dosya)
    except FileNotFoundError:
        return bos_veri_olustur()
    except json.JSONDecodeError as hata:
        logger.exception("Veri dosyası okunamadı (JSON bozuk): %s", dosya_yolu)
        raise DepolamaError(
            f"Veri dosyası okunamadı (JSON bozuk): {dosya_yolu}",
            kod="10a",
        ) from hata
    try:
        if ham_veri["veri_surumu"] == 1:
            ham_veri = surum_1den_2ye(ham_veri)
        veri = nesneye_cevir(ham_veri)
    except (KeyError, InvalidOperation, TypeError, ValueError) as hata:
        logger.exception("Veri dosyasının yapısı bozuk: %s", dosya_yolu)
        raise DepolamaError(
            f"Veri dosyasının yapısı bozuk: {dosya_yolu}",
            kod="10c",
        ) from hata
    return veri
