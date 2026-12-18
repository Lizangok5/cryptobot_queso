"""Registro de auditoría en SQLite para decisiones y eventos del bot.

Las operaciones en sí las persiste Freqtrade en su propia base. Aquí se guarda
lo que Freqtrade no registra de forma estructurada: señales evaluadas,
rechazos de riesgo, bloqueos y errores. Nunca se guardan claves ni secretos.

Un fallo del registro de auditoría no debe tumbar los controles de riesgo: la
estrategia captura el error y continúa operando en dry-run.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class AuditLog:
    """Escritor/lector sencillo y thread-safe del log de auditoría."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._initialized = False

    def initialize(self) -> None:
        """Crea el archivo y la tabla si no existen."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    pair TEXT,
                    details TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_bot_events_ts ON bot_events(ts)"
            )
            connection.commit()
        finally:
            connection.close()
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        return connection

    def record(
        self,
        event_type: str,
        *,
        pair: str | None = None,
        **details: Any,
    ) -> None:
        """Registra un evento. Un fallo de SQLite se loguea y no se propaga."""
        if not self._initialized:
            self.initialize()
        timestamp = datetime.now(UTC).isoformat()
        payload = json.dumps(details, ensure_ascii=False, default=str, sort_keys=True)
        try:
            with self._lock:
                connection = self._connect()
                try:
                    connection.execute(
                        "INSERT INTO bot_events (ts, event_type, pair, details) "
                        "VALUES (?, ?, ?, ?)",
                        (timestamp, event_type, pair, payload),
                    )
                    connection.commit()
                finally:
                    connection.close()
        except sqlite3.Error as exc:
            logger.error("No se pudo escribir en el log de auditoría: %s", exc)

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Devuelve los últimos eventos, más recientes primero."""
        if limit <= 0:
            return []
        if not self._initialized:
            self.initialize()
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    "SELECT id, ts, event_type, pair, details "
                    "FROM bot_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            finally:
                connection.close()
        events: list[dict[str, Any]] = []
        for row in rows:
            try:
                details = json.loads(row["details"])
            except json.JSONDecodeError:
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

    def count(self) -> int:
        if not self._initialized:
            self.initialize()
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute(
                    "SELECT COUNT(*) AS total FROM bot_events"
                ).fetchone()
            finally:
                connection.close()
        return int(row["total"]) if row else 0
