"""Pruebas del editor de configuración del panel."""

from __future__ import annotations

import copy
import json
import shutil

import pytest

from config.settings import EXAMPLE_CONFIG_PATH, BotSettings, load_settings
from ui.config_editor import ConfigEditError, ConfigEditor


@pytest.fixture
def editor(tmp_path):
    target = tmp_path / "config.json"
    shutil.copy2(EXAMPLE_CONFIG_PATH, target)
    return ConfigEditor(source_path=target, write_path=target)


@pytest.fixture
def payload(editor: ConfigEditor) -> dict:
    settings = load_settings(editor.write_path)
    view = editor.view(settings)
    return {"sections": view["sections"], "pairs": view["pairs"]}


def test_view_exposes_editable_sections(editor: ConfigEditor) -> None:
    view = editor.view(load_settings(editor.write_path))
    assert set(view["sections"]) == {"strategy", "risk", "regime", "notifications"}
    assert view["pairs"] == ["BTC/USDT", "ETH/USDT"]
    assert view["derived"]["stoploss"] == pytest.approx(-0.025)
    assert view["derived"]["dry_run_wallet"] == pytest.approx(100.0)
    assert view["derived"]["max_open_trades"] == 1
    assert view["derived"]["timeframe"] == "1h"
    assert all(item["ok"] for item in view["safety"])


def test_invalid_timezone_is_rejected(editor: ConfigEditor, payload: dict) -> None:
    payload = copy.deepcopy(payload)
    payload["sections"]["regime"]["timezone"] = "No/Existe"
    with pytest.raises(ConfigEditError, match="timezone"):
        editor.save(payload, write=False)


def test_save_roundtrip_updates_derived_fields(editor: ConfigEditor, payload: dict) -> None:
    payload = copy.deepcopy(payload)
    payload["sections"]["risk"]["stop_loss_pct"] = 0.03
    payload["sections"]["risk"]["initial_capital"] = 250.0
    payload["pairs"] = ["BTC/USDT"]

    merged, settings = editor.save(payload)

    assert settings.pairs == ("BTC/USDT",)
    assert settings.risk.stop_loss_pct == pytest.approx(0.03)
    assert merged["stoploss"] == pytest.approx(-0.03)
    assert merged["dry_run_wallet"] == pytest.approx(250.0)
    assert merged["exchange"]["pair_whitelist"] == ["BTC/USDT"]
    assert merged["minimal_roi"] == {}
    assert merged["dry_run"] is True

    written = json.loads(editor.write_path.read_text(encoding="utf-8"))
    assert written["cryptobot"]["risk"]["stop_loss_pct"] == pytest.approx(0.03)
    assert editor.write_path.with_suffix(".json.bak").exists()


def test_save_preserves_unknown_sections(editor: ConfigEditor, payload: dict) -> None:
    raw = json.loads(editor.write_path.read_text(encoding="utf-8"))
    raw["custom_section"] = {"keep": True}
    editor.write_path.write_text(json.dumps(raw), encoding="utf-8")

    editor.save(copy.deepcopy(payload))
    written = json.loads(editor.write_path.read_text(encoding="utf-8"))
    assert written["custom_section"] == {"keep": True}


@pytest.mark.parametrize(
    "pairs",
    [[], ["BTC-USDT"], ["BTC/USDT", "BTC/USDT"], "BTC/USDT"],
)
def test_invalid_pairs_are_rejected(
    editor: ConfigEditor, payload: dict, pairs: object
) -> None:
    payload = copy.deepcopy(payload)
    payload["pairs"] = pairs
    with pytest.raises(ConfigEditError):
        editor.save(payload, write=False)


def test_unknown_field_is_rejected(editor: ConfigEditor, payload: dict) -> None:
    payload = copy.deepcopy(payload)
    payload["sections"]["risk"]["unexpected"] = 1
    with pytest.raises(ConfigEditError, match="Claves desconocidas"):
        editor.save(payload, write=False)


def test_out_of_range_risk_is_rejected(editor: ConfigEditor, payload: dict) -> None:
    payload = copy.deepcopy(payload)
    payload["sections"]["risk"]["risk_per_trade"] = 0.02
    with pytest.raises(ConfigEditError, match="risk_per_trade"):
        editor.save(payload, write=False)


def test_wrong_types_are_rejected(editor: ConfigEditor, payload: dict) -> None:
    payload = copy.deepcopy(payload)
    payload["sections"]["regime"]["avoid_weekends"] = "yes"
    with pytest.raises(ConfigEditError, match="booleano"):
        editor.save(payload, write=False)

    payload = copy.deepcopy(payload)
    payload["sections"]["strategy"]["ema_fast"] = 20.5
    with pytest.raises(ConfigEditError, match="entero"):
        editor.save(payload, write=False)


def test_save_without_write_keeps_file(editor: ConfigEditor, payload: dict) -> None:
    before = editor.write_path.read_bytes()
    editor.save(copy.deepcopy(payload), write=False)
    assert editor.write_path.read_bytes() == before


def test_missing_config_reports_path(tmp_path) -> None:
    editor = ConfigEditor(
        source_path=tmp_path / "missing.json",
        write_path=tmp_path / "missing.json",
    )
    with pytest.raises(ConfigEditError, match="No se encontró"):
        editor.load_raw()


def test_settings_from_save_are_safe(editor: ConfigEditor, payload: dict) -> None:
    _, settings = editor.save(payload, write=False)
    assert isinstance(settings, BotSettings)
    assert settings.dry_run is True
    assert settings.trading_mode == "spot"
