import copy
import json
import os
import re
from pathlib import Path

HOME = Path(os.environ.get("FOOTAGE_ANALYSIS_HOME", Path.cwd()))
CONFIG_PATH = HOME / "config.json"
PROFILES_DIR = HOME / "profiles"
OUTPUT_DIR = HOME / "output"

GLOBAL_DEFAULTS = {
    "cameras": [],
    "probe_max_index": 4,
    "probe_timeout_ms": 4000,
}

PROFILE_DEFAULTS = {
    "name": "",
    "source": None,
    "zones": [],
    "classes": ["person"],
    "ignore_times": [],
    "arm_delay_s": 0,
    "detection": {
        "model": "yolo11n.pt",
        "device": "auto",
        "imgsz": 640,
        "confidence": 0.4,
        "analysis_fps": 10,
        "min_dwell_s": 0.5,
        "min_box_area": 0.002,
        "heartbeat_s": 2.0,
        "flicker_s": 1.0,
    },
    "motion": {
        "width": 320,
        "history": 500,
        "var_threshold": 25,
        "min_area": 0.0015,
    },
    "tamper": {
        "covered": True,
        "moved": True,
        "offline": True,
        "check_interval_s": 1.0,
        "covered_std": 8.0,
        "covered_detail": 30.0,
        "covered_s": 3.0,
        "moved_overlap": 0.35,
        "moved_s": 5.0,
        "reference_refresh_s": 600.0,
        "offline_s": 5.0,
    },
    "footage": {
        "gap_s": 2.0,
    },
    "recording": {
        "pre_roll_s": 5.0,
        "post_roll_s": 3.0,
        "event_gap_s": 3.0,
        "max_clip_s": 120.0,
        "clip_width": 1280,
        "crf": 28,
        "snapshot_quality": 85,
    },
    "summary": {
        "time": "00:00",
        "retention_days": 30,
    },
}

NAME_PATTERN = re.compile(r"[^A-Za-z0-9_-]+")


def deep_merge(base, override):
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def safe_name(name):
    return NAME_PATTERN.sub("-", name.strip()).strip("-") or "default"


def load_global():
    if not CONFIG_PATH.exists():
        return copy.deepcopy(GLOBAL_DEFAULTS)
    return deep_merge(GLOBAL_DEFAULTS, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))


def save_global(config):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")


def profile_path(name):
    return PROFILES_DIR / f"{safe_name(name)}.json"


def new_profile(name, source):
    return deep_merge(PROFILE_DEFAULTS, {"name": safe_name(name), "source": source})


def load_profile(name):
    path = profile_path(name)
    if not path.exists():
        raise FileNotFoundError(f"No saved setup named '{name}' in {PROFILES_DIR}")
    return deep_merge(PROFILE_DEFAULTS, json.loads(path.read_text(encoding="utf-8")))


def save_profile(profile):
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    path = profile_path(profile["name"])
    path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return path


def list_profiles():
    if not PROFILES_DIR.exists():
        return []
    return [load_profile(path.stem) for path in sorted(PROFILES_DIR.glob("*.json"))]


def output_root(profile_name):
    path = OUTPUT_DIR / safe_name(profile_name)
    path.mkdir(parents=True, exist_ok=True)
    return path
