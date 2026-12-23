"""Pruebas de la lectura de operaciones y métricas del panel."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from config.settings import BotSettings, RiskSettings
from ui.trades import read_trade_state

SCHEMA = """
CREATE TABLE trades (
    id INTEGER PRIMARY KEY,
    pair TEXT,
    is_open INTEGER,
    open_date TEXT,
    close_date TEXT,
    open_rate REAL,
    close_rate REAL,
    amount REAL,
    stake_amount REAL,
    close_profit_abs REAL,
    close_profit REAL,
    exit_reason TEXT,
    fee_open_cost REAL,
    fee_close_cost REAL,
    leverage REAL
)
"""


def _write_db(path: Path, rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(SCHEMA)
    connection.executemany(
        "INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    connection.commit()
    connection.close()


def _row(
    trade_id: int,
    pair: str,
    profit: float | None,
    close_date: str | None,
    *,
    is_open: int = 0,
    reason: str = "take_profit",
) -> tuple:
    return (
        trade_id,
        pair,
        is_open,
        "2026-09-01T00:00:00+00:00",
        close_date,
        100.0,
        101.0,
        0.5,
        50.0,
        profit,
        (profit / 50.0) if profit is not None else None,
        reason,
        0.05,
        0.05,
        1.0,
    )


def _settings() -> BotSettings:
    return BotSettings(risk=RiskSettings(initial_capital=100.0))


def test_missing_database_returns_explainable_empty_state(tmp_path) -> None:
    payload = read_trade_state(_settings(), db_path=tmp_path / "missing.sqlite")
    assert payload["available"] is False
    assert payload["summary"]["closed"] == 0
    assert payload["summary"]["equity"] == pytest.approx(100.0)
    assert payload["equity_curve"] == []
    assert payload["summary"]["max_drawdown_pct"] == pytest.approx(0.0)
    assert payload["summary"]["profit_factor"] == pytest.approx(0.0)


def test_equity_curve_metrics_and_open_trade(tmp_path) -> None:
    db = tmp_path / "trades.sqlite"
    _write_db(
        db,
        [
            _row(1, "BTC/USDT", 2.0, "2026-09-02T00:00:00+00:00"),
            _row(
                2,
                "ETH/USDT",
                -4.0,
                "2026-09-03T00:00:00+00:00",
                reason="stop_loss",
            ),
            _row(3, "ETH/USDT", 3.0, "2026-09-04T00:00:00+00:00"),
            _row(4, "BTC/USDT", None, None, is_open=1),
        ],
    )

    payload = read_trade_state(_settings(), db_path=db, recent_limit=2)

    summary = payload["summary"]
    assert payload["available"] is True
    assert summary["closed"] == 3
    assert summary["open"] == 1
    assert summary["wins"] == 2
    assert summary["losses"] == 1
    assert summary["net_profit"] == pytest.approx(1.0)
    assert summary["equity"] == pytest.approx(101.0)
    assert summary["gross_profit"] == pytest.approx(5.0)
    assert summary["gross_loss"] == pytest.approx(4.0)
    assert summary["profit_factor"] == pytest.approx(1.25)
    assert summary["best_trade"] == pytest.approx(3.0)
    assert summary["worst_trade"] == pytest.approx(-4.0)
    assert summary["avg_trade"] == pytest.approx(1.0 / 3.0)
    # Pico 102 -> valle 98 (-3.92%), luego recupera a 101.
    assert summary["max_drawdown_pct"] == pytest.approx(4.0 / 102.0)
    assert summary["fees"] == pytest.approx(0.30)

    curve = payload["equity_curve"]
    assert [point["equity"] for point in curve] == pytest.approx([102.0, 98.0, 101.0])
    assert [point["pair"] for point in curve] == ["BTC/USDT", "ETH/USDT", "ETH/USDT"]
    assert curve[1]["ts"].startswith("2026-09-03")

    assert len(payload["recent"]) == 2
    assert [trade["id"] for trade in payload["open"]] == [4]
    assert payload["by_pair"]["ETH/USDT"]["closed"] == 2
    assert payload["by_pair"]["ETH/USDT"]["losses"] == 1
    assert payload["by_pair"]["ETH/USDT"]["net_profit"] == pytest.approx(-1.0)
    assert payload["by_pair"]["BTC/USDT"]["wins"] == 1


def test_profit_factor_is_infinite_without_losses(tmp_path) -> None:
    db = tmp_path / "trades.sqlite"
    _write_db(db, [_row(1, "BTC/USDT", 2.0, "2026-09-02T00:00:00+00:00")])
    payload = read_trade_state(_settings(), db_path=db)
    assert payload["summary"]["profit_factor"] is None
    assert payload["summary"]["max_drawdown_pct"] == pytest.approx(0.0)


def test_invalid_table_raises_read_error(tmp_path) -> None:
    db = tmp_path / "trades.sqlite"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE other (id INTEGER)")
    connection.commit()
    connection.close()
    with pytest.raises(Exception, match="trades"):
        read_trade_state(_settings(), db_path=db)
