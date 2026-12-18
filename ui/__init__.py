"""Panel de control local de CryptoBot.

El paquete usa exclusivamente la biblioteca estándar para el servidor y la
interfaz. Las dependencias de análisis (pandas, TA-Lib, ccxt) se importan de
forma diferida, de modo que el panel puede arrancar y explicar qué falta aunque
el entorno de trading no esté instalado.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.2.0"
