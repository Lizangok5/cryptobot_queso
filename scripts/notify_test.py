"""Prueba local del canal de notificaciones.

Escribe una notificación de prueba en consola y en el JSONL configurado, y
opcionalmente en Telegram/webhook si las variables de entorno están definidas.
No abre órdenes ni modifica el estado del bot.

Ejemplos:
    python scripts/notify_test.py
    python scripts/notify_test.py --event heartbeat
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.settings import (  # noqa: E402
    ConfigurationError,
    load_settings,
)
from notifications.notifier import Notifier  # noqa: E402


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Envía una notificación de prueba por los canales configurados."
    )
    parser.add_argument(
        "--event",
        default="test",
        help="Nombre del evento (por defecto test).",
    )
    parser.add_argument(
        "--title",
        default="Prueba de notificación",
        help="Título visible de la notificación.",
    )
    parser.add_argument(
        "--message",
        default="Si ves este mensaje, el canal de notificaciones funciona.",
        help="Cuerpo del mensaje.",
    )
    parser.add_argument(
        "--severity",
        default="info",
        choices=["debug", "info", "warning", "error", "critical"],
        help="Severidad del evento.",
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

    if not settings.notifications.enabled:
        print(
            "Las notificaciones están deshabilitadas en la configuración "
            "(cryptobot.notifications.enabled=false).",
            file=sys.stderr,
        )
        return 1

    notifier = Notifier(settings.notifications, sync=True)
    sent = notifier.notify(
        args.event,
        args.title,
        args.message,
        severity=args.severity,
        details={"source": "scripts/notify_test.py"},
        dedup_key=f"test:{args.event}",
        dedup_seconds=0,
    )

    path = Path(settings.notifications.jsonl_path)
    if not path.is_absolute():
        path = REPO_ROOT / path
    print()
    print("Resultado de la prueba:")
    print(f"  Canal consola/log:   {'sí' if settings.notifications.console else 'no'}")
    print(f"  Archivo JSONL:       {path}")
    print(f"  Telegram:            {'sí' if settings.notifications.telegram_enabled else 'no'}")
    print(f"  Webhook:             {'sí (variable definida)' if __import__('os').getenv(settings.notifications.webhook_url_env) else 'no'}")
    print(f"  Enviada:             {'sí' if sent else 'no (deduplicada o deshabilitada)'}")
    if path.exists():
        print(f"  JSONL existe:        sí ({path.stat().st_size} bytes)")
    else:
        print("  JSONL existe:        no (se creará en el próximo evento)")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
