"""Pruebas de la zona horaria configurable para la ventana de sesión."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from core.market_analysis import (
    MarketAnalysisError,
    MarketConditionParams,
    add_market_conditions,
)
from core.market_regime import (
    in_session,
    next_session_start,
    session_decision,
)
from core.timezones import (
    LOCAL_TIMEZONE,
    describe_timezone,
    normalize_timezone_name,
    resolve_timezone,
)


def test_timezone_names_are_normalized() -> None:
    assert normalize_timezone_name("utc") == "UTC"
    assert normalize_timezone_name("Etc/UTC") == "UTC"
    assert normalize_timezone_name(" LOCAL ") == LOCAL_TIMEZONE
    assert (
        normalize_timezone_name(" America/Argentina/Buenos_Aires ")
        == "America/Argentina/Buenos_Aires"
    )
    with pytest.raises(ValueError):
        normalize_timezone_name("")
    with pytest.raises(ValueError):
        normalize_timezone_name("../UTC")
    with pytest.raises(ValueError, match="desconocida"):
        normalize_timezone_name("Marte/Olympus")
    with pytest.raises(ValueError, match="texto"):
        normalize_timezone_name(3)


def test_resolve_timezone_handles_utc_iana_and_local() -> None:
    assert resolve_timezone("UTC") is UTC
    buenos_aires = resolve_timezone("America/Argentina/Buenos_Aires")
    may = datetime(2026, 5, 6, 14, 30, tzinfo=UTC)
    assert may.astimezone(buenos_aires).hour == 11
    assert may.astimezone(buenos_aires).utcoffset() == timedelta(hours=-3)

    madrid = resolve_timezone("Europe/Madrid")
    winter = datetime(2026, 1, 7, 12, 0, tzinfo=UTC)
    summer = datetime(2026, 7, 7, 12, 0, tzinfo=UTC)
    assert winter.astimezone(madrid).hour == 13
    assert summer.astimezone(madrid).hour == 14
    assert describe_timezone("UTC") == "UTC"
    assert "America/Argentina/Buenos_Aires" in describe_timezone(
        "America/Argentina/Buenos_Aires"
    )

    local = resolve_timezone("local")
    assert datetime.now(local).utcoffset() == datetime.now().astimezone().utcoffset()


def test_session_window_is_interpreted_in_configured_timezone() -> None:
    # 18:30 UTC = 20:30 en Madrid (verano): cerrada en una ventana 12-20 local.
    closed = session_decision(
        datetime(2026, 5, 6, 18, 30, tzinfo=UTC),
        start_hour=12,
        end_hour=20,
        timezone="Europe/Madrid",
    )
    assert closed.tradeable is False
    assert closed.reason == "outside_session"
    assert closed.hour_utc == 18
    assert closed.hour_local == 20
    assert closed.timezone == "Europe/Madrid"
    assert closed.timezone_offset == "+02:00"
    assert closed.next_open == datetime(2026, 5, 7, 10, 0, tzinfo=UTC)

    # 10:30 UTC = 12:30 en Madrid: abierta.
    opened = session_decision(
        datetime(2026, 5, 6, 10, 30, tzinfo=UTC),
        start_hour=12,
        end_hour=20,
        timezone="Europe/Madrid",
    )
    assert opened.tradeable is True
    assert opened.reason == "ok"
    assert opened.hour_local == 12
    assert opened.hour_utc == 10
    assert opened.activity_score == pytest.approx(
        session_decision(
            datetime(2026, 5, 6, 10, 30, tzinfo=UTC),
            start_hour=12,
            end_hour=20,
            timezone="UTC",
        ).activity_score
    )

    # En invierno Madrid es UTC+1: 11:30 UTC = 12:30 local.
    winter = session_decision(
        datetime(2026, 1, 7, 11, 30, tzinfo=UTC),
        start_hour=12,
        end_hour=20,
        timezone="Europe/Madrid",
    )
    assert winter.tradeable is True
    assert winter.timezone_offset == "+01:00"


def test_session_can_use_local_timezone() -> None:
    now = datetime(2026, 5, 6, 14, 30, tzinfo=UTC)
    local = resolve_timezone("local")
    local_now = now.astimezone(local)
    decision = session_decision(
        now,
        start_hour=0,
        end_hour=24,
        avoid_weekends=False,
        timezone="local",
    )
    assert decision.tradeable is True
    assert decision.hour_local == local_now.hour
    assert decision.timezone == "local"
    assert decision.timezone_label.startswith("local (UTC")


def test_in_session_and_next_open_use_configured_timezone() -> None:
    moment = datetime(2026, 5, 6, 14, 30, tzinfo=UTC)
    assert in_session(
        moment,
        start_hour=12,
        end_hour=20,
        timezone="America/Argentina/Buenos_Aires",
    ) is False
    assert in_session(
        moment,
        start_hour=9,
        end_hour=17,
        timezone="America/Argentina/Buenos_Aires",
    ) is True
    assert in_session(moment, start_hour=12, end_hour=20, timezone="UTC") is True

    # Viernes 23:00 en Buenos Aires (sábado 02:00 UTC): el fin de semana se
    # evalúa en la zona local, así que la próxima apertura es el lunes 09:00.
    friday_night_local = datetime(2026, 5, 9, 2, 0, tzinfo=UTC)
    decision = session_decision(
        friday_night_local,
        start_hour=9,
        end_hour=17,
        avoid_weekends=True,
        timezone="America/Argentina/Buenos_Aires",
    )
    assert decision.reason == "outside_session"
    assert decision.weekday == 4
    assert decision.weekday_name == "viernes"
    assert decision.next_open == datetime(2026, 5, 11, 12, 0, tzinfo=UTC)

    # Sábado 02:00 local: bloqueado por fin de semana.
    saturday_local = datetime(2026, 5, 9, 5, 0, tzinfo=UTC)
    weekend = session_decision(
        saturday_local,
        start_hour=9,
        end_hour=17,
        avoid_weekends=True,
        timezone="America/Argentina/Buenos_Aires",
    )
    assert weekend.reason == "weekend"
    assert weekend.next_open == datetime(2026, 5, 11, 12, 0, tzinfo=UTC)

    assert next_session_start(
        datetime(2026, 5, 6, 10, 0, tzinfo=UTC),
        start_hour=12,
        end_hour=20,
        timezone="Europe/Madrid",
    ) == datetime(2026, 5, 6, 10, 0, tzinfo=UTC)


def test_market_conditions_apply_session_in_timezone(
    condition_frame: pd.DataFrame,
) -> None:
    frame = condition_frame.copy()
    frame["date"] = pd.date_range(
        "2026-05-06 10:00", periods=len(frame), freq="h", tz="UTC"
    )
    params = MarketConditionParams(
        session_filter_enabled=True,
        session_start_hour_utc=12,
        session_end_hour_utc=20,
        avoid_weekends=True,
        timezone="America/Argentina/Buenos_Aires",
    )
    result = add_market_conditions(frame, params)
    # 10:00 UTC = 07:00 local (fuera); 15:00 UTC = 12:00 local (dentro).
    assert bool(result.loc[0, "session_ok"]) is False
    assert bool(result.loc[4, "session_ok"]) is False
    assert bool(result.loc[5, "session_ok"]) is True
    assert bool(result.loc[7, "session_ok"]) is True
    assert bool(result.loc[4, "entry_long"]) is False


def test_market_conditions_reject_unknown_timezone(
    condition_frame: pd.DataFrame,
) -> None:
    with pytest.raises(MarketAnalysisError, match="timezone"):
        add_market_conditions(
            condition_frame,
            MarketConditionParams(
                session_filter_enabled=True,
                timezone="No/Existe",
            ),
        )
