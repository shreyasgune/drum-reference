-- probe: discover ReaPlugs parameter names/ranges. Runs on a temp track, never saves.
local D = (debug.getinfo(1, "S").source or ""):sub(2):match("^(.*)[/\\][^/\\]*$") or "."
local ROOT = D:match("^(.*)[/\\][^/\\]*$"):match("^(.*)[/\\][^/\\]*$") or ".."
local f = io.open(ROOT .. "/scratch/fxparams.txt", "w")
local function w(...)
  local args = { ... }
  for i = 1, #args do f:write(tostring(args[i])) end
  f:write("\n")
end

reaper.InsertTrackAtIndex(reaper.CountTracks(0), false)
local tr = reaper.GetTrack(0, reaper.CountTracks(0) - 1)

local candidates = {
  { "ReaEQ", { "ReaEQ (Cockos)", "ReaEQ", "VST: ReaEQ (Cockos)" } },
  { "ReaComp", { "ReaComp (Cockos)", "ReaComp", "VST: ReaComp (Cockos)" } },
  { "ReaXcomp", { "ReaXcomp (Cockos)", "ReaXcomp", "VST: ReaXcomp (Cockos)" } },
  { "ReaGate", { "ReaGate (Cockos)", "ReaGate", "VST: ReaGate (Cockos)" } },
  { "ReaLimit", { "ReaLimit (Cockos)", "ReaLimit", "VST: ReaLimit (Cockos)" } },
}

for _, entry in ipairs(candidates) do
  local label, names = entry[1], entry[2]
  local idx = -1
  local used = ""
  for _, nm in ipairs(names) do
    idx = reaper.TrackFX_AddByName(tr, nm, false, -1)
    if idx and idx >= 0 then
      used = nm
      break
    end
  end
  w("=== ", label, " -> idx=", tostring(idx), " matched='", used, "'")
  if idx and idx >= 0 then
    local _, fxn = reaper.TrackFX_GetFXName(tr, idx, "")
    w("   fname=", fxn)
    local np = reaper.TrackFX_GetNumParams(tr, idx)
    w("   nparams=", np)
    for p = 0, np - 1 do
      local _, pn = reaper.TrackFX_GetParamName(tr, idx, p, "")
      local val, mn, mx = reaper.TrackFX_GetParam(tr, idx, p)
      w(string.format("   [%d] %-30s cur=%g  min=%g  max=%g", p, pn, val, mn, mx))
    end
    if label == "ReaEQ" then
      for bt = 0, 1 do
        for band = 0, 7 do
          local parts = {}
          for pt = 0, 6 do
            local ok, v = reaper.TrackFX_GetEQParam(tr, idx, bt, band, pt)
            table.insert(parts, string.format("%d=%s", pt, tostring(v)))
          end
          w(string.format("   EQPARAM bt=%d band=%d: %s", bt, band, table.concat(parts, " ")))
        end
      end
    end
  end
end
f:close()
-- project is dirty now: quitting would prompt, so the harness kills us instead.
