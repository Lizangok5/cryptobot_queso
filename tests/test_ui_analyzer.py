"""Pruebas del análisis compartido y del analizador del panel."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from analytics.market_context import analyze, build_pair_view
from config.settings import EXAMPLE_CONFIG_PATH, load_settings
from ui.analyzer import LiveDataError, MarketAnalyzer


@pytest.fixture
def settings():
    return load_settings(EXAMPLE_CONFIG_PATH)


def _frames(ohlcv_frame: pd.DataFrame) -> dict[str, tuple[pd.DataFrame, pd.DataFrame]]:
    return {
        pair: (ohlcv_frame.copy(), ohlcv_frame.copy())
        for pair in ("BTC/USDT", "ETH/USDT")
    }


def test_build_pair_view_serializes_conditions(ohlcv_frame, settings) -> None:
    now = datetime.now(UTC)
    view = build_pair_view(
        settings,
        "BTC/USDT",
        ohlcv_frame.copy(),
        ohlcv_frame.copy(),
        now,
        series_length=25,
    )
    payload = view.to_dict()
    assert payload["pair"] == "BTC/USDT"
    assert set(payload) >= {
        "close",
        "rsi",
        "adx",
        "conditions",
        "series",
        "last_candle",
        "candles",
    }
    assert len(payload["series"]) == 25
    assert isinstance(payload["conditions"]["trend_up_4h"], bool)
    assert payload["candles"] > 200


def test_analyze_offline_payload(ohlcv_frame, settings, tmp_path) -> None:
    now = datetime.now(UTC)
    analysis = analyze(
        settings,
        now,
        frames=_frames(ohlcv_frame),
        db_path=tmp_path / "missing.sqlite",
        strict=False,
    )
    payload = analysis.to_dict()
    assert payload["session"]["tradeable"] in {True, False}
    assert payload["session"]["timezone"] == "UTC"
    assert payload["session"]["hour_local"] == payload["session"]["hour_utc"]
    assert payload["session"]["timezone_label"] == "UTC"
    assert payload["decision"]["action"] in {
        "operar",
        "esperar",
        "no_operar",
        "gestionar_salida",
    }
    assert payload["risk"]["db_available"] is False
    assert len(payload["pairs"]) == 2
    assert payload["errors"] == {}


def test_analyzer_offline_cycle_uses_local_frames(
    ohlcv_frame, settings, monkeypatch
) -> None:
    import analytics.market_context as context

    monkeypatch.setattr(
        context,
        "local_frames",
        lambda _settings, pair: (ohlcv_frame.copy(), ohlcv_frame.copy()),
    )
    analyzer = MarketAnalyzer(lambda: settings, live=False)
    analyzer._run_cycle()
    status = analyzer.status()
    assert status["available"] is True
    assert status["source_mode"] == "local"
    assert status["cycle"] == 1
    assert status["last_error"] is None
    assert len(status["pairs"]) == 2
    assert all(pair["data_source"] == "local" for pair in status["pairs"])


def test_analyzer_reports_live_fallback(ohlcv_frame, settings, monkeypatch) -> None:
    import analytics.market_context as context

    monkeypatch.setattr(
        context,
        "local_frames",
        lambda _settings, pair: (ohlcv_frame.copy(), ohlcv_frame.copy()),
    )

    def fail(self, pair: str, timeframe: str, limit: int):
        raise LiveDataError("sin red")

    monkeypatch.setattr("ui.analyzer.LiveMarketData.load", fail)
    analyzer = MarketAnalyzer(lambda: settings, live=True)
    analyzer._run_cycle()
    status = analyzer.status()
    assert status["available"] is True
    assert status["source_mode"] == "local"
    assert all(pair["live_error"] == "sin red" for pair in status["pairs"])


def test_analyzer_interval_is_clamped(settings) -> None:
    analyzer = MarketAnalyzer(lambda: settings, live=False)
    assert analyzer.set_interval(1) == 15
    assert analyzer.set_interval(99999) == 3600
    assert analyzer.set_interval(90) == 90


def test_analyzer_cycle_increments(ohlcv_frame, settings, monkeypatch) -> None:
    import analytics.market_context as context

    monkeypatch.setattr(
        context,
        "local_frames",
        lambda _settings, pair: (ohlcv_frame.copy(), ohlcv_frame.copy()),
    )
    analyzer = MarketAnalyzer(lambda: settings, live=False)
    analyzer._run_cycle()
    analyzer._run_cycle()
    assert analyzer.status()["cycle"] == 2


def test_empty_payload_reports_no_data(settings) -> None:
    analyzer = MarketAnalyzer(lambda: settings, live=False)
    status = analyzer.status()
    assert status["available"] is False
    assert status["pairs"] == []
    assert status["session"] is None
    assert status["running"] is False


def test_analyzer_start_stop(settings) -> None:
    analyzer = MarketAnalyzer(lambda: settings, live=False, interval_seconds=15)
    analyzer.start()
    try:
        assert analyzer.status()["running"] is True
    finally:
        analyzer.stop()
    assert analyzer.status()["running"] is False


def test_session_window_matches_config(ohlcv_frame, settings, tmp_path) -> None:
    now = datetime(2026, 5, 6, 14, 30, tzinfo=UTC)  # miércoles dentro de 12-20 UTC
    analysis = analyze(
        settings,
        now,
        frames=_frames(ohlcv_frame),
        db_path=tmp_path / "missing.sqlite",
        strict=False,
    )
    assert analysis.session.tradeable is True
    weekend = now + timedelta(days=3)
    analysis = analyze(
        settings,
        weekend,
        frames=_frames(ohlcv_frame),
        db_path=tmp_path / "missing.sqlite",
        strict=False,
    )
    assert analysis.session.tradeable is False
