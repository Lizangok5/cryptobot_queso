"""Métricas de rendimiento calculadas a partir de operaciones cerradas.

Freqtrade es la fuente de verdad de las operaciones. Este módulo no simula
trades: recibe registros ya cerrados (del backtest o de la base SQLite de
Freqtrade) y calcula las métricas solicitadas de forma reproducible.

Convenciones:
- ``profit_abs`` se interpreta como beneficio neto en moneda cotizada (USDT),
  tal como lo reporta Freqtrade (incluye comisiones).
- Las comisiones se reportan aparte usando ``fee_open_cost`` y
  ``fee_close_cost`` cuando existen; si no, se estiman con las tasas.
- El drawdown se calcula sobre una curva de equity que parte del capital
  inicial y suma beneficios netos en orden de cierre.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import mean
from typing import Any


class PerformanceError(ValueError):
    """Datos de operaciones inválidos o insuficientes."""


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 1e11:  # Freqtrade usa milisegundos en *_timestamp
            timestamp /= 1000.0
        parsed = datetime.fromtimestamp(timestamp, tz=UTC)
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                raise PerformanceError(f"Fecha no reconocida: {value!r}")
    else:
        raise PerformanceError(f"Tipo de fecha no soportado: {type(value)!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise PerformanceError(f"Valor numérico inválido: {value!r}") from exc
    if not math.isfinite(result):
        raise PerformanceError(f"Valor no finito: {value!r}")
    return result


@dataclass(frozen=True)
class TradeRecord:
    """Operación normalizada, independiente del formato de origen."""

    pair: str
    profit_abs: float
    profit_ratio: float
    stake_amount: float
    fee_open_cost: float = 0.0
    fee_close_cost: float = 0.0
    fee_open: float = 0.0
    fee_close: float = 0.0
    open_date: datetime | None = None
    close_date: datetime | None = None
    is_open: bool = False
    trade_id: int | None = None

    @property
    def is_win(self) -> bool:
        return self.profit_abs > 0

    @property
    def is_loss(self) -> bool:
        return self.profit_abs < 0

    @property
    def total_fee(self) -> float:
        if self.fee_open_cost or self.fee_close_cost:
            return self.fee_open_cost + self.fee_close_cost
        return self.stake_amount * (self.fee_open + self.fee_close)

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> TradeRecord:
        """Normaliza una fila de Freqtrade (JSON de backtest o SQLite)."""
        if not isinstance(raw, Mapping):
            raise PerformanceError("Cada operación debe ser un objeto.")
        pair = str(raw.get("pair") or "")
        if not pair:
            raise PerformanceError("La operación no tiene 'pair'.")

        profit_abs = raw.get("profit_abs")
        if profit_abs is None:
            profit_abs = raw.get("close_profit_abs", 0.0)
        profit_ratio = raw.get("profit_ratio")
        if profit_ratio is None:
            profit_ratio = raw.get("close_profit", 0.0)

        open_date = _parse_datetime(raw.get("open_date") or raw.get("open_timestamp"))
        close_date = _parse_datetime(raw.get("close_date") or raw.get("close_timestamp"))
        if close_date is None and raw.get("close_timestamp") is not None:
            close_date = _parse_datetime(raw.get("close_timestamp"))

        fee_open = _as_float(raw.get("fee_open"), 0.0)
        fee_close = _as_float(raw.get("fee_close"), 0.0)
        fee_open_cost = _as_float(raw.get("fee_open_cost"), 0.0)
        fee_close_cost = _as_float(raw.get("fee_close_cost"), 0.0)
        if not (fee_open_cost or fee_close_cost):
            fee_open_cost, fee_close_cost = _fees_from_orders(
                raw.get("orders"), fee_open, fee_close
            )

        trade_id = raw.get("trade_id", raw.get("id"))
        return cls(
            pair=pair,
            profit_abs=_as_float(profit_abs),
            profit_ratio=_as_float(profit_ratio),
            stake_amount=_as_float(raw.get("stake_amount"), 0.0),
            fee_open_cost=fee_open_cost,
            fee_close_cost=fee_close_cost,
            fee_open=fee_open,
            fee_close=fee_close,
            open_date=open_date,
            close_date=close_date,
            is_open=bool(raw.get("is_open", False)),
            trade_id=int(trade_id) if trade_id is not None else None,
        )


def _fees_from_orders(
    orders: Any,
    fee_open: float,
    fee_close: float,
) -> tuple[float, float]:
    """Calcula comisiones absolutas desde las órdenes del trade, si existen."""
    if not isinstance(orders, list):
        return 0.0, 0.0
    open_cost = 0.0
    close_cost = 0.0
    for order in orders:
        if not isinstance(order, Mapping):
            continue
        cost = _as_float(order.get("cost"), 0.0)
        if order.get("ft_is_entry"):
            open_cost += cost * fee_open
        else:
            close_cost += cost * fee_close
    return open_cost, close_cost


def closed_trades(trades: Iterable[TradeRecord]) -> list[TradeRecord]:
    return [trade for trade in trades if not trade.is_open]


def equity_curve(
    trades: Sequence[TradeRecord],
    initial_balance: float,
) -> list[dict[str, Any]]:
    """Curva de equity tras cada cierre, ordenada por fecha de cierre."""
    if initial_balance <= 0:
        raise PerformanceError("initial_balance debe ser > 0.")
    ordered = sorted(
        closed_trades(trades),
        key=lambda trade: trade.close_date or datetime.min.replace(tzinfo=UTC),
    )
    equity = float(initial_balance)
    curve: list[dict[str, Any]] = []
    for index, trade in enumerate(ordered, start=1):
        equity += trade.profit_abs
        curve.append(
            {
                "index": index,
                "close_date": trade.close_date,
                "pair": trade.pair,
                "profit_abs": trade.profit_abs,
                "equity": equity,
            }
        )
    return curve


def max_drawdown_pct(
    trades: Sequence[TradeRecord],
    initial_balance: float,
) -> float:
    """Drawdown máximo pico-valle sobre la curva de equity, en porcentaje."""
    curve = equity_curve(trades, initial_balance)
    peak = float(initial_balance)
    max_drawdown = 0.0
    for point in curve:
        equity = float(point["equity"])
        peak = max(peak, equity)
        if peak > 0:
            drawdown = (peak - equity) / peak
            max_drawdown = max(max_drawdown, drawdown)
    return max_drawdown


def calculate_performance(
    trades: Iterable[TradeRecord],
    initial_balance: float,
) -> dict[str, Any]:
    """Calcula el conjunto de métricas solicitado por la especificación."""
    if initial_balance <= 0:
        raise PerformanceError("initial_balance debe ser > 0.")

    all_trades = list(trades)
    closed = closed_trades(all_trades)
    profits = [trade.profit_abs for trade in closed]
    wins = [profit for profit in profits if profit > 0]
    losses = [profit for profit in profits if profit < 0]
    breakeven = [profit for profit in profits if profit == 0]

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    net_profit = sum(profits)
    total_fees = sum(trade.total_fee for trade in closed)

    profit_factor: float | None
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = None  # Sin pérdidas: matemáticamente infinito.
    else:
        profit_factor = 0.0

    win_rate = len(wins) / len(closed) if closed else 0.0
    avg_win = mean(wins) if wins else 0.0
    avg_loss = mean(losses) if losses else 0.0
    expectancy = net_profit / len(closed) if closed else 0.0

    dates = [trade.close_date for trade in closed if trade.close_date is not None]
    return {
        "initial_balance": float(initial_balance),
        "final_balance": float(initial_balance + net_profit),
        "num_trades": len(closed),
        "num_open_trades": len(all_trades) - len(closed),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "breakeven_trades": len(breakeven),
        "win_rate": win_rate,
        "net_profit_abs": net_profit,
        "net_profit_pct": net_profit / initial_balance,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": profit_factor,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "avg_trade": expectancy,
        "expectancy": expectancy,
        "largest_win": max(wins) if wins else 0.0,
        "largest_loss": min(losses) if losses else 0.0,
        "total_fees": total_fees,
        "max_drawdown_pct": max_drawdown_pct(closed, initial_balance),
        "first_trade": min(dates) if dates else None,
        "last_trade": max(dates) if dates else None,
        "pairs": sorted({trade.pair for trade in closed}),
    }


def format_metric(value: Any) -> str:
    """Formato legible y estable para reportes de consola."""
    if value is None:
        return "∞"
    if isinstance(value, float):
        return f"{value:,.4f}"
    return str(value)
