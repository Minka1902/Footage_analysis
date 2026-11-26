# Footage analysis

Security-camera breach detection for live cameras or recorded footage, with a 24-hour summary report.

1. **Start-up**: probes USB/built-in cameras and saved RTSP cameras. If one answers → live mode, otherwise asks for a footage file or folder.
2. **Secure-state setup** (once per camera, saved under `profiles/`): draw detection and ignore zones, choose objects (person / vehicle / animal, per zone if wanted), ignore times, tamper alerts.
3. **Analysis**: motion-gated YOLO11n + ByteTrack. A breach is a chosen object whose feet (bottom-centre of its box) stay inside a detection zone for `min_dwell_s`, outside ignore zones and ignore times. One breach per zone visit — it ends after `event_gap_s` with the zone empty.
4. **Per breach**: annotated snapshot + MP4 clip with 5 s pre-roll.
5. **Summary**: `report.html` + `highlights.mp4` per 24 h window (live: daily at `summary.time`; footage: at the end of the run).

## Install

Python 3.10+.

```bash
pip install -r requirements.txt
```

On Linux servers without a screen use `opencv-python-headless` instead of `opencv-python` (setup then uses the text zone entry, see below). The YOLO weights (`yolo11n.pt`, 5 MB) download on first run.

## Use

```bash
python -m footage_analysis                     # probe cameras → live, or ask for a footage path
python -m footage_analysis --source 0          # USB camera 0
python -m footage_analysis --source rtsp://user:pass@192.168.1.20:554/stream1
python -m footage_analysis --source "D:\exports\front_20261125_080000.mp4"   # file or folder
python -m footage_analysis --profile front-yard --no-display
python -m footage_analysis --new-setup         # ignore saved setups
python -m footage_analysis add-camera rtsp://192.168.1.20:554/stream1 --name gate
python -m footage_analysis summarize --profile front-yard --date 2026-11-25
python -m footage_analysis summarize --profile front-yard --from "2026-11-25 08:00" --to "2026-11-25 20:00"
```

### Zone editor keys

| Key | Action |
|---|---|
| `d` / `i` | draw a detection / ignore zone |
| left click | add point |
| `Enter` | close the zone (3+ points) |
| `u` / `z` | undo point / delete last zone |
| `space` (live) | refresh the frame |
| `n` / `b` (footage) | jump forward / back 1 minute |
| `s` / `Esc` | save / cancel |

Without a display, `reference.jpg` is written with a 10 % grid and zones are typed as percentages: `10,50 40,50 40,95 10,95`.

While analyzing: `q` stops, `r` resets the tamper reference (after you deliberately re-aim the camera).

### Footage time

Ignore times and the report need real clock time. The start is read from the file name (`20261125_221530`, `2026-11-25_22-15-30`, `20261125T221530`), then video metadata, then file time; you confirm or correct it. In a folder, files with a time in their name keep it, the rest are chained after the previous file; gaps between files are shown as "not analyzed" in the report.

## Output

```
output/<setup>/events.db
output/<setup>/<YYYY-MM-DD>/snapshots/*.jpg
output/<setup>/<YYYY-MM-DD>/clips/*.mp4
output/<setup>/<YYYY-MM-DD>/report.html, highlights.mp4       # standard 24 h window
output/<setup>/reports/<from>_<to>/report.html                  # custom range / partial day
```

The report shows **analyzed coverage** first: breach counts only cover time that was actually analyzed. Live mode deletes day folders older than `summary.retention_days` (default 30).

## Tuning (`profiles/<setup>.json`)

| Key | Default | Meaning |
|---|---|---|
| `detection.confidence` | 0.4 | YOLO confidence threshold |
| `detection.min_dwell_s` | 0.5 | time inside a zone before it counts |
| `detection.min_box_area` | 0.002 | ignore boxes smaller than this share of the frame |
| `detection.analysis_fps` | 10 | frames analyzed per second |
| `detection.imgsz` | 640 | YOLO input size (320 on a Pi) |
| `detection.model` | `yolo11n.pt` | weights or exported model (NCNN folder, `.engine`) |
| `detection.device` | `auto` | `cpu`, `0` (CUDA), … |
| `detection.heartbeat_s` | 2 | run YOLO at least this often even without motion |
| `recording.pre_roll_s` / `post_roll_s` | 5 / 3 | clip padding |
| `recording.event_gap_s` | 3 | empty-zone time that ends a breach |
| `recording.max_clip_s` | 120 | longest clip per breach |
| `recording.clip_width` | 1280 | clip resolution |
| `tamper.covered_s` / `moved_s` | 3 / 5 | how long before a tamper alert |
| `summary.time` | `00:00` | when the daily window starts |
| `arm_delay_s` | 0 | seconds after start before breaches count |

Network cameras live in `config.json` (`add-camera` writes it). Set `FOOTAGE_ANALYSIS_HOME` to keep `config.json`, `profiles/` and `output/` somewhere other than the current folder.

## Raspberry Pi / Jetson

Estimates from Ultralytics' published benchmarks, not measured on this project:

| Board | Model | Per detection | `analysis_fps` | Notes |
|---|---|---|---|---|
| Pi 5 8 GB (4 GB min) | NCNN, `imgsz` 320 | ~40–60 ms | 5 | 64-bit OS, active cooler, 5 V/5 A PSU |
| Pi 4 4 GB | NCNN, `imgsz` 320 | ~100–150 ms | 3 | works thanks to motion gating; 24 h of 1080p footage takes hours |
| Jetson Orin Nano 8 GB | TensorRT FP16, `imgsz` 640 | ~8–15 ms | 10–15 | JetPack 6 |
| Jetson Nano (2019), Pi 3/Zero | — | — | — | not supported |

RAM ≈ 0.8–1.2 GB for the process + pre-roll buffer (720p, 5 s at 5 fps ≈ 70 MB). Use a USB3/NVMe SSD for 24/7 recording; clips are ~0.5–2 MB each.

Export once on the device, then point `detection.model` at the result:

```bash
yolo export model=yolo11n.pt format=ncnn imgsz=320            # Pi → yolo11n_ncnn_model/
yolo export model=yolo11n.pt format=engine half=True          # Jetson → yolo11n.engine
```

Licence note: Ultralytics YOLO is AGPL-3.0 — fine for personal/internal use; selling or distributing this tool needs their commercial licence.

## Tests

```bash
pip install pytest
pytest
```
