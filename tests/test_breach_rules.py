from footage_analysis.breach_rules import BREACH, DWELLING, IGNORED, OUTSIDE, BreachRules
from footage_analysis.config import PROFILE_DEFAULTS
from footage_analysis.detector import Detection
from footage_analysis.zones import ZoneMap

YARD = {"name": "Yard", "kind": "detect", "points": [[0, 0.5], [1, 0.5], [1, 1], [0, 1]]}
DRIVE = {"name": "Drive", "kind": "detect", "points": [[0, 0], [1, 0], [1, 0.5], [0, 0.5]], "classes": ["vehicle"]}
BUSH = {"name": "Ignore 1", "kind": "ignore", "points": [[0.8, 0.8], [1, 0.8], [1, 1], [0.8, 1]]}


def person(track_id, x=50, y=90, confidence=0.8):
    return Detection(track_id, "person", "person", confidence, (x - 5, y - 30, x + 5, y))


def rules():
    zone_map = ZoneMap([YARD, DRIVE, BUSH], 100, 100)
    return BreachRules(zone_map, ["person"], PROFILE_DEFAULTS["detection"], PROFILE_DEFAULTS["recording"])


def test_dwell_then_open_then_close_after_gap():
    engine = rules()
    states, opened, _ = engine.update(0.0, [person(1)], set())
    assert states[0][1] == DWELLING and not opened
    states, opened, _ = engine.update(0.5, [person(1)], set())
    assert states[0][1] == BREACH and len(opened) == 1
    incident = opened[0]
    assert incident.zone == "Yard" and incident.start == 0.0 and incident.trigger == 0.5
    _, _, closed = engine.update(3.0, [], set())
    assert not closed
    _, _, closed = engine.update(3.6, [], set())
    assert closed == [incident] and incident.end == 0.5
    assert not engine.busy


def test_track_switch_keeps_one_incident_and_count():
    engine = rules()
    engine.update(0.0, [person(1)], set())
    _, opened, _ = engine.update(0.6, [person(1)], set())
    engine.update(1.0, [person(7)], set())
    _, opened_again, _ = engine.update(1.6, [person(7)], set())
    assert not opened_again
    incident = opened[0]
    assert incident.labels["person"] == 1 and incident.max_count == 1 and incident.end == 1.6


def test_two_people_counted_together():
    engine = rules()
    engine.update(0.0, [person(1, x=20), person(2, x=60)], set())
    _, opened, _ = engine.update(0.5, [person(1, x=20), person(2, x=60)], set())
    assert len(opened) == 1 and opened[0].max_count == 2 and opened[0].labels["person"] == 2


def test_ignore_zone_and_class_filter_and_outside():
    engine = rules()
    states, _, _ = engine.update(0.0, [person(1, x=90, y=95), person(2, y=30)], set())
    assert [state for _, state, _ in states] == [IGNORED, OUTSIDE]
    car = Detection(3, "vehicle", "car", 0.9, (40, 10, 60, 40))
    engine.update(1.0, [car], set())
    _, opened, _ = engine.update(1.5, [car], set())
    assert opened[0].zone == "Drive" and opened[0].labels == {"car": 1}


def test_schedule_ignored_zone_never_opens():
    engine = rules()
    for moment in (0.0, 0.5, 1.0):
        states, opened, _ = engine.update(moment, [person(1)], {"Yard"})
        assert states[0][1] == IGNORED and not opened


def test_flicker_tolerated_but_long_miss_resets_dwell():
    engine = rules()
    engine.update(0.0, [person(1)], set())
    engine.update(0.3, [], set())
    _, opened, _ = engine.update(0.6, [person(1)], set())
    assert opened
    engine = rules()
    engine.update(0.0, [person(1)], set())
    engine.update(1.5, [], set())
    states, opened, _ = engine.update(1.6, [person(1)], set())
    assert states[0][1] == DWELLING and not opened
