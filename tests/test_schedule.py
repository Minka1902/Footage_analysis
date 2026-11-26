from datetime import datetime

import pytest

from footage_analysis.schedule import Schedule, parse_clock, parse_days, window_active

MONDAY = datetime(2026, 11, 23)


def at(day_offset, hour, minute=0):
    return MONDAY.replace(day=MONDAY.day + day_offset, hour=hour, minute=minute)


def test_parse_days():
    assert parse_days("all") == list(range(7))
    assert parse_days("mon-fri") == [0, 1, 2, 3, 4]
    assert parse_days("sat,sun") == [5, 6]
    assert parse_days("fri-mon") == [0, 4, 5, 6]
    assert parse_days("Monday, wed") == [0, 2]


def test_parse_clock_rejects_invalid():
    assert parse_clock("7:05") == "07:05"
    with pytest.raises(ValueError):
        parse_clock("25:00")


def test_same_day_window():
    window = {"days": [0], "start": "08:00", "end": "18:00"}
    assert window_active(window, at(0, 8))
    assert window_active(window, at(0, 17, 59))
    assert not window_active(window, at(0, 18))
    assert not window_active(window, at(1, 9))


def test_overnight_window_belongs_to_start_day():
    window = {"days": [4], "start": "22:00", "end": "06:00"}
    assert window_active(window, at(4, 23))
    assert window_active(window, at(5, 5, 59))
    assert not window_active(window, at(5, 6))
    assert not window_active(window, at(4, 5))


def test_overnight_wraps_sunday_to_monday():
    window = {"days": [6], "start": "22:00", "end": "06:00"}
    assert window_active(window, at(0, 3))


def test_equal_start_end_is_whole_day():
    window = {"days": [2], "start": "00:00", "end": "00:00"}
    assert window_active(window, at(2, 13))
    assert not window_active(window, at(3, 13))


def test_zone_specific_and_all():
    schedule = Schedule(
        [{"days": [0], "start": "08:00", "end": "09:00", "zones": ["Gate"]},
         {"days": [0], "start": "12:00", "end": "13:00", "zones": []}],
        ["Gate", "Yard"],
    )
    assert schedule.ignored_zones(at(0, 8, 30)) == {"Gate"}
    assert not schedule.all_ignored({"Gate"})
    ignored = schedule.ignored_zones(at(0, 12, 30))
    assert ignored == {"Gate", "Yard"} and schedule.all_ignored(ignored)
