"""Reportes de operaciones y adaptadores de lectura para Freqtrade.

Fuentes soportadas:
- JSON/ZIP exportado por ``freqtrade backtesting --export trades``.
- Base SQLite de Freqtrade en modo sólo lectura (nunca se escribe en ella).

La base de datos de Freqtrade es un detalle interno del motor. El adaptador
valida la tabla y las columnas y falla con un mensaje claro si cambia el
esquema; no se asume silenciosamente que exista.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from analytics.performance import (
    PerformanceError,
    TradeRecord,
    calculate_performance,
    format_metric,
)


def summarize(
    trades: Iterable[TradeRecord | Mapping[str, Any]],
    initial_balance: float,
) -> dict[str, Any]:
    """Calcula métricas globales y por par."""
    normalized = [
        trade if isinstance(trade, TradeRecord) else TradeRecord.from_mapping(trade)
        for trade in trades
    ]
    summary = calculate_performance(normalized, initial_balance)
    summary["by_pair"] = per_pair_statistics(normalized, initial_balance)
    return summary


def per_pair_statistics(
    trades: Sequence[TradeRecord],
    initial_balance: float,
) -> dict[str, dict[str, Any]]:
    """Métricas básicas agrupadas por par (el capital inicial se reparte sólo a efectos de ratio)."""
    closed = [trade for trade in trades if not trade.is_open]
    pairs = sorted({trade.pair for trade in closed})
    result: dict[str, dict[str, Any]] = {}
    for pair in pairs:
        pair_trades = [trade for trade in closed if trade.pair == pair]
        profits = [trade.profit_abs for trade in pair_trades]
        wins = sum(1 for profit in profits if profit > 0)
        result[pair] = {
            "num_trades": len(pair_trades),
            "net_profit_abs": sum(profits),
            "win_rate": wins / len(pair_trades) if pair_trades else 0.0,
            "total_fees": sum(trade.total_fee for trade in pair_trades),
            "avg_trade": sum(profits) / len(pair_trades) if pair_trades else 0.0,
            "max_drawdown_pct": calculate_performance(
                pair_trades, initial_balance
            )["max_drawdown_pct"],
        }
    return result


def format_report(summary: Mapping[str, Any]) -> str:
    """Reporte en texto pensado para consola y para el README."""
    lines = [
        "=" * 56,
        "CryptoBot — estadísticas de rendimiento",
        "=" * 56,
        f"Capital inicial:        {summary['initial_balance']:.2f} USDT",
        f"Capital final:          {summary['final_balance']:.2f} USDT",
        f"Rentabilidad neta:      {summary['net_profit_pct']:.2%}",
        f"Beneficio neto:         {summary['net_profit_abs']:.2f} USDT",
        f"Operaciones cerradas:   {summary['num_trades']}",
        f"Operaciones abiertas:   {summary['num_open_trades']}",
        f"Ganadoras / perdedoras: {summary['winning_trades']} / {summary['losing_trades']}",
        f"Porcentaje de acierto:  {summary['win_rate']:.2%}",
        f"Ganancia media:         {summary['avg_win']:.2f} USDT",
        f"Pérdida media:          {summary['avg_loss']:.2f} USDT",
        f"Profit factor:          {format_metric(summary['profit_factor'])}",
        f"Drawdown máximo:        {summary['max_drawdown_pct']:.2%}",
        f"Comisiones totales:     {summary['total_fees']:.2f} USDT",
    ]
    if summary.get("first_trade") and summary.get("last_trade"):
        lines.append(
            f"Período:                {summary['first_trade']} → {summary['last_trade']}"
        )
    if summary.get("pairs"):
        lines.append(f"Pares:                  {', '.join(summary['pairs'])}")

    by_pair = summary.get("by_pair") or {}
    if by_pair:
        lines.extend(["", "Por par:", "-" * 56])
        for pair, stats in by_pair.items():
            lines.append(
                f"{pair:<10} trades={stats['num_trades']:>3} "
                f"neto={stats['net_profit_abs']:>9.2f} USDT "
                f"acierto={stats['win_rate']:.1%} "
                f"DD={stats['max_drawdown_pct']:.1%}"
            )
    lines.append("=" * 56)
    return "\n".join(lines)


def _is_auxiliary_json(name: str) -> bool:
    """Metadatos y copia de configuración no contienen operaciones."""
    lowered = name.lower()
    return lowered.endswith(".meta.json") or "_config.json" in lowered


def _load_json_payload(path: Path) -> Any:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            candidates = [
                name
                for name in archive.namelist()
                if name.lower().endswith(".json") and not _is_auxiliary_json(name)
            ]
            if not candidates:
                raise PerformanceError(f"El ZIP no contiene JSON de operaciones: {path}")
            # El JSON principal es el único que no es metadatos; si hubiera
            # varios, se devuelve el primero con una lista de trades.
            for name in candidates:
                with archive.open(name) as handle:
                    payload = json.load(handle)
                if _extract_raw_trades(payload) is not None:
                    return payload
            raise PerformanceError(f"El ZIP no contiene operaciones: {path}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _extract_raw_trades(payload: Any) -> list[Any] | None:
    """Localiza la lista de operaciones en los formatos de Freqtrade.

    Freqtrade 2026.10 exporta ``{"strategy": {"Nombre": {"trades": [...]}}}``;
    versiones anteriores exportaban ``{"trades": [...]}`` o una lista directa.
    """
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, Mapping):
        return None
    direct = payload.get("trades")
    if isinstance(direct, list):
        return direct
    strategy = payload.get("strategy")
    if isinstance(strategy, Mapping):
        collected: list[Any] = []
        for result in strategy.values():
            if isinstance(result, Mapping) and isinstance(result.get("trades"), list):
                collected.extend(result["trades"])
        if collected:
            return collected
    return None


def load_backtest_result(path: str | Path) -> list[TradeRecord]:
    """Lee las operaciones de un resultado de backtest de Freqtrade."""
    result_path = Path(path)
    if not result_path.exists():
        raise FileNotFoundError(f"No existe el resultado: {result_path}")
    if _is_auxiliary_json(result_path.name):
        raise PerformanceError(
            f"{result_path.name} son metadatos, no operaciones. "
            "Usá el ZIP o el JSON principal del backtest."
        )
    payload = _load_json_payload(result_path)
    raw_trades = _extract_raw_trades(payload)
    if raw_trades is None:
        raise PerformanceError(
            "El resultado no contiene una lista 'trades' reconocible."
        )
    return [TradeRecord.from_mapping(trade) for trade in raw_trades]


def latest_backtest_result(backtest_dir: str | Path) -> Path | None:
    """Devuelve el resultado más reciente del directorio de backtests.

    Prioriza ``.last_result.json`` (lo escribe Freqtrade) y descarta los
    archivos ``*.meta.json``, que no contienen operaciones.
    """
    directory = Path(backtest_dir)
    if not directory.exists():
        return None
    marker = directory / ".last_result.json"
    if marker.exists():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8-sig"))
            name = payload.get("latest_backtest")
            if isinstance(name, str):
                candidate = directory / name
                if candidate.exists():
                    return candidate
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
    candidates = [
        path
        for path in directory.glob("backtest-result-*")
        if path.suffix.lower() in {".zip", ".json"}
        and not path.name.lower().endswith(".meta.json")
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_trades_from_sqlite(path: str | Path) -> list[TradeRecord]:
    """Lee operaciones de la SQLite de Freqtrade sin modificar la base."""
    db_path = Path(path)
    if not db_path.exists():
        raise FileNotFoundError(f"No existe la base de datos: {db_path}")
    uri = f"file:{db_path.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "trades" not in tables:
            raise PerformanceError(
                f"La base {db_path} no contiene la tabla 'trades' de Freqtrade."
            )
        rows = connection.execute("SELECT * FROM trades").fetchall()
    finally:
        connection.close()

    normalized: list[TradeRecord] = []
    for row in rows:
        raw = dict(row)
        # La columna histórica de Freqtrade es close_profit_abs/close_profit.
        if "profit_abs" not in raw:
            raw["profit_abs"] = raw.get("close_profit_abs", 0.0)
        if "profit_ratio" not in raw:
            raw["profit_ratio"] = raw.get("close_profit", 0.0)
        if "trade_id" not in raw:
            raw["trade_id"] = raw.get("id")
        normalized.append(TradeRecord.from_mapping(raw))
    return normalized
