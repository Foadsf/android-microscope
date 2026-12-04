#!/usr/bin/env python3
"""Measure a printed ruler's tick positions to sub-pixel accuracy, the truth behind the scale gates.

The ruler is a straight baseline with ticks on one side, at a known pitch (e.g. the 0-50 mm scale of the
"Microscope Micrometer Calibration Ruler" card: 101 ticks every 0.5 mm, longer every 5 and 10 mm). Steps:

1. In the region of interest, find the baseline's edge away from the ticks, column by column (largest
   intensity step), and fit a line to it by RANSAC.
2. Sample a band parallel to the baseline on the tick side, at 0.25 px steps along it, and average across
   the band. Ticks are dips in that profile; each tick's position is the dip's darkness centroid.
3. Measure each tick's length (how far the dark run extends away from the baseline), so the long ticks
   (multiples of --major) anchor the numbering: tick 0 is the long tick at --zero-side.
4. Fit position along the line against ruler coordinate with three models: linear (one scale), 1-D
   projective (scale plus perspective, from a tilted target), and projective after undistorting the tick
   points with a given radial model. Report each one's scale and RMS residual in px and in µm.

Writes JSON with every tick (index, mm, x, y, length) and the fits. numpy and Pillow only.

    python tools/calib/card_ruler.py IMAGE --roi x0 y0 x1 y1 --pitch 0.5 --count 101 --side above --out ticks.json
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np
from PIL import Image


def load_luma(path: str) -> np.ndarray:
    im = Image.open(path)
    if im.mode not in ("L", "I;16", "I"):
        im = im.convert("L")
    return np.asarray(im, dtype=np.float64)


def bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = img.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    fx = x - x0
    fy = y - y0
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy)
            + img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)


def fit_baseline(img: np.ndarray, roi: tuple[int, int, int, int], side: str, rng: np.random.Generator,
                 guess: list[float] | None = None, window: float = 25.0):
    """Line y = m x + c along the baseline edge facing away from the ticks."""
    x0, y0, x1, y1 = roi
    sub = img[y0:y1, x0:x1]
    sm = (sub[:-2] + 2 * sub[1:-1] + sub[2:]) / 4
    # Ticks above: the baseline's lower edge is dark above, bright below: a positive step downwards.
    step = sm[2:] - sm[:-2] if side == "above" else sm[:-2] - sm[2:]
    if guess:  # search only within +-window px of the guessed baseline
        gx0, gy0, gx1, gy1 = guess
        cols = np.arange(x0, x1)
        gy = gy0 + (gy1 - gy0) * (cols - gx0) / (gx1 - gx0) - (y0 + 2)
        rows = np.arange(step.shape[0])[:, None]
        step = np.where(np.abs(rows - gy[None, :]) <= window, step, -np.inf)
    ys = np.argmax(step, axis=0)
    pts = []
    for cx, cy in enumerate(ys):
        if 1 <= cy < step.shape[0] - 1:
            a, b, c = step[cy - 1, cx], step[cy, cx], step[cy + 1, cx]
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den != 0 else 0.0
            if np.isfinite(a) and np.isfinite(c):
                pts.append((x0 + cx, y0 + 2 + cy + off, b))
    p = np.array(pts)
    p = p[p[:, 2] > np.percentile(p[:, 2], 30)]
    best = None
    for _ in range(400):
        i, j = rng.choice(len(p), 2, replace=False)
        if p[i, 0] == p[j, 0]:
            continue
        m = (p[j, 1] - p[i, 1]) / (p[j, 0] - p[i, 0])
        c = p[i, 1] - m * p[i, 0]
        inl = np.abs(p[:, 1] - (m * p[:, 0] + c)) < 0.8
        if best is None or inl.sum() > best.sum():
            best = inl
    q = p[best]
    m, c = np.polyfit(q[:, 0], q[:, 1], 1)
    return float(m), float(c), int(best.sum()), len(p)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image")
    ap.add_argument("--roi", type=int, nargs=4, required=True, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--pitch", type=float, default=0.5, help="tick pitch, mm")
    ap.add_argument("--count", type=int, default=101, help="ticks expected")
    ap.add_argument("--major", type=int, default=20, help="every N-th tick is the longest (10 mm / 0.5 mm)")
    ap.add_argument("--side", choices=["above", "below"], default="above", help="tick side of the baseline")
    ap.add_argument("--guess", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"),
                    help="two points on the baseline; its edge is searched within +-25 px of that line")
    ap.add_argument("--numbering", choices=["auto", "spacing"], default="auto",
                    help="spacing: index ticks by the pitch from the zero-side end tick (tolerates missing ticks)")
    ap.add_argument("--zero-side", choices=["left", "right"], default="left")
    ap.add_argument("--band", type=float, nargs=2, default=[4.0, 9.0], help="band, px from the baseline edge")
    ap.add_argument("--distortion", type=float, nargs=5, metavar=("FX", "CX", "CY", "K1", "K2"),
                    help="radial model in this image's pixels, to undistort tick points before the last fit")
    ap.add_argument("--out")
    a = ap.parse_args()
    img = load_luma(a.image)
    rng = np.random.default_rng(0)
    m, c, n_in, n_all = fit_baseline(img, tuple(a.roi), a.side, rng, a.guess)
    x0, _, x1, _ = a.roi
    norm = math.hypot(1.0, m)
    ux, uy = 1 / norm, m / norm                     # along the line, left to right
    nx, ny = (-uy, ux) if a.side == "below" else (uy, -ux)  # towards the ticks
    if ny > 0 and a.side == "above":
        nx, ny = -nx, -ny
    s = np.arange(0, (x1 - x0) * norm, 0.25)
    bx, by = x0 + s * ux, (m * x0 + c) + s * uy
    offs = np.arange(a.band[0], a.band[1] + 1e-9, 0.5)
    prof = np.mean([bilinear(img, bx + d * nx, by + d * ny) for d in offs], axis=0)
    # Background: a running high percentile; darkness = background - profile.
    k = 64  # 16 px
    pad = np.pad(prof, k, mode="edge")
    bg = np.array([np.percentile(pad[i:i + 2 * k + 1], 85) for i in range(len(prof))])
    dark = np.clip(bg - prof, 0, None)
    thr = 0.35 * np.percentile(dark, 99)
    ticks = []
    i = 0
    while i < len(dark):
        if dark[i] > thr:
            j = i
            while j < len(dark) and dark[j] > thr:
                j += 1
            lo, hi = max(0, i - 6), min(len(dark), j + 6)
            w = dark[lo:hi]
            pos = float(np.sum(w * s[lo:hi]) / np.sum(w))
            ticks.append(pos)
            i = j
        else:
            i += 1
    # Tick lengths: how far darkness persists away from the baseline at each tick.
    lengths = []
    for pos in ticks:
        px, py = x0 + pos * ux, (m * x0 + c) + pos * uy
        ref = bilinear(img, np.array([px + 3 * ux + 6 * nx]), np.array([py + 3 * uy + 6 * ny]))[0]
        ln = 0.0
        for d in np.arange(a.band[0], 400, 0.5):
            v = bilinear(img, np.array([px + d * nx]), np.array([py + d * ny]))[0]
            side_v = bilinear(img, np.array([px + 4 * ux + d * nx]), np.array([py + 4 * uy + d * ny]))[0]
            if side_v - v < 0.25 * max(1.0, side_v - min(v, ref)):
                break
            ln = d
        lengths.append(ln)
    ticks_a = np.array(ticks)
    lengths_a = np.array(lengths)
    # Numbering: the longest ticks are the majors; tick 0 is the outermost major on the zero side.
    spacing = np.diff(ticks_a)
    regular = len(spacing) > 0 and spacing.max() < 1.5 * np.median(spacing) and spacing.min() > 0.5 * np.median(spacing)
    if len(ticks_a) == a.count and regular:
        # Every tick found, none missing or doubled: number them in order.
        idx = np.arange(a.count) if a.zero_side == "left" else np.arange(a.count)[::-1]
        numbering = "sequential"
    elif a.numbering == "spacing" and len(ticks_a) >= 3:
        # Some ticks missing (faint print, low-resolution scan): index by the regular pitch, counted
        # from the end tick on the zero side, which must itself be found. Refine the pitch by a fit.
        p = np.median(spacing[(spacing > 0.7 * np.median(spacing)) & (spacing < 1.3 * np.median(spacing))])
        ref = ticks_a[0] if a.zero_side == "left" else ticks_a[-1]
        idx = np.rint(np.abs(ticks_a - ref) / p).astype(int)
        for _ in range(3):
            k = np.polyfit(idx, np.abs(ticks_a - ref), 2)
            pred = np.polyval(k, np.arange(a.count))
            idx = np.array([int(np.argmin(np.abs(pred - abs(t - ref)))) for t in ticks_a])
        numbering = "spacing"
    else:
        order = np.argsort(lengths_a)[::-1]
        n_major = (a.count - 1) // a.major + 1
        majors_guess = np.sort(order[:n_major])
        zero = majors_guess[0] if a.zero_side == "left" else majors_guess[-1]
        idx = np.arange(len(ticks_a)) - zero
        if a.zero_side == "right":
            idx = -idx
        numbering = "by_major_length"
    keep = (idx >= 0) & (idx < a.count)
    # Check: the ticks numbered as majors must be the longest ones.
    is_major = (idx % a.major == 0) & keep
    majors = np.where(is_major)[0]
    t_mm = idx[keep] * a.pitch
    pos = ticks_a[keep]
    xs, ys = x0 + pos * ux, (m * x0 + c) + pos * uy
    majors_ok = bool(len(majors) and lengths_a[majors].min() > np.percentile(lengths_a[keep & ~is_major], 98))

    def fit_linear(t, p):
        A = np.c_[np.ones_like(t), t]
        coef, *_ = np.linalg.lstsq(A, p, rcond=None)
        return coef, p - A @ coef

    def fit_proj(t, p):
        # p (1 + c t) = a + b t  ->  linear in (a, b, c): a + b t - c t p = p
        A = np.c_[np.ones_like(t), t, -t * p]
        coef, *_ = np.linalg.lstsq(A, p, rcond=None)
        for _ in range(3):  # reweight to minimise residual in p, not in p(1 + c t)
            wts = 1 / (1 + coef[2] * t)
            coef, *_ = np.linalg.lstsq(A * wts[:, None], p * wts, rcond=None)
        pred = (coef[0] + coef[1] * t) / (1 + coef[2] * t)
        return coef, p - pred

    lin, r_lin = fit_linear(t_mm, pos)
    proj, r_proj = fit_proj(t_mm, pos)
    fits = {
        "linear": {"px_per_mm": float(lin[1]), "um_per_px": float(1000 / lin[1]),
                   "rms_px": float(np.sqrt(np.mean(r_lin ** 2))), "max_px": float(np.max(np.abs(r_lin)))},
        "projective": {"px_per_mm_at_0": float(proj[1] - proj[0] * proj[2]), "c_per_mm": float(proj[2]),
                       "rms_px": float(np.sqrt(np.mean(r_proj ** 2))), "max_px": float(np.max(np.abs(r_proj)))},
    }
    if a.distortion:
        fx, cx, cy, k1, k2 = a.distortion
        # Undistort by fixed-point iteration of x_d = x_u (1 + k1 r^2 + k2 r^4).
        xd, yd = (xs - cx) / fx, (ys - cy) / fx
        xu, yu = xd.copy(), yd.copy()
        for _ in range(20):
            r2 = xu ** 2 + yu ** 2
            f = 1 + k1 * r2 + k2 * r2 ** 2
            xu, yu = xd / f, yd / f
        ux2, uy2 = cx + xu * fx, cy + yu * fx
        # Position along the (now straight) line: project on its principal direction.
        P = np.c_[ux2, uy2]
        d = P - P.mean(axis=0)
        _, _, vt = np.linalg.svd(d, full_matrices=False)
        along = d @ vt[0]
        if along[-1] < along[0]:
            along = -along
        straight = float(np.sqrt(np.mean((d @ vt[1]) ** 2)))
        pd, r_pd = fit_proj(t_mm, along)
        d0 = np.c_[xs, ys] - np.c_[xs, ys].mean(axis=0)
        _, _, vt0 = np.linalg.svd(d0, full_matrices=False)
        fits["projective_undistorted"] = {"model": {"fx": fx, "cx": cx, "cy": cy, "k1": k1, "k2": k2},
                                          "rms_px": float(np.sqrt(np.mean(r_pd ** 2))),
                                          "max_px": float(np.max(np.abs(r_pd))),
                                          "straightness_rms_px": straight,
                                          "straightness_rms_px_raw": float(np.sqrt(np.mean((d0 @ vt0[1]) ** 2)))}
    out = {
        "image": a.image.replace("\\", "/").split("/")[-1],
        "baseline": {"slope": m, "intercept": c, "angle_deg": math.degrees(math.atan(m)), "inliers": n_in,
                     "columns": n_all},
        "ticks_found": int(len(ticks_a)), "ticks_numbered": int(keep.sum()), "numbering": numbering,
        "majors_longest": majors_ok,
        "spacing_px": {"median": float(np.median(spacing)) if len(spacing) else None,
                       "min": float(spacing.min()) if len(spacing) else None,
                       "max": float(spacing.max()) if len(spacing) else None},
        "fits": fits,
        "ticks": [{"i": int(i), "mm": float(t), "x": float(x), "y": float(y), "length_px": float(ln)}
                  for i, t, x, y, ln in zip(idx[keep], t_mm, xs, ys, lengths_a[keep])],
    }
    js = json.dumps(out, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(js + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "ticks"}, indent=1))


if __name__ == "__main__":
    main()
