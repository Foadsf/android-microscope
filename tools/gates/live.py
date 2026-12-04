#!/usr/bin/env python3
"""Gate G-LIVE (docs/GATES.md): live-view frame rate and exposure-to-display latency on the phone.

Runs the app for --seconds with its live-view log on (gl/LiveLog.kt), samples SurfaceFlinger's per-frame present
fences for the app's SurfaceView every 1.5 s (`dumpsys SurfaceFlinger --latency`, which keeps the last 127 frames),
pulls the app's CSV and joins the two:

  latency = actual present time (SurfaceFlinger, CLOCK_MONOTONIC)
            - start of exposure (camera SENSOR_TIMESTAMP, CLOCK_BOOTTIME, moved to MONOTONIC with the app's offset)

Thresholds are those fixed in docs/GATES.md; this script only reads them. Writes <out>/result.json, the raw CSV,
the SurfaceFlinger samples and a joined per-frame table.

    python tools/gates/live.py --serial <adb-serial> --package io.github.foadsf.microscope.bench --out docs/evidence/G-LIVE/<run>
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

GATE = {"rate_fps_median_min": 29.0, "interval_ms_p95_max": 40.0, "latency_ms_median_max": 70.0,
        "latency_ms_p95_max": 100.0}
PENDING = (1 << 63) - 1


def adb(serial: str, *args: str, check: bool = True) -> str:
    r = subprocess.run(["adb", "-s", serial, *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def find_layer(serial: str, package: str) -> str | None:
    for line in adb(serial, "shell", "dumpsys SurfaceFlinger --list").splitlines():
        if line.startswith("SurfaceView[" + package) and "Background" not in line:
            return line.strip()
    return None


def sf_sample(serial: str, layer: str) -> list[tuple[int, int, int]]:
    out = adb(serial, "shell", f"dumpsys SurfaceFlinger --latency '{layer}'")
    rows = []
    for line in out.splitlines()[1:]:
        p = line.split()
        if len(p) == 3 and all(x.lstrip("-").isdigit() for x in p):
            d, a, r = (int(x) for x in p)
            if d and a and a != PENDING:
                rows.append((d, a, r))
    return rows


def pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    if not s:
        return float("nan")
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serial", required=True)
    ap.add_argument("--package", default="io.github.foadsf.microscope.bench")
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--settle", type=float, default=4.0, help="seconds after launch before the log window counts")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    s, pkg = a.serial, a.package
    files = f"/sdcard/Android/data/{pkg}/files/bench"
    adb(s, "shell", f"rm -f {files}/live_*.csv", check=False)
    adb(s, "shell", f"am force-stop {pkg}")
    adb(s, "shell", "input keyevent KEYCODE_WAKEUP")
    total = int(a.seconds + a.settle + 2)
    adb(s, "shell", f"am start -W -n {pkg}/io.github.foadsf.microscope.MainActivity --ei live_log_s {total}")
    layer = None
    t0 = time.time()
    while layer is None and time.time() - t0 < 10:
        time.sleep(0.5)
        layer = find_layer(s, pkg)
    if layer is None:
        print("no SurfaceView layer found", file=sys.stderr)
        return 3
    sf: dict[int, tuple[int, int, int]] = {}
    while time.time() - t0 < total + 1:
        for row in sf_sample(s, layer):
            sf[row[2]] = row  # key: frame-ready time, unique per frame
        time.sleep(1.5)
    time.sleep(2.0)
    listing = adb(s, "shell", f"ls {files}", check=False).split()
    csvs = sorted(x for x in listing if x.startswith("live_"))
    if not csvs:
        print("app wrote no live log", file=sys.stderr)
        return 3
    local = out / csvs[-1]
    adb(s, "pull", f"{files}/{csvs[-1]}", str(local))
    header = local.read_text(encoding="utf-8").splitlines()[0]
    meta = dict(kv.split("=") for kv in header.lstrip("# ").replace("boottime_minus_monotonic_ns_start", "off0")
                .replace("end", "off1").split())
    off = (int(meta["off0"]) + int(meta["off1"])) // 2
    start_mono = int(meta["start_mono_ns"])
    cams, draws = [], []
    with local.open(encoding="utf-8") as f:
        for r in csv.DictReader(line for line in f if not line.startswith("#")):
            (cams if r["kind"] == "cam" else draws).append((int(r["sensor_ts_ns"]), int(r["value_ns"])))
    win0 = start_mono + int(a.settle * 1e9)
    win1 = win0 + a.seconds * 1_000_000_000
    # Join each draw to the first SurfaceFlinger frame queued after it started (one-to-one, in order).
    frames = sorted(sf.values(), key=lambda r: r[0])
    joined = []
    j = 0
    for ts, t_draw in draws:
        while j < len(frames) and frames[j][0] < t_draw:
            j += 1
        if j < len(frames) and frames[j][0] - t_draw < 30_000_000:
            d, act, rdy = frames[j]
            j += 1
            if win0 <= t_draw < win1:
                joined.append({"sensor_mono_ns": ts - off, "draw_ns": t_draw, "queued_ns": d, "present_ns": act,
                               "latency_ms": (act - (ts - off)) / 1e6})
    draws_in = [t for _, t in draws if win0 <= t < win1]
    cams_in = [ts - off for ts, _ in cams if win0 <= ts - off < win1]
    with (out / "frames.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(joined[0]) if joined else ["none"])
        w.writeheader()
        w.writerows(joined)
    (out / "surfaceflinger.json").write_text(json.dumps({"layer": layer.split("#")[0], "frames": frames}), "utf-8")
    present = sorted(r["present_ns"] for r in joined)
    intervals = [(b - c) / 1e6 for c, b in zip(present, present[1:])]
    per_sec = [sum(1 for t in present if win0 + i * 1e9 <= t < win0 + (i + 1) * 1e9) for i in range(a.seconds)]
    lat = [r["latency_ms"] for r in joined]
    cam_iv = [(b - c) / 1e6 for c, b in zip(sorted(cams_in), sorted(cams_in)[1:])]
    v = {
        "camera_fps": round(len(cams_in) / a.seconds, 2),
        "camera_interval_ms_median": round(pct(cam_iv, 0.5), 2),
        "drawn_fps": round(len(draws_in) / a.seconds, 2),
        "matched_frames": len(joined),
        "match_fraction": round(len(joined) / max(1, len(draws_in)), 3),
        "rate_fps_median": statistics.median(per_sec) if per_sec else 0,
        "interval_ms_p95": round(pct(intervals, 0.95), 2),
        "latency_ms_median": round(pct(lat, 0.5), 2),
        "latency_ms_p95": round(pct(lat, 0.95), 2),
        "latency_ms_min": round(min(lat), 2) if lat else None,
    }
    checks = {
        "G-LIVE-1": v["rate_fps_median"] >= GATE["rate_fps_median_min"] and v["interval_ms_p95"] <= GATE["interval_ms_p95_max"],
        "G-LIVE-2": v["latency_ms_median"] <= GATE["latency_ms_median_max"] and v["latency_ms_p95"] <= GATE["latency_ms_p95_max"],
    }
    # Join quality: too few joined frames would make the latency numbers a sample of a sample.
    judgeable = v["match_fraction"] >= 0.8
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    result = {"gate": "G-LIVE", "thresholds": GATE, "values": v, "pass": checks if judgeable else "cannot judge",
              "commit": git, "package": pkg, "seconds": a.seconds}
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", "utf-8")
    print(json.dumps(result, indent=1))
    adb(s, "shell", f"am force-stop {pkg}")
    return 0 if judgeable and all(checks.values()) else (3 if not judgeable else 1)


if __name__ == "__main__":
    sys.exit(main())
