"""Eşleştirme servisi: faturayı sipariş ve mal kabulle karşılaştırır."""

from datetime import datetime
from decimal import Decimal

from satin_alma.eslestirme import EslestirmeSonucu, kurallari_uygula
from satin_alma.hatalar import IslemYapilamazError
from satin_alma.modeller import Fatura, FaturaDurumu, MalKabulDagitimi
from satin_alma.servisler.ortak_veri import OrtakVeri


class EslestirmeServisi:
    """Faturaları eşleştirir; kurallar satin_alma.eslestirme modülündedir.

    Mal kabul ve fatura servisi bunu çağırır; o ikisi birbirini çağırmaz (E179).
    """

    def __init__(self, veri: OrtakVeri) -> None:
        """Kullandığı parçaları dışarıdan alır ve saklar.

        Args:
            veri: Bütün servislerin paylaştığı OrtakVeri nesnesi.
        """
        self._veri = veri

    def bekleyen_faturalari_eslestir(
        self, siparis_no: str, simdi: datetime
    ) -> list[str]:
        """Siparişin eşleşme bekleyen aktif faturalarını eşleştirir (R2).

        simdi, mal kabulün anıdır; eşleştirme aynı anla yazılır (E157).

        Returns:
            Eşleştirilen fatura numaraları; yoksa boş liste.
        """
        eslesen_faturalar = []
        for fatura in self._veri.faturalar.values():
            if (
                fatura.durum == FaturaDurumu.ESLESME_BEKLIYOR
                and not fatura.iptal_bilgisi.iptal_edildi
                and fatura.siparis_no == siparis_no
            ):
                self.eslestir(fatura.fatura_no, simdi=simdi)
                eslesen_faturalar.append(fatura.fatura_no)
        return eslesen_faturalar

    def _eslestirme_sonucu_hesapla(self, fatura: Fatura) -> EslestirmeSonucu:
        """Faturanın eşleştirme sonucunu hesaplar; hiçbir şeyi değiştirmez.

        Faturadaki her sipariş kalemi için aktif mal kabullerde kabul
        edilen ve aktif faturalarda faturalanan toplamları kurar, sonra
        kurallari_uygula'yı çağırır. Aktif mal kabul: iptal edilmemiş;
        aktif fatura: iptal edilmemiş ve REDDEDILDI olmayan.

        Args:
            fatura: Eşleştirilecek Fatura nesnesi.

        Returns:
            EslestirmeSonucu.
        """
        siparis_bul = self._veri.kayit_bul(
            self._veri.siparisler, fatura.siparis_no, kod="26c"
        )
        kabul_toplamlari = {}
        faturalanan_toplamlar = {}

        for kalem in fatura.fatura_kalemleri:
            kabul_toplamlari[kalem.siparis_kalem_no] = Decimal("0")
            faturalanan_toplamlar[kalem.siparis_kalem_no] = Decimal("0")

        for mal_kabul in self._veri.aktif_mal_kabuller(fatura.siparis_no):
            for mal_kabul_kalemi in mal_kabul.mal_kabul_kalemleri:
                if mal_kabul_kalemi.siparis_kalem_no in kabul_toplamlari:
                    kabul_toplamlari[mal_kabul_kalemi.siparis_kalem_no] += (
                        mal_kabul_kalemi.kabul_edilen_miktar
                    )

        for diger_fatura in self._veri.faturalar.values():
            if (
                diger_fatura.siparis_no == fatura.siparis_no
                and not diger_fatura.iptal_bilgisi.iptal_edildi
                and diger_fatura.durum != FaturaDurumu.REDDEDILDI
            ):
                for fatura_kalemi in diger_fatura.fatura_kalemleri:
                    if fatura_kalemi.siparis_kalem_no in faturalanan_toplamlar:
                        faturalanan_toplamlar[fatura_kalemi.siparis_kalem_no] += (
                            fatura_kalemi.miktar
                        )

        kurallar = kurallari_uygula(
            siparis=siparis_bul,
            fatura=fatura,
            kabul_toplamlari=kabul_toplamlari,
            faturalanan_toplamlar=faturalanan_toplamlar,
        )
        return kurallar

    def eslestir(
        self, fatura_no: str, simdi: datetime | None = None
    ) -> EslestirmeSonucu:
        """Faturayı eşleştirir; sonucu faturaya yazar ve kaydeder.

        Önce bütün kontroller, sonra yazma (E114): fatura ESLESME_BEKLIYOR
        ve iptal edilmemiş olmalı, siparişin aktif mal kabulü olmalı.
        Hesabı _eslestirme_sonucu_hesapla yapar. v1a'da siparişin tek aktif
        mal kabulü olduğu için her fatura kalemi o mal kabulden kendi
        miktarı kadar kapanır (dağıtım, E107); dağıtım durumdan önce yazılır,
        6c olursa durum değişmemiş kalır. Menüde yok; fatura_kaydet ve
        mal_kabul_kaydet çağırır (E74).

        Args:
            fatura_no: Eşleştirilecek faturanın numarası, ör. "FTR-0001".
            simdi: İşlemin anı; fatura_kaydet ve mal_kabul_kaydet kendi
                anını verir (tek işlem, tek an, E157). Verilmezse saat okunur.

        Returns:
            EslestirmeSonucu.

        Raises:
            KayitBulunamadiError: Fatura yoksa (6a).
            IslemYapilamazError: Fatura ESLESME_BEKLIYOR değilse ya da iptal
                edilmişse (6b), siparişin aktif mal kabulü yoksa (6d).
            GecersizGirisError: Dağıtım fatura miktarını tutmazsa (6c).
        """
        if simdi is None:
            simdi = self._veri.saat()
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="6a")
        if fatura.iptal_bilgisi.iptal_edildi:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura iptal edilmiş, eşleştirilemez",
                kod="6b",
            )
        if fatura.durum != FaturaDurumu.ESLESME_BEKLIYOR:
            raise IslemYapilamazError(
                f"{fatura_no}: fatura eşleşme beklemiyor (şu an {fatura.durum})",
                kod="6b",
            )
        aktif_mal_kabuller = self._veri.aktif_mal_kabuller(fatura.siparis_no)
        if not aktif_mal_kabuller:
            raise IslemYapilamazError(
                f"{fatura_no}: siparişin mal kabulü yok; fatura mal gelince "
                f"kendiliğinden eşleşir",
                kod="6d",
            )

        sonuc = self._eslestirme_sonucu_hesapla(fatura)
        mal_kabul = aktif_mal_kabuller[0]
        for kalem in fatura.fatura_kalemleri:
            kalem.dagitimi_yaz(
                [
                    MalKabulDagitimi(
                        mal_kabul_no=mal_kabul.mal_kabul_no,
                        miktar=kalem.miktar,
                    )
                ]
            )
        fatura.durum_degistir(sonuc.durum())
        fatura.bloke_neden_kodlari = sonuc.neden_kodlari()
        self._veri.kaydet(simdi)
        return sonuc

    def fatura_ayrintisini_hesapla(self, fatura_no: str) -> EslestirmeSonucu:
        """Faturanın bloke ayrıntısını (Bulgu'ları) yeniden hesaplar.

        Faturada sadece neden kodları saklanır; ayrıntı her açılışta kayıtlı
        veriden hesaplanır, hiçbir şey yazılmaz (E63). Sadece eşleşmiş ve
        aktif faturada (BLOKE, ONAYLANDI, SERBEST); bekleyen faturada mal
        olmadığı için sonuç yanıltıcı olurdu (E117).

        Args:
            fatura_no: Fatura numarası, ör. "FTR-0001".

        Returns:
            EslestirmeSonucu; menü bulgular() ile satırları yazar.

        Raises:
            KayitBulunamadiError: Fatura yoksa (16a).
            IslemYapilamazError: Fatura eşleşmemiş, reddedilmiş ya da iptal
                edilmişse (16b).
        """
        fatura = self._veri.kayit_bul(self._veri.faturalar, fatura_no, kod="16a")
        if fatura.iptal_bilgisi.iptal_edildi or fatura.durum not in (
            FaturaDurumu.BLOKE,
            FaturaDurumu.ONAYLANDI,
            FaturaDurumu.SERBEST,
        ):
            raise IslemYapilamazError(
                f"{fatura_no}: ayrıntı sadece eşleşmiş ve aktif faturada "
                f"gösterilir (şu an {fatura.durum})",
                kod="16b",
            )
        return self._eslestirme_sonucu_hesapla(fatura)
