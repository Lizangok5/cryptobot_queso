"""Tareas auxiliares ejecutadas bajo demanda desde el panel.

Descarga de datos, backtesting, asesor y preflight corren como procesos
separados para no bloquear el servidor de la interfaz. Sólo hay una tarea
activa a la vez para no competir por los archivos de datos.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ui.bot import CREATE_NEW_PROCESS_GROUP, IS_WINDOWS, _kill_tree
from ui.logbuffer import LogBuffer

_TIMERANGE_RE = re.compile(r"^\d{8}-\d{8}$")
DEFAULT_TIMERANGE = "20230901-20261101"

JOB_KINDS: dict[str, dict[str, Any]] = {
    "download": {
        "label": "Descargar datos OHLCV",
        "script": "scripts/download_data.py",
        "needs_timerange": True,
        "description": "Descarga 1h y 4h de los pares configurados con Freqtrade.",
    },
    "backtest": {
        "label": "Ejecutar backtest",
        "script": "scripts/backtest.py",
        "needs_timerange": True,
        "description": "Backtest con comisiones y reporte propio al terminar.",
    },
    "advisor": {
        "label": "Asesor de mercado",
        "script": "scripts/advisor.py",
        "needs_timerange": False,
        "description": "Recomendación puntual con los datos locales descargados.",
    },
    "preflight": {
        "label": "Verificación del entorno",
        "script": "scripts/preflight.py",
        "needs_timerange": False,
        "description": "Comprueba Python, Freqtrade, TA-Lib, configuración y datos.",
    },
}


class JobError(RuntimeError):
    """No se puede lanzar o detener la tarea."""


class JobManager:
    """Ejecutor secuencial de tareas con salida en streaming."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = Path(repo_root)
        self.buffer = LogBuffer(maxlen=2000)
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._kind: str | None = None
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._exit_code: int | None = None
        self._timerange: str | None = None
        self._command: list[str] = []

    def is_active(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def status(self) -> dict[str, Any]:
        with self._lock:
            active = self._proc is not None and self._proc.poll() is None
            kind = self._kind
            return {
                "active": active,
                "kind": kind,
                "label": JOB_KINDS[kind]["label"] if kind else None,
                "started_at": self._started_at,
                "finished_at": self._finished_at,
                "exit_code": self._exit_code,
                "timerange": self._timerange,
                "command": list(self._command),
                "kinds": {
                    key: {
                        "label": value["label"],
                        "needs_timerange": value["needs_timerange"],
                        "description": value["description"],
                    }
                    for key, value in JOB_KINDS.items()
                },
                "default_timerange": DEFAULT_TIMERANGE,
            }

    def logs_since(self, seq: int) -> dict[str, Any]:
        lines, cursor = self.buffer.since(seq)
        return {"lines": lines, "cursor": cursor}

    def start(
        self,
        kind: str,
        *,
        timerange: str | None = None,
        secret_env: dict[str, str] | None = None,
        config_path: Path | None = None,
    ) -> dict[str, Any]:
        if kind not in JOB_KINDS:
            raise JobError(f"Tarea desconocida: {kind}")
        if self.is_active():
            raise JobError("Ya hay una tarea en ejecución.")

        spec = JOB_KINDS[kind]
        args: list[str] = []
        if spec["needs_timerange"]:
            value = str(timerange or DEFAULT_TIMERANGE).strip()
            if not _TIMERANGE_RE.match(value):
                raise JobError("El rango debe tener el formato YYYYMMDD-YYYYMMDD.")
            start, end = value.split("-")
            if start >= end:
                raise JobError("El rango debe terminar después de empezar.")
            args = ["--timerange", value]
            self._timerange = value
        else:
            self._timerange = None

        command = [sys.executable, str(self.repo_root / spec["script"]), *args]
        if config_path is not None and kind in {"download", "backtest"}:
            command.extend(["--config", str(config_path)])

        env = os.environ.copy()
        if secret_env:
            env.update(secret_env)
        env["PYTHONUNBUFFERED"] = "1"
        env["TZ"] = "UTC"
        if config_path is not None:
            env["CRYPTOBOT_CONFIG"] = str(config_path)

        kwargs: dict[str, Any] = {}
        if IS_WINDOWS:
            kwargs["creationflags"] = CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        self.buffer.clear()
        self.buffer.add(f"===== {spec['label']} =====")
        with self._lock:
            try:
                proc = subprocess.Popen(
                    command,
                    cwd=str(self.repo_root),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    **kwargs,
                )
            except OSError as exc:
                raise JobError(f"No se pudo iniciar la tarea: {exc}") from exc
            self._proc = proc
            self._kind = kind
            self._started_at = datetime.now(UTC).isoformat()
            self._finished_at = None
            self._exit_code = None
            self._command = list(command)

        threading.Thread(
            target=self._reader_loop,
            args=(proc,),
            name=f"job-{kind}-reader",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._waiter_loop,
            args=(proc,),
            name=f"job-{kind}-waiter",
            daemon=True,
        ).start()
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return self.status()
        self.buffer.add("===== Panel: cancelando tarea =====")
        _kill_tree(proc.pid)
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
        return self.status()

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw_line in stream:
                self.buffer.add(raw_line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError):
                stream.close()

    def _waiter_loop(self, proc: subprocess.Popen[str]) -> None:
        code = proc.wait()
        with self._lock:
            if self._proc is not proc:
                return
            self._exit_code = code
            self._finished_at = datetime.now(UTC).isoformat()
        self.buffer.add(f"===== Tarea finalizada con código {code} =====")
