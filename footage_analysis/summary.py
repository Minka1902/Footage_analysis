import html
import json
import math
import os
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from string import Template

import cv2

from .config import output_root
from .event_store import connect
from .recorder import ffmpeg_exe

TEMPLATE = Template((Path(__file__).parent / "templates" / "report.html").read_text(encoding="utf-8"))
DAY_S = 86400
GAP_MIN_S = 60
CHART_HEIGHT = 140
BAR_WIDTH = 28
EVENT_TITLES = {
    "covered": "Camera covered / blinded",
    "moved": "Camera moved",
    "offline": "Camera offline",
    "footage_gap": "Gap in footage",
}


def stamp(moment, fmt="%Y-%m-%d %H:%M:%S"):
    return datetime.fromtimestamp(moment).strftime(fmt)


def span(seconds):
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def window_start_for(moment, summary_time):
    hours, minutes = (int(part) for part in summary_time.split(":"))
    day = datetime.fromtimestamp(moment)
    anchor = day.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    if anchor > day:
        anchor -= timedelta(days=1)
    return anchor.timestamp()


def next_boundary(moment, summary_time):
    start = datetime.fromtimestamp(window_start_for(moment, summary_time))
    return (start + timedelta(days=1)).timestamp()


def daily_windows(first, last, summary_time):
    windows = []
    start = datetime.fromtimestamp(window_start_for(first, summary_time))
    while start.timestamp() <= last:
        end = start + timedelta(days=1)
        windows.append((start.timestamp(), end.timestamp()))
        start = end
    return windows


