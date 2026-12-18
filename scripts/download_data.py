"""Descarga de datos históricos OHLCV para el backtesting.

Envoltorio fino sobre ``freqtrade download-data``. No reimplementa la descarga:
usa el motor y el exchange configurados en ``config/config.json`` y guarda los
archivos en ``user_data/data``.

Ejemplo:
    python scripts/download_data.py --timerange 20230901-20261101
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

from config.settings import (  # noqa: E402
    ConfigurationError,
    load_settings,
    resolve_config_path,
)

DEFAULT_TIMERANGE = "20230901-20261101"


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def build_command(
    *,
    config: Path,
    userdir: Path,
    timerange: str,
    timeframes: list[str],
    pairs: list[str],
    data_format: str,
) -> list[str]:
    """Construye el comando de descarga, sin ejecutarlo."""
    command = [
        sys.executable,
        "-m",
        "freqtrade",
        "download-data",
        "--config",
        str(config),
        "--userdir",
        str(userdir),
        "--timerange",
        timerange,
        "--timeframes",
        *timeframes,
        "--pairs",
        *pairs,
        "--data-format-ohlcv",
        data_format,
        "--erase",
    ]
    return command


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Descarga datos históricos OHLCV con Freqtrade."
    )
    parser.add_argument(
        "--timerange",
        default=DEFAULT_TIMERANGE,
        help=f"Rango YYYYMMDD-YYYYMMDD (por defecto {DEFAULT_TIMERANGE}).",
    )
    parser.add_argument(
        "--timeframes",
        nargs="+",
        default=["1h", "4h"],
        help="Temporalidades a descargar (por defecto 1h 4h).",
    )
    parser.add_argument(
        "--pairs",
        nargs="+",
        default=None,
        help="Pares a descargar (por defecto los de la configuración).",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Ruta al JSON de configuración (por defecto config/config.json).",
    )
    parser.add_argument(
        "--data-format",
        default="feather",
        choices=["feather", "json", "jsongz", "hdf5"],
        help="Formato de los archivos OHLCV (por defecto feather).",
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

    config_path = Path(settings.config_path or resolve_config_path(args.config))
    pairs = list(args.pairs or settings.pairs)
    userdir = REPO_ROOT / "user_data"

    command = build_command(
        config=config_path,
        userdir=userdir,
        timerange=args.timerange,
        timeframes=list(args.timeframes),
        pairs=pairs,
        data_format=args.data_format,
    )

    print("Comando de descarga:")
    print("  " + " ".join(command))
    print(f"Pares:       {', '.join(pairs)}")
    print(f"Timeframes:  {', '.join(args.timeframes)}")
    print(f"Rango:       {args.timerange}")
    print()

    if args.dry_run:
        print("Modo --dry-run: no se descargó nada.")
        return 0

    result = subprocess.run(command, cwd=REPO_ROOT, check=False)
    if result.returncode != 0:
        print(
            f"ERROR: freqtrade download-data terminó con código {result.returncode}.",
            file=sys.stderr,
        )
        return result.returncode

    data_dir = userdir / "data" / settings.exchange
    files = sorted(data_dir.glob(f"*{args.data_format}"))
    print()
    print(f"Archivos en {data_dir}:")
    if not files:
        print("  (no se encontraron archivos; revisá el exchange y el rango)")
        return 1
    for path in files:
        size_mb = path.stat().st_size / (1024 * 1024)
        print(f"  {path.name:<40} {size_mb:8.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
