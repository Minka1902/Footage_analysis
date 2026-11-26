import argparse
import sys
from datetime import datetime
from pathlib import Path

from .analyzer import Analyzer
from .camera_probe import FILE, RTSP, USB, find_cameras, open_capture
from .config import list_profiles, load_global, load_profile, safe_name, save_global
from .footage_time import detect_start
from .frame_source import FileSource, LiveSource, grab_frame, list_videos
from .summary import generate, next_boundary, stamp, window_start_for
from .wizard import ask, ask_yes, describe, run_wizard
from .zone_editor import has_display

WARMUP_FRAMES = 15
NAVIGATE_STEP_S = 60.0
TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def parse_time(text):
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            pass
    raise ValueError(f"'{text}' is not YYYY-MM-DD [HH:MM[:SS]]")


def clean_path(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    return Path(text).expanduser()


def source_from_text(text):
    text = text.strip()
    if text.isdigit():
        return {"kind": USB, "value": int(text), "name": f"USB camera {text}"}
    if "://" in text:
        return {"kind": RTSP, "value": text, "name": text}
    return {"kind": FILE, "value": str(clean_path(text).resolve())}


def valid_footage(source):
    path = Path(source["value"])
    if not path.exists():
        print(f"  Not found: {path}")
        return False
    if not list_videos(path):
        print(f"  No video files in: {path}")
        return False
    return True


def choose_source(global_config):
    print("Looking for cameras…")
    cameras = find_cameras(global_config)
    if cameras:
        for index, camera in enumerate(cameras, start=1):
            print(f"  {index}) {camera['name']} ({camera['width']}x{camera['height']})")
        prompt = "Enter = live on camera 1, a number to pick another camera, or a footage path: "
    else:
        print("No camera found.")
        prompt = "Footage file or folder path: "
    while True:
        answer = ask(prompt).strip()
        if not answer and cameras:
            return cameras[0]
        if answer.isdigit() and cameras and 1 <= int(answer) <= len(cameras):
            return cameras[int(answer) - 1]
        if answer:
            source = source_from_text(answer)
            if source["kind"] != FILE or valid_footage(source):
                return source


def same_source(left, right):
    return left and right and left["kind"] == right["kind"] and str(left["value"]) == str(right["value"])


def stored_source(source):
    return {key: source[key] for key in ("kind", "value", "name") if key in source}


def choose_profile(source, args):
    if args.profile:
        profile = load_profile(args.profile)
        print(describe(profile))
        return profile
    if args.new_setup:
        return None
    profiles = list_profiles()
    for profile in profiles:
        if same_source(profile["source"], source):
            print(describe(profile))
            if ask_yes(f"Use saved setup '{profile['name']}'?"):
                return profile
            return None
    if not profiles:
        return None
    print("Saved setups:")
    for index, profile in enumerate(profiles, start=1):
        print(f"  {index}) {profile['name']}")
    while True:
        answer = ask("Enter = new setup, or the number of a saved setup: ").strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(profiles):
            profile = profiles[int(answer) - 1]
            print(describe(profile))
            return profile


def live_reference(source):
    capture = open_capture(source, load_global()["probe_timeout_ms"])
    frame = None
    for _ in range(WARMUP_FRAMES):
        ok, latest = capture.read()
        if ok:
            frame = latest

    def refresh():
        ok, latest = capture.read()
        return (latest if ok else None), "frame refreshed" if ok else "camera did not return a frame"

    return frame, {"keys": {" ": refresh}, "hint": "space: refresh frame"}, capture


def footage_reference(path):
    state = {"offset": 0.0}

    def move(step):
        def handler():
            offset = max(0.0, state["offset"] + step)
            frame = grab_frame(path, offset)
            if frame is None:
                return None, "end of video"
            state["offset"] = offset
            return frame, f"at {int(offset // 60)} min"

        return handler

    navigate = {"keys": {"n": move(NAVIGATE_STEP_S), "b": move(-NAVIGATE_STEP_S)}, "hint": "n/b: forward/back 1 min"}
    return grab_frame(path), navigate


def plan_footage(path):
    videos = list_videos(path)
    detected = [(video, *detect_start(video)) for video in videos]
    first_video, first_start, how, _ = detected[0]
    print(f"\nFootage: {len(videos)} file(s). '{first_video.name}' starts {first_start:%Y-%m-%d %H:%M:%S} (from {how}).")
    while True:
        answer = ask("Enter = correct, or type the real start time (YYYY-MM-DD HH:MM:SS): ").strip()
        try:
            chosen = parse_time(answer) if answer else first_start
            break
        except ValueError as error:
            print(f"  {error}")
    delta = (chosen - first_start).total_seconds()
    files = []
    previous_end = None
    for index, (video, start, how, duration) in enumerate(detected):
        if index == 0:
            begin = chosen.timestamp()
        elif how == "file name":
            begin = start.timestamp() + delta
        else:
            begin = previous_end
        files.append({"path": str(video), "start": begin, "duration": duration})
        previous_end = begin + (duration or 0)
    return files


def build_profile(source, args, live, display):
    profile = choose_profile(source, args)
    if profile is not None:
        return profile
    reference_path = Path.cwd() / "reference.jpg"
    if live:
        frame, navigate, capture = live_reference(source)
        try:
            if frame is None:
                raise SystemExit("The camera did not return a frame for the setup.")
            default = safe_name(source["name"])
            return run_wizard(stored_source(source), frame, navigate, reference_path, True, default, display)
        finally:
            capture.release()
    first = list_videos(source["value"])[0]
    frame, navigate = footage_reference(first)
    if frame is None:
        raise SystemExit(f"Could not read a frame from {first}")
    default = safe_name(Path(source["value"]).stem)
    return run_wizard(stored_source(source), frame, navigate, reference_path, False, default, display)


def command_run(args):
    global_config = load_global()
    source = source_from_text(args.source) if args.source else choose_source(global_config)
    if source["kind"] == FILE and not valid_footage(source):
        raise SystemExit(1)
    live = source["kind"] != FILE
    display = not args.no_display and has_display()
    profile = build_profile(source, args, live, display)
    if live:
        print(f"\nLive analysis on {source.get('name', source['value'])}. Press q in the window or Ctrl+C to stop.")
        frame_source = LiveSource(
            source, profile["detection"]["analysis_fps"], global_config["probe_timeout_ms"],
            profile["tamper"]["offline_s"],
        )
    else:
        files = plan_footage(source["value"])
        print("\nAnalyzing footage…")
        frame_source = FileSource(files, profile["detection"]["analysis_fps"], profile["footage"]["gap_s"])
    run_profile = {**profile, "source": stored_source(source)}
    Analyzer(run_profile, frame_source, live, display).run()


def command_summarize(args):
    profile = load_profile(args.profile)
    summary_time = profile["summary"]["time"]
    if args.date:
        start = parse_time(f"{args.date} {summary_time}").timestamp()
        end = next_boundary(start, summary_time)
    elif args.start:
        start = parse_time(args.start).timestamp()
        end = parse_time(args.end).timestamp() if args.end else datetime.now().timestamp()
    else:
        end = window_start_for(datetime.now().timestamp(), summary_time)
        start = window_start_for(end - 1, summary_time)
    report, data = generate(profile, start, end)
    print(f"{stamp(start)} → {stamp(end)}: {len(data['breaches'])} breach(es) → {report}")


def command_add_camera(args):
    config = load_global()
    config["cameras"] = [camera for camera in config["cameras"] if camera["url"] != args.url]
    config["cameras"].append({"name": args.name or args.url, "url": args.url})
    save_global(config)
    print(f"Saved. {len(config['cameras'])} network camera(s) configured.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="footage_analysis", description="Security footage breach analyzer")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="analyze a camera or footage (default)")
    run.add_argument("--source", help="camera index, rtsp:// URL, or footage file/folder")
    run.add_argument("--profile", help="saved setup to use")
    run.add_argument("--new-setup", action="store_true", help="ignore saved setups and run the wizard")
    run.add_argument("--no-display", action="store_true", help="no preview window")
    summarize = commands.add_parser("summarize", help="write a summary report")
    summarize.add_argument("--profile", required=True)
    summarize.add_argument("--date", help="YYYY-MM-DD: the 24 h window starting that day at summary time")
    summarize.add_argument("--from", dest="start", help="YYYY-MM-DD [HH:MM]")
    summarize.add_argument("--to", dest="end", help="YYYY-MM-DD [HH:MM], default now")
    add_camera = commands.add_parser("add-camera", help="save a network camera URL for the startup probe")
    add_camera.add_argument("url")
    add_camera.add_argument("--name")
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in commands.choices and argv[0] not in ("-h", "--help"):
        argv = ["run", *argv]
    args = parser.parse_args(argv)
    handlers = {"run": command_run, "summarize": command_summarize, "add-camera": command_add_camera}
    handlers[args.command](args)
