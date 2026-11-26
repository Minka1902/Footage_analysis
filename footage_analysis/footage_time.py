import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import cv2

from .recorder import ffmpeg_exe

FILENAME_PATTERN = re.compile(
    r"(?<!\d)(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])[-_T ]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d)(?!\d)"
)
CREATION_PATTERN = re.compile(r"creation_time\s*:\s*(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(\.\d+)?(Z)?")
DURATION_PATTERN = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
MIN_YEAR = 2000


def probe(path):
    result = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace"
    )
    duration = None
    created = None
    if match := DURATION_PATTERN.search(result.stderr):
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    if match := CREATION_PATTERN.search(result.stderr):
        moment = datetime.fromisoformat(match.group(1).replace(" ", "T"))
        if match.group(3):
            moment = moment.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        if moment.year >= MIN_YEAR:
            created = moment
    return duration, created


def from_filename(path):
    match = FILENAME_PATTERN.search(Path(path).stem)
    if not match:
        return None
    try:
        return datetime(*map(int, match.groups()))
    except ValueError:
        return None


def frame_duration(path):
    capture = cv2.VideoCapture(str(path))
    try:
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        fps = capture.get(cv2.CAP_PROP_FPS)
        return frames / fps if frames > 0 and fps > 0 else None
    finally:
        capture.release()


def detect_start(path):
    duration, created = probe(path)
    duration = duration or frame_duration(path)
    named = from_filename(path)
    if named:
        return named, "file name", duration
    if created:
        return created, "video metadata", duration
    modified = datetime.fromtimestamp(Path(path).stat().st_mtime)
    if duration:
        return datetime.fromtimestamp(modified.timestamp() - duration), "file modified time − duration", duration
    return modified, "file modified time", duration
