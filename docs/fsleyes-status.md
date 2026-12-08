# FSLeyes viewer build: status and open questions (2026-12-08)

Branch `claude/jolly-gates-yqlxvl`. Plan: the "ASE Viewer → FSLeyes Plugin Plan" doc (claude.ai artifact). User docs: [fsleyes.md](fsleyes.md).

## Status

| plan step | state | commit |
|---|---|---|
| 1. Fit saves `_aseSorted` + ROI membership; `.nii.gz` outputs | done; MATLAB tests and a real fit (bch046) checked | 52c6326 |
| 3. Sidecars per file, manifests per directory, backfill | done, tested (Python) | e0b50d4 |
| 2. FSLeyes plugin (`fsleyes_ase/`): ASE plot, info / manifests / session-files panels, presets, launcher, `aseView.sh` default | done; tested headless (1.20) and on macOS (1.18) with real data | 5899e4a |
| 4. Storage: report, sweep image-set cleanup, compress old fit runs | done except raw-series gzip (question 1) | 422342b |
| Docs (`fsleyes.md`, `outputs.md`, `settings.md`, `decisions.md`, README, pipeline) | done | 2360919 |

### Tests

- Python: every `Tests/test_*.py` passes (`python3 Tests/<file>`; the asesync tests skip without gfind / rsync).
- Plugin: `cd fsleyes_ase && $FSLDIR/bin/python -m unittest tests.test_core tests.test_gui` (pytest also works where installed). The GUI smoke test runs under xvfb on Linux; on macOS set `DISPLAY=:0` to run it (it opens a window briefly) and give `ASE_GUI_OUT` an existing folder. It loads the Fit review preset of a synthetic session; opens the panels; checks voxel and ROI plots, readout, zoom kept and Home, Show region, and the frames row.
- MATLAB (R2025b, macOS, 2026-12-08): `runtests('Tests')` → 90 passed, including `test_fitViewerOutputs` (4).
- Real fit (bch046, run `20261208_100720_test`, 2026-12-08): every expected output written; `_aseSorted` int16, 32 MB, exactly the 97,637 voxels of `ase_brain_mask`; maps `.nii.gz`; a provenance record per file. Read with `fitrun.FitRun`: 196 frames as in the manifest; in all 156 fitted regions the ROI signal from `_roiMembership` uses the fit's long frames (`nFrames_L` equal) and its mean residual against the ROI fit is ≈ 0 (max 6e-4 in log S); RMS 3% (median) off `RMS_L` because the ROI fit weights frames by z-shim F², which are not saved.
- The fit's maps cover more voxels than the brain mask (bch046: 44k map voxels outside it); there the voxel plot says the voxel is outside the brain mask instead of "No valid points".
- Viewed on macOS (FSLeyes 1.18) on bch046: Fit review preset, plot, panels, provenance check in the mirror.
- Sidecars backfilled on the cluster for every session (2026-12-08).
- **Not yet tried on real data:** the Motion QC, Preprocessing QC and Z-shim presets; Save ASE preset.

### Changes after the check-in (2026-12-08)

- Plot: zoom toolbar (zoom kept across cursor moves until Home); black fit lines behind points at 60% opacity, one legend entry per echo's fit; the current frame's point marked in green; legend margin fitted to the legend; "outside the brain mask" where no data is saved; wider Mode and region menus.
- Overlays matched to fit runs by resolved path (the current frame was lost behind links: macOS `/var`, the Dropbox alias).
- Provenance check in the asesync mirror: cluster paths read under the mirror; files not downloaded give *unverified* or *probably stale*, not *stale*.

### To pick up on another machine

```bash
git fetch origin claude/jolly-gates-yqlxvl && git checkout claude/jolly-gates-yqlxvl
$FSLDIR/bin/python -m pip install -e fsleyes_ase           # once per machine
```
Then open a session: `bash BashFiles/aseView.sh <subject>`.

Known quirk: under xvfb FSLeyes does not exit on Close (plain FSLeyes too, not the plugin); the GUI test ends with `os._exit`.

## Decisions (check-in 2026-12-08)

1. **Raw series gzip:** leave raw `ase_<series>.nii` as is; `compress` touches only old fit runs.
2. **`_aseSorted` encoding:** int16 with a scale factor, brain mask only (kept).
3. **Sweeps** don't save `_aseSorted`; `--saveSorted` to keep (kept).
4. **Sweep cleanup:** delete per-window sets after a successful `--collect` by default; `--keepImages` keeps them; stale flags on those fits are accepted (kept).
5. **Colour maps:** `brain_colours_x_rain` / `brain_colours_diverging_bwr` / `hot` (kept).
6. **Fit review underlay:** `ase_base` on the ASE grid (kept).
7. **ROI mode** starts on the region with the largest share at the cursor (kept).
8. **MATLAB viewer:** retire `ASE_Viewer.m` and `--matlab` once FSLeyes has been checked on real data (and macOS).
9. **Other build decisions** (sidecars from one table, fit records by `aseFit.sh`, "provenance unknown" records, runscript launcher): kept.
