"""Analizador de mercado en segundo plano.

Mientras el panel está abierto consulta velas 1h/4h y calcula la misma
recomendación que la estrategia. Prefiere velas en vivo de Binance vía ccxt y,
si falla la red o falta ccxt, cae a los archivos feather descargados. Cada ciclo
queda disponible para el panel con su origen de datos y antigüedad.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any, Protocol

from config.settings import BotSettings

LIVE_LIMITS = {"1h": 1000, "4h": 400}
MIN_INTERVAL = 15
MAX_INTERVAL = 3600


class SettingsProvider(Protocol):
    def __call__(self) -> BotSettings: ...


class LiveDataError(RuntimeError):
    """No se pudieron obtener velas en vivo."""


class LiveMarketData:
    """Descarga de velas con ccxt y caché corta por par/temporalidad."""

    def __init__(self, ttl_seconds: float = 45.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}
        self._exchange: Any = None
        self._lock = threading.Lock()

    def load(self, pair: str, timeframe: str, limit: int) -> Any:
        key = (pair, timeframe)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and now - cached[0] < self.ttl_seconds:
                return cached[1].copy()

        frame = self._fetch(pair, timeframe, limit)
        with self._lock:
            self._cache[key] = (now, frame)
        return frame.copy()

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()

    def _fetch(self, pair: str, timeframe: str, limit: int) -> Any:
        try:
            import ccxt
            import pandas as pd
        except ImportError as exc:
            raise LiveDataError(
                "ccxt o pandas no están instalados; se usan datos locales."
            ) from exc

        with self._lock:
            exchange = self._exchange
            if exchange is None:
                try:
                    exchange = ccxt.binance(
                        {
                            "enableRateLimit": True,
                            "timeout": 8000,
                            "options": {"defaultType": "spot"},
                            "adjustForTimeDifference": True,
                        }
                    )
                except Exception as exc:
                    raise LiveDataError(
                        f"No se pudo crear el cliente de Binance: {exc}"
                    ) from exc
                self._exchange = exchange

        try:
            ohlcv = exchange.fetch_ohlcv(pair, timeframe=timeframe, limit=limit)
        except Exception as exc:  # ccxt lanza decenas de tipos propios
            raise LiveDataError(f"Binance no devolvió velas: {exc}") from exc
        if not ohlcv:
            raise LiveDataError("Binance devolvió una lista de velas vacía.")

        frame = pd.DataFrame(
            ohlcv,
            columns=["timestamp", "open", "high", "low", "close", "volume"],
        )
        frame["date"] = pd.to_datetime(frame["timestamp"], unit="ms", utc=True)
        frame = frame.drop(columns=["timestamp"]).sort_values("date").reset_index(
            drop=True
        )
        return frame[["date", "open", "high", "low", "close", "volume"]]


class MarketAnalyzer:
    """Hilo de análisis periódico con estado serializable."""

    def __init__(
        self,
        settings_provider: SettingsProvider,
        *,
        interval_seconds: int = 60,
        live: bool = True,
    ) -> None:
        self._settings_provider = settings_provider
        self._interval = _clamp_interval(interval_seconds)
        self._live_enabled = live
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._data = LiveMarketData(ttl_seconds=float(self._interval))
        self._started_at: str | None = None
        self._latest: dict[str, Any] = _empty_payload(live)
        self._last_error: str | None = None
        self._next_run_at: str | None = None

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._started_at = datetime.now(UTC).isoformat()
        self._thread = threading.Thread(
            target=self._loop,
            name="market-analyzer",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=3.0)

    def refresh_now(self) -> None:
        self._wake.set()

    def set_interval(self, seconds: int) -> int:
        self._interval = _clamp_interval(seconds)
        self._data.ttl_seconds = float(self._interval)
        self._wake.set()
        return self._interval

    @property
    def interval_seconds(self) -> int:
        return self._interval

    def status(self) -> dict[str, Any]:
        with self._lock:
            payload = dict(self._latest)
            payload.update(
                {
                    "running": bool(
                        self._thread is not None and self._thread.is_alive()
                    ),
                    "interval_seconds": self._interval,
                    "live_enabled": self._live_enabled,
                    "analyzer_started_at": self._started_at,
                    "next_run_at": self._next_run_at,
                    "last_error": self._last_error,
                }
            )
            return payload

    # ------------------------------------------------------------------
    # Hilo
    # ------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._run_cycle()
            except Exception as exc:  # el hilo no debe morir por un ciclo
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
            elapsed = time.monotonic() - started
            wait = max(1.0, self._interval - elapsed)
            with self._lock:
                self._next_run_at = datetime.fromtimestamp(
                    time.time() + wait, tz=UTC
                ).isoformat()
            self._wake.wait(timeout=wait)
            self._wake.clear()
        with self._lock:
            self._next_run_at = None

    def _run_cycle(self) -> None:
        try:
            from analytics.market_context import analyze
        except Exception as exc:  # pandas/TA-Lib ausentes
            raise RuntimeError(
                "Faltan dependencias de análisis (pandas/TA-Lib). "
                f"Detalle: {exc}"
            ) from exc

        settings = self._settings_provider()
        now = datetime.now(UTC)
        frames: dict[str, Any] = {}
        sources: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}

        for pair in settings.pairs:
            live_failed: str | None = None
            if self._live_enabled:
                try:
                    frame_1h = self._data.load(pair, settings.strategy.timeframe, LIVE_LIMITS.get("1h", 1000))
                    frame_4h = self._data.load(
                        pair, settings.strategy.informative_timeframe, LIVE_LIMITS.get("4h", 400)
                    )
                    frames[pair] = (frame_1h, frame_4h)
                    sources[pair] = {"source": "live", "detail": "Binance vía ccxt"}
                    continue
                except Exception as exc:
                    live_failed = str(exc)

            try:
                from analytics.market_context import local_frames

                frame_1h, frame_4h = local_frames(settings, pair)
                frames[pair] = (frame_1h, frame_4h)
                sources[pair] = {
                    "source": "local",
                    "detail": "Archivos feather descargados",
                    "live_error": live_failed,
                }
            except Exception as exc:
                errors[pair] = str(exc)
                sources[pair] = {
                    "source": "none",
                    "detail": str(exc),
                    "live_error": live_failed,
                }

        analysis = analyze(
            settings,
            now,
            frames=frames,
            strict=False,
            series_length=90,
        )
        payload = analysis.to_dict()
        payload["errors"].update(
            {pair: error for pair, error in errors.items() if pair not in payload["errors"]}
        )

        # Antigüedad real de la última vela usada, por par.
        for item in payload["pairs"]:
            source = sources.get(item["pair"], {"source": "unknown", "detail": ""})
            last_candle = datetime.fromisoformat(item["last_candle"])
            item["data_source"] = source.get("source", "unknown")
            item["data_detail"] = source.get("detail", "")
            item["data_age_minutes"] = int(
                max(0.0, (now - last_candle).total_seconds()) // 60
            )
            if source.get("live_error"):
                item["live_error"] = source["live_error"]

        source_values = {item["data_source"] for item in payload["pairs"]}
        if not payload["pairs"]:
            source_mode = "none"
        elif source_values == {"live"}:
            source_mode = "live"
        elif "live" in source_values:
            source_mode = "mixed"
        else:
            source_mode = "local"

        payload.update(
            {
                "available": bool(payload["pairs"]),
                "source_mode": source_mode,
                "data_sources": sources,
                "generated_at": now.isoformat(),
                "cycle": int(self._latest.get("cycle", 0)) + 1,
            }
        )
        with self._lock:
            self._latest = payload
            self._last_error = None


def _clamp_interval(seconds: int) -> int:
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        return 60
    return max(MIN_INTERVAL, min(MAX_INTERVAL, value))


def _empty_payload(live: bool) -> dict[str, Any]:
    return {
        "available": False,
        "cycle": 0,
        "generated_at": None,
        "source_mode": "none",
        "live_enabled": live,
        "session": None,
        "decision": None,
        "risk": None,
        "pairs": [],
        "errors": {},
        "data_sources": {},
    }
