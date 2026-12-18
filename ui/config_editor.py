"""Edición validada de la configuración desde el panel.

Sólo se exponen las secciones propias de CryptoBot (``strategy``, ``risk``,
``regime`` y ``notifications``) y la lista de pares. Los campos de seguridad de
Freqtrade no son editables desde la interfaz: ``dry_run``, ``trading_mode``,
``margin_mode``, ``exchange.name`` y las claves privadas permanecen bajo el
guardián de ``config.settings``.

Cada guardado se valida con ``BotSettings.from_config`` antes de tocar el disco
y se escribe de forma atómica, conservando el resto del JSON original.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

from config.settings import (
    BotSettings,
    ConfigurationError,
    NotificationSettings,
    RegimeSettings,
    RiskSettings,
    StrategySettings,
    safety_report,
)

EDITABLE_SECTIONS: dict[str, type] = {
    "strategy": StrategySettings,
    "risk": RiskSettings,
    "regime": RegimeSettings,
    "notifications": NotificationSettings,
}


class ConfigEditError(ValueError):
    """Los cambios propuestos no son válidos o inseguros."""


class ConfigEditor:
    """Vista editable y guardado atómico de ``config/config.json``."""

    def __init__(self, source_path: Path, write_path: Path) -> None:
        self.source_path = Path(source_path)
        self.write_path = Path(write_path)

    def load_raw(self) -> dict[str, Any]:
        path = self.write_path if self.write_path.exists() else self.source_path
        if not path.exists():
            raise ConfigEditError(
                f"No se encontró la configuración: {path}. "
                "Copiá config/config.example.json a config/config.json."
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ConfigEditError(
                f"JSON inválido en {path}: {exc.msg} (línea {exc.lineno})."
            ) from exc
        if not isinstance(data, dict):
            raise ConfigEditError("La configuración raíz debe ser un objeto JSON.")
        return data

    def view(self, settings: BotSettings) -> dict[str, Any]:
        raw = self.load_raw()
        sections = {
            name: _jsonable(asdict(getattr(settings, name)))
            for name in EDITABLE_SECTIONS
        }
        cryptobot = raw.get("cryptobot", {})
        return {
            "sections": sections,
            "pairs": list(settings.pairs),
            "source_path": str(self.source_path),
            "write_path": str(self.write_path),
            "using_example": self.write_path != self.source_path and not self.write_path.exists(),
            "exchange": settings.exchange,
            "trading_mode": settings.trading_mode,
            "audit_db_path": settings.audit_db_path,
            "derived": {
                "dry_run_wallet": settings.risk.initial_capital,
                "stoploss": settings.stop_loss_ratio,
                "max_open_trades": settings.risk.max_open_trades,
                "timeframe": settings.strategy.timeframe,
                "pair_whitelist": list(
                    raw.get("exchange", {}).get("pair_whitelist", [])
                ),
                "minimal_roi": raw.get("minimal_roi", {}),
                "cryptobot_pairs": cryptobot.get("pairs"),
            },
            "safety": [
                {"label": label, "ok": ok, "detail": detail}
                for label, ok, detail in safety_report(settings)
            ],
        }

    def save(
        self,
        payload: dict[str, Any],
        *,
        write: bool = True,
    ) -> tuple[dict[str, Any], BotSettings]:
        """Valida y guarda. Devuelve el JSON resultante y la configuración nueva."""
        if not isinstance(payload, dict):
            raise ConfigEditError("El cuerpo debe ser un objeto JSON.")

        raw = self.load_raw()
        merged = copy.deepcopy(raw)

        pairs = payload.get("pairs", merged.get("cryptobot", {}).get("pairs"))
        pairs = _validate_pairs(pairs)

        incoming = payload.get("sections", {})
        if not isinstance(incoming, dict):
            raise ConfigEditError("'sections' debe ser un objeto.")

        cryptobot = merged.setdefault("cryptobot", {})
        if not isinstance(cryptobot, dict):
            raise ConfigEditError("'cryptobot' debe ser un objeto.")

        normalized: dict[str, dict[str, Any]] = {}
        for name, cls in EDITABLE_SECTIONS.items():
            current = cryptobot.get(name, {})
            if not isinstance(current, dict):
                raise ConfigEditError(f"cryptobot.{name} debe ser un objeto.")
            values = incoming.get(name, {})
            if not isinstance(values, dict):
                raise ConfigEditError(f"'{name}' debe ser un objeto.")
            # Se conservan los campos no enviados para no perder ajustes.
            combined = {**current, **values}
            normalized[name] = _coerce_fields(cls, combined)

        for name, values in normalized.items():
            cryptobot[name] = values
        cryptobot["pairs"] = pairs

        exchange = merged.setdefault("exchange", {})
        if not isinstance(exchange, dict):
            raise ConfigEditError("'exchange' debe ser un objeto.")
        exchange["pair_whitelist"] = pairs

        # Campos de Freqtrade que deben seguir siendo coherentes con la sección
        # propia. No son editables por separado: se derivan del riesgo.
        merged["max_open_trades"] = normalized["risk"]["max_open_trades"]
        merged["dry_run_wallet"] = normalized["risk"]["initial_capital"]
        merged["stoploss"] = -float(normalized["risk"]["stop_loss_pct"])
        merged["timeframe"] = normalized["strategy"]["timeframe"]
        merged["minimal_roi"] = {}

        try:
            new_settings = BotSettings.from_config(merged)
        except ConfigurationError as exc:
            raise ConfigEditError(str(exc)) from exc

        if write:
            self._write(merged)
        return merged, new_settings

    def _write(self, payload: dict[str, Any]) -> None:
        self.write_path.parent.mkdir(parents=True, exist_ok=True)
        if self.write_path.exists():
            shutil.copy2(self.write_path, self.write_path.with_suffix(".json.bak"))

        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        handle, temp_name = tempfile.mkstemp(
            prefix="config-", suffix=".json", dir=str(self.write_path.parent)
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(serialized)
            os.replace(temp_name, self.write_path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


def _coerce_fields(cls: type, values: dict[str, Any]) -> dict[str, Any]:
    """Valida tipos contra los valores por defecto del dataclass."""
    known = {item.name: item for item in fields(cls)}
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ConfigEditError(
            f"Claves desconocidas en {cls.__name__}: {', '.join(unknown)}"
        )

    result: dict[str, Any] = {}
    for name, item in known.items():
        if name not in values:
            continue
        value = values[name]
        default = item.default
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ConfigEditError(f"{cls.__name__}.{name} debe ser booleano.")
        elif isinstance(default, int):
            if not isinstance(value, int) or isinstance(value, bool):
                raise ConfigEditError(f"{cls.__name__}.{name} debe ser un entero.")
        elif isinstance(default, float):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ConfigEditError(f"{cls.__name__}.{name} debe ser numérico.")
            value = float(value)
        elif isinstance(default, str) and not isinstance(value, str):
            raise ConfigEditError(f"{cls.__name__}.{name} debe ser texto.")
        result[name] = value
    return result


def _validate_pairs(value: Any) -> list[str]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ConfigEditError("'pairs' debe ser una lista de pares.")
    pairs = [str(item).strip().upper() for item in value if str(item).strip()]
    if not pairs:
        raise ConfigEditError("Debe configurarse al menos un par.")
    if len(set(pairs)) != len(pairs):
        raise ConfigEditError("Hay pares duplicados.")
    for pair in pairs:
        if "/" not in pair or not pair.endswith("/USDT"):
            raise ConfigEditError(
                f"Par inválido '{pair}': el formato admitido es BASE/USDT."
            )
    return pairs


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value
