"""Pruebas del registro de auditoría SQLite."""

from __future__ import annotations

from pathlib import Path

from storage.database import AuditLog


def test_audit_log_records_and_reads(tmp_path: Path) -> None:
    path = tmp_path / "audit.sqlite"
    audit = AuditLog(path)
    audit.initialize()
    audit.record("entry_rejected", pair="BTC/USDT", reason="daily_loss_limit", stake=0.0)
    audit.record("bot_start", dry_run=True)

    assert audit.count() == 2
    events = audit.recent(limit=10)
    assert events[0]["event_type"] == "bot_start"
    assert events[1]["pair"] == "BTC/USDT"
    assert events[1]["details"]["reason"] == "daily_loss_limit"
    assert events[1]["details"]["stake"] == 0.0


def test_audit_log_limit_and_reinitialize(tmp_path: Path) -> None:
    path = tmp_path / "audit.sqlite"
    audit = AuditLog(path)
    audit.initialize()
    for index in range(5):
        audit.record("test", index=index)
    assert len(audit.recent(limit=2)) == 2
    assert audit.recent(limit=0) == []

    second = AuditLog(path)
    second.initialize()
    assert second.count() == 5


def test_audit_log_serializes_non_json_values(tmp_path: Path) -> None:
    path = tmp_path / "audit.sqlite"
    audit = AuditLog(path)
    audit.record("test", value=object())
    event = audit.recent(limit=1)[0]
    assert "value" in event["details"]
