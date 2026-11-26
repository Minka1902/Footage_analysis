import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2

from .annotate import Annotator
from .breach_rules import BreachRules
from .config import output_root, safe_name
from .detector import Detector
from .event_store import EventStore
from .frame_source import FRAME, GAP, NEW_FILE, OFFLINE, ONLINE
from .motion_gate import MotionGate
from .recorder import Recorder
from .schedule import Schedule
from .summary import EVENT_TITLES, apply_retention, daily_windows, generate, next_boundary, span, stamp, window_start_for
from .tamper import TamperMonitor
from .zones import DETECT, ZoneMap

WINDOW = "Footage analysis"
MAX_VIEW_WIDTH = 1280
PROGRESS_EVERY_S = 2.0
SUMMARY_DELAY_S = 5.0


def log(message):
    print(f"\r{message}", flush=True)


class Analyzer:
    def __init__(self, profile, source, live, display):
        self.profile = profile
        self.source = source
        self.live = live
        self.display = display
        self.detection = profile["detection"]
        self.root = output_root(profile["name"])
        fps = self.detection["analysis_fps"]
        gap = profile["tamper"]["offline_s"] if live else profile["footage"]["gap_s"]
        self.store = EventStore(self.root / "events.db", max(gap, 3.0 / fps))
        detect = [zone for zone in profile["zones"] if zone["kind"] == DETECT]
        groups = set(profile["classes"]).union(*(zone.get("classes") or [] for zone in detect))
        self.detector = Detector(self.detection, groups)
        self.schedule = Schedule(profile["ignore_times"], [zone["name"] for zone in detect])
        self.tamper = TamperMonitor(profile["tamper"])
        self.size = None
        self.rules = None
        self.recorder = None
        self.arm_time = None
        self.next_heartbeat = 0.0
        self.next_summary = None
        self.tamper_events = {}
        self.offline_event = None
        self.first_time = None
        self.last_time = None
        self.breaches = 0
        self.summaries = []

    def _path_for(self, moment, kind, name):
        folder = self.root / stamp(moment, "%Y-%m-%d") / kind
        folder.mkdir(parents=True, exist_ok=True)
        base = f"{stamp(moment, '%H%M%S')}_{safe_name(Path(name).stem)}"
        suffix = Path(name).suffix
        path = folder / f"{base}{suffix}"
        counter = 1
        while path.exists():
            path = folder / f"{base}_{counter}{suffix}"
            counter += 1
        return path

    def _clip_done(self, event_ids, path, clip_start):
        self.store.attach_clip(event_ids, path, clip_start)

    def _build(self, width, height):
        self.size = (width, height)
        self.zone_map = ZoneMap(self.profile["zones"], width, height)
        self.gate = MotionGate(self.profile["motion"], self.zone_map.watch_mask, width, height)
        self.rules = BreachRules(self.zone_map, self.profile["classes"], self.detection, self.profile["recording"])
        self.annotator = Annotator(self.profile["zones"], width, height)
        self.recorder = Recorder(
            self.profile["recording"], self.detection["analysis_fps"], width, height, self._path_for, self._clip_done
        )
        self.tamper.rebase()

    def _interrupt(self):
        if self.rules is not None:
            for incident in self.rules.close_all():
                self.store.close_breach(incident)
        if self.recorder is not None:
            self.recorder.finish()
        self.detector.reset()
        self.store.end_coverage()

    def _tamper_change(self, kind, active, moment, frame):
        if active:
            snapshot = self._path_for(moment, "snapshots", f"{kind}.jpg")
            cv2.imwrite(str(snapshot), frame, [cv2.IMWRITE_JPEG_QUALITY, self.profile["recording"]["snapshot_quality"]])
            self.tamper_events[kind] = self.store.open_event(kind, moment, str(snapshot))
            log(f"[{stamp(moment)}] TAMPER: {EVENT_TITLES[kind]}")
        elif kind in self.tamper_events:
            self.store.close_event(self.tamper_events.pop(kind), moment)
            log(f"[{stamp(moment)}] Tamper cleared: {EVENT_TITLES[kind]}")

    def _open_incident(self, now, incident, annotated):
        snapshot = self._path_for(now, "snapshots", f"{incident.zone}.jpg")
        cv2.imwrite(str(snapshot), annotated, [cv2.IMWRITE_JPEG_QUALITY, self.profile["recording"]["snapshot_quality"]])
        incident.snapshot = str(snapshot)
        self.store.open_breach(incident)
        self.recorder.start(now, incident.event_id, incident.zone)
        self.breaches += 1
        objects = ", ".join(f"{count}× {label}" for label, count in incident.labels.items())
        log(f"[{stamp(now)}] BREACH in '{incident.zone}': {objects}")

    def _status(self, now, ignored):
        if now < self.arm_time:
            return "ARMING"
        if self.schedule.all_ignored(ignored):
            return "IGNORED (schedule)"
        if ignored:
            return f"ARMED (ignoring {', '.join(sorted(ignored))})"
        return "ARMED"

    def _on_frame(self, now, frame):
        height, width = frame.shape[:2]
        if self.size != (width, height):
            self._interrupt()
            self._build(width, height)
        if self.arm_time is None:
            self.arm_time = now + self.profile["arm_delay_s"]
            self.first_time = now
            self.next_summary = next_boundary(now, self.profile["summary"]["time"])
        self.last_time = now
        self.store.cover(now)
        ignored = self.schedule.ignored_zones(datetime.fromtimestamp(now))
        for kind, active, moment in self.tamper.update(now, frame):
            self._tamper_change(kind, active, moment, frame)
        detections = []
        if now >= self.arm_time and not self.schedule.all_ignored(ignored):
            moving = self.gate(frame)
            if moving or self.rules.busy or now >= self.next_heartbeat:
                detections = self.detector(frame)
                self.next_heartbeat = now + self.detection["heartbeat_s"]
        states, opened, closed = self.rules.update(now, detections, ignored)
        alerts = [EVENT_TITLES[kind] for kind in self.tamper_events]
        annotated = self.annotator.draw(frame, now, states, self._status(now, ignored), alerts)
        for incident in opened:
            self._open_incident(now, incident, annotated)
        if self.rules.open:
            self.recorder.hold(now)
        for incident in closed:
            self.store.close_breach(incident)
        self.recorder.push(now, annotated)
        if self.display:
            self._show(annotated)
        if self.live and now >= self.next_summary + SUMMARY_DELAY_S:
            self._daily_summary()

    def _show(self, annotated):
        scale = min(1.0, MAX_VIEW_WIDTH / annotated.shape[1])
        view = annotated if scale == 1 else cv2.resize(annotated, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        cv2.imshow(WINDOW, view)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), 27):
            self.source.stop()
        elif key == ord("r"):
            self.tamper.rebase()
            log("Tamper reference reset.")

    def _daily_summary(self):
        end = self.next_summary
        start = window_start_for(end - 1, self.profile["summary"]["time"])
        self.next_summary = next_boundary(end, self.profile["summary"]["time"])
        self.store.flush()

        def work():
            try:
                report, data = generate(self.profile, start, end)
                log(f"Daily summary: {len(data['breaches'])} breach(es) → {report}")
                apply_retention(self.profile, time.time())
            except Exception as error:
                log(f"Daily summary failed: {error}")

        threading.Thread(target=work, daemon=True).start()

    def _on_offline(self, moment):
        self._interrupt()
        log(f"[{stamp(moment)}] Camera offline, reconnecting…")
        if self.profile["tamper"]["offline"]:
            self.offline_event = self.store.open_event("offline", moment)

    def _on_online(self, moment):
        log(f"[{stamp(moment)}] Camera back online.")
        if self.offline_event is not None:
            self.store.close_event(self.offline_event, moment)
            self.offline_event = None

    def _on_gap(self, start, end):
        self._interrupt()
        self.store.close_event(self.store.open_event("footage_gap", start), end)
        log(f"Gap in footage: {stamp(start)} → {stamp(end)}")

    def _progress(self):
        total = self.source.total
        done = self.source.processed
        elapsed = max(1e-6, time.monotonic() - self.started)
        percent = f"{done / total * 100:5.1f}%" if total else span(done)
        sys.stdout.write(f"\r  {percent}  {done / elapsed:5.1f}× real time  breaches: {self.breaches}   ")
        sys.stdout.flush()

    def run(self):
        self.store.start_run(
            self.profile["name"], str(self.profile["source"]["value"]), "live" if self.live else "footage", time.time()
        )
        self.started = time.monotonic()
        next_progress = self.started
        try:
            for kind, moment, payload in self.source:
                if kind == FRAME:
                    self._on_frame(moment, payload)
                    if not self.live and time.monotonic() >= next_progress:
                        self._progress()
                        next_progress = time.monotonic() + PROGRESS_EVERY_S
                elif kind == OFFLINE:
                    self._on_offline(moment)
                elif kind == ONLINE:
                    self._on_online(moment)
                elif kind == GAP:
                    self._on_gap(moment, payload)
                elif kind == NEW_FILE:
                    self.detector.reset()
                    log(f"Analyzing {Path(payload).name} (starts {stamp(moment)})")
        except KeyboardInterrupt:
            self.source.stop()
            log("Stopping…")
        finally:
            self._finish()
        return self.summaries

    def _finish(self):
        self._interrupt()
        if self.recorder is not None:
            self.recorder.drain()
        end = self.last_time or time.time()
        for event_id in self.tamper_events.values():
            self.store.close_event(event_id, end)
        self.tamper_events.clear()
        if self.offline_event is not None:
            self.store.close_event(self.offline_event, end)
        self.store.close()
        if self.display:
            cv2.destroyAllWindows()
        if self.first_time is None:
            log("No frames were analyzed.")
            return
        if self.live:
            windows = [(window_start_for(end, self.profile["summary"]["time"]), end)]
        else:
            windows = daily_windows(self.first_time, end, self.profile["summary"]["time"])
        log(f"Analysis finished: {self.breaches} breach(es). Writing summaries…")
        for start, stop in windows:
            if stop <= start:
                continue
            report, data = generate(self.profile, start, stop)
            self.summaries.append(report)
            log(f"  {stamp(start, '%Y-%m-%d %H:%M')} → {stamp(stop, '%Y-%m-%d %H:%M')}: "
                f"{len(data['breaches'])} breach(es) → {report}")
