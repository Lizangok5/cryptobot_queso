"""Estado resumido de CryptoBot: configuración, datos, backtests y auditoría.

Sólo lectura. No arranca el bot ni envía órdenes.

Ejemplo:
    python scripts/status.py --events 10
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.performance import PerformanceError  # noqa: E402
from analytics.trade_statistics import (  # noqa: E402
    format_report,
    latest_backtest_result,
    load_backtest_result,
    summarize,
)
from config.settings import (  # noqa: E402
    ConfigurationError,
    load_settings,
    safety_report,
)
from storage.database import AuditLog  # noqa: E402


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def _data_summary(settings) -> list[str]:
    data_dir = REPO_ROOT / "user_data" / "data" / settings.exchange
    if not data_dir.exists():
        return [f"Sin directorio de datos: {data_dir}"]
    lines: list[str] = []
    for path in sorted(data_dir.glob("*.feather")):
        try:
            import pandas as pd

            frame = pd.read_feather(path)
            if frame.empty:
                lines.append(f"{path.name:<40} vacío")
                continue
            first = pd.to_datetime(frame["date"].iloc[0], utc=True)
            last = pd.to_datetime(frame["date"].iloc[-1], utc=True)
            lines.append(
                f"{path.name:<40} {len(frame):>7} velas  "
                f"{first:%Y-%m-%d} → {last:%Y-%m-%d}"
            )
        except Exception as exc:
            lines.append(f"{path.name:<40} no legible: {exc}")
    return lines or ["Sin archivos feather descargados."]


def _latest_backtest() -> Path | None:
    return latest_backtest_result(REPO_ROOT / "user_data" / "backtest_results")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Muestra el estado de CryptoBot.")
    parser.add_argument(
        "--events",
        type=int,
        default=10,
        help="Cantidad de eventos de auditoría a mostrar (por defecto 10).",
    )
    parser.add_argument(
        "--full-report",
        action="store_true",
        help="Imprime el reporte completo del último backtest.",
    )
    parser.add_argument(
        "--advice",
        action="store_true",
        help="Incluye la recomendación actual (operar/esperar/no operar).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    args = parse_args(argv)

    try:
        settings = load_settings()
    except (ConfigurationError, FileNotFoundError) as exc:
        print(f"ERROR de configuración: {exc}", file=sys.stderr)
        return 2

    print("CryptoBot — estado")
    print("=" * 56)
    print(f"Configuración:     {settings.config_path}")
    print(f"Pares:             {', '.join(settings.pairs)}")
    print(f"Timeframe:         {settings.strategy.timeframe} (tendencia 4h)")
    print(f"Capital simulado:  {settings.risk.initial_capital:.2f} USDT")
    print(f"Riesgo/operación:  {settings.risk.risk_per_trade:.2%}")
    print(f"Stop-loss:         {settings.risk.stop_loss_pct:.2%}")
    print(f"Pérdida diaria:    {settings.risk.max_daily_loss_pct:.2%}")
    print()
    print("Seguridad:")
    for label, ok, detail in safety_report(settings):
        print(f"  [{'OK' if ok else 'FALLA'}] {label} — {detail}")

    print()
    print("Datos históricos:")
    for line in _data_summary(settings):
        print(f"  {line}")

    print()
    print("Último backtest:")
    path = _latest_backtest()
    if path is None:
        print("  Sin resultados en user_data/backtest_results.")
    else:
        modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        print(f"  {path.name} ({modified})")
        try:
            summary = summarize(
                load_backtest_result(path), settings.risk.initial_capital
            )
        except PerformanceError as exc:
            print(f"  No se pudo leer: {exc}")
        else:
            if args.full_report:
                print()
                print(format_report(summary))
            else:
                print(
                    f"  Operaciones={summary['num_trades']} "
                    f"rentabilidad={summary['net_profit_pct']:.2%} "
                    f"acierto={summary['win_rate']:.1%} "
                    f"DD={summary['max_drawdown_pct']:.1%}"
                )

    print()
    audit = AuditLog(settings.audit_db_file())
    if not audit.path.exists():
        print("Auditoría: sin archivo todavía (el bot aún no arrancó).")
    else:
        print(f"Auditoría: {audit.count()} evento(s) en {audit.path}")
        for event in audit.recent(args.events):
            pair = f" [{event['pair']}]" if event["pair"] else ""
            print(f"  {event['ts']}  {event['event_type']}{pair}")
    print("=" * 56)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
