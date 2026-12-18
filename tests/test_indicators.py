"""Pruebas de indicadores: se comparan contra TA-Lib, no contra sí mismos."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import talib.abstract as ta

from core.indicators import (
    IndicatorError,
    add_indicators,
    add_trend_indicators,
    last_valid_row,
    validate_ohlcv,
)


def test_add_indicators_matches_talib(ohlcv_frame: pd.DataFrame) -> None:
    result = add_indicators(ohlcv_frame, ema_periods=(20, 50, 200))

    np.testing.assert_allclose(
        result["ema20"].to_numpy(),
        ta.EMA(ohlcv_frame["close"], timeperiod=20),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["ema50"].to_numpy(),
        ta.EMA(ohlcv_frame["close"], timeperiod=50),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["ema200"].to_numpy(),
        ta.EMA(ohlcv_frame["close"], timeperiod=200),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["rsi"].to_numpy(),
        ta.RSI(ohlcv_frame["close"], timeperiod=14),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["atr"].to_numpy(),
        ta.ATR(
            ohlcv_frame["high"],
            ohlcv_frame["low"],
            ohlcv_frame["close"],
            timeperiod=14,
        ),
        equal_nan=True,
    )


def test_derived_columns_are_consistent(ohlcv_frame: pd.DataFrame) -> None:
    result = add_indicators(ohlcv_frame)
    expected_ratio = result["atr"] / result["close"]
    np.testing.assert_allclose(
        result["atr_pct"].to_numpy(), expected_ratio.to_numpy(), equal_nan=True
    )
    assert (result["volume_ratio"].dropna() >= 0).all()
    assert result["ema200"].isna().sum() > 0  # período de calentamiento real


def test_add_indicators_does_not_mutate_input(ohlcv_frame: pd.DataFrame) -> None:
    original_columns = set(ohlcv_frame.columns)
    add_indicators(ohlcv_frame)
    assert set(ohlcv_frame.columns) == original_columns


def test_add_trend_indicators_only_trend_columns(ohlcv_frame: pd.DataFrame) -> None:
    result = add_trend_indicators(ohlcv_frame, ema_slow=50, ema_trend=200)
    assert "ema50" in result.columns
    assert "ema200" in result.columns
    assert "ema20" not in result.columns


def test_validate_rejects_missing_columns(ohlcv_frame: pd.DataFrame) -> None:
    broken = ohlcv_frame.drop(columns=["volume"])
    with pytest.raises(IndicatorError, match="Faltan columnas"):
        validate_ohlcv(broken)


def test_validate_rejects_unsorted_dates(ohlcv_frame: pd.DataFrame) -> None:
    broken = ohlcv_frame.iloc[::-1].reset_index(drop=True)
    with pytest.raises(IndicatorError, match="ordenada"):
        validate_ohlcv(broken)


def test_validate_rejects_non_positive_close(ohlcv_frame: pd.DataFrame) -> None:
    broken = ohlcv_frame.copy()
    broken.loc[0, "close"] = 0.0
    with pytest.raises(IndicatorError, match="close"):
        validate_ohlcv(broken)


def test_last_valid_row_ignores_nan_tail(ohlcv_frame: pd.DataFrame) -> None:
    frame = ohlcv_frame.copy()
    frame.loc[frame.index[-1], "close"] = np.nan
    row = last_valid_row(frame)
    assert row["date"] == frame.iloc[-2]["date"]
