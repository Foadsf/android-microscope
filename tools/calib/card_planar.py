#!/usr/bin/env python3
"""Single-view planar calibration of a phone camera against the micrometer calibration card.

Truth: the card's printed rulers (checked against a 300-dpi flatbed scan of the card) and the scan itself as the
card's 2-D map (millimetres = scan px / (300 / 25.4)).

Inputs: the phone frame (luma), the scan, and two tick files from card_ruler.py (phone): the inch ruler (fit) and
the mm ruler (held out). Steps:

1. SIFT matches between the scan and the phone frame; RANSAC homography -> inlier points with card coordinates.
2. Joint least squares over: camera pose (rvec, tvec), fx (= fy), radial k1, k2 (principal point fixed), and each
   ruler's placement on the card (x0, y0, angle): the ruler ticks are at (x0 + s cos a, y0 + s sin a), s at the
   ruler's nominal pitch. Residuals in phone pixels; SIFT points weighted by their measured scatter.
3. Hold-out: the mm ruler is left out of the fit. Its ticks are back-projected onto the card plane with the fitted
   camera, and every interval of >= --min-interval mm is compared with its nominal length.

Prints and writes JSON: fx, k1, k2, pose (distance along the optical axis to the card, tilt), the fronto-parallel
scale at the axis, residuals, and the hold-out interval errors.

    python tools/calib/card_planar.py --frame F.pgm --scan S.png --inch inch.json --mm mm.json --cx .. --cy .. --out cal.json
"""
from __future__ import annotations

import argparse
import json
import math

import cv2
import numpy as np
from scipy.optimize import least_squares

SCAN_PX_PER_MM = 300 / 25.4


def project(params: np.ndarray, pts3: np.ndarray, cx: float, cy: float) -> np.ndarray:
    rvec, tvec, fx, k1, k2 = params[0:3], params[3:6], params[6], params[7], params[8]
    R, _ = cv2.Rodrigues(rvec)
    P = pts3 @ R.T + tvec
    x, y = P[:, 0] / P[:, 2], P[:, 1] / P[:, 2]
    r2 = x * x + y * y
    f = 1 + k1 * r2 + k2 * r2 * r2
    return np.c_[cx + fx * x * f, cy + fx * y * f]


def unproject_to_plane(params: np.ndarray, uv: np.ndarray, cx: float, cy: float) -> np.ndarray:
    rvec, tvec, fx, k1, k2 = params[0:3], params[3:6], params[6], params[7], params[8]
    xd, yd = (uv[:, 0] - cx) / fx, (uv[:, 1] - cy) / fx
    xu, yu = xd.copy(), yd.copy()
    for _ in range(30):
        r2 = xu * xu + yu * yu
        f = 1 + k1 * r2 + k2 * r2 * r2
        xu, yu = xd / f, yd / f
    R, _ = cv2.Rodrigues(rvec)
    rays = np.c_[xu, yu, np.ones_like(xu)]          # camera frame
    n = R[:, 2]                                       # card plane normal (card z axis) in camera frame
    d = n @ tvec
    s = d / (rays @ n)
    Pc = rays * s[:, None]
    return (Pc - tvec) @ R                             # back to card frame (z ~ 0)


