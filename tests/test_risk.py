"""Pruebas de dimensionamiento y límites de riesgo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from risk.position_sizing import (
    PositionSizingError,
    calculate_position_size,
    risk_based_stake,
    round_down,
    stop_price_from_pct,
)
from risk.risk_manager import (
    RiskLimits,
    RiskManager,
    RiskState,
    TradeOutcome,
    TradeOutcomeTracker,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def limits(**overrides: object) -> RiskLimits:
    base = {
        "risk_per_trade": 0.0075,
        "max_open_trades": 1,
        "max_daily_loss_pct": 0.015,
        "stop_loss_pct": 0.025,
        "max_position_pct": 1.0,
        "max_consecutive_losses": 3,
        "cooldown_after_losses_hours": 12.0,
        "min_stake_quote": 5.0,
    }
    base.update(overrides)
    return RiskLimits(**base)  # type: ignore[arg-type]


def state(**overrides: object) -> RiskState:
    base = {
        "pair": "BTC/USDT",
        "equity": 100.0,
        "available_stake": 100.0,
        "open_trades": 0,
        "entry_price": 100.0,
        "now": NOW,
        "min_stake": 5.0,
        "min_notional": 5.0,
        "max_stake": 100.0,
    }
    base.update(overrides)
    return RiskState(**base)  # type: ignore[arg-type]


def test_risk_based_stake_matches_formula() -> None:
    assert risk_based_stake(100.0, 0.0075, 0.025) == pytest.approx(30.0)
    assert stop_price_from_pct(100.0, 0.025) == pytest.approx(97.5)


def test_position_size_respects_risk_and_stop() -> None:
    position = calculate_position_size(
        equity=100.0,
        risk_per_trade=0.0075,
        entry_price=100.0,
        stop_loss_pct=0.025,
        max_stake=100.0,
        min_stake=5.0,
    )
    assert position.stake == pytest.approx(30.0)
    assert position.amount == pytest.approx(0.30)
    assert position.stop_price == pytest.approx(97.5)
    assert position.risk_amount == pytest.approx(0.75)
    assert position.capped_by_max_stake is False


def test_position_size_is_capped_by_available_balance() -> None:
    position = calculate_position_size(
        equity=100.0,
        risk_per_trade=0.0075,
        entry_price=100.0,
        stop_loss_pct=0.025,
        max_stake=20.0,
        min_stake=5.0,
    )
    assert position.stake == pytest.approx(20.0)
    assert position.risk_amount == pytest.approx(0.5)
    assert position.capped_by_max_stake is True


def test_reject_when_risk_stake_is_below_exchange_minimum() -> None:
    with pytest.raises(PositionSizingError) as excinfo:
        calculate_position_size(
            equity=10.0,
            risk_per_trade=0.0075,
            entry_price=100.0,
            stop_loss_pct=0.025,
            max_stake=10.0,
            min_stake=5.0,
        )
    assert excinfo.value.reason == "below_exchange_minimum"


def test_reject_when_balance_cannot_reach_minimum() -> None:
    with pytest.raises(PositionSizingError) as excinfo:
        calculate_position_size(
            equity=100.0,
            risk_per_trade=0.0075,
            entry_price=100.0,
            stop_loss_pct=0.025,
            max_stake=4.0,
            min_stake=5.0,
        )
    assert excinfo.value.reason == "below_exchange_minimum"


def test_round_down_never_increases_risk() -> None:
    assert round_down(30.129, 2) == 30.12
    assert round_down(0.00019, 4) == 0.0001


def test_manager_approves_valid_entry() -> None:
    manager = RiskManager(limits())
    decision = manager.evaluate_entry(state())
    assert decision.approved is True
    assert decision.stake == pytest.approx(30.0)
    assert decision.checks["sizing"] is True


def test_manager_blocks_second_simultaneous_trade() -> None:
    manager = RiskManager(limits())
    decision = manager.evaluate_entry(state(open_trades=1))
    assert decision.approved is False
    assert decision.reason == "max_open_trades"


def test_manager_blocks_duplicate_pair() -> None:
    manager = RiskManager(limits())
    decision = manager.evaluate_entry(state(open_pairs=("BTC/USDT",)))
    assert decision.approved is False
    assert decision.reason == "duplicate_pair"


def test_manager_blocks_daily_loss_limit() -> None:
    manager = RiskManager(limits())
    manager.tracker.ensure_day(NOW, 100.0)
    manager.record_exit(NOW, -1.5, trade_id=1)
    decision = manager.evaluate_entry(state())
    assert decision.approved is False
    assert decision.reason == "daily_loss_limit"


def test_daily_loss_resets_next_utc_day() -> None:
    manager = RiskManager(limits())
    manager.tracker.ensure_day(NOW, 100.0)
    manager.record_exit(NOW, -1.5, trade_id=1)
    next_day = NOW + timedelta(days=1)
    decision = manager.evaluate_entry(state(now=next_day))
    assert decision.approved is True


def test_manager_blocks_consecutive_losses_during_cooldown() -> None:
    manager = RiskManager(limits())
    manager.tracker.ensure_day(NOW, 100.0)
    for index in range(3):
        manager.record_exit(NOW - timedelta(hours=1), -0.1, trade_id=index)
    decision = manager.evaluate_entry(state())
    assert decision.approved is False
    assert decision.reason == "consecutive_losses_cooldown"


def test_cooldown_expires_and_allows_new_trade() -> None:
    manager = RiskManager(limits())
    manager.tracker.ensure_day(NOW, 100.0)
    for index in range(3):
        manager.record_exit(NOW - timedelta(hours=1), -0.1, trade_id=index)
    later = NOW + timedelta(hours=13)
    decision = manager.evaluate_entry(state(now=later))
    assert decision.approved is True


def test_tracker_is_idempotent_by_trade_id() -> None:
    tracker = TradeOutcomeTracker()
    tracker.record(NOW, -0.5, trade_id=7)
    tracker.record(NOW, -0.5, trade_id=7)
    assert tracker.daily_realized_pnl(NOW) == pytest.approx(-0.5)
    assert tracker.consecutive_losses() == 1


def test_tracker_hydrates_and_computes_metrics() -> None:
    tracker = TradeOutcomeTracker()
    tracker.hydrate(
        [
            TradeOutcome(NOW - timedelta(hours=2), 1.0, 1),
            TradeOutcome(NOW - timedelta(hours=1), -0.5, 2),
        ]
    )
    assert tracker.daily_realized_pnl(NOW) == pytest.approx(0.5)
    assert tracker.consecutive_losses() == 1
    assert tracker.last_loss_time() == NOW - timedelta(hours=1)


def test_manager_rejects_below_exchange_minimum() -> None:
    manager = RiskManager(limits())
    decision = manager.evaluate_entry(state(equity=10.0, available_stake=10.0, max_stake=10.0))
    assert decision.approved is False
    assert decision.reason == "below_exchange_minimum"


def test_manager_rejects_without_equity_or_balance() -> None:
    manager = RiskManager(limits())
    assert manager.evaluate_entry(state(equity=0.0)).reason == "no_equity"
    assert (
        manager.evaluate_entry(state(available_stake=0.0)).reason
        == "no_available_stake"
    )


def test_snapshot_reports_limits() -> None:
    manager = RiskManager(limits())
    manager.tracker.ensure_day(NOW, 100.0)
    snapshot = manager.snapshot(NOW)
    assert snapshot["daily_loss_limit_quote"] == pytest.approx(1.5)
    assert snapshot["consecutive_losses"] == 0
