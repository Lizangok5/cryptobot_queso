"""Pruebas de los activos estáticos del panel (UI/UX sin dependencias)."""

from __future__ import annotations

import json
from pathlib import Path

from config.settings import EXAMPLE_CONFIG_PATH

STATIC_DIR = Path(__file__).resolve().parents[1] / "ui" / "static"


def test_index_has_live_status_and_accessibility_hooks() -> None:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="stream-pill"' in html
    assert 'id="stream-text"' in html
    assert 'aria-current="page"' in html
    assert 'class="skip-link"' in html
    assert 'href="#view"' in html
    assert "http://" not in html and "https://" not in html


def test_ui_exposes_every_editable_config_field() -> None:
    raw = json.loads(EXAMPLE_CONFIG_PATH.read_text(encoding="utf-8"))
    script = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    for section in ("strategy", "risk", "regime", "notifications"):
        for field in raw["cryptobot"][section]:
            assert f"'{field}'" in script, (
                f"El campo editable {section}.{field} no está expuesto en la UI"
            )
    assert "max_adx" in raw["cryptobot"]["regime"]


def test_ui_includes_equity_curve_filters_and_dirty_guard() -> None:
    script = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for token in (
        "equityChart",
        "applyTradeFilters",
        "markConfigDirty",
        "updateLogConsole",
        "copyText",
        "setStreamState",
        "log-errors-only",
        "trade-filter",
        "config-dirty-badge",
    ):
        assert token in script, f"Falta {token} en app.js"
    for token in ("stream-pill", "btn-start", "btn-stop", "modal-confirm"):
        assert f'id="{token}"' in html


def test_styles_cover_responsive_and_reduced_motion() -> None:
    css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in css
    assert ".skip-link" in css
    assert ".stream-pill.live" in css
    assert ".equity-chart" in css
    assert "minmax(0, 1fr)" in css
