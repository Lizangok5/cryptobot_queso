"""Cálculo de tamaño de posición basado en riesgo y stop-loss.

Fórmula utilizada (cuenta spot, sin apalancamiento):

    riesgo_monetario = equity * riesgo_por_operacion
    stake_quote      = riesgo_monetario / distancia_al_stop (en tanto por uno)
    cantidad_base    = stake_quote / precio_entrada

La fórmula garantiza que, si el precio toca el stop, la pérdida teórica sea
exactamente el riesgo permitido (antes de slippage). Si el mínimo operable del
exchange obliga a arriesgar más, la operación se rechaza en lugar de aumentar
el riesgo silenciosamente.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

DEFAULT_STAKE_DECIMALS = 2


class PositionSizingError(ValueError):
    """No es posible dimensionar la posición respetando el riesgo."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class PositionSize:
    """Resultado validado del dimensionamiento."""

    entry_price: float
    stop_price: float
    stop_distance: float
    stop_distance_pct: float
    stake: float
    amount: float
    risk_amount: float
    capped_by_max_stake: bool


def stop_price_from_pct(entry_price: float, stop_loss_pct: float) -> float:
    """Precio de stop para un stop porcentual positivo (p. ej. 0.025 = 2.5%)."""
    if entry_price <= 0:
        raise PositionSizingError("invalid_price", "El precio de entrada debe ser > 0.")
    if not 0 < stop_loss_pct < 1:
        raise PositionSizingError(
            "invalid_stop", "stop_loss_pct debe estar en (0, 1)."
        )
    return entry_price * (1.0 - stop_loss_pct)


def risk_based_stake(
    equity: float,
    risk_per_trade: float,
    stop_loss_pct: float,
) -> float:
    """Stake en moneda cotizada para arriesgar ``equity * risk_per_trade``.

    No aplica topes de balance ni mínimos del exchange; eso lo hace
    :func:`calculate_position_size`.
    """
    if equity <= 0:
        raise PositionSizingError("invalid_equity", "El equity debe ser > 0.")
    if not 0 < risk_per_trade < 1:
        raise PositionSizingError(
            "invalid_risk", "risk_per_trade debe estar en (0, 1)."
        )
    if not 0 < stop_loss_pct < 1:
        raise PositionSizingError(
            "invalid_stop", "stop_loss_pct debe estar en (0, 1)."
        )
    return equity * risk_per_trade / stop_loss_pct


def round_down(value: float, decimals: int = DEFAULT_STAKE_DECIMALS) -> float:
    """Redondea hacia abajo para no superar nunca el riesgo calculado."""
    if decimals < 0:
        raise ValueError("decimals no puede ser negativo.")
    quant = Decimal(1).scaleb(-decimals)
    return float(Decimal(str(value)).quantize(quant, rounding=ROUND_DOWN))


def calculate_position_size(
    *,
    equity: float,
    risk_per_trade: float,
    entry_price: float,
    stop_loss_pct: float,
    max_stake: float,
    max_position_pct: float = 1.0,
    min_stake: float | None = None,
    min_notional: float | None = None,
    stake_decimals: int = DEFAULT_STAKE_DECIMALS,
) -> PositionSize:
    """Calcula y valida el tamaño de una posición larga.

    Reglas:
    1. El stake teórico surge de ``equity * risk_per_trade / stop_loss_pct``.
    2. Se limita por ``max_stake`` y por ``equity * max_position_pct``.
    3. Si el stake teórico o el stake limitado queda por debajo del mínimo
       operable, se rechaza. Nunca se eleva el stake para "llegar al mínimo".
    4. Se redondea hacia abajo para no exceder el riesgo objetivo.
    """
    if not 0 < max_position_pct <= 1:
        raise PositionSizingError(
            "invalid_position_cap", "max_position_pct debe estar en (0, 1]."
        )
    if max_stake <= 0:
        raise PositionSizingError(
            "no_available_stake", "No hay saldo disponible para operar."
        )

    stop_price = stop_price_from_pct(entry_price, stop_loss_pct)
    theoretical_stake = risk_based_stake(equity, risk_per_trade, stop_loss_pct)

    minimum = max(float(min_stake or 0.0), float(min_notional or 0.0))
    if theoretical_stake < minimum:
        raise PositionSizingError(
            "below_exchange_minimum",
            "El riesgo permitido produce un stake menor al mínimo operable; "
            "se rechaza la operación.",
        )

    position_cap = equity * max_position_pct
    hard_cap = min(max_stake, position_cap)
    if hard_cap < minimum:
        raise PositionSizingError(
            "below_exchange_minimum",
            "El saldo disponible no alcanza el mínimo operable del exchange.",
        )

    capped = theoretical_stake > hard_cap
    stake = round_down(min(theoretical_stake, hard_cap), stake_decimals)

    if stake < minimum:
        raise PositionSizingError(
            "below_exchange_minimum",
            "El stake redondeado queda por debajo del mínimo operable.",
        )
    if stake <= 0:
        raise PositionSizingError(
            "non_positive_stake", "El stake calculado no es positivo."
        )

    amount = stake / entry_price
    stop_distance = entry_price - stop_price
    risk_amount = stake * stop_loss_pct

    return PositionSize(
        entry_price=entry_price,
        stop_price=stop_price,
        stop_distance=stop_distance,
        stop_distance_pct=stop_loss_pct,
        stake=stake,
        amount=amount,
        risk_amount=risk_amount,
        capped_by_max_stake=capped,
    )
