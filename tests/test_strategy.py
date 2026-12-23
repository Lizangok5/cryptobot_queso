"""Pruebas de señales, ausencia de lookahead y carga de la estrategia."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from core.market_analysis import (
    MarketAnalysisError,
    MarketConditionParams,
    add_market_conditions,
)
from core.signal_analysis import (
    ENTRY_TAG,
    build_entry_signal,
    build_entry_tags,
    build_exit_signal,
)

ROOT = Path(__file__).resolve().parents[1]


def test_entry_signal_fires_on_valid_setup(condition_frame: pd.DataFrame) -> None:
    result = add_market_conditions(condition_frame)
    assert bool(result.loc[4, "entry_long"]) is True
    assert bool(result.loc[0, "entry_long"]) is False
    assert bool(result.loc[4, "reclaim_ema20"]) is True


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("ema50_4h", 70.0),          # tendencia 4h bajista
        ("close", 97.0),             # precio bajo EMA50
        ("rsi", 75.0),               # sobrecompra
        ("volume", 50.0),            # volumen insuficiente
        ("close", 110.0),            # precio excesivamente extendido
    ],
)
def test_entry_filters_block_signal(
    condition_frame: pd.DataFrame, column: str, value: float
) -> None:
    frame = condition_frame.copy()
    frame.loc[4, column] = value
    result = add_market_conditions(frame)
    assert bool(result.loc[4, "entry_long"]) is False


def test_entry_requires_reclaim_of_ema20(condition_frame: pd.DataFrame) -> None:
    frame = condition_frame.copy()
    frame.loc[3, "close"] = 101.0  # ya estaba por encima: no hay recuperación
    result = add_market_conditions(frame)
    assert bool(result.loc[4, "entry_long"]) is False


def test_exit_on_four_hour_trend_deterioration(condition_frame: pd.DataFrame) -> None:
    frame = condition_frame.copy()
    frame.loc[4, "ema50_4h"] = 70.0
    result = add_market_conditions(frame)
    assert bool(result.loc[4, "exit_long"]) is True


def test_exit_requires_two_closes_below_ema50(condition_frame: pd.DataFrame) -> None:
    frame = condition_frame.copy()
    frame["close"] = 101.0
    frame["ema50"] = 100.0
    frame.loc[2, "close"] = 90.0
    frame.loc[3, "close"] = 90.0
    frame.loc[4, "close"] = 90.0
    result = add_market_conditions(frame)
    assert bool(result.loc[2, "exit_long"]) is False  # primer cierre debajo
    assert bool(result.loc[3, "exit_long"]) is True   # segundo cierre
    assert bool(result.loc[4, "exit_long"]) is True


def test_exit_candles_are_configurable(condition_frame: pd.DataFrame) -> None:
    frame = condition_frame.copy()
    frame["close"] = 101.0
    frame["ema50"] = 100.0
    frame.loc[2, "close"] = 90.0
    frame.loc[3, "close"] = 90.0
    frame.loc[4, "close"] = 90.0
    result = add_market_conditions(
        frame, MarketConditionParams(exit_below_ema50_candles=3)
    )
    assert bool(result.loc[2, "exit_long"]) is False
    assert bool(result.loc[3, "exit_long"]) is False
    assert bool(result.loc[4, "exit_long"]) is True


def test_entry_requires_four_hour_price_above_ema50(
    condition_frame: pd.DataFrame,
) -> None:
    params = MarketConditionParams(require_price_above_ema50_4h=True)
    frame = condition_frame.copy()
    frame.loc[4, "close_4h"] = 90.0  # EMA50 4h = 95: tendencia no confirmada
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "entry_long"]) is False

    frame.loc[4, "close_4h"] = 100.0
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "entry_long"]) is True


def test_entry_requires_ema20_above_ema50(condition_frame: pd.DataFrame) -> None:
    params = MarketConditionParams(require_ema20_above_ema50=True)
    frame = condition_frame.copy()
    frame.loc[4, "ema20"] = 97.0  # EMA20 < EMA50 = 98: impulso no alineado
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "entry_long"]) is False

    frame.loc[4, "ema20"] = 100.5
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "entry_long"]) is True


def test_context_filter_blocks_adx_outside_band(
    condition_frame: pd.DataFrame,
) -> None:
    params = MarketConditionParams(
        regime_filter_enabled=True,
        min_adx=10.0,
        max_adx=25.0,
    )
    frame = condition_frame.copy()
    frame["adx"] = 20.0
    frame["liquidity_ratio"] = 1.0
    frame["volatility_ratio"] = 1.0
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "trend_strength_ok"]) is True
    assert bool(result.loc[4, "entry_long"]) is True

    frame.loc[4, "adx"] = 30.0  # tendencia sobrecalentada: evitar perseguirla
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "trend_strength_ok"]) is False
    assert bool(result.loc[4, "entry_long"]) is False

    frame.loc[4, "adx"] = 8.0  # tendencia demasiado débil
    result = add_market_conditions(frame, params)
    assert bool(result.loc[4, "trend_strength_ok"]) is False


def test_market_conditions_do_not_look_ahead(condition_frame: pd.DataFrame) -> None:
    full = add_market_conditions(condition_frame)
    partial = add_market_conditions(condition_frame.iloc[:6])
    columns = [
        "trend_up_4h",
        "price_above_ema50",
        "reclaim_ema20",
        "rsi_positive",
        "volume_ok",
        "not_extended",
        "entry_long",
        "exit_long",
    ]
    pd.testing.assert_frame_equal(
        full[columns].iloc[:6], partial[columns], check_dtype=True
    )


def test_market_analysis_rejects_invalid_params(condition_frame: pd.DataFrame) -> None:
    with pytest.raises(MarketAnalysisError):
        add_market_conditions(
            condition_frame,
            MarketConditionParams(rsi_entry_min=70, rsi_entry_max=60),
        )


def test_max_adx_must_be_greater_than_min_adx(
    condition_frame: pd.DataFrame,
) -> None:
    with pytest.raises(MarketAnalysisError, match="max_adx"):
        add_market_conditions(
            condition_frame,
            MarketConditionParams(
                regime_filter_enabled=True,
                min_adx=25.0,
                max_adx=20.0,
            ),
        )


def test_signal_builders_and_tags(condition_frame: pd.DataFrame) -> None:
    result = add_market_conditions(condition_frame)
    entries = build_entry_signal(result)
    exits = build_exit_signal(result)
    tags = build_entry_tags(result)
    assert entries.dtype == bool
    assert bool(entries.loc[4]) is True
    assert bool(exits.loc[4]) is False
    assert tags.loc[4] == ENTRY_TAG
    assert tags.loc[0] == ""


def test_strategy_class_contract() -> None:
    path = ROOT / "user_data" / "strategies" / "TrendFollowingStrategy.py"
    spec = importlib.util.spec_from_file_location("TrendFollowingStrategyTest", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    strategy = module.TrendFollowingStrategy
    assert strategy.timeframe == "1h"
    assert strategy.can_short is False
    assert strategy.stoploss == pytest.approx(-0.025)
    assert strategy.use_custom_stoploss is True
    assert strategy.startup_candle_count >= 800
    assert len(strategy.protections) == 2
    assert {protection["method"] for protection in strategy.protections} == {
        "StoplossGuard",
        "CooldownPeriod",
    }
