# FSLeyes viewer: status (2026-12-08)

**Status: planning done, no code written yet.** Goal: replace `ASE_Viewer.m` and make FSLeyes the default viewer for everything in `session_ase`. Full plan: [ASE Viewer → FSLeyes Plugin Plan](https://claude.ai/artifact/Pkq2MAdkuVLfoQ2sZV4PaP).

## Why the pipeline changes first

- `ASE_fitting` never saves the data it fits (`ase_sorted`). `ASE_Viewer` rebuilds it with `combineAseReps` and gets it wrong in two ways:
  - with `averageReps`, it averages without `useMask`, so repetitions the fit excluded are included;
  - with `dBCorr` (the default since 2026-12-07), it skips the z-shim correction (divide by F, NaN below `Fcut`), so the plotted points sit off the fit curves.
- Provenance records exist only for stages 8–9 and `makeRegionSeg`; frame information is spread over `ase_hdr.json`, `.1D` files and the manifest.

## Decisions

- The viewer shows only what is on disk; it computes nothing. A fit without `aseSorted` has no 1D plot.
- `ASE_fitting` saves `aseSorted` (before the `frameMask` step) and the fractional ROI membership (sparse matrix + region names), both listed in the fit manifest. `saveSorted`: on in `aseFit.sh`, off in `aseSweep.sh` unless asked.
- Every NIfTI in `session_ase` gets a sidecar `provenance/<name>.json`: the existing record plus `description`, `manifest`, `frames` (one row per volume, with the 4th-dimension axis and unit) and display settings (FSLeyes built-in colour map, range, lookup table). One manifest per directory.
- Plugin: Python package `fsleyes_ase/` in this repo, `pip install -e` into FSL's Python, FSLeyes entry points. Parts: 1D plot view, info panel (selected overlay: description, header, provenance status, current frame's row), manifests panel (manifests of the loaded overlays, each once), session loader with presets.
- Works on any folder laid out like `session_ase`; recognises `asesync` placeholders (0 bytes + `user.asesync` attribute) and offers download via `asepull`.
- Presets: built-ins in the repo (Fit review, Preprocessing QC, Motion QC, Z-shim); user presets in `~/.config/ase_fsleyes/presets/`.
- 1D plot: follows the selected overlay's fit run; option to stack plots that share a 4th-dimension unit; click a point to go to that frame; toggles; PNG / SVG / CSV export; voxel / ROI switch.
- FSLeyes built-in colour maps (MATLAB parula, jet and custom maps dropped); FSLeyes default display space.

## Storage (estimates, not measured)

| file | now | planned |
|---|---|---|
| `aseSorted` (per fit) | 385 MB float32 | ~65 MB: int16 + scale, 0 outside `ase_brain_mask` and for z-shim-excluded entries, gzip |
| fit maps + coefficients (per fit) | ~60 MB, uncompressed (`writeMap.m` / `writeVec.m`) | ~20 MB, gzip |
| raw `ase_<series>.nii` | ~193 MB (2 echoes) | gzip, rewriting provenance inputs in the same step so nothing turns stale |
| sweep per-window image sets | ~390 MB each | deleted after `--collect` unless `--keepImages` |

Old fit runs are listed by a storage report, never deleted automatically.

## Next steps

1. Storage report on one subject (replace the estimates above).
2. `ASE_fitting`: write `aseSorted`, ROI membership, compressed maps, sidecars.
3. `aseProvenance.py write`: `--description`, `--manifest`, `--frames`; records for stages 1–7; `backfill` for existing sessions.
4. Plugin, voxel mode first; then ROI mode, presets, placeholders.
5. Check the FSLeyes location-listener and world-to-voxel calls against the installed version.
