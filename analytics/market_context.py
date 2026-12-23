"""Contexto de mercado reutilizable por el asesor y el panel de control.

Este módulo concentra el cálculo que antes vivía dentro de
``scripts/advisor.py``: convierte velas OHLCV en un estado legible por par
(``PairView``), lee el riesgo realizado de la base de Freqtrade y produce la
recomendación de ``core.advisor``.

Es independiente del origen de los datos: el asesor le pasa archivos feather
descargados y el panel puede pasar velas obtenidas en vivo del exchange. Todas
las decisiones usan exclusivamente velas cerradas (``_completed``), igual que
la estrategia.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from analytics.performance import PerformanceError
from analytics.trade_statistics import load_trades_from_sqlite
from config.settings import REPO_ROOT, BotSettings
from core.advisor import PairContext, Recommendation, recommend
from core.indicators import add_indicators, add_trend_indicators
from core.market_analysis import (
    MarketAnalysisError,
    add_market_conditions,
    params_from_settings,
)
from core.market_regime import SessionDecision, as_utc, session_decision
from risk.risk_manager import RiskLimits, RiskManager

# Condiciones que el panel muestra como checklist. Se calculan en
# ``add_market_conditions`` y aquí sólo se seleccionan.
CONDITION_KEYS: tuple[str, ...] = (
    "trend_up_4h",
    "price_above_ema50_4h",
    "price_above_ema50",
    "ema20_above_ema50",
    "reclaim_ema20",
    "rsi_positive",
    "volume_ok",
    "not_extended",
    "session_ok",
    "liquidity_ok",
    "volatility_ok",
    "trend_strength_ok",
)

TRADE_DB_RELATIVE_PATH = Path("user_data") / "tradesv3.dryrun.sqlite"


@dataclass(frozen=True)
class PairView:
    """Estado completo de un par: contexto, checklist y serie de cierres."""

    pair: str
    context: PairContext
    conditions: dict[str, bool]
    series: tuple[float, ...]
    last_candle: datetime
    candles: int

    def to_dict(self) -> dict[str, Any]:
        context = self.context
        return {
            "pair": self.pair,
            "close": context.close,
            "rsi": context.rsi,
            "adx": context.adx,
            "liquidity_ratio": context.liquidity_ratio,
            "volatility_ratio": context.volatility_ratio,
            "entry_long": context.entry_long,
            "ready": context.ready,
            "blockers": list(context.blockers),
            "conditions": self.conditions,
            "series": list(self.series),
            "last_candle": self.last_candle.isoformat(),
            "candles": self.candles,
        }


@dataclass(frozen=True)
class RiskSnapshot:
    """Riesgo realizado y operaciones abiertas, leídos de Freqtrade."""

    open_pairs: tuple[str, ...] = ()
    daily_pnl: float = 0.0
    daily_limit: float = 0.0
    cooldown: bool = False
    consecutive_losses: int = 0
    db_available: bool = False
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class MarketAnalysis:
    """Resultado de un ciclo de análisis, serializable para la interfaz."""

    now: datetime
    session: SessionDecision
    recommendation: Recommendation
    risk: RiskSnapshot
    pairs: tuple[PairView, ...]
    errors: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.now.isoformat(),
            "session": {
                "tradeable": self.session.tradeable,
                "reason": self.session.reason,
                "message": self.session.message,
                "hour_utc": self.session.hour_utc,
                "hour_local": self.session.hour_local,
                "timezone": self.session.timezone,
                "timezone_label": self.session.timezone_label,
                "weekday": self.session.weekday,
                "weekday_name": self.session.weekday_name,
                "is_weekend": self.session.is_weekend,
                "activity_score": self.session.activity_score,
                "activity_label": self.session.activity_label,
                "next_open": (
                    self.session.next_open.isoformat()
                    if self.session.next_open
                    else None
                ),
            },
            "decision": {
                "action": self.recommendation.action,
                "headline": self.recommendation.headline,
                "reasons": list(self.recommendation.reasons),
                "ready_pairs": list(self.recommendation.ready_pairs),
                "next_window": (
                    self.recommendation.next_window.isoformat()
                    if self.recommendation.next_window
                    else None
                ),
            },
            "risk": {
                "open_pairs": list(self.risk.open_pairs),
                "daily_pnl": self.risk.daily_pnl,
                "daily_limit": self.risk.daily_limit,
                "cooldown": self.risk.cooldown,
                "consecutive_losses": self.risk.consecutive_losses,
                "db_available": self.risk.db_available,
                "warnings": list(self.risk.warnings),
            },
            "pairs": [pair.to_dict() for pair in self.pairs],
            "errors": dict(self.errors),
        }


def completed_frame(
    frame: pd.DataFrame,
    delta: timedelta,
    now: datetime,
) -> pd.DataFrame:
    """Descarta la vela en curso; si no queda nada, usa lo disponible."""
    cutoff = as_utc(now) - delta
    completed = frame[frame["date"] <= cutoff]
    return completed if not completed.empty else frame


def local_frames(
    settings: BotSettings,
    pair: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Carga las velas 1h/4h descargadas para un par."""
    base = pair.replace("/", "_")
    data_dir = REPO_ROOT / "user_data" / "data" / settings.exchange
    paths = (data_dir / f"{base}-1h.feather", data_dir / f"{base}-4h.feather")
    frames: list[pd.DataFrame] = []
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(
                f"Faltan datos para {pair}: {path.name}. "
                "Ejecutá scripts/download_data.py o descargalos desde el panel."
            )
        frame = pd.read_feather(path)
        if frame.empty:
            raise MarketAnalysisError(f"El archivo {path.name} está vacío.")
        frame["date"] = pd.to_datetime(frame["date"], utc=True)
        frames.append(frame)
    return frames[0], frames[1]


