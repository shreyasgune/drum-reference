#!/usr/bin/env python3
"""Closed-loop tone matcher.

Loop: write match_eq.lua -> run gh-tone-chain.lua headless in REAPER -> render
project with REAPER CLI -> compare spectrum/dynamics vs reference -> adjust
DRUM BUS match EQ gains and limiter drive until residuals converge.

Usage:
  tune.py [project.rpp] [reference.mp3] [rendered.wav]
Defaults: scratch/tune.RPP, ~/Downloads/muzak.mp3, scratch/tune-mix.wav
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import analyze

ROOT = Path(__file__).resolve().parent.parent
_MAC_REAPER = "/Applications/REAPER.app/Contents/MacOS/REAPER"
REAPER = (
    os.environ.get("REAPER_BIN")
    or (_MAC_REAPER if Path(_MAC_REAPER).exists() else None)
    or shutil.which("reaper")
    or _MAC_REAPER
)
BANDS = [f"{lo}-{hi}" for lo, hi in analyze.BANDS]
MAX_ITERS = 8
BAND_TOL = 1.5      # dB, max |residual| per band to call it converged
LUFS_TOL = 0.7      # dB
GAIN_CLAMP = 14.0   # dB per band
DAMP = 0.9


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def write_match(path: Path, gains: list[float], limit_thr: float, vol_db: float = 0.0) -> None:
    g = ", ".join(f"{v:.2f}" for v in gains)
    path.write_text(
        "-- Reference-match state for the DRUM BUS (written by scripts/tune.py).\n"
        "return {\n"
        f"  gains = {{ {g} }},\n"
        f"  limit_thr_db = {limit_thr:.2f},\n"
        f"  vol_db = {vol_db:.2f},\n"
        "}\n"
    )


def reference_warnings(ref: dict) -> list[str]:
    msgs = []
    dur = ref["duration_s"]
    if dur < 4.0:
        msgs.append(f"reference is only {dur:.1f}s; aim for 8-16s of steady groove "
                    "(spectrum/onsets/LUFS are noisy or undefined below ~4s)")
    elif dur > 60.0:
        msgs.append(f"reference is {dur:.1f}s; the loop will fit the average of "
                    "everything in it (intro/verse/fills)")
    if ref["onsets"] < 12:
        msgs.append(f"only {ref['onsets']} onsets detected; attack/decay medians will be noisy")
    if ref["lufs"] != ref["lufs"]:
        msgs.append("LUFS undefined for reference (too short?); loudness matching will fail")
    return msgs


def run_chain(project: Path) -> None:
    subprocess.run(
        [REAPER, "-nosplash", str(project),
         str(ROOT / "scripts" / "gh-tone-chain.lua"),
         str(ROOT / "scripts" / "_cli_quit.lua")],
        timeout=180, check=False,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def render(project: Path) -> None:
    subprocess.run(
        [REAPER, "-nosplash", "-renderproject", str(project)],
        timeout=300, check=False,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def main() -> int:
    project = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "scratch" / "tune.RPP"
    reference = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.home() / "Downloads" / "muzak.mp3"
    rendered = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "scratch" / "tune-mix.wav"
    match_file = ROOT / "scripts" / "match_eq.lua"

    ref = analyze.profile(str(reference))
    for m in reference_warnings(ref):
        print("warning:", m, flush=True)
    gains = [0.0] * 9
    limit_thr = -1.0
    vol_db = 0.0

    for it in range(1, MAX_ITERS + 1):
        write_match(match_file, gains, limit_thr, vol_db)
        run_chain(project)
        render(project)
        cand = analyze.profile(str(rendered))
        diff = analyze.compare(cand, ref)
        bands = diff["band_delta_db (cand - ref)"]
        lufs_d = diff["lufs_delta"]
        worst = max(abs(v) for v in bands.values())
        print(f"\n--- iteration {it} ---", flush=True)
        print("gains:", " ".join(f"{g:+.1f}" for g in gains), f"| lim_thr {limit_thr:+.1f} dB", flush=True)
        print("delta:", " ".join(f"{bands[k]:+.1f}" for k in BANDS), flush=True)
        print(f"worst |band| {worst:.2f} dB | LUFS {cand['lufs']:.2f} (delta {lufs_d:+.2f}) | "
              f"crest {cand['crest_db']:.1f} (ref {ref['crest_db']:.1f}) | "
              f"side/mid {cand['side_mid_db']:.1f} (ref {ref['side_mid_db']:.1f}) | "
              f"tilt {cand['tilt_db_per_oct']:.2f} (ref {ref['tilt_db_per_oct']:.2f})", flush=True)

        if worst <= BAND_TOL and abs(lufs_d) <= LUFS_TOL:
            print(f"\nconverged after {it} iteration(s)", flush=True)
            break

        for i, k in enumerate(BANDS):
            gains[i] = clamp(gains[i] - DAMP * bands[k], -GAIN_CLAMP, GAIN_CLAMP)
        if abs(lufs_d) > 0.4:
            # lower threshold => louder; limiter sits before the fader
            limit_thr = clamp(limit_thr + lufs_d, -26.0, -0.1)

    # final state persisted for the chain script
    write_match(match_file, gains, limit_thr, vol_db)
    print("\nwrote", match_file, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
