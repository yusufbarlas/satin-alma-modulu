"""Servislerin ortak verisi: bellekteki belgeler, kaydetme ve numara verme.

Her servis aynı OrtakVeri nesnesini alır ve belgelere onun üzerinden
ulaşır. Sözlükler ayrıca saklanmaz: kayıt hata verince _yukle sözlükleri
yenisiyle değiştirir (B4), saklanan eski sözlük geride kalırdı (E179).
"""

from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import TypeVar

from satin_alma.ayarlar import OLAY_DOSYASI_ADI
from satin_alma.depolama import kaydet, yukle
from satin_alma.hatalar import DepolamaError, KayitBulunamadiError
from satin_alma.modeller import (
    Fatura,
    FaturaDurumu,
    KarantinaKarari,
    MalKabul,
    Malzeme,
    Odeme,
    Siparis,
    Talep,
    Tedarikci,
    Teklif,
)
from satin_alma.olaylar import DurumOzeti, olaylari_bul, olaylari_yaz
from satin_alma.tarihler import gercek_saat, yerel_gun

# kayit_bul hangi sözlükte ararsa o belge türünü döndürür (Siparis, Fatura...).
T = TypeVar("T")

# Saat: çağrılınca zaman dilimli şu anı döndüren fonksiyon (E157).
Saat = Callable[[], datetime]

# kayit_bul'un hata mesajında kullanılan belge türü adları (E132):
# (servisteki sözlüğün adı, ekranda görünen tür).
BELGE_TURLERI = (
    ("tedarikciler", "Tedarikçi"),
    ("talepler", "Talep"),
    ("teklifler", "Teklif"),
    ("siparisler", "Sipariş"),
    ("mal_kabuller", "Mal kabul"),
    ("faturalar", "Fatura"),
    ("odemeler", "Ödeme"),
    ("malzemeler", "Malzeme"),
)


