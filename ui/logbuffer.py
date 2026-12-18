"""Búfer circular de líneas de log con secuencias para streaming.

El panel usa un único hilo lector por proceso hijo y este búfer compartido para
que la interfaz pueda pedir sólo las líneas nuevas desde la última secuencia.
"""

from __future__ import annotations

import threading
from collections import deque


class LogBuffer:
    """Líneas numeradas, acotadas y seguras entre hilos."""

    def __init__(self, maxlen: int = 1200) -> None:
        self._lines: deque[tuple[int, str]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._seq = 0

    def add(self, line: str, *, prefix: str = "") -> int:
        text = line.rstrip("\r\n")
        if prefix:
            text = f"{prefix}{text}"
        with self._lock:
            self._seq += 1
            seq = self._seq
            self._lines.append((seq, text))
        return seq

    def since(self, seq: int) -> tuple[list[dict[str, int | str]], int]:
        with self._lock:
            lines = [
                {"seq": item_seq, "text": text}
                for item_seq, text in self._lines
                if item_seq > seq
            ]
            return lines, self._seq

    def tail(self, limit: int = 120) -> list[str]:
        with self._lock:
            return [text for _, text in list(self._lines)[-limit:]]

    def tail_entries(self, limit: int = 150) -> tuple[list[dict[str, int | str]], int]:
        with self._lock:
            entries = [
                {"seq": seq, "text": text}
                for seq, text in list(self._lines)[-limit:]
            ]
            return entries, self._seq

    @property
    def next_seq(self) -> int:
        with self._lock:
            return self._seq

    def clear(self) -> None:
        """Vacía las líneas pero conserva la secuencia para los clientes SSE."""
        with self._lock:
            self._lines.clear()