def build_pair_view(
    settings: BotSettings,
    pair: str,
    frame_1h: pd.DataFrame,
    frame_4h: pd.DataFrame,
    now: datetime,
    *,
    series_length: int = 90,
) -> PairView:
    """Calcula indicadores y condiciones de entrada para un par."""
    moment = as_utc(now)
    frame_1h = completed_frame(frame_1h.copy(), timedelta(hours=1), moment)
    frame_4h = completed_frame(frame_4h.copy(), timedelta(hours=4), moment)

    trend = add_trend_indicators(
        frame_4h,
        ema_slow=settings.strategy.ema_slow,
        ema_trend=settings.strategy.ema_trend,
    )
    last_4h = trend.iloc[-1]
    if pd.isna(last_4h["ema50"]) or pd.isna(last_4h["ema200"]):
        raise MarketAnalysisError(
            f"No hay suficientes velas de 4h para calcular EMA200 en {pair}."
        )

    enriched = add_indicators(
        frame_1h,
        ema_periods=(
            settings.strategy.ema_fast,
            settings.strategy.ema_slow,
            settings.strategy.ema_trend,
        ),
        rsi_period=settings.strategy.rsi_period,
        atr_period=settings.strategy.atr_period,
        volume_ma_period=settings.strategy.volume_ma_period,
        adx_period=settings.regime.adx_period,
        volume_long_period=settings.regime.liquidity_ma_period,
        volatility_long_period=settings.regime.volatility_ma_period,
    )
    enriched["ema50_4h"] = float(last_4h["ema50"])
    enriched["ema200_4h"] = float(last_4h["ema200"])
    enriched["close_4h"] = float(last_4h["close"])

    analyzed = add_market_conditions(enriched, params_from_settings(settings))
    row = analyzed.iloc[-1]

    conditions: dict[str, bool] = {}
    for key in CONDITION_KEYS:
        if key in analyzed.columns:
            conditions[key] = bool(row.get(key, False))

    context = PairContext(
        pair=pair,
        entry_long=bool(row.get("entry_long", False)),
        session_ok=bool(row.get("session_ok", True)),
        liquidity_ok=bool(row.get("liquidity_ok", True)),
        volatility_ok=bool(row.get("volatility_ok", True)),
        trend_strength_ok=bool(row.get("trend_strength_ok", True)),
        close=_optional_float(row.get("close")),
        rsi=_optional_float(row.get("rsi")),
        adx=_optional_float(row.get("adx")),
        liquidity_ratio=_optional_float(row.get("liquidity_ratio")),
        volatility_ratio=_optional_float(row.get("volatility_ratio")),
    )

    series = tuple(
        float(value)
        for value in analyzed["close"].tail(series_length)
        if not pd.isna(value)
    )
    last_candle = pd.to_datetime(analyzed["date"].iloc[-1], utc=True).to_pydatetime()

    return PairView(
        pair=pair,
        context=context,
        conditions=conditions,
        series=series,
        last_candle=as_utc(last_candle),
        candles=len(analyzed),
    )


