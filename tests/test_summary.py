import json
from datetime import datetime

from footage_analysis.event_store import connect
from footage_analysis.summary import aggregate, daily_windows, merge_segments, render_report

DAY = datetime(2026, 11, 25).timestamp()


def seed(path):
    db = connect(path)
    db.executemany("INSERT INTO coverage (run_id, start, end) VALUES (1, ?, ?)",
                   [(DAY - 600, DAY + 3600), (DAY + 3500, DAY + 7200), (DAY + 10800, DAY + 86400)])
    db.executemany(
        "INSERT INTO events (run_id, kind, zone, start, end, labels, confidence) VALUES (1, ?, ?, ?, ?, ?, ?)",
        [
            ("breach", "Yard", DAY + 100, DAY + 130, json.dumps({"person": 2}), 0.9),
            ("breach", "Yard", DAY + 200, DAY + 205, json.dumps({"person": 1}), 0.7),
            ("breach", "Drive", DAY + 3 * 3600 + 5, DAY + 3 * 3600 + 65, json.dumps({"car": 1}), 0.8),
            ("breach", "Yard", DAY - 50, DAY - 10, json.dumps({"person": 1}), 0.8),
            ("offline", None, DAY + 7200, DAY + 10800, None, None),
        ],
    )
    db.commit()
    return db


def test_aggregate(tmp_path):
    db = seed(tmp_path / "events.db")
    data = aggregate(db, DAY, DAY + 86400)
    assert len(data["breaches"]) == 3
    assert data["covered"] == 86400 - 3600
    assert data["gaps"] == [(DAY + 7200, DAY + 10800)]
    assert data["by_zone"] == {"Yard": 2, "Drive": 1}
    assert data["by_label"] == {"person": 2, "car": 1}
    assert data["buckets"][0] == 2 and data["buckets"][3] == 1 and len(data["buckets"]) == 24
    assert data["busiest"] == 0
    assert data["longest"]["zone"] == "Drive"
    assert [event["kind"] for event in data["others"]] == ["offline"]
    html = render_report(data, "Test", tmp_path, None)
    assert "Analyzed <b>23h 00m</b>" in html and "Camera offline" in html


def test_merge_segments_overlap():
    assert merge_segments([(0, 10), (5, 20), (30, 40)], 2, 35) == [[2, 20], [30, 35]]


def test_daily_windows_alignment():
    first = datetime(2026, 11, 25, 7, 0).timestamp()
    last = datetime(2026, 11, 26, 9, 0).timestamp()
    windows = daily_windows(first, last, "08:00")
    assert [datetime.fromtimestamp(start).strftime("%d %H") for start, _ in windows] == ["24 08", "25 08", "26 08"]
