"""Pruebas del guardián de seguridad y de la configuración tipada."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from config.settings import (
    EXAMPLE_CONFIG_PATH,
    BotSettings,
    ConfigurationError,
    UnsafeConfigurationError,
    assert_safe_to_run,
    load_config_file,
    load_settings,
    safety_report,
)


@pytest.fixture
def example_config() -> dict:
    with EXAMPLE_CONFIG_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def test_example_config_is_safe() -> None:
    settings = load_settings(EXAMPLE_CONFIG_PATH)
    assert settings.dry_run is True
    assert settings.trading_mode == "spot"
    assert settings.pairs == ("BTC/USDT", "ETH/USDT")
    assert settings.risk.initial_capital == 100.0
    assert settings.stop_loss_ratio == pytest.approx(-0.025)
    assert_safe_to_run(settings)
    assert all(passed for _, passed, _ in safety_report(settings))


def test_live_mode_is_rejected(example_config: dict) -> None:
    example_config["dry_run"] = False
    with pytest.raises(UnsafeConfigurationError):
        BotSettings.from_config(example_config)


def test_private_keys_are_rejected(example_config: dict) -> None:
    example_config["exchange"]["api_key"] = "abc"
    with pytest.raises(UnsafeConfigurationError, match="claves privadas"):
        BotSettings.from_config(example_config)


def test_margin_mode_is_rejected(example_config: dict) -> None:
    example_config["margin_mode"] = "isolated"
    with pytest.raises(UnsafeConfigurationError):
        BotSettings.from_config(example_config)


def test_risk_per_trade_outside_range_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["risk"]["risk_per_trade"] = 0.02
    with pytest.raises(ConfigurationError, match="risk_per_trade"):
        BotSettings.from_config(example_config)


def test_daily_loss_above_limit_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["risk"]["max_daily_loss_pct"] = 0.03
    with pytest.raises(ConfigurationError, match="max_daily_loss_pct"):
        BotSettings.from_config(example_config)


def test_stoploss_must_match_risk_settings(example_config: dict) -> None:
    example_config["stoploss"] = -0.05
    with pytest.raises(ConfigurationError, match="stoploss"):
        BotSettings.from_config(example_config)


def test_wallet_must_match_initial_capital(example_config: dict) -> None:
    example_config["dry_run_wallet"] = 500
    with pytest.raises(ConfigurationError, match="dry_run_wallet"):
        BotSettings.from_config(example_config)


def test_unknown_strategy_key_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["strategy"]["parametro_inventado"] = 1
    with pytest.raises(ConfigurationError, match="desconocidas"):
        BotSettings.from_config(example_config)


def test_exit_candles_must_be_positive(example_config: dict) -> None:
    example_config["cryptobot"]["strategy"]["exit_below_ema50_candles"] = 0
    with pytest.raises(ConfigurationError, match="exit_below_ema50_candles"):
        BotSettings.from_config(example_config)


def test_four_hour_price_filter_must_be_boolean(example_config: dict) -> None:
    example_config["cryptobot"]["strategy"]["require_price_above_ema50_4h"] = "sí"
    with pytest.raises(ConfigurationError, match="require_price_above_ema50_4h"):
        BotSettings.from_config(example_config)


def test_max_adx_must_be_greater_than_min_adx(example_config: dict) -> None:
    example_config["cryptobot"]["regime"]["min_adx"] = 25.0
    example_config["cryptobot"]["regime"]["max_adx"] = 20.0
    with pytest.raises(ConfigurationError, match="max_adx"):
        BotSettings.from_config(example_config)


def test_example_config_keeps_utc_session_default() -> None:
    settings = load_settings(EXAMPLE_CONFIG_PATH)
    assert settings.regime.timezone == "UTC"


@pytest.mark.parametrize(
    "timezone",
    ["UTC", "local", "America/Argentina/Buenos_Aires", "Europe/Madrid"],
)
def test_config_accepts_timezone_names(example_config: dict, timezone: str) -> None:
    example_config["cryptobot"]["regime"]["timezone"] = timezone
    settings = BotSettings.from_config(example_config)
    assert settings.regime.timezone == timezone


def test_invalid_timezone_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["regime"]["timezone"] = "Marte/Olympus"
    with pytest.raises(ConfigurationError, match="timezone"):
        BotSettings.from_config(example_config)


def test_non_text_timezone_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["regime"]["timezone"] = 3
    with pytest.raises(ConfigurationError, match="timezone"):
        BotSettings.from_config(example_config)


def test_max_adx_outside_range_is_rejected(example_config: dict) -> None:
    example_config["cryptobot"]["regime"]["max_adx"] = 120.0
    with pytest.raises(ConfigurationError, match="max_adx"):
        BotSettings.from_config(example_config)


def test_max_open_trades_must_be_one(example_config: dict) -> None:
    example_config["max_open_trades"] = 2
    with pytest.raises(ConfigurationError, match="max_open_trades"):
        BotSettings.from_config(example_config)


def test_config_is_not_mutated(example_config: dict) -> None:
    original = copy.deepcopy(example_config)
    BotSettings.from_config(example_config)
    assert example_config == original


def test_missing_explicit_config_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config_file(tmp_path / "nope.json")


def test_invalid_json_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="JSON inválido"):
        load_config_file(path)
