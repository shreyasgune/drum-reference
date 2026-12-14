-- verify: dump track/FX state of the loaded project (read-only)
local D = (debug.getinfo(1, "S").source or ""):sub(2):match("^(.*)[/\\][^/\\]*$") or "."
local ROOT = D:match("^(.*)[/\\][^/\\]*$"):match("^(.*)[/\\][^/\\]*$") or ".."
local f = io.open(ROOT .. "/scratch/verify.txt", "w")
for i = 0, reaper.CountTracks(0) - 1 do
  local tr = reaper.GetTrack(0, i)
  local _, tn = reaper.GetTrackName(tr)
  local fx = {}
  for j = 0, reaper.TrackFX_GetCount(tr) - 1 do
    local _, nm = reaper.TrackFX_GetFXName(tr, j, "")
    fx[#fx + 1] = nm:gsub("^VST: ", "")
  end
  local _, chunk = reaper.GetTrackStateChunk(tr, "", false)
  local sends = reaper.GetTrackNumSends(tr, 0)
  local recvs = reaper.GetTrackNumSends(tr, 1)
  f:write(string.format("%-14s vol=%.2f sends=%d recvs=%d fx=[%s]\n",
    tn, reaper.GetMediaTrackInfo_Value(tr, "D_VOL"), sends, recvs, table.concat(fx, " | ")))
end
f:close()
