"""Pruebas del búfer de logs con secuencias del panel."""

from __future__ import annotations

from ui.logbuffer import LogBuffer


def test_since_returns_only_new_lines() -> None:
    buffer = LogBuffer(maxlen=10)
    first = buffer.add("uno")
    second = buffer.add("dos")
    assert (first, second) == (1, 2)

    lines, cursor = buffer.since(0)
    assert [item["text"] for item in lines] == ["uno", "dos"]
    assert cursor == 2

    lines, cursor = buffer.since(first)
    assert [item["text"] for item in lines] == ["dos"]
    assert cursor == 2


def test_add_strips_newlines_and_prefix() -> None:
    buffer = LogBuffer()
    buffer.add("línea\r\n", prefix="[bot] ")
    lines, _ = buffer.since(0)
    assert lines[0]["text"] == "[bot] línea"


def test_clear_keeps_monotonic_cursor() -> None:
    buffer = LogBuffer()
    buffer.add("uno")
    buffer.add("dos")
    buffer.clear()
    assert buffer.next_seq == 2
    lines, cursor = buffer.since(0)
    assert lines == []
    assert cursor == 2

    buffer.add("tres")
    lines, cursor = buffer.since(2)
    assert [item["text"] for item in lines] == ["tres"]
    assert cursor == 3


def test_maxlen_discards_oldest() -> None:
    buffer = LogBuffer(maxlen=3)
    for index in range(5):
        buffer.add(f"línea {index}")
    lines, cursor = buffer.since(0)
    assert [item["text"] for item in lines] == ["línea 2", "línea 3", "línea 4"]
    assert cursor == 5


def test_tail_and_tail_entries_are_bounded() -> None:
    buffer = LogBuffer()
    for index in range(5):
        buffer.add(f"l{index}")
    assert buffer.tail(2) == ["l3", "l4"]
    entries, cursor = buffer.tail_entries(2)
    assert [item["text"] for item in entries] == ["l3", "l4"]
    assert cursor == 5
