"""Resolución de la zona horaria configurable para la ventana de sesión.

Valores admitidos:

- ``UTC`` (predeterminado): conserva la ventana histórica ajustada sobre datos
  de mercado y los resultados de backtest.
- ``local``: usa la zona horaria del equipo donde se ejecuta el bot.
- Un nombre IANA, por ejemplo ``America/Argentina/Buenos_Aires`` o
  ``Europe/Madrid``. Es la opción recomendada si la zona tiene horario de
  verano y se van a evaluar fechas históricas.

La resolución es pura (sólo biblioteca estándar) y no depende de Freqtrade ni
de pandas, por lo que puede usarse desde la configuración, la estrategia, el
analizador y las pruebas.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

LOCAL_TIMEZONE = "local"


def normalize_timezone_name(value: Any) -> str:
    """Valida y normaliza ``UTC``, ``local`` o un nombre IANA de zona horaria."""
    if not isinstance(value, str):
        raise ValueError("la zona horaria debe ser texto.")
    name = value.strip()
    if not name:
        raise ValueError("la zona horaria no puede estar vacía.")
    if name.casefold() == LOCAL_TIMEZONE:
        return LOCAL_TIMEZONE
    if name.upper() in {"UTC", "ETC/UTC"}:
        return "UTC"
    if name.startswith("/") or "\\" in name or ".." in name:
        raise ValueError(f"zona horaria IANA inválida: '{name}'.")
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"zona horaria desconocida '{name}'; usá 'local', 'UTC' o un nombre IANA "
            "(por ejemplo America/Argentina/Buenos_Aires)."
        ) from exc
    return name


def _system_timezone() -> tzinfo:
    """Intenta obtener la zona local con reglas históricas; si no, usa el offset actual."""
    tz_env = os.environ.get("TZ")
    if tz_env:
        try:
            return ZoneInfo(tz_env.lstrip(":"))
        except (ZoneInfoNotFoundError, ValueError):
            pass
    try:
        target = Path("/etc/localtime").resolve()
        parts = target.parts
        if "zoneinfo" in parts:
            name = "/".join(parts[parts.index("zoneinfo") + 1 :])
            if name:
                return ZoneInfo(name)
    except (OSError, ValueError, ZoneInfoNotFoundError):
        pass
    # En Windows (y como respaldo) obtenemos el desfase vigente del sistema.
    # `astimezone()` sin argumentos es la forma portable de consultar la zona
    # local configurada en el equipo.
    return datetime.now().astimezone().tzinfo or UTC


def resolve_timezone(value: str) -> tzinfo:
    """Devuelve la zona resuelta para un valor ya validado o por validar."""
    name = normalize_timezone_name(value)
    if name == "UTC":
        return UTC
    if name == LOCAL_TIMEZONE:
        return _system_timezone()
    return ZoneInfo(name)


def format_utc_offset(offset: timedelta | None) -> str:
    """Devuelve un desfase legible como ``-03:00`` o ``+02:00``."""
    total = int((offset or timedelta(0)).total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    return f"{sign}{hours:02d}:{minutes:02d}"


def describe_timezone(value: str) -> str:
    """Etiqueta legible de la zona configurada, con su desfase actual."""
    name = normalize_timezone_name(value)
    if name == "UTC":
        return "UTC"
    tz = resolve_timezone(name)
    base = "local" if name == LOCAL_TIMEZONE else name
    offset = format_utc_offset(datetime.now(tz).utcoffset())
    return f"{base} (UTC{offset})"
