"""Gestión de riesgo: límites, rachas, pérdida diaria y decisión de entrada.

El ``RiskManager`` es la única puerta de entrada a una operación. La estrategia
le pasa el estado real (equity, trades abiertos, PnL realizado del día) y él
decide si la operación se aprueba y con qué tamaño. Si falta un dato o el
cálculo no respeta el riesgo, la operación se rechaza (fail-closed).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from config.settings import RiskSettings
from risk.position_sizing import PositionSize, PositionSizingError, calculate_position_size


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Normaliza datetimes naive (interpretados como UTC) a UTC aware."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class RiskLimits:
    """Límites inmutables derivados de la configuración."""

    risk_per_trade: float
    max_open_trades: int
    max_daily_loss_pct: float
    stop_loss_pct: float
    max_position_pct: float
    max_consecutive_losses: int
    cooldown_after_losses_hours: float
    min_stake_quote: float

    @classmethod
    def from_settings(cls, settings: RiskSettings) -> RiskLimits:
        return cls(
            risk_per_trade=settings.risk_per_trade,
            max_open_trades=settings.max_open_trades,
            max_daily_loss_pct=settings.max_daily_loss_pct,
            stop_loss_pct=settings.stop_loss_pct,
            max_position_pct=settings.max_position_pct,
            max_consecutive_losses=settings.max_consecutive_losses,
            cooldown_after_losses_hours=float(settings.cooldown_after_losses_hours),
            min_stake_quote=settings.min_stake_quote,
        )


@dataclass(frozen=True)
class TradeOutcome:
    """Resultado de una operación cerrada, en moneda cotizada."""

    close_time: datetime
    pnl: float
    trade_id: int | None = None


@dataclass
class TradeOutcomeTracker:
    """Historial acotado de resultados para pérdida diaria y rachas.

    En dry-run se hidrata desde la base de datos de Freqtrade al arrancar. En
    backtesting se alimenta con ``confirm_trade_exit``. El día se corta en UTC
    para que el comportamiento sea reproducible.
    """

    _outcomes: list[TradeOutcome] = field(default_factory=list)
    _seen_ids: set[int] = field(default_factory=set)
    _seen_keys: set[tuple[datetime, float]] = field(default_factory=set)
    _current_day: date | None = None
    _day_start_equity: float | None = None

    def ensure_day(self, now: datetime, equity: float) -> None:
        """Registra el equity de inicio del día UTC actual."""
        current = as_utc(now).date()
        if self._current_day != current:
            self._current_day = current
            self._day_start_equity = float(equity)

    @property
    def day_start_equity(self) -> float | None:
        return self._day_start_equity

    def record(
        self,
        close_time: datetime,
        pnl: float,
        trade_id: int | None = None,
    ) -> None:
        """Añade un resultado una sola vez (idempotente por trade_id)."""
        if trade_id is not None:
            if trade_id in self._seen_ids:
                return
            self._seen_ids.add(trade_id)
        else:
            key = (as_utc(close_time), float(pnl))
            if key in self._seen_keys:
                return
            self._seen_keys.add(key)
        self._outcomes.append(
            TradeOutcome(close_time=as_utc(close_time), pnl=float(pnl), trade_id=trade_id)
        )

    def hydrate(self, outcomes: Iterable[TradeOutcome]) -> None:
        for outcome in outcomes:
            self.record(outcome.close_time, outcome.pnl, outcome.trade_id)

    def _sorted(self) -> list[TradeOutcome]:
        return sorted(self._outcomes, key=lambda outcome: outcome.close_time)

    def daily_realized_pnl(self, now: datetime) -> float:
        current = as_utc(now).date()
        return sum(
            outcome.pnl
            for outcome in self._outcomes
            if as_utc(outcome.close_time).date() == current
        )

    def consecutive_losses(self) -> int:
        count = 0
        for outcome in reversed(self._sorted()):
            if outcome.pnl < 0:
                count += 1
            else:
                break
        return count

    def last_loss_time(self) -> datetime | None:
        losses = [outcome.close_time for outcome in self._outcomes if outcome.pnl < 0]
        return max(losses) if losses else None

    def cooldown_active(self, now: datetime, cooldown_hours: float) -> bool:
        last_loss = self.last_loss_time()
        if last_loss is None or cooldown_hours <= 0:
            return False
        return as_utc(now) < last_loss + timedelta(hours=cooldown_hours)

    def clear(self) -> None:
        self._outcomes.clear()
        self._seen_ids.clear()
        self._seen_keys.clear()
        self._current_day = None
        self._day_start_equity = None


@dataclass(frozen=True)
class RiskState:
    """Estado necesario para evaluar una entrada."""

    pair: str
    equity: float
    available_stake: float
    open_trades: int
    entry_price: float
    now: datetime
    open_pairs: tuple[str, ...] = ()
    min_stake: float | None = None
    min_notional: float | None = None
    max_stake: float | None = None
    stake_decimals: int = 2


@dataclass(frozen=True)
class RiskDecision:
    """Resultado explícito y auditable de la evaluación."""

    approved: bool
    reason: str
    message: str
    position: PositionSize | None = None
    checks: dict[str, bool] = field(default_factory=dict)

    @property
    def stake(self) -> float:
        return self.position.stake if self.position else 0.0


class RiskManager:
    """Aplica límites y dimensiona la posición de forma determinista."""

    def __init__(
        self,
        limits: RiskLimits,
        tracker: TradeOutcomeTracker | None = None,
    ) -> None:
        self.limits = limits
        self.tracker = tracker or TradeOutcomeTracker()

    def daily_loss_limit_quote(self, equity: float) -> float:
        reference = self.tracker.day_start_equity
        if reference is None or reference <= 0:
            reference = equity
        return reference * self.limits.max_daily_loss_pct

    def evaluate_entry(self, state: RiskState) -> RiskDecision:
        """Evalúa todos los filtros y, sólo si pasan, calcula el stake."""
        now = as_utc(state.now)
        self.tracker.ensure_day(now, state.equity)

        checks: dict[str, bool] = {}
        checks["equity_positive"] = state.equity > 0
        checks["available_stake"] = state.available_stake > 0
        checks["max_open_trades"] = state.open_trades < self.limits.max_open_trades
        checks["no_duplicate_pair"] = state.pair not in state.open_pairs

        daily_pnl = self.tracker.daily_realized_pnl(now)
        daily_limit = self.daily_loss_limit_quote(state.equity)
        checks["daily_loss_limit"] = daily_pnl > -daily_limit

        losses = self.tracker.consecutive_losses()
        cooldown = self.tracker.cooldown_active(
            now, self.limits.cooldown_after_losses_hours
        )
        checks["consecutive_losses"] = not (
            losses >= self.limits.max_consecutive_losses and cooldown
        )

        if not checks["equity_positive"]:
            return RiskDecision(
                False, "no_equity", "El equity no es positivo.", checks=checks
            )
        if not checks["available_stake"]:
            return RiskDecision(
                False,
                "no_available_stake",
                "No hay saldo disponible para una nueva operación.",
                checks=checks,
            )
        if not checks["max_open_trades"]:
            return RiskDecision(
                False,
                "max_open_trades",
                "Ya existe el máximo de operaciones simultáneas permitido.",
                checks=checks,
            )
        if not checks["no_duplicate_pair"]:
            return RiskDecision(
                False,
                "duplicate_pair",
                f"Ya hay una operación abierta para {state.pair}.",
                checks=checks,
            )
        if not checks["daily_loss_limit"]:
            return RiskDecision(
                False,
                "daily_loss_limit",
                "Se alcanzó la pérdida diaria máxima permitida.",
                checks=checks,
            )
        if not checks["consecutive_losses"]:
            return RiskDecision(
                False,
                "consecutive_losses_cooldown",
                "Racha de pérdidas: el bot está en período de enfriamiento.",
                checks=checks,
            )

        max_stake = state.available_stake
        if state.max_stake is not None:
            max_stake = min(max_stake, state.max_stake)

        try:
            position = calculate_position_size(
                equity=state.equity,
                risk_per_trade=self.limits.risk_per_trade,
                entry_price=state.entry_price,
                stop_loss_pct=self.limits.stop_loss_pct,
                max_stake=max_stake,
                max_position_pct=self.limits.max_position_pct,
                min_stake=max(state.min_stake or 0.0, self.limits.min_stake_quote),
                min_notional=state.min_notional,
                stake_decimals=state.stake_decimals,
            )
        except PositionSizingError as exc:
            checks["sizing"] = False
            return RiskDecision(False, exc.reason, str(exc), checks=checks)

        checks["sizing"] = True
        return RiskDecision(
            True,
            "ok",
            "Operación aprobada dentro de los límites de riesgo.",
            position=position,
            checks=checks,
        )

    def record_exit(
        self,
        close_time: datetime,
        pnl: float,
        trade_id: int | None = None,
    ) -> None:
        """Registra el resultado de una operación cerrada."""
        self.tracker.record(close_time, pnl, trade_id)

    def snapshot(self, now: datetime) -> dict[str, object]:
        """Estado del riesgo para logs y para el comando de estado."""
        now = as_utc(now)
        day_start_equity = self.tracker.day_start_equity
        return {
            "daily_realized_pnl": self.tracker.daily_realized_pnl(now),
            "daily_loss_limit_quote": (
                day_start_equity * self.limits.max_daily_loss_pct
                if day_start_equity is not None
                else None
            ),
            "consecutive_losses": self.tracker.consecutive_losses(),
            "cooldown_active": self.tracker.cooldown_active(
                now, self.limits.cooldown_after_losses_hours
            ),
            "day_start_equity": day_start_equity,
        }
