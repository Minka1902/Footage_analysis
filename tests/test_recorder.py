import cv2
import numpy as np

from footage_analysis.config import PROFILE_DEFAULTS
from footage_analysis.recorder import Recorder


def test_clip_is_constant_fps_with_preroll(tmp_path):
    settings = {**PROFILE_DEFAULTS["recording"], "pre_roll_s": 1.0, "post_roll_s": 1.0}
    finished = []
    recorder = Recorder(
        settings, 10, 320, 240,
        lambda moment, kind, name: tmp_path / name,
        lambda ids, path, start: finished.append((ids, path, start)),
    )
    frame = np.zeros((240, 320, 3), np.uint8)
    times = [0.0, 0.1, 0.2, 0.5, 1.0, 1.05, 1.1, 1.4, 2.0, 2.3, 2.6, 3.0, 3.2]
    for moment in times:
        if moment == 1.0:
            recorder.start(moment, 42, "Yard")
        recorder.push(moment, frame)
    recorder.drain()
    assert len(finished) == 1
    ids, path, start = finished[0]
    assert ids == [42] and start == 0.0
    capture = cv2.VideoCapture(path)
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    capture.release()
    assert frames == round((2.0 - 0.0) * 10) + 1
