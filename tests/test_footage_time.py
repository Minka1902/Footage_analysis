from datetime import datetime

import pytest

from footage_analysis.footage_time import from_filename


@pytest.mark.parametrize(
    "name, expected",
    [
        ("cam1_20261125_221530.mp4", datetime(2026, 11, 25, 22, 15, 30)),
        ("20261125T221530.mkv", datetime(2026, 11, 25, 22, 15, 30)),
        ("NVR-2026-11-25_22-15-30-ch02.avi", datetime(2026, 11, 25, 22, 15, 30)),
        ("20261125221530.mp4", datetime(2026, 11, 25, 22, 15, 30)),
        ("clip.mp4", None),
        ("20261345_221530.mp4", None),
        ("x120261125221530.mp4", None),
    ],
)
def test_from_filename(name, expected):
    assert from_filename(name) == expected
