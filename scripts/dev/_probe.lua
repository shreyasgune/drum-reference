-- probe: verify CLI-launched ReaScript can inspect the project, then quit
local D = (debug.getinfo(1, "S").source or ""):sub(2):match("^(.*)[/\\][^/\\]*$") or "."
local ROOT = D:match("^(.*)[/\\][^/\\]*$"):match("^(.*)[/\\][^/\\]*$") or ".."
local f = io.open(ROOT .. "/scratch/probe.txt", "w")
local function w(...)
  local args = { ... }
  for i = 1, #args do f:write(tostring(args[i])) end
  f:write("\n")
end
w("reaper=", reaper.GetAppVersion and reaper.GetAppVersion() or "?")
w("project=", select(1, reaper.EnumProjects(-1, "")))
w("tracks=", reaper.CountTracks(0))
for i = 0, reaper.CountTracks(0) - 1 do
  local tr = reaper.GetTrack(0, i)
  local _, name = reaper.GetTrackName(tr)
  w(string.format("  %d: %-14s fx=%d nchan=%d", i, name, reaper.TrackFX_GetCount(tr), reaper.GetMediaTrackInfo_Value(tr, "I_NCHAN")))
end
w("has TrackFX_AddByName=", tostring(reaper.TrackFX_AddByName ~= nil))
w("has TrackFX_SetEQParam=", tostring(reaper.TrackFX_SetEQParam ~= nil))
f:close()
reaper.Main_OnCommand(40004, 0) -- File: Quit REAPER (clean project -> exits)
