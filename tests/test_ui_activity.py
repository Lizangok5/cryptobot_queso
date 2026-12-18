"""Pruebas de la actividad y las pruebas de canales del panel."""

from __future__ import annotations

import json

import pytest

from ui import notify_test
from ui.activity import append_ui_event, recent_jsonl
from ui.secrets import TELEGRAM_CHAT_ID, TELEGRAM_TOKEN, WEBHOOK_URL, SecretsStore


def test_recent_jsonl_returns_last_valid_entries(tmp_path) -> None:
    path = tmp_path / "notifications.jsonl"
    path.write_text(
        '{"title": "uno"}\n'
        "no es json\n"
        '{"title": "dos"}\n'
        "\n"
        '{"title": "tres"}\n',
        encoding="utf-8",
    )
    items = recent_jsonl(path, limit=2)
    assert [item["title"] for item in items] == ["tres", "dos"]
    assert recent_jsonl(tmp_path / "missing.jsonl") == []
    assert recent_jsonl(path, limit=0) == []


def test_append_ui_event_writes_jsonl(tmp_path, monkeypatch) -> None:
    import ui.activity as activity

    monkeypatch.setattr(activity, "REPO_ROOT", tmp_path)
    append_ui_event("config_saved", pairs=["BTC/USDT"], dry_run=True)
    path = tmp_path / "user_data" / "logs" / "ui_events.jsonl"
    payload = json.loads(path.read_text(encoding="utf-8").strip())
    assert payload["event"] == "config_saved"
    assert payload["details"]["pairs"] == ["BTC/USDT"]


def test_channel_unknown_is_rejected(tmp_path) -> None:
    store = SecretsStore(tmp_path / "secrets.env")
    with pytest.raises(ValueError, match="Canal desconocido"):
        notify_test.test_channel("sms", store)


def test_telegram_without_secrets_reports_failure(tmp_path) -> None:
    store = SecretsStore(tmp_path / "secrets.env")
    result = notify_test.test_channel("telegram", store)
    assert result["ok"] is False
    assert "Faltan" in result["detail"]


def test_webhook_success(monkeypatch, tmp_path) -> None:
    store = SecretsStore(tmp_path / "secrets.env")
    store.update({WEBHOOK_URL: "https://hook.test/x"})

    import ui.notify_test as notify

    monkeypatch.setattr(notify, "_post_json", lambda url, payload: (204, ""))
    result = notify_test.test_channel("webhook", store)
    assert result["ok"] is True
    assert result["status"] == 204


def test_telegram_error_sanitizes_token(monkeypatch, tmp_path) -> None:
    store = SecretsStore(tmp_path / "secrets.env")
    token = "123456789:ABCDEFGHIJKLMNOPQRSTUV"
    store.update({TELEGRAM_TOKEN: token, TELEGRAM_CHAT_ID: "123"})

    import ui.notify_test as notify

    def fake_post(url: str, payload: dict) -> tuple[int, str]:
        raise RuntimeError(f"falló {url}")

    monkeypatch.setattr(notify, "_post_json", fake_post)
    result = notify_test.test_channel("telegram", store)
    assert result["ok"] is False
    assert token not in result["detail"]
    assert "***" in result["detail"]
