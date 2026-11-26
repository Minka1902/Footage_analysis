from datetime import datetime

import cv2

from .breach_rules import BREACH, DWELLING, IGNORED, OUTSIDE
from .zones import to_pixels

DETECT_COLOR = (0, 200, 0)
IGNORE_COLOR = (160, 160, 160)
STATE_COLORS = {OUTSIDE: (255, 255, 255), IGNORED: (160, 160, 160), DWELLING: (0, 220, 255), BREACH: (0, 0, 255)}
STATUS_COLORS = {"ARMED": (0, 200, 0), "ARMING": (0, 220, 255), "IGNORED": (160, 160, 160)}
ALERT_COLOR = (0, 0, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def text(frame, label, origin, color, scale):
    thickness = max(1, round(scale * 2))
    cv2.putText(frame, label, origin, FONT, scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
    cv2.putText(frame, label, origin, FONT, scale, color, thickness, cv2.LINE_AA)


class Annotator:
    def __init__(self, zones, width, height):
        self.scale = max(0.4, width / 1600)
        self.line = max(1, round(width / 640))
        self.polygons = [
            (zone, to_pixels(zone["points"], width, height), DETECT_COLOR if zone["kind"] == "detect" else IGNORE_COLOR)
            for zone in zones
        ]

    def draw(self, frame, now, states, status, alerts):
        canvas = frame.copy()
        for zone, polygon, color in self.polygons:
            cv2.polylines(canvas, [polygon], True, color, self.line, cv2.LINE_AA)
            x, y = polygon[0]
            text(canvas, zone["name"], (int(x) + 4, int(y) + 18), color, self.scale * 0.8)
        for detection, state, _ in states:
            x1, y1, x2, y2 = detection.box
            color = STATE_COLORS[state]
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, self.line + (1 if state == BREACH else 0))
            text(canvas, f"{detection.label} {detection.confidence:.2f}", (x1, max(14, y1 - 6)), color, self.scale * 0.7)
        stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
        height = canvas.shape[0]
        text(canvas, stamp, (10, height - 12), (255, 255, 255), self.scale)
        text(canvas, status, (10, int(30 * self.scale + 8)), STATUS_COLORS.get(status.split(" ")[0], ALERT_COLOR), self.scale)
        for offset, alert in enumerate(alerts, start=1):
            text(canvas, alert, (10, int((30 + 34 * offset) * self.scale + 8)), ALERT_COLOR, self.scale)
        if any(state == BREACH for _, state, _ in states):
            cv2.rectangle(canvas, (0, 0), (canvas.shape[1] - 1, height - 1), ALERT_COLOR, self.line * 4)
        return canvas
