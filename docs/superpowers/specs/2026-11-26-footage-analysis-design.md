# Security footage breach analyzer: design and plan

## Context
The repo `Footage_analysis` is empty, so this starts from scratch. You want one script that:
- uses a connected camera (USB/built-in or RTSP) for **live** analysis, and if no camera is connected, asks for a **footage path** (a file or a folder);
- runs a **secure-state setup** questionnaire: draw detection and ignore zones, ignore times, object classes, camera-tamper alerts, footage start time, and saved setups that can be reused;
- raises a **breach** when a person, vehicle or animal (whichever classes you chose) goes into a detection zone outside the ignore times;
- writes a **24-hour summary**: an HTML report plus a highlight video.

Your choices so far: one camera per run, motion-gated YOLO, a snapshot plus a pre-roll clip for each breach, an HTML report plus a highlight MP4, and it should run on Windows, Linux PCs/servers and Raspberry Pi/Jetson.

**Anti-goals:**
- A report that says "0 breaches" for a period the system wasn't watching. Every report shows the **analyzed coverage** and any gaps.
- Zones that silently stop meaning anything after the camera is moved. The tamper alert catches this.

## Approach (picked: motion-gated YOLO)
- **Motion gate:** MOG2 background subtraction on a 320px gray frame, masked to (detection zones − ignore zones). It runs on every analyzed frame and costs almost nothing.
- **Detector:** YOLO11n with ByteTrack tracking (`ultralytics`). It runs only when (a) there is motion in a zone, (b) a track is active, or (c) a 2 s heartbeat comes due. (b) keeps tracking someone who stops moving inside a zone, after MOG2 has absorbed them into the background. (c) catches very slow movers. The `classes=` filter is passed into YOLO, so post-processing skips the classes you didn't select.
- Not chosen: YOLO on every frame (5-10× the CPU) and motion-only (can't tell a person from a shadow).
- Note: Ultralytics is AGPL-3.0. That's fine for personal or internal use; selling or distributing the tool needs their license.

## Structure (one component per file; constants → helpers → public API; entry point last)
```
footage_analysis/
  __main__.py       entry: python -m footage_analysis [run|summarize] [--source ...] [--profile ...] [--no-display]
  cli.py            argparse; decides between live/footage (CLI flag > camera probe > path prompt)
  config.py         DEFAULTS dict, paths, load/save global config + profiles (JSON, zones normalized 0..1)
  camera_probe.py   concurrent probe: /dev/video* (Linux) or indices 0..N (Win: CAP_DSHOW) + RTSP URLs from config,
                    with CAP_PROP_OPEN/READ_TIMEOUT_MSEC so a dead RTSP can't hang the probe
  frame_source.py   LiveSource (reader thread keeps the latest frame, reconnects with backoff, offline/restored events)
                    FileSource (grab() to skip down to analysis_fps, retrieve() only analyzed frames, HW-accel decode,
                    folder = playlist sorted by start time, gaps between files → footage_gap event)
  footage_time.py   footage start time: ffprobe creation_time → filename pattern (YYYYMMDD[_-T]HHMMSS) → mtime − duration
  wizard.py         terminal questionnaire (below)
  zone_editor.py    OpenCV polygon editor; headless fallback = saves reference.jpg + accepts "x,y x,y ..." text
  zones.py          builds one uint32 label mask (bit per zone) at analysis res → O(1) zone lookup per detection
  schedule.py       ignore-time windows (days, start, end, optional zone list; overnight windows like 22:00-06:00)
  motion_gate.py    MOG2 + morphology on masked downscaled frame → bool
  detector.py       YOLO wrapper, device auto (cuda/cpu), COCO class groups person/vehicle/animal
  tamper.py         once per second on 160px gray: covered/blinded (low std-dev ≥3 s), moved (edge overlap vs
                    rolling reference < threshold ≥5 s; reference refreshes every 10 min while calm → handles day/night)
  breach_rules.py   anchor = box bottom-centre; drop if in ignore zone; dwell per (track, zone) ≥ min_dwell_s;
                    incident per zone (opens on first qualifying object, tracks max count + classes, closes after
                    event_gap_s empty) → robust to track-ID switches, no duplicate counting
  event_store.py    SQLite (WAL): runs, events, clips tables
  recorder.py       pre-roll ring buffer → ffmpeg (libx264 ultrafast, yuv420p) via stdin; constant-fps by
                    timestamp (dup/skip frames) so live clips play at real speed; one clip shared by overlapping
                    incidents; post-roll; JPEG snapshot at trigger. ffmpeg = PATH or imageio-ffmpeg bundled binary
  annotate.py       zone outlines, boxes (white outside / yellow dwelling / red breach), HUD (time, ARMED/IGNORED/TAMPER)
  analyzer.py       main loop wiring all of the above; daily summary trigger in a background thread; retention cleanup
  summary.py        aggregates a window → report.html (string.Template) + highlights.mp4 (concat -c copy when all
                    clips share w/h/fps, otherwise re-encode)
  templates/report.html
tests/              pytest for schedule, zones, breach_rules, footage_time, tamper, summary aggregation, recorder timing
requirements.txt    opencv-python, ultralytics, numpy, imageio-ffmpeg (+ pytest for dev)
README.md           install per platform, Pi/Jetson model export, usage
docs/superpowers/specs/2026-11-26-footage-analysis-design.md   (this design, committed)
```

## Run flow
1. `python -m footage_analysis` → probe cameras.
   - **One found:** "Camera found: USB 0 (1280x720). Enter = live, or type a footage path."
   - **Several found:** pick one from a numbered list.
   - **None found:** "Footage file or folder path:". Surrounding quotes are stripped (Windows drag-and-drop adds them), and the path is validated with a re-prompt.
2. **If a saved setup matches this source:** "Use saved setup 'front-yard'? [Y/n]".
3. **Otherwise, the wizard:**
   1. Setup name.
   2. **Zone editor** on the reference frame. Live uses the current frame, and `space` refreshes it. Footage lets you step `n`/`b` ±1 min to find a daylight frame. Keys: `d` = draw detection zone, `i` = draw ignore zone, left click = add point, `Enter` = close the polygon, `u` = undo the last point, `z` = delete the last zone, `s` = save. Zone names are asked in the terminal afterwards (Enter keeps "Zone 1"…).
   3. **Object classes:** person / vehicle / animal (e.g. `1,2`), then "Same classes for all zones? [Y/n]". If no, the question is asked per zone.
   4. **Ignore times:** a loop of `days` (`all`, `mon-fri`, `sat,sun`), `start`, `end` and `zones` (Enter = all). Enter on its own finishes the loop.
   5. **Tamper alerts:** covered/blinded, moved and offline, each Y/n.
   6. **Footage only:** shows the detected start time; Enter accepts it, or you type `YYYY-MM-DD HH:MM:SS`. For a folder, the files without metadata are chained one after another from that time.
   7. The setup summary is printed and saved to `profiles/<name>.json`, and analysis starts.
4. **Live:** runs until `q` or Ctrl+C. The summary is generated every day at `summary.time` (default 00:00) for the previous 24 h, then day folders older than `retention_days` (default 30) are deleted.
   **Footage:** runs as fast as the machine allows and shows a progress line. At the end it writes one report per 24 h window, with windows aligned to `summary.time`.
5. `python -m footage_analysis summarize --profile X [--date YYYY-MM-DD | --from ... --to ...]` gives an on-demand report.

**Settings kept in the profile JSON but not asked by the wizard** (you didn't pick "false-alarm tuning"):
- `confidence` 0.4
- `min_dwell_s` 0.5
- `min_box_area` 0.2% of the frame
- `analysis_fps` 10
- `imgsz` 640
- `pre_roll_s` 5
- `post_roll_s` 3
- `event_gap_s` 3
- `clip_width` 1280
- `arm_delay_s` 0
- `model` path, so an NCNN or TensorRT export can be used

**During an ignore window covering every zone**, YOLO and the motion gate are skipped to save CPU. Tamper checks keep running.

## Output
```
output/<profile>/events.db
output/<profile>/<YYYY-MM-DD>/snapshots/*.jpg, clips/*.mp4, report.html, highlights.mp4
```
**Report contents:**
- range and analyzed coverage (with gaps)
- KPI tiles: breaches, by zone, by class, tamper events, busiest hour, longest incident
- hourly bar chart (inline SVG, no JS libraries)
- zone × class table
- timeline with thumbnails, each linking to its snapshot and to its clip at the right offset (`#t=`)
- tamper/offline list

## Raspberry Pi / Jetson resources (estimates from Ultralytics' published benchmarks; I can't measure these here)
| Board | Model setup | Detector time per call | Analysis FPS | Notes |
|---|---|---|---|---|
| Pi 5 8GB (4GB minimum) | YOLO11n exported to NCNN, imgsz 320 | ~40-60 ms (640: ~100 ms) | 5 | 64-bit OS required, active cooler, official 5V/5A PSU |
| Pi 4 4GB | NCNN, imgsz 320 | ~100-150 ms | 3 | Workable only because of motion gating; 24 h 1080p file ≈ several hours |
| Jetson Orin Nano 8GB | TensorRT FP16 `.engine`, imgsz 640 | ~8-15 ms | 10-15 | JetPack 6 (Python 3.10); comfortable for 1080p live |
| Jetson Nano (2019) | — | — | — | JetPack 4 is Python 3.6, so it's Docker-only; not recommended |
| Pi 3 / Zero | — | — | — | not supported (RAM, 32-bit) |

- **RAM:** about 0.8–1.2 GB for the process (torch + OpenCV + model), plus the pre-roll buffer, which is `pre_roll_s × fps × frame size` (720p, 5 s at 5 fps ≈ 70 MB).
- **Storage:** for 24/7 use, a USB3 or NVMe SSD rather than an SD card. Clips are about 0.5–2 MB per breach at 720p.
- **Model export:** a one-time step on the device. The README gives the exact `yolo export` command; `detection.model` in the profile then points at the exported model.

## Verification
1. `pytest` covers:
   - overnight and weekday ignore windows
   - zone-mask lookup with overlapping zones and ignore zones
   - the dwell → open → gap → close incident lifecycle, including a track-ID switch
   - filename timestamp parsing
   - tamper on synthetic black, shifted and day→night frames
   - constant-fps clip timing with irregular timestamps
   - summary aggregation and coverage on a seeded DB
2. **End to end in this container:** no camera and no display, so footage mode runs headless.
   - Build a synthetic MP4: a static background, with the person crop from `ultralytics/assets` walking through a drawn zone and an ignore zone, plus an ignore-time window.
   - Run it through a profile created by the wizard with piped stdin and the text zone fallback.
   - Expected result: exactly one breach for the zone, none for the ignore zone or the ignore window, plus a snapshot, a clip, report.html and highlights.mp4.
   - Check the clips with ffprobe, and render report.html with Playwright to screenshot it.
   - If the YOLO weights can't be downloaded here, I'll say so and run the e2e with a stub detector instead.
3. Live mode and the camera probe can't be fully tested here (no camera). The RTSP probe timeout will be checked against an unreachable URL.
4. Commit to `minka/admiring-cerf-4jjfpi` and push.
