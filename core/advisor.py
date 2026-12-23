"""Asesor de decisiones: traduce el contexto de mercado en una acción concreta.

No ejecuta órdenes. Su salida es una recomendación legible para el operador y
para los scripts de estado/notificación:

- ``operar``: hay una señal completa y el contexto lo permite;
- ``esperar``: el contexto es correcto pero no hay señal, o falta la ventana;
- ``no_operar``: riesgo bloqueado (pérdida diaria, racha, etc.);
- ``gestionar_salida``: hay una posición abierta; no se abren nuevas.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from core.market_regime import SessionDecision


@dataclass(frozen=True)
class PairContext:
    """Estado de un par en la última vela analizada."""

    pair: str
    entry_long: bool
    session_ok: bool = True
    liquidity_ok: bool = True
    volatility_ok: bool = True
    trend_strength_ok: bool = True
    close: float | None = None
    rsi: float | None = None
    adx: float | None = None
    liquidity_ratio: float | None = None
    volatility_ratio: float | None = None

    @property
    def blockers(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if not self.session_ok:
            reasons.append("fuera de ventana o fin de semana")
        if not self.liquidity_ok:
            reasons.append("liquidez baja")
        if not self.volatility_ok:
            reasons.append("volatilidad anómala")
        if not self.trend_strength_ok:
            reasons.append("ADX bajo (mercado lateral)")
        return tuple(reasons)

    @property
    def ready(self) -> bool:
        return self.entry_long and not self.blockers

    def describe(self) -> str:
        if self.ready:
            return "señal completa"
        if self.entry_long and self.blockers:
            return "señal bloqueada por " + ", ".join(self.blockers)
        if self.blockers:
            return "sin operar: " + ", ".join(self.blockers)
        return "sin señal"


@dataclass(frozen=True)
class Recommendation:
    """Acción recomendada y sus motivos."""

    action: str
    headline: str
    reasons: tuple[str, ...]
    session: SessionDecision
    next_window: datetime | None
    ready_pairs: tuple[str, ...] = ()
    pair_states: tuple[PairContext, ...] = ()

    @property
    def should_trade(self) -> bool:
        return self.action == "operar"


def recommend(
    *,
    session: SessionDecision,
    pairs: Iterable[PairContext],
    open_pairs: Iterable[str] = (),
    daily_pnl: float = 0.0,
    daily_limit: float | None = None,
    cooldown: bool = False,
    risk_per_trade: float | None = None,
) -> Recommendation:
    """Construye la decisión operativa priorizando seguridad y claridad."""
    pair_list = tuple(pairs)
    open_list = tuple(open_pairs)
    ready = tuple(pair.pair for pair in pair_list if pair.ready)

    if open_list:
        return Recommendation(
            action="gestionar_salida",
            headline="Gestionar la posición abierta; no abrir otra.",
            reasons=(
                "Ya hay una operación abierta: "
                + ", ".join(open_list)
                + ".",
                "El bot sigue gestionando stop, trailing y take-profit.",
            ),
            session=session,
            next_window=None,
            ready_pairs=ready,
            pair_states=pair_list,
        )

    if daily_limit is not None and daily_pnl <= -abs(daily_limit):
        return Recommendation(
            action="no_operar",
            headline="Pérdida diaria máxima alcanzada: detener entradas por hoy.",
            reasons=(
                f"PnL diario {daily_pnl:+.2f} USDT; límite {-abs(daily_limit):.2f} USDT.",
                "Las posiciones abiertas, si existieran, se siguen gestionando.",
            ),
            session=session,
            next_window=None,
            pair_states=pair_list,
        )

    if cooldown:
        return Recommendation(
            action="no_operar",
            headline="Racha de pérdidas: esperar el período de enfriamiento.",
            reasons=(
                "El gestor de riesgo bloqueó nuevas entradas por pérdidas consecutivas.",
            ),
            session=session,
            next_window=None,
            pair_states=pair_list,
        )

    if not session.tradeable:
        return Recommendation(
            action="esperar",
            headline="No es una buena ventana para buscar entradas.",
            reasons=(session.message,),
            session=session,
            next_window=session.next_open,
            pair_states=pair_list,
        )

    if ready:
        detail = []
        for pair in pair_list:
            if pair.ready:
                extra = []
                if pair.rsi is not None:
                    extra.append(f"RSI {pair.rsi:.1f}")
                if pair.adx is not None:
                    extra.append(f"ADX {pair.adx:.1f}")
                suffix = f" ({', '.join(extra)})" if extra else ""
                detail.append(f"{pair.pair}{suffix}")
        reasons = [f"Setup completo en {', '.join(detail)}."]
        if risk_per_trade is not None:
            reasons.append(
                f"Riesgo por operación: {risk_per_trade:.2%} del equity."
            )
        return Recommendation(
            action="operar",
            headline="Ejecutar entrada con el tamaño que calcule el gestor de riesgo.",
            reasons=tuple(reasons),
            session=session,
            next_window=None,
            ready_pairs=ready,
            pair_states=pair_list,
        )

    blocked = [
        f"{pair.pair}: {pair.describe()}" for pair in pair_list if pair.blockers
    ]
    if blocked:
        return Recommendation(
            action="esperar",
            headline="Ventana activa, pero el régimen no habilita entradas.",
            reasons=tuple(blocked),
            session=session,
            next_window=None,
            pair_states=pair_list,
        )

    return Recommendation(
        action="esperar",
        headline="Ventana activa, sin señal: esperar la próxima vela.",
        reasons=(
            "Las condiciones de tendencia, impulso y volumen todavía no coinciden.",
        ),
        session=session,
        next_window=None,
        pair_states=pair_list,
    )


def recommendation_to_dict(recommendation: Recommendation) -> dict[str, Any]:
    """Serializa la recomendación para scripts o webhooks."""
    return {
        "action": recommendation.action,
        "headline": recommendation.headline,
        "reasons": list(recommendation.reasons),
        "next_window": (
            recommendation.next_window.isoformat()
            if recommendation.next_window
            else None
        ),
        "ready_pairs": list(recommendation.ready_pairs),
        "session": {
            "tradeable": recommendation.session.tradeable,
            "reason": recommendation.session.reason,
            "activity_score": recommendation.session.activity_score,
            "hour_utc": recommendation.session.hour_utc,
            "hour_local": recommendation.session.hour_local,
            "timezone": recommendation.session.timezone,
            "timezone_label": recommendation.session.timezone_label,
            "weekday": recommendation.session.weekday,
        },
        "pairs": [
            {
                "pair": pair.pair,
                "entry_long": pair.entry_long,
                "ready": pair.ready,
                "blockers": list(pair.blockers),
                "close": pair.close,
                "rsi": pair.rsi,
                "adx": pair.adx,
                "liquidity_ratio": pair.liquidity_ratio,
                "volatility_ratio": pair.volatility_ratio,
            }
            for pair in recommendation.pair_states
        ],
    }
