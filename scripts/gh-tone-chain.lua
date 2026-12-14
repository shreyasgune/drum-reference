-- gh-tone-chain.lua
-- First-pass "Gavin Harrison / Porcupine Tree-ish" drum mix chain for the
-- SSD5 multitrack project. Idempotent: re-running rebuilds all FX on the
-- mic tracks and on the DRUM BUS. Run inside REAPER:
--   Actions -> Load ReaScript... -> Run
-- or headless:
--   REAPER -nosplash project.rpp gh-tone-chain.lua _cli_quit.lua

-- Resolve paths from this script's own location so the chain works from any
-- checkout: <repo>/scripts/gh-tone-chain.lua -> SCRIPTS = <repo>/scripts
local function script_dir()
  local src = debug.getinfo(1, "S").source or ""
  if src:sub(1, 1) == "@" then
    local p = src:sub(2):match("^(.*)[/\\][^/\\]*$")
    if p then return p end
  end
  return "."
end
local SCRIPTS = script_dir()
local logf = io.open(SCRIPTS .. "/chain-run.log", "w")
local function log(...)
  local args = { ... }
  for i = 1, #args do logf:write(tostring(args[i])) end
  logf:write("\n")
end

-- ---------------------------------------------------------------------------
-- Parameter value mappings (measured against REAPER 7.86 ReaPlugs)
-- ---------------------------------------------------------------------------
local function interp(pairs, x)
  if x <= pairs[1][1] then return pairs[1][2] end
  local n = #pairs
  if x >= pairs[n][1] then return pairs[n][2] end
  for i = 1, n - 1 do
    local x0, y0 = pairs[i][1], pairs[i][2]
    local x1, y1 = pairs[i + 1][1], pairs[i + 1][2]
    if x >= x0 and x <= x1 then
      local t = (x - x0) / (x1 - x0)
      return y0 + (y1 - y0) * t
    end
  end
  return pairs[n][2]
end

