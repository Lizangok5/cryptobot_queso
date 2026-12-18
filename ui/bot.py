"""Ciclo de vida del proceso de Freqtrade lanzado desde el panel.

El panel es el dueño del proceso mientras está abierto: captura su salida,
detecta el cierre y permite detenerlo de forma ordenada. Si el panel se reinicia
con el bot todavía activo, adopta el PID guardado y sigue mostrando el log.

Nunca construye una orden ni toca claves: sólo ejecuta ``freqtrade trade`` con
la configuración validada en dry-run.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import BotSettings
from ui.logbuffer import LogBuffer

IS_WINDOWS = sys.platform == "win32"
CREATE_NEW_PROCESS_GROUP = 0x00000200
STRATEGY_NAME = "TrendFollowingStrategy"

STATE_FILENAME = "dashboard_bot.json"


class BotError(RuntimeError):
    """No se puede iniciar o detener el bot con el estado actual."""


class BotProcess:
    """Arranca, vigila y detiene el proceso de trading en dry-run."""

    def __init__(self, repo_root: Path, *, log_buffer: LogBuffer | None = None) -> None:
        self.repo_root = Path(repo_root)
        self.userdir = self.repo_root / "user_data"
        self.log_dir = self.userdir / "logs"
        self.log_path = self.log_dir / "dashboard_bot.log"
        self.state_path = self.log_dir / STATE_FILENAME
        self.buffer = log_buffer or LogBuffer(maxlen=1500)

        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._pid: int | None = None
        self._started_at: str | None = None
        self._exit_code: int | None = None
        self._last_error: str | None = None
        self._adopted = False
        self._command: list[str] = []
        self._tail_thread: threading.Thread | None = None

        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._restore_state()

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------
    def is_running(self) -> bool:
        with self._lock:
            if self._proc is not None:
                return self._proc.poll() is None
            if self._adopted and self._pid is not None:
                if pid_alive(self._pid):
                    return True
                self._adopted = False
                self._clear_state()
            return False

    def status(self) -> dict[str, Any]:
        running = self.is_running()
        with self._lock:
            pid = self._proc.pid if self._proc is not None and running else self._pid
            return {
                "running": running,
                "pid": pid,
                "started_at": self._started_at,
                "uptime_seconds": self._uptime_seconds(),
                "exit_code": self._exit_code,
                "last_error": self._last_error,
                "adopted": self._adopted,
                "log_path": str(self.log_path),
                "command": list(self._command),
            }

    def logs_since(self, seq: int) -> dict[str, Any]:
        lines, cursor = self.buffer.since(seq)
        return {"lines": lines, "cursor": cursor}

    def log_tail(self, limit: int = 120) -> list[str]:
        return self.buffer.tail(limit)

    # ------------------------------------------------------------------
    # Arranque
    # ------------------------------------------------------------------
    def start(
        self,
        settings: BotSettings,
        config_path: Path,
        *,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self.is_running():
                raise BotError("El bot ya está en ejecución.")
            if importlib.util.find_spec("freqtrade") is None:
                raise BotError(
                    "Freqtrade no está instalado en este intérprete. "
                    "Repará el entorno virtual e instalá requirements-dev.txt."
                )
            config = Path(config_path)
            if not config.exists():
                raise BotError(
                    f"No existe la configuración: {config}. "
                    "Guardá la configuración desde el panel o copiá el ejemplo."
                )
            if settings.dry_run is not True:
                raise BotError("BLOQUEO: sólo se permite dry_run=true.")

            self.log_dir.mkdir(parents=True, exist_ok=True)
            command = [
                sys.executable,
                "-m",
                "freqtrade",
                "trade",
                "--config",
                str(config),
                "--strategy",
                STRATEGY_NAME,
                "--userdir",
                str(self.userdir),
                "--logfile",
                str(self.log_path),
                "--dry-run",
            ]

            child_env = os.environ.copy()
            if env:
                child_env.update(env)
            child_env["PYTHONUNBUFFERED"] = "1"
            child_env["TZ"] = "UTC"
            # Freqtrade escribe su propio logfile; el panel sólo añade sus notas.
            # Sin color para que la consola web muestre texto plano.
            child_env["NO_COLOR"] = "1"
            child_env["CRYPTOBOT_CONFIG"] = str(config)

            banner = (
                f"===== Panel: iniciando bot {datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC "
                f"====="
            )
            self._append_log_line(banner)
            self.buffer.add(banner)

            kwargs: dict[str, Any] = {}
            if IS_WINDOWS:
                kwargs["creationflags"] = CREATE_NEW_PROCESS_GROUP
            else:
                kwargs["start_new_session"] = True

            try:
                proc = subprocess.Popen(
                    command,
                    cwd=str(self.repo_root),
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    **kwargs,
                )
            except OSError as exc:
                raise BotError(f"No se pudo iniciar Freqtrade: {exc}") from exc

            self._proc = proc
            self._pid = proc.pid
            self._started_at = datetime.now(UTC).isoformat()
            self._exit_code = None
            self._last_error = None
            self._adopted = False
            self._command = command
            self._save_state()

            threading.Thread(
                target=self._reader_loop,
                args=(proc,),
                name="bot-log-reader",
                daemon=True,
            ).start()
            threading.Thread(
                target=self._waiter_loop,
                args=(proc,),
                name="bot-waiter",
                daemon=True,
            ).start()
            return self.status()

    # ------------------------------------------------------------------
    # Parada
    # ------------------------------------------------------------------
    def stop(self, *, timeout: float = 15.0) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            pid = self._pid
            adopted = self._adopted
        if not self.is_running():
            return self.status()

        note = "===== Panel: deteniendo el bot ====="
        self._append_log_line(note)
        self.buffer.add(note)

        if proc is not None:
            self._request_graceful_stop(proc)
            if self._wait(proc, timeout):
                self._finish_exit(proc.poll())
                return self.status()
            proc.terminate()
            if self._wait(proc, 5.0):
                self._finish_exit(proc.poll())
                return self.status()
            _kill_tree(proc.pid)
            self._wait(proc, 5.0)
            self._finish_exit(proc.poll())
            return self.status()

        if adopted and pid is not None:
            _kill_tree(pid)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and pid_alive(pid):
                time.sleep(0.2)
            with self._lock:
                self._adopted = False
                self._exit_code = -1
                self._clear_state()
            self.buffer.add("===== Panel: proceso adoptado detenido =====")
            return self.status()

        return self.status()

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------
    def _request_graceful_stop(self, proc: subprocess.Popen[str]) -> None:
        if IS_WINDOWS:
            ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
            if ctrl_break is not None:
                with contextlib.suppress(OSError):
                    os.kill(proc.pid, ctrl_break)
            return
        with contextlib.suppress(OSError):
            proc.send_signal(signal.SIGTERM)

    @staticmethod
    def _wait(proc: subprocess.Popen[str], timeout: float) -> bool:
        try:
            proc.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def _finish_exit(self, code: int | None) -> None:
        with self._lock:
            self._exit_code = code
            self._proc = None
            self._adopted = False
            self._clear_state()
        self._append_log_line(f"===== Panel: el bot terminó con código {code} =====")
        self.buffer.add(f"===== Panel: el bot terminó con código {code} =====")

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw_line in stream:
                line = raw_line.rstrip("\r\n")
                # El logfile lo escribe Freqtrade; duplicarlo aquí generaría
                # líneas repetidas y escrituras concurrentes.
                self.buffer.add(line)
                self._track_error(line)
        except (OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError):
                stream.close()

    def _waiter_loop(self, proc: subprocess.Popen[str]) -> None:
        code = proc.wait()
        with self._lock:
            # Si otro hilo ya cerró el proceso, no duplicar el mensaje.
            if self._proc is not proc:
                return
        self._finish_exit(code)

    def _track_error(self, line: str) -> None:
        lowered = line.lower()
        is_error = (
            " - error - " in lowered
            or " - critical - " in lowered
            or lowered.lstrip().startswith("traceback")
        )
        if is_error:
            with self._lock:
                self._last_error = line[:500]

    def _append_log_line(self, line: str) -> None:
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8", errors="replace") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    def _uptime_seconds(self) -> int:
        if not self._started_at or not self.is_running():
            return 0
        try:
            started = datetime.fromisoformat(self._started_at)
        except ValueError:
            return 0
        return max(0, int((datetime.now(UTC) - started).total_seconds()))

    # ------------------------------------------------------------------
    # Persistencia y adopción
    # ------------------------------------------------------------------
    def _save_state(self) -> None:
        payload = {
            "pid": self._pid,
            "started_at": self._started_at,
            "log_path": str(self.log_path),
            "command": self._command,
        }
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            temp = self.state_path.with_suffix(".tmp")
            temp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temp, self.state_path)
        except OSError:
            pass

    def _clear_state(self) -> None:
        with contextlib.suppress(OSError):
            self.state_path.unlink(missing_ok=True)

    def _restore_state(self) -> None:
        if not self.state_path.exists():
            return
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._clear_state()
            return
        pid = payload.get("pid")
        if not isinstance(pid, int) or not pid_alive(pid):
            self._clear_state()
            return
        self._pid = pid
        self._started_at = payload.get("started_at")
        self._command = list(payload.get("command") or [])
        self._adopted = True
        self.buffer.add(
            f"===== Panel: adoptado proceso existente PID {pid} ====="
        )
        self._tail_thread = threading.Thread(
            target=self._tail_adopted_log,
            name="bot-log-tail",
            daemon=True,
        )
        self._tail_thread.start()

    def _tail_adopted_log(self) -> None:
        """Sigue el archivo de log cuando el proceso no es hijo de este panel."""
        position = 0
        try:
            size = self.log_path.stat().st_size
        except OSError:
            size = 0
        position = max(0, size - 64_000)
        while True:
            with self._lock:
                if not self._adopted:
                    return
            try:
                with self.log_path.open(
                    "r", encoding="utf-8", errors="replace"
                ) as handle:
                    handle.seek(position)
                    chunk = handle.read()
                    position = handle.tell()
                for line in chunk.splitlines():
                    if line.strip():
                        self.buffer.add(line)
            except OSError:
                pass
            time.sleep(2.0)


def pid_alive(pid: int) -> bool:
    """Comprueba si un PID existe sin enviarle ninguna señal."""
    if pid <= 0:
        return False
    if IS_WINDOWS:
        process_query_limited_information = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(  # type: ignore[attr-defined]
            process_query_limited_information, False, pid
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(  # type: ignore[attr-defined]
                handle, ctypes.byref(exit_code)
            )
            return bool(ok) and exit_code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_tree(pid: int) -> None:
    if IS_WINDOWS:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
