"""Lectura de sólo lectura del estado de operaciones de Freqtrade.

El panel no escribe en ``tradesv3.dryrun.sqlite``: abre la base con ``mode=ro`` y
resume operaciones abiertas, cerradas y equity simulado. Si la base todavía no
existe (el bot nunca arrancó) devuelve un estado vacío explicable.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import REPO_ROOT, BotSettings

TRADE_DB_RELATIVE_PATH = Path("user_data") / "tradesv3.dryrun.sqlite"


class TradeReadError(RuntimeError):
    """La base de Freqtrade no se pudo leer."""


def read_trade_state(
    settings: BotSettings,
    *,
    db_path: str | Path | None = None,
    recent_limit: int = 12,
) -> dict[str, Any]:
    """Resumen serializable de operaciones y equity simulado."""
    path = Path(db_path) if db_path is not None else REPO_ROOT / TRADE_DB_RELATIVE_PATH
    empty = {
        "available": False,
        "path": str(path),
        "open": [],
        "recent": [],
        "summary": {
            "closed": 0,
            "open": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "net_profit": 0.0,
            "equity": settings.risk.initial_capital,
            "initial_capital": settings.risk.initial_capital,
            "fees": 0.0,
            "gross_profit": 0.0,
            "gross_loss": 0.0,
            "profit_factor": 0.0,
            "avg_win": 0.0,
            "avg_loss": 0.0,
            "avg_trade": 0.0,
            "best_trade": 0.0,
            "worst_trade": 0.0,
            "max_drawdown_pct": 0.0,
        },
        "by_pair": {},
        "equity_curve": [],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if not path.exists():
        return empty

    try:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "trades" not in tables:
                raise TradeReadError(
                    f"La base {path.name} no contiene la tabla 'trades'."
                )
            rows = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM trades ORDER BY id DESC"
                ).fetchall()
            ]
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise TradeReadError(f"No se pudo leer {path}: {exc}") from exc

    open_trades = [_normalize(row) for row in rows if _truthy(row.get("is_open"))]
    closed_trades = [
        _normalize(row, closed=True)
        for row in rows
        if not _truthy(row.get("is_open"))
    ]

    profits = [trade["profit_abs"] for trade in closed_trades]
    wins = [profit for profit in profits if profit > 0]
    losses = [profit for profit in profits if profit < 0]
    net_profit = float(sum(profits))
    gross_profit = float(sum(wins))
    gross_loss = float(abs(sum(losses)))
    fees = float(sum(trade["fees"] for trade in closed_trades))

    profit_factor: float | None
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = None  # Sin pérdidas: matemáticamente infinito.
    else:
        profit_factor = 0.0

    initial_capital = float(settings.risk.initial_capital)
    ordered_closed = sorted(
        closed_trades,
        key=lambda trade: (
            trade["close_date"] or trade["open_date"] or "",
            trade["id"] or 0,
        ),
    )
    equity = initial_capital
    peak = equity
    max_drawdown_pct = 0.0
    equity_curve: list[dict[str, Any]] = []
    for trade in ordered_closed:
        equity += trade["profit_abs"]
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown_pct = max(max_drawdown_pct, (peak - equity) / peak)
        equity_curve.append(
            {
                "ts": trade["close_date"],
                "pair": trade["pair"],
                "pnl": trade["profit_abs"],
                "equity": equity,
            }
        )

    by_pair: dict[str, dict[str, Any]] = {}
    for trade in closed_trades:
        stats = by_pair.setdefault(
            trade["pair"],
            {"closed": 0, "wins": 0, "losses": 0, "net_profit": 0.0},
        )
        stats["closed"] += 1
        stats["wins"] += 1 if trade["profit_abs"] > 0 else 0
        stats["losses"] += 1 if trade["profit_abs"] < 0 else 0
        stats["net_profit"] += trade["profit_abs"]

    recovered = {
        "available": True,
        "path": str(path),
        "open": open_trades,
        "recent": closed_trades[: max(0, recent_limit)],
        "summary": {
            "closed": len(closed_trades),
            "open": len(open_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": (len(wins) / len(closed_trades)) if closed_trades else 0.0,
            "net_profit": net_profit,
            "equity": initial_capital + net_profit,
            "initial_capital": initial_capital,
            "fees": fees,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "profit_factor": profit_factor,
            "avg_win": (gross_profit / len(wins)) if wins else 0.0,
            "avg_loss": (sum(losses) / len(losses)) if losses else 0.0,
            "avg_trade": (net_profit / len(closed_trades)) if closed_trades else 0.0,
            "best_trade": max(profits) if profits else 0.0,
            "worst_trade": min(profits) if profits else 0.0,
            "max_drawdown_pct": max_drawdown_pct,
        },
        "by_pair": by_pair,
        "equity_curve": equity_curve,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    return recovered


def _normalize(row: dict[str, Any], *, closed: bool = False) -> dict[str, Any]:
    profit_abs = row.get("close_profit_abs")
    if profit_abs is None:
        profit_abs = row.get("profit_abs")
    if profit_abs is None and row.get("profit_ratio") is not None:
        stake = _number(row.get("stake_amount"))
        profit_abs = stake * _number(row.get("profit_ratio"))

    fee_open = _number(row.get("fee_open_cost"))
    fee_close = _number(row.get("fee_close_cost"))
    if not fee_open and not fee_close:
        stake = _number(row.get("stake_amount"))
        fee_open = stake * _number(row.get("fee_open"))
        fee_close = stake * (_number(row.get("fee_close")) if closed else 0.0)

    return {
        "id": row.get("id"),
        "pair": str(row.get("pair") or ""),
        "is_open": bool(row.get("is_open")),
        "open_date": _date_text(row.get("open_date")),
        "close_date": _date_text(row.get("close_date")),
        "open_rate": _number(row.get("open_rate")),
        "close_rate": _number(row.get("close_rate")),
        "amount": _number(row.get("amount")),
        "stake_amount": _number(row.get("stake_amount")),
        "profit_abs": _number(profit_abs),
        "profit_ratio": _number(row.get("close_profit") or row.get("profit_ratio")),
        "exit_reason": row.get("exit_reason"),
        "fees": fee_open + fee_close,
        "leverage": _number(row.get("leverage"), default=1.0),
    }


def _number(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def _date_text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 1e11:
            timestamp /= 1000.0
        return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()
    return str(value)
