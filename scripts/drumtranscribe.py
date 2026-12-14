#!/usr/bin/env python3
"""Transcribe drums from audio into a General-MIDI percussion MIDI file.

Pipeline: log-STFT -> per-band spectral flux -> onset candidates -> band-energy
jump (dB) at each onset -> per-band normalized prominence -> classify
kick / snare / closed hat / open hat -> optional 16th-grid quantization ->
single-track Standard MIDI File on channel 10 (stdlib writer, no extra deps).

Usage:
  drumtranscribe.py <audio> [--out out.mid] [--bpm 158] [--start S] [--end S]
                    [--sensitivity 0.30] [--no-quantize] [--bars 4]

Heuristic, not a trained model: solid on drum loops and drum-heavy sections,
rough on dense full mixes (bass and guitars bleed into the kick and snare
bands). Treat the output as a starting point, clean it up in REAPER's MIDI
editor. GM notes written: 36 kick, 38 snare, 42 closed hat, 46 open hat.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import find_peaks

ROOT = Path(__file__).resolve().parent.parent
HOP_S = 0.005           # analysis hop (~5 ms)
WIN_S = 0.023           # STFT window (~23 ms)
MIN_GAP_S = 0.05        # minimum spacing between onsets in one band
OPEN_HAT_S = 0.12       # high-band decay longer than this => open hat
GM_NOTE = {"kick": 36, "snare": 38, "closed_hat": 42, "open_hat": 46}
GM_CHAR = {36: "K", 38: "S", 42: "h", 46: "o"}
BANDS = {               # name -> (lo_hz, hi_hz)
    "kick": (30.0, 130.0),
    "body": (150.0, 400.0),     # snare shell
    "crack": (1500.0, 5000.0),  # snare wires + attack
    "hat": (7000.0, 16000.0),   # hats / cymbals
}


def load_mono(path: str, start: float | None, end: float | None) -> tuple[np.ndarray, int]:
    info = sf.info(str(path))
    sr = info.samplerate
    a = round((start or 0.0) * sr)
    stop = round(end * sr) if end is not None else None
    x, _ = sf.read(str(path), start=a, stop=stop, dtype="float32", always_2d=True)
    mono = x.mean(axis=1)
    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
    if peak > 0:
        mono = mono / peak
    return mono, sr


def log_spectrogram(mono: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray, float, float]:
    hop = max(1, round(HOP_S * sr))
    n_fft = 1 << int(np.ceil(np.log2(max(int(WIN_S * sr), 64))))
    if len(mono) < n_fft:
        mono = np.pad(mono, (0, n_fft - len(mono)))
    win = np.hanning(n_fft).astype(np.float32)
    starts = np.arange(0, len(mono) - n_fft + 1, hop)
    spec = np.empty((len(starts), n_fft // 2 + 1), dtype=np.float32)
    for i, s in enumerate(starts):
        spec[i] = np.abs(np.fft.rfft(mono[s:s + n_fft] * win))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    return np.log1p(spec * 200.0), freqs, hop / sr, n_fft / sr


def band_flux(log_s: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> np.ndarray:
    m = (freqs >= lo) & (freqs < hi)
    if not m.any():
        return np.zeros(log_s.shape[0], dtype=np.float64)
    d = np.diff(log_s[:, m], axis=0, prepend=log_s[:1, m])
    f = np.maximum(d, 0).sum(axis=1).astype(np.float64)
    return np.convolve(f, np.ones(3) / 3.0, mode="same")


def band_energy(log_s: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> np.ndarray:
    m = (freqs >= lo) & (freqs < hi)
    if not m.any():
        return np.zeros(log_s.shape[0], dtype=np.float64)
    mag = np.expm1(log_s[:, m]).astype(np.float64)
    return (mag * mag).sum(axis=1)


def unit_flux(f: np.ndarray) -> np.ndarray:
    scale = float(np.percentile(f, 99)) if f.size else 0.0
    return f / (scale or 1.0)


def find_onsets(norm_flux: np.ndarray, hop_s: float, sens: float) -> np.ndarray:
    gap = max(1, round(MIN_GAP_S / hop_s))
    idx, _ = find_peaks(norm_flux, height=sens, prominence=0.4 * sens, distance=gap)
    return idx


def merge_candidates(idx: np.ndarray, importance: np.ndarray, gap: int = 5) -> np.ndarray:
    merged: list[int] = []
    for i in sorted(int(v) for v in idx):
        if merged and i - merged[-1] <= gap:
            if importance[i] > importance[merged[-1]]:
                merged[-1] = i
        else:
            merged.append(i)
    return np.array(merged, dtype=int)


def estimate_bpm(bb: np.ndarray, hop_s: float) -> tuple[float, float]:
    """Autocorrelation comb search: beat lag plus 2-4x harmonics, log prior."""
    x = bb - bb.mean()
    n = len(x)
    if n < 8 or not np.any(x):
        return 120.0, 0.0
    spec = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(spec * np.conj(spec))[:n]
    ac = ac / (ac[0] or 1.0)
    frames = np.arange(n, dtype=np.float64)
    top = n - 1

    def ac_at(lag: float) -> float:
        return float(np.interp(lag, frames, ac)) if 0.0 < lag < top else 0.0

    best_bpm, best_score = 120.0, -1.0
    for bpm in np.arange(55.0, 215.0, 0.25):
        lag = 60.0 / (bpm * hop_s)
        comb = (ac_at(lag) + 0.5 * ac_at(2 * lag)
                + 0.33 * ac_at(3 * lag) + 0.25 * ac_at(4 * lag))
        prior = float(np.exp(-(np.log2(bpm / 120.0) / 0.9) ** 2))
        score = comb * (0.7 + 0.3 * prior)
        if score > best_score:
            best_score, best_bpm = score, float(bpm)
    return round(best_bpm, 2), round(best_score, 3)


def hat_is_open(idx: int, env_hi: np.ndarray, hop_s: float) -> bool:
    win = round(0.05 / hop_s)
    end = min(len(env_hi), idx + win + 1)
    top_i = idx + int(np.argmax(env_hi[idx:end]))
    top = float(env_hi[top_i])
    if top <= 0:
        return False
    limit = min(len(env_hi) - 1, top_i + round(0.5 / hop_s))
    j = top_i + 1
    while j <= limit and env_hi[j] >= 0.06 * top:
        j += 1
    return (j - top_i) * hop_s >= OPEN_HAT_S


def jumps_db(energy: np.ndarray, idx: np.ndarray, floor_rel: float = 1e-4) -> np.ndarray:
    """Energy rise (dB) at each onset frame: post-onset max vs pre-onset mean."""
    floor = floor_rel * float(energy.max()) + 1e-15
    n = len(energy)
    out = np.empty(len(idx), dtype=np.float64)
    for k, i in enumerate(idx):
        i = int(i)
        post = float(energy[max(0, i - 2): min(n, i + 8)].max())
        pre = float(energy[max(0, i - 9): max(1, i - 3)].mean())
        out[k] = 10.0 * np.log10((post + floor) / (pre + floor))
    return out


def prominences(jumps: np.ndarray) -> np.ndarray:
    ref = float(np.percentile(jumps, 95)) if len(jumps) else 0.0
    return jumps / (ref or 1.0)


def velocity_of(prom: float) -> int:
    return int(np.clip(45 + 70 * prom, 30, 127))


def grid_phase(events: list[tuple[float, int, int]], grid: float) -> float:
    """Circular mean of hit positions modulo the grid, in grid units."""
    if not events:
        return 0.0
    ang = np.array([2.0 * np.pi * ((t / grid) % 1.0) for t, _n, _v in events])
    return float(np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) / (2.0 * np.pi)) % 1.0


def transcribe(audio: str, *, bpm: float | None, quantize: bool,
               sens: float, start: float | None, end: float | None) -> dict:
    mono, sr = load_mono(audio, start, end)
    pad_s = WIN_S  # prepend silence so a hit at t=0 is still detectable
    mono = np.concatenate([np.zeros(round(pad_s * sr), dtype=np.float32), mono])
    log_s, freqs, hop_s, win_s = log_spectrogram(mono, sr)
    fl = {name: band_flux(log_s, freqs, lo, hi) for name, (lo, hi) in BANDS.items()}
    kick_f = unit_flux(fl["kick"])
    snare_f = 0.5 * unit_flux(fl["body"]) + unit_flux(fl["crack"])
    hat_f = unit_flux(fl["hat"])
    importance = kick_f + snare_f + hat_f
    est_bpm, conf = estimate_bpm(importance, hop_s)
    use_bpm = float(bpm) if bpm else est_bpm

    raw: list[int] = []
    for flux, s in ((kick_f, sens), (snare_f, sens * 1.1), (hat_f, sens * 0.9)):
        raw.extend(find_onsets(flux, hop_s, s).tolist())
    idx = merge_candidates(np.array(raw, dtype=int), importance)

    en = {name: band_energy(log_s, freqs, lo, hi) for name, (lo, hi) in BANDS.items()}
    prom = {name: prominences(jumps_db(en[name], idx)) for name in BANDS} if len(idx) else {}

    events: list[tuple[float, int, int]] = []
    for k, i in enumerate(idx):
        i = int(i)
        pk, pb = float(prom["kick"][k]), float(prom["body"][k])
        pc, ph = float(prom["crack"][k]), float(prom["hat"][k])
        if max(pk, pb, pc, ph) < 0.30:  # not a real hit in any band
            continue
        is_hat = ph >= 0.45
        is_snare = (pc >= 0.55 and pb >= 0.35) or pc >= 0.85
        is_kick = pk >= 0.35 and pk >= 0.70 * (pc if is_snare else 0.0)
        t = max(0.0, i * hop_s + 0.5 * win_s - pad_s)
        if is_kick:
            events.append((t, GM_NOTE["kick"], velocity_of(pk)))
        if is_snare:
            events.append((t, GM_NOTE["snare"], velocity_of(max(pc, 0.5 * pb))))
        if is_hat:
            note = GM_NOTE["open_hat"] if hat_is_open(i, en["hat"], hop_s) else GM_NOTE["closed_hat"]
            events.append((t, note, velocity_of(ph)))

    far = 0
    if quantize and events:
        grid = 60.0 / use_bpm / 4.0
        # real recordings are not phase-locked to t=0: align the 16th grid to the
        # circular mean of the hit positions before snapping
        phase = grid_phase(events, grid)
        far = 0
        snapped: dict[tuple[int, int], int] = {}
        for t, note, vel in events:
            pos = t / grid - phase
            slot = round(pos)
            if abs(slot - pos) > 0.35:
                far += 1  # off-grid: in a mix this is usually guitar / vocal, drop it
                continue
            key = (slot, note)
            snapped[key] = max(snapped.get(key, 0), vel)
        events = [(max(0.0, (slot + phase) * grid), note, vel)
                  for (slot, note), vel in snapped.items()]
    events.sort()

    counts = {note: sum(1 for _t, n, _v in events if n == note) for note in sorted(GM_CHAR)}
    return {
        "audio": str(audio), "sr": sr, "duration_s": round(len(mono) / sr - pad_s, 2),
        "est_bpm": est_bpm, "conf": conf, "bpm": use_bpm,
        "events": events, "counts": counts, "far_from_grid": far,
    }


def fmt_grid(events: list[tuple[float, int, int]], bpm: float, bars: int) -> str:
    grid = 60.0 / bpm / 4.0
    phase = grid_phase(events, grid)
    cells: dict[int, list[str]] = {}
    for t, note, _vel in events:
        slot = round(t / grid - phase)
        if 0 <= slot < bars * 16:
            cells.setdefault(slot, []).append(GM_CHAR.get(note, "?"))
    lines = []
    for bar in range(bars):
        slots = [cells.get(bar * 16 + k) for k in range(16)]
        if not any(slots):
            continue
        row = " ".join(f"{''.join(sorted(s)) if s else '.':<2}" for s in slots).rstrip()
        lines.append(f"  bar {bar + 1:>2} | {row}")
    return "\n".join(lines) if lines else "  (no hits in the first bars)"


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def write_smf(path: Path, events: list[tuple[float, int, int]], bpm: float,
              tpq: int = 480, channel: int = 9, label: str = "drumtranscribe") -> None:
    """Write a format-0 Standard MIDI File on the GM percussion channel."""
    us_per_q = round(60_000_000 / bpm)
    track: list[tuple[int, int, bytes]] = []
    name = label.encode()
    track.append((0, 0, b"\xFF\x03" + _vlq(len(name)) + name))
    track.append((0, 0, b"\xFF\x51\x03" + us_per_q.to_bytes(3, "big")))
    for t, note, vel in events:
        tick = round(t * tpq * bpm / 60.0)
        track.append((tick, 1, bytes([0x90 | channel, note, max(1, min(127, vel))])))
        track.append((tick + 60, 0, bytes([0x80 | channel, note, 0])))
    last_tick = max((tk for tk, _o, _b in track), default=0)
    track.append((last_tick + 1, 2, b"\xFF\x2F\x00"))
    track.sort(key=lambda e: (e[0], e[1]))

    body = bytearray()
    prev = 0
    for tick, _order, data in track:
        body += _vlq(tick - prev) + data
        prev = tick
    header = (b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big")
              + (1).to_bytes(2, "big") + tpq.to_bytes(2, "big"))
    path.write_bytes(header + b"MTrk" + len(body).to_bytes(4, "big") + bytes(body))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("audio", help="reference audio (wav/mp3/flac/ogg via soundfile)")
    ap.add_argument("--out", default=None,
                    help="output .mid (default: scratch/<stem>.drums.mid)")
    ap.add_argument("--bpm", type=float, default=None,
                    help="tempo for quantization / MIDI (default: estimate)")
    ap.add_argument("--start", type=float, default=None, help="slice start, seconds")
    ap.add_argument("--end", type=float, default=None, help="slice end, seconds")
    ap.add_argument("--sensitivity", type=float, default=0.30,
                    help="onset threshold on 0-1 normalized band flux (default 0.30)")
    ap.add_argument("--no-quantize", action="store_true",
                    help="keep raw onset times instead of snapping to 16ths")
    ap.add_argument("--bars", type=int, default=4,
                    help="how many bars of text grid to print (default 4)")
    a = ap.parse_args()

    res = transcribe(a.audio, bpm=a.bpm, quantize=not a.no_quantize,
                     sens=a.sensitivity, start=a.start, end=a.end)
    out = Path(a.out) if a.out else ROOT / "scratch" / f"{Path(a.audio).stem}.drums.mid"
    write_smf(out, res["events"], res["bpm"])

    c = res["counts"]
    total = len(res["events"])
    print(f"audio: {res['audio']}  ({res['duration_s']}s @ {res['sr']} Hz)")
    src = "given" if a.bpm else f"estimated {res['est_bpm']}, conf {res['conf']}"
    print(f"tempo: {res['bpm']} BPM ({src}; override with --bpm)")
    print(f"hits: kick {c.get(36, 0)} | snare {c.get(38, 0)} | closed hat {c.get(42, 0)}"
          f" | open hat {c.get(46, 0)} | total {total}")
    if not a.no_quantize:
        print(f"quantized to 16ths; dropped {res['far_from_grid']} hits too far off the grid"
              " (bad estimate? pass --bpm, or --no-quantize to keep them)")
    print(f"wrote: {out}  (SMF format 0, channel 10, notes 36/38/42/46)")
    print(fmt_grid(res["events"], res["bpm"], a.bars))
    return 0


if __name__ == "__main__":
    sys.exit(main())
