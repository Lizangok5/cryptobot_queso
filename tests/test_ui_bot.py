"""Pruebas del proceso del bot gestionado por el panel."""

from __future__ import annotations

import os

from ui.bot import BotProcess, pid_alive


def _bot(tmp_path) -> BotProcess:
    return BotProcess(tmp_path)


def test_track_error_ignores_noise(tmp_path) -> None:
    bot = _bot(tmp_path)
    bot._track_error("2026-01-01 - freqtrade - INFO - no error here")
    assert bot.status()["last_error"] is None
    bot._track_error("WARNING - RequestTimeout: Connection timeout")
    assert bot.status()["last_error"] is None


def test_track_error_records_error_lines(tmp_path) -> None:
    bot = _bot(tmp_path)
    bot._track_error("2026-01-01 - freqtrade.exchange - ERROR - boom")
    assert "boom" in bot.status()["last_error"]

    bot._track_error("    Traceback (most recent call last):")
    assert "Traceback" in bot.status()["last_error"]


def test_status_starts_stopped(tmp_path) -> None:
    status = _bot(tmp_path).status()
    assert status["running"] is False
    assert status["pid"] is None
    assert status["adopted"] is False
    assert status["exit_code"] is None


def test_pid_alive() -> None:
    assert pid_alive(os.getpid()) is True
    assert pid_alive(0) is False
    assert pid_alive(-5) is False
    assert pid_alive(999_999_999) is False
