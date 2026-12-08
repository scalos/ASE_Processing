# FSLeyes viewer build: status and open questions (2026-12-08)

Branch `claude/jolly-gates-yqlxvl`. Plan: the "ASE Viewer → FSLeyes Plugin Plan" doc (claude.ai artifact). User docs: [fsleyes.md](fsleyes.md).

## Status

| plan step | state | commit |
|---|---|---|
| 1. Fit saves `_aseSorted` + ROI membership; `.nii.gz` outputs | done, **MATLAB untested** | 52c6326 |
| 3. Sidecars per file, manifests per directory, backfill | done, tested (Python) | e0b50d4 |
| 2. FSLeyes plugin (`fsleyes_ase/`): ASE plot, info / manifests / session-files panels, presets, launcher, `aseView.sh` default | done, tested headless | 5899e4a |
| 4. Storage: report, sweep image-set cleanup, compress old fit runs | done except raw-series gzip (question 1) | 422342b |
| Docs (`fsleyes.md`, `outputs.md`, `settings.md`, `decisions.md`, README, pipeline) | done | 2360919 |

### Tests

- Python: `python3 -m pytest Tests` → 75 passed, 46 skipped (asesync tests need gfind / rsync).
- Plugin: `cd fsleyes_ase && python -m pytest tests` → 22 passed, including a GUI smoke test in FSLeyes 1.20 under xvfb on a synthetic session: preset loads, panels open, voxel and ROI plots, readout, Show region, frames row in the info panel.
- **Not run:** `Tests/test_fitViewerOutputs.m` and any real fit (no MATLAB in the build environment); the plugin on real data, on a real display, on macOS.

### To pick up on another machine

```bash
git fetch origin claude/jolly-gates-yqlxvl && git checkout claude/jolly-gates-yqlxvl
$FSLDIR/bin/python -m pip install -e fsleyes_ase           # once per machine
```
Then, in MATLAB: `runtests('Tests/test_fitViewerOutputs.m')`; fit one subject (`bash BashFiles/aseFit.sh --singleSubjID <id>`); open it (`bash BashFiles/aseView.sh <subject>`); for older sessions, `python3 BashFiles/aseProvenance.py backfill <allSubjDir>`.

Known quirk: under xvfb FSLeyes does not exit on Close (plain FSLeyes too, not the plugin); the GUI test ends with `os._exit`.

## Questions for the check-in

1. **Raw series gzip.** `compress` does not touch `ase_<series>.nii`: `rawNii` (`ase_%SERIES%.nii`) is fixed in `asePreProcess.sh`, `aseSweep.sh` and `aseSweepMotionDecide.m`, and gzipped raw files would be reconverted from DICOM. Change `rawNii` to `.nii.gz` for new sessions and migrate old ones (records' input paths and MD5s rewritten after checking the data)? Or leave raw as is?
2. **`_aseSorted` encoding:** int16 with a scale factor, brain mask only (≈ 65 MB per run). OK, or float32 (≈ 250 MB)?
3. **Sweeps** don't save `_aseSorted` (`--saveSorted` to keep). OK?
4. **Sweep cleanup** deletes per-window corrected sets after a successful `--collect` with no subjects left (`--keepImages` keeps them). Those fits then report as stale (missing input) in provenance. Acceptable, or keep the sets by default?
5. **Colour maps:** `brain_colours_x_rain` in place of parula, `brain_colours_diverging_bwr` for signed maps, `hot` for QC. Preferences?
6. **Fit review** shows `ase_base` (ASE grid) underneath, not the anatomy. Want the anatomy (`ase_base_al` / `anat_fs_brain`) instead, which resamples the maps?
7. **ROI mode** starts on the region with the largest share of the cursor voxel. OK?
8. **MATLAB viewer:** `aseView.sh` now defaults to FSLeyes, MATLAB behind `--matlab`. Retire `ASE_Viewer.m` once FSLeyes is checked on real data?
9. **Other decisions** in the table in [fsleyes.md](fsleyes.md#decisions-made-during-the-build) (sidecars from one table, fit records written by `aseFit.sh`, "provenance unknown" records, runscript launcher): any to revisit?
