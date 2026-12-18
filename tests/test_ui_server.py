"""Pruebas de integración del servidor HTTP local del panel."""

from __future__ import annotations

import json
import shutil
import socket
import threading
import urllib.error
import urllib.request

import pytest

from config.settings import EXAMPLE_CONFIG_PATH
from ui.app import AppState
from ui.server import create_server


@pytest.fixture
def running_server(tmp_path, monkeypatch):
    target = tmp_path / "config" / "config.json"
    target.parent.mkdir(parents=True)
    shutil.copy2(EXAMPLE_CONFIG_PATH, target)
    monkeypatch.setenv("CRYPTOBOT_CONFIG", str(target))
    monkeypatch.setattr("ui.app.append_ui_event", lambda event, **details: None)

    app = AppState(repo_root=tmp_path, analysis_interval=30, live_data=False)
    server = create_server(app, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        app.shutdown()


def _get(url: str, timeout: float = 5.0) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def _post(url: str, body: dict, *, action: bool = True, origin: str | None = None):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if action:
        headers["X-CryptoBot-UI"] = "1"
    if origin:
        headers["Origin"] = origin
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    return urllib.request.urlopen(request, timeout=5)


def test_health_and_index(running_server) -> None:
    base, server = running_server
    status, body = _get(f"{base}/api/health")
    assert status == 200
    assert json.loads(body)["ok"] is True
    assert server.server_address[0] == "127.0.0.1"

    status, body = _get(f"{base}/")
    assert status == 200
    text = body.decode("utf-8")
    assert "CryptoBot" in text
    assert "/static/app.js" in text


def test_status_and_config(running_server) -> None:
    base, _ = running_server
    _, body = _get(f"{base}/api/status")
    payload = json.loads(body)
    assert payload["config"]["summary"]["dry_run"] is True
    assert payload["config"]["summary"]["avoid_weekends"] is True

    _, body = _get(f"{base}/api/config")
    view = json.loads(body)
    assert "sections" in view and "derived" in view


def test_static_path_traversal_is_blocked(running_server) -> None:
    base, _ = running_server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _get(f"{base}/static/%2e%2e/app.py")
    assert excinfo.value.code == 404


def test_post_requires_panel_header(running_server) -> None:
    base, _ = running_server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(f"{base}/api/analysis/refresh", {}, action=False)
    assert excinfo.value.code == 403


def test_post_rejects_foreign_origin(running_server) -> None:
    base, _ = running_server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(
            f"{base}/api/analysis/refresh",
            {},
            origin="http://evil.example",
        )
    assert excinfo.value.code == 403


def test_post_interval_and_unknown_route(running_server) -> None:
    base, _ = running_server
    with _post(f"{base}/api/analysis/interval", {"seconds": 45}) as response:
        assert response.status == 200
        payload = json.loads(response.read())
    assert payload["seconds"] == 45

    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(f"{base}/api/nope", {})
    assert excinfo.value.code == 404


def test_log_download_missing_file_is_404(running_server) -> None:
    base, _ = running_server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _get(f"{base}/api/logs/download?target=bot")
    assert excinfo.value.code == 404


def test_config_save_over_http(running_server) -> None:
    base, _ = running_server
    _, body = _get(f"{base}/api/config")
    view = json.loads(body)
    view["pairs"] = ["BTC/USDT"]
    with _post(
        f"{base}/api/config",
        {"sections": view["sections"], "pairs": view["pairs"]},
    ) as response:
        assert response.status == 200
        result = json.loads(response.read())
    assert result["config"]["pairs"] == ["BTC/USDT"]


def test_sse_stream_sends_payload(running_server) -> None:
    base, server = running_server
    port = server.server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        request = (
            "GET /api/stream?bot_seq=-1&job_seq=-1 HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Accept: text/event-stream\r\n\r\n"
        )
        connection.sendall(request.encode("ascii"))
        connection.settimeout(5)
        received = b""
        while b"\n\n" not in received or b"data: " not in received:
            chunk = connection.recv(65536)
            if not chunk:
                break
            received += chunk
    assert b"200 OK" in received
    assert b"data: " in received
    assert b"\"status\"" in received
