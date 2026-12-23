"""Estado compartido del panel: configuración, bot, análisis y tareas."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import platform
import shutil
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from config.settings import (
    EXAMPLE_CONFIG_PATH,
    REPO_ROOT,
    BotSettings,
    ConfigurationError,
    load_settings,
    resolve_config_path,
    safety_report,
)
from core.timezones import describe_timezone
from ui import __version__
from ui.activity import (
    append_ui_event,
    audit_event_count,
    recent_audit_events,
    recent_jsonl,
    recent_notifications,
)
from ui.analyzer import MarketAnalyzer
from ui.bot import BotError, BotProcess
from ui.config_editor import ConfigEditError, ConfigEditor
from ui.jobs import JobError, JobManager
from ui.notify_test import test_channel
from ui.secrets import SecretsError, SecretsStore
from ui.trades import TRADE_DB_RELATIVE_PATH, TradeReadError, read_trade_state


class ActionError(RuntimeError):
    """Acción rechazada con un mensaje apto para mostrar al operador."""


class AppState:
    """Fachada que usa el servidor HTTP y que concentra las reglas del panel."""

    def __init__(
        self,
        repo_root: Path = REPO_ROOT,
        *,
        analysis_interval: int = 60,
        live_data: bool = True,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.log_dir = self.repo_root / "user_data" / "logs"
        self.config_target = _config_target()
        _bootstrap_config(self.config_target)

        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._settings_error: str | None = None
        self._settings = self._load_initial_settings()

        self.editor = ConfigEditor(
            source_path=Path(self._settings.config_path or self.config_target),
            write_path=self.config_target,
        )
        self.secrets = SecretsStore(self.repo_root / "user_data" / "secrets.env")
        self.bot = BotProcess(self.repo_root)
        self.jobs = JobManager(self.repo_root)
        self.analyzer = MarketAnalyzer(
            self.current_settings,
            interval_seconds=analysis_interval,
            live=live_data,
        )

    # ------------------------------------------------------------------
    # Configuración
    # ------------------------------------------------------------------
    def current_settings(self) -> BotSettings:
        with self._lock:
            return self._settings

    def _load_initial_settings(self) -> BotSettings:
        try:
            path = self.config_target if self.config_target.exists() else None
            return load_settings(path)
        except (ConfigurationError, FileNotFoundError, ValueError) as exc:
            self._settings_error = str(exc)
            try:
                return load_settings(EXAMPLE_CONFIG_PATH)
            except (ConfigurationError, FileNotFoundError, ValueError):
                raise

    def get_config(self) -> dict[str, Any]:
        settings = self.current_settings()
        try:
            view = self.editor.view(settings)
        except ConfigEditError as exc:
            raise ActionError(str(exc)) from exc
        view["settings_error"] = self._settings_error
        return view

    def save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            _, new_settings = self.editor.save(payload)
        except ConfigEditError as exc:
            raise ActionError(str(exc)) from exc

        with self._lock:
            self._settings = new_settings
            self._settings_error = None
            self._cache.clear()
        self.analyzer.refresh_now()
        append_ui_event(
            "config_saved",
            pairs=list(new_settings.pairs),
            risk_per_trade=new_settings.risk.risk_per_trade,
            stop_loss_pct=new_settings.risk.stop_loss_pct,
        )
        running = self.bot.is_running()
        view = self.get_config()
        return {
            "config": view,
            "restart_required": running,
            "message": (
                "Configuración guardada. Reiniciá el bot para aplicarla."
                if running
                else "Configuración guardada y validada."
            ),
        }

    # ------------------------------------------------------------------
    # Bot
    # ------------------------------------------------------------------
    def start_bot(self) -> dict[str, Any]:
        if self._settings_error:
            raise ActionError(
                "La configuración actual es inválida; corregila antes de arrancar. "
                f"Detalle: {self._settings_error}"
            )
        settings = self.current_settings()
        try:
            status = self.bot.start(
                settings,
                self.config_target,
                env=self.secrets.environment(),
            )
        except BotError as exc:
            raise ActionError(str(exc)) from exc
        append_ui_event(
            "bot_start",
            pid=status.get("pid"),
            pairs=list(settings.pairs),
            dry_run=True,
        )
        self.analyzer.refresh_now()
        self._cache.clear()
        return status

    def stop_bot(self) -> dict[str, Any]:
        try:
            status = self.bot.stop()
        except BotError as exc:
            raise ActionError(str(exc)) from exc
        append_ui_event("bot_stop", pid=status.get("pid"))
        self._cache.clear()
        return status

    # ------------------------------------------------------------------
    # Secretos y canales
    # ------------------------------------------------------------------
    def secrets_status(self) -> dict[str, Any]:
        return {"values": self.secrets.status()}

    def update_secrets(self, payload: dict[str, Any]) -> dict[str, Any]:
        values = payload.get("values", payload)
        if not isinstance(values, dict):
            raise ActionError("'values' debe ser un objeto.")
        try:
            status = self.secrets.update(values)
        except SecretsError as exc:
            raise ActionError(str(exc)) from exc
        append_ui_event("secrets_updated", keys=sorted(values))
        return {"values": status}

    def clear_secrets(self) -> dict[str, Any]:
        status = self.secrets.clear()
        append_ui_event("secrets_cleared")
        return {"values": status}

    def test_channel(self, channel: str) -> dict[str, Any]:
        try:
            result = test_channel(channel, self.secrets)
        except ValueError as exc:
            raise ActionError(str(exc)) from exc
        append_ui_event("channel_test", channel=channel, ok=result.get("ok"))
        return result

    # ------------------------------------------------------------------
    # Análisis y tareas
    # ------------------------------------------------------------------
    def set_analysis_interval(self, seconds: Any) -> int:
        try:
            value = self.analyzer.set_interval(int(seconds))
        except (TypeError, ValueError) as exc:
            raise ActionError("El intervalo debe ser un número de segundos.") from exc
        append_ui_event("analysis_interval", seconds=value)
        return value

    def start_job(self, kind: str, timerange: str | None = None) -> dict[str, Any]:
        try:
            status = self.jobs.start(
                kind,
                timerange=timerange,
                secret_env=self.secrets.environment(),
                config_path=self.config_target,
            )
        except JobError as exc:
            raise ActionError(str(exc)) from exc
        append_ui_event("job_start", kind=kind, timerange=timerange)
        return status

    def stop_job(self) -> dict[str, Any]:
        status = self.jobs.stop()
        append_ui_event("job_stop", kind=status.get("kind"))
        return status

    # ------------------------------------------------------------------
    # Instantáneas para la interfaz
    # ------------------------------------------------------------------
    def status_payload(self) -> dict[str, Any]:
        settings = self.current_settings()
        trades = self._cached(
            "trades",
            2.0,
            lambda: read_trade_state(
                settings,
                db_path=self.repo_root / TRADE_DB_RELATIVE_PATH,
                recent_limit=50,
            ),
        )
        audit = self._cached(
            "audit",
            2.0,
            lambda: {
                "count": audit_event_count(settings.audit_db_file()),
                "events": recent_audit_events(settings.audit_db_file(), limit=12),
            },
        )
        notifications = self._cached(
            "notifications",
            4.0,
            lambda: recent_notifications(self._notifications_path(settings), limit=8),
        )
        panel_events = self._cached(
            "panel_events",
            4.0,
            lambda: recent_jsonl(self.log_dir / "ui_events.jsonl", limit=8),
        )

        return {
            "app": {
                "version": __version__,
                "now": _now_iso(),
                "repo_root": str(self.repo_root),
            },
            "environment": self._cached("environment", 10.0, self._environment),
            "config": {
                "path": str(self.config_target),
                "source": settings.config_path,
                "pairs": list(settings.pairs),
                "summary": {
                    "exchange": settings.exchange,
                    "trading_mode": settings.trading_mode,
                    "dry_run": settings.dry_run,
                    "timeframe": settings.strategy.timeframe,
                    "informative_timeframe": settings.strategy.informative_timeframe,
                    "initial_capital": settings.risk.initial_capital,
                    "risk_per_trade": settings.risk.risk_per_trade,
                    "stop_loss_pct": settings.risk.stop_loss_pct,
                    "max_daily_loss_pct": settings.risk.max_daily_loss_pct,
                    "max_open_trades": settings.risk.max_open_trades,
                    "take_profit_r": settings.strategy.take_profit_r,
                    "session_start_hour_utc": settings.regime.session_start_hour_utc,
                    "session_end_hour_utc": settings.regime.session_end_hour_utc,
                    "timezone": settings.regime.timezone,
                    "timezone_label": describe_timezone(settings.regime.timezone),
                    "avoid_weekends": settings.regime.avoid_weekends,
                },
                "safety": [
                    {"label": label, "ok": ok, "detail": detail}
                    for label, ok, detail in safety_report(settings)
                ],
                "error": self._settings_error,
            },
            "bot": self.bot.status(),
            "analysis": self.analyzer.status(),
            "trades": trades,
            "activity": {
                "audit_count": audit["count"],
                "events": audit["events"],
                "notifications": notifications,
                "panel_events": panel_events,
            },
            "jobs": self.jobs.status(),
            "secrets": {"values": self.secrets.status()},
            "data": self._cached("data", 10.0, self._data_files),
            "backtests": self._cached("backtests", 10.0, self._backtest_files),
            "warnings": self._warnings(settings, trades),
        }

    def sse_payload(self, bot_seq: int, job_seq: int) -> dict[str, Any]:
        bot_logs = self.bot.logs_since(bot_seq)
        job_logs = self.jobs.logs_since(job_seq)
        return {
            "status": self.status_payload(),
            "bot_logs": bot_logs["lines"],
            "bot_cursor": bot_logs["cursor"],
            "job_logs": job_logs["lines"],
            "job_cursor": job_logs["cursor"],
        }

    def logs_payload(self) -> dict[str, Any]:
        return {
            "bot": self.bot.log_tail(200),
            "jobs": self.jobs.logs_since(0)["lines"],
        }

    def log_file_path(self, target: str) -> Path | None:
        settings = self.current_settings()
        mapping = {
            "bot": self.bot.log_path,
            "freqtrade": self.log_dir / "freqtrade.log",
            "panel": self.log_dir / "ui_events.jsonl",
            "notifications": self._notifications_path(settings),
        }
        return mapping.get(target)

    # ------------------------------------------------------------------
    # Utilidades internas
    # ------------------------------------------------------------------
    def _environment(self) -> dict[str, Any]:
        venv_python = self.repo_root / ".venv" / "Scripts" / "python.exe"
        if not venv_python.exists():
            venv_python = self.repo_root / ".venv" / "bin" / "python"
        return {
            "python": sys.executable,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "venv_python": str(venv_python),
            "venv_exists": venv_python.exists(),
            "using_venv": _same_path(sys.executable, venv_python),
            "freqtrade": _module_available("freqtrade"),
            "pandas": _module_available("pandas"),
            "talib": _module_available("talib"),
            "ccxt": _module_available("ccxt"),
        }

    def _warnings(
        self,
        settings: BotSettings,
        trades: dict[str, Any],
    ) -> list[str]:
        warnings: list[str] = []
        if self._settings_error:
            warnings.append(f"Configuración inválida: {self._settings_error}")
        environment = self._cached("environment", 10.0, self._environment)
        if not environment["freqtrade"]:
            warnings.append(
                "Freqtrade no está instalado en este intérprete: el panel abre, "
                "pero no puede arrancar el bot."
            )
        if not environment["pandas"] or not environment["talib"]:
            warnings.append(
                "Pandas/TA-Lib no están disponibles: el análisis de mercado "
                "no se puede calcular."
            )
        if not environment["venv_exists"]:
            warnings.append(
                "No se encontró .venv. Repará el entorno virtual para ejecutar "
                "el bot y las tareas."
            )
        elif not environment["using_venv"]:
            warnings.append(
                "El panel corre con otro intérprete distinto de .venv; el bot y "
                "las tareas usarán ese mismo intérprete."
            )
        for pair in settings.pairs:
            base = pair.replace("/", "_")
            path = (
                self.repo_root
                / "user_data"
                / "data"
                / settings.exchange
                / f"{base}-1h.feather"
            )
            if not path.exists():
                warnings.append(
                    f"Sin datos locales de {pair}: descargalos para el backtest "
                    "o el análisis sin conexión."
                )
        if trades.get("available") and trades.get("open"):
            warnings.append(
                "Hay una operación abierta: la estrategia gestiona stop, trailing "
                "y take-profit sin intervención del panel."
            )
        return warnings

    def _notifications_path(self, settings: BotSettings) -> Path:
        path = Path(settings.notifications.jsonl_path)
        return path if path.is_absolute() else self.repo_root / path

    def _data_files(self) -> list[dict[str, Any]]:
        directory = self.repo_root / "user_data" / "data" / self.current_settings().exchange
        if not directory.exists():
            return []
        files: list[dict[str, Any]] = []
        for path in sorted(directory.glob("*.feather")):
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append(
                {
                    "name": path.name,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "modified": _mtime_iso(stat.st_mtime),
                }
            )
        return files

    def _backtest_files(self) -> list[dict[str, Any]]:
        directory = self.repo_root / "user_data" / "backtest_results"
        if not directory.exists():
            return []
        candidates = [
            path
            for path in directory.glob("*")
            if path.suffix.lower() in {".zip", ".json"}
            and not path.name.endswith(".meta.json")
            and not path.name.startswith(".")
        ]
        candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        return [
            {
                "name": path.name,
                "size_kb": round(path.stat().st_size / 1024, 1),
                "modified": _mtime_iso(path.stat().st_mtime),
            }
            for path in candidates[:12]
        ]

    def _cached(self, key: str, ttl: float, factory: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None and now - cached[0] < ttl:
            return cached[1]
        try:
            value = factory()
        except (TradeReadError, OSError) as exc:
            value = {"error": str(exc)}
        with self._lock:
            self._cache[key] = (now, value)
        return value

    def shutdown(self) -> None:
        self.analyzer.stop()
        with contextlib.suppress(Exception):
            self.jobs.stop()


def _config_target() -> Path:
    env_path = os.getenv("CRYPTOBOT_CONFIG")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return Path(resolve_config_path())


def _bootstrap_config(target: Path) -> None:
    """Crea config.json desde el ejemplo seguro si todavía no existe."""
    if target.exists():
        return
    if not EXAMPLE_CONFIG_PATH.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(EXAMPLE_CONFIG_PATH, target)


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _same_path(left: str, right: Path) -> bool:
    try:
        return Path(left).resolve() == right.resolve()
    except OSError:
        return os.path.normcase(left) == os.path.normcase(str(right))


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def _mtime_iso(timestamp: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()
