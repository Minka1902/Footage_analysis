import os
import sys

import cv2

from .zones import DETECT, IGNORE, to_normalized, to_pixels

WINDOW = "Secure-state setup"
MAX_VIEW_WIDTH = 1280
COLORS = {DETECT: (0, 200, 0), IGNORE: (160, 160, 160)}
HELP = [
    "d: draw DETECTION zone   i: draw IGNORE zone   click: add point   Enter: close zone",
    "u: undo point   z: delete last zone   s: save   Esc: cancel",
]
GRID_STEPS = 10


def has_display():
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        cv2.destroyWindow(WINDOW)
        cv2.waitKey(1)
        return True
    except cv2.error:
        return False


def draw_grid(frame):
    canvas = frame.copy()
    height, width = canvas.shape[:2]
    scale = max(0.4, width / 1800)
    for step in range(1, GRID_STEPS):
        x = round(width * step / GRID_STEPS)
        y = round(height * step / GRID_STEPS)
        cv2.line(canvas, (x, 0), (x, height), (0, 255, 255), 1)
        cv2.line(canvas, (0, y), (width, y), (0, 255, 255), 1)
        label = str(step * 100 // GRID_STEPS)
        cv2.putText(canvas, label, (x + 3, int(20 * scale + 4)), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 255, 255), 1)
        cv2.putText(canvas, label, (3, y - 4), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 255, 255), 1)
    return canvas


def parse_percent_points(text):
    points = []
    for pair in text.replace(";", " ").split():
        x, y = (float(value) for value in pair.split(","))
        if not (0 <= x <= 100 and 0 <= y <= 100):
            raise ValueError(f"{pair} is outside 0-100")
        points.append([round(x / 100, 5), round(y / 100, 5)])
    if len(points) < 3:
        raise ValueError("a zone needs at least 3 points")
    return points


def edit_zones_text(frame, reference_path, ask):
    cv2.imwrite(str(reference_path), draw_grid(frame))
    print(f"\nNo display available. Reference frame with a 10% grid saved to: {reference_path}")
    print("Enter zone corners as x,y percentages of the frame, e.g. '10,50 40,50 40,95 10,95'.")
    zones = []
    for kind, title in ((DETECT, "DETECTION"), (IGNORE, "IGNORE")):
        while True:
            text = ask(f"{title} zone points (Enter to finish {title.lower()} zones): ").strip()
            if not text:
                break
            try:
                zones.append({"kind": kind, "points": parse_percent_points(text)})
            except ValueError as error:
                print(f"  Invalid zone: {error}")
    return zones


class ZoneEditor:
    def __init__(self, frame, zones, navigate):
        self.frame = frame
        self.zones = [dict(zone) for zone in zones]
        self.navigate = navigate
        self.kind = DETECT
        self.points = []
        height, width = frame.shape[:2]
        self.view_scale = min(1.0, MAX_VIEW_WIDTH / width)

    def _on_mouse(self, event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN:
            self.points.append((x / self.view_scale, y / self.view_scale))

    def _render(self, status):
        height, width = self.frame.shape[:2]
        canvas = self.frame.copy()
        for zone in self.zones:
            polygon = to_pixels(zone["points"], width, height)
            overlay = canvas.copy()
            cv2.fillPoly(overlay, [polygon], COLORS[zone["kind"]])
            canvas = cv2.addWeighted(overlay, 0.25, canvas, 0.75, 0)
            cv2.polylines(canvas, [polygon], True, COLORS[zone["kind"]], 2, cv2.LINE_AA)
        if self.points:
            pixels = [(round(x), round(y)) for x, y in self.points]
            for point in pixels:
                cv2.circle(canvas, point, 4, COLORS[self.kind], -1)
            for start, end in zip(pixels, pixels[1:]):
                cv2.line(canvas, start, end, COLORS[self.kind], 2, cv2.LINE_AA)
        if self.view_scale < 1:
            canvas = cv2.resize(canvas, None, fx=self.view_scale, fy=self.view_scale, interpolation=cv2.INTER_AREA)
        lines = HELP + [f"mode: {self.kind.upper()}   zones: {len(self.zones)}   {status}"]
        for row, line in enumerate(lines):
            origin = (8, 22 + row * 22)
            cv2.putText(canvas, line, origin, cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(canvas, line, origin, cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        return canvas

    def run(self):
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WINDOW, self._on_mouse)
        status = self.navigate.get("hint", "")
        try:
            while True:
                cv2.imshow(WINDOW, self._render(status))
                key = cv2.waitKey(30) & 0xFF
                if key == 255:
                    continue
                char = chr(key).lower()
                if key == 27:
                    return None
                if char == "d":
                    self.kind, self.points = DETECT, []
                elif char == "i":
                    self.kind, self.points = IGNORE, []
                elif char == "u" and self.points:
                    self.points.pop()
                elif char == "z" and self.zones:
                    self.zones.pop()
                elif key in (10, 13):
                    if len(self.points) >= 3:
                        height, width = self.frame.shape[:2]
                        self.zones.append({"kind": self.kind, "points": to_normalized(self.points, width, height)})
                        self.points = []
                    else:
                        status = "a zone needs at least 3 points"
                elif char == "s":
                    if any(zone["kind"] == DETECT for zone in self.zones):
                        return self.zones
                    status = "draw at least one DETECTION zone first"
                elif char in self.navigate.get("keys", {}):
                    frame, status = self.navigate["keys"][char]()
                    if frame is not None:
                        self.frame = frame
        finally:
            cv2.destroyWindow(WINDOW)
            cv2.waitKey(1)
