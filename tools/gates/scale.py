#!/usr/bin/env python3
"""Gate G-SCALE-1 scoring (docs/GATES.md) of a planar card calibration's held-out ruler.

Reads a card_planar.py result, the held-out ruler ticks (card_ruler.py), the frame size, and re-projects the ticks
onto the card plane with the fitted camera. Judges every interval whose image length is >= 200 px and whose both
ends lie in the central 80 % of the frame: |error| <= max(0.3 % of length, 1 object pixel), the object pixel being
the local card-plane size of one image pixel at the interval's midpoint.

    python tools/gates/scale.py --cal planar.json --ticks mm.json --width 4032 --height 3024 --out result.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "calib"))
from card_planar import unproject_to_plane  # noqa: E402

REL, MIN_PX, CENTRAL = 0.003, 200.0, 0.80


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cal", required=True)
    ap.add_argument("--ticks", required=True)
    ap.add_argument("--width", type=int, default=4032)
    ap.add_argument("--height", type=int, default=3024)
    ap.add_argument("--out")
    a = ap.parse_args()
    cal = json.load(open(a.cal))
    if "params" not in cal:
        print("calibration has no 'params' (re-run card_planar.py)", file=sys.stderr)
        return 3
    p = np.array(cal["params"])
    ticks = json.load(open(a.ticks))["ticks"]
    t = np.array([q["mm"] for q in ticks])
    uv = np.array([[q["x"], q["y"]] for q in ticks])
    cx, cy = cal["camera"]["cx"], cal["camera"]["cy"]
    P = unproject_to_plane(p, uv, cx, cy)[:, :2]
    x0, x1 = a.width * (1 - CENTRAL) / 2, a.width * (1 + CENTRAL) / 2
    y0, y1 = a.height * (1 - CENTRAL) / 2, a.height * (1 + CENTRAL) / 2
    inside = (uv[:, 0] >= x0) & (uv[:, 0] <= x1) & (uv[:, 1] >= y0) & (uv[:, 1] <= y1)
    # Local object pixel: card distance between a tick and the same tick moved one image pixel along the ruler.
    d_img = np.gradient(uv, axis=0)
    unit = d_img / np.linalg.norm(d_img, axis=1, keepdims=True)
    P1 = unproject_to_plane(p, uv + unit, cx, cy)[:, :2]
    obj_px_mm = np.linalg.norm(P1 - P, axis=1)
    rows = []
    for i in range(len(t)):
        for j in range(i + 1, len(t)):
            if not (inside[i] and inside[j]):
                continue
            Lpx = float(np.linalg.norm(uv[j] - uv[i]))
            if Lpx < MIN_PX:
                continue
            L = t[j] - t[i]
            err = float(np.linalg.norm(P[j] - P[i]) - L)
            tol = max(REL * L, float(obj_px_mm[(i + j) // 2]))
            rows.append((L, Lpx, err, tol))
    r = np.array(rows)
    passed = np.abs(r[:, 2]) <= r[:, 3]
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    res = {
        "gate": "G-SCALE-1 (partial: one axis, card ruler, tool measurement)",
        "thresholds": {"rel": REL, "min_interval_px": MIN_PX, "central_fraction": CENTRAL, "or_one_object_pixel": True},
        "values": {"intervals": int(len(r)), "passed": int(passed.sum()), "pass_fraction": float(passed.mean()),
                   "worst_error_um": float(np.max(np.abs(r[:, 2])) * 1000),
                   "worst_ratio_to_tolerance": float(np.max(np.abs(r[:, 2]) / r[:, 3])),
                   "ticks_inside_central": int(inside.sum()), "object_pixel_um_range":
                       [float(obj_px_mm[inside].min() * 1000), float(obj_px_mm[inside].max() * 1000)]},
        "pass": bool(passed.all()),
        "commit": git,
    }
    js = json.dumps(res, indent=1)
    if a.out:
        Path(a.out).write_text(js + "\n", encoding="utf-8")
    print(js)
    return 0 if passed.all() else 1


if __name__ == "__main__":
    sys.exit(main())
