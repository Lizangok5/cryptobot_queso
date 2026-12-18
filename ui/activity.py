"""Actividad del bot: auditoría, notificaciones y acciones del panel.

Todas las funciones son de lectura salvo ``append_ui_event``, que escribe un
JSONL separado. Nunca se mezclan secretos en estos registros.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import REPO_ROOT


def recent_audit_events(
    path: str | Path,
    *,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Últimos eventos del log de auditoría, sin crear la base si no existe."""
    db_path = Path(path)
    if not db_path.exists() or limit <= 0:
        return []
    try:
        connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "bot_events" not in tables:
                return []
            rows = connection.execute(
                "SELECT id, ts, event_type, pair, details "
                "FROM bot_events ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return []

    events: list[dict[str, Any]] = []
    for row in rows:
        try:
            details = json.loads(row["details"])
        except (json.JSONDecodeError, TypeError):
            details = {"raw": row["details"]}
        events.append(
            {
                "id": row["id"],
                "ts": row["ts"],
                "event_type": row["event_type"],
                "pair": row["pair"],
                "details": details,
            }
        )
    return events


def audit_event_count(path: str | Path) -> int:
    db_path = Path(path)
    if not db_path.exists():
        return 0
    try:
        connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "bot_events" not in tables:
                return 0
            row = connection.execute("SELECT COUNT(*) FROM bot_events").fetchone()
            return int(row[0]) if row else 0
        finally:
            connection.close()
    except sqlite3.Error:
        return 0


def recent_notifications(
    path: str | Path,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Últimas líneas válidas del JSONL de notificaciones."""
    return recent_jsonl(path, limit=limit)


def recent_jsonl(path: str | Path, *, limit: int = 20) -> list[dict[str, Any]]:
    """Últimas entradas válidas de un JSONL, sin cargar el archivo completo."""
    jsonl_path = Path(path)
    if not jsonl_path.exists() or limit <= 0:
        return []
    try:
        lines = jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    items: list[dict[str, Any]] = []
    for line in reversed(lines):
        if len(items) >= limit:
            break
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            items.append(payload)
    return items


def append_ui_event(event: str, **details: Any) -> None:
    """Registra acciones del panel (arranques, paradas, cambios de config)."""
    path = REPO_ROOT / "user_data" / "logs" / "ui_events.jsonl"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "event": event,
            "details": details,
        }
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    except OSError:
        # El registro del panel no debe romper una acción operativa.
        return