class OrtakVeri:
    """Bütün servislerin paylaştığı veri: belgeler, sayaçlar, saat, kayıt.

    Belgeler numarayla anahtarlı sözlüklerde tutulur (ör. "SAS-0001" →
    Siparis). İş kuralı içermez; kuralları servisler uygular.
    """

    def __init__(self, dosya_yolu: str | Path, saat: Saat = gercek_saat) -> None:
        """Veri dosyasını açar ve belgeleri sözlüklere yerleştirir.

        Saat dışarıdan verilir (bağımlılık enjeksiyonu, E157): programda
        gerçek saat, testlerde SabitSaat. Her işlem saati bir kez okur
        (simdi); o işlemdeki kayıt tarihi ve olay zamanı bu tek andan türer.

        Args:
            dosya_yolu: Veri dosyasının yolu (programda VERI_DOSYASI,
                testlerde tmp_path altındaki geçici dosya).
            saat: Çağrılınca zaman dilimli şu anı (UTC) döndüren fonksiyon.

        Raises:
            DepolamaError: Dosya bozuksa ya da sürümü uyumsuzsa (10a, 10c).
        """
        self.dosya_yolu = dosya_yolu
        self.saat = saat
        self.olay_dosyasi = Path(dosya_yolu).with_name(OLAY_DOSYASI_ADI)
        self._yukle()

    def bugun(self) -> date:
        """Saatin şu anki gününü yerel saat diliminde döndürür.

        Menünün "Enter = bugün" varsayılanı içindir (E164).

        Returns:
            SAAT_DILIMI'ndeki bugünün tarihi.
        """
        return yerel_gun(self.saat())

    def _yukle(self) -> None:
        """Veri dosyasını okur ve belgeleri sözlüklere yerleştirir.

        __init__ açılışta, kaydet kayıt hata verince çağırır (B4): bellek
        dosyanın son sağlam hâline döner. Dosya yoksa boş veriyle başlar.

        Raises:
            DepolamaError: Dosya bozuksa ya da sürümü uyumsuzsa (10a, 10c).
        """
        veri = yukle(self.dosya_yolu)

        self.veri_surumu: int = veri["veri_surumu"]
        self.sayaclar: dict[str, int] = veri["sayaclar"]
        self.karantina_kararlari: list[KarantinaKarari] = veri["karantina_kararlari"]

        self.tedarikciler: dict[str, Tedarikci] = {}
        for tedarikci in veri["tedarikciler"]:
            self.tedarikciler[tedarikci.tedarikci_kodu] = tedarikci

        self.siparisler: dict[str, Siparis] = {}
        for siparis in veri["siparisler"]:
            self.siparisler[siparis.siparis_no] = siparis

        self.mal_kabuller: dict[str, MalKabul] = {}
        for mal_kabul in veri["mal_kabuller"]:
            self.mal_kabuller[mal_kabul.mal_kabul_no] = mal_kabul

        self.faturalar: dict[str, Fatura] = {}
        for fatura in veri["faturalar"]:
            self.faturalar[fatura.fatura_no] = fatura

        self.talepler: dict[str, Talep] = {}
        for talep in veri["talepler"]:
            self.talepler[talep.talep_no] = talep

        self.teklifler: dict[str, Teklif] = {}
        for teklif in veri["teklifler"]:
            self.teklifler[teklif.teklif_no] = teklif

        self.odemeler: dict[str, Odeme] = {}
        for odeme in veri["odemeler"]:
            self.odemeler[odeme.odeme_no] = odeme

        self.malzemeler: dict[str, Malzeme] = {}
        for malzeme in veri["malzemeler"]:
            self.malzemeler[malzeme.malzeme_kodu] = malzeme

        self._son_ozet = self._durum_ozeti()

    def kaydet(self, simdi: datetime) -> None:
        """Bellekteki bütün veriyi dosyaya yazar.

        Sözlükler listeye çevrilir, depolama.kaydet çağrılır; kayıt başarılıysa
        önceki durum özetiyle farklar olaylar.jsonl'a yazılır (E143). Her başarılı
        işlemin son adımıdır (E61, E91). Yazma hata verirse bellek dosyadan
        yeniden yüklenir, sonra hata yukarı iletilir (B4): bellekte dosyada
        olmayan bir "hayalet" belge ya da artmış sayaç kalmaz. Dosyanın son
        sağlam hâlini güvenli yazma korur (B3).

        Args:
            simdi: İşlemin anı; olay zamanı olarak yazılır (E157).

        Raises:
            DepolamaError: Dosya yazılamazsa (10b).
        """
        veri = {
            "veri_surumu": self.veri_surumu,
            "sayaclar": self.sayaclar,
            "tedarikciler": list(self.tedarikciler.values()),
            "siparisler": list(self.siparisler.values()),
            "mal_kabuller": list(self.mal_kabuller.values()),
            "faturalar": list(self.faturalar.values()),
            "karantina_kararlari": self.karantina_kararlari,
            "talepler": list(self.talepler.values()),
            "teklifler": list(self.teklifler.values()),
            "odemeler": list(self.odemeler.values()),
            "malzemeler": list(self.malzemeler.values()),
        }
        try:
            kaydet(veri, self.dosya_yolu)
        except DepolamaError:
            self._yukle()
            raise
        simdiki = self._durum_ozeti()
        olaylari_yaz(self.olay_dosyasi, olaylari_bul(self._son_ozet, simdiki), simdi)
        self._son_ozet = simdiki

    def _durum_ozeti(self) -> DurumOzeti:
        """Bütün belgelerin durumunu ve iptal bilgisini tek sözlükte toplar.

        kaydet bir önceki özetle karşılaştırıp olayları bulur (E143);
        hangi metot neyi değiştirdiyse hepsi yakalanır.

        Returns:
            (belge türü, belge no) → (durum ya da None, iptal edildi mi).
        """
        ozet: DurumOzeti = {}
        for tedarikci_kodu, tedarikci in self.tedarikciler.items():
            ozet[("tedarikci", tedarikci_kodu)] = (tedarikci.durum, False)
        for malzeme_kodu in self.malzemeler:
            ozet[("malzeme", malzeme_kodu)] = (None, False)
        for no, talep in self.talepler.items():
            ozet[("talep", no)] = (talep.durum, talep.iptal_bilgisi.iptal_edildi)
        for no, teklif in self.teklifler.items():
            ozet[("teklif", no)] = (teklif.durum, teklif.iptal_bilgisi.iptal_edildi)
        for no, siparis in self.siparisler.items():
            ozet[("siparis", no)] = (
                siparis.durum,
                siparis.iptal_bilgisi.iptal_edildi,
            )
        for no, mal_kabul in self.mal_kabuller.items():
            ozet[("mal_kabul", no)] = (None, mal_kabul.iptal_bilgisi.iptal_edildi)
        for no, fatura in self.faturalar.items():
            ozet[("fatura", no)] = (fatura.durum, fatura.iptal_bilgisi.iptal_edildi)
        for no, odeme in self.odemeler.items():
            ozet[("odeme", no)] = (None, odeme.iptal_bilgisi.iptal_edildi)
        return ozet

    def numara_ver(self, onek: str) -> str:
        """Önekin sayacını bir artırır ve sıradaki belge numarasını döndürür.

        Sayaç önce artar, sonra numara üretilir (sayaç 0 ise ilk numara
        "SAS-0001"). Dosyaya yazmaz; işlemi yapan metot sonunda kaydet'i
        çağırır.

        Args:
            onek: "TED", "SAS", "MKB" ya da "FTR".

        Returns:
            "SAS-0002" biçiminde numara.
        """
        self.sayaclar[onek] += 1
        return f"{onek}-{self.sayaclar[onek]:04d}"

    def kayit_bul(self, kayitlar: dict[str, T], numara: str, kod: str) -> T:
        """Numarası verilen belgeyi verilen sözlükte bulur.

        Bütün belge türleri için tek yardımcı: hangi sözlükte aranacağını
        çağıran söyler (ör. self.siparisler). Bulunamazsa mesaj kaydın
        türünü söyler ("Fatura bulunamadı: FTR-0009"); numara boşsa
        "Fatura numarası girilmedi" der (E132). Tür, sözlüğün kendisinden
        çıkarılır; çağıranların değişmesi gerekmez.

        Args:
            kayitlar: Numarayla anahtarlı belge sözlüğü.
            numara: Aranan numara, ör. "SAS-0001".
            kod: Bulunamazsa verilecek hata kodu; çağıran metot işlemini
                bildiği için kodu o verir (E129), ör. "9a".

        Returns:
            Bulunan belge nesnesi.

        Raises:
            KayitBulunamadiError: Numara sözlükte yoksa (kod: çağıranın
                verdiği).
        """
        if numara not in kayitlar:
            belge_turu = "Kayıt"
            for alan_adi, tur_adi in BELGE_TURLERI:
                if getattr(self, alan_adi) is kayitlar:
                    belge_turu = tur_adi
            if not str(numara).strip():
                mesaj = f"{belge_turu} numarası girilmedi"
            else:
                mesaj = f"{belge_turu} bulunamadı: {numara}"
            raise KayitBulunamadiError(mesaj, kod=kod)
        return kayitlar[numara]

    def aktif_mal_kabuller(self, siparis_no: str) -> list[MalKabul]:
        """Siparişin iptal edilmemiş mal kabullerini verir.

        Args:
            siparis_no: Sipariş numarası, ör. "SAS-0001".

        Returns:
            MalKabul listesi, kayıt sırasıyla; yoksa boş liste.
        """
        aktif_mal_kabuller = []
        for mal_kabul in self.mal_kabuller.values():
            if (
                mal_kabul.siparis_no == siparis_no
                and not mal_kabul.iptal_bilgisi.iptal_edildi
            ):
                aktif_mal_kabuller.append(mal_kabul)
        return aktif_mal_kabuller

    def aktif_faturalar(self) -> list[Fatura]:
        """İptal edilmemiş ve reddedilmemiş faturaları verir (E27).

        Returns:
            Fatura listesi, kayıt sırasıyla; yoksa boş liste.
        """
        aktifler = []
        for fatura in self.faturalar.values():
            if (
                fatura.durum != FaturaDurumu.REDDEDILDI
                and not fatura.iptal_bilgisi.iptal_edildi
            ):
                aktifler.append(fatura)
        return aktifler
