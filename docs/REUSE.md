# Reuse baseline and plan for the Note8 microscope

Written 2026-12-04, before the Note8 work started. It records what each earlier project offers, what was actually measured, and its licence, and from that the plan.

## Decision

**Reuse baseline: extend this repository (android-microscope, GPL-3.0).** It is the most mature microscope app: Camera2 with manual focus, GPU live view with peaking, super-resolution, focus stacking, focus-variation height maps, tilt parallax, PLY/GSF export and unit tests against ground truth. Its numbers come from a Note10 and synthetic tests; none were measured on a Note8. On the Note8 it first opened the bridged telephoto and stayed on a dead camera (fixed in the first PR). No new repository and no licence change are needed. Apache-2.0 code (holoscan-core, android-hpc) can be brought into this GPL-3.0 repo with attribution; nothing from here can go the other way.

## Inventory

| Source | Licence | Measured on a real phone | Use |
|---|---|---|---|
| android-microscope (this repo) | GPL-3.0 | Note10 (the README's figures); nothing on the Note8 | **Home**: extend |
| android-instruments | GPL-3.0 | **Note8**: probe (16 fields match dumpsys), camera-0 intrinsics at 2.5 D (held-out 0.14 px, verdict fail on halves-agree), burst merge N=8 noise gain 2.83 with OIS off, OIS drift about 1 px per 2 s, telephoto stereo bridge 28 fps | Port: the focus-sweep and timing run modes, the burst-merge noise check, the OIS-off rule, the camshim facts |
| holoscan-core | Apache-2.0 | Note8: Camera2 and IMU capture, per-frame LED interleave (98/98 lit), the LED switches 4.7 ms after frame start, linear tonemap within 0.9 %, focus hold 78/78 frames | Port with attribution: the focus hold, flash interleave and `rear_flash` pulser, the twin-testing conventions, the evidence layout |
| android-hpc | Apache-2.0 | A Mali-G71 phone ran all kernels matching the fp64 oracle, but no G71 timings are stored | Reuse its Vulkan backend and oracle pattern; re-run `hpc_cli` on the Note8 before moving a kernel to the GPU |
| microtopos | GPL-3.0 | Desktop USB microscope only: stitching 0.21 px RMS on real texture; depth on synthetic relief | Port the algorithms: phase registration, mosaic and pose graph, ISO 25178 parameters (Sdq, Sdr, Sk family), edge MTF, flat field |
| android-multicam | GPL-3.0 | None on a real device | Ideas only: camera choice by magnification; its multi-camera path does not apply (the Note8 exposes no logical multi-camera) |
| floss-android-microscope | GPL-3.0 | One Note10 run: 1263 s for 16 frames, then a crash; outputs partly fabricated | Retire; nothing beyond the manual-focus snippet this repo already has |
| sfm-snr-mfsr | MIT | Synthetic only | MAP-BTV maths reference |
| neural-enhance-bench | Apache-2.0 | None; no real network inside | Ignore |
| microcore zips (canonical and mvp-v2), UI concept, Gemini transcript | none stated (AI output) | Nothing: its "gates" are circular, its GPU shaders are never dispatched, and µm/px (1.85) and the Z step (25 µm) are hard-coded placeholders | Ideas only, re-derived and re-implemented here: RAW HDR merge weighted by the photon-transfer curve, IMU smear gate, screened-Poisson fusion of height and slope, the A-B profile tool, a replay bundle. No code is copied (no licence) |

## Facts the plan rests on

- The phone alone resolves about 30 µm at 100 mm. Micrometre work goes through the ASAKO microscope's eyepiece (afocal). Foad has been asked which objectives, adapter and reference targets he has.
- In afocal mode the phone's own focus moves the object plane by 39 µm per diopter at 4x and 6 µm per diopter at 10x, so the app can focus-stack through the eyepiece with no motor.
- Camera 0 streams full-resolution RAW16 and YUV at 30 fps with per-frame control, which makes RAW bursts, HDR brackets and LED interleave possible without stopping the stream.

## Backlog, by value per effort

1. **Note8 bring-up (this PR):** the probe, the gates, the lens fallback, and a debug build that installs beside the release. Gates: G-CRASH-2.
2. **Live-view instrumentation:** a frame-rate and latency logger, and the gate scripts. Gates: G-LIVE, G-SOAK.
3. **Afocal (eyepiece) mode with micrometer calibration:** optical configuration, circular field mask, and scale from a stage micrometer with distortion. Gates: G-SCALE, G-MEAS, G-RES-1.
4. **RAW/YUV burst with DNG:** per-frame black level, OIS off, PER_FRAME_CONTROL. Gates: G-RAW, G-TIME-4.
5. **Focus stack and height map through the eyepiece:** a phone-focus sweep in afocal mode, and the existing stack and height code timed on the phone. Gates: G-HEIGHT, G-TIME-2.
6. **Export:** 16-bit TIFF with metadata, float TIFF and GSF height maps, PLY and STL. Gate: G-EXPORT.
7. **Super-resolution** on the phone: timing, and RAW input where it pays. Gates: G-RES-2, G-TIME-3.
8. **HDR** from the RAW burst. Gates: G-HDR, G-TIME-5.
9. **LED modes:** interleave and levels. Gate: G-LED.
10. **X-Y stitching** with the microscope's mechanical stage. Gates: G-STITCH, G-TIME-6.
11. **Measurement tools** (polyline, circle, angle, A-B profile) and the **scan library**. Gates: G-MEAS, G-LIB.

Each gets its own PR with its gate evidence. Afocal mode comes before the computational modes because every micrometre-scale gate needs it. The order after it follows the dependencies: the RAW burst feeds HDR and super-resolution.
