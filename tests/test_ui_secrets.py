"""Pruebas del almacén local de secretos del panel."""

from __future__ import annotations

import pytest

from ui import secrets as secrets_module
from ui.secrets import (
    SECRET_KEYS,
    TELEGRAM_CHAT_ID,
    TELEGRAM_TOKEN,
    WEBHOOK_URL,
    SecretsError,
    SecretsStore,
)

TOKEN = "123456789:ABCDEFGHIJKLMNOPQRSTUV"


@pytest.fixture
def store(tmp_path, monkeypatch) -> SecretsStore:
    for key in SECRET_KEYS:
        monkeypatch.delenv(key, raising=False)
    return SecretsStore(tmp_path / "secrets.env")


def test_empty_store_reports_nothing_configured(store: SecretsStore) -> None:
    status = store.status()
    assert set(status) == set(SECRET_KEYS)
    assert all(item["configured"] is False for item in status.values())
    assert all(item["source"] == "none" for item in status.values())


def test_update_writes_file_and_masks_values(store: SecretsStore) -> None:
    status = store.update(
        {TELEGRAM_TOKEN: TOKEN, TELEGRAM_CHAT_ID: "-100200300", WEBHOOK_URL: "https://x.test/hook"}
    )
    assert status[TELEGRAM_TOKEN]["configured"] is True
    assert status[TELEGRAM_TOKEN]["source"] == "file"
    hint = status[TELEGRAM_TOKEN]["hint"]
    assert TOKEN not in hint
    assert "…" in hint
    assert store.values()[TELEGRAM_CHAT_ID] == "-100200300"

    raw = store.path.read_text(encoding="utf-8")
    assert TOKEN in raw
    assert raw.startswith("#")


def test_empty_value_removes_secret(store: SecretsStore) -> None:
    store.update({WEBHOOK_URL: "https://x.test/hook"})
    status = store.update({WEBHOOK_URL: ""})
    assert status[WEBHOOK_URL]["configured"] is False
    assert WEBHOOK_URL not in store.values()


def test_unknown_key_is_rejected(store: SecretsStore) -> None:
    with pytest.raises(SecretsError, match="Variable desconocida"):
        store.update({"NOT_ALLOWED": "value"})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (TELEGRAM_TOKEN, "not-a-token"),
        (TELEGRAM_TOKEN, "12345:short"),
        (TELEGRAM_CHAT_ID, "abc"),
        (WEBHOOK_URL, "ftp://x.test/hook"),
        (WEBHOOK_URL, "https://x.test/with space"),
        (WEBHOOK_URL, "https://x.test/\nheader"),
        (WEBHOOK_URL, "https://" + "a" * 600),
    ],
)
def test_invalid_values_are_rejected(store: SecretsStore, key: str, value: str) -> None:
    with pytest.raises(SecretsError):
        store.update({key: value})


def test_environment_is_overridden_by_file(store: SecretsStore, monkeypatch) -> None:
    monkeypatch.setenv(TELEGRAM_CHAT_ID, "111")
    store.update({TELEGRAM_CHAT_ID: "222"})
    assert store.values()[TELEGRAM_CHAT_ID] == "222"
    assert store.status()[TELEGRAM_CHAT_ID]["source"] == "file"


def test_environment_only_secret(store: SecretsStore, monkeypatch) -> None:
    monkeypatch.setenv(WEBHOOK_URL, "https://env.test/hook")
    status = store.status()
    assert status[WEBHOOK_URL]["configured"] is True
    assert status[WEBHOOK_URL]["source"] == "environment"


def test_quoted_values_roundtrip(store: SecretsStore) -> None:
    # La validación no admite espacios en la URL, así que se prueba el
    # mecanismo de citado directamente.
    quoted = secrets_module._quote("valor con espacios")
    assert quoted.startswith('"') and quoted.endswith('"')
    assert secrets_module._unquote(quoted) == "valor con espacios"


def test_clear_removes_all_values(store: SecretsStore) -> None:
    store.update({TELEGRAM_TOKEN: TOKEN})
    status = store.clear()
    assert all(item["configured"] is False for item in status.values())
    assert store.values() == {}
