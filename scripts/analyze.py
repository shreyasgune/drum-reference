#!/usr/bin/env python3
"""Tone-profile analysis for drum renders vs. a reference.

Usage:
  analyze.py profile <audio-file>
  analyze.py compare <candidate> <reference> [--json out.json]

Reads mp3/wav/flac via soundfile (libsndfile >= 1.2 supports mp3).
All levels are dBFS; band values are relative to total energy so loudness
differences do not pollute the tonal comparison.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import find_peaks, welch

BANDS = [
    (20, 60), (60, 120), (120, 250), (250, 500), (500, 1000),
    (1000, 2000), (2000, 4000), (4000, 8000), (8000, 16000),
]
THIRD_OCTAVE_CENTERS = [
    25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630,
    800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000,
    12500, 16000,
]


def load(path: str) -> tuple[np.ndarray, int]:
    x, sr = sf.read(str(path), always_2d=True)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x.astype(np.float64), sr


def db(x: float) -> float:
    return float(20.0 * np.log10(max(x, 1e-12)))


def band_db(f: np.ndarray, p: np.ndarray, lo: float, hi: float) -> float:
    m = (f >= lo) & (f < hi)
    return float(10.0 * np.log10(np.trapezoid(p[m], f[m]) + 1e-20))


def profile(path: str) -> dict:
    x, sr = load(path)
    n = x.shape[0]
    mono = x.mean(axis=1)

    # --- level / dynamics --------------------------------------------------
    peak = float(np.max(np.abs(x)))
    rms = float(np.sqrt(np.mean(mono ** 2)))
    try:
        lufs = float(pyln.Meter(sr).integrated_loudness(x))
    except (ValueError, TypeError):
        lufs = float("nan")

    # --- spectrum ----------------------------------------------------------
    f, pxx = welch(x, fs=sr, nperseg=8192, axis=0)
    p = pxx.mean(axis=1)
    total = band_db(f, p, 20, 16000)
    bands = {f"{lo}-{hi}": round(band_db(f, p, lo, hi) - total, 2) for lo, hi in BANDS}
    thirds = {}
    for c in THIRD_OCTAVE_CENTERS:
        lo, hi = c / 2 ** (1 / 6), c * 2 ** (1 / 6)
        thirds[str(c)] = round(band_db(f, p, lo, hi) - total, 2)

    # spectral tilt (dB/oct) over 100 Hz - 10 kHz
    m = (f >= 100) & (f <= 10000)
    slope = float(np.polyfit(np.log2(f[m]), 10.0 * np.log10(p[m] + 1e-20), 1)[0])

    centroid = float((f * p).sum() / (p.sum() + 1e-20))

    # --- stereo image ------------------------------------------------------
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1])
    side_mid_db = db(np.sqrt(np.mean(side ** 2))) - db(np.sqrt(np.mean(mid ** 2)))
    corr = float(np.corrcoef(x[:, 0], x[:, 1])[0, 1])

    # --- transient envelope ------------------------------------------------
    hop = max(1, int(0.002 * sr))
    win = max(1, int(0.010 * sr))
    env = np.sqrt(
        np.convolve(mono ** 2, np.ones(win) / win, mode="same")[::hop] + 1e-20
    )
    env_db = 20 * np.log10(env)
    # onsets: local peaks of envelope that jump > 8 dB above the preceding 40 ms
    peaks, _ = find_peaks(env_db, distance=max(1, int(0.05 * sr / hop)), prominence=8)
    attack_ms, decay_ms = [], []
    frame_ms = hop / sr * 1000.0
    for pk in peaks:
        if pk < 5:
            continue
        pre = max(0, pk - int(40 / frame_ms))
        floor = float(np.min(env[pre:pk + 1]))
        top = float(env[pk])
        if top < floor * 2 or top < 0.01:
            continue
        lo_thr, hi_thr = floor + 0.1 * (top - floor), floor + 0.9 * (top - floor)
        i = pk
        while i > pre and env[i] > hi_thr:
            i -= 1
        i_hi = i
        while i > pre and env[i] > lo_thr:
            i -= 1
        attack_ms.append((i_hi - i) * frame_ms)
        target = top * 10 ** (-20 / 20)
        j = pk
        limit = min(len(env) - 1, pk + int(600 / frame_ms))
        while j < limit and env[j] > target:
            j += 1
        decay_ms.append((j - pk) * frame_ms)

    return {
        "file": str(path),
        "sr": sr,
        "duration_s": round(n / sr, 3),
        "peak_db": round(db(peak), 2),
        "rms_db": round(db(rms), 2),
        "lufs": round(lufs, 2),
        "crest_db": round(db(peak) - db(rms), 2),
        "bands_rel_db": bands,
        "third_octave_rel_db": thirds,
        "tilt_db_per_oct": round(slope, 2),
        "centroid_hz": round(centroid, 1),
        "side_mid_db": round(side_mid_db, 2),
        "corr": round(corr, 3),
        "onsets": len(peaks),
        "attack_ms_median": round(float(np.median(attack_ms)), 2) if attack_ms else None,
        "decay20_ms_median": round(float(np.median(decay_ms)), 1) if decay_ms else None,
    }


def compare(cand: dict, ref: dict) -> dict:
    def d(a, b):
        return round(a - b, 2)

    bands = {
        k: d(cand["bands_rel_db"][k], ref["bands_rel_db"][k])
        for k in ref["bands_rel_db"]
    }
    thirds = {
        k: d(cand["third_octave_rel_db"][k], ref["third_octave_rel_db"][k])
        for k in ref["third_octave_rel_db"]
    }
    return {
        "band_delta_db (cand - ref)": bands,
        "third_octave_delta_db": thirds,
        "tilt_delta": d(cand["tilt_db_per_oct"], ref["tilt_db_per_oct"]),
        "centroid_delta_hz": round(cand["centroid_hz"] - ref["centroid_hz"], 1),
        "side_mid_delta_db": d(cand["side_mid_db"], ref["side_mid_db"]),
        "corr_delta": round(cand["corr"] - ref["corr"], 3),
        "crest_delta_db": d(cand["crest_db"], ref["crest_db"]),
        "lufs_delta": round(cand["lufs"] - ref["lufs"], 2),
        "attack_delta_ms": None
        if None in (cand["attack_ms_median"], ref["attack_ms_median"])
        else round(cand["attack_ms_median"] - ref["attack_ms_median"], 2),
        "decay20_delta_ms": None
        if None in (cand["decay20_ms_median"], ref["decay20_ms_median"])
        else round(cand["decay20_ms_median"] - ref["decay20_ms_median"], 1),
    }


def fmt_report(p: dict) -> str:
    lines = [
        f"file: {p['file']}",
        f"duration: {p['duration_s']}s @ {p['sr']} Hz",
        f"peak {p['peak_db']} dBFS | rms {p['rms_db']} dBFS | LUFS {p['lufs']} | crest {p['crest_db']} dB",
        f"tilt {p['tilt_db_per_oct']} dB/oct | centroid {p['centroid_hz']} Hz",
        f"side/mid {p['side_mid_db']} dB | corr {p['corr']}",
        f"onsets {p['onsets']} | attack med {p['attack_ms_median']} ms | decay(-20dB) med {p['decay20_ms_median']} ms",
        "octave bands (dB rel. total):",
    ]
    for k, v in p["bands_rel_db"].items():
        lines.append(f"  {k:>10} Hz: {v:+6.2f}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("profile")
    p1.add_argument("audio")
    p1.add_argument("--json", default=None)

    p2 = sub.add_parser("compare")
    p2.add_argument("candidate")
    p2.add_argument("reference")
    p2.add_argument("--json", default=None)

    a = ap.parse_args()
    if a.cmd == "profile":
        out = profile(a.audio)
        print(fmt_report(out))
        if a.json:
            Path(a.json).write_text(json.dumps(out, indent=2))
    else:
        c, r = profile(a.candidate), profile(a.reference)
        diff = compare(c, r)
        print("== candidate ==")
        print(fmt_report(c))
        print("== reference ==")
        print(fmt_report(r))
        print("== delta (candidate - reference) ==")
        for k, v in diff["band_delta_db (cand - ref)"].items():
            print(f"  {k:>10} Hz: {v:+6.2f} dB")
        for k in ("tilt_delta", "centroid_delta_hz", "side_mid_delta_db",
                  "corr_delta", "crest_delta_db", "lufs_delta",
                  "attack_delta_ms", "decay20_delta_ms"):
            print(f"  {k}: {diff[k]}")
        if a.json:
            Path(a.json).write_text(json.dumps({"candidate": c, "reference": r, "delta": diff}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
