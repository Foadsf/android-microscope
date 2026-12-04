# Galaxy Note8 (SM-N950F) capability probe

[`probe.json`](probe.json) was written by [`tools/probe/probe_phone.py`](../../../tools/probe/probe_phone.py) on 2026-12-04 from the HAL's own static metadata (`dumpsys media.camera`), `dumpsys sensorservice`, `cmd gpu vkjson`, sysfs and getprop. It holds no device identifiers; the script refuses to write if the adb serial appears in its output. Re-run it after any ROM or camera-HAL change.

## Platform

- LineageOS 20 (Android 13, SDK 33), unofficial userdebug build. `adb root` works ("Rooted debugging"); there is no `su` binary.
- Exynos 8895: 4 × 2.314 GHz big cores and 4 × 1.69 GHz little cores, 5.5 GB RAM.
- Mali-G71: OpenGL ES 3.2 (r16p0) and Vulkan 1.0.97, 32 KB shared memory and 384 invocations per workgroup, 8192 px maximum 2D image. `libOpenCL.so` is present in `/vendor/lib64` (whether an app can load it on Android 13 is not tested yet).

## Camera 0 (rear, the one this app uses)

| Property | Value |
|---|---|
| Hardware level | FULL; capabilities RAW, MANUAL_SENSOR, MANUAL_POST_PROCESSING, READ_SENSOR_SETTINGS, BURST_CAPTURE, PRIVATE_REPROCESSING |
| Lens | 4.30 mm, f/1.7 fixed, OIS (can be switched off) |
| Focus | 0 to 10.0 D (closest 100 mm), calibration CALIBRATED, hyperfocal 0.278 D |
| Sensor | 4032 × 3024, 5.645 × 4.234 mm, **1.40 µm** pixels, GRBG, white level 1023 (10-bit). The static black level reads 0 0 0 0, so the black level must come from each capture result. |
| Exposure, ISO | 60 µs to 100 ms (maximum frame duration 142.9 ms); ISO 50 to 1250, analogue up to 640 |
| Streams | YUV and PRIVATE up to 4032 × 3024 at 33.3 ms (30 fps); **RAW16 4032 × 3024 at 33.3 ms**; JPEG at 50 ms |
| Per-frame control | `sync.maxLatency` = PER_FRAME_CONTROL, pipeline depth 8 |
| Post-processing | tonemap modes 0/1/2 (contrast curve with 128 points), noise reduction 0/1/2/4, edge 0/1/2/3, hot pixel 0/1/2 |
| Lens shading map | 1 × 1, so no useful shading map; flat-field correction must be measured |
| Intrinsics | LENS_INTRINSIC_CALIBRATION, distortion and pose are not published |
| Timestamps | REALTIME, the same clock as the IMU |
| Session query | `isSessionConfigurationSupported` throws "not supported"; only creating the session tells |

## Camera 2 (the telephoto, only through android-instruments' camshim)

It appears only while the camshim is mounted with `persist.instruments.camera.bridge_mode=stereo`. Its characteristics do not describe the telephoto: they report 4.2 mm, f/1.7 and a 3.2 × 2.4 mm sensor (0.79 µm pixels), while the real module is about 6 mm, f/2.4 with 1.0 µm pixels. In stereo mode it delivers wide and tele side by side in one YUV frame, ignores focus control and does not report exposure. Because of those fake characteristics, the app ranked it as the best close-up lens; the session was then rejected, and before this change the app stayed on a dead camera. The app now drops a lens that cannot stream and opens the next one. The telephoto focuses no closer than about 40 cm, so it is of no use for microscopy anyway.

## Camera 1 (front)

3264 × 2448, 1.23 µm pixels, 2.95 mm f/1.7, LIMITED; not used.

## Sensors

| Sensor | Part | Rate |
|---|---|---|
| Accelerometer | LSM6DSL | 5.6 to 500 Hz, FIFO 3000 |
| Gyroscope | LSM6DSL | 5.6 to 500 Hz |
| Magnetometer | AK09916C | 5 to 100 Hz |
| Barometer | LPS22H | 1 to 10 Hz |
| Rotation vectors | Samsung | 100 Hz |

## Light and heat

- Rear LED: `/sys/class/leds/torch-sec1` (max brightness 15). With the camera open, torch-sec1 does nothing, and `/sys/class/camera/flash/rear_flash` (root) drives it instead (holoscan-core `docs/studies/flash.md`). Camera2's `FLASH_MODE_TORCH` works per frame.
- Thermal zones: mngs (big cores), APOLLO (little cores), GPU, ISP, ac, battery.

## What this means for a microscope

At its closest focus the phone alone sees 31 µm per pixel over a 126 × 94 mm field, and diffraction would allow 27 µm. That makes it a magnifier: sampling, not optics, limits it. Micrometre work needs the phone at a microscope eyepiece (afocal), where the objective's NA sets the limit. See [GATES.md](../../GATES.md) for the numbers in each configuration.