def merge_segments(segments, start, end):
    clipped = sorted((max(a, start), min(b, end)) for a, b in segments if b > start and a < end)
    merged = []
    for a, b in clipped:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def aggregate(db, start, end):
    segments = merge_segments(
        [(row["start"], row["end"]) for row in db.execute(
            "SELECT start, end FROM coverage WHERE end > ? AND start < ?", (start, end)
        )],
        start,
        end,
    )
    covered = sum(b - a for a, b in segments)
    gaps = []
    cursor = start
    for a, b in segments + [[end, end]]:
        if a - cursor >= GAP_MIN_S:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    breaches = [dict(row) for row in db.execute(
        "SELECT * FROM events WHERE kind = 'breach' AND start >= ? AND start < ? ORDER BY start", (start, end)
    )]
    for breach in breaches:
        breach["labels"] = json.loads(breach["labels"] or "{}")
        breach["duration"] = (breach["end"] or breach["start"]) - breach["start"]
    others = [dict(row) for row in db.execute(
        "SELECT * FROM events WHERE kind != 'breach' AND start < ? AND (end IS NULL OR end > ?) ORDER BY start",
        (end, start),
    )]
    buckets = [0] * max(1, math.ceil((end - start) / 3600))
    by_zone = Counter()
    by_label = Counter()
    matrix = defaultdict(Counter)
    for breach in breaches:
        buckets[min(len(buckets) - 1, int((breach["start"] - start) // 3600))] += 1
        by_zone[breach["zone"]] += 1
        for label in breach["labels"]:
            by_label[label] += 1
            matrix[breach["zone"]][label] += 1
    busiest = max(range(len(buckets)), key=buckets.__getitem__) if breaches else None
    longest = max(breaches, key=lambda breach: breach["duration"]) if breaches else None
    return {
        "start": start,
        "end": end,
        "covered": covered,
        "gaps": gaps,
        "breaches": breaches,
        "others": others,
        "buckets": buckets,
        "by_zone": by_zone,
        "by_label": by_label,
        "matrix": matrix,
        "busiest": busiest,
        "longest": longest,
    }


def relative(path, base):
    return Path(os.path.relpath(path, base)).as_posix() if path else None


def objects_text(labels):
    return ", ".join(f"{count}× {html.escape(label)}" for label, count in sorted(labels.items())) or "—"


def render_tiles(data):
    tiles = [
        ("Breaches", len(data["breaches"]), True),
        ("Tamper / offline", sum(event["kind"] in ("covered", "moved", "offline") for event in data["others"]), False),
    ]
    tiles += [(f"Zone: {html.escape(zone)}", count, False) for zone, count in data["by_zone"].most_common()]
    tiles += [(f"With {html.escape(label)}", count, False) for label, count in data["by_label"].most_common()]
    if data["busiest"] is not None:
        hour = data["start"] + data["busiest"] * 3600
        tiles.append(("Busiest hour", stamp(hour, "%H:00"), False))
    if data["longest"] is not None:
        tiles.append(("Longest incident", span(data["longest"]["duration"]), False))
    return "".join(
        f'<div class="tile{" alert" if alert and value else ""}"><b>{value}</b><span>{label}</span></div>'
        for label, value, alert in tiles
    )


def render_chart(data):
    buckets = data["buckets"]
    peak = max(buckets) or 1
    width = len(buckets) * BAR_WIDTH + 30
    bars = []
    for index, count in enumerate(buckets):
        x = 30 + index * BAR_WIDTH
        height = round(count / peak * (CHART_HEIGHT - 30))
        y = CHART_HEIGHT - 18 - height
        label = stamp(data["start"] + index * 3600, "%H")
        bars.append(
            f'<rect class="bar" x="{x + 3}" y="{y}" width="{BAR_WIDTH - 6}" height="{height}" rx="2">'
            f"<title>{label}:00 — {count} breach(es)</title></rect>"
            f'<text x="{x + BAR_WIDTH / 2}" y="{CHART_HEIGHT - 4}" text-anchor="middle">{label}</text>'
        )
        if count:
            bars.append(f'<text x="{x + BAR_WIDTH / 2}" y="{y - 4}" text-anchor="middle">{count}</text>')
    return (
        f'<svg viewBox="0 0 {width} {CHART_HEIGHT}" width="{width}" height="{CHART_HEIGHT}" role="img" '
        f'aria-label="Breaches per hour">{"".join(bars)}</svg>'
    )


def render_matrix(data):
    if not data["breaches"]:
        return '<p class="empty">No breaches.</p>'
    labels = sorted(data["by_label"])
    head = "".join(f"<th>{html.escape(label)}</th>" for label in labels)
    rows = "".join(
        f"<tr><td>{html.escape(zone)}</td>"
        + "".join(f"<td>{data['matrix'][zone][label] or ''}</td>" for label in labels)
        + f"<td><b>{total}</b></td></tr>"
        for zone, total in data["by_zone"].most_common()
    )
    return f"<table><tr><th>Zone</th>{head}<th>Total</th></tr>{rows}</table>"


def render_timeline(data, base):
    if not data["breaches"]:
        return '<p class="empty">No breaches in this period.</p>'
    rows = []
    for breach in data["breaches"]:
        snapshot = relative(breach["snapshot"], base)
        clip = relative(breach["clip"], base)
        thumb = f'<a href="{snapshot}"><img src="{snapshot}" alt="" loading="lazy"></a>' if snapshot else ""
        offset = max(0.0, breach["start"] - (breach["clip_start"] or breach["start"]))
        clip_link = f'<a href="{clip}#t={offset:.1f}">clip</a>' if clip else "—"
        rows.append(
            f'<tr><td class="thumb">{thumb}</td><td>{stamp(breach["start"])}</td><td>{html.escape(breach["zone"])}</td>'
            f'<td>{objects_text(breach["labels"])}</td><td>{span(breach["duration"])}</td>'
            f'<td>{(breach["confidence"] or 0):.2f}</td><td>{clip_link}</td></tr>'
        )
    return (
        "<table><tr><th></th><th>Time</th><th>Zone</th><th>Objects</th><th>Duration</th><th>Conf.</th><th></th></tr>"
        + "".join(rows)
        + "</table>"
    )


def render_others(data, base):
    if not data["others"]:
        return '<p class="empty">None.</p>'
    rows = []
    for event in data["others"]:
        end = stamp(event["end"]) if event["end"] else "ongoing"
        snapshot = relative(event["snapshot"], base)
        link = f'<a href="{snapshot}">snapshot</a>' if snapshot else ""
        duration = span(event["end"] - event["start"]) if event["end"] else ""
        rows.append(
            f'<tr><td class="tamper">{EVENT_TITLES.get(event["kind"], event["kind"])}</td>'
            f'<td>{stamp(event["start"])}</td><td>{end}</td><td>{duration}</td><td>{link}</td></tr>'
        )
    return "<table><tr><th>Event</th><th>From</th><th>To</th><th>Duration</th><th></th></tr>" + "".join(rows) + "</table>"


def render_report(data, title, base, highlights):
    length = data["end"] - data["start"]
    gaps = "".join(f"<li>{stamp(a)} → {stamp(b)} ({span(b - a)})</li>" for a, b in data["gaps"])
    highlight_html = (
        f'<h2>Highlights</h2><div class="card"><video src="{highlights}" controls preload="metadata" '
        f'style="width:100%;border-radius:6px"></video></div>'
        if highlights
        else ""
    )
    return TEMPLATE.substitute(
        title=html.escape(title),
        range=f"{stamp(data['start'], '%Y-%m-%d %H:%M')} → {stamp(data['end'], '%Y-%m-%d %H:%M')}",
        tiles=render_tiles(data),
        coverage_text=f"Analyzed <b>{span(data['covered'])}</b> of {span(length)} "
        f"({data['covered'] / length * 100:.1f}%). Breach counts only cover the analyzed time.",
        coverage_pct=f"{data['covered'] / length * 100:.1f}",
        gaps=f"<p>Not analyzed:</p><ul>{gaps}</ul>" if gaps else "",
        chart=render_chart(data),
        matrix=render_matrix(data),
        timeline=render_timeline(data, base),
        tamper=render_others(data, base),
        highlights=highlight_html,
    )


def clip_info(path):
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened() or capture.get(cv2.CAP_PROP_FRAME_COUNT) <= 0:
            return None
        return (
            int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            round(capture.get(cv2.CAP_PROP_FPS), 3),
        )
    finally:
        capture.release()


def build_highlights(breaches, target):
    clips = []
    for breach in sorted(breaches, key=lambda breach: breach["clip_start"] or 0):
        if breach["clip"] and breach["clip"] not in (clip for clip, _ in clips) and Path(breach["clip"]).exists():
            info = clip_info(breach["clip"])
            if info:
                clips.append((breach["clip"], info))
    if not clips:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as listing:
        for clip, _ in clips:
            listing.write("file '" + Path(clip).resolve().as_posix().replace("'", r"'\''") + "'\n")
    width, height, fps = clips[0][1]
    if all(info == clips[0][1] for _, info in clips):
        codec = ["-c", "copy"]
    else:
        codec = [
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1",
            "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
        ]
    try:
        subprocess.run(
            [ffmpeg_exe(), "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name, *codec,
             "-movflags", "+faststart", str(target)],
            check=True,
        )
    finally:
        os.unlink(listing.name)
    return target


def report_dir(profile_name, start, end, summary_time):
    root = output_root(profile_name)
    if window_start_for(start, summary_time) == start and next_boundary(start, summary_time) == end:
        return root / stamp(start, "%Y-%m-%d")
    return root / "reports" / f"{stamp(start, '%Y-%m-%d_%H%M')}_{stamp(end, '%Y-%m-%d_%H%M')}"


def generate(profile, start, end):
    root = output_root(profile["name"])
    target = report_dir(profile["name"], start, end, profile["summary"]["time"])
    target.mkdir(parents=True, exist_ok=True)
    db = connect(root / "events.db")
    try:
        data = aggregate(db, start, end)
    finally:
        db.close()
    highlights = build_highlights(data["breaches"], target / "highlights.mp4")
    title = f"{profile['name']}: security summary"
    report = target / "report.html"
    report.write_text(render_report(data, title, target, "highlights.mp4" if highlights else None), encoding="utf-8")
    return report, data


def apply_retention(profile, now):
    days = profile["summary"]["retention_days"]
    if not days:
        return
    root = output_root(profile["name"])
    cutoff = now - days * DAY_S
    cutoff_day = stamp(cutoff, "%Y-%m-%d")
    for folder in root.iterdir():
        if folder.is_dir() and len(folder.name) == 10 and folder.name[4] == "-" and folder.name < cutoff_day:
            shutil.rmtree(folder, ignore_errors=True)
    db = connect(root / "events.db")
    try:
        db.execute("DELETE FROM events WHERE start < ?", (window_start_for(cutoff, "00:00"),))
        db.execute("DELETE FROM coverage WHERE end < ?", (window_start_for(cutoff, "00:00"),))
        db.commit()
    finally:
        db.close()
