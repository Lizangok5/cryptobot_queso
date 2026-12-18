"""Punto de entrada del panel de control local.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\dashboard.py
    .\\.venv\\Scripts\\python.exe scripts\\dashboard.py --port 9000 --no-open
    .\\.venv\\Scripts\\python.exe scripts\\dashboard.py --check

El panel escucha en 127.0.0.1 por defecto. Para exponerlo en la red hay que
pasar --allow-remote de forma explícita; el proyecto está pensado para uso
local.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ui.app import AppState  # noqa: E402
from ui.server import serve  # noqa: E402

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Panel de control local para CryptoBot en dry-run."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interfaz de escucha (por defecto 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8787,
        help="Puerto HTTP (por defecto 8787).",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="Segundos entre análisis de mercado (15-3600, por defecto 60).",
    )
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="No consulta Binance en vivo; usa sólo datos feather locales.",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="No abre el navegador automáticamente.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Valida la configuración y el entorno, imprime JSON y sale.",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Permite escuchar fuera de loopback (no recomendado).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    args = parse_args(argv)

    if args.host not in LOOPBACK_HOSTS and not args.allow_remote:
        print(
            "ERROR: el panel sólo escucha en loopback por seguridad. "
            "Usá --allow-remote para exponerlo explícitamente.",
            file=sys.stderr,
        )
        return 2
    if not (0 < args.port < 65536):
        print("ERROR: el puerto debe estar entre 1 y 65535.", file=sys.stderr)
        return 2

    try:
        app = AppState(
            analysis_interval=args.interval,
            live_data=not args.no_live,
        )
    except Exception as exc:  # configuración o entorno inutilizable
        print(f"ERROR al iniciar el panel: {exc}", file=sys.stderr)
        return 2

    if args.check:
        try:
            app.analyzer.start()
            time.sleep(0.5)
            status = app.status_payload()
            print(
                json.dumps(
                    {
                        "version": status["app"]["version"],
                        "config": status["config"],
                        "environment": status["environment"],
                        "warnings": status["warnings"],
                        "analysis_available": status["analysis"].get("available"),
                        "analysis_error": status["analysis"].get("last_error"),
                    },
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
        finally:
            app.shutdown()
        return 0

    app.analyzer.start()
    try:
        serve(
            app,
            host=args.host,
            port=args.port,
            open_browser=not args.no_open,
        )
    except OSError as exc:
        print(f"ERROR: no se pudo abrir el puerto {args.port}: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nPanel detenido.", flush=True)
    finally:
        app.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
