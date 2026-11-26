import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    profile TEXT NOT NULL,
    source TEXT NOT NULL,
    mode TEXT NOT NULL,
    started REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    zone TEXT,
    start REAL NOT NULL,
    trigger REAL,
    end REAL,
    max_count INTEGER,
    labels TEXT,
    confidence REAL,
    snapshot TEXT,
    clip TEXT,
    clip_start REAL
);
CREATE INDEX IF NOT EXISTS events_start ON events(start);
CREATE INDEX IF NOT EXISTS coverage_start ON coverage(start);
"""
FLUSH_EVERY_S = 60.0


def connect(path):
    connection = sqlite3.connect(path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.executescript(SCHEMA)
    return connection


class EventStore:
    def __init__(self, path, gap_s):
        self.db = connect(path)
        self.gap_s = gap_s
        self.run_id = None
        self.segment = None

    def start_run(self, profile, source, mode, started):
        self.run_id = self.db.execute(
            "INSERT INTO runs (profile, source, mode, started) VALUES (?, ?, ?, ?)", (profile, source, mode, started)
        ).lastrowid
        self.db.commit()

    def cover(self, now):
        segment = self.segment
        if segment is not None and 0 <= now - segment["end"] <= self.gap_s:
            segment["end"] = now
            if now - segment["flushed"] >= FLUSH_EVERY_S:
                self._flush_segment()
            return
        self.end_coverage()
        segment_id = self.db.execute(
            "INSERT INTO coverage (run_id, start, end) VALUES (?, ?, ?)", (self.run_id, now, now)
        ).lastrowid
        self.segment = {"id": segment_id, "end": now, "flushed": now}
        self.db.commit()

    def _flush_segment(self):
        self.db.execute("UPDATE coverage SET end = ? WHERE id = ?", (self.segment["end"], self.segment["id"]))
        self.segment["flushed"] = self.segment["end"]
        self.db.commit()

    def flush(self):
        if self.segment is not None:
            self._flush_segment()

    def end_coverage(self):
        self.flush()
        self.segment = None

    def open_breach(self, incident):
        incident.event_id = self.db.execute(
            "INSERT INTO events (run_id, kind, zone, start, trigger, end, max_count, labels, confidence, snapshot) "
            "VALUES (?, 'breach', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self.run_id,
                incident.zone,
                incident.start,
                incident.trigger,
                incident.end,
                incident.max_count,
                json.dumps(incident.labels),
                incident.max_confidence,
                incident.snapshot,
            ),
        ).lastrowid
        self.db.commit()

    def close_breach(self, incident):
        self.db.execute(
            "UPDATE events SET end = ?, max_count = ?, labels = ?, confidence = ? WHERE id = ?",
            (incident.end, incident.max_count, json.dumps(incident.labels), incident.max_confidence, incident.event_id),
        )
        self.db.commit()

    def attach_clip(self, event_ids, clip, clip_start):
        self.db.executemany(
            "UPDATE events SET clip = ?, clip_start = ? WHERE id = ?",
            [(clip, clip_start, event_id) for event_id in event_ids],
        )
        self.db.commit()

    def open_event(self, kind, start, snapshot=None):
        event_id = self.db.execute(
            "INSERT INTO events (run_id, kind, start, snapshot) VALUES (?, ?, ?, ?)",
            (self.run_id, kind, start, snapshot),
        ).lastrowid
        self.db.commit()
        return event_id

    def close_event(self, event_id, end):
        self.db.execute("UPDATE events SET end = ? WHERE id = ?", (end, event_id))
        self.db.commit()

    def close(self):
        self.end_coverage()
        self.db.close()
