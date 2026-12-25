"""Menünün (ana.py) testleri (pytest): klavye girişi taklit edilerek.

Her test ana menüyü kendi geçici klasöründe (tmp_path) baştan sona
çalıştırır. input yerine sırayla cevap veren sahte bir fonksiyon konur
(monkeypatch), ekrana yazılanlar capsys ile okunur; sonra veri dosyası
yeniden açılıp kaydedilenler kontrol edilir. Menü kayıt tarihini sormaz
(bugündür); fatura tarihi zorunlu sorulur (testlerde geçmiş bir gün,
01.11.2026), diğer tarihler boş Enter ile geçilir (E164, E167). Çalıştırma:
proje klasöründe `pytest -v`.
"""

import builtins
from decimal import Decimal

from satin_alma import ana
from satin_alma.servis import SatinAlmaServisi


class GirdiBitti(Exception):
    """Menü, testte verilen cevaplardan fazla soru sorduğunda atılır."""


def menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler):
    """Ana menüyü verilen cevaplarla çalıştırır; ekran çıktısını ve servisi döndürür.

    input her çağrıldığında listeden sıradaki cevap verilir. Cevaplar
    biterse GirdiBitti atılır (menü beklenenden fazla soru sordu); menü
    kapandığında kullanılmayan cevap kalırsa test kalır (menü beklenenden
    az soru sordu). Böylece soruların sırası da test edilir.

    Args:
        tmp_path: pytest'in geçici klasörü.
        monkeypatch: pytest'in geçici değiştirme aracı (VERI_DOSYASI, input).
        capsys: pytest'in ekran çıktısı yakalayıcısı.
        girdiler: Sırayla verilecek cevaplar; son cevap "0" (çıkış) olmalı.

    Returns:
        (ekran çıktısı, dosyadan yeniden açılmış SatinAlmaServisi) ikilisi.
    """
    veri_dosyasi = tmp_path / "veri.json"
    # Malzeme kartları menüden önce açılır (v2b Malzeme): MLZ-0001 Defter,
    # MLZ-0002 Kalem, MLZ-0003 A4; hepsi adet, SARF.
    hazirlik = SatinAlmaServisi(veri_dosyasi)
    for malzeme_adi in ("Defter", "Kalem", "A4"):
        hazirlik.malzeme_ekle(malzeme_adi, "adet", "SARF")
    monkeypatch.setattr(ana, "VERI_DOSYASI", veri_dosyasi)
    kalan_girdiler = list(girdiler)

    def sahte_input(soru=""):
        if not kalan_girdiler:
            raise GirdiBitti(f"Cevap kalmadı; son soru: {soru!r}")
        return kalan_girdiler.pop(0)

    monkeypatch.setattr(builtins, "input", sahte_input)
    ana.menuyu_baslat()
    cikti = capsys.readouterr().out
    assert kalan_girdiler == []
    return cikti, SatinAlmaServisi(veri_dosyasi)


# Sık kullanılan cevap dizileri: grup + işlem numarası, soruların cevapları,
# sonda "0" (alt menüden ana menüye dönüş; E174)
TED = [
    "1",
    "1",
    "ABC Kırtasiye",
    "",
    "1234567890",
    "",
    "0",
]  # 1-1 Tedarikçi ekle → TED-0001
TED2 = ["1", "1", "XYZ Ltd", "", "4840847211", "", "0"]  # 1-1 Tedarikçi ekle → TED-0002
TALEP = [
    "2",
    "1",
    "Muhasebe",
    "MLZ-0001",
    "",
    "10",
    "12,5",
    "",
    "",
    "0",
]  # 2-1 Talep aç → TLP-0001 (tahmini fiyat, istenen tarih boş, bitir)
TALEP_ONAY = ["2", "2", "TLP-0001", "0"]  # 2-2 Talep onayla


