# drum-reference

Giving a sample and getting a reference drum sound to match the tone of your favourite drummer.

> Proof of concept: a closed-loop REAPER pipeline that programmatically applies an
> EQ/comp drum-mix chain to an SSD5 multitrack project, renders it headlessly, and
> numerically drives the result toward a reference drum recording.

## Requirements

- **REAPER 7.x** (tested on 7.86; the macOS path is auto-detected, override with
  `REAPER_BIN=/path/to/REAPER`). No SWS/extension packs needed.
- **Steven Slate Drums 5** (`SSDSampler5` VST3i, 48-out) installed — the
  project's `Drums` track instantiates it. Without SSD5 the project still
  opens, but the Drums track stays silent. No SSD5 kit or groove is bundled:
  load any kit and drag a groove from your SSD5 groove library onto the
  `Drums` track (`gh-tone.RPP` ships with routing and FX chain only, no MIDI).
- **Python 3.11+** (tested 3.13) and the packages in `requirements.txt`:

  ```
  cd drum-reference
  uv venv                              # or: python3 -m venv .venv
  uv pip install -r requirements.txt   # or: .venv/bin/pip install -r requirements.txt
  ```

## What is in git

Tracked: the cleaned project template `gh-tone.RPP`, the scripts, docs and the
measurement/validation text files. **Not tracked** (see `.gitignore`): all raw
audio (`*.wav`, `*.mp3`, `*.flac`, …), your own projects and REAPER auto-backups
(`*.rpp` other than the template, `Backups/`), renders, `.venv/`, transcribed
MIDI (`*.mid`).

## Layout

```
gh-tone.RPP            REAPER project template: SSD5 -> 16 mic tracks -> DRUM BUS -> master
                       (routing + FX prebuilt, no MIDI groove, relative render path)
requirements.txt       Python deps for analyze.py / tune.py
scripts/
  gh-tone-chain.lua    ReaScript: (re)builds the whole chain from tables
  tune.py              closed loop: chain -> render -> measure -> adjust -> repeat
  analyze.py           audio profile + comparison (bands, tilt, stereo, transients)
  drumtranscribe.py    audio -> GM drum MIDI (kick/snare/hats), heuristic
  match_eq.lua         state file written by tune.py (9 bus EQ gains, limiter drive)
  _cli_quit.lua        helper used by headless runs only
  dev/                 probes used to map ReaPlugs normalized params -> real units
ref/
  reference-report.txt measured profile of the reference clip
  reference.json       same, machine-readable
scratch/
  tune.log             iteration log of the validated scratch run
  tuned-match_eq.lua   bus-EQ state from that run
```

Local-only (gitignored): renders (`render/*.wav`), A/B scratch audio, your own
saved copies of the project, `.venv/`.

## Signal flow in the project

```
Drums (SSD5, 48ch, no master send)
  └─ ch pairs -> Kick in/out, Snare Dir/Top/Btm/Rng, Tom 10/12/14/16,
     HH, Ride, Overheads, OH Room, OH Room B, SLR   (each: ReaEQ -> ReaComp)
        └─ post-fader send -> DRUM BUS
DRUM BUS: 4x ReaEQ (match EQ, 9 bands) -> ReaComp (glue 2:1) -> ReaLimit -> master
```

First-pass per-track design lives in `scripts/gh-tone-chain.lua` (edit there):
HP on everything (kick 30/45 Hz, snare 95–300 Hz, toms 55–90 Hz, cymbals
380–450 Hz, OH 150 Hz, rooms 200–250 Hz); kick +2.5 dB @ 62 Hz, −4 dB @ 330 Hz,
+4 dB @ 4.2 kHz; snare top +2.5 @ 190, −3.5 @ 480, +3.5 @ 3.2 k, +2.5 dB shelf
@ 9 k, 4:1 comp; toms +2 body / −3 box / +2 attack; rooms boosted (+2 / +1.5 /
+1 dB) and compressed 4:1; overheads −1.5 dB.

## How it runs

REAPER is driven entirely from the command line: Lua scripts passed as extra
arguments (`REAPER -nosplash proj.rpp script.lua ...`), then a headless render
with `-renderproject`. No GUI clicking required.

1. Open `gh-tone.RPP` in REAPER (pick a kit in SSD5 if prompted), load a groove
   from the SSD5 groove library, drag it onto the `Drums` track, save.
2. Render (the project is preset to `render/gh-tone-mix.wav` relative to its
   own folder, WAV 24-bit, entire project — the `render/` dir is created).
3. Run the loop (REAPER closed):

   ```
   cd scripts
   ../.venv/bin/python tune.py ../gh-tone.RPP /path/to/reference.mp3 ../render/gh-tone-mix.wav
   ```

   Re-running `tune.py` re-applies the whole chain, so edits to the per-track
   table in `gh-tone-chain.lua` take effect on the next pass. `gh-tone-chain.lua`
   can also be run from REAPER's Actions window (saves in place, does not quit).

Single-shot analysis:

```
.venv/bin/python scripts/analyze.py compare <candidate.wav> <reference.mp3>
```

Installing Python deps: see Requirements above (`pip install -r requirements.txt`).

## Closed-loop tuning — validated run