-- ReaEQ / ReaXcomp frequency: normalized -> Hz table, interpolated in log(Hz)
local FREQ_PAIRS = {
  { 20, 0.0 }, { 69.2, 0.1 }, { 228.3, 0.25 }, { 619.3, 0.4 }, { 1160.5, 0.5 },
  { 2146.2, 0.6 }, { 5332.2, 0.75 }, { 13161.4, 0.9 }, { 24000, 1.0 },
}
local LOGF = {}
for _, p in ipairs(FREQ_PAIRS) do LOGF[#LOGF + 1] = { math.log(p[1]), p[2] } end

local function nfreq(hz) return interp(LOGF, math.log(hz)) end
local function ngain(db) return (10 ^ (db / 20)) / 4 end      -- ReaEQ gain (amp = 4v)
local function nbw(oct) return oct / 4 end                    -- ReaEQ bandwidth (oct = 4v)

-- ReaComp
local function cthr(db) return 10 ^ (db / 20) end             -- amp = v
local function cratio(r) return (r - 1) / 99 end              -- ratio = 1 + 99v
local function catt(ms) return ms / 500 end                   -- ms = 500v
local function crel(ms) return ms / 5000 end                  -- ms = 5000v
local function cknee(db) return db / 24 end                   -- dB = 24v

-- ReaLimit
local function lthr(db) return (db + 60) / 72 end             -- -60..+12 dB linear
local function lceil(db) return (db + 24) / 24 end            -- -24..0 dB linear

-- ---------------------------------------------------------------------------
-- Signal flow helpers
-- ---------------------------------------------------------------------------
local function find_track(name)
  for i = 0, reaper.CountTracks(0) - 1 do
    local tr = reaper.GetTrack(0, i)
    local _, tn = reaper.GetTrackName(tr)
    if tn == name then return tr end
  end
  return nil
end

local function clear_fx(tr)
  for i = reaper.TrackFX_GetCount(tr) - 1, 0, -1 do
    reaper.TrackFX_Delete(tr, i)
  end
end

local function add_fx(tr, name)
  local idx = reaper.TrackFX_AddByName(tr, name, false, -1)
  if not idx or idx < 0 then
    log("ERROR: could not add FX: ", name)
    return nil
  end
  return idx
end

-- ReaEQ has a fixed 5-band layout:
--   band 1 low shelf   params [0]freq [1]gain [2]bw
--   band 2 peak        params [3]freq [4]gain [5]bw
--   band 3 peak        params [6]freq [7]gain [8]bw
--   band 4 high shelf  params [9]freq [10]gain [11]bw
--   band 5 high pass   params [12]freq [13]gain [14]bw
local function apply_eq(tr, fx, spec)
  local function band(off, b)
    reaper.TrackFX_SetParam(tr, fx, off, nfreq(b[1]))
    reaper.TrackFX_SetParam(tr, fx, off + 1, ngain(b[2]))
    reaper.TrackFX_SetParam(tr, fx, off + 2, nbw(b[3]))
  end
  band(0, spec.ls)
  band(3, spec.p1)
  band(6, spec.p2)
  band(9, spec.hs)
  reaper.TrackFX_SetParam(tr, fx, 12, nfreq(spec.hp))
  reaper.TrackFX_SetParam(tr, fx, 13, ngain(0))
  reaper.TrackFX_SetParam(tr, fx, 14, nbw(spec.hpbw or 2.0))
  reaper.TrackFX_SetParam(tr, fx, 15, 1.0)  -- global gain 0 dB
  reaper.TrackFX_SetParam(tr, fx, 16, 0)    -- bypass off
  reaper.TrackFX_SetParam(tr, fx, 17, 1.0)  -- wet 100%
end

local function apply_comp(tr, fx, c)
  reaper.TrackFX_SetParam(tr, fx, 0, cthr(c.thr))
  reaper.TrackFX_SetParam(tr, fx, 1, cratio(c.ratio))
  reaper.TrackFX_SetParam(tr, fx, 2, catt(c.att))
  reaper.TrackFX_SetParam(tr, fx, 3, crel(c.rel))
  reaper.TrackFX_SetParam(tr, fx, 4, 0)               -- pre-comp 0 ms
  reaper.TrackFX_SetParam(tr, fx, 10, 0)              -- dry -inf
  reaper.TrackFX_SetParam(tr, fx, 11, 1.0)            -- wet 0 dB
  reaper.TrackFX_SetParam(tr, fx, 13, (c.rms or 0) / 100) -- RMS size ms (0..100)
  reaper.TrackFX_SetParam(tr, fx, 14, cknee(c.knee or 0))
  reaper.TrackFX_SetParam(tr, fx, 15, 0)              -- auto makeup off
  reaper.TrackFX_SetParam(tr, fx, 16, 0)              -- auto release off
end

local function apply_limit(tr, fx, threshold_db, ceiling_db)
  reaper.TrackFX_SetParam(tr, fx, 0, lthr(threshold_db))
  reaper.TrackFX_SetParam(tr, fx, 1, lceil(ceiling_db))
  reaper.TrackFX_SetParam(tr, fx, 3, 0)   -- bypass off
  reaper.TrackFX_SetParam(tr, fx, 4, 1.0) -- wet
end

-- ---------------------------------------------------------------------------
-- Per-mic first pass: tight/punchy, controlled room, bright presence
--   ls/p1/p2/hs = { freq Hz, gain dB, bandwidth octaves }, hp = Hz
-- ---------------------------------------------------------------------------
local MIC_TRACKS = {
  "Kick in", "Kick out", "Snare Dir", "Snare Top", "Snare Btm", "Snare Rng",
  "Tom 10", "Tom 12", "Tom 14", "Tom 16", "Cymb: Hi Hat", "Cymb: Ride",
  "Overheads", "OH Room", "OH Room B", "SLR",
}

local CHAIN = {
  ["Kick in"] = { vol_db = 0, hp = 30,
    ls = { 62, 2.5, 1.2 }, p1 = { 330, -4.0, 0.9 }, p2 = { 4200, 4.0, 0.8 },
    hs = { 9000, 1.5, 1.5 }, comp = { thr = -14, ratio = 3, att = 6, rel = 100 } },
  ["Kick out"] = { vol_db = -1.0, hp = 45,
    ls = { 85, 2.0, 1.0 }, p1 = { 300, -4.5, 0.9 }, p2 = { 3600, 3.0, 0.8 },
    hs = { 8000, 0.5, 1.5 }, comp = { thr = -15, ratio = 3, att = 8, rel = 120 } },
  ["Snare Dir"] = { vol_db = 0, hp = 180,
    ls = { 220, 1.5, 1.0 }, p1 = { 600, -2.5, 1.0 }, p2 = { 3500, 2.5, 0.8 },
    hs = { 9000, 1.0, 1.5 }, comp = { thr = -15, ratio = 2, att = 5, rel = 100 } },
  ["Snare Top"] = { vol_db = 0, hp = 95,
    ls = { 190, 2.5, 1.0 }, p1 = { 480, -3.5, 0.9 }, p2 = { 3200, 3.5, 0.8 },
    hs = { 9000, 2.5, 1.6 }, comp = { thr = -15, ratio = 4, att = 4, rel = 80 } },
  ["Snare Btm"] = { vol_db = 0, hp = 300,
    ls = { 400, 0, 1.0 }, p1 = { 700, -2.0, 1.0 }, p2 = { 5000, 3.0, 0.8 },
    hs = { 10000, 1.0, 1.5 }, comp = { thr = -16, ratio = 3, att = 2, rel = 60 } },
  ["Snare Rng"] = { vol_db = 0, hp = 250,
    ls = { 400, 0, 1.0 }, p1 = { 650, -1.5, 1.0 }, p2 = { 4200, 2.5, 0.8 },
    hs = { 9000, 1.5, 1.5 }, comp = { thr = -15, ratio = 2, att = 5, rel = 100 } },
  ["Tom 10"] = { vol_db = 0, hp = 90,
    ls = { 165, 2.0, 1.0 }, p1 = { 520, -3.0, 0.9 }, p2 = { 4000, 2.5, 0.8 },
    hs = { 9000, 1.0, 1.5 }, comp = { thr = -15, ratio = 3, att = 8, rel = 120 } },
  ["Tom 12"] = { vol_db = 0, hp = 80,
    ls = { 135, 2.0, 1.0 }, p1 = { 480, -3.0, 0.9 }, p2 = { 3800, 2.5, 0.8 },
    hs = { 9000, 1.0, 1.5 }, comp = { thr = -15, ratio = 3, att = 8, rel = 120 } },
  ["Tom 14"] = { vol_db = 0, hp = 65,
    ls = { 105, 2.0, 1.0 }, p1 = { 430, -3.0, 0.9 }, p2 = { 3500, 2.0, 0.8 },
    hs = { 9000, 1.0, 1.5 }, comp = { thr = -15, ratio = 3, att = 10, rel = 140 } },
  ["Tom 16"] = { vol_db = 0, hp = 55,
    ls = { 88, 2.0, 1.0 }, p1 = { 390, -3.0, 0.9 }, p2 = { 3300, 2.0, 0.8 },
    hs = { 9000, 1.0, 1.5 }, comp = { thr = -15, ratio = 3, att = 10, rel = 140 } },
  ["Cymb: Hi Hat"] = { vol_db = 0, hp = 450,
    ls = { 500, 0, 1.0 }, p1 = { 2800, -2.0, 1.0 }, p2 = { 7000, 1.5, 1.0 },
    hs = { 10000, 2.0, 1.5 }, comp = { thr = -16, ratio = 2, att = 3, rel = 80 } },
  ["Cymb: Ride"] = { vol_db = 0, hp = 380,
    ls = { 500, 0, 1.0 }, p1 = { 2500, -1.5, 1.0 }, p2 = { 6000, 1.0, 1.0 },
    hs = { 10000, 1.5, 1.5 }, comp = { thr = -16, ratio = 2, att = 3, rel = 100 } },
  ["Overheads"] = { vol_db = -1.5, hp = 150,
    ls = { 200, 1.0, 1.2 }, p1 = { 380, -2.5, 1.0 }, p2 = { 3000, 1.0, 1.0 },
    hs = { 9500, 2.0, 1.5 }, comp = { thr = -16, ratio = 2, att = 15, rel = 180 } },
  ["OH Room"] = { vol_db = 2.0, hp = 220,
    ls = { 250, 1.0, 1.2 }, p1 = { 500, -1.5, 1.0 }, p2 = { 3500, 0.5, 1.0 },
    hs = { 9000, 0.5, 1.5 }, comp = { thr = -18, ratio = 4, att = 15, rel = 160 } },
  ["OH Room B"] = { vol_db = 1.5, hp = 250,
    ls = { 260, 0, 1.2 }, p1 = { 500, -1.5, 1.0 }, p2 = { 3500, 0, 1.0 },
    hs = { 9000, 0, 1.5 }, comp = { thr = -18, ratio = 4, att = 15, rel = 160 } },
  ["SLR"] = { vol_db = 1.0, hp = 200,
    ls = { 240, 1.0, 1.2 }, p1 = { 450, -1.0, 1.0 }, p2 = { 4000, 1.0, 1.0 },
    hs = { 9000, 0.5, 1.5 }, comp = { thr = -18, ratio = 3, att = 15, rel = 150 } },
}

-- DRUM BUS: glue + reference-matched EQ (gains from scripts/match_eq.lua)
local BUS_COMP = { thr = -12, ratio = 2, att = 20, rel = 200, knee = 2, rms = 0 }
local BUS_LIMIT = { threshold = -1.0, ceiling = -0.3 }
local MATCH_BANDS = { 40, 85, 160, 350, 700, 1400, 2800, 5600, 11000 }

-- ---------------------------------------------------------------------------
-- Build
-- ---------------------------------------------------------------------------
-- optional reference-match state written by scripts/tune.py
local match = { gains = { 0, 0, 0, 0, 0, 0, 0, 0, 0 }, vol_db = 0 }
local ok, res = pcall(dofile, SCRIPTS .. "/match_eq.lua")
if ok and type(res) == "table" and type(res.gains) == "table" and #res.gains == #MATCH_BANDS then
  match = res
  log("match_eq.lua loaded")
else
  log("match_eq.lua not found/valid -> neutral bus EQ")
end

reaper.Undo_BeginBlock()
reaper.PreventUIRefresh(1)

-- 1) mic tracks -------------------------------------------------------------
for _, name in ipairs(MIC_TRACKS) do
  local tr = find_track(name)
  if not tr then
    log("MISSING track: ", name)
  else
    clear_fx(tr)
    local eq = add_fx(tr, "ReaEQ (Cockos)")
    if eq then apply_eq(tr, eq, CHAIN[name]) end
    local cp = add_fx(tr, "ReaComp (Cockos)")
    if cp then apply_comp(tr, cp, CHAIN[name].comp) end
    reaper.SetMediaTrackInfo_Value(tr, "D_VOL", 10 ^ (CHAIN[name].vol_db / 20))
    log(string.format("mic %-14s fx=%d vol=%+.1f dB", name, reaper.TrackFX_GetCount(tr), CHAIN[name].vol_db))
  end
