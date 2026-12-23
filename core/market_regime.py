"""Reloj de mercado: ventanas de actividad y decisiones de sesión.

La tabla ``HOURLY_ACTIVITY`` se calculó con los datos históricos reales de
BTC/USDT y ETH/USDT (1h, 2023-09 a 2026-11). Para cada hora UTC se promedió:

- volumen medio de la hora relativo al volumen medio del día;
- rango medio ``(high - low) / close`` relativo al rango medio del día.

El resultado se promedió entre ambos pares y entre años para reducir el sesgo
de un año concreto. La actividad máxima está entre las 13:00 y las 17:00 UTC,
con la ventana amplia 12:00-20:00 UTC. Los fines de semana tienen entre 35% y
50% menos volumen y menos rango, por eso se pueden excluir de las entradas.

La ventana horaria configurable se interpreta en la zona indicada por
``timezone`` (``UTC`` por defecto, ``local`` o un nombre IANA). La actividad
horaria siempre se puntúa con la hora UTC, porque la tabla se calculó así.

Este módulo es puro y no depende de Freqtrade: se usa en la estrategia, en los
scripts de estado/asesor y en las pruebas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Final

from core.timezones import (
    LOCAL_TIMEZONE,
    format_utc_offset,
    normalize_timezone_name,
    resolve_timezone,
)

# Actividad relativa por hora UTC (1.0 = media del día).
HOURLY_ACTIVITY: Final[tuple[float, ...]] = (
    0.968,
    1.001,
    0.924,
    0.800,
    0.744,
    0.751,
    0.781,
    0.882,
    0.903,
    0.859,
    0.799,
    0.818,
    1.016,
    1.313,
    1.641,
    1.532,
    1.309,
    1.211,
    1.088,
    1.025,
    0.992,
    0.916,
    0.913,
    0.813,
)

# Factor aproximado de actividad en fin de semana respecto a un día hábil.
WEEKEND_ACTIVITY_FACTOR: Final[float] = 0.65

DEFAULT_START_HOUR_UTC: Final[int] = 12
DEFAULT_END_HOUR_UTC: Final[int] = 20
DEFAULT_TIMEZONE: Final[str] = "UTC"

WEEKDAY_NAMES: Final[tuple[str, ...]] = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)


class SessionError(ValueError):
    """Ventana horaria o fecha inválida."""


def as_utc(value: datetime) -> datetime:
    """Normaliza naive a UTC y convierte cualquier zona a UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_window(start_hour: int, end_hour: int) -> None:
    if not (0 <= start_hour < end_hour <= 24):
        raise SessionError(
            "La ventana debe cumplir 0 <= start_hour < end_hour <= 24."
        )


def _resolve(
    timezone: str,
) -> tuple[str, tzinfo, str]:
    """Devuelve nombre normalizado, zona resuelta y etiqueta local."""
    name = normalize_timezone_name(timezone)
    tz = resolve_timezone(name)
    if name == DEFAULT_TIMEZONE:
        return name, tz, "UTC"
    base = "local" if name == LOCAL_TIMEZONE else name
    offset = format_utc_offset(datetime.now(tz).utcoffset())
    return name, tz, f"{base} (UTC{offset})"


def _hour_label(local: datetime, hour_utc: int, name: str, label: str) -> str:
    if name == DEFAULT_TIMEZONE:
        return f"{hour_utc:02d}:00 UTC"
    return f"{local.hour:02d}:00 {label} ({hour_utc:02d}:00 UTC)"


def _window_label(start_hour: int, end_hour: int, name: str, label: str) -> str:
    zone = "UTC" if name == DEFAULT_TIMEZONE else label
    return f"{start_hour:02d}:00-{end_hour:02d}:00 {zone}"


def _next_open_label(
    next_open: datetime, tz: tzinfo, name: str, label: str
) -> str:
    utc_text = f"{next_open:%Y-%m-%d %H:%M} UTC"
    if name == DEFAULT_TIMEZONE:
        return utc_text
    local_text = f"{next_open.astimezone(tz):%Y-%m-%d %H:%M} {label}"
    return f"{local_text} ({utc_text})"


def hourly_activity(
    hour: int,
    *,
    weekend: bool = False,
    weekend_factor: float = WEEKEND_ACTIVITY_FACTOR,
) -> float:
    """Actividad relativa esperada para una hora UTC.

    ``weekend_factor`` permite mostrar una estimación ajustada de fin de
    semana. No se usa para bloquear por sí solo: el bloqueo es explícito con
    ``avoid_weekends``.
    """
    if not 0 <= hour <= 23:
        raise SessionError("La hora UTC debe estar entre 0 y 23.")
    if weekend_factor <= 0:
        raise SessionError("weekend_factor debe ser > 0.")
    score = HOURLY_ACTIVITY[hour]
    return score * weekend_factor if weekend else score


