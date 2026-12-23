"""Asesor de mercado: qué hacer ahora y cuándo volver a operar.

Lee los datos históricos descargados, calcula los mismos indicadores y filtros
que la estrategia y emite una recomendación explícita. No abre órdenes.

El cálculo vive en ``analytics.market_context`` para que el panel de control
pueda reutilizarlo con velas en vivo sin duplicar reglas.

Ejemplos:
    python scripts/advisor.py
    python scripts/advisor.py --json
    python scripts/advisor.py --notify
    python scripts/advisor.py --now 2026-11-28T14:00:00+00:00
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.market_context import (  # noqa: E402
    MarketAnalysis,
    analyze,
    describe_pairs,
)
from config.settings import (  # noqa: E402
    BotSettings,
    ConfigurationError,
    load_settings,
)
from core.advisor import recommendation_to_dict  # noqa: E402
from core.market_analysis import MarketAnalysisError  # noqa: E402
from core.market_regime import as_utc  # noqa: E402
from core.timezones import resolve_timezone  # noqa: E402
from notifications.notifier import Notifier  # noqa: E402

ACTION_LABELS = {
    "operar": "OPERAR",
    "esperar": "ESPERAR",
    "no_operar": "NO OPERAR",
    "gestionar_salida": "GESTIONAR SALIDA",
}


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def _parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    try:
        return as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError as exc:
        raise ConfigurationError(
            f"--now inválido: {value!r}. Usá ISO 8601, por ejemplo 2026-11-28T14:00:00+00:00."
        ) from exc


def _print_report(settings: BotSettings, analysis: MarketAnalysis) -> None:
    session = analysis.session
    recommendation = analysis.recommendation
    risk = analysis.risk
    tz = resolve_timezone(session.timezone)
    local_now = analysis.now.astimezone(tz)
    zone_label = session.timezone_label

    print("CryptoBot — asesor de mercado")
    print("=" * 64)
    if session.timezone == "UTC":
        now_text = f"{analysis.now:%Y-%m-%d %H:%M} UTC"
    else:
        now_text = (
            f"{local_now:%Y-%m-%d %H:%M} {zone_label} "
            f"({analysis.now:%Y-%m-%d %H:%M} UTC)"
        )
    print(f"Ahora:            {now_text} ({session.weekday_name})")
    zone_short = "UTC" if session.timezone == "UTC" else zone_label
    print(
        f"Ventana:          {settings.regime.session_start_hour_utc:02d}:00-"
        f"{settings.regime.session_end_hour_utc:02d}:00 {zone_short} · "
        f"actividad {session.activity_score:.2f} ({session.activity_label})"
    )
    print(
        f"Sesión:           {'ABIERTA' if session.tradeable else 'CERRADA'} "
        f"({session.reason})"
    )
    if session.next_open is not None:
        if session.timezone == "UTC":
            next_text = f"{session.next_open:%Y-%m-%d %H:%M} UTC"
        else:
            next_local = session.next_open.astimezone(tz)
            next_text = (
                f"{next_local:%Y-%m-%d %H:%M} {zone_label} "
                f"({session.next_open:%Y-%m-%d %H:%M} UTC)"
            )
        print(f"Próxima ventana:  {next_text}")

    print()
    print("Contexto por par:")
    for line in describe_pairs(analysis.pairs):
        print(f"  {line}")
    for pair, error in analysis.errors.items():
        print(f"  {pair:<9} sin datos: {error}")

    print()
    print(
        f"Riesgo:           abiertas {len(risk.open_pairs)}/"
        f"{settings.risk.max_open_trades} · "
        f"PnL diario {risk.daily_pnl:+.2f} USDT / límite {risk.daily_limit:.2f} USDT · "
        f"cooldown {'sí' if risk.cooldown else 'no'}"
    )
    print()
    print(f"DECISIÓN:         {ACTION_LABELS[recommendation.action]}")
    print(f"  {recommendation.headline}")
    for reason in recommendation.reasons:
        print(f"  - {reason}")
    if recommendation.next_window is not None:
        if session.timezone == "UTC":
            next_text = f"{recommendation.next_window:%Y-%m-%d %H:%M} UTC"
        else:
            next_local = recommendation.next_window.astimezone(tz)
            next_text = (
                f"{next_local:%Y-%m-%d %H:%M} {zone_label} "
                f"({recommendation.next_window:%Y-%m-%d %H:%M} UTC)"
            )
        print(f"  Próxima revisión útil: {next_text}")
    print("=" * 64)


def _warn_stale(analysis: MarketAnalysis) -> None:
    for view in analysis.pairs:
        if analysis.now - view.last_candle > timedelta(hours=2):
            print(
                f"[AVISO] Datos de {view.pair} desactualizados: última vela "
                f"{view.last_candle:%Y-%m-%d %H:%M} UTC. "
                "Ejecutá scripts/download_data.py.",
                file=sys.stderr,
            )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Recomienda operar, esperar o no operar según el contexto."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Salida JSON para automatización.",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Envía la recomendación por los canales configurados.",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="Fecha/hora ISO 8601 para simular (por defecto ahora UTC).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    args = parse_args(argv)

    try:
        settings = load_settings()
        now = _parse_now(args.now)
    except (ConfigurationError, FileNotFoundError) as exc:
        print(f"ERROR de configuración: {exc}", file=sys.stderr)
        return 2

    try:
        analysis = analyze(settings, now)
    except (FileNotFoundError, MarketAnalysisError) as exc:
        print(f"ERROR de datos: {exc}", file=sys.stderr)
        return 2

    _warn_stale(analysis)

    if args.json:
        print(
            json.dumps(
                recommendation_to_dict(analysis.recommendation),
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
    else:
        _print_report(settings, analysis)

    if args.notify:
        recommendation = analysis.recommendation
        try:
            notifier = Notifier(settings.notifications)
            notifier.notify(
                "advisor",
                f"CryptoBot: {recommendation.headline}",
                "\n".join(recommendation.reasons),
                severity=(
                    "info"
                    if recommendation.action in {"operar", "gestionar_salida"}
                    else "warning"
                ),
                details=recommendation_to_dict(recommendation),
                dedup_key="advisor",
                dedup_seconds=300,
            )
        except Exception as exc:
            print(f"[AVISO] No se pudo notificar: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
