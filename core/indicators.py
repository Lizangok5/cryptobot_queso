"""Indicadores técnicos compatibles con Freqtrade.

Se utiliza TA-Lib (dependencia oficial de Freqtrade) en lugar de reimplementar
EMA, RSI o ATR. Este módulo sólo valida los datos, aplica los indicadores y
normaliza los nombres de columnas para que estrategia, pruebas y análisis usen
exactamente los mismos cálculos.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

import pandas as pd
import talib.abstract as ta

REQUIRED_OHLCV_COLUMNS: Final[tuple[str, ...]] = (
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
)


class IndicatorError(ValueError):
    """Los datos de entrada no permiten calcular indicadores de forma segura."""


def validate_ohlcv(dataframe: pd.DataFrame) -> None:
    """Valida columnas, orden temporal y valores numéricos básicos.

    No se rellena ni se reordena nada de forma silenciosa: un dataframe
    inválido debe fallar antes de generar señales.
    """
    if not isinstance(dataframe, pd.DataFrame):
        raise IndicatorError("Se esperaba un pandas.DataFrame.")
    if dataframe.empty:
        raise IndicatorError("El dataframe OHLCV está vacío.")

    missing = [column for column in REQUIRED_OHLCV_COLUMNS if column not in dataframe.columns]
    if missing:
        raise IndicatorError(f"Faltan columnas OHLCV obligatorias: {', '.join(missing)}")

    if not dataframe["date"].is_monotonic_increasing:
        raise IndicatorError("La columna 'date' debe estar ordenada de forma ascendente.")

    numeric = dataframe[["open", "high", "low", "close", "volume"]]
    if numeric.isna().all(axis=None):
        raise IndicatorError("Todas las columnas OHLCV son nulas.")
    if (dataframe["close"] <= 0).any():
        raise IndicatorError("La columna 'close' contiene valores <= 0.")
    if (dataframe["volume"] < 0).any():
        raise IndicatorError("La columna 'volume' contiene valores negativos.")


def add_indicators(
    dataframe: pd.DataFrame,
    *,
    ema_periods: Iterable[int] = (20, 50, 200),
    rsi_period: int = 14,
    atr_period: int = 14,
    volume_ma_period: int = 20,
    adx_period: int = 14,
    volume_long_period: int = 168,
    volatility_long_period: int = 168,
) -> pd.DataFrame:
    """Devuelve una copia del dataframe con EMA, RSI, ATR y medias de contexto.

    Columnas generadas:
    - ``ema{N}`` para cada período N.
    - ``rsi`` (14 por defecto).
    - ``atr`` (14 por defecto) y ``atr_pct`` = ATR / close.
    - ``volume_sma`` y ``volume_ratio`` = volume / volume_sma.
    - ``adx`` para medir fuerza de tendencia (evita mercados laterales).
    - ``volume_sma_long`` y ``liquidity_ratio`` = volume_sma / volume_sma_long.
    - ``atr_pct_sma`` y ``volatility_ratio`` = atr_pct / atr_pct_sma.

    Los períodos iniciales quedan en NaN, igual que en TA-Lib. Freqtrade usa
    ``startup_candle_count`` para descartar ese tramo inestable.
    """
    validate_ohlcv(dataframe)
    periods_to_check = (
        rsi_period,
        atr_period,
        volume_ma_period,
        adx_period,
        volume_long_period,
        volatility_long_period,
    )
    if any(period <= 0 for period in periods_to_check):
        raise IndicatorError(
            "Los períodos de RSI, ATR, volumen, ADX y medias largas deben ser > 0."
        )

    periods = tuple(int(period) for period in ema_periods)
    if not periods or any(period <= 0 for period in periods):
        raise IndicatorError("Los períodos EMA deben ser enteros > 0.")

    result = dataframe.copy()

    for period in periods:
        result[f"ema{period}"] = ta.EMA(result["close"], timeperiod=period)

    result["rsi"] = ta.RSI(result["close"], timeperiod=rsi_period)
    result["atr"] = ta.ATR(
        result["high"], result["low"], result["close"], timeperiod=atr_period
    )
    result["atr_pct"] = result["atr"] / result["close"]
    result["volume_sma"] = ta.SMA(result["volume"], timeperiod=volume_ma_period)
    result["volume_ratio"] = result["volume"] / result["volume_sma"].replace(0, pd.NA)
    result["adx"] = ta.ADX(
        result["high"], result["low"], result["close"], timeperiod=adx_period
    )
    result["volume_sma_long"] = ta.SMA(
        result["volume"], timeperiod=volume_long_period
    )
    result["liquidity_ratio"] = result["volume_sma"] / result[
        "volume_sma_long"
    ].replace(0, pd.NA)
    result["atr_pct_sma"] = ta.SMA(
        result["atr_pct"], timeperiod=volatility_long_period
    )
    result["volatility_ratio"] = result["atr_pct"] / result[
        "atr_pct_sma"
    ].replace(0, pd.NA)

    return result


def add_trend_indicators(
    dataframe: pd.DataFrame,
    *,
    ema_slow: int = 50,
    ema_trend: int = 200,
) -> pd.DataFrame:
    """Indicadores mínimos para la temporalidad informativa (4h).

    Se mantiene una función específica para que la estrategia no calcule
    columnas que luego no utiliza y para que el contrato de la temporalidad
    superior quede explícito.
    """
    if ema_slow <= 0 or ema_trend <= 0 or ema_slow >= ema_trend:
        raise IndicatorError("Se requiere 0 < ema_slow < ema_trend.")
    return add_indicators(
        dataframe,
        ema_periods=(ema_slow, ema_trend),
        rsi_period=14,
        atr_period=14,
        volume_ma_period=20,
    )


def last_valid_row(dataframe: pd.DataFrame) -> pd.Series:
    """Última fila con precio de cierre válido, sin mirar hacia el futuro."""
    if dataframe.empty:
        raise IndicatorError("No hay filas para evaluar.")
    valid = dataframe[dataframe["close"].notna()]
    if valid.empty:
        raise IndicatorError("No hay filas con 'close' válido.")
    return valid.iloc[-1]
