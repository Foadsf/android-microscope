# Gates

A feature is done only when its gate below passes on the real phone, with the evidence committed under `docs/evidence/`. A build, a demo or an emulator/twin run does not count. These gates were written on 2026-12-04, before the first evaluated run, and they are never relaxed to make a result pass: fix the cause, or report the failure.

The target phone is a Galaxy Note8 (SM-N950F) on LineageOS 20 (Android 13), camera 0 (4.3 mm f/1.7, 1.40 µm pixels, 4032 × 3024, Camera2 FULL with RAW, MANUAL_SENSOR and PER_FRAME_CONTROL). The probe is in [probe/sm-n950f/probe.json](probe/sm-n950f/probe.json).

## Optical configurations and their limits

Resolution and sampling gates are fractions of a limit computed by [`tools/optics/limits.py`](../tools/optics/limits.py) from the camera's reported characteristics and the microscope's engraved values. The formula is fixed here; the only inputs are those engraved or reported values, never a measurement.

- **Direct:** the phone's own lens at its closest focus, u = 100 mm (10 D).
- **Afocal:** the phone at the eyepiece of the ASAKO compound microscope, focused at infinity. M = M_obj · f_phone / f_eye with f_eye = 250 mm / M_eye; the NA is the objective's (the eyepiece exit pupil is smaller than the phone's 2.53 mm entrance pupil for every row below, so the phone does not stop the NA down).

| Configuration | Object pixel | Pixel Nyquist | Diffraction cutoff (λ = 550 nm) | Limit L | Limited by | Field | DOF |
|---|---|---|---|---|---|---|---|
| Direct, u = 100 mm | 31.2 µm | 16.1 lp/mm | 46.0 lp/mm | 16.1 lp/mm | sampling | 126 × 94 mm | 5.1 mm (0.52 D) |
| Afocal 4x/0.10, 10x eyepiece | 2.03 µm | 246 lp/mm | 364 lp/mm | 246 lp/mm | sampling | Ø 4.5 mm | 96 µm |
| Afocal 10x/0.25, 10x eyepiece | 0.81 µm | 614 lp/mm | 909 lp/mm | 614 lp/mm | sampling | Ø 1.8 mm | 15 µm |
| Afocal 40x/0.65, 10x eyepiece | 0.20 µm | 2457 lp/mm | 2364 lp/mm | 2364 lp/mm | optics | Ø 0.45 mm | 1.9 µm |

The afocal rows assume the common 4x/0.10, 10x/0.25 and 40x/0.65 objectives and a WF10x eyepiece with an 18 mm field number. They are recomputed with the same script from the values engraved on Foad's objectives once he confirms them; a row for an objective he does not have is dropped, not evaluated.

In afocal mode the phone's own focus moves the object plane by f_eye² · ΔD / M_obj²: 39 µm per diopter at 4x, 6.25 µm per diopter at 10x and 0.39 µm per diopter at 40x. The lens covers 0 to 10 D, so the phone can focus-stack through the eyepiece without touching the microscope's knobs.

## Truth sources

| Truth | Used by | Status |
|---|---|---|
| Foad's "Microscope Micrometer Calibration Ruler" film card: 0–50 mm ruler at 0.25 mm, inch ruler at 0.05 in, ±10 mm reticle at 0.1 mm, line widths 0.01–0.50 mm. Not certified; its print scale agrees with a 300-dpi flatbed scan within 0.02 % (2026-12-04, [evidence](evidence/G-SCALE/2026-12-04-direct-card-tilted/README.md)) | G-SCALE, G-STITCH, G-MEAS, G-EXPORT, G-RES (line widths) | **in use**: Foad named it the canonical calibration target on 2026-12-04 |
| USAF-1951 resolution target, or a razor-blade edge for slanted-edge MTF (ISO 12233) | G-RES | **asked Foad** |
| A known step: feeler gauge or gauge block on a flat, thickness checked with a micrometer caliper | G-HEIGHT | **asked Foad** |
| Camera sensor timestamps (REALTIME) and display present times (`EGL_ANDROID_get_frame_timestamps`) | G-LIVE | on the phone |
| `/sys/class/thermal` zones, `dumpsys battery`, logcat | G-SOAK, G-CRASH | on the phone |
| LibRaw (`rawpy`) and `tifffile`, `trimesh`, Gwyddion | G-RAW, G-EXPORT | on the PC |