`tune.py` writes `match_eq.lua`, runs `gh-tone-chain.lua` headless, renders the
project, profiles the mix against the reference, moves the 9 bus EQ gains by
the negative of the band residuals and the ReaLimit threshold by the LUFS
error, and repeats. On the template's SSD5 groove vs. a 6 s reference drum loop
(`scratch/tune.log`):

| iter | worst band residual | LUFS (ref −14.47) | crest (ref 17.1) | side/mid (ref −12.0) |
|-----:|--------------------:|------------------:|-----------------:|---------------------:|
| 1 | 7.78 dB | −24.67 | 24.9 | −20.5 |
| 2 | 3.18 dB | −16.47 | 21.1 | −14.6 |
| 3 | 1.46 dB | −15.64 | 20.1 | −13.4 |
| 4 | 0.86 dB | −15.22 | 19.5 | −13.0 |
| 5 | 0.57 dB | −15.00 | 19.4 | −13.1 |

Tuner constants (`tune.py`): 8 max iterations, 1.5 dB band tol, 0.7 dB LUFS
tol, ±14 dB band-gain clamp, 0.9 damping, limiter threshold clamp −26…−0.1 dB.

## Drum transcription (optional)

`scripts/drumtranscribe.py` turns audio (a full song or a loop) into a
GM-percussion MIDI file — kick 36, snare 38, closed hat 42, open hat 46 — that
you can drop onto the `Drums` track in place of an SSD5 groove:

```
.venv/bin/python scripts/drumtranscribe.py /path/to/song.mp3 --bpm 158
```

How it works: log-STFT, per-band spectral flux (kick 30–130 Hz, snare shell
150–400 Hz, snare crack 1.5–5 kHz, hat 7–16 kHz) proposes onset candidates;
each onset is classified by its per-band energy jump (dB), hits are snapped to
a 16th grid at the estimated (or given) tempo (the grid is phase-aligned to the
hits, so it does not have to start at t=0; onsets more than 0.35 of a 16th off
the grid are dropped as guitar/vocal noise), and the note-ons are written as a
format-0 SMF on channel 10 by a stdlib writer (no `mido` needed). Output
defaults to `scratch/<name>.drums.mid` (gitignored) and a text grid of the
first bars is printed so you can eyeball the pattern.

Options: `--bpm` (recommended for steady tempos — the autocorrelation estimate
can land on half/double time), `--no-quantize`, `--start/--end` to slice a
section, `--sensitivity` (0.30 default), `--out`, `--bars`.

It is a heuristic, not a model trained on drums: validated on a synthetic
160 BPM test loop (kick/snare/8th hats/open hats, ground truth known) it
recovers kick 12/12, snare 8/8, open hat 2/2 and closed hats 29/30 with no
false hits when given `--bpm 160` (overall P 1.00 / R 0.98; the automatic
tempo estimate also lands on 160.25). On a 20 s excerpt of a dense commercial
full mix (Green Day, "Holiday", whose drum grid measures 146.6 BPM) it yields
123 on-grid hits — kick 53, snare 36, hats 34 — after dropping 26 off-grid
onsets traced to guitars/vocals; the beat grid comes out right but individual
hits still need cleaning in REAPER's MIDI editor. For simply feeding the tone
loop, an SSD5 groove or a hand-drawn pattern will usually beat it.

## Using a different reference

Nothing is tied to one reference; the clip is profiled fresh on every run. Any
format soundfile decodes works (wav/mp3/flac/ogg; convert m4a/aac first):

```
tune.py ../gh-tone.RPP /path/to/other-reference.wav ../render/gh-tone-mix.wav
```

Reference length: use a steady **8–16 s** loop (2–4 bars repeated) containing
all the kit elements you care about, no fills/crashes as outliers, leading
silence trimmed. `tune.py` warns below 4 s, above 60 s, or under 12 onsets
(short clips make the spectrum/onsets/LUFS noisy or undefined; long clips
average over intro/verse/fills).

Limits worth knowing:
- The loop fits **spectrum** (9 octave band gains) and **loudness** (limiter
  threshold) — nothing else. It can tighten dynamics but cannot add them back;
  against a very dynamic reference loosen the per-track ReaComp ratios in
  `gh-tone-chain.lua` first.
- Full-mix references still converge on band energy, but the EQ is then
  imitating melodic instruments with drums — fine as a tone target, odd as a mix.
- Reference must be stereo and at least ~0.4 s long (LUFS gating).
- Side/mid and attack/decay are measured and reported but not driven by the
  loop; widen with room tracks / M-S tooling by hand.

## Reference profile (6 s drum loop)

`ref/reference-report.txt`: LUFS −14.47, crest 17.15 dB, tilt −3.77 dB/oct,
centroid 663 Hz, side/mid −11.97 dB, corr 0.88, decay(−20 dB) ~200 ms,
bands (dB rel. total): −5.9 / −6.4 / −6.6 / −11.6 / −12.4 / −14.5 / −16.2 / −14.9 / −17.3.
Reads as a dense, bright, heavily compressed loop with a strong room tail.

## Caveats

- EQ/comp/limiting reaches the tonal *family* of the reference, not "sounds
  identical". Kit, samples, bleed and performance live inside SSD5 and are not
  reachable from ReaScript.
- The spectral match is a bus-level fit; per-track moves are a design choice
  and mostly matter once a real groove is playing.
- Measurement cannot hear; verify A/B by ear before trusting the last dB.

