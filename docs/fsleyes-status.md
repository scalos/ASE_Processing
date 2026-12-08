# FSLeyes viewer build: status and open questions (2026-12-08)

Branch `claude/jolly-gates-yqlxvl`. Plan: the "ASE Viewer → FSLeyes Plugin Plan" doc (claude.ai artifact). User docs: [fsleyes.md](fsleyes.md).

## Status

| plan step | state | commit |
|---|---|---|
| 1. Fit saves `_aseSorted` + ROI membership; `.nii.gz` outputs | done; MATLAB unit tests pass, real fit not yet run | 52c6326 |
| 3. Sidecars per file, manifests per directory, backfill | done, tested (Python) | e0b50d4 |
| 2. FSLeyes plugin (`fsleyes_ase/`): ASE plot, info / manifests / session-files panels, presets, launcher, `aseView.sh` default | done, tested headless | 5899e4a |
| 4. Storage: report, sweep image-set cleanup, compress old fit runs | done except raw-series gzip (question 1) | 422342b |
| Docs (`fsleyes.md`, `outputs.md`, `settings.md`, `decisions.md`, README, pipeline) | done | 2360919 |

### Tests

- Python: `python3 -m pytest Tests` → 75 passed, 46 skipped (asesync tests need gfind / rsync).
- Plugin: `cd fsleyes_ase && python -m pytest tests` → 22 passed, including a GUI smoke test in FSLeyes 1.20 under xvfb on a synthetic session: preset loads, panels open, voxel and ROI plots, readout, Show region, frames row in the info panel.
- MATLAB (R2025b, macOS, 2026-12-08): `runtests('Tests')` → 90 passed, including `test_fitViewerOutputs` (4).
- Real fit (bch046, run `20261208_100720_test`, 2026-12-08): every expected output written; `_aseSorted` int16, 32 MB, exactly the 97,637 voxels of `ase_brain_mask`; maps `.nii.gz`; a provenance record per file. Read with `fitrun.FitRun`: 196 frames as in the manifest; in all 156 fitted regions the ROI signal from `_roiMembership` uses the fit's long frames (`nFrames_L` equal) and its mean residual against the ROI fit is ≈ 0 (max 6e-4 in log S); RMS 3% (median) off `RMS_L` because the ROI fit weights frames by z-shim F², which are not saved.
- The fit's maps cover more voxels than the brain mask (bch046: 44k map voxels outside it); there the voxel plot says the voxel is outside the brain mask instead of "No valid points".
- **Not yet checked:** the plugin on a real display on macOS (FSLeyes 1.18 here; tested headless in 1.20).

### To pick up on another machine

```bash
git fetch origin claude/jolly-gates-yqlxvl && git checkout claude/jolly-gates-yqlxvl
$FSLDIR/bin/python -m pip install -e fsleyes_ase           # once per machine
```
Then, in MATLAB: `runtests('Tests/test_fitViewerOutputs.m')`; fit one subject (`bash BashFiles/aseFit.sh --singleSubjID <id>`); open it (`bash BashFiles/aseView.sh <subject>`); for older sessions, `python3 BashFiles/aseProvenance.py backfill <allSubjDir>`.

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
