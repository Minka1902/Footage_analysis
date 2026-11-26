import glob
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import cv2

USB = "usb"
RTSP = "rtsp"
FILE = "file"
cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)


def local_backend():
    if sys.platform.startswith("win"):
        return cv2.CAP_DSHOW
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    if sys.platform.startswith("linux"):
        return cv2.CAP_V4L2
    return cv2.CAP_ANY


def local_indices(max_index):
    if sys.platform.startswith("linux"):
        nodes = glob.glob("/dev/video*")
        return sorted(int(match.group(1)) for node in nodes if (match := re.search(r"video(\d+)$", node)))
    return list(range(max_index + 1))


def open_capture(source, timeout_ms):
    if source["kind"] == USB:
        return cv2.VideoCapture(int(source["value"]), local_backend())
    params = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms, cv2.CAP_PROP_READ_TIMEOUT_MSEC, timeout_ms]
    if source["kind"] == FILE:
        params += [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY]
    return cv2.VideoCapture(str(source["value"]), cv2.CAP_FFMPEG, params)


def try_source(source, timeout_ms):
    capture = open_capture(source, timeout_ms)
    try:
        if not capture.isOpened():
            return None
        ok, frame = capture.read()
        if not ok or frame is None:
            return None
        return {**source, "width": frame.shape[1], "height": frame.shape[0]}
    finally:
        capture.release()


def find_cameras(global_config):
    timeout = global_config["probe_timeout_ms"]
    network = [
        {"kind": RTSP, "value": camera["url"], "name": camera.get("name") or camera["url"]}
        for camera in global_config["cameras"]
    ]
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(network)))) as pool:
        remote = pool.map(lambda candidate: try_source(candidate, timeout), network)
        local = [
            try_source({"kind": USB, "value": index, "name": f"USB camera {index}"}, timeout)
            for index in local_indices(global_config["probe_max_index"])
        ]
        found = local + list(remote)
    return [camera for camera in found if camera]
