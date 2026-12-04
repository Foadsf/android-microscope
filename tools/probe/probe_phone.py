#!/usr/bin/env python3
"""Static capability probe of an Android phone over adb, for the microscope app.

Collects, without installing anything:
  - OS build (release, SDK, ROM), CPU max frequencies, memory;
  - every camera's static characteristics from `dumpsys media.camera` (the HAL's own metadata);
  - motion/environment sensors with their rate limits from `dumpsys sensorservice`;
  - GPU (GLES string, Vulkan version and compute limits from `cmd gpu vkjson`), OpenCL library presence;
  - thermal zones and LED class devices.

Writes one JSON file. Device identifiers (serial, IMEI, MAC, account names) are never read; the output is
checked for the serial before writing. Usage:

    python tools/probe/probe_phone.py --serial <adb-serial> --out docs/probe/sm-n950f/probe.json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

FORMATS = {32: "RAW16", 37: "RAW10", 38: "RAW12", 33: "JPEG", 35: "YUV_420_888", 34: "PRIVATE", 36: "RAW_PRIVATE",
           0x20203859: "Y8", 0x44363159: "DEPTH16"}


def adb(serial: str, cmd: str) -> str:
    r = subprocess.run(["adb", "-s", serial, "shell", cmd], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return r.stdout


def parse_camera_dump(text: str) -> dict[str, dict]:
    """Static characteristics per camera id: {id: {tag: {type, values}}}; dumpState sections are skipped."""
    cams: dict[str, dict] = {}
    cur = None
    tag = None
    for line in text.splitlines():
        m = re.match(r"== Camera HAL device \S+/(\d+) \(v[\d.]+\) (static information|dumpState): ==", line.strip())
        if m:
            cur = cams.setdefault(m.group(1), {}) if m.group(2) == "static information" else None
            tag = None
            continue
        if cur is None:
            continue
        m = re.match(r"\s+([a-z][\w]*(?:\.[\w]+)+) \(([0-9a-f]+)\): (\w+)\[(\d+)\]", line)
        if m:
            tag = m.group(1)
            cur[tag] = {"type": m.group(3), "values": []}
            continue
        m = re.match(r"\s+\[(.*)\]\s*$", line)
        if m and tag:
            cur[tag]["values"].extend(m.group(1).split())
            continue
        m = re.match(r"\s+(Facing|Orientation|Resource cost|Has a flash unit): (.*)", line)
        if m:
            cur["_" + m.group(1).lower().replace(" ", "_")] = m.group(2).strip()
    return cams


def num(v: str):
    v = v.strip("()")
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


def summarise_camera(c: dict) -> dict:
    def get(tag, conv=num):
        t = c.get("android." + tag)
        return [conv(x) for x in t["values"]] if t else None

    s: dict = {"facing": c.get("_facing"), "orientation": c.get("_orientation")}
    for key in ["lens.info.availableFocalLengths", "lens.info.availableApertures", "lens.info.minimumFocusDistance",
                "lens.info.hyperfocalDistance", "lens.info.focusDistanceCalibration",
                "lens.info.availableOpticalStabilization", "sensor.info.physicalSize", "sensor.info.pixelArraySize",
                "sensor.info.activeArraySize", "sensor.info.sensitivityRange", "sensor.maxAnalogSensitivity",
                "sensor.info.exposureTimeRange", "sensor.info.maxFrameDuration", "sensor.info.colorFilterArrangement",
                "sensor.info.whiteLevel", "sensor.blackLevelPattern", "sensor.info.timestampSource",
                "info.supportedHardwareLevel", "request.availableCapabilities", "request.pipelineMaxDepth",
                "sync.maxLatency", "tonemap.maxCurvePoints", "tonemap.availableToneMapModes",
                "scaler.availableMaxDigitalZoom", "noiseReduction.availableNoiseReductionModes",
                "edge.availableEdgeModes", "lens.info.shadingMapSize", "lens.intrinsicCalibration",
                "lens.radialDistortion", "lens.distortion", "lens.poseTranslation", "lens.poseRotation",
                "control.aeAvailableTargetFpsRanges", "control.afAvailableModes", "control.aeCompensationRange",
                "flash.info.available", "hotPixel.availableHotPixelModes", "sensor.referenceIlluminant1",
                "sensor.calibrationTransform1", "sensor.colorTransform1", "sensor.forwardMatrix1"]:
        v = get(key)
        if v is not None:
            s[key] = v[0] if len(v) == 1 else v
    pitch = None
    if s.get("sensor.info.physicalSize") and s.get("sensor.info.pixelArraySize"):
        pitch = 1000.0 * s["sensor.info.physicalSize"][0] / s["sensor.info.pixelArraySize"][0]
        s["derived.pixel_pitch_um"] = round(pitch, 4)
    # Stream configurations with minimum frame durations, per output format.
    cfg = get("scaler.availableStreamConfigurations")
    dur = get("scaler.availableMinFrameDurations") or []
    durations = {(dur[i], dur[i + 1], dur[i + 2]): dur[i + 3] for i in range(0, len(dur) - 3, 4)}
    streams: dict[str, list] = {}
    if cfg:
        for i in range(0, len(cfg) - 3, 4):
            f, w, h, direction = cfg[i:i + 4]
            name = FORMATS.get(f, str(f)) + ("" if direction == "OUTPUT" else "_input")
            d = durations.get((f, w, h))
            streams.setdefault(name, []).append([w, h, round(d / 1e6, 2) if isinstance(d, int) else None])
    s["streams_w_h_minframe_ms"] = streams
    vendor = [k for k in c if not k.startswith("android.") and not k.startswith("_")]
    s["vendor_tags"] = vendor
    return s


def parse_sensors(text: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"0x[0-9a-f]+\) (.+?)\s+\| (.+?)\s+\| ver: \d+ \| type: ([\w.]+)\((\d+)\)", line)
        if not m or i + 1 >= len(lines):
            continue
        nxt = lines[i + 1]
        r = re.search(r"minRate=([\d.]+)Hz \| maxRate=([\d.]+)Hz", nxt)
        mode = nxt.strip().split("|")[0].strip()
        out.append({"name": m.group(1).strip(), "vendor": m.group(2).strip(), "type": m.group(3),
                    "mode": mode, "min_rate_hz": float(r.group(1)) if r else None,
                    "max_rate_hz": float(r.group(2)) if r else None})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serial", required=True, help="adb serial (never written to the output)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    s = a.serial
    props = {k: adb(s, f"getprop {k}").strip() for k in [
        "ro.product.model", "ro.product.device", "ro.build.version.release", "ro.build.version.sdk",
        "ro.lineage.version", "ro.build.type", "ro.hardware", "ro.board.platform",
        "persist.instruments.camera.bridge_mode"]}
    cams = parse_camera_dump(adb(s, "dumpsys media.camera"))
    sensors = parse_sensors(adb(s, "dumpsys sensorservice"))
    keep = ("accelerometer", "gyroscope", "magnetic_field", "pressure", "light", "rotation_vector",
            "game_rotation_vector", "gravity")
    sensors = [x for x in sensors if x["type"].split(".")[-1] in keep]
    vk = {}
    try:
        d = json.loads(adb(s, "cmd gpu vkjson"))["devices"][0]
        p = d["properties"]
        api = int(p["apiVersion"])
        lim = p["limits"]
        vk = {"device": p["deviceName"], "api": f"{api >> 22}.{(api >> 12) & 0x3ff}.{api & 0xfff}",
              "maxComputeSharedMemorySize": int(lim["maxComputeSharedMemorySize"]),
              "maxComputeWorkGroupInvocations": int(lim["maxComputeWorkGroupInvocations"]),
              "maxImageDimension2D": int(lim["maxImageDimension2D"]),
              "extensions": [e["extensionName"] for e in d["extensions"]]}
    except (ValueError, KeyError, IndexError) as e:  # noqa: PERF203
        vk = {"error": str(e)}
    gles = adb(s, "dumpsys SurfaceFlinger | grep GLES").strip()
    gles = re.sub(r"###.*?###", "", gles)
    opencl = adb(s, "ls /vendor/lib64/libOpenCL.so /system/vendor/lib64/libOpenCL.so 2>/dev/null").split()
    freqs = adb(s, "cat /sys/devices/system/cpu/cpu*/cpufreq/cpuinfo_max_freq").split()
    mem = adb(s, "grep MemTotal /proc/meminfo").split()
    thermal = []
    for line in adb(s, "for z in /sys/class/thermal/thermal_zone*; do echo $(cat $z/type) $(cat $z/temp); done").splitlines():
        parts = line.split()
        if len(parts) == 2:
            thermal.append({"zone": parts[0], "temp_c_at_probe": int(parts[1]) / 1000})
    leds = {}
    for name in adb(s, "ls /sys/class/leds").split():
        mx = adb(s, f"cat /sys/class/leds/{name}/max_brightness 2>/dev/null").strip()
        leds[name] = {"max_brightness": int(mx) if mx.isdigit() else None}
    flash_nodes = adb(s, "ls /sys/class/camera/flash 2>/dev/null").split()
    out = {
        "schema": "microscope.probe/1",
        "props": props,
        "cpu_max_khz": [int(x) for x in freqs if x.isdigit()],
        "mem_total_kb": int(mem[1]) if len(mem) > 1 else None,
        "cameras": {cid: summarise_camera(c) for cid, c in cams.items()},
        "cameras_raw_static": cams,
        "sensors": sensors,
        "gpu": {"gles": gles, "vulkan": vk, "opencl_libs": opencl},
        "thermal_zones": thermal,
        "leds": leds,
        "camera_flash_sysfs": flash_nodes,
    }
    text = json.dumps(out, indent=1)
    if s in text:
        print("refusing to write: output contains the adb serial", file=sys.stderr)
        return 2
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    print(f"wrote {a.out}: {len(cams)} cameras, {len(sensors)} sensors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
