"""Configuración tipada y validaciones de seguridad de CryptoBot.

Este módulo es deliberadamente independiente de Freqtrade: puede importarse en
pruebas y en scripts sin levantar el bot. La configuración de Freqtrade vive en
``config/config.json`` y contiene una sección propia ``cryptobot`` con los
parámetros de estrategia y riesgo.

Principio de seguridad: la versión 1 sólo puede ejecutarse en modo dry-run,
spot, sin apalancamiento y sin claves privadas. Cualquier configuración que
intente lo contrario provoca un error antes de que el bot arranque.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.timezones import normalize_timezone_name

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "config.json"
EXAMPLE_CONFIG_PATH = REPO_ROOT / "config" / "config.example.json"

# Límites duros exigidos por la especificación de la versión 1.
MIN_RISK_PER_TRADE = 0.005
MAX_RISK_PER_TRADE = 0.01
MAX_DAILY_LOSS_PCT = 0.015
MAX_OPEN_TRADES = 1
ALLOWED_TRADING_MODE = "spot"
ALLOWED_EXCHANGE = "binance"
ALLOWED_STAKE_CURRENCY = "USDT"
DEFAULT_PAIRS = ("BTC/USDT", "ETH/USDT")


class ConfigurationError(ValueError):
    """La configuración es inválida o insegura."""


class UnsafeConfigurationError(ConfigurationError):
    """La configuración intenta habilitar operaciones reales o apalancamiento."""


@dataclass(frozen=True)
class StrategySettings:
    """Parámetros de la estrategia Trend Following."""

    timeframe: str = "1h"
    informative_timeframe: str = "4h"
    ema_fast: int = 20
    ema_slow: int = 50
    ema_trend: int = 200
    rsi_period: int = 14
    atr_period: int = 14
    volume_ma_period: int = 20
    volume_multiplier: float = 1.0
    rsi_entry_min: float = 50.0
    rsi_entry_max: float = 68.0
    max_extension_atr: float = 2.0
    exit_below_ema50_candles: int = 20
    require_price_above_ema50_4h: bool = True
    require_ema20_above_ema50: bool = True
    take_profit_r: float = 2.0
    trailing_atr_mult: float = 1.5
    trailing_activation_r: float = 1.5
    startup_candle_count: int = 1000

    def validate(self) -> None:
        positive_ints = {
            "ema_fast": self.ema_fast,
            "ema_slow": self.ema_slow,
            "ema_trend": self.ema_trend,
            "rsi_period": self.rsi_period,
            "atr_period": self.atr_period,
            "volume_ma_period": self.volume_ma_period,
            "startup_candle_count": self.startup_candle_count,
        }
        for name, value in positive_ints.items():
            if int(value) <= 0:
                raise ConfigurationError(f"strategy.{name} debe ser mayor que cero.")
        if not (self.ema_fast < self.ema_slow < self.ema_trend):
            raise ConfigurationError(
                "strategy debe cumplir ema_fast < ema_slow < ema_trend."
            )
        if not 0 <= self.rsi_entry_min < self.rsi_entry_max <= 100:
            raise ConfigurationError(
                "strategy.rsi_entry_min/max deben cumplir 0 <= min < max <= 100."
            )
        if self.volume_multiplier <= 0:
            raise ConfigurationError("strategy.volume_multiplier debe ser > 0.")
        if self.max_extension_atr <= 0:
            raise ConfigurationError("strategy.max_extension_atr debe ser > 0.")
        if int(self.exit_below_ema50_candles) < 1:
            raise ConfigurationError(
                "strategy.exit_below_ema50_candles debe ser >= 1."
            )
        if not isinstance(self.require_price_above_ema50_4h, bool):
            raise ConfigurationError(
                "strategy.require_price_above_ema50_4h debe ser booleano."
            )
        if not isinstance(self.require_ema20_above_ema50, bool):
            raise ConfigurationError(
                "strategy.require_ema20_above_ema50 debe ser booleano."
            )
        if self.take_profit_r <= 0:
            raise ConfigurationError("strategy.take_profit_r debe ser > 0.")
        if self.trailing_atr_mult <= 0:
            raise ConfigurationError("strategy.trailing_atr_mult debe ser > 0.")
        if self.trailing_activation_r < 0:
            raise ConfigurationError(
                "strategy.trailing_activation_r no puede ser negativo."
            )


@dataclass(frozen=True)
class RiskSettings:
    """Parámetros de gestión de riesgo y capital simulado."""

    initial_capital: float = 100.0
    risk_per_trade: float = 0.0075
    max_open_trades: int = MAX_OPEN_TRADES
    max_daily_loss_pct: float = MAX_DAILY_LOSS_PCT
    stop_loss_pct: float = 0.025
    max_position_pct: float = 1.0
    max_consecutive_losses: int = 3
    cooldown_after_losses_hours: int = 12
    min_stake_quote: float = 5.0
    fee_rate: float = 0.001

    def validate(self) -> None:
        if self.initial_capital <= 0:
            raise ConfigurationError("risk.initial_capital debe ser > 0.")
        if not (MIN_RISK_PER_TRADE <= self.risk_per_trade <= MAX_RISK_PER_TRADE):
            raise ConfigurationError(
                "risk.risk_per_trade debe estar entre 0.5% y 1% "
                f"({MIN_RISK_PER_TRADE}-{MAX_RISK_PER_TRADE})."
            )
        if self.max_open_trades != MAX_OPEN_TRADES:
            raise ConfigurationError(
                f"risk.max_open_trades debe ser exactamente {MAX_OPEN_TRADES}."
            )
        if not (0 < self.max_daily_loss_pct <= MAX_DAILY_LOSS_PCT):
            raise ConfigurationError(
                f"risk.max_daily_loss_pct debe estar entre 0 y {MAX_DAILY_LOSS_PCT}."
            )
        if not (0.005 <= self.stop_loss_pct <= 0.05):
            raise ConfigurationError(
                "risk.stop_loss_pct debe estar entre 0.5% y 5%."
            )
        if not (0 < self.max_position_pct <= 1.0):
            raise ConfigurationError("risk.max_position_pct debe estar en (0, 1].")
        if self.max_consecutive_losses < 1:
            raise ConfigurationError("risk.max_consecutive_losses debe ser >= 1.")
        if self.cooldown_after_losses_hours < 0:
            raise ConfigurationError(
                "risk.cooldown_after_losses_hours no puede ser negativo."
            )
        if self.min_stake_quote <= 0:
            raise ConfigurationError("risk.min_stake_quote debe ser > 0.")
        if self.fee_rate < 0 or self.fee_rate >= 0.05:
            raise ConfigurationError("risk.fee_rate debe estar en [0, 0.05).")


@dataclass(frozen=True)
class RegimeSettings:
    """Filtros de contexto: sesión de actividad y régimen de mercado.

    La ventana horaria es semiabierta ``[inicio, fin)`` y se interpreta en la
    zona ``timezone``: ``UTC``, ``local`` (zona horaria del sistema donde corre
    el bot) o un nombre IANA como ``America/Argentina/Buenos_Aires``.
    Los filtros de liquidez, volatilidad y ADX se calculan con medias largas
    para no reaccionar a una sola vela.
    """

    enabled: bool = True
    session_filter_enabled: bool = True
    context_filter_enabled: bool = True
    session_start_hour_utc: int = 12
    session_end_hour_utc: int = 20
    timezone: str = "UTC"
    avoid_weekends: bool = True
    liquidity_ma_period: int = 168
    min_liquidity_ratio: float = 0.6
    volatility_ma_period: int = 168
    max_volatility_ratio: float = 2.0
    adx_period: int = 14
    min_adx: float = 20.0
    max_adx: float = 0.0

    def validate(self) -> None:
        for name, value in (
            ("enabled", self.enabled),
            ("session_filter_enabled", self.session_filter_enabled),
            ("context_filter_enabled", self.context_filter_enabled),
            ("avoid_weekends", self.avoid_weekends),
        ):
            if not isinstance(value, bool):
                raise ConfigurationError(f"regime.{name} debe ser booleano.")
        if not (0 <= self.session_start_hour_utc < self.session_end_hour_utc <= 24):
            raise ConfigurationError(
                "regime.session_start_hour_utc/end_hour_utc deben cumplir "
                "0 <= inicio < fin <= 24."
            )
        try:
            normalize_timezone_name(self.timezone)
        except ValueError as exc:
            raise ConfigurationError(f"regime.timezone inválida: {exc}") from exc
        for name, value in (
            ("liquidity_ma_period", self.liquidity_ma_period),
            ("volatility_ma_period", self.volatility_ma_period),
            ("adx_period", self.adx_period),
        ):
            if int(value) <= 0:
                raise ConfigurationError(f"regime.{name} debe ser > 0.")
        if not (0 <= self.min_liquidity_ratio <= 2):
            raise ConfigurationError(
                "regime.min_liquidity_ratio debe estar entre 0 y 2."
            )
        if not (0.1 <= self.max_volatility_ratio <= 10):
            raise ConfigurationError(
                "regime.max_volatility_ratio debe estar entre 0.1 y 10."
            )
        if not (0 <= self.min_adx <= 100):
            raise ConfigurationError("regime.min_adx debe estar entre 0 y 100.")
        if not (0 <= self.max_adx <= 100):
            raise ConfigurationError("regime.max_adx debe estar entre 0 y 100.")
        if self.max_adx > 0 and self.max_adx <= self.min_adx:
            raise ConfigurationError("regime.max_adx debe ser > regime.min_adx.")


@dataclass(frozen=True)
class NotificationSettings:
    """Canales de notificación. Los secretos se leen del entorno, nunca del JSON."""

    enabled: bool = True
    console: bool = True
    jsonl_path: str = "user_data/notifications.jsonl"
    telegram_enabled: bool = False
    telegram_token_env: str = "CRYPTOBOT_TELEGRAM_TOKEN"
    telegram_chat_id_env: str = "CRYPTOBOT_TELEGRAM_CHAT_ID"
    webhook_url_env: str = "CRYPTOBOT_WEBHOOK_URL"
    min_severity: str = "info"
    dedup_seconds: int = 300
    heartbeat_hours: float = 24.0

    def validate(self) -> None:
        for name, value in (
            ("enabled", self.enabled),
            ("console", self.console),
            ("telegram_enabled", self.telegram_enabled),
        ):
            if not isinstance(value, bool):
                raise ConfigurationError(f"notifications.{name} debe ser booleano.")
        if not self.jsonl_path:
            raise ConfigurationError("notifications.jsonl_path no puede estar vacío.")
        for name, value in (
            ("telegram_token_env", self.telegram_token_env),
            ("telegram_chat_id_env", self.telegram_chat_id_env),
            ("webhook_url_env", self.webhook_url_env),
        ):
            if not value:
                raise ConfigurationError(f"notifications.{name} no puede estar vacío.")
        if self.min_severity not in {"debug", "info", "warning", "error", "critical"}:
            raise ConfigurationError(
                "notifications.min_severity debe ser debug/info/warning/error/critical."
            )
        if self.dedup_seconds < 0:
            raise ConfigurationError("notifications.dedup_seconds no puede ser negativo.")
        if self.heartbeat_hours < 0:
            raise ConfigurationError("notifications.heartbeat_hours no puede ser negativo.")


@dataclass(frozen=True)
class BotSettings:
    """Configuración completa y validada de CryptoBot."""

    strategy: StrategySettings = field(default_factory=StrategySettings)
    risk: RiskSettings = field(default_factory=RiskSettings)
    regime: RegimeSettings = field(default_factory=RegimeSettings)
    notifications: NotificationSettings = field(default_factory=NotificationSettings)
    pairs: tuple[str, ...] = DEFAULT_PAIRS
    exchange: str = ALLOWED_EXCHANGE
    trading_mode: str = ALLOWED_TRADING_MODE
    dry_run: bool = True
    audit_db_path: str = "user_data/cryptobot_audit.sqlite"
    config_path: str | None = None

    def validate(self) -> None:
        self.strategy.validate()
        self.risk.validate()
        self.regime.validate()
        self.notifications.validate()
        if self.dry_run is not True:
            raise UnsafeConfigurationError(
                "dry_run debe permanecer en true en la versión 1. "
                "Las operaciones reales están bloqueadas por diseño."
            )
        if self.trading_mode != ALLOWED_TRADING_MODE:
            raise UnsafeConfigurationError(
                "Sólo se permite trading_mode='spot'; el apalancamiento está deshabilitado."
            )
        if self.exchange != ALLOWED_EXCHANGE:
            raise ConfigurationError(
                f"Sólo se admite el exchange '{ALLOWED_EXCHANGE}' en la versión 1."
            )
        if not self.pairs:
            raise ConfigurationError("Debe configurarse al menos un par.")
        for pair in self.pairs:
            if "/" not in pair or not pair.endswith(f"/{ALLOWED_STAKE_CURRENCY}"):
                raise ConfigurationError(
                    f"Par inválido '{pair}': se esperan pares spot /{ALLOWED_STAKE_CURRENCY}."
                )
        if not self.audit_db_path:
            raise ConfigurationError("audit_db_path no puede estar vacío.")

    @property
    def stop_loss_ratio(self) -> float:
        """Stop-loss como ratio negativo, tal como lo espera Freqtrade."""
        return -self.risk.stop_loss_pct

    def audit_db_file(self) -> Path:
        """Ruta absoluta del registro de auditoría."""
        path = Path(self.audit_db_path)
        return path if path.is_absolute() else REPO_ROOT / path

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> BotSettings:
        """Construye y valida la configuración a partir del JSON de Freqtrade.

        Se leen tanto la sección ``cryptobot`` como los campos de Freqtrade que
        deben permanecer coherentes (dry_run, spot, stoploss, capital, pares).
        """
        if not isinstance(config, Mapping):
            raise ConfigurationError("La configuración raíz debe ser un objeto JSON.")

        raw = config.get("cryptobot", {})
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            raise ConfigurationError("La sección 'cryptobot' debe ser un objeto JSON.")

        strategy_raw = raw.get("strategy", {})
        risk_raw = raw.get("risk", {})
        regime_raw = raw.get("regime", {})
        notifications_raw = raw.get("notifications", {})
        if not all(
            isinstance(section, Mapping)
            for section in (strategy_raw, risk_raw, regime_raw, notifications_raw)
        ):
            raise ConfigurationError(
                "Las secciones 'cryptobot.strategy', 'risk', 'regime' y "
                "'notifications' deben ser objetos."
            )

        exchange_raw = config.get("exchange", {})
        if not isinstance(exchange_raw, Mapping):
            raise ConfigurationError("La sección 'exchange' debe ser un objeto JSON.")

        pairs_raw = raw.get("pairs", exchange_raw.get("pair_whitelist", list(DEFAULT_PAIRS)))
        if isinstance(pairs_raw, str) or not isinstance(pairs_raw, (list, tuple)):
            raise ConfigurationError("cryptobot.pairs debe ser una lista de pares.")
        pairs = tuple(str(p) for p in pairs_raw)

        settings = cls(
            strategy=StrategySettings(**_known_fields(StrategySettings, strategy_raw)),
            risk=RiskSettings(**_known_fields(RiskSettings, risk_raw)),
            regime=RegimeSettings(**_known_fields(RegimeSettings, regime_raw)),
            notifications=NotificationSettings(
                **_known_fields(NotificationSettings, notifications_raw)
            ),
            pairs=pairs,
            exchange=str(exchange_raw.get("name", ALLOWED_EXCHANGE)),
            trading_mode=str(config.get("trading_mode", ALLOWED_TRADING_MODE)),
            dry_run=config.get("dry_run", True),
            audit_db_path=str(
                raw.get("audit_db_path", "user_data/cryptobot_audit.sqlite")
            ),
            config_path=None,
        )
        settings.validate()
        _validate_consistency(config, settings)
        return settings


def _known_fields(cls: type, values: Mapping[str, Any]) -> dict[str, Any]:
    """Filtra claves desconocidas para producir errores claros y deterministas."""
    allowed = set(cls.__dataclass_fields__)
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise ConfigurationError(
            f"Claves desconocidas en {cls.__name__}: {', '.join(unknown)}"
        )
    return dict(values)


def _validate_consistency(config: Mapping[str, Any], settings: BotSettings) -> None:
    """Comprueba que la configuración de Freqtrade no contradiga la sección propia."""
    if config.get("dry_run") is not True:
        raise UnsafeConfigurationError(
            "config.dry_run debe ser true. El bot no puede operar con dinero real."
        )
    if config.get("trading_mode", ALLOWED_TRADING_MODE) != ALLOWED_TRADING_MODE:
        raise UnsafeConfigurationError(
            "config.trading_mode debe ser 'spot'."
        )
    if config.get("margin_mode") not in (None, ""):
        raise UnsafeConfigurationError(
            "config.margin_mode debe estar vacío; el apalancamiento está deshabilitado."
        )

    exchange = config.get("exchange", {})
    if exchange.get("api_key") or exchange.get("key") or exchange.get("secret"):
        raise UnsafeConfigurationError(
            "No se permiten claves privadas en la versión 1. "
            "Dejá exchange.api_key, exchange.key y exchange.secret vacíos."
        )
    if exchange.get("name") != ALLOWED_EXCHANGE:
        raise ConfigurationError(
            f"exchange.name debe ser '{ALLOWED_EXCHANGE}'."
        )
    if config.get("stake_currency", ALLOWED_STAKE_CURRENCY) != ALLOWED_STAKE_CURRENCY:
        raise ConfigurationError(
            f"stake_currency debe ser '{ALLOWED_STAKE_CURRENCY}'."
        )
    if config.get("max_open_trades") != MAX_OPEN_TRADES:
        raise ConfigurationError(
            f"max_open_trades debe ser {MAX_OPEN_TRADES}."
        )

    wallet = config.get("dry_run_wallet", settings.risk.initial_capital)
    if not isinstance(wallet, (int, float)) or float(wallet) != float(
        settings.risk.initial_capital
    ):
        raise ConfigurationError(
            "dry_run_wallet debe coincidir con risk.initial_capital."
        )

    stoploss = config.get("stoploss")
    if stoploss is None:
        raise ConfigurationError("config.stoploss es obligatorio.")
    if abs(abs(float(stoploss)) - settings.risk.stop_loss_pct) > 1e-9:
        raise ConfigurationError(
            "config.stoploss debe ser el negativo de risk.stop_loss_pct "
            f"({settings.stop_loss_ratio})."
        )

    timeframe = config.get("timeframe")
    if timeframe and timeframe != settings.strategy.timeframe:
        raise ConfigurationError(
            f"config.timeframe ({timeframe}) debe coincidir con "
            f"strategy.timeframe ({settings.strategy.timeframe})."
        )

    whitelist = exchange.get("pair_whitelist", [])
    if set(whitelist) != set(settings.pairs):
        raise ConfigurationError(
            "exchange.pair_whitelist debe coincidir con cryptobot.pairs."
        )

    minimal_roi = config.get("minimal_roi")
    if minimal_roi not in (None, {}):
        raise ConfigurationError(
            "minimal_roi debe estar vacío: el take-profit se gestiona en la estrategia."
        )


def resolve_config_path(path: str | Path | None = None) -> Path:
    """Resuelve la ruta de configuración con prioridad explícita > entorno > default."""
    if path is not None:
        return Path(path).expanduser().resolve()
    env_path = os.getenv("CRYPTOBOT_CONFIG")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return DEFAULT_CONFIG_PATH


def load_config_file(path: str | Path | None = None) -> tuple[dict[str, Any], Path]:
    """Carga el JSON de configuración. Si falta config.json, usa el ejemplo seguro."""
    resolved = resolve_config_path(path)
    if not resolved.exists():
        if path is None and not os.getenv("CRYPTOBOT_CONFIG") and EXAMPLE_CONFIG_PATH.exists():
            resolved = EXAMPLE_CONFIG_PATH
        else:
            raise FileNotFoundError(
                f"No se encontró la configuración: {resolved}. "
                "Copiá config/config.example.json a config/config.json."
            )
    try:
        with resolved.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"JSON inválido en {resolved}: {exc.msg} (línea {exc.lineno})."
        ) from exc
    if not isinstance(data, dict):
        raise ConfigurationError("La configuración raíz debe ser un objeto JSON.")
    return data, resolved


def load_settings(path: str | Path | None = None) -> BotSettings:
    """Carga y valida la configuración completa."""
    config, resolved = load_config_file(path)
    settings = BotSettings.from_config(config)
    # from_config es puro; conservamos la ruta para diagnósticos.
    return BotSettings(
        strategy=settings.strategy,
        risk=settings.risk,
        regime=settings.regime,
        notifications=settings.notifications,
        pairs=settings.pairs,
        exchange=settings.exchange,
        trading_mode=settings.trading_mode,
        dry_run=settings.dry_run,
        audit_db_path=settings.audit_db_path,
        config_path=str(resolved),
    )


def assert_safe_to_run(settings: BotSettings) -> None:
    """Guardián único invocado por estrategia, scripts y preflight."""
    settings.validate()


def safety_report(settings: BotSettings) -> list[tuple[str, bool, str]]:
    """Lista de comprobaciones legibles para el script de preflight."""
    return [
        ("dry_run activado", settings.dry_run is True, "Obligatorio en la versión 1"),
        (
            "modo spot",
            settings.trading_mode == ALLOWED_TRADING_MODE,
            "Sin futuros ni margen",
        ),
        (
            "sin apalancamiento",
            settings.trading_mode == "spot",
            "El leverage no está implementado",
        ),
        (
            "sin claves privadas",
            True,
            "Se validan al cargar el JSON (exchange.key/secret vacíos)",
        ),
        (
            "riesgo por operación",
            MIN_RISK_PER_TRADE <= settings.risk.risk_per_trade <= MAX_RISK_PER_TRADE,
            f"{settings.risk.risk_per_trade:.2%} (permitido 0.5%-1%)",
        ),
        (
            "pérdida diaria máxima",
            0 < settings.risk.max_daily_loss_pct <= MAX_DAILY_LOSS_PCT,
            f"{settings.risk.max_daily_loss_pct:.2%}",
        ),
        (
            "máximo de operaciones simultáneas",
            settings.risk.max_open_trades == MAX_OPEN_TRADES,
            str(settings.risk.max_open_trades),
        ),
    ]
