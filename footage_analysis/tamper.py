import cv2
import numpy as np

WIDTH = 160
MIN_REFERENCE_EDGES = 150
DILATE = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))


def edges_of(gray):
    return cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 50, 150)


def structure_kept(reference, current):
    reference_count = cv2.countNonZero(reference)
    if reference_count < MIN_REFERENCE_EDGES:
        return 1.0
    return cv2.countNonZero(cv2.bitwise_and(reference, cv2.dilate(current, DILATE))) / reference_count


class TamperMonitor:
    def __init__(self, settings):
        self.settings = settings
        self.enabled = settings["covered"] or settings["moved"]
        self.next_check = None
        self.reference = None
        self.reference_time = None
        self.suspect_since = {"covered": None, "moved": None}
        self.active = {"covered": False, "moved": False}

    def _transition(self, kind, condition, now, hold):
        changes = []
        if condition:
            if self.suspect_since[kind] is None:
                self.suspect_since[kind] = now
            if not self.active[kind] and now - self.suspect_since[kind] >= hold:
                self.active[kind] = True
                changes.append((kind, True, self.suspect_since[kind]))
        else:
            self.suspect_since[kind] = None
            if self.active[kind]:
                self.active[kind] = False
                changes.append((kind, False, now))
        return changes

    def update(self, now, frame):
        if not self.enabled or (self.next_check is not None and now < self.next_check):
            return []
        self.next_check = now + self.settings["check_interval_s"]
        height, width = frame.shape[:2]
        gray = cv2.cvtColor(
            cv2.resize(frame, (WIDTH, max(1, round(height * WIDTH / width))), interpolation=cv2.INTER_AREA),
            cv2.COLOR_BGR2GRAY,
        )
        covered = (
            float(np.std(gray)) < self.settings["covered_std"]
            and cv2.Laplacian(gray, cv2.CV_64F).var() < self.settings["covered_detail"]
        )
        changes = []
        if self.settings["covered"]:
            changes += self._transition("covered", covered, now, self.settings["covered_s"])
        if covered:
            return changes
        edges = edges_of(gray)
        if self.reference is None:
            self.reference, self.reference_time = edges, now
            return changes
        kept = structure_kept(self.reference, edges)
        moved = kept < self.settings["moved_overlap"]
        if self.settings["moved"]:
            changes += self._transition("moved", moved, now, self.settings["moved_s"])
        calm = not moved and not self.active["moved"]
        if calm and now - self.reference_time >= self.settings["reference_refresh_s"]:
            self.reference, self.reference_time = edges, now
        return changes

    def rebase(self):
        self.reference = None
        self.next_check = None
        self.suspect_since = {"covered": None, "moved": None}
