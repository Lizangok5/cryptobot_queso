"""Reloj de mercado: ventanas de actividad y decisiones de sesión.

La tabla ``HOURLY_ACTIVITY`` se calculó con los datos históricos reales de
BTC/USDT y ETH/USDT (1h, 2023-09 a 2026-11). Para cada hora UTC se promedió:

- volumen medio de la hora relativo al volumen medio del día;
- rango medio ``(high - low) / close`` relativo al rango medio del día.

El resultado se promedió entre ambos pares y entre años para reducir el sesgo
de un año concreto. La actividad máxima está entre las 13:00 y las 17:00 UTC,
con la ventana amplia 12:00-20:00 UTC. Los fines de semana tienen entre 35% y
50% menos volumen y menos rango, por eso se pueden excluir de las entradas.

Este módulo es puro y no depende de Freqtrade: se usa en la estrategia, en los
scripts de estado/asesor y en las pruebas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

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

    @property
    def weekday_name(self) -> str:
        return WEEKDAY_NAMES[self.weekday]

    @property
    def activity_label(self) -> str:
        return activity_label(self.activity_score)


def in_session(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
) -> bool:
    """True si la hora UTC está dentro de la ventana semiabierta."""
    _validate_window(start_hour, end_hour)
    moment = as_utc(now)
    return start_hour <= moment.hour < end_hour


def next_session_start(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
    avoid_weekends: bool = True,
) -> datetime:
    """Próximo inicio de ventana, saltando el fin de semana si se excluye."""
    _validate_window(start_hour, end_hour)
    moment = as_utc(now).replace(minute=0, second=0, microsecond=0)

    in_window = start_hour <= moment.hour < end_hour
    weekend_blocked = avoid_weekends and moment.weekday() >= 5
    if in_window and not weekend_blocked:
        return moment

    if moment.hour < start_hour:
        candidate = moment.replace(hour=start_hour)
    else:
        candidate = (moment + timedelta(days=1)).replace(hour=start_hour)

    while avoid_weekends and candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def session_decision(
    now: datetime,
    *,
    start_hour: int = DEFAULT_START_HOUR_UTC,
    end_hour: int = DEFAULT_END_HOUR_UTC,
    avoid_weekends: bool = True,
    weekend_factor: float = WEEKEND_ACTIVITY_FACTOR,
) -> SessionDecision:
    """Evalúa si es una buena hora para buscar entradas.

    La decisión sólo afecta a nuevas entradas. Las salidas y la gestión de una
    posición abierta siguen activas fuera de la ventana.
    """
    _validate_window(start_hour, end_hour)
    moment = as_utc(now)
    hour = moment.hour
    weekday = moment.weekday()
    weekend = weekday >= 5
    in_window = start_hour <= hour < end_hour
    weekend_blocked = avoid_weekends and weekend
    tradeable = in_window and not weekend_blocked

    if tradeable:
        reason = "ok"
        message = (
            f"Ventana activa ({hour:02d}:00 UTC, actividad "
            f"{activity_label(hourly_activity(hour, weekend=weekend, weekend_factor=weekend_factor))})."
        )
        next_open = None
    elif weekend_blocked:
        reason = "weekend"
        next_open = next_session_start(
            moment,
            start_hour=start_hour,
            end_hour=end_hour,
            avoid_weekends=avoid_weekends,
        )
        message = (
            "Fin de semana: liquidez reducida; no se buscan entradas. "
            f"Próxima ventana: {next_open:%Y-%m-%d %H:%M} UTC."
        )
    else:
        reason = "outside_session"
        next_open = next_session_start(
            moment,
            start_hour=start_hour,
            end_hour=end_hour,
            avoid_weekends=avoid_weekends,
        )
        message = (
            f"Fuera de la ventana de actividad ({start_hour:02d}:00-"
            f"{end_hour:02d}:00 UTC). Próxima ventana: "
            f"{next_open:%Y-%m-%d %H:%M} UTC."
        )

    return SessionDecision(
        tradeable=tradeable,
        reason=reason,
        message=message,
        now=moment,
        hour_utc=hour,
        weekday=weekday,
        is_weekend=weekend,
        activity_score=hourly_activity(
            hour, weekend=weekend, weekend_factor=weekend_factor
        ),
        next_open=next_open,
    )
