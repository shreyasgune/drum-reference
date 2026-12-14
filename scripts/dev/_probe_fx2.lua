-- probe 2: derive normalized-value -> displayed-value mappings for ReaPlugs
local D = (debug.getinfo(1, "S").source or ""):sub(2):match("^(.*)[/\\][^/\\]*$") or "."
local ROOT = D:match("^(.*)[/\\][^/\\]*$"):match("^(.*)[/\\][^/\\]*$") or ".."
local f = io.open(ROOT .. "/scratch/fxmap.txt", "w")
local function w(...)
  local args = { ... }
  for i = 1, #args do f:write(tostring(args[i])) end
  f:write("\n")
end

local tests = { 0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1 }

local function dump(tr, fx, label, plist)
  local _, nm = reaper.TrackFX_GetFXName(tr, fx, "")
  w("=== ", label, " (", nm, ")")
  for _, p in ipairs(plist) do
    local _, pn = reaper.TrackFX_GetParamName(tr, fx, p, "")
    local parts = {}
    for _, v in ipairs(tests) do
      reaper.TrackFX_SetParam(tr, fx, p, v)
      local _, s = reaper.TrackFX_GetFormattedParamValue(tr, fx, p, "")
      table.insert(parts, string.format("%g=%s", v, s))
    end
    w(string.format("  [%d] %-22s %s", p, pn, table.concat(parts, " | ")))
  end
end

reaper.InsertTrackAtIndex(reaper.CountTracks(0), false)
local tr = reaper.GetTrack(0, reaper.CountTracks(0) - 1)

local eq = reaper.TrackFX_AddByName(tr, "ReaEQ (Cockos)", false, -1)
dump(tr, eq, "ReaEQ", { 0, 1, 2, 3, 9, 10, 15 })

local cp = reaper.TrackFX_AddByName(tr, "ReaComp (Cockos)", false, -1)
dump(tr, cp, "ReaComp", { 0, 1, 2, 3, 4, 10, 11, 13, 14 })

local xc = reaper.TrackFX_AddByName(tr, "ReaXcomp (Cockos)", false, -1)
dump(tr, xc, "ReaXcomp", { 0, 1, 2, 3, 5, 6, 7, 8 })

local lm = reaper.TrackFX_AddByName(tr, "ReaLimit (Cockos)", false, -1)
dump(tr, lm, "ReaLimit", { 0, 1, 2 })

f:close()