## Gates

Each gate states its threshold, its method and its truth. "Phone" means the SM-N950F with the release build of the commit under test, unless the gate says otherwise.

### G-RES: lateral resolution

- **G-RES-1 single frame.** At the field centre, the limiting resolution is at least **0.70 · L** for the configuration. Direct mode: ≥ 11.2 lp/mm (USAF group 3 element 4). Afocal 4x: ≥ 172 lp/mm (group 7 element 3). Afocal 10x: ≥ 430 lp/mm (group 8 element 6). Afocal 40x: ≥ 1655 lp/mm (group 10 element 5).
  - Method: a USAF-1951 element counts as resolved when the profile across its three bars has three minima and a Michelson modulation of at least 0.10, in both orientations, on the saved image (not the screen). If the target does not reach the required group, the primary method is slanted-edge MTF instead: the frequency where the MTF falls to 0.10 must be ≥ 0.70 · L.
- **G-RES-2 super-resolution.** Direct mode, handheld: the super-resolved image's limiting resolution is at least **1.25×** that of a single frame from the same burst, measured the same way (two USAF elements). Afocal mode is reported, not gated, because the microscope stand holds the phone still.

### G-SCALE: scale error against a stage micrometer

- **G-SCALE-1 calibrated.** After one calibration on the micrometer at a focus setting, every other micrometer interval of at least 200 px measured at that setting, anywhere in the central 80 % of the field and in both axes, is within **max(0.3 %, 1 object pixel)** of its certified length. This includes distortion correction where the app applies one.
- The uncalibrated (thin-lens) scale error in direct mode is measured and reported but not gated; the app keeps marking it "≈".

### G-HEIGHT: focus stack and height map against a known step

- **G-HEIGHT-1 step.** The median height difference between the two sides of the step, measured from the app's height map, is within **max(10 % of the step, 0.2 · DOF)** of the step's measured thickness. Direct: max(10 %, 1.0 mm). Afocal 4x: max(10 %, 19 µm). Afocal 10x: max(10 %, 3.1 µm).
- **G-HEIGHT-2 flatness noise.** On a flat region, the RMS height after plane removal is at most **0.1 · DOF**, with at least 80 % of cells reported in a textured region.
- **G-HEIGHT-3 all-in-focus.** The fused picture has a higher mean focus measure (modified Laplacian) than every input slice, in every 4 × 4 tile with texture.

### G-LIVE: live preview frame rate and latency

- **G-LIVE-1 rate.** With focus peaking on and the preview at least 1920 × 1440, the median displayed rate is **≥ 29.0 fps** and the 95th-percentile frame interval is **≤ 40 ms**, over 60 s.
- **G-LIVE-2 latency.** From the start of exposure (sensor timestamp) to the display presenting that frame: median **≤ 70 ms** and 95th percentile **≤ 100 ms**, over 60 s.
- Method: in-app counters write a CSV per run; the gate reads the CSV.

### G-TIME: capture-to-result time

All on the phone, release build, camera 0 at 4032 × 3024 unless stated. "Capture" runs from the shutter press (after the steady wait) to the last frame; "result" runs to the saved files.

