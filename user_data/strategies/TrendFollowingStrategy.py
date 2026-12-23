"""Estrategia Trend Following para BTC/USDT y ETH/USDT.

Diseño:
- Temporalidad principal 1h; tendencia estructural en 4h con ``@informative``.
- Indicadores: EMA20/50/200, RSI14, ATR14 y media de volumen 20.
- Entrada: tendencia 4h alcista + precio sobre EMA50(1h) + recuperación de
  EMA20(1h) + RSI en impulso sano + volumen suficiente + precio no extendido.
- Salida: stop-loss duro configurable, trailing por ATR, take-profit por
  múltiplo de riesgo y salida por deterioro de tendencia.
- Riesgo: el ``RiskManager`` decide tamaño y bloqueos. Si algo falla, se
  rechaza la operación.

La estrategia no ejecuta órdenes reales: el arranque se aborta si
``dry_run`` no es true, si el modo no es spot o si hay claves privadas.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# Permite importar los paquetes del repositorio cuando Freqtrade carga la
# estrategia desde user_data/strategies, sin depender del directorio actual.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd
from freqtrade.exceptions import OperationalException
from freqtrade.strategy import IStrategy, Order, Trade, informative
from pandas import DataFrame

from config.settings import assert_safe_to_run, load_settings
from core.indicators import add_indicators, add_trend_indicators
from core.market_analysis import (
    add_market_conditions,
    market_snapshot,
    params_from_settings,
)
from core.market_regime import session_decision
from core.signal_analysis import (
    build_entry_signal,
    build_entry_tags,
    build_exit_signal,
    build_exit_tags,
)
from notifications.notifier import Notifier
from risk.risk_manager import (
    RiskDecision,
    RiskLimits,
    RiskManager,
    RiskState,
    as_utc,
)
from storage.database import AuditLog

logger = logging.getLogger(__name__)

SETTINGS = load_settings()


class TrendFollowingStrategy(IStrategy):
    """Seguimiento de tendencia con gestión de riesgo externa y testeable."""

    INTERFACE_VERSION = 3

    timeframe = SETTINGS.strategy.timeframe
    can_short = False
    stoploss = SETTINGS.stop_loss_ratio
    minimal_roi: dict[str, float] = {}
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False
    process_only_new_candles = True
    startup_candle_count = SETTINGS.strategy.startup_candle_count

    # Protecciones nativas de Freqtrade (segunda capa, complementaria al
    # RiskManager). En 2026.10 deben declararse en la estrategia, no en el JSON.
    protections = [
        {
            "method": "StoplossGuard",
            "lookback_period": 1440,
            "trade_limit": 3,
            "stop_duration": 720,
            "required_profit": 0.0,
            "only_per_pair": False,
        },
        {
            "method": "CooldownPeriod",
            "stop_duration": 240,
        },
    ]

    # Órdenes: sin apalancamiento. En spot este callback no se invoca, pero
    # explícitamente devuelve 1.0 por si el motor cambia de modo.
    def leverage(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_leverage: float,
        max_leverage: float,
        entry_tag: str | None,
        side: str,
        **kwargs: Any,
    ) -> float:
        return 1.0

    # ------------------------------------------------------------------
    # Indicadores y señales
    # ------------------------------------------------------------------
    @informative("4h")
    def populate_indicators_4h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """EMA50/EMA200 en 4h para confirmar la tendencia estructural."""
        return add_trend_indicators(
            dataframe,
            ema_slow=SETTINGS.strategy.ema_slow,
            ema_trend=SETTINGS.strategy.ema_trend,
        )

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """Indicadores de 1h y condiciones de mercado vectorizadas."""
        result = add_indicators(
            dataframe,
            ema_periods=(
                SETTINGS.strategy.ema_fast,
                SETTINGS.strategy.ema_slow,
                SETTINGS.strategy.ema_trend,
            ),
            rsi_period=SETTINGS.strategy.rsi_period,
            atr_period=SETTINGS.strategy.atr_period,
            volume_ma_period=SETTINGS.strategy.volume_ma_period,
            adx_period=SETTINGS.regime.adx_period,
            volume_long_period=SETTINGS.regime.liquidity_ma_period,
            volatility_long_period=SETTINGS.regime.volatility_ma_period,
        )
        return add_market_conditions(result, params_from_settings(SETTINGS))

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """Convierte las condiciones en la señal ``enter_long`` de Freqtrade."""
        dataframe["enter_long"] = build_entry_signal(dataframe).astype(int)
        dataframe["enter_tag"] = build_entry_tags(dataframe)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """Salida por deterioro de tendencia (sin mirar datos futuros)."""
        dataframe["exit_long"] = build_exit_signal(dataframe).astype(int)
        dataframe["exit_tag"] = build_exit_tags(dataframe)
        return dataframe

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def bot_start(self, **kwargs: Any) -> None:
        """Valida seguridad, inicializa riesgo y audita el arranque."""
        self._safe = False
        self._audit_log: AuditLog | None = None
        self._recorded_exit_ids: set[int] = set()
        self._notifier: Notifier | None = None
        self._last_guard_state: dict[str, str] = {}
        self._last_heartbeat: datetime | None = None
        self._last_trailing_stop: dict[int, float] = {}
        self._risk_manager = RiskManager(
            RiskLimits.from_settings(SETTINGS.risk)
        )

        assert_safe_to_run(SETTINGS)
        self._assert_freqtrade_safety()

        # La auditoría es para operación real/dry-run. En backtest se generarían
        # decenas de miles de eventos que no representan decisiones del bot.
        runmode = getattr(self.dp, "runmode", None)
        audit_enabled = runmode is not None and runmode.value in ("dry_run", "live")
        if audit_enabled:
            try:
                audit = AuditLog(SETTINGS.audit_db_file())
                audit.initialize()
                self._audit_log = audit
            except Exception as exc:  # la auditoría no debe tumbar el riesgo
                logger.error("No se pudo inicializar el log de auditoría: %s", exc)

        if audit_enabled and SETTINGS.notifications.enabled:
            try:
                self._notifier = Notifier(SETTINGS.notifications)
            except Exception as exc:  # las notificaciones tampoco
                logger.error("No se pudo inicializar el notificador: %s", exc)

        self._hydrate_outcomes()
        self._safe = True
        self._audit(
            "bot_start",
            strategy=type(self).__name__,
            dry_run=True,
            trading_mode="spot",
            pairs=list(SETTINGS.pairs),
            risk=asdict(SETTINGS.risk),
            regime=asdict(SETTINGS.regime),
        )
        logger.info(
            "CryptoBot iniciado en dry-run spot. Pares=%s riesgo/operación=%.2f%%",
            ", ".join(SETTINGS.pairs),
            SETTINGS.risk.risk_per_trade * 100,
        )

        now = as_utc(datetime.now(UTC))
        self._last_heartbeat = now
        session = self._session_decision(now)
        self._notify(
            "bot_start",
            "Bot iniciado en dry-run",
            (
                f"Pares: {', '.join(SETTINGS.pairs)}. "
                f"Riesgo/operación: {SETTINGS.risk.risk_per_trade:.2%}. "
                f"{session.message}"
            ),
            details={
                "pairs": list(SETTINGS.pairs),
                "risk_per_trade": SETTINGS.risk.risk_per_trade,
                "stop_loss_pct": SETTINGS.risk.stop_loss_pct,
                "session_reason": session.reason,
                "next_open": session.next_open,
            },
        )

    def _assert_freqtrade_safety(self) -> None:
        """Comprobaciones redundantes contra la configuración efectiva de Freqtrade."""
        if self.config.get("dry_run") is not True:
            raise OperationalException(
                "BLOQUEO DE SEGURIDAD: dry_run debe ser true. "
                "CryptoBot no permite operaciones reales."
            )
        if self.config.get("trading_mode", "spot") != "spot":
            raise OperationalException(
                "BLOQUEO DE SEGURIDAD: sólo se admite trading_mode='spot'."
            )
        exchange = self.config.get("exchange", {})
        if exchange.get("api_key") or exchange.get("key") or exchange.get("secret"):
            raise OperationalException(
                "BLOQUEO DE SEGURIDAD: no se permiten claves privadas en la versión 1."
            )
        if self.config.get("max_open_trades") != SETTINGS.risk.max_open_trades:
            raise OperationalException(
                "BLOQUEO DE SEGURIDAD: max_open_trades no coincide con la configuración."
            )

    def _session_decision(self, now: datetime):
        return session_decision(
            now,
            start_hour=SETTINGS.regime.session_start_hour_utc,
            end_hour=SETTINGS.regime.session_end_hour_utc,
            avoid_weekends=SETTINGS.regime.avoid_weekends,
            timezone=SETTINGS.regime.timezone,
        )

    def _notify(
        self,
        event: str,
        title: str,
        message: str,
        *,
        severity: str = "info",
        pair: str | None = None,
        details: dict[str, Any] | None = None,
        dedup_key: str | None = None,
        dedup_seconds: int | None = None,
    ) -> None:
        notifier = getattr(self, "_notifier", None)
        if notifier is None:
            return
        try:
            notifier.notify(
                event,
                title,
                message,
                severity=severity,
                pair=pair,
                details=details,
                dedup_key=dedup_key,
                dedup_seconds=dedup_seconds,
            )
        except Exception as exc:  # nunca tumbar el trading por una notificación
            logger.warning("No se pudo enviar la notificación %s: %s", event, exc)

    def _guard_blockers(self, row: pd.Series) -> list[str]:
        """Motivos por los que una entrada no debería ejecutarse ahora."""
        blockers: list[str] = []
        if not bool(row.get("session_ok", True)):
            blockers.append("fuera de la ventana de actividad o fin de semana")
        if not bool(row.get("liquidity_ok", True)):
            ratio = row.get("liquidity_ratio")
            blockers.append(
                f"liquidez baja (ratio {float(ratio):.2f})"
                if ratio is not None and not pd.isna(ratio)
                else "liquidez baja"
            )
        if not bool(row.get("volatility_ok", True)):
            ratio = row.get("volatility_ratio")
            blockers.append(
                f"volatilidad anómala (ratio {float(ratio):.2f})"
                if ratio is not None and not pd.isna(ratio)
                else "volatilidad anómala"
            )
        if not bool(row.get("trend_strength_ok", True)):
            adx = row.get("adx")
            blockers.append(
                f"ADX bajo ({float(adx):.1f})"
                if adx is not None and not pd.isna(adx)
                else "ADX bajo"
            )
        return blockers

    def bot_loop_start(self, **kwargs: Any) -> None:
        """Notifica cambios de contexto y mantiene un latido periódico."""
        if getattr(self, "_notifier", None) is None:
            return
        current = kwargs.get("current_time")
        now = as_utc(current) if isinstance(current, datetime) else as_utc(
            datetime.now(UTC)
        )
        self._maybe_heartbeat(now)

        for pair in SETTINGS.pairs:
            row = self._market_row(pair)
            if row is None:
                continue
            blockers = self._guard_blockers(row)
            entry = bool(row.get("entry_long", False))
            state = "bloqueado" if blockers else ("senal" if entry else "vigilando")
            previous = self._last_guard_state.get(pair)
            if state == previous:
                continue

            if state == "senal":
                self._notify(
                    "signal_detected",
                    "Señal de entrada detectada",
                    (
                        f"{pair}: setup completo. La entrada se evaluará con el "
                        "gestor de riesgo."
                    ),
                    pair=pair,
                    details={
                        "close": row.get("close"),
                        "rsi": row.get("rsi"),
                        "adx": row.get("adx"),
                        "volume_ratio": row.get("volume_ratio"),
                    },
                    dedup_key=f"signal:{pair}",
                    dedup_seconds=300,
                )
            elif state == "bloqueado":
                self._notify(
                    "entries_blocked",
                    "Entradas bloqueadas",
                    f"{pair}: no operar ahora — {', '.join(blockers)}.",
                    severity="warning",
                    pair=pair,
                    details={
                        "blockers": blockers,
                        "liquidity_ratio": row.get("liquidity_ratio"),
                        "volatility_ratio": row.get("volatility_ratio"),
                        "adx": row.get("adx"),
                    },
                    dedup_key=f"blocked:{pair}",
                    dedup_seconds=1800,
                )
            elif previous in {"bloqueado", "senal"}:
                self._notify(
                    "market_normal",
                    "Mercado normalizado",
                    f"{pair}: contexto habilitado; se espera una señal.",
                    pair=pair,
                    dedup_key=f"normal:{pair}",
                    dedup_seconds=1800,
                )
            self._last_guard_state[pair] = state

    def _maybe_heartbeat(self, now: datetime) -> None:
        hours = SETTINGS.notifications.heartbeat_hours
        if hours <= 0:
            return
        if self._last_heartbeat is None:
            self._last_heartbeat = now
            return
        if now - self._last_heartbeat < timedelta(hours=hours):
            return
        self._last_heartbeat = now

        try:
            open_trades = Trade.get_open_trades()
            open_pairs = [trade.pair for trade in open_trades]
            equity = float(self.wallets.get_total_stake_amount())
            snapshot = self._risk_manager.snapshot(now)
        except Exception as exc:
            logger.warning("No se pudo construir el latido: %s", exc)
            return

        session = self._session_decision(now)
        self._notify(
            "heartbeat",
            "Latido del bot",
            (
                f"Equity: {equity:.2f} USDT. Abiertas: {len(open_pairs)}. "
                f"PnL diario: {float(snapshot['daily_realized_pnl']):+.2f} USDT. "
                f"{session.message}"
            ),
            details={
                "equity": equity,
                "open_pairs": open_pairs,
                "risk": snapshot,
                "session_reason": session.reason,
                "next_open": session.next_open,
            },
            dedup_key="heartbeat",
            dedup_seconds=0,
        )

    def _hydrate_outcomes(self) -> None:
        """Recupera operaciones cerradas para pérdida diaria y rachas en dry-run."""
        runmode = getattr(self.dp, "runmode", None)
        if runmode is None or runmode.value not in ("dry_run", "live"):
            return
        try:
            closed = Trade.get_trades_proxy(is_open=False)
        except Exception as exc:
            logger.warning("No se pudo leer el historial de trades: %s", exc)
            return

        def sort_key(trade: Any) -> datetime:
            value = getattr(trade, "close_date", None)
            return as_utc(value) if value else datetime.min.replace(tzinfo=UTC)

        for trade in sorted(closed, key=sort_key)[-200:]:
            close_date = getattr(trade, "close_date", None)
            if close_date is None:
                continue
            pnl = float(getattr(trade, "profit_abs", 0.0) or 0.0)
            self._risk_manager.record_exit(
                close_date,
                pnl,
                getattr(trade, "id", None),
            )

    # ------------------------------------------------------------------
    # Entrada y tamaño
    # ------------------------------------------------------------------
    def _audit(self, event_type: str, *, pair: str | None = None, **details: Any) -> None:
        audit = getattr(self, "_audit_log", None)
        if audit is not None:
            audit.record(event_type, pair=pair, **details)

    def _market_row(self, pair: str) -> pd.Series | None:
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe.empty:
            return None
        return dataframe.iloc[-1]

    def _market_minimums(self, pair: str) -> tuple[float | None, float | None]:
        """Mínimos de coste y cantidad del exchange, si están disponibles."""
        try:
            market = self.dp.market(pair) or {}
        except Exception as exc:
            logger.warning("No se pudo leer el mercado de %s: %s", pair, exc)
            return None, None
        limits = market.get("limits", {}) if isinstance(market, dict) else {}
        cost_min = (limits.get("cost") or {}).get("min")
        amount_min = (limits.get("amount") or {}).get("min")
        return (
            float(cost_min) if cost_min is not None else None,
            float(amount_min) if amount_min is not None else None,
        )

    def _risk_state(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        max_stake: float | None = None,
    ) -> RiskState:
        open_trades = Trade.get_open_trades()
        cost_min, _ = self._market_minimums(pair)
        available = self.wallets.get_available_stake_amount()
        return RiskState(
            pair=pair,
            equity=self.wallets.get_total_stake_amount(),
            available_stake=available,
            open_trades=len(open_trades),
            open_pairs=tuple(trade.pair for trade in open_trades),
            entry_price=current_rate,
            now=as_utc(current_time),
            min_stake=cost_min,
            min_notional=cost_min,
            max_stake=max_stake if max_stake is not None else available,
            stake_decimals=2,
        )

    def custom_stake_amount(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_stake: float,
        min_stake: float | None,
        max_stake: float,
        leverage: float,
        entry_tag: str | None,
        side: str,
        **kwargs: Any,
    ) -> float:
        """Calcula el stake por riesgo; devuelve 0 para rechazar la entrada."""
        if not getattr(self, "_safe", False) or side != "long":
            return 0.0
        if current_rate <= 0:
            return 0.0

        state = self._risk_state(pair, current_time, current_rate, max_stake=max_stake)
        if min_stake is not None:
            state = replace(
                state,
                min_stake=max(state.min_stake or 0.0, float(min_stake)),
            )
        decision = self._risk_manager.evaluate_entry(state)
        self._audit_decision("entry_stake", pair, decision, state)
        if not decision.approved:
            self._notify(
                "entry_rejected",
                "Entrada rechazada",
                f"{pair}: {decision.message}",
                severity="warning",
                pair=pair,
                details={
                    "stage": "stake",
                    "reason": decision.reason,
                    "checks": decision.checks,
                },
                dedup_key=f"entry_rejected:{pair}:{decision.reason}",
                dedup_seconds=60,
            )
        return decision.stake if decision.approved else 0.0

    def confirm_trade_entry(
        self,
        pair: str,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        current_time: datetime,
        entry_tag: str | None,
        side: str,
        **kwargs: Any,
    ) -> bool:
        """Última barrera antes de enviar la orden de entrada."""
        if not getattr(self, "_safe", False) or side != "long":
            return False
        if rate <= 0:
            return False

        state = self._risk_state(pair, current_time, rate)
        decision = self._risk_manager.evaluate_entry(state)
        if not decision.approved:
            self._audit_decision("entry_rejected", pair, decision, state)
            self._notify(
                "entry_rejected",
                "Entrada rechazada",
                f"{pair}: {decision.message}",
                severity="warning",
                pair=pair,
                details={
                    "stage": "confirm",
                    "reason": decision.reason,
                    "checks": decision.checks,
                },
                dedup_key=f"entry_rejected:{pair}:{decision.reason}",
                dedup_seconds=60,
            )
            return False

        # Comprobación explícita de duplicados, además de la que hace Freqtrade.
        if any(trade.pair == pair for trade in Trade.get_open_trades()):
            self._audit("entry_rejected", pair=pair, reason="duplicate_pair")
            self._notify(
                "entry_rejected",
                "Entrada rechazada",
                f"{pair}: ya hay una operación abierta para ese par.",
                severity="warning",
                pair=pair,
                details={"stage": "confirm", "reason": "duplicate_pair"},
                dedup_key=f"entry_rejected:{pair}:duplicate_pair",
                dedup_seconds=60,
            )
            return False

        self._audit_decision("entry_confirmed", pair, decision, state)
        session = self._session_decision(current_time)
        self._notify(
            "entry_approved",
            "Entrada aprobada",
            (
                f"{pair} @ {rate:.4f}. Stake: {amount * rate:.2f} USDT. "
                f"Stop: {SETTINGS.risk.stop_loss_pct:.2%}. "
                f"Objetivo: {SETTINGS.strategy.take_profit_r * SETTINGS.risk.stop_loss_pct:.2%}. "
                f"{session.message}"
            ),
            pair=pair,
            details={
                "rate": rate,
                "amount": amount,
                "stake": amount * rate,
                "stop_loss_pct": SETTINGS.risk.stop_loss_pct,
                "take_profit_pct": (
                    SETTINGS.strategy.take_profit_r * SETTINGS.risk.stop_loss_pct
                ),
                "entry_tag": entry_tag,
                "session_reason": session.reason,
            },
            dedup_key=f"entry_approved:{pair}",
            dedup_seconds=60,
        )
        return True

    def _audit_decision(
        self,
        event_type: str,
        pair: str,
        decision: RiskDecision,
        state: RiskState,
    ) -> None:
        self._audit(
            event_type,
            pair=pair,
            approved=decision.approved,
            reason=decision.reason,
            message=decision.message,
            stake=decision.stake,
            entry_price=state.entry_price,
            checks=decision.checks,
            equity=state.equity,
            open_trades=state.open_trades,
        )

    # ------------------------------------------------------------------
    # Salidas
    # ------------------------------------------------------------------
    def custom_stoploss(
        self,
        pair: str,
        trade: Trade,
        current_time: datetime,
        current_rate: float,
        current_profit: float,
        after_fill: bool,
        **kwargs: Any,
    ) -> float | None:
        """Trailing stop por ATR, activado tras 1R de beneficio.

        El stop duro inicial lo impone ``self.stoploss``. El trailing sólo puede
        mover el stop hacia arriba. Si el ATR no es válido, se conserva el stop
        duro (devolver ``None``).
        """
        activation = (
            SETTINGS.strategy.trailing_activation_r * SETTINGS.risk.stop_loss_pct
        )
        if current_profit < activation or current_rate <= 0:
            return None

        row = self._market_row(pair)
        if row is None:
            return None
        atr = row.get("atr")
        if atr is None or pd.isna(atr) or float(atr) <= 0:
            return None

        trail_distance = (
            SETTINGS.strategy.trailing_atr_mult * float(atr) / current_rate
        )
        if trail_distance <= 0 or trail_distance >= SETTINGS.risk.stop_loss_pct:
            return None
        # No permitir un trailing absurdamente ajustado por ATR muy bajo.
        trail_distance = max(trail_distance, 0.005)
        new_stop = -trail_distance
        trade_id = getattr(trade, "id", None)
        if trade_id is not None:
            previous = self._last_trailing_stop.get(trade_id)
            if previous is None or new_stop > previous + 0.001:
                self._last_trailing_stop[trade_id] = new_stop
                self._notify(
                    "trailing_stop",
                    "Stop dinámico actualizado",
                    (
                        f"{pair}: stop a {new_stop:.2%} con beneficio "
                        f"{current_profit:+.2%}."
                    ),
                    pair=pair,
                    details={
                        "trade_id": trade_id,
                        "stop": new_stop,
                        "current_profit": current_profit,
                        "atr": float(atr),
                    },
                    dedup_key=f"trailing:{trade_id}",
                    dedup_seconds=300,
                )
        return new_stop

    def custom_exit(
        self,
        pair: str,
        trade: Trade,
        current_time: datetime,
        current_rate: float,
        current_profit: float,
        **kwargs: Any,
    ) -> str | bool | None:
        """Take-profit por múltiplo de riesgo (R)."""
        take_profit = SETTINGS.strategy.take_profit_r * SETTINGS.risk.stop_loss_pct
        if current_profit >= take_profit:
            trade_id = getattr(trade, "id", None)
            self._notify(
                "take_profit",
                "Take-profit alcanzado",
                (
                    f"{pair}: beneficio {current_profit:+.2%} >= objetivo "
                    f"{take_profit:.2%}. Se envía salida."
                ),
                pair=pair,
                details={
                    "trade_id": trade_id,
                    "current_profit": current_profit,
                    "target": take_profit,
                },
                dedup_key=f"take_profit:{trade_id}",
                dedup_seconds=3600,
            )
            return f"take_profit_{SETTINGS.strategy.take_profit_r:g}R"
        return None

    def confirm_trade_exit(
        self,
        pair: str,
        trade: Trade,
        order_type: str,
        amount: float,
        rate: float,
        time_in_force: str,
        exit_reason: str,
        current_time: datetime,
        **kwargs: Any,
    ) -> bool:
        """Registra el resultado realizado una sola vez por operación."""
        trade_id = getattr(trade, "id", None)
        if trade_id is not None and trade_id not in self._recorded_exit_ids:
            pnl = self._trade_profit(trade, rate)
            self._risk_manager.record_exit(current_time, pnl, trade_id)
            self._recorded_exit_ids.add(trade_id)
            self._audit(
                "trade_exit",
                pair=pair,
                trade_id=trade_id,
                exit_reason=exit_reason,
                pnl=pnl,
                rate=rate,
            )
            self._notify(
                "trade_exit",
                "Salida ejecutada",
                (
                    f"{pair}: {exit_reason}. PnL {pnl:+.2f} USDT "
                    f"a {rate:.4f}."
                ),
                severity="info" if pnl >= 0 else "warning",
                pair=pair,
                details={
                    "trade_id": trade_id,
                    "exit_reason": exit_reason,
                    "pnl": pnl,
                    "rate": rate,
                },
                dedup_key=f"trade_exit:{trade_id}",
                dedup_seconds=3600,
            )
        return True

    def order_filled(
        self,
        pair: str,
        trade: Trade,
        order: Order,
        current_time: datetime,
        **kwargs: Any,
    ) -> None:
        """Audita fills y cubre cierres si el callback de confirmación no llegó."""
        order_type = getattr(order, "order_type", None)
        order_side = getattr(order, "ft_order_side", None)
        order_id = getattr(order, "order_id", None) or getattr(order, "id", None)
        trade_id = getattr(trade, "id", None)
        self._audit(
            "order_filled",
            pair=pair,
            trade_id=trade_id,
            order_type=order_type,
            order_side=order_side,
        )
        self._notify(
            "order_filled",
            "Orden ejecutada",
            f"{pair}: {order_side or 'orden'} {order_type or ''}".strip(),
            pair=pair,
            details={
                "trade_id": trade_id,
                "order_id": order_id,
                "order_type": order_type,
                "order_side": order_side,
            },
            dedup_key=f"fill:{order_id or trade_id}:{order_side}",
            dedup_seconds=60,
        )
        if getattr(trade, "is_open", True):
            return
        if trade_id is None or trade_id in self._recorded_exit_ids:
            return
        pnl = float(getattr(trade, "profit_abs", 0.0) or 0.0)
        self._risk_manager.record_exit(current_time, pnl, trade_id)
        self._recorded_exit_ids.add(trade_id)

    @staticmethod
    def _trade_profit(trade: Trade, rate: float) -> float:
        try:
            return float(trade.calc_profit(rate=rate))
        except Exception:
            return float(getattr(trade, "profit_abs", 0.0) or 0.0)

    # ------------------------------------------------------------------
    # Diagnóstico
    # ------------------------------------------------------------------
    def signal_snapshot(self, pair: str) -> dict[str, object] | None:
        """Resumen de la última vela analizada, para scripts de estado."""
        row = self._market_row(pair)
        return market_snapshot(row) if row is not None else None