def activity_label(score: float) -> str:
    """Etiqueta legible de actividad para logs y reportes."""
    if score >= 1.15:
        return "alta"
    if score >= 0.9:
        return "media"
    return "baja"


@dataclass(frozen=True)
class SessionDecision:
    """Resultado de evaluar la ventana de actividad."""

    tradeable: bool
    reason: str
    message: str
    now: datetime
    hour_utc: int
    weekday: int
    is_weekend: bool
    activity_score: float
    next_open: datetime | None
    timezone: str = DEFAULT_TIMEZONE
    hour_local: int = 0
    timezone_offset: str = "+00:00"

    @property
    def weekday_name(self) -> str:
        return WEEKDAY_NAMES[self.weekday]

    @property
    def activity_label(self) -> str:
        return activity_label(self.activity_score)

    @property
    def timezone_label(self) -> str:
        if self.timezone == DEFAULT_TIMEZONE:
            return "UTC"
        base = "local" if self.timezone == LOCAL_TIMEZONE else self.timezone
        return f"{base} (UTC{self.timezone_offset})"


def in_session(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
    timezone: str = DEFAULT_TIMEZONE,
) -> bool:
    """True si la hora en la zona configurada está dentro de la ventana semiabierta."""
    _validate_window(start_hour, end_hour)
    _, tz, _ = _resolve(timezone)
    moment = as_utc(now).astimezone(tz)
    return start_hour <= moment.hour < end_hour


def next_session_start(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
    avoid_weekends: bool = True,
    timezone: str = DEFAULT_TIMEZONE,
) -> datetime:
    """Próximo inicio de ventana en UTC, saltando el fin de semana si se excluye."""
    _validate_window(start_hour, end_hour)
    name, tz, _ = _resolve(timezone)
    current_utc = as_utc(now)
    moment = current_utc.astimezone(tz)

    in_window = start_hour <= moment.hour < end_hour
    weekend_blocked = avoid_weekends and moment.weekday() >= 5
    if in_window and not weekend_blocked:
        return current_utc.replace(minute=0, second=0, microsecond=0)

    local_date = moment.date()
    if moment.hour >= start_hour:
        local_date += timedelta(days=1)
    while avoid_weekends and local_date.weekday() >= 5:
        local_date += timedelta(days=1)

    candidate = datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        start_hour,
        tzinfo=tz,
    )
    return candidate.astimezone(UTC)


def session_decision(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
    avoid_weekends: bool = True,
    weekend_factor: float = WEEKEND_ACTIVITY_FACTOR,
    timezone: str = DEFAULT_TIMEZONE,
) -> SessionDecision:
    """Evalúa si es una buena hora para buscar entradas.

    La ventana horaria se interpreta en ``timezone``. La puntuación de
    actividad sigue usando la hora UTC (los datos históricos se calcularon por
    hora UTC). La decisión sólo afecta a nuevas entradas: las salidas y la
    gestión de una posición abierta siguen activas fuera de la ventana.
    """
    _validate_window(start_hour, end_hour)
    name, tz, label = _resolve(timezone)
    moment = as_utc(now)
    local = moment.astimezone(tz)
    hour_utc = moment.hour
    local_hour = local.hour
    weekday = local.weekday()
    weekend = weekday >= 5
    in_window = start_hour <= local_hour < end_hour
    weekend_blocked = avoid_weekends and weekend
    tradeable = in_window and not weekend_blocked
    score = hourly_activity(
        hour_utc, weekend=weekend, weekend_factor=weekend_factor
    )

    if tradeable:
        reason = "ok"
        hour_text = _hour_label(local, hour_utc, name, label)
        message = (
            f"Ventana activa ({hour_text}, actividad "
            f"{activity_label(score)})."
        )
        next_open = None
    elif weekend_blocked:
        reason = "weekend"
        next_open = next_session_start(
            moment,
            start_hour=start_hour,
            end_hour=end_hour,
            avoid_weekends=avoid_weekends,
            timezone=name,
        )
        next_text = _next_open_label(next_open, tz, name, label)
        message = (
            "Fin de semana: liquidez reducida; no se buscan entradas. "
            f"Próxima ventana: {next_text}."
        )
    else:
        reason = "outside_session"
        next_open = next_session_start(
            moment,
            start_hour=start_hour,
            end_hour=end_hour,
            avoid_weekends=avoid_weekends,
            timezone=name,
        )
        next_text = _next_open_label(next_open, tz, name, label)
        window_text = _window_label(start_hour, end_hour, name, label)
        message = (
            f"Fuera de la ventana de actividad ({window_text}). "
            f"Próxima ventana: {next_text}."
        )

    return SessionDecision(
        tradeable=tradeable,
        reason=reason,
        message=message,
        now=moment,
        hour_utc=hour_utc,
        weekday=weekday,
        is_weekend=weekend,
        activity_score=score,
        next_open=next_open,
        timezone=name,
        hour_local=local_hour,
        timezone_offset=format_utc_offset(local.utcoffset()),
    )
