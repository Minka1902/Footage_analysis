from collections import Counter
from dataclasses import dataclass, field

OUTSIDE = "outside"
IGNORED = "ignored"
DWELLING = "dwelling"
BREACH = "breach"


@dataclass(slots=True)
class Incident:
    zone: str
    start: float
    trigger: float
    end: float
    max_count: int = 0
    max_confidence: float = 0.0
    labels: Counter = field(default_factory=Counter)
    event_id: int | None = None
    snapshot: str | None = None
    clip: str | None = None


@dataclass(slots=True)
class Dwell:
    first_seen: float
    last_seen: float


class BreachRules:
    def __init__(self, zone_map, default_classes, detection, recording):
        self.zone_map = zone_map
        self.names = [zone["name"] for zone in zone_map.detect]
        self.classes = [set(zone.get("classes") or default_classes) for zone in zone_map.detect]
        self.min_dwell = detection["min_dwell_s"]
        self.flicker = detection["flicker_s"]
        self.event_gap = recording["event_gap_s"]
        self.dwells = {}
        self.open = {}

    @property
    def busy(self):
        return bool(self.dwells or self.open)

    def update(self, now, detections, ignored_names):
        states = []
        present = {}
        for detection in detections:
            x1, _, x2, y2 = detection.box
            anchor_x, anchor_y = (x1 + x2) / 2, y2 - 1
            if self.zone_map.is_ignored(anchor_x, anchor_y):
                states.append((detection, IGNORED, []))
                continue
            zones = [
                index
                for index in self.zone_map.zones_at(anchor_x, anchor_y)
                if detection.group in self.classes[index]
            ]
            if not zones:
                states.append((detection, OUTSIDE, []))
                continue
            live = [index for index in zones if self.names[index] not in ignored_names]
            if not live or detection.track_id is None:
                states.append((detection, IGNORED, [self.names[index] for index in zones]))
                continue
            breached = False
            for index in live:
                key = (detection.track_id, index)
                dwell = self.dwells.get(key)
                if dwell is None:
                    dwell = self.dwells[key] = Dwell(now, now)
                dwell.last_seen = now
                if now - dwell.first_seen >= self.min_dwell:
                    breached = True
                    present.setdefault(index, []).append((detection, dwell.first_seen))
            states.append((detection, BREACH if breached else DWELLING, [self.names[index] for index in live]))
        self.dwells = {key: dwell for key, dwell in self.dwells.items() if now - dwell.last_seen <= self.flicker}
        opened = []
        for index, hits in present.items():
            name = self.names[index]
            incident = self.open.get(name)
            if incident is None:
                start = min(first_seen for _, first_seen in hits)
                incident = self.open[name] = Incident(name, start, now, now)
                opened.append(incident)
            incident.end = now
            incident.max_count = max(incident.max_count, len(hits))
            incident.max_confidence = max(incident.max_confidence, *(detection.confidence for detection, _ in hits))
            for label, count in Counter(detection.label for detection, _ in hits).items():
                incident.labels[label] = max(incident.labels[label], count)
        closed = [incident for incident in self.open.values() if now - incident.end > self.event_gap]
        for incident in closed:
            del self.open[incident.zone]
        return states, opened, closed

    def close_all(self):
        closed = list(self.open.values())
        self.open.clear()
        self.dwells.clear()
        return closed
