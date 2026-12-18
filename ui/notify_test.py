"""Pruebas de canales de notificación desde el panel.

Se ejecutan en el proceso del servidor con los secretos guardados. Nunca se
devuelve el token: cualquier mensaje de error se sanitiza antes de exponerlo.
"""

from __future__ import annotations

import contextlib
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any

from ui.secrets import (
    TELEGRAM_CHAT_ID,
    TELEGRAM_TOKEN,
    WEBHOOK_URL,
    SecretsStore,
)


def test_channel(channel: str, store: SecretsStore) -> dict[str, Any]:
    values = store.values()
    if channel == "telegram":
        return _test_telegram(values)
    if channel == "webhook":
        return _test_webhook(values)
    raise ValueError(f"Canal desconocido: {channel}")


def _test_telegram(values: dict[str, str]) -> dict[str, Any]:
    token = values.get(TELEGRAM_TOKEN)
    chat_id = values.get(TELEGRAM_CHAT_ID)
    if not token or not chat_id:
        return {
            "ok": False,
            "channel": "telegram",
            "detail": "Faltan el token o el chat ID de Telegram.",
        }
    payload = {
        "chat_id": chat_id,
        "text": (
            "CryptoBot · prueba de conexión desde el panel "
            f"({datetime.now(UTC):%Y-%m-%d %H:%M} UTC)"
        ),
        "disable_web_page_preview": True,
    }
    try:
        status, body = _post_json(
            f"https://api.telegram.org/bot{token}/sendMessage", payload
        )
    except Exception as exc:
        return {
            "ok": False,
            "channel": "telegram",
            "detail": _sanitize(str(exc), token),
        }

    parsed: Any = None
    with contextlib.suppress(json.JSONDecodeError, TypeError):
        parsed = json.loads(body)
    ok = status == 200 and isinstance(parsed, dict) and parsed.get("ok") is True
    detail = "Mensaje enviado a Telegram."
    if not ok:
        description = ""
        if isinstance(parsed, dict):
            description = str(parsed.get("description") or "")
        detail = description or f"Telegram respondió HTTP {status}."
    return {
        "ok": ok,
        "channel": "telegram",
        "status": status,
        "detail": _sanitize(detail, token),
    }


def _test_webhook(values: dict[str, str]) -> dict[str, Any]:
    url = values.get(WEBHOOK_URL)
    if not url:
        return {
            "ok": False,
            "channel": "webhook",
            "detail": "No hay URL de webhook configurada.",
        }
    payload = {
        "event": "cryptobot_test",
        "ts": datetime.now(UTC).isoformat(),
        "message": "Prueba de conexión desde el panel de CryptoBot.",
    }
    try:
        status, _ = _post_json(url, payload)
    except Exception as exc:
        return {
            "ok": False,
            "channel": "webhook",
            "detail": _sanitize(str(exc), url),
        }
    return {
        "ok": 200 <= status < 300,
        "channel": "webhook",
        "status": status,
        "detail": f"El webhook respondió HTTP {status}.",
    }


def _post_json(url: str, payload: dict[str, Any]) -> tuple[int, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            body = response.read(4096).decode("utf-8", errors="replace")
            return int(response.status), body
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        return int(exc.code), body


def _sanitize(text: str, secret: str) -> str:
    cleaned = text.replace(secret, "***") if secret else text
    return cleaned[:300]