end

-- 2) DRUM BUS ---------------------------------------------------------------
local bus = find_track("DRUM BUS")
if not bus then
  reaper.InsertTrackAtIndex(1, true)
  bus = reaper.GetTrack(0, 1)
  reaper.GetSetMediaTrackInfo_String(bus, "P_NAME", "DRUM BUS", true)
  reaper.SetMediaTrackInfo_Value(bus, "I_NCHAN", 2)
  for _, name in ipairs(MIC_TRACKS) do
    local tr = find_track(name)
    if tr then
      reaper.CreateTrackSend(tr, bus)                      -- post-fader send
      reaper.SetMediaTrackInfo_Value(tr, "B_MAINSEND", 0)  -- mic -> bus only
    end
  end
  log("DRUM BUS created + routing")
else
  log("DRUM BUS found")
end

clear_fx(bus)
local g = match.gains
-- ReaEQ fixed layout gives LS + 2 peaks per instance; 4 instances cover 9 bands
local bus_eq_specs = {
  { ls = { 40, g[1], 1.0 }, p1 = { 85, g[2], 1.0 }, p2 = { 160, g[3], 1.0 }, hs = { 11000, 0, 1.5 }, hp = 20 },
  { ls = { 20, 0, 1.0 }, p1 = { 350, g[4], 1.0 }, p2 = { 700, g[5], 1.0 }, hs = { 11000, 0, 1.5 }, hp = 20 },
  { ls = { 20, 0, 1.0 }, p1 = { 1400, g[6], 1.0 }, p2 = { 2800, g[7], 1.0 }, hs = { 11000, 0, 1.5 }, hp = 20 },
  { ls = { 20, 0, 1.0 }, p1 = { 5600, g[8], 1.0 }, p2 = { 1000, 0, 1.0 }, hs = { 11000, g[9], 1.2 }, hp = 20 },
}
for _, spec in ipairs(bus_eq_specs) do
  local eq = add_fx(bus, "ReaEQ (Cockos)")
  if eq then apply_eq(bus, eq, spec) end
end
local cp = add_fx(bus, "ReaComp (Cockos)")
if cp then apply_comp(bus, cp, BUS_COMP) end
local lm = add_fx(bus, "ReaLimit (Cockos)")
if lm then
  -- limiter threshold doubles as the loudness drive (lower = louder / denser)
  local limit_thr = BUS_LIMIT.threshold
  if type(match.limit_thr_db) == "number" then limit_thr = match.limit_thr_db end
  apply_limit(bus, lm, limit_thr, BUS_LIMIT.ceiling)
  log(string.format("bus limiter threshold=%.2f dB ceiling=%.2f dB", limit_thr, BUS_LIMIT.ceiling))
end
reaper.SetMediaTrackInfo_Value(bus, "D_VOL", 10 ^ ((match.vol_db or 0) / 20))
log(string.format("bus fx=%d vol=%+.2f dB eq=[%s]", reaper.TrackFX_GetCount(bus), match.vol_db or 0,
  table.concat(g, ", ")))

reaper.PreventUIRefresh(-1)
reaper.Undo_EndBlock("Apply GH drum tone chain", -1)
reaper.Main_SaveProject(0, false)
log("project saved")
logf:close()
