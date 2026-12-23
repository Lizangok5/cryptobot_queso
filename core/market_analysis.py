"""Análisis de mercado: tendencia, impulso, volumen y extensión.

Todas las condiciones se calculan de forma vectorizada y usan exclusivamente la
vela actual y las anteriores (``shift(1)``). No se utilizan ``shift(-n)`` ni
índices futuros, por lo que el backtest no introduce lookahead de forma
accidental.

La temporalidad principal es 1h. La tendencia estructural llega desde 4h con
las columnas ``ema50_4h`` y ``ema200_4h`` que agrega el decorador
``@informative('4h')`` de Freqtrade.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import pandas as pd

from core.timezones import normalize_timezone_name, resolve_timezone

REQUIRED_INDICATOR_COLUMNS: Final[tuple[str, ...]] = (
    "close",
    "ema20",
    "ema50",
    "rsi",
    "atr",
    "volume_sma",
    "ema50_4h",
    "ema200_4h",
)


class MarketAnalysisError(ValueError):
    """Faltan columnas o parámetros inválidos para analizar el mercado."""


@dataclass(frozen=True)
class MarketConditionParams:
    """Umbrales del análisis de mercado."""

    rsi_entry_min: float = 50.0
    rsi_entry_max: float = 68.0
    max_extension_atr: float = 2.0
    volume_multiplier: float = 1.0
    exit_below_ema50_candles: int = 2
    require_price_above_ema50_4h: bool = False
    require_ema20_above_ema50: bool = False

    # Filtros de contexto. Por defecto están apagados para que el análisis
    # puro de señales siga siendo independiente de la sesión y del régimen.
    session_filter_enabled: bool = False
    session_start_hour_utc: int = 12
    session_end_hour_utc: int = 20
    timezone: str = "UTC"
    avoid_weekends: bool = False
    regime_filter_enabled: bool = False
    min_liquidity_ratio: float = 0.6
    max_volatility_ratio: float = 2.0
    min_adx: float = 20.0
    max_adx: float = 0.0

    def validate(self) -> None:
        if not 0 <= self.rsi_entry_min < self.rsi_entry_max <= 100:
            raise MarketAnalysisError("Se requiere 0 <= rsi_entry_min < rsi_entry_max <= 100.")
        if self.max_extension_atr <= 0:
            raise MarketAnalysisError("max_extension_atr debe ser > 0.")
        if self.volume_multiplier <= 0:
            raise MarketAnalysisError("volume_multiplier debe ser > 0.")
        if self.exit_below_ema50_candles < 1:
            raise MarketAnalysisError("exit_below_ema50_candles debe ser >= 1.")
        for name, value in (
            ("session_filter_enabled", self.session_filter_enabled),
            ("avoid_weekends", self.avoid_weekends),
            ("regime_filter_enabled", self.regime_filter_enabled),
        ):
            if not isinstance(value, bool):
                raise MarketAnalysisError(f"{name} debe ser booleano.")
        if not (0 <= self.session_start_hour_utc < self.session_end_hour_utc <= 24):
            raise MarketAnalysisError(
                "session_start_hour_utc/end_hour_utc deben cumplir "
                "0 <= inicio < fin <= 24."
            )
        try:
            normalize_timezone_name(self.timezone)
        except ValueError as exc:
            raise MarketAnalysisError(f"timezone inválida: {exc}") from exc
        if not (0 <= self.min_liquidity_ratio <= 2):
            raise MarketAnalysisError("min_liquidity_ratio debe estar entre 0 y 2.")
        if not (0.1 <= self.max_volatility_ratio <= 10):
            raise MarketAnalysisError("max_volatility_ratio debe estar entre 0.1 y 10.")
        if not (0 <= self.min_adx <= 100):
            raise MarketAnalysisError("min_adx debe estar entre 0 y 100.")
        if not (0 <= self.max_adx <= 100):
            raise MarketAnalysisError("max_adx debe estar entre 0 y 100.")
        if self.max_adx > 0 and self.max_adx <= self.min_adx:
            raise MarketAnalysisError("max_adx debe ser > min_adx.")


def params_from_settings(settings: Any) -> MarketConditionParams:
    """Construye los umbrales desde ``BotSettings`` sin acoplar el módulo a él."""
    strategy = settings.strategy
    regime = settings.regime
    return MarketConditionParams(
        rsi_entry_min=strategy.rsi_entry_min,
        rsi_entry_max=strategy.rsi_entry_max,
        max_extension_atr=strategy.max_extension_atr,
        volume_multiplier=strategy.volume_multiplier,
        exit_below_ema50_candles=strategy.exit_below_ema50_candles,
        require_price_above_ema50_4h=strategy.require_price_above_ema50_4h,
        require_ema20_above_ema50=strategy.require_ema20_above_ema50,
        session_filter_enabled=(
            regime.enabled and regime.session_filter_enabled
        ),
        session_start_hour_utc=regime.session_start_hour_utc,
        session_end_hour_utc=regime.session_end_hour_utc,
        timezone=regime.timezone,
        avoid_weekends=regime.avoid_weekends,
        regime_filter_enabled=regime.enabled and regime.context_filter_enabled,
        min_liquidity_ratio=regime.min_liquidity_ratio,
        max_volatility_ratio=regime.max_volatility_ratio,
        min_adx=regime.min_adx,
        max_adx=regime.max_adx,
    )


def _require_columns(
    dataframe: pd.DataFrame, extra: tuple[str, ...] = ()
) -> None:
    missing = [
        column
        for column in (*REQUIRED_INDICATOR_COLUMNS, *extra)
        if column not in dataframe.columns
    ]
    if missing:
        raise MarketAnalysisError(
            "Faltan columnas de indicadores: " + ", ".join(missing)
        )


def add_market_conditions(
    dataframe: pd.DataFrame,
    params: MarketConditionParams | None = None,
) -> pd.DataFrame:
    """Añade columnas booleanas de condiciones de entrada y salida.

    Columnas de entrada:
    - ``trend_up_4h``: EMA50(4h) > EMA200(4h).
    - ``price_above_ema50``: cierre 1h > EMA50(1h).
    - ``reclaim_ema20``: el cierre cruza EMA20(1h) de abajo hacia arriba.
    - ``rsi_positive``: RSI dentro de la banda de impulso sano.
    - ``volume_ok``: volumen por encima de su media y distinto de cero.
    - ``not_extended``: el precio no está demasiado lejos de EMA20 en ATRs.
    - ``session_ok``: hora en la zona horaria configurada dentro de la ventana
      de actividad y, si se configura, día hábil.
    - ``liquidity_ok``: volumen de corto plazo suficiente frente a la media
      larga.
    - ``volatility_ok``: ATR relativo sin un pico anómalo.
    - ``trend_strength_ok``: ADX por encima del mínimo de fuerza de tendencia.
    - ``entry_long``: conjunción de todas las anteriores.

    Columnas de salida:
    - ``trend_deterioration``: EMA50(4h) < EMA200(4h) o dos cierres
      consecutivos por debajo de EMA50(1h).
    - ``exit_long``: alias explícito de ``trend_deterioration``.
    """
    params = params or MarketConditionParams()
    params.validate()
    extra_columns: list[str] = []
    if params.require_price_above_ema50_4h:
        extra_columns.append("close_4h")
    if params.session_filter_enabled:
        extra_columns.append("date")
    if params.regime_filter_enabled:
        extra_columns.extend(("adx", "liquidity_ratio", "volatility_ratio"))
    _require_columns(dataframe, extra=tuple(extra_columns))

    result = dataframe.copy()

    result["trend_up_4h"] = result["ema50_4h"] > result["ema200_4h"]
    if params.require_price_above_ema50_4h:
        result["price_above_ema50_4h"] = result["close_4h"] > result["ema50_4h"]
    result["price_above_ema50"] = result["close"] > result["ema50"]
    result["ema20_above_ema50"] = result["ema20"] > result["ema50"]

    previous_close = result["close"].shift(1)
    previous_ema20 = result["ema20"].shift(1)
    result["reclaim_ema20"] = (result["close"] > result["ema20"]) & (
        previous_close <= previous_ema20
    )

    result["rsi_positive"] = (result["rsi"] >= params.rsi_entry_min) & (
        result["rsi"] <= params.rsi_entry_max
    )

    result["volume_ok"] = (result["volume"] > 0) & (
        result["volume"] > result["volume_sma"] * params.volume_multiplier
    )

    result["not_extended"] = result["close"] <= (
        result["ema20"] + result["atr"] * params.max_extension_atr
    )

    # Filtros de contexto: sólo bloquean entradas nuevas. Las salidas siguen
    # calculándose con las condiciones de tendencia, sin depender de la sesión.
    result["session_ok"] = True
    if params.session_filter_enabled:
        dates = pd.to_datetime(result["date"], utc=True)
        if normalize_timezone_name(params.timezone) != "UTC":
            dates = dates.dt.tz_convert(resolve_timezone(params.timezone))
        in_window = (dates.dt.hour >= params.session_start_hour_utc) & (
            dates.dt.hour < params.session_end_hour_utc
        )
        if params.avoid_weekends:
            weekend_ok = dates.dt.day_of_week < 5
        else:
            weekend_ok = pd.Series(True, index=result.index)
        result["session_ok"] = in_window & weekend_ok

    result["liquidity_ok"] = True
    result["volatility_ok"] = True
    result["trend_strength_ok"] = True
    if params.regime_filter_enabled:
        result["liquidity_ok"] = (
            result["liquidity_ratio"] >= params.min_liquidity_ratio
        )
        result["volatility_ok"] = (
            result["volatility_ratio"] <= params.max_volatility_ratio
        )
        result["trend_strength_ok"] = result["adx"] >= params.min_adx
        if params.max_adx > 0:
            result["trend_strength_ok"] &= result["adx"] <= params.max_adx

    result["entry_long"] = (
        result["trend_up_4h"]
        & result["price_above_ema50"]
        & result["reclaim_ema20"]
        & result["rsi_positive"]
        & result["volume_ok"]
        & result["not_extended"]
        & result["session_ok"]
        & result["liquidity_ok"]
        & result["volatility_ok"]
        & result["trend_strength_ok"]
    )
    if params.require_price_above_ema50_4h:
        result["entry_long"] &= result["price_above_ema50_4h"]
    if params.require_ema20_above_ema50:
        result["entry_long"] &= result["ema20_above_ema50"]

    below_ema50 = result["close"] < result["ema50"]
    consecutive_below = below_ema50.copy()
    for offset in range(1, params.exit_below_ema50_candles):
        consecutive_below &= below_ema50.shift(offset, fill_value=False)

    result["trend_deterioration"] = (
        (result["ema50_4h"] < result["ema200_4h"]) | consecutive_below
    )
    result["exit_long"] = result["trend_deterioration"]

    return result


def market_snapshot(row: pd.Series) -> dict[str, object]:
    """Resumen serializable de una vela para logs y auditoría.

    No interpreta el mercado: sólo extrae valores ya calculados. Los ``NaN`` se
    convierten en ``None`` para que el JSON sea válido.
    """
    keys = (
        "close",
        "ema20",
        "ema50",
        "ema200",
        "ema50_4h",
        "ema200_4h",
        "rsi",
        "atr",
        "atr_pct",
        "volume_ratio",
        "trend_up_4h",
        "price_above_ema50_4h",
        "price_above_ema50",
        "ema20_above_ema50",
        "reclaim_ema20",
        "rsi_positive",
        "volume_ok",
        "not_extended",
        "session_ok",
        "liquidity_ok",
        "volatility_ok",
        "trend_strength_ok",
        "liquidity_ratio",
        "volatility_ratio",
        "adx",
        "entry_long",
        "exit_long",
    )
    snapshot: dict[str, object] = {}
    for key in keys:
        if key not in row.index:
            continue
        value = row[key]
        if isinstance(value, bool):
            snapshot[key] = value
        elif pd.isna(value):
            snapshot[key] = None
        elif isinstance(value, (int, float)):
            snapshot[key] = float(value)
        else:
            snapshot[key] = value
    return snapshot