def read_risk(
    settings: BotSettings,
    now: datetime,
    *,
    db_path: str | Path | None = None,
) -> RiskSnapshot:
    """Reconstruye pérdida diaria, rachas y pares abiertos de Freqtrade."""
    path = Path(db_path) if db_path is not None else REPO_ROOT / TRADE_DB_RELATIVE_PATH
    moment = as_utc(now)
    manager = RiskManager(RiskLimits.from_settings(settings.risk))
    manager.tracker.ensure_day(moment, settings.risk.initial_capital)

    warnings: list[str] = []
    if not path.exists():
        return RiskSnapshot(
            daily_limit=settings.risk.initial_capital
            * settings.risk.max_daily_loss_pct,
            db_available=False,
        )

    try:
        trades = load_trades_from_sqlite(path)
    except (FileNotFoundError, PerformanceError) as exc:
        warnings.append(f"No se pudo leer la base de Freqtrade: {exc}")
        return RiskSnapshot(
            daily_limit=settings.risk.initial_capital
            * settings.risk.max_daily_loss_pct,
            db_available=True,
            warnings=tuple(warnings),
        )

    open_pairs = tuple(trade.pair for trade in trades if trade.is_open)
    closed = [
        trade
        for trade in trades
        if not trade.is_open and trade.close_date is not None
    ]
    for trade in sorted(closed, key=lambda item: item.close_date):
        manager.record_exit(trade.close_date, trade.profit_abs, trade.trade_id)

    snapshot = manager.snapshot(moment)
    daily_limit = snapshot["daily_loss_limit_quote"]
    if daily_limit is None:
        daily_limit = settings.risk.initial_capital * settings.risk.max_daily_loss_pct

    return RiskSnapshot(
        open_pairs=open_pairs,
        daily_pnl=float(snapshot["daily_realized_pnl"]),
        daily_limit=float(daily_limit),
        cooldown=bool(snapshot["cooldown_active"]),
        consecutive_losses=int(snapshot["consecutive_losses"]),
        db_available=True,
        warnings=tuple(warnings),
    )


def build_session(settings: BotSettings, now: datetime) -> SessionDecision:
    """Evalúa la ventana de actividad en la zona configurada."""
    return session_decision(
        now,
        start_hour=settings.regime.session_start_hour_utc,
        end_hour=settings.regime.session_end_hour_utc,
        avoid_weekends=settings.regime.avoid_weekends,
        timezone=settings.regime.timezone,
    )


def analyze(
    settings: BotSettings,
    now: datetime,
    *,
    frames: Mapping[str, tuple[pd.DataFrame, pd.DataFrame]] | None = None,
    db_path: str | Path | None = None,
    strict: bool = True,
    series_length: int = 90,
) -> MarketAnalysis:
    """Ejecuta un ciclo completo de análisis.

    ``frames`` permite inyectar velas ya cargadas (por ejemplo, en vivo). Si no
    se entrega, se usan los archivos feather locales. Con ``strict=False`` los
    errores por par se devuelven en ``errors`` en lugar de abortar el ciclo.
    """
    moment = as_utc(now)
    session = build_session(settings, moment)
    views: list[PairView] = []
    errors: dict[str, str] = {}

    for pair in settings.pairs:
        try:
            if frames is not None and pair in frames:
                frame_1h, frame_4h = frames[pair]
            else:
                frame_1h, frame_4h = local_frames(settings, pair)
            views.append(
                build_pair_view(
                    settings,
                    pair,
                    frame_1h,
                    frame_4h,
                    moment,
                    series_length=series_length,
                )
            )
        except (FileNotFoundError, MarketAnalysisError, ValueError) as exc:
            if strict:
                raise
            errors[pair] = str(exc)

    risk = read_risk(settings, moment, db_path=db_path)
    recommendation = recommend(
        session=session,
        pairs=[view.context for view in views],
        open_pairs=risk.open_pairs,
        daily_pnl=risk.daily_pnl,
        daily_limit=risk.daily_limit,
        cooldown=risk.cooldown,
        risk_per_trade=settings.risk.risk_per_trade,
    )

    return MarketAnalysis(
        now=moment,
        session=session,
        recommendation=recommendation,
        risk=risk,
        pairs=tuple(views),
        errors=errors,
    )


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def describe_pairs(views: Iterable[PairView]) -> list[str]:
    """Líneas de texto por par, compartidas por consola y panel."""
    lines: list[str] = []
    for view in views:
        pair = view.context
        close = f"{pair.close:.4f}" if pair.close is not None else "n/d"
        rsi = f"{pair.rsi:.1f}" if pair.rsi is not None else "n/d"
        adx = f"{pair.adx:.1f}" if pair.adx is not None else "n/d"
        liquidity = (
            f"{pair.liquidity_ratio:.2f}"
            if pair.liquidity_ratio is not None
            else "n/d"
        )
        volatility = (
            f"{pair.volatility_ratio:.2f}"
            if pair.volatility_ratio is not None
            else "n/d"
        )
        lines.append(
            f"{view.pair:<9} close={close:>10} RSI={rsi:>5} ADX={adx:>5} "
            f"liq={liquidity:>5} vol={volatility:>5} → {pair.describe()}"
        )
    return lines


def utc_now() -> datetime:
    return datetime.now(UTC)
