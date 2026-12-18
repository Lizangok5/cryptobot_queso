"""Configuración común de pytest y datos sintéticos reproducibles."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Las pruebas usan siempre el ejemplo seguro, nunca una config local editada.
os.environ.setdefault("CRYPTOBOT_CONFIG", str(ROOT / "config" / "config.example.json"))


@pytest.fixture
def ohlcv_frame() -> pd.DataFrame:
    """320 velas horarias deterministas con tendencia y oscilación."""
    rng = np.random.default_rng(42)
    periods = 320
    dates = pd.date_range("2024-01-01", periods=periods, freq="h", tz="UTC")
    trend = np.linspace(100.0, 180.0, periods)
    oscillation = np.sin(np.arange(periods) / 7.0) * 4.0
    noise = rng.normal(0, 0.3, periods)
    close = trend + oscillation + noise
    open_ = close + rng.normal(0, 0.2, periods)
    high = np.maximum(open_, close) + rng.uniform(0.2, 1.0, periods)
    low = np.minimum(open_, close) - rng.uniform(0.2, 1.0, periods)
    volume = rng.uniform(50, 150, periods)
    return pd.DataFrame(
        {
            "date": dates,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


@pytest.fixture
def condition_frame() -> pd.DataFrame:
    """Dataframe mínimo con todas las columnas que consume el análisis."""
    rows = 8
    frame = pd.DataFrame(
        {
            "close": [99.0] * rows,
            "ema20": [100.0] * rows,
            "ema50": [98.0] * rows,
            "ema200": [90.0] * rows,
            "ema50_4h": [95.0] * rows,
            "ema200_4h": [80.0] * rows,
            "close_4h": [100.0] * rows,
            "rsi": [60.0] * rows,
            "atr": [1.0] * rows,
            "volume": [100.0] * rows,
            "volume_sma": [50.0] * rows,
        }
    )
    # Fila 4: recuperación de EMA20 con impulso y volumen suficientes.
    frame.loc[3, "close"] = 99.5
    frame.loc[4, "close"] = 101.0
    frame.loc[4, "ema20"] = 100.5
    frame.loc[4, "volume"] = 200.0
    return frame
