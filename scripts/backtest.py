"""Backtesting reproducible con comisiones y reporte propio.

Ejecuta ``freqtrade backtesting`` sobre los datos descargados y, al terminar,
lee el resultado exportado para imprimir un reporte calculado por
``analytics``. No inventa métricas: si no hay resultado, falla.

Ejemplos:
    python scripts/backtest.py --timerange 20230901-20261101
    python scripts/backtest.py --pairs BTC/USDT --timerange 20250101-20261101
    python scripts/backtest.py --report-only user_data/backtest_results/<archivo>.zip
"""

from __future__ import annotations

import argparse
import contextlib
import subprocess
import sys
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
    resolve_config_path,
)

DEFAULT_TIMERANGE = "20230901-20261101"
BACKTEST_DIR = REPO_ROOT / "user_data" / "backtest_results"


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def build_command(
    *,
    config: Path,
    userdir: Path,
    strategy: str,
    timerange: str,
    timeframe: str,
    fee: float,
    pairs: list[str],
    protections: bool,
    backtest_dir: Path,
) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "freqtrade",
        "backtesting",
        "--config",
        str(config),
        "--userdir",
        str(userdir),
        "--strategy",
        strategy,
        "--timerange",
        timerange,
        "--timeframe",
        timeframe,
        "--fee",
        f"{fee:g}",
        "--export",
        "trades",
        "--backtest-directory",
        str(backtest_dir),
    ]
    if protections:
        command.append("--enable-protections")
    command.extend(["--pairs", *pairs])
    return command


def report(path: Path, initial_balance: float) -> int:
    try:
        trades = load_backtest_result(path)
    except (FileNotFoundError, PerformanceError) as exc:
        print(f"ERROR al leer el resultado: {exc}", file=sys.stderr)
        return 1
    if not trades:
        print("El resultado no contiene operaciones.", file=sys.stderr)
        return 1
    summary = summarize(trades, initial_balance)
    print()
    print(format_report(summary))
    print()
    print(f"Resultado leído de: {path}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ejecuta y analiza un backtest de CryptoBot."
    )
    parser.add_argument(
        "--timerange",
        default=DEFAULT_TIMERANGE,
        help=f"Rango YYYYMMDD-YYYYMMDD (por defecto {DEFAULT_TIMERANGE}).",
    )
    parser.add_argument(
        "--pairs",
        nargs="+",
        default=None,
        help="Pares a testear (por defecto los de la configuración).",
    )
    parser.add_argument(
        "--fee",
        type=float,
        default=None,
        help="Comisión por operación (por defecto risk.fee_rate).",
    )
    parser.add_argument(
        "--timeframe",
        default=None,
        help="Temporalidad base (por defecto strategy.timeframe).",
    )
    parser.add_argument(
        "--strategy",
        default="TrendFollowingStrategy",
        help="Nombre de la estrategia (por defecto TrendFollowingStrategy).",
    )
    parser.add_argument(
        "--no-protections",
        action="store_true",
        help="Desactiva las protecciones de la estrategia en el backtest.",
    )
    parser.add_argument(
        "--report-only",
        default=None,
        help="No ejecuta el backtest; sólo analiza un archivo de resultados.",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Ruta al JSON de configuración (por defecto config/config.json).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Sólo muestra el comando que se ejecutaría.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    args = parse_args(argv)

    try:
        settings = load_settings(args.config)
    except (ConfigurationError, FileNotFoundError) as exc:
        print(f"ERROR de configuración: {exc}", file=sys.stderr)
        return 2

    if args.report_only:
        return report(Path(args.report_only), settings.risk.initial_capital)

    config_path = Path(settings.config_path or resolve_config_path(args.config))
    pairs = list(args.pairs or settings.pairs)
    timeframe = args.timeframe or settings.strategy.timeframe
    fee = settings.risk.fee_rate if args.fee is None else args.fee
    if fee < 0 or fee >= 0.05:
        print("ERROR: --fee debe estar en [0, 0.05).", file=sys.stderr)
        return 2

    command = build_command(
        config=config_path,
        userdir=REPO_ROOT / "user_data",
        strategy=args.strategy,
        timerange=args.timerange,
        timeframe=timeframe,
        fee=fee,
        pairs=pairs,
        protections=not args.no_protections,
        backtest_dir=BACKTEST_DIR,
    )

    print("Comando de backtest:")
    print("  " + " ".join(command))
    print(f"Pares:       {', '.join(pairs)}")
    print(f"Rango:       {args.timerange}")
    print(f"Comisión:    {fee:.4%}")
    print()

    if args.dry_run:
        print("Modo --dry-run: no se ejecutó el backtest.")
        return 0

    import os

    # La estrategia carga su propia configuración al importarse. Debe usar el
    # mismo archivo que Freqtrade para que los filtros del backtest coincidan.
    env = os.environ.copy()
    env["CRYPTOBOT_CONFIG"] = str(config_path)

    result = subprocess.run(command, cwd=REPO_ROOT, check=False, env=env)
    if result.returncode != 0:
        print(
            f"ERROR: freqtrade backtesting terminó con código {result.returncode}.",
            file=sys.stderr,
        )
        return result.returncode

    path = latest_backtest_result(BACKTEST_DIR)
    if path is None:
        print(
            f"ERROR: no se encontró ningún resultado en {BACKTEST_DIR}.",
            file=sys.stderr,
        )
        return 1
    return report(path, settings.risk.initial_capital)


if __name__ == "__main__":
    raise SystemExit(main())
