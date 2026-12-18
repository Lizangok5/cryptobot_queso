"""Servidor HTTP local del panel de CryptoBot.

Sólo biblioteca estándar. Escucha en 127.0.0.1 por defecto, sirve una única
página y expone una API JSON más un canal SSE para el estado en vivo.

Protecciones básicas:
- comprobación de ``Origin``/``Host`` y cabecera ``X-CryptoBot-UI`` en acciones;
- límite de tamaño del cuerpo;
- sin listado de directorios ni rutas fuera de ``ui/static``;
- cabeceras CSP y ``no-store`` en respuestas de API.
"""

from __future__ import annotations

import json
import mimetypes
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from ui.app import ActionError, AppState

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 1_000_000
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}
MIME_OVERRIDES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class CryptoBotHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], app: AppState) -> None:
        self.app = app
        super().__init__(address, RequestHandler)

    def handle_error(self, request: object, client_address: object) -> None:
        """Silencia cortes de clientes (SSE, recargas) sin ocultar fallos reales."""
        error = sys.exc_info()[1]
        if isinstance(
            error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)
        ):
            return
        super().handle_error(request, client_address)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "CryptoBotUI/0.2"
    protocol_version = "HTTP/1.1"

    @property
    def app(self) -> AppState:
        return self.server.app  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # Entrada
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            if path == "/":
                self._serve_static("index.html")
            elif path.startswith("/static/"):
                self._serve_static(unquote(path[len("/static/") :]))
            elif path == "/favicon.ico":
                self.send_response(204)
                self._security_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif path == "/api/health":
                self._send_json({"ok": True, "version": self.server_version})
            elif path == "/api/status":
                self._send_json(self.app.status_payload())
            elif path == "/api/config":
                self._send_json(self.app.get_config())
            elif path == "/api/logs":
                self._send_json(self.app.logs_payload())
            elif path == "/api/logs/download":
                self._download_log(query)
            elif path == "/api/stream":
                self._stream(query)
            else:
                raise HttpError(404, "Ruta no encontrada.")
        except HttpError as exc:
            self._send_error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001 - se informa sin filtrar trazas
            traceback.print_exc(file=sys.stderr)
            self._send_error(500, f"Error interno del panel: {exc}")

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._check_action_origin()
            body = self._read_json_body()
            path = urlsplit(self.path).path
            result = self._dispatch_post(path, body)
            self._send_json(result if isinstance(result, dict) else {"ok": True})
        except HttpError as exc:
            self._send_error(exc.status, exc.message)
        except ActionError as exc:
            self._send_error(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            self._send_error(500, f"Error interno del panel: {exc}")

    def _dispatch_post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "/api/bot/start":
            return self.app.start_bot()
        if path == "/api/bot/stop":
            return self.app.stop_bot()
        if path == "/api/config":
            return self.app.save_config(body)
        if path == "/api/secrets":
            return self.app.update_secrets(body)
        if path == "/api/secrets/clear":
            return self.app.clear_secrets()
        if path == "/api/secrets/test":
            channel = body.get("channel")
            if not isinstance(channel, str):
                raise HttpError(400, "Falta 'channel'.")
            return self.app.test_channel(channel)
        if path == "/api/analysis/interval":
            seconds = self.app.set_analysis_interval(body.get("seconds"))
            return {"ok": True, "seconds": seconds}
        if path == "/api/analysis/refresh":
            self.app.analyzer.refresh_now()
            return {"ok": True}
        if path == "/api/jobs/start":
            kind = body.get("kind")
            if not isinstance(kind, str):
                raise HttpError(400, "Falta 'kind'.")
            timerange = body.get("timerange")
            if timerange is not None and not isinstance(timerange, str):
                raise HttpError(400, "'timerange' debe ser texto.")
            return self.app.start_job(kind, timerange)
        if path == "/api/jobs/stop":
            return self.app.stop_job()
        raise HttpError(404, "Acción no encontrada.")

    # ------------------------------------------------------------------
    # Respuestas
    # ------------------------------------------------------------------
    def _send_json(self, payload: Any, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_error(self, status: int, message: str) -> None:
        try:
            self._send_json({"error": message}, status=status)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _security_headers(self) -> None:
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)

    def _serve_static(self, relative: str | None) -> None:
        if not relative:
            relative = "index.html"
        candidate = (STATIC_DIR / relative).resolve()
        try:
            candidate.relative_to(STATIC_DIR.resolve())
        except ValueError as exc:
            raise HttpError(404, "Archivo no encontrado.") from exc
        if not candidate.is_file():
            raise HttpError(404, "Archivo no encontrado.")

        data = candidate.read_bytes()
        content_type = MIME_OVERRIDES.get(
            candidate.suffix.lower(),
            mimetypes.guess_type(candidate.name)[0] or "application/octet-stream",
        )
        self.send_response(200)
        self._security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _download_log(self, query: dict[str, list[str]]) -> None:
        target = (query.get("target") or [""])[0]
        path = self.app.log_file_path(target)
        if path is None or not path.exists() or not path.is_file():
            raise HttpError(404, "No hay log para ese destino.")
        data = path.read_bytes()
        self.send_response(200)
        self._security_headers()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------
    # SSE
    # ------------------------------------------------------------------
    def _stream(self, query: dict[str, list[str]]) -> None:
        app: AppState = self.server.app
        bot_seq = _int_param(query, "bot_seq", -1)
        job_seq = _int_param(query, "job_seq", -1)

        if bot_seq < 0:
            bot_logs, bot_seq = app.bot.buffer.tail_entries(150)
        else:
            bot_logs = None
        if job_seq < 0:
            job_logs, job_seq = app.jobs.buffer.tail_entries(150)
        else:
            job_logs = None

        self.send_response(200)
        self._security_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            while True:
                payload = app.sse_payload(bot_seq, job_seq)
                if bot_logs is not None:
                    payload["bot_logs"] = bot_logs + payload["bot_logs"]
                    bot_logs = None
                if job_logs is not None:
                    payload["job_logs"] = job_logs + payload["job_logs"]
                    job_logs = None
                bot_seq = payload["bot_cursor"]
                job_seq = payload["job_cursor"]
                chunk = f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
                time.sleep(2.0)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _read_json_body(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return {}
        try:
            length = int(length_header)
        except ValueError as exc:
            raise HttpError(400, "Content-Length inválido.") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise HttpError(413, "El cuerpo de la solicitud es demasiado grande.")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HttpError(400, "El cuerpo debe ser JSON válido.") from exc
        if not isinstance(payload, dict):
            raise HttpError(400, "El cuerpo debe ser un objeto JSON.")
        return payload

    def _check_action_origin(self) -> None:
        if self.headers.get("X-CryptoBot-UI") != "1":
            raise HttpError(
                403,
                "Falta la cabecera del panel. Abrí la interfaz desde su URL local.",
            )
        origin = self.headers.get("Origin")
        if not origin:
            return
        host = self.headers.get("Host", "")
        allowed = {f"http://{host}", f"https://{host}"}
        if origin not in allowed:
            raise HttpError(403, "Origen no permitido.")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _int_param(
    query: dict[str, list[str]],
    key: str,
    default: int,
) -> int:
    try:
        return int((query.get(key) or [default])[0])
    except (TypeError, ValueError):
        return default


def create_server(app: AppState, host: str, port: int) -> CryptoBotHTTPServer:
    return CryptoBotHTTPServer((host, port), app)


def serve(
    app: AppState,
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    open_browser: bool = True,
) -> None:
    server = create_server(app, host, port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(f"CryptoBot · panel de control en {url}", flush=True)
    print("Detener el panel: Ctrl+C. El bot, si está activo, sigue ejecutándose.", flush=True)
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
