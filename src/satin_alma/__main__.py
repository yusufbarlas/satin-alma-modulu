"""Paketi `python -m satin_alma` ile çalıştırınca terminal menüsünü başlatır."""

import logging

from satin_alma.ana import menuyu_baslat
from satin_alma.ayarlar import LOG_DOSYASI, LOG_SEVIYESI


def logu_ayarla() -> None:
    """Teknik logu dosyaya yönlendirir; terminal menüye kalır (E143)."""
    logging.basicConfig(
        filename=LOG_DOSYASI,
        level=LOG_SEVIYESI,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8",
    )


def main() -> None:
    """Programın giriş noktası: önce logu ayarlar, sonra menüyü açar."""
    logu_ayarla()
    menuyu_baslat()


if __name__ == "__main__":
    main()
