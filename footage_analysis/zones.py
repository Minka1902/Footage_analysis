import cv2
import numpy as np

DETECT = "detect"
IGNORE = "ignore"
MAX_DETECT_ZONES = 32


def to_pixels(points, width, height):
    return np.array([[round(x * (width - 1)), round(y * (height - 1))] for x, y in points], dtype=np.int32)


def to_normalized(points, width, height):
    return [[round(x / (width - 1), 5), round(y / (height - 1), 5)] for x, y in points]


class ZoneMap:
    def __init__(self, zones, width, height):
        self.width = width
        self.height = height
        self.detect = [zone for zone in zones if zone["kind"] == DETECT]
        if len(self.detect) > MAX_DETECT_ZONES:
            raise ValueError(f"At most {MAX_DETECT_ZONES} detection zones are supported")
        self.ignore = [zone for zone in zones if zone["kind"] == IGNORE]
        self.labels = np.zeros((height, width), dtype=np.uint32)
        for bit, zone in enumerate(self.detect):
            layer = np.zeros((height, width), dtype=np.uint8)
            cv2.fillPoly(layer, [to_pixels(zone["points"], width, height)], 1)
            self.labels[layer.astype(bool)] |= np.uint32(1 << bit)
        self.ignored = np.zeros((height, width), dtype=np.uint8)
        for zone in self.ignore:
            cv2.fillPoly(self.ignored, [to_pixels(zone["points"], width, height)], 1)
        self.labels[self.ignored.astype(bool)] = 0
        self.watch_mask = (self.labels > 0).astype(np.uint8) * 255

    def zones_at(self, x, y):
        col = min(max(int(x), 0), self.width - 1)
        row = min(max(int(y), 0), self.height - 1)
        bits = int(self.labels[row, col])
        return [index for index in range(len(self.detect)) if bits >> index & 1]

    def is_ignored(self, x, y):
        col = min(max(int(x), 0), self.width - 1)
        row = min(max(int(y), 0), self.height - 1)
        return bool(self.ignored[row, col])

    def scaled_watch_mask(self, width, height):
        return cv2.resize(self.watch_mask, (width, height), interpolation=cv2.INTER_NEAREST)