def test_menu_alt_menuler_ve_cikis(tmp_path, monkeypatch, capsys):
    """Ana menü sadece grupları yazar; grup seçilince alt menü açılır (E174).

    Geçersiz seçim iki katta da uyarır; alt menüde 0 ana menüye, ana
    menüde 0 çıkışa gider.
    """
    girdiler = ["99", "2", "99", "0", "6", "0", "0"]
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "— Ana menü —" in cikti
    assert " 6 - Listeler" in cikti
    assert "— Satın alma —" in cikti
    assert "11 - Talep iptal" in cikti
    assert " 0 - Ana menüye dön" in cikti
    assert " 5 - Vadesi geçen faturalar (yaşlandırma)" in cikti
    assert cikti.count("Hata: Geçersiz seçim.") == 2
    assert cikti.rstrip().endswith("Çıkış yapılıyor...")


def test_uctan_uca_menu_talep_teklif_siparis_fatura_odeme(
    tmp_path, monkeypatch, capsys
):
    """Uçtan uca menüden talepten ödemeye (J6 kalıbı).

    Talep → iki teklif (biri reddedilir) → tekliften sipariş → mal kabul
    → fatura → kısmi + kalan ödeme.
    """
    girdiler = (
        TED
        + TED2
        + TALEP
        + TALEP_ONAY
        # 4 teklif kaydet: TED-0001, teklif no, talep TLP-0001, miktar 10,
        # fiyat 100, iskonto yok, ek kalem yok
        + ["2", "4", "TED-0001", "T-55", "", "", "TLP-0001", "10", "100", "", "", "0"]
        # 4 ikinci tedarikçi teklifi, pahalı
        + ["2", "4", "TED-0002", "", "", "", "TLP-0001", "10", "120", "", "", "0"]
        # 5 pahalı teklifi reddet
        + ["2", "5", "TKL-0002", "1", "", "0"]
        # 8 tekliften sipariş
        + ["2", "7", "TKL-0001", "0"]
        # 9 onay
        + ["2", "8", "SAS-0001", "0"]
        # 10 mal kabul: tır kapıda, gelen 10, yanlış ürün yok
        + ["3", "1", "SAS-0001", "", "", "", "10", "", "0"]
        # 11 fatura: no, miktar 10, fiyat 100, iskonto yok
        + [
            "4",
            "1",
            "SAS-0001",
            "F-1001",
            "",
            "01.11.2026",
            "",
            "10",
            "100",
            "",
            "",
            "0",
        ]
        # 20 ödeme bekleyenler
        + ["6", "4", "0"]
        # 16 ödeme: tedarikçi, kısmi 400, bitir, yöntem 1, not yok
        + ["4", "5", "TED-0001", "FTR-0001", "400", "", "1", "", "0"]
        # 16 kalan 600
        + ["4", "5", "TED-0001", "FTR-0001", "600", "", "2", "kalan", "0"]
        + ["6", "4", "0", "0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Talep açıldı: TLP-0001" in cikti
    assert "Teklif kaydedildi: TKL-0001 · ACIK · toplam 1000.00" in cikti
    assert "Teklif reddedildi: TKL-0002" in cikti
    assert (
        "Sipariş açıldı: SAS-0001 · TASLAK · toplam 1000.00 · teklif TKL-0001" in cikti
    )
    assert "Fatura kaydedildi: FTR-0001 · ONAYLANDI" in cikti
    assert "FTR-0001 · TED-0001 · toplam 1000.00 · kalan 1000.00" in cikti
    assert "FTR-0001: ödenen 400 · kalan 600.00" in cikti
    assert "Ödeme kaydedildi: ODM-0002 · NAKIT · toplam 600" in cikti
    assert cikti.rstrip().endswith("Çıkış yapılıyor...")
    assert "Ödeme bekleyen fatura yok." in cikti
    k = servis.siparis_bul("SAS-0001").siparis_kalemleri[0]
    assert (k.malzeme_adi, k.talep_no, k.teklif_no) == (
        "Defter",
        "TLP-0001",
        "TKL-0001",
    )
    assert servis.fatura_kalan_borc("FTR-0001") == 0


def test_menu_siparis_talepten_ve_ek_kalem(tmp_path, monkeypatch, capsys):
    """Sipariş ekranı: talepten kalem (iskontolu) + talepte olmayan ek kalem."""
    girdiler = (
        TED
        + TALEP
        + TALEP_ONAY
        # 7 sipariş: tedarikçi, talep, miktar 6, fiyat 12, iskonto ORAN 5;
        # ek kalem Kalem
        + [
            "2",
            "6",
            "TED-0001",
            "TLP-0001",
            "6",
            "12",
            "ORAN",
            "5",
            "MLZ-0002",
            "",
            "3",
            "2",
            "",
            "",
            "0",
        ]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    sp = servis.siparis_bul("SAS-0001")
    assert [k.malzeme_adi for k in sp.siparis_kalemleri] == ["Defter", "Kalem"]
    assert sp.siparis_kalemleri[0].iskonto_degeri == Decimal("5")
    assert sp.siparis_kalemleri[1].talep_no is None


def test_menu_hata_yollari(tmp_path, monkeypatch, capsys):
    """Hata yolları: 17a alan ve 18a numara tekrar sorulur.

    20d, 20g, 20c, 22a, 18b ana menüye döner.
    """
    girdiler = (
        TED
        # talep: önce boş talep eden (17a) → tekrar sorulur
        + [
            "2",
            "1",
            " ",
            "MLZ-0001",
            "",
            "10",
            "",
            "",
            "",
            "Muhasebe",
            "MLZ-0001",
            "",
            "10",
            "",
            "",
            "",
            "0",
        ]
        # onaysız talepten sipariş → 20d ana menüye
        + ["2", "6", "TED-0001", "TLP-0001", "5", "12", "", "", "0"]
        + TALEP_ONAY
        # talep no yanlış (18a) → tekrar; miktar 11 > 10 → 20g ana menü
        + ["2", "6", "TED-0001", "TLP-9999", "TLP-0001", "11", "12", "", "", "0"]
        # doğru sipariş
        + ["2", "6", "TED-0001", "TLP-0001", "10", "12", "", "", "0"]
        # aynı talep kalemiyle ikinci sipariş → 20c
        + ["2", "6", "TED-0001", "TLP-0001", "1", "12", "", "", "0"]
        # talebi iptal etmeye çalış → 22a
        + ["2", "11", "TLP-0001", "3", "", "0"]
        # talebi yeniden onayla → 18b
        + ["2", "2", "TLP-0001", "0"]
        # ödeme bekleyen yok
        + ["6", "4", "0"]
        # ödeme: fatura yok → mesaj ve dönüş
        + ["4", "5", "TED-0001", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Talep eden boş olamaz" in cikti
    assert "sadece iptal edilmemiş ONAYLANDI talebe bağlanılır" in cikti
    assert "Hata: Talep bulunamadı: TLP-9999" in cikti
    assert "talep miktarından (10) büyük olamaz" in cikti
    assert "talep kalemi zaten SAS-0001 siparişine bağlı" in cikti
    assert "talebe bağlı aktif sipariş var (SAS-0001)" in cikti
    assert "sadece iptal edilmemiş TASLAK talep onaylanır" in cikti
    assert "Ödeme bekleyen fatura yok." in cikti
    assert "Bu tedarikçinin ödeme bekleyen faturası yok." in cikti
    assert list(servis.siparisler) == ["SAS-0001"]


def test_menu_odeme_hatalari_ve_iptaller(tmp_path, monkeypatch, capsys):
    """Ödeme hataları ve zincir tersten iptaller.

    23e tutar tekrar sorulur; 9c, 12a, 24b; iptal sırası ödeme → fatura
    → mal kabul → sipariş.
    """
    girdiler = (
        TED
        + TED2
        + ["2", "6", "TED-0001", "", "MLZ-0003", "", "10", "100", "", "", "0"]
        + ["2", "8", "SAS-0001", "0"]
        + ["3", "1", "SAS-0001", "", "", "", "10", "", "0"]
        + ["4", "1", "SAS-0001", "F-1", "", "01.11.2026", "", "10", "100", "", "", "0"]
        # ödeme: kalan borcu aşan tutar (23e) → tekrar; yanlış yöntem yok
        # (seçenek); sonra doğru 300
        + [
            "4",
            "5",
            "TED-0001",
            "FTR-0001",
            "2000",
            "",
            "1",
            "",
            "FTR-0001",
            "300",
            "",
            "1",
            "",
            "0",
        ]
        # başka tedarikçi adına ödeme → o tedarikçinin bekleyeni yok
        + ["4", "5", "TED-0002", "0"]
        # faturayı iptal etmeye çalış → 9c
        + ["4", "7", "FTR-0001", "1", "", "0"]
        # ödemeyi iptal et: önce DIGER notsuz (12a) → tekrar
        + ["4", "6", "ODM-0001", "5", "", "2", "", "0"]
        # tekrar iptal → 24b
        + ["4", "6", "ODM-0001", "1", "", "0"]
        # şimdi fatura iptal olur, sonra mal kabul, sipariş
        + ["4", "7", "FTR-0001", "1", "", "0"]
        + ["3", "3", "MKB-0001", "1", "", "0"]
        + ["2", "9", "SAS-0001", "1", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "kalan borcu (1000.00) aşıyor" in cikti
    assert "Ödeme kaydedildi: ODM-0001" in cikti
    assert "Bu tedarikçinin ödeme bekleyen faturası yok." in cikti
    assert "faturanın aktif ödemesi var" in cikti
    assert "DIGER seçildiğinde açıklama notu zorunlu" in cikti
    assert "ödeme zaten iptal edilmiş" in cikti
    assert "Fatura iptal edildi: FTR-0001" in cikti
    assert "Sipariş iptal edildi: SAS-0001" in cikti
    assert servis.odeme_bul("ODM-0001").iptal_bilgisi.iptal_edildi
    assert servis.siparis_bul("SAS-0001").iptal_bilgisi.iptal_edildi


def test_menu_teklif_iptal_ve_talep_iptal_ve_hatalar(tmp_path, monkeypatch, capsys):
    """Teklif hataları, sonra zincir tersten teklif ve talep iptali.

    19a tedarikçi tekrar sorulur; 22b, 21b, 20b, 22c ana menüye döner.
    """
    girdiler = (
        TED
        + TALEP
        + TALEP_ONAY
        # teklif: önce yanlış tedarikçi (19a) → tedarikçi ve kalemler tekrar
        + [
            "2",
            "4",
            "TED-9",
            "",
            "",
            "",
            "TLP-0001",
            "10",
            "50",
            "",
            "",
            "TED-0001",
            "TLP-0001",
            "10",
            "50",
            "",
            "",
            "0",
        ]
        # talepsiz teklif, iki kalem aynı talepten değil: bağsız, iskonto TUTAR 1
        + [
            "2",
            "4",
            "TED-0001",
            "",
            "",
            "",
            "",
            "MLZ-0002",
            "",
            "3",
            "2",
            "TUTAR",
            "1",
            "",
            "0",
        ]
        + ["2", "7", "TKL-0001", "0"]
        # teklifi iptal → 22b
        + ["2", "10", "TKL-0001", "1", "", "0"]
        # siparişe dönüşmüş teklifi reddet → 21b
        + ["2", "5", "TKL-0001", "1", "", "0"]
        # tekliften yeniden sipariş → 20b
        + ["2", "7", "TKL-0001", "0"]
        # bağsız teklifi iptal et
        + ["2", "10", "TKL-0002", "3", "", "0"]
        + ["2", "10", "TKL-0002", "3", "", "0"]
        + ["2", "9", "SAS-0001", "1", "", "0"]
        + ["2", "10", "TKL-0001", "1", "", "0"]
        + ["2", "11", "TLP-0001", "3", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Hata: Tedarikçi bulunamadı: TED-9" in cikti
    assert "Teklif kaydedildi: TKL-0001" in cikti
    assert "Teklif kaydedildi: TKL-0002 · ACIK · toplam 3.00" in cikti
    assert "teklife bağlı aktif sipariş var" in cikti
    assert "teklif siparişe dönüşmüş" in cikti
    assert "teklif zaten siparişe dönüşmüş" in cikti
    assert "teklif zaten iptal edilmiş" in cikti
    assert "Talep iptal edildi: TLP-0001" in cikti
    assert servis.talep_bul("TLP-0001").iptal_bilgisi.iptal_edildi


def test_menu_talep_reddet(tmp_path, monkeypatch, capsys):
    """Talep reddi: DIGER notsuz (7c) gerekçe tekrar sorulur.

    Reddedilen talep yeniden reddedilmez (18b).
    """
    girdiler = (
        TALEP
        + ["2", "3", "TLP-0001", "4", "", "1", "", "0"]
        + ["2", "3", "TLP-0001", "1", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "DIGER seçildiğinde açıklama notu zorunlu" in cikti
    assert "Talep reddedildi: TLP-0001" in cikti
    assert "sadece iptal edilmemiş TASLAK talep reddedilir" in cikti
    assert servis.talep_bul("TLP-0001").karar_gerekcesi == "BUTCE_YOK"


def test_menu_v1a_akisi_bozulmadi(tmp_path, monkeypatch, capsys):
    """v1a akışı yeni menü numaralarıyla çalışır.

    Fatura önce gelir, mal kabulde eşleşir (R2), serbest bırak, karantina
    İADE.
    """
    girdiler = (
        TED
        + ["2", "6", "TED-0001", "", "MLZ-0003", "", "10", "100", "", "", "0"]
        + ["2", "8", "SAS-0001", "0"]
        + [
            "4",
            "1",
            "SAS-0001",
            "F-1",
            "",
            "01.11.2026",
            "",
            "10",
            "120",
            "",
            "",
            "0",
        ]  # mal yok
        + ["6", "1", "0"]
        + ["3", "1", "SAS-0001", "H", "", "", "15", "", "0"]  # tır gitti, 15 geldi
        + ["6", "2", "3", "0"]
        + ["4", "2", "FTR-0001", "0"]
        + ["4", "3", "FTR-0001", "1", "", "0"]
        + ["3", "2", "MKB-0001", "10", "1", "2", "1", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Mal kabul bekleniyor" in cikti
    assert "FTR-0001 · SAS-0001" in cikti
    assert "Bekleyen fatura eşleşti: FTR-0001 · BLOKE" in cikti
    assert "FIYAT_YUKSEK" in cikti
    assert "Fatura serbest bırakıldı: FTR-0001" in cikti
    assert "Karar kaydedildi: MKB-0001 kalem 10" in cikti
    assert servis.fatura_bul("FTR-0001").durum == "SERBEST"


# Talepsiz sipariş → onay → tam mal kabul → fatura (FTR-0001, 1000, ONAYLANDI)
FATURALI_SIPARIS = (
    ["2", "6", "TED-0001", "", "MLZ-0003", "", "10", "100", "", "", "0"]
    + ["2", "8", "SAS-0001", "0"]
    + ["3", "1", "SAS-0001", "", "", "", "10", "", "0"]
    + ["4", "1", "SAS-0001", "F-1001", "", "01.11.2026", "", "10", "100", "", "", "0"]
)


def test_menu_bos_enter_ile_vazgecilir(tmp_path, monkeypatch, capsys):
    """E132 bulgu 1: numara sorusunda boş Enter ana menüye döndürür.

    Hiçbir şey kaydedilmez.
    """
    girdiler = (
        TED
        # 22 fatura iptal: fatura yok, boş Enter → ana menü
        + ["4", "7", "", "0"]
        # 7 sipariş: tedarikçi sorusunda boş Enter → ana menü
        + ["2", "6", "", "0"]
        # 9 sipariş onayla: önce olmayan numara, sonra boş Enter
        + ["2", "8", "SAS-0099", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert cikti.count("Menüye dönülüyor.") == 3
    assert "Hata: Sipariş bulunamadı: SAS-0099 (vazgeçmek için boş Enter)" in cikti
    assert servis.sayaclar["SAS"] == 0


def test_menu_belge_numarasi_kucuk_harfle(tmp_path, monkeypatch, capsys):
    """E132 bulgu 4: belge ve tedarikçi numarası küçük harfle de bulunur."""
    girdiler = (
        TED
        + TALEP
        + ["2", "2", "tlp-0001", "0"]
        + ["2", "6", "ted-0001", "tlp-0001", "10", "12", "", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Talep onaylandı: TLP-0001" in cikti
    assert "Sipariş açıldı: SAS-0001" in cikti
    assert servis.siparis_bul("SAS-0001").tedarikci_kodu == "TED-0001"


def test_menu_hata_oneki_ve_tutar_bicimi(tmp_path, monkeypatch, capsys):
    """E132 bulgu 2 ve 5: hata satırı "Hata: " ile başlar.

    Tutar hatası doğru biçimi gösterir.
    """
    girdiler = (
        ["99"]
        # 1 talep: miktar "120.00" geçersiz, sonra "10"
        + [
            "2",
            "1",
            "Muhasebe",
            "MLZ-0001",
            "",
            "120.00",
            "10",
            "",
            "",
            "",
            "0",
        ]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Hata: Geçersiz seçim." in cikti
    assert "Hata: Geçersiz tutar: 120.00 (örnek: 120,50 ya da 1.250,50)" in cikti
    assert "Talep açıldı: TLP-0001" in cikti


def test_menu_odemede_fatura_numarasi_aninda_kontrol(tmp_path, monkeypatch, capsys):
    """E132 bulgu 6: olmayan fatura numarası yazıldığı an reddedilir.

    Tutar sorulmaz; doğru numarayla ödeme kaydedilir.
    """
    girdiler = (
        TED
        + FATURALI_SIPARIS
        # 16 ödeme: "12" yok → hemen hata, aynı soru; küçük harfle doğru fatura
        + ["4", "5", "TED-0001", "12", "ftr-0001", "400", "", "1", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Hata: Fatura bulunamadı: 12" in cikti
    assert "Ödeme kaydedildi: ODM-0001 · HAVALE_EFT · toplam 400" in cikti
    assert servis.fatura_kalan_borc("FTR-0001") == Decimal("600")


def test_menu_yaslandirma_listesi(tmp_path, monkeypatch, capsys):
    """E167 — 27 yaşlandırma: 01.11.2026 tarihli, 30 gün vadeli faturanın
    vadesi 01.12.2026; bugün ondan sonra olduğu için satır "!" ile uyarır."""
    girdiler = TED + FATURALI_SIPARIS + ["6", "5", "0", "0"]
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "! FTR-0001 · SAS-0001 · vade 01.12.2026" in cikti
    assert servis.fatura_bul("FTR-0001").vade_gun == 30


def test_menu_gecersiz_tarih_tekrar_sorar(tmp_path, monkeypatch, capsys):
    """28a — takvimde olmayan ya da yanlış biçimli tarih aynı soruyu tekrar
    sordurur; fatura tarihi boş geçilemez (varsayılanı yok, E156)."""
    girdiler = (
        TED
        + ["2", "6", "TED-0001", "", "MLZ-0003", "", "10", "100", "", "", "0"]
        + ["2", "8", "SAS-0001", "0"]
        + [
            "4",
            "1",
            "SAS-0001",
            "F-1",
            "",
            "31.02.2026",
            "2026-11-01",
            "",
            "01.11.2026",
            "45",
            "10",
            "100",
            "",
            "",
            "0",
        ]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Hata: Geçersiz tarih: 31.02.2026 (örnek: 05.12.2026)" in cikti
    assert "Hata: Geçersiz tarih: 2026-11-01 (örnek: 05.12.2026)" in cikti
    fatura = servis.fatura_bul("FTR-0001")
    assert fatura.belge_tarihi.isoformat() == "2026-11-01"
    assert fatura.vade_gun == 45


def test_menu_tedarikci_ekle_vkn_hatasi_ve_benzer_ad(tmp_path, monkeypatch, capsys):
    """E173 — geçersiz VKN (1c) bilgileri yeniden sordurur; benzer adda "H"
    vazgeçer, "E" ekler; aynı VKN (1d) alt menüde hata olarak görünür."""
    girdiler = (
        TED
        # benzer ad, H → vazgeçilir
        + ["1", "1", "abc kırtasiye.", "", "4840847211", "", "H", "0"]
        # geçersiz VKN (1c) → tekrar; benzer ad, E → eklenir
        + ["1", "1", "XYZ Ltd", "", "4840847212", "", "XYZ Ltd", "", "4840847211", ""]
        + ["0"]
        # aynı VKN başka adla → 1d
        + ["1", "1", "Başka Ad", "", "1234567890", "", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Uyarı: benzer adlı tedarikçi var:" in cikti
    assert "Menüye dönülüyor." in cikti
    assert "kontrol hanesi tutmuyor" in cikti
    assert "Tedarikçi eklendi: TED-0002" in cikti
    assert "zaten TED-0001 (ABC Kırtasiye) kartında kayıtlı" in cikti
    assert list(servis.tedarikciler) == ["TED-0001", "TED-0002"]
    assert servis.tedarikciler["TED-0002"].vkn == "4840847211"


def test_menu_ana_veri_karti_guncelle_irtibat_durum(tmp_path, monkeypatch, capsys):
    """E173 — Ana veri ekranları: kart güncellenir (geçersiz VKN tekrar
    sorulur), irtibat kişisi eklenir (hatalı e-posta tekrar sorulur), kart
    bloke edilir; bloke tedarikçiye sipariş açılamaz (2h); kart ve liste
    yeni alanları gösterir."""
    girdiler = (
        TED
        # 1-3 güncelle: geçersiz VKN (1c) → bütün alanlar tekrar sorulur;
        # ikinci turda firma adı ve vade 45, ad ve VKN aynı kalır
        + ["1", "3", "TED-0001", "", "ABC Ltd. Şti.", "1234567891", ""]
        + ["", "ABC Ltd. Şti.", "", "45", "0"]
        # 1-4 irtibat: hatalı e-posta (1g) → tekrar
        + ["1", "4", "TED-0001", "Ayşe", "Yılmaz", "", "ayse.abc"]
        + ["Ayşe", "Yılmaz", "0212 555 00 00", "ayse@abc.com.tr", "0"]
        # 1-5 durum: Bloke (1), gerekçe Kalite sorunu (1), not yok
        + ["1", "5", "TED-0001", "1", "1", "", "0"]
        # 2-6 sipariş: bloke tedarikçi → 2h, alt menüde hata
        + ["2", "6", "TED-0001", "", "MLZ-0003", "", "10", "100", "", ""]
        + ["0"]
        # 1-2 kart, 1-6 liste
        + ["1", "2", "TED-0001", "6", "0"]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "kontrol hanesi tutmuyor" in cikti
    assert "Kart güncellendi: TED-0001" in cikti
    assert "E-posta biçimi hatalı" in cikti
    assert "İrtibat kişisi eklendi: TED-0001" in cikti
    assert "Durum değişti: TED-0001 · Bloke" in cikti
    assert "TED-0001 (ABC Kırtasiye) bloke; bu işlem yapılamaz" in cikti
    assert "Durum gerekçesi: Kalite sorunu" in cikti
    assert "İrtibat: Ayşe Yılmaz · 0212 555 00 00 · ayse@abc.com.tr" in cikti
    assert "TED-0001 · ABC Kırtasiye · Bloke · VKN 1234567890" in cikti
    tedarikci = servis.tedarikci_bul("TED-0001")
    assert (tedarikci.firma_adi, tedarikci.vade_gun) == ("ABC Ltd. Şti.", 45)
    assert servis.siparisler == {}


def test_menu_malzeme_ekle_kart_guncelle_liste(tmp_path, monkeypatch, capsys):
    """v2b Malzeme — Ana veri 7-10: kart açılır (ek birimle), gösterilir,
    güncellenir, listelenir; benzer adda "H" vazgeçirir."""
    girdiler = [
        "1",
        "7",
        "Silgi",
        "Adet",
        "1",
        "",
        "koli",
        "12",
        "",
        # benzer ad: "defter." MLZ-0001 Defter'e benzer → H → vazgeç
        "7",
        "defter.",
        "adet",
        "1",
        "",
        "",
        "H",
        "8",
        "MLZ-0004",
        "9",
        "MLZ-0004",
        "Büyük Silgi",
        "",
        "H",
        "",
        "H",
        "10",
        "0",
        "0",
    ]
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Malzeme eklendi: MLZ-0004" in cikti
    assert "Uyarı: benzer adlı malzeme var:" in cikti
    assert "Menüye dönülüyor." in cikti
    assert "1 koli = 12 adet" in cikti
    assert "Kart güncellendi: MLZ-0004" in cikti
    assert "MLZ-0004 · Büyük Silgi · adet · Sarf malzemesi" in cikti
    malzeme = servis.malzeme_bul("MLZ-0004")
    assert malzeme.malzeme_adi == "Büyük Silgi"
    assert malzeme.birim_donusumleri == {"koli": Decimal("12")}
    assert len(servis.malzemeler) == 4


def test_menu_kalem_girisinde_kod_ve_birim_aninda_kontrol_y_kisayolu(
    tmp_path, monkeypatch, capsys
):
    """Kalem girişinde kayıtsız kod ve kartta olmayan birim hemen tekrar
    sorulur; "Y" ile yeni malzeme açılıp kaleme gelir (E65 kalıbı)."""
    girdiler = (
        TED
        + [
            "2",
            "6",
            "TED-0001",
            "",
            "MLZ-9999",
            "Y",
            "Silgi",
            "adet",
            "1",
            "",
            "",
            "koli",
            "",
            "5",
            "2",
            "",
            "",
            "0",
        ]
        + ["0"]
    )
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Hata: Malzeme bulunamadı: MLZ-9999" in cikti
    assert "Malzeme eklendi: MLZ-0004" in cikti
    assert "Hata: Birim adet olabilir: koli" in cikti
    kalem = servis.siparis_bul("SAS-0001").siparis_kalemleri[0]
    assert (kalem.malzeme_kodu, kalem.malzeme_adi, kalem.birim) == (
        "MLZ-0004",
        "Silgi",
        "adet",
    )


def test_menu_altin_10_yeni_malzemeden_vazgecince_ilk_kalem_durur(
    tmp_path, monkeypatch, capsys
):
    """İkinci kalemde "Y" → benzer ad → "H": sadece kod sorusuna dönülür."""
    ilk_kalem = ["MLZ-0001", "", "10", "5", ""]
    vazgecis = ["Y", "defter.", "adet", "1", "", "", "H"]
    girdiler = [*TED, "2", "6", "TED-0001", "", *ilk_kalem, *vazgecis, "", "0", "0"]
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    assert "Yeni malzeme eklenmedi." in cikti
    kalemler = servis.siparis_bul("SAS-0001").siparis_kalemleri
    assert [kalem.malzeme_kodu for kalem in kalemler] == ["MLZ-0001"]


def test_menu_tedarikci_ve_malzeme_toleransi(tmp_path, monkeypatch, capsys):
    """Ana veri 11-12: sınırlar ve anlaşma notu karta yazılır."""
    bos_yedi = [""] * 7
    girdiler = [
        *TED[:-1],
        *["11", "TED-0001", "8", *bos_yedi, "2026 sözleşmesi"],
        *["12", "MLZ-0001", "1", *bos_yedi, ""],
        *["8", "MLZ-0001", "0", "0"],
    ]
    cikti, servis = menuyu_calistir(tmp_path, monkeypatch, capsys, girdiler)
    tedarikci_toleransi = servis.tedarikci_bul("TED-0001").ozel_tolerans
    assert tedarikci_toleransi.fiyat_ust_yuzde == Decimal("8")
    assert tedarikci_toleransi.anlasma_notu == "2026 sözleşmesi"
    assert "Fiyat üst sınırı, yüzde: 1" in cikti
