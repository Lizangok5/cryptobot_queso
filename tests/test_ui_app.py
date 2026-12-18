"""Pruebas de la fachada AppState del panel."""

from __future__ import annotations

import shutil

import pytest

from config.settings import EXAMPLE_CONFIG_PATH
from ui.app import AppState


@pytest.fixture
def app(tmp_path, monkeypatch):
    target = tmp_path / "config" / "config.json"
    target.parent.mkdir(parents=True)
    shutil.copy2(EXAMPLE_CONFIG_PATH, target)
    monkeypatch.setenv("CRYPTOBOT_CONFIG", str(target))
    events = []
    monkeypatch.setattr(
        "ui.app.append_ui_event",
        lambda event, **details: events.append((event, details)),
    )
    app = AppState(repo_root=tmp_path, analysis_interval=30, live_data=False)
    app.events = events
    yield app
    app.shutdown()


def test_config_target_honors_environment(app: AppState, tmp_path) -> None:
    assert app.config_target == tmp_path / "config" / "config.json"
    assert app.config_target.exists()


def test_status_payload_shape(app: AppState) -> None:
    payload = app.status_payload()
    assert set(payload) == {
        "app",
        "environment",
        "config",
        "bot",
        "analysis",
        "trades",
        "activity",
        "jobs",
        "secrets",
        "data",
        "backtests",
        "warnings",
    }
    assert payload["app"]["version"]
    assert payload["config"]["summary"]["dry_run"] is True
    assert payload["config"]["summary"]["avoid_weekends"] is True
    assert payload["bot"]["running"] is False
    assert payload["analysis"]["available"] is False
    assert payload["jobs"]["active"] is False
    assert isinstance(payload["warnings"], list)


def test_get_config_exposes_sections(app: AppState) -> None:
    view = app.get_config()
    assert set(view["sections"]) == {"strategy", "risk", "regime", "notifications"}
    assert view["pairs"] == ["BTC/USDT", "ETH/USDT"]
    assert view["settings_error"] is None


def test_save_config_updates_state_and_logs(app: AppState) -> None:
    view = app.get_config()
    view["sections"]["risk"]["stop_loss_pct"] = 0.02
    view["pairs"] = ["BTC/USDT"]
    result = app.save_config({"sections": view["sections"], "pairs": view["pairs"]})

    assert result["restart_required"] is False
    assert app.current_settings().pairs == ("BTC/USDT",)
    assert app.current_settings().risk.stop_loss_pct == pytest.approx(0.02)
    assert app.config_target.exists()
    assert app.events[-1][0] == "config_saved"


def test_save_config_rejects_unsafe_values(app: AppState) -> None:
    view = app.get_config()
    view["sections"]["risk"]["risk_per_trade"] = 0.05
    with pytest.raises(Exception) as excinfo:
        app.save_config({"sections": view["sections"], "pairs": view["pairs"]})
    assert "risk_per_trade" in str(excinfo.value)


def test_secret_roundtrip_writes_inside_repo_root(app: AppState, tmp_path) -> None:
    status = app.update_secrets(
        {"values": {"CRYPTOBOT_TELEGRAM_CHAT_ID": "-12345"}}
    )
    assert status["values"]["CRYPTOBOT_TELEGRAM_CHAT_ID"]["configured"] is True
    assert (tmp_path / "user_data" / "secrets.env").exists()

    cleared = app.clear_secrets()
    assert all(item["configured"] is False for item in cleared["values"].values())


def test_secret_errors_become_action_errors(app: AppState) -> None:
    from ui.app import ActionError

    with pytest.raises(ActionError):
        app.update_secrets({"values": {"CRYPTOBOT_WEBHOOK_URL": "ftp://nope"}})


def test_analysis_interval_is_clamped(app: AppState) -> None:
    assert app.set_analysis_interval(1) == 15
    assert app.set_analysis_interval(7200) == 3600
    assert app.analyzer.interval_seconds == 3600


def test_log_paths_are_known_targets(app: AppState) -> None:
    assert app.log_file_path("bot") is not None
    assert app.log_file_path("notifications") is not None
    assert app.log_file_path("unknown") is None
