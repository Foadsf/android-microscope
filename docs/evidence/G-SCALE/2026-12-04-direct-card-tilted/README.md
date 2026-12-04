# G-SCALE, direct mode, calibration card tilted 16° (2026-12-04)

**Verdict: G-SCALE-1 not passed (partial run, strict fail).** Of the held-out intervals, 99.2 % are within tolerance, but the worst is 38.6 µm against 27.2 µm (1.42×). This run also covers only one axis and the right half of the field, and the measurement came from the tool, not the app; the gate needs both axes, the central 80 % of the field, and the app's own calibration.

## Truth

Foad's "Microscope Micrometer Calibration Ruler" film card. Its 0–50 mm ruler has ticks every 0.25 mm; the inch ruler has ticks every 0.05 inch; there is a ±10 mm reticle with 0.1 mm divisions, and line widths from 0.01 to 0.50 mm. The card is not certified. Its print scale was checked against Foad's 300-dpi flatbed scan of it (`calibration.pdf`): 2.000 in of its inch ruler spans 598.91 px (41 ticks, 0.47 px RMS). That is 11.8094 px/mm against 11.8110 for an exact 300 dpi, a −0.014 % difference. The card's print and the scanner are independent instruments and agree within 0.02 % (`scan_inch_truth.json`).

## Capture

`BenchCaptureActivity`, camera 0, 4032 × 3024. Autofocus landed at 8.40 D and was held with AF off; 20 ms at ISO 125, OIS off, edge enhancement and noise reduction off, 3 frames (`capture_frames.json`). The phone was above the card, which lay tilted about 16° to the sensor.

## Method

1. `tools/calib/card_ruler.py` finds the ruler ticks to sub-pixel accuracy: 201 of 201 on the mm ruler and 41 of 41 on the inch ruler, in every frame. Between frames the tick positions scatter by 0.046 px median (about 1.5 µm).
2. `tools/calib/card_planar.py` is a single-view planar calibration. It fits the pose, fx and radial k1 and k2 to 317 SIFT matches against the scan (down-weighted to their scatter) plus the inch-ruler ticks. The principal point is fixed from android-instruments' calibration. **The mm ruler is held out.**
3. `tools/gates/scale.py` re-projects the held-out mm ticks onto the card plane and judges every interval of ≥ 200 px inside the central 80 % of the frame against max(0.3 %, 1 local object pixel).

## Results

| Frame | fx (px) | k1 | k2 | Tilt | Axis distance | Scale at axis | Held-out 50 mm | Intervals passing | Worst |
|---|---|---|---|---|---|---|---|---|---|
| 00 | 3429 | 0.143 | −0.481 | 16.3° | 110.6 mm | 32.25 µm/px | 49.983 mm | 99.39 % | 41.0 µm (1.42×) |
| 01 | 3446 | 0.144 | −0.485 | 16.3° | 111.1 mm | 32.25 µm/px | 49.988 mm | 99.08 % | 46.6 µm (1.72×) |
| 02 | 3434 | 0.155 | −0.511 | 16.3° | 110.8 mm | 32.27 µm/px | 49.982 mm | 98.76 % | 47.6 µm (1.73×) |
| 3-frame mean ticks | 3430 | 0.141 | −0.473 | | | | 49.979 mm | 99.21 % | 38.6 µm (1.42×) |

- The held-out pitch is within +0.006 % to +0.017 %, and intervals of ≥ 5 mm are within 0.11 % RMS.
- A single scale cannot describe this view: the tick spacing grows from 7.36 to 9.26 px along the ruler. A linear fit leaves 17 px RMS, a 1-D projective fit 1.2 px, and projective plus distortion 0.39 px.
- k1 agrees with android-instruments' independent ChArUco calibration at 2.5 D (0.149).

## Why it fails, and what is not known

- The residual along the ruler, after the fit, is 9.8 µm RMS. It is a smooth wave: lag-1 autocorrelation 0.84, smooth part 9.1 µm, roughness 3.3 µm, block means +4, −10, 0, +11 and −6 µm per 10 mm. Sensor noise is ruled out (1.5 µm). A smooth ripple with a period of about 25 mm fits a card that is not flat (film on paper, seen 16° off-axis) or print error better than radial lens distortion. One pose cannot tell them apart.
- In a single view, fx and distance are correlated. fx came out 7.8 % above the thin-lens value (3187 px at 8.4 D) and above android-instruments' 3182. The axis distance (110.6 mm) is shorter than the reported focus distance (119 mm). Neither is settled until several poses are captured.

## Next run

Flatten the card (under glass or a thin plate) and capture 4–6 poses: flat and parallel to the sensor, then tilted 10–20° about each axis, and shifted so the rulers cross the whole field in both directions. That gives a multi-view calibration (fx no longer coupled with distance, distortion over the whole field), separates card errors from lens errors, and covers both axes for G-SCALE-1.