def ruler_points(t: np.ndarray, x0: float, y0: float, ang: float) -> np.ndarray:
    return np.c_[x0 + t * math.cos(ang), y0 + t * math.sin(ang), np.zeros_like(t)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frame", required=True)
    ap.add_argument("--scan", required=True)
    ap.add_argument("--inch", required=True, help="card_ruler.py ticks of the inch ruler in the frame (fitted)")
    ap.add_argument("--mm", required=True, help="card_ruler.py ticks of the mm ruler in the frame (held out)")
    ap.add_argument("--scan-inch", help="card_ruler.py ticks of the inch ruler in the scan: initial placement")
    ap.add_argument("--cx", type=float, required=True)
    ap.add_argument("--cy", type=float, required=True)
    ap.add_argument("--fx0", type=float, default=3180.0)
    ap.add_argument("--min-interval", type=float, default=5.0, help="mm; shortest held-out interval judged")
    ap.add_argument("--out")
    a = ap.parse_args()

    frame = cv2.imread(a.frame, cv2.IMREAD_GRAYSCALE)
    scan = cv2.cvtColor(cv2.imread(a.scan), cv2.COLOR_BGR2GRAY)
    # 1. SIFT on the scan (upsampled 2x) and on the frame (downsampled to about the same scale).
    up = 2.0
    ds = 0.5
    scan_u = cv2.resize(scan, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    frame_d = cv2.resize(frame, None, fx=ds, fy=ds, interpolation=cv2.INTER_AREA)
    sift = cv2.SIFT_create(nfeatures=20000, contrastThreshold=0.01)
    k1_, d1 = sift.detectAndCompute(scan_u, None)
    k2_, d2 = sift.detectAndCompute(frame_d, None)
    matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d1, d2, k=2)
    good = [m for m, n in matches if m.distance < 0.8 * n.distance]
    src = np.float32([k1_[m.queryIdx].pt for m in good]) / up                 # scan px
    dst = np.float32([k2_[m.trainIdx].pt for m in good]) / ds                 # frame px
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 6.0, maxIters=20000, confidence=0.9999)
    inl = inl.ravel().astype(bool)
    card_sift = np.c_[src[inl] / SCAN_PX_PER_MM, np.zeros(inl.sum())]
    uv_sift = dst[inl].astype(np.float64)

    inch = json.load(open(a.inch))["ticks"]
    mm = json.load(open(a.mm))["ticks"]
    t_in = np.array([q["mm"] for q in inch])
    uv_in = np.array([[q["x"], q["y"]] for q in inch])
    t_mm = np.array([q["mm"] for q in mm])
    uv_mm = np.array([[q["x"], q["y"]] for q in mm])

    # Initial ruler placement on the card: map the frame ticks back through the RANSAC homography.
    Hinv = np.linalg.inv(H)

    def place(uv: np.ndarray, t: np.ndarray) -> tuple[float, float, float]:
        p = cv2.perspectiveTransform(uv.reshape(-1, 1, 2).astype(np.float64), Hinv).reshape(-1, 2) / SCAN_PX_PER_MM
        ang = math.atan2(p[-1, 1] - p[0, 1], p[-1, 0] - p[0, 0])
        return float(p[0, 0] - t[0] * math.cos(ang)), float(p[0, 1] - t[0] * math.sin(ang)), ang

    pin0 = place(uv_in, t_in)

    # Initial pose from the homography with fx0 (OpenCV's solvePnP on the SIFT points, no distortion).
    K = np.array([[a.fx0, 0, a.cx], [0, a.fx0, a.cy], [0, 0, 1]])
    ok, rvec, tvec = cv2.solvePnP(card_sift, uv_sift, K, None, flags=cv2.SOLVEPNP_ITERATIVE)
    x0 = np.r_[rvec.ravel(), tvec.ravel(), a.fx0, 0.0, 0.0, pin0]

    def residuals(p: np.ndarray, w_sift: float) -> np.ndarray:
        cam = p[:9]
        r1 = (project(cam, card_sift, a.cx, a.cy) - uv_sift).ravel() * w_sift
        r2 = (project(cam, ruler_points(t_in, *p[9:12]), a.cx, a.cy) - uv_in).ravel()
        return np.r_[r1, r2]

    w = 1.0
    for _ in range(2):  # weight SIFT points by their own scatter relative to the ruler ticks
        sol = least_squares(residuals, x0, args=(w,), loss="soft_l1", f_scale=1.0, x_scale="jac")
        x0 = sol.x
        cam = x0[:9]
        e_sift = np.linalg.norm(project(cam, card_sift, a.cx, a.cy) - uv_sift, axis=1)
        e_in = np.linalg.norm(project(cam, ruler_points(t_in, *x0[9:12]), a.cx, a.cy) - uv_in, axis=1)
        w = float(np.sqrt(np.mean(e_in ** 2)) / max(1e-6, np.median(e_sift) * 1.4826))
        w = min(w, 1.0)
    cam = x0[:9]
    R, _ = cv2.Rodrigues(cam[:3])
    tvec = cam[3:6]
    normal = R[:, 2]
    tilt = math.degrees(math.acos(abs(normal[2])))
    # Distance along the optical axis from the projection centre to the card plane.
    z_axis = float((normal @ tvec) / normal[2])
    # Hold-out: mm ruler ticks back-projected onto the card.
    P = unproject_to_plane(cam, uv_mm, a.cx, a.cy)[:, :2]
    errs = []
    for i in range(len(t_mm)):
        for j in range(i + 1, len(t_mm)):
            L = t_mm[j] - t_mm[i]
            if L >= a.min_interval:
                errs.append((L, float(np.linalg.norm(P[j] - P[i]) - L)))
    errs_a = np.array(errs)
    rel = errs_a[:, 1] / errs_a[:, 0]
    # Straightness and pitch of the held-out ruler on the card.
    dP = P - P.mean(axis=0)
    _, _, vt = np.linalg.svd(dP, full_matrices=False)
    along = dP @ vt[0]
    if along[-1] < along[0]:
        along = -along
    pitch_fit = np.polyfit(t_mm, along, 1)
    resid_along_um = (along - np.polyval(pitch_fit, t_mm)) * 1000
    out = {
        "sift": {"matches": len(good), "inliers": int(inl.sum()), "median_err_px": float(np.median(e_sift)),
                 "weight": w},
        "camera": {"fx": float(cam[6]), "cx": a.cx, "cy": a.cy, "k1": float(cam[7]), "k2": float(cam[8])},
        "pose": {"tilt_deg": tilt, "axis_distance_mm": z_axis, "tvec_mm": tvec.tolist()},
        "fronto_scale_um_per_px_at_axis": z_axis / cam[6] * 1000,
        "fit_inch_ruler": {"rms_px": float(np.sqrt(np.mean(e_in ** 2))), "max_px": float(e_in.max())},
        "holdout_mm_ruler": {
            "ticks": len(t_mm),
            "pitch_scale": float(pitch_fit[0]),
            "pitch_error_pct": float((pitch_fit[0] - 1) * 100),
            "along_residual_rms_um": float(np.sqrt(np.mean(resid_along_um ** 2))),
            "straightness_rms_um": float(np.sqrt(np.mean((dP @ vt[1]) ** 2)) * 1000),
            "intervals": len(errs_a),
            "interval_error_pct_max_abs": float(np.max(np.abs(rel)) * 100),
            "interval_error_pct_rms": float(np.sqrt(np.mean(rel ** 2)) * 100),
            "interval_error_um_max_abs": float(np.max(np.abs(errs_a[:, 1])) * 1000),
            "full_length_mm": float(np.linalg.norm(P[-1] - P[0])),
            "full_length_nominal_mm": float(t_mm[-1] - t_mm[0]),
        },
        "optimizer": {"cost": float(sol.cost), "status": int(sol.status)},
        # rvec(3), tvec(3) mm, fx, k1, k2, then the inch ruler's placement (x0, y0 mm, angle rad) on the card.
        "params": [float(v) for v in x0],
    }
    js = json.dumps(out, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(js + "\n")
    print(js)


if __name__ == "__main__":
    main()
