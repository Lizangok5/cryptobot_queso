"""Notificaciones de acciones del bot.

Canales disponibles:

- consola/log de Freqtrade (siempre disponible);
- archivo JSONL local para auditoría y automatización;
- Telegram opcional (token y chat_id por variables de entorno);
- webhook HTTP opcional (URL por variable de entorno).

Los secretos nunca se guardan en el JSON de configuración ni en los archivos
de notificaciones. Un fallo de un canal externo se registra y no interrumpe el
bucle de trading.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import NotificationSettings

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[1]

SEVERITY_LEVELS = {
    "debug": 10,
    "info": 20,
    "warning": 30,
    "error": 40,
    "critical": 50,
}


@dataclass(frozen=True)
class Notification:
    """Evento notificable, serializable y sin secretos."""

    event: str
    title: str
    message: str
    severity: str = "info"
    pair: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.timestamp,
            "event": self.event,
            "severity": self.severity,
            "pair": self.pair,
            "title": self.title,
            "message": self.message,
            "details": self.details,
        }

    def as_text(self) -> str:
        pair = f" [{self.pair}]" if self.pair else ""
        return f"CryptoBot{pair} | {self.title}\n{self.message}"


class Notifier:
    """Envía notificaciones por los canales configurados.

    ``transport`` permite inyectar un enviador en pruebas o integrar otro
    canal sin tocar la estrategia. Si se entrega, reemplaza a Telegram y al
    webhook.
    """

    def __init__(
        self,
        settings: NotificationSettings,
        *,
        repo_root: Path | None = None,
        transport: Callable[[dict[str, Any]], None] | None = None,
        sync: bool = False,
    ) -> None:
        settings.validate()
        self.settings = settings
        self.repo_root = repo_root or REPO_ROOT
        self._transport = transport
        self._sync = sync
        self._lock = threading.Lock()
        self._dedup: dict[str, float] = {}
        self._warned: set[str] = set()
        self._min_level = SEVERITY_LEVELS[settings.min_severity]
        self._jsonl_path = self._resolve_path(settings.jsonl_path)
        if settings.enabled:
            self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    def _resolve_path(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else self.repo_root / path

    def notify(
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
    ) -> bool:
        """Registra y envía una notificación. Devuelve False si fue deduplicada."""
        if not self.settings.enabled:
            return False
        level = SEVERITY_LEVELS.get(severity)
        if level is None:
            logger.warning("Severidad de notificación desconocida: %s", severity)
            return False
        if level < self._min_level:
            return False

        now = time.monotonic()
        key = dedup_key or f"{event}:{pair or '-'}:{title}"
        window = (
            self.settings.dedup_seconds if dedup_seconds is None else dedup_seconds
        )
        with self._lock:
            last = self._dedup.get(key)
            if last is not None and window > 0 and now - last < window:
                return False
            self._dedup[key] = now
            # Limpieza acotada para que el diccionario no crezca sin límite.
            if len(self._dedup) > 1000:
                cutoff = now - max(window, 3600)
                self._dedup = {
                    item: stamp
                    for item, stamp in self._dedup.items()
                    if stamp >= cutoff
                }

        notification = Notification(
            event=event,
            title=title,
            message=message,
            severity=severity,
            pair=pair,
            details=details or {},
        )

        if self.settings.console:
            logger.log(level, "NOTIFICACION | %s | %s", notification.title, notification.message)
            print(f"[NOTIFICACION] {notification.as_text()}", flush=True)

        self._write_jsonl(notification)
        self._dispatch(notification)
        return True

    def _write_jsonl(self, notification: Notification) -> None:
        try:
            self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self._jsonl_path.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        notification.to_dict(),
                        ensure_ascii=False,
                        default=str,
                        sort_keys=True,
                    )
                    + "\n"
                )
        except OSError as exc:
            logger.warning("No se pudo escribir la notificación local: %s", exc)

    def _dispatch(self, notification: Notification) -> None:
        if self._transport is not None:
            self._run(lambda: self._transport(notification.to_dict()))
            return

        tasks: list[Callable[[], None]] = []
        if self.settings.telegram_enabled:
            tasks.append(lambda: self._send_telegram(notification))
        if os.getenv(self.settings.webhook_url_env):
            tasks.append(lambda: self._send_webhook(notification))
        for task in tasks:
            self._run(task)

    def _run(self, task: Callable[[], None]) -> None:
        if self._sync:
            self._safe_call(task)
        else:
            threading.Thread(target=self._safe_call, args=(task,), daemon=True).start()

    @staticmethod
    def _safe_call(task: Callable[[], None]) -> None:
        try:
            task()
        except Exception as exc:  # un canal externo nunca debe tumbar el bot
            logger.warning("No se pudo enviar una notificación externa: %s", exc)

    def _send_telegram(self, notification: Notification) -> None:
        token = os.getenv(self.settings.telegram_token_env)
        chat_id = os.getenv(self.settings.telegram_chat_id_env)
        if not token or not chat_id:
            self._warn_once(
                "telegram_env",
                "Telegram está habilitado pero faltan %s/%s; se omite el envío.",
                self.settings.telegram_token_env,
                self.settings.telegram_chat_id_env,
            )
            return
        payload = {
            "chat_id": chat_id,
            "text": notification.as_text(),
            "disable_web_page_preview": True,
        }
        self._post_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            payload,
            "Telegram",
        )

    def _send_webhook(self, notification: Notification) -> None:
        url = os.getenv(self.settings.webhook_url_env)
        if not url:
            return
        self._post_json(url, notification.to_dict(), "webhook")

    def _post_json(self, url: str, payload: dict[str, Any], label: str) -> None:
        data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            response.read()
        logger.debug("Notificación %s enviada.", label)

    def _warn_once(self, key: str, message: str, *args: Any) -> None:
        if key in self._warned:
            return
        self._warned.add(key)
        logger.warning(message, *args)
