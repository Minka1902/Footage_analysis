import cv2
import numpy as np

from footage_analysis.config import PROFILE_DEFAULTS
from footage_analysis.tamper import TamperMonitor


def scene(shift=0, brightness=1.0):
    rng = np.random.default_rng(3)
    frame = np.full((360, 640, 3), 90, np.uint8)
    for _ in range(40):
        x, y = rng.integers(0, 600), rng.integers(0, 320)
        cv2.rectangle(frame, (int(x), int(y)), (int(x) + 40, int(y) + 30), tuple(int(c) for c in rng.integers(0, 255, 3)), 2)
    frame = np.roll(frame, shift, axis=1)
    return np.clip(frame * brightness, 0, 255).astype(np.uint8)


def run(monitor, frames, start=0.0):
    changes = []
    for offset, frame in enumerate(frames):
        changes += monitor.update(start + offset, frame)
    return changes


def test_covered_after_hold_and_clears():
    monitor = TamperMonitor(PROFILE_DEFAULTS["tamper"])
    run(monitor, [scene()] * 3)
    black = np.zeros((360, 640, 3), np.uint8)
    changes = run(monitor, [black] * 5, start=3)
    assert changes == [("covered", True, 3)]
    changes = run(monitor, [scene()], start=8)
    assert changes == [("covered", False, 8)]


def test_moved_detected():
    monitor = TamperMonitor(PROFILE_DEFAULTS["tamper"])
    run(monitor, [scene()] * 2)
    changes = run(monitor, [scene(shift=200)] * 7, start=2)
    assert ("moved", True, 2) in changes


def test_lighting_change_is_not_tamper():
    monitor = TamperMonitor(PROFILE_DEFAULTS["tamper"])
    run(monitor, [scene()] * 2)
    assert run(monitor, [scene(brightness=0.6)] * 10, start=2) == []