| Gate | Workload | Capture | Result |
|---|---|---|---|
| G-TIME-1 | Photo | — | ≤ 1.0 s |
| G-TIME-2 | Focus stack, 9 slices, fused picture and height map | ≤ 4 s | ≤ 30 s |
| G-TIME-3 | Super-resolution, 8 frames, 2× of a 2016 × 1512 crop | ≤ 1 s | ≤ 30 s |
| G-TIME-4 | RAW burst, 8 frames, DNG files | ≤ 0.5 s | ≤ 5 s |
| G-TIME-5 | HDR, up to 5 exposures | ≤ 1.5 s | ≤ 10 s |
| G-TIME-6 | Stitching, 3 × 3 tiles already captured | — | ≤ 30 s |

### G-SOAK: 10-minute thermal soak

Live view with peaking for 10 minutes, with one 9-slice focus stack each minute. **No camera error, no crash, no ANR.** The median preview rate in minute 10 is **≥ 90 %** of minute 1, and the battery temperature stays **≤ 45 °C**. The thermal zones, CPU frequencies and frame rate are logged every second and committed.

### G-CRASH: no crash on minSdk

- **G-CRASH-1.** On an API 29 (minSdk) emulator, the app starts, opens a camera and runs every capture mode once with no crash or ANR. This is the only gate an emulator may pass, because the phone runs API 33.
- **G-CRASH-2.** Across every phone session used for these gates, logcat has no `FATAL EXCEPTION` or ANR from the app.

### G-RAW: RAW and YUV burst

- **G-RAW-1.** 8-frame RAW16 bursts at full resolution: the frame timestamps step by **≤ 40 ms** (≥ 25 fps), and every frame carries the requested exposure and ISO in its capture result.
- **G-RAW-2.** Every DNG opens in LibRaw (`rawpy`) with a GRBG pattern, the capture result's black level and white level 1023, AsShotNeutral and colour matrices, and the right orientation.
- **G-RAW-3 denoise.** Merging N frames of a static flat field gives an SNR gain of at least **0.85 · √N** (N = 8: ≥ 2.40×) over one frame, on the linear data.

### G-HDR: high dynamic range

- **G-HDR-1.** On a scene containing both specular glare and shadow, the merged image's dynamic range (clipping level over noise-floor RMS, in stops) is at least **3.0 stops** more than a single frame at the middle exposure, and it has no clipped pixels where any input frame was unclipped.

### G-LED: illumination modes

- **G-LED-1 interleave.** In lit/unlit interleave, at least **99 %** of 200 frames are lit or unlit as requested, judged from mean brightness.
- **G-LED-2 levels.** Where the app sets LED brightness levels, the measured frame brightness rises monotonically with the level, and holds within **±2 %** over 60 s.

### G-STITCH: X-Y stitching

- **G-STITCH-1.** A 3 × 3 mosaic of the stage micrometer: a length that spans at least two tiles is within **max(0.5 %, 2 object pixels)** of its certified value, and the RMS seam residual of matched features after global adjustment is **≤ 1.0 px**.

### G-MEAS: measurement tools

- **G-MEAS-1.** Lines, polylines and circles are within the G-SCALE-1 bound on the micrometer. Angles between micrometer lines that are certified perpendicular are within **0.5°** of 90°.

### G-EXPORT: export formats

- **G-EXPORT-1.** A 16-bit TIFF read back with `tifffile` gives the calibrated pixel size (resolution tags) within **0.1 %**, and its description carries the focus, exposure, ISO, lens and configuration.
- **G-EXPORT-2.** The height map as float32 TIFF and Gwyddion GSF is in metres, with NaN where unknown. The PLY and STL load in `trimesh`, and their bounding box matches the height map's extent within **1 %**.

### G-LIB: scan library

- **G-LIB-1.** With 200 saved scans, the library opens in **≤ 1 s** and a scan opens in **≤ 2 s**. Delete moves a scan to the trash; nothing is deleted outright.

## Evidence

Each gate run writes `docs/evidence/<gate>/<date>-<config>/` with the raw measurement (CSV, JSON or the cropped image the number was read from), the script that read it, and a `result.json` holding `{gate, threshold, value, pass, commit, config}`. The scripts live in `tools/gates/`. A gate is reported as **unmeasured** until such a directory exists for it.
