"""Pruebas de métricas de rendimiento y adaptadores de lectura."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analytics.performance import (
    PerformanceError,
    TradeRecord,
    calculate_performance,
    equity_curve,
    format_metric,
    max_drawdown_pct,
)
from analytics.trade_statistics import (
    format_report,
    latest_backtest_result,
    load_backtest_result,
    load_trades_from_sqlite,
    per_pair_statistics,
    summarize,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def trade(
    profit: float,
    *,
    pair: str = "BTC/USDT",
    hours_ago: int = 1,
    fee_open_cost: float = 0.03,
    fee_close_cost: float = 0.03,
) -> TradeRecord:
    return TradeRecord(
        pair=pair,
        profit_abs=profit,
        profit_ratio=profit / 30.0,
        stake_amount=30.0,
        fee_open_cost=fee_open_cost,
        fee_close_cost=fee_close_cost,
        close_date=NOW - timedelta(hours=hours_ago),
    )


def test_performance_metrics_are_correct() -> None:
    trades = [
        trade(10.0, hours_ago=3, fee_open_cost=0.03, fee_close_cost=0.04),
        trade(-5.0, pair="ETH/USDT", hours_ago=2),
        trade(2.0, hours_ago=1),
    ]
    summary = calculate_performance(trades, 100.0)

    assert summary["num_trades"] == 3
    assert summary["winning_trades"] == 2
    assert summary["losing_trades"] == 1
    assert summary["win_rate"] == pytest.approx(2 / 3)
    assert summary["net_profit_abs"] == pytest.approx(7.0)
    assert summary["final_balance"] == pytest.approx(107.0)
    assert summary["profit_factor"] == pytest.approx(12.0 / 5.0)
    assert summary["avg_win"] == pytest.approx(6.0)
    assert summary["avg_loss"] == pytest.approx(-5.0)
    assert summary["max_drawdown_pct"] == pytest.approx(5.0 / 110.0)
    assert summary["total_fees"] == pytest.approx(0.19)


def test_profit_factor_without_losses_is_undefined() -> None:
    summary = calculate_performance([trade(10.0), trade(5.0)], 100.0)
    assert summary["profit_factor"] is None
    assert format_metric(None) == "∞"


def test_max_drawdown_from_equity_curve() -> None:
    trades = [trade(-10.0, hours_ago=2), trade(5.0, hours_ago=1)]
    assert max_drawdown_pct(trades, 100.0) == pytest.approx(0.10)
    curve = equity_curve(trades, 100.0)
    assert [point["equity"] for point in curve] == pytest.approx([90.0, 95.0])


def test_summary_includes_per_pair_breakdown() -> None:
    trades = [trade(10.0, hours_ago=2), trade(-5.0, pair="ETH/USDT", hours_ago=1)]
    summary = summarize(trades, 100.0)
    assert summary["by_pair"]["BTC/USDT"]["num_trades"] == 1
    assert summary["by_pair"]["ETH/USDT"]["net_profit_abs"] == pytest.approx(-5.0)
    report = format_report(summary)
    assert "Profit factor" in report
    assert "BTC/USDT" in report


def test_per_pair_statistics_empty() -> None:
    assert per_pair_statistics([], 100.0) == {}


def test_trade_record_parses_millisecond_timestamps() -> None:
    record = TradeRecord.from_mapping(
        {
            "pair": "BTC/USDT",
            "profit_abs": 1.0,
            "stake_amount": 10.0,
            "open_timestamp": 1700000000000,
            "close_timestamp": 1700003600000,
            "is_open": False,
        }
    )
    assert record.close_date is not None
    assert record.close_date.year == 2023


def test_trade_record_computes_fees_from_orders() -> None:
    record = TradeRecord.from_mapping(
        {
            "pair": "BTC/USDT",
            "profit_abs": 1.0,
            "stake_amount": 1000.0,
            "fee_open": 0.001,
            "fee_close": 0.001,
            "orders": [
                {"cost": 1000.0, "ft_is_entry": True},
                {"cost": 1100.0, "ft_is_entry": False},
            ],
        }
    )
    assert record.fee_open_cost == pytest.approx(1.0)
    assert record.fee_close_cost == pytest.approx(1.1)
    assert record.total_fee == pytest.approx(2.1)


def test_load_backtest_nested_strategy_format(tmp_path: Path) -> None:
    payload = {
        "strategy": {
            "TrendFollowingStrategy": {
                "trades": [
                    {
                        "pair": "ETH/USDT",
                        "profit_abs": -0.3,
                        "profit_ratio": -0.01,
                        "stake_amount": 30.0,
                        "close_date": "2026-01-15 10:00:00+00:00",
                        "is_open": False,
                    }
                ]
            }
        }
    }
    path = tmp_path / "nested.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    trades = load_backtest_result(path)
    assert len(trades) == 1
    assert trades[0].pair == "ETH/USDT"


def test_load_backtest_zip_ignores_config_and_meta(tmp_path: Path) -> None:
    path = tmp_path / "result.zip"
    trades_payload = {
        "strategy": {
            "TrendFollowingStrategy": {
                "trades": [
                    {
                        "pair": "BTC/USDT",
                        "profit_abs": 2.0,
                        "profit_ratio": 0.02,
                        "stake_amount": 100.0,
                        "close_date": "2026-01-15 10:00:00+00:00",
                        "is_open": False,
                    }
                ]
            }
        }
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("result_config.json", json.dumps({"pair_whitelist": []}))
        archive.writestr("result.json", json.dumps(trades_payload))
    trades = load_backtest_result(path)
    assert len(trades) == 1
    assert trades[0].profit_abs == pytest.approx(2.0)


def test_load_backtest_rejects_meta_file(tmp_path: Path) -> None:
    path = tmp_path / "backtest-result-2026.meta.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(PerformanceError, match="metadatos"):
        load_backtest_result(path)


def test_latest_backtest_result_uses_marker(tmp_path: Path) -> None:
    old = tmp_path / "backtest-result-old.zip"
    new = tmp_path / "backtest-result-new.zip"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    (tmp_path / ".last_result.json").write_text(
        json.dumps({"latest_backtest": old.name}), encoding="utf-8"
    )
    assert latest_backtest_result(tmp_path) == old


def test_latest_backtest_result_ignores_meta(tmp_path: Path) -> None:
    meta = tmp_path / "backtest-result-2026.meta.json"
    meta.write_text("{}", encoding="utf-8")
    result = tmp_path / "backtest-result-2026.zip"
    result.write_bytes(b"zip")
    assert latest_backtest_result(tmp_path) == result


def test_latest_backtest_result_empty_directory(tmp_path: Path) -> None:
    assert latest_backtest_result(tmp_path) is None


def test_load_backtest_json(tmp_path: Path) -> None:
    payload = {
        "trades": [
            {
                "pair": "BTC/USDT",
                "profit_abs": 3.5,
                "profit_ratio": 0.01,
                "stake_amount": 30.0,
                "close_date": "2026-01-15 10:00:00",
                "is_open": False,
            }
        ]
    }
    path = tmp_path / "result.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    trades = load_backtest_result(path)
    assert len(trades) == 1
    assert trades[0].profit_abs == pytest.approx(3.5)


def test_load_sqlite_reads_freqtrade_schema(tmp_path: Path) -> None:
    path = tmp_path / "tradesv3.sqlite"
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            """
            CREATE TABLE trades (
                id INTEGER PRIMARY KEY,
                pair TEXT,
                stake_amount REAL,
                close_profit_abs REAL,
                close_profit REAL,
                fee_open_cost REAL,
                fee_close_cost REAL,
                fee_open REAL,
                fee_close REAL,
                open_date TEXT,
                close_date TEXT,
                is_open INTEGER
            )
            """
        )
        connection.execute(
            "INSERT INTO trades VALUES (1, 'BTC/USDT', 30.0, 2.5, 0.01, 0.03, 0.03, 0.001, 0.001, "
            "'2026-01-15 08:00:00', '2026-01-15 10:00:00', 0)"
        )
        connection.commit()
    finally:
        connection.close()

    trades = load_trades_from_sqlite(path)
    assert len(trades) == 1
    assert trades[0].trade_id == 1
    assert trades[0].profit_abs == pytest.approx(2.5)


def test_load_missing_files_raise(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_backtest_result(tmp_path / "missing.json")
    with pytest.raises(FileNotFoundError):
        load_trades_from_sqlite(tmp_path / "missing.sqlite")


def test_invalid_payload_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"no_trades": []}), encoding="utf-8")
    with pytest.raises(PerformanceError):
        load_backtest_result(path)
