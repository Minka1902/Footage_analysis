import threading
import time
from pathlib import Path

import cv2

from .camera_probe import FILE, open_capture

VIDEO_EXTENSIONS = {".mp4", ".avi", ".mkv", ".mov", ".ts", ".m4v", ".wmv", ".flv", ".mpg", ".mpeg", ".3gp", ".webm"}
FALLBACK_FPS = 25.0
FILE_TIMEOUT_MS = 10000
MAX_BACKOFF_S = 30.0
FRAME = "frame"
OFFLINE = "offline"
ONLINE = "online"
GAP = "gap"
NEW_FILE = "file"


def list_videos(path):
    path = Path(path)
    if path.is_file():
        return [path]
    return sorted(item for item in path.iterdir() if item.is_file() and item.suffix.lower() in VIDEO_EXTENSIONS)


def file_source(path):
    return {"kind": FILE, "value": str(path)}


def grab_frame(path, offset_s=0.0):
    capture = open_capture(file_source(path), FILE_TIMEOUT_MS)
    try:
        if offset_s > 0:
            capture.set(cv2.CAP_PROP_POS_MSEC, offset_s * 1000)
        ok, frame = capture.read()
        return frame if ok else None
    finally:
        capture.release()


class LiveSource:
    def __init__(self, source, analysis_fps, timeout_ms, offline_s):
        self.source = source
        self.interval = 1.0 / analysis_fps
        self.timeout_ms = timeout_ms
        self.offline_s = offline_s
        self.condition = threading.Condition()
        self.latest = None
        self.sequence = 0
        self.stopped = False
        self.thread = threading.Thread(target=self._read, daemon=True)

    def _read(self):
        capture = None
        backoff = 1.0
        while not self.stopped:
            if capture is None:
                capture = open_capture(self.source, self.timeout_ms)
                if not capture.isOpened():
                    capture.release()
                    capture = None
                    time.sleep(backoff)
                    backoff = min(backoff * 2, MAX_BACKOFF_S)
                    continue
            ok, frame = capture.read()
            if not ok or frame is None:
                capture.release()
                capture = None
                continue
            backoff = 1.0
            with self.condition:
                self.latest = (time.time(), frame)
                self.sequence += 1
                self.condition.notify()
        if capture is not None:
            capture.release()

    def stop(self):
        self.stopped = True
        with self.condition:
            self.condition.notify_all()

    def __iter__(self):
        self.thread.start()
        seen = 0
        offline = False
        last_frame = time.time()
        next_due = time.monotonic()
        while not self.stopped:
            with self.condition:
                self.condition.wait_for(lambda: self.sequence != seen or self.stopped, timeout=0.5)
                fresh = self.sequence != seen
                seen = self.sequence
                latest = self.latest
            now = time.time()
            if not fresh:
                if not offline and now - last_frame >= self.offline_s:
                    offline = True
                    yield OFFLINE, last_frame, None
                continue
            if offline:
                offline = False
                yield ONLINE, latest[0], None
            last_frame = latest[0]
            yield FRAME, latest[0], latest[1]
            next_due += self.interval
            delay = next_due - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_due = time.monotonic()


class FileSource:
    def __init__(self, files, analysis_fps, gap_s):
        self.files = sorted(files, key=lambda item: item["start"])
        self.analysis_fps = analysis_fps
        self.gap_s = gap_s
        self.total = sum(item["duration"] or 0 for item in self.files)
        self.processed = 0.0
        self.stopped = False

    def stop(self):
        self.stopped = True

    def __iter__(self):
        previous_end = None
        for item in self.files:
            if self.stopped:
                return
            start = item["start"]
            if previous_end is not None and start - previous_end > self.gap_s:
                yield GAP, previous_end, start
            yield NEW_FILE, start, item["path"]
            capture = open_capture(file_source(item["path"]), FILE_TIMEOUT_MS)
            fps = capture.get(cv2.CAP_PROP_FPS)
            fps = fps if 0 < fps <= 240 else FALLBACK_FPS
            step = max(1, round(fps / self.analysis_fps))
            index = -1
            offset = 0.0
            while not self.stopped and capture.grab():
                index += 1
                if index % step:
                    continue
                ok, frame = capture.retrieve()
                if not ok:
                    break
                position = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
                offset = position if position > 0 or index == 0 else index / fps
                self.processed += step / fps
                yield FRAME, start + offset, frame
            capture.release()
            previous_end = start + max(offset, item["duration"] or 0)
