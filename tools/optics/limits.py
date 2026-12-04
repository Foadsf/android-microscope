#!/usr/bin/env python3
"""First-order optical limits for the two ways the phone images a specimen.

These numbers set the resolution and sampling gates in docs/GATES.md. They are computed from the camera's
reported characteristics and the microscope's engraved values, never from a measurement, so a gate cannot be
tuned to a result.

direct  : the phone's own lens focused at distance u (mm): m = f/(u-f); object NA = (f/N)/(2u).
afocal  : the phone at the eyepiece of a finite or infinity microscope, focused at infinity:
          M = M_obj * f_phone / f_eye,  f_eye = 250 mm / M_eye; NA = the objective's.

Usage:
    python tools/optics/limits.py direct --u 100
    python tools/optics/limits.py afocal --obj 10 --na 0.25 --eye 10 --field 18
"""
from __future__ import annotations

import argparse
import json
import math

# SM-N950F camera 0 (docs/probe/sm-n950f/probe.json).
PHONE = {"f_mm": 4.30, "N": 1.70, "pitch_um": 1.40, "w_px": 4032, "h_px": 3024}
LAMBDA_UM = 0.55  # green, where the Bayer luma has most of its weight


def common(m: float, na: float, phone: dict) -> dict:
    obj_px = phone["pitch_um"] / m
    f_nyq = 1000.0 / (2 * obj_px)                      # lp/mm on the specimen, pixel Nyquist
    f_cut = 2 * na / (LAMBDA_UM * 1e-3)                # incoherent diffraction cutoff, lp/mm
    rayleigh = 0.61 * LAMBDA_UM / na                   # µm
    return {
        "magnification_on_sensor": round(m, 5),
        "object_pixel_um": round(obj_px, 3),
        "nyquist_lp_mm": round(f_nyq, 2),
        "diffraction_cutoff_lp_mm": round(f_cut, 1),
        "rayleigh_um": round(rayleigh, 3),
        "limit_lp_mm": round(min(f_nyq, f_cut), 2),
        "limited_by": "sampling" if f_nyq < f_cut else "optics",
        "field_mm": [round(phone["w_px"] * obj_px / 1000, 3), round(phone["h_px"] * obj_px / 1000, 3)],
        # Depth of field: wave term + geometric term with c = 2 object pixels (ISO 25178-606 style).
        "dof_um": round(LAMBDA_UM / na ** 2 + 2 * obj_px / na, 2),
    }


def direct(u_mm: float, phone: dict) -> dict:
    f, n = phone["f_mm"], phone["N"]
    m = f / (u_mm - f)
    na = (f / n) / (2 * u_mm)
    out = {"mode": "direct", "u_mm": u_mm, "object_na": round(na, 5)}
    out.update(common(m, na, phone))
    # In direct mode the DOF formula above is for a microscope; use the photographic one in diopters.
    c_mm = 2 * phone["pitch_um"] * 1e-3
    dof_per_mm = 2 * n * c_mm / f ** 2                # total DOF in vergence, 1/mm (x1000 = diopters)
    out["dof_diopters"] = round(dof_per_mm * 1000, 3)
    out["dof_um"] = round(dof_per_mm * u_mm ** 2 * 1000, 0)
    return out


def afocal(m_obj: float, na: float, m_eye: float, field_number_mm: float, phone: dict) -> dict:
    f_eye = 250.0 / m_eye
    m = m_obj * phone["f_mm"] / f_eye
    exit_pupil_mm = 2 * na * 250.0 / (m_obj * m_eye)
    phone_pupil_mm = phone["f_mm"] / phone["N"]
    out = {"mode": "afocal", "objective": f"{m_obj:g}x/{na:g}", "eyepiece": f"{m_eye:g}x", "f_eye_mm": f_eye,
           "exit_pupil_mm": round(exit_pupil_mm, 3), "phone_pupil_mm": round(phone_pupil_mm, 3),
           "na_effective": round(na if exit_pupil_mm <= phone_pupil_mm else na * phone_pupil_mm / exit_pupil_mm, 4),
           "image_circle_on_sensor_mm": round(field_number_mm * phone["f_mm"] / f_eye, 3)}
    out.update(common(m, out["na_effective"], phone))
    out["field_mm"] = [round(field_number_mm / m_obj, 3)] * 2  # eyepiece field stop, circular
    # Focus-stack reach of the phone's own lens: a phone focus change of dD diopters moves the intermediate
    # image by f_eye^2 * dD and the object plane by that over the objective's longitudinal magnification.
    out["object_shift_um_per_diopter"] = round(f_eye ** 2 * 1e-3 / m_obj ** 2 * 1e3, 2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    d = sub.add_parser("direct")
    d.add_argument("--u", type=float, default=100.0, help="focus distance from the lens, mm")
    a = sub.add_parser("afocal")
    a.add_argument("--obj", type=float, required=True)
    a.add_argument("--na", type=float, required=True)
    a.add_argument("--eye", type=float, default=10.0)
    a.add_argument("--field", type=float, default=18.0, help="eyepiece field number, mm")
    args = ap.parse_args()
    r = direct(args.u, PHONE) if args.mode == "direct" else afocal(args.obj, args.na, args.eye, args.field, PHONE)
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
