"""Almacenamiento local de secretos de notificación.

Los secretos se guardan fuera de ``config/config.json`` en
``user_data/secrets.env`` (ignorado por git) con formato ``CLAVE=valor``. La
interfaz nunca devuelve el valor completo: sólo si está configurado y una pista.

El proceso del bot que lanza el panel hereda estas variables de entorno, por lo
que la estrategia y el notificador las usan sin cambios.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SECRETS_PATH = REPO_ROOT / "user_data" / "secrets.env"

TELEGRAM_TOKEN = "CRYPTOBOT_TELEGRAM_TOKEN"
TELEGRAM_CHAT_ID = "CRYPTOBOT_TELEGRAM_CHAT_ID"
WEBHOOK_URL = "CRYPTOBOT_WEBHOOK_URL"

SECRET_KEYS: tuple[str, ...] = (TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, WEBHOOK_URL)

_TELEGRAM_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{10,}$")
_TELEGRAM_CHAT_RE = re.compile(r"^-?\d+$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class SecretsError(ValueError):
    """Un secreto tiene un formato inválido."""


@dataclass
class SecretsStore:
    """Lectura y escritura acotada de las variables de notificación."""

    path: Path = DEFAULT_SECRETS_PATH

    def read_file(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        values: dict[str, str] = {}
        for raw_line in self.path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key not in SECRET_KEYS:
                continue
            values[key] = _unquote(value.strip())
        return values

    def values(self) -> dict[str, str]:
        """Variables efectivas: entorno del sistema, sobreescrito por el archivo."""
        merged = {key: os.environ[key] for key in SECRET_KEYS if os.environ.get(key)}
        merged.update(self.read_file())
        return merged

    def environment(self) -> dict[str, str]:
        """Variables para inyectar en el proceso hijo del bot."""
        return self.values()

    def status(self) -> dict[str, dict[str, Any]]:
        file_values = self.read_file()
        effective = self.values()
        labels = {
            TELEGRAM_TOKEN: "Telegram · token del bot",
            TELEGRAM_CHAT_ID: "Telegram · chat ID",
            WEBHOOK_URL: "Webhook HTTP",
        }
        result: dict[str, dict[str, Any]] = {}
        for key in SECRET_KEYS:
            value = effective.get(key, "")
            source = "none"
            if file_values.get(key):
                source = "file"
            elif value:
                source = "environment"
            result[key] = {
                "configured": bool(value),
                "source": source,
                "hint": _hint(value),
                "label": labels[key],
                "env": key,
            }
        return result

    def update(self, updates: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """Aplica cambios: cadena vacía o ``None`` elimina la clave."""
        current = self.read_file()
        for key, raw in updates.items():
            if key not in SECRET_KEYS:
                raise SecretsError(f"Variable desconocida: {key}")
            if raw is None:
                current.pop(key, None)
                continue
            if not isinstance(raw, str):
                raise SecretsError(f"{key} debe ser texto.")
            value = raw.strip()
            if not value:
                current.pop(key, None)
                continue
            _validate(key, value)
            current[key] = value
        self._write(current)
        return self.status()

    def clear(self) -> dict[str, dict[str, Any]]:
        self._write({})
        return self.status()

    def _write(self, values: Mapping[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Secretos locales de CryptoBot. No versionar.",
            "# Generado por el panel; podés editarlo a mano con el bot detenido.",
            "",
        ]
        for key in SECRET_KEYS:
            value = values.get(key)
            if value:
                lines.append(f"{key}={_quote(value)}")
        payload = "\n".join(lines) + "\n"

        handle, temp_name = tempfile.mkstemp(
            prefix="secrets-", suffix=".env", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


def _validate(key: str, value: str) -> None:
    if _CONTROL_RE.search(value):
        raise SecretsError(f"{key} contiene caracteres de control.")
    if len(value) > 500:
        raise SecretsError(f"{key} es demasiado largo.")
    if key == TELEGRAM_TOKEN and not _TELEGRAM_TOKEN_RE.match(value):
        raise SecretsError(
            "El token de Telegram debe tener el formato 123456:ABC..."
        )
    if key == TELEGRAM_CHAT_ID and not _TELEGRAM_CHAT_RE.match(value):
        raise SecretsError("El chat ID de Telegram debe ser numérico (puede ser negativo).")
    if key == WEBHOOK_URL:
        if not value.startswith(("http://", "https://")):
            raise SecretsError("El webhook debe empezar con http:// o https://.")
        if any(char.isspace() for char in value):
            raise SecretsError("El webhook no puede contener espacios.")


def _hint(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return f"{value[:2]}…{value[-4:]}"


def _quote(value: str) -> str:
    if any(char.isspace() for char in value) or any(char in value for char in "\"'"):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == '"':
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1]
    return value
