# Settings reference

Settings come in three layers, the later winning:

1. **`config/schema.json`**: every key, its section, type, default and meaning. Defaults live only here; the scripts keep none of their own.
2. **The study file**: what this study changes, mostly where its data are (`paths`), its subject selection (`group.select`) and its cluster account (`slurm`). `config/study.json` by default; `--config <file>` or `$HEMO_CONFIG` picks another, so another study or user needs no code changes.
3. **`--set key=value`** (any script, repeatable; `section.key` or a key name that is unique) and the scripts' own flags (e.g. `aseFit.sh --segNames`), which become `--set` too.

`lib/hemoConfig.py` merges the layers for every language: bash scripts load it through `lib/hemoConfigLib.sh`, MATLAB reads its merged JSON (`hemoLoadConfig.m`, `jsondecode`), Python imports it. It refuses unknown sections or keys, wrong types, values outside a key's choices and a missing `paths.allSubjDir`. Relative paths in `paths` are taken from `allSubjDir`. `hemoConfig.py docs` prints every key as tables; `hemoConfig.py get <section.key>` one value; `hemoConfig.py resolve` everything merged.

| section | holds |
|---|---|
| `paths` | where the study's data are: `allSubjDir`, `bidsRoot`, `dataList`, `segLUTs`, templates, `groupStatsDir`, `sweepRoot`, `logDir` ([sessions.md](sessions.md)) |
| `asl` | the ASL stage (`hemoAsl.sh`, [asl.md](asl.md)): FSL (`fslDir`), per acquisition the model's constants (`runs`), smoothing, calibration, motion correction and registration options, the ASE-grid maps |
| `anatomy` | the subject's anatomy, shared by every modality: the FreeSurfer recon (`hemoAnat.sh`: `fsRecon`, `derivedVolumes`; the session's links to them: `fsVolumes`), the segmentations (`segNames`), the registration target (`regBaseName`), tissue and brain masks (`xventName`, `qualityMaskNames`, `brainMaskSource`, …) |
| `ase.acquisition` | the ASE acquisition: `nEchos`, `echo1Col` (seeding `ase_run`), `scannerCode`, `commentScript` (read by `hemoConvert`), `B0` |
| `ase.files` | file and folder names inside a subject's ASE session (every ASE `*Name`, `rawNii`, `pattern_*`, `aseGridDir`, `segSuffix`, `fitsSubdir`, `outPref`, …). The file names include their subfolder (`preproc/ase_e%ECHO%_proc.nii.gz`): the session layout is these defaults (outputs.md, Session layout) |
| `ase.preproc` | ASE preprocessing choices: motion, base frame, registration to the anatomy, brain mask on the ASE grid |
| `ase.fit` | ASE fit options, read by `runASEFromConfig.m` |
| `matlab` | `matlabBin`, `matdir`, `matlabCompiled`, `matlabRuntime` |
| `group` | group statistics, painting and the group plots: `select`, `covariates`, `categorical`, `stats`, `minVox`, `minN`, `settingsCheck`, `paintStats`, `paintFillValue`, `colorBy`, `markerBy`, `subsetLine`, `wideTable` |
| `regional` | regional sources and reference regions (regional-sources.md) |
| `convert` | DICOM to BIDS (bids-convert.md) |
| `slurm` | cluster submission (slurm.md) |

**Modality sections** are named `<modality>.<part>` and nest in a study file and in the merged settings:
`{"ase": {"fit": {"Hct": 0.4}}}`; Python `cfg["ase"]["fit"]`, MATLAB `cfg.ase.fit`; `--set ase.fit.Hct=0.4`,
`hemoConfig.py get ase.fit.Hct`. A key name unique across sections also works alone (`--set Hct=0.4`). The layout
changed in schemaVersion 3 (2026-12-17, step C of architecture-plan.md): `acquisition`, `session`, `preproc` and
`fit` became `ase.acquisition`, `ase.files`, `ase.preproc` and `ase.fit`, with their anatomy keys moved to
`anatomy`. Older study files and `--set` names are refused with a hint, not translated.

- **Fit keys** can also be overridden with `aseFit.sh --fit key=value` (values are JSON), as before.
- **The `quality` block** merges key by key, e.g. `--fit 'quality={"enabled":true}'` or `--set ase.fit.quality.snr_min=5` keeps every other quality key. Unknown quality keys raise an error.
- **Every fit run records the merged settings** in `fits/<timestamp>/config_full.json`, and MATLAB's fit inputs in `config_resolved.json`. Submitted cluster runs keep theirs in `<run>/config.json`.
- **"auto" names** (`segNames`, `regBaseName`, `qualityMaskNames`, `brainMaskSource`) are resolved by the loader, once for every script, from the names `fsVolumes` gives aparc+aseg, wmparc, the brainstem and brainmask.
- **Session file names** are marked `"file"` in the schema; the loader lists them (`session_files`, also in the resolved JSON as `_sessionFiles`, with the ASE-grid names as `segNames_grid`, …) and the folders they use (`session_dirs`; bash: `sessionDirs`). MATLAB functions called without a name take it from there (`hemoSessionName`).

The tables below describe the keys by topic; the section each key belongs to is in the table above (`hemoConfig.py docs` lists them by section).

"Changed" marks defaults that differ from the pre-November-2026 pipeline; the reasons are in [decisions.md](decisions.md).

## Pipeline: data layout and preprocessing

| key | default | meaning |
|---|---|---|
| `allSubjDir` | required (study file: `/autofs/…/yen/hemoProc/derivatives/hemostat`) | the derivatives dataset: one folder per session, `sub-X/ses-Y/` ([sessions.md](sessions.md)). Since 2026-12-17 (step A2); before, `/autofs/…/yen/ase` with `<subject>/session_ase/` |
| `bidsRoot` | (study: `../..`, relative to `allSubjDir`) | the BIDS dataset whose sessions are processed ([bids-convert.md](bids-convert.md)) |
| `logDir` | `logs` (in `allSubjDir`) | run logs (`prepASE_failures_<timestamp>.txt`, `fitASE_failures_<timestamp>.txt`): preprocessing, fitting and `hemoSubmit.sh` write them here and `--retryMostRecent` looks here; empty: `allSubjDir` itself. Since 2026-12-14; older logs stay where they were. Sweeps keep theirs in the sweep's `logs/`. |
| `dataList` | empty | empty: every session of the BIDS dataset. Otherwise a file (in `allSubjDir`) of session IDs to process, one per line, `#` lines skipped |
| `echo1Col`, `nEchos` | 28, 2 | `echo1Col`: the column of `convert.seedList` (the legacy datalist) holding the echo-1 series, used only to seed `ase_run` ([sessions.md](sessions.md)). The echoes are the chosen run's `echo-1`…`echo-<nEchos>` files |
| `aseSubjDir` | `ase` (changed 2026-12-17; was `session_ase`) | the session's ASE folder, in `<allSubjDir>/sub-X/ses-Y/` |
| `scannerCode`, `commentScript` | 3, `Siemens_ase_XA30.sh` | decodes dTE / z-moment from the DICOM image comments, at conversion (`hemoConvert`, the `.comments.txt` beside each ASE echo) |
| `rawNii`, `pattern_dicomHdr`, `pattern_dteHdr` | `raw/ase_%SERIES%.nii.gz`, `raw/dcm_hdr_%SERIES%.json`, `raw/dcm_hdr_%SERIES%_dtes.txt` | names of the converted series and their headers |
| `hdrFileName` | `ase_hdr.json` | combined header (TEs, dTEs, z-moments, `SliceThickness_mm`) |
| `aseProcName`, `motionParamName` | `preproc/ase_e%ECHO%_proc.nii.gz`, `preproc/ase_e%ECHO%_mc.1D` | motion-corrected data and motion parameters |
| `volregOpts` | `-Fourier -twopass -twodup` | 3dvolreg options |
| **`motionMode`** | **`anchors`** (changed 2026-11-30) | `anchors`: 3dvolreg on the short-τ anchor frames only, transforms interpolated to the other frames, then the motion decision below, computed in MATLAB (`matlab/preproc/aseMotionDecide.m`; preprocessing then needs MATLAB, see `matlabBin`; the stage fails if MATLAB fails). See docs/motion-correction-plan.md. `echo1`: 3dvolreg on every echo-1 frame (the method from 2026-11-16 to 2026-11-30). Both apply echo 1's transforms to all echoes. `perEcho` was removed. |
| `motionMatName`, `motionApplyInterp` | `preproc/ase_e1_mc_mat.aff12.1D`, `wsinc5` | per-frame echo-1 transforms (`anchors`: interpolated, written whether applied or not); interpolation used when applying them |
| `motionAnchorMaxDTE` | 8 | `anchors`: sweep frames with dTE ≤ this (ms) are registered (8 ms: 18 frames, one every 5). Calibration stages 1b/1c measured 0–44 ms; 17 ms was the default from 2026-12-04 to 2026-12-07, then back to 8 ms (decisions.md, 2026-12-07) |
| `motionThreshLow` | 0 (config, until calibrated: always correct; script default 0.3) | `anchors`: largest brain displacement from the base frame (voxels: each component / voxel size) below this → no correction and no exclusion; the raw frames are used |
| `motionJumpThresh`, `motionJumpAction` | 0.5, `correct` (config, until calibrated; script default `exclude`) | displacement between consecutive anchors above this → the frames strictly between them are "in motion": `exclude` or `correct` |
| `motionJumpRule` | `displacement` | how a jump between consecutive anchors is detected: `displacement` (`motionJumpThresh`, voxels) or `parameters` (An's lab: any translation dS / dL / dP changes by more than `motionJumpTransMM` or any rotation by more than `motionJumpRotRad`) |
| `motionJumpTransMM`, `motionJumpRotRad` | 2, 0.04 | limits of the `parameters` rule, in mm and radians (An's lab: 2 mm, and 0.04 rad = 2 mm at 50 mm radius) |
| `motionThreshHigh`, `motionHighAction` | 3, `correct` (config, until calibrated; script defaults 1.0, `exclude`) | frames displaced more than this from the base frame (in motion or settled) → `exclude` or `correct` |
| `motionRepDropFrac` | 0.5 | a repetition with more than this fraction of its sweep frames excluded is dropped whole |
| `motionReportName` | `motion_qc/motion_report.png` | `anchors`: the per-subject motion figure (`matlab/preproc/motionReport.m`), redrawn whenever the decision is; empty = none |
| `motionCohortReportName` | `motion_cohort.png` | `anchors`, multi-subject runs: after all subjects, the cohort motion figure (and a `.csv` table) in `allSubjDir`, from every data-list subject with a decision file; a failure is only a warning; empty = none |
| `motionReportFullReg` | false | also register every echo-1 frame (about 2 min) and show it in grey in the report; report only, never used by the decision; saved as `motionFullMatName`, `motionFullParName` (`motion_qc/ase_e1_mc_full_mat.aff12.1D`, `motion_qc/ase_e1_mc_full.1D`). With a `correct` decision, every corrected frame is registered too (`motionAfterFullMatName`, `motionAfterFullParName`) and drawn next to the grey points |
| `motionAfterMatName`, `motionAfterParName` | `motion_qc/ase_e1_mc_after_mat.aff12.1D`, `motion_qc/ase_e1_mc_after.1D` | `correct` decisions, for the report: the corrected anchor frames registered to the base again (green curve: the motion left at the anchors) |
| `motionQC`, `motionQCVolumes`, `motionQCDir` | true, false, `motion_qc` | `motionQC`: summary images (3D, about 7 MB) for checking the correction in a viewer, raw and corrected side by side (outputs.md); remade whenever the correction is. `motionQCVolumes`: also keep the 4D images they are made from (about 100 MB per subject) |
| `motionAnchorMatName`, `motionAnchorParName`, `motionDecisionName`, `frameUseName` | `preproc/ase_e1_mc_anchor_mat.aff12.1D`, `preproc/ase_e1_mc_anchor.1D`, `preproc/ase_motion_decision.json`, `preproc/ase_frame_use.1D` | `anchors` outputs (see outputs.md) |
| `baseName` | `preproc/ase_base.nii.gz` | motion and registration reference: a raw echo-1 spin echo (`baseSpinEcho`) or any frame (`baseFrame`) |
| `baseSpinEcho`, `baseFrame` | `middle`, empty | the base is the spin echo of repetition `baseSpinEcho` (`1`, `2`, …) or `middle` (the spin echo nearest the middle of the series: frame 45 of 98 with 2 repetitions), so slow drift is split around it; `baseFrame` (0-based echo-1 frame) takes precedence when set (`baseFrame=0`: the first spin echo, the default before 2026-12-02). A change rebuilds `ase_base` and redoes the registration, brain mask, motion, segmentation and quality-mask stages; all displacements (and so `motionThreshLow` / `motionThreshHigh`) are measured from the base |
| `fsRecon`, `derivedVolumes`, `regTargetName`, `tissueMaskName` | `../../../o2co2_ase/fsrecon/{subject}_{session}` (study); T1, aseg, aparc+aseg, wmparc, brainstem, brainmask; `desc-regtarget_T1w`; `desc-tissue_mask` | **`hemoAnat.sh`** (the anatomy stage, [anatomy.md](anatomy.md)): the session's recon (BIDS labels; relative to `allSubjDir`), the volumes converted and their BIDS names. A study file adds to `derivedVolumes`; an empty name leaves a default out. |
| `fsVolumes` | T1, aseg, aparc+aseg, wmparc, brainstemSsLabels.v13.FSvoxelSpace, brainmask | `<recon volume>=<name>` pairs: the session's `anat/` links to the anatomy stage's outputs (`anatomy.derivedVolumes` names them by the same keys; preprocessing stops if one is missing or not current: run `hemoAnat.sh run`). `T1.mgz` and `aseg.mgz` are required; `aparc+aseg.mgz` is required when the xvent mask is used. A missing optional segmentation (e.g. no brainstem module) is left out with a warning. |
| `xventName`, `xventExcludeLabels` | `anat/anat_fs_xvent_mask.nii.gz`, every non-tissue label of FreeSurfer's color table (below) | tissue mask built from aparc+aseg: labelled voxels minus these labels. Unlabelled voxels (sulcal CSF, outside the brain) are 0 too. (CSF) fraction (quality bit 4) = 1 − this mask on the ASE grid: not only CSF, every non-tissue label. A mask made with other labels is rebuilt on the next run (its provenance records them). |
| `regBaseName` | `auto` | registration target. `auto`: `anat_fs_brain.nii.gz` in the folder of the `T1.mgz` entry of `fsVolumes` (T1 × step(aseg), 3dUnifize, built in stage 4) |
| **`registerDof`** | **12** | parameters of the ASE → anatomy registration: 12 (affine), 9 (shift, rotation, scale) or 6 (rigid). 12 matches the old route; a rigid fit misses the ~3–4% anterior–posterior compression of the EPI (report §3). Changing it re-registers on the next run. |
| `baseAlName`, `allineateOpts` | `anat/ase_base_al.nii.gz`, `-twopass -cost lpa+ -autoweight -fineblur 1 -cmass` | registered ASE base on the anatomy grid; 3dAllineate options (no `-warp`: set `registerDof`) |
| `tformName`, `tformApplyName` | `preproc/ase_base_al_mat.aff12.1D`, `…_inv_mat…` | forward and inverse transforms. Their settings are recorded in `<tformName without .aff12.1D>_settings.txt`; if the target, `registerDof` or `allineateOpts` change, the next run re-registers and redoes the brain mask (6), segmentations (8) and quality masks (9). |
| `segNames`, `aseGridDir`, `segSuffix`, `segLUTs` | `auto`; `anat_ase`; `_ase`; `GM_WM_long.txt` | segmentations moved to ASE space (NN) for the ROI table, as `<aseGridDir>/<name without folder><segSuffix>.nii.gz` (empty `aseGridDir`: beside the source; quality masks the same); empty `segNames` means no ROI stats. `auto`: `anat_fs_aparc_aseg`, `anat_fs_wmparc`, `anat_fs_bstem`. In `aseFit.sh`, a missing `<seg>_ase` file is left out with a warning (its ROIs are absent from the table); the subject is skipped only when none is found. |
| `qualityMaskNames` | `auto` | tissue-fraction masks resampled to the ASE grid (linear); CSF = 1 − fraction. `auto`: `xventName` |
| `brainMaskName`, `brainMaskSource`, `brainMaskThresh` | `preproc/ase_brain_mask.nii.gz`, `auto`, 0.5 | stage 6: whole-brain mask on the ASE grid. The source's brain (step(source) > 0) is resampled linearly with the inverse registration (a brain fraction per ASE voxel), thresholded at `brainMaskThresh`, and enclosed holes are filled. `auto`: the `brainmask.mgz` entry of `fsVolumes` (FreeSurfer's skull-stripped brain, which includes the sulcal CSF that aseg leaves out; required, a missing one fails the subject). The settings are recorded in `ase_brain_mask_settings.txt`; a change rebuilds the mask (and so redoes the motion decision). Empty `brainMaskName` = not made. Used for the motion decision and by `motionReport.m`. |
| `fitsSubdir`, `outPref` | `fits`, `ase_fit_results` | output folder (`<subject>/<aseSubjDir>/<fitsSubdir>/<timestamp>/`) and file prefix. `aseFit.sh --tag <label>` names the run folder `<timestamp>_<label>` so later steps can select it (`--fitTag`). |
| `matlabBin`, `matdir` | `matlab`, repo | MATLAB location; used by `aseFit.sh` and, with `motionMode=anchors`, by `asePreProcess.sh` stage 7 |
| **`B0`** | null = header `B0_T` (changed) | field strength (T) for t_crit and the OEF scale. By default the **actual** field from each subject's header, `B0_T` = ImagingFrequency / 42.577478518 MHz/T, written by `asePreProcess.sh`. It used to be the nominal `MagneticFieldStrength` (3). Set a number (or `aseFit.sh --B0`) to override. Headers without `B0_T` are rejected: rerun `asePreProcess.sh --regenHdr`. |

**Excluded labels (`xventExcludeLabels`, 2026-12-07).** Everything in `FreeSurferColorLUT.txt` that isn't brain or spinal-cord tissue,
so a segmentation that uses a rarer label is still handled. recon-all's aparc+aseg only uses those marked *.
- CSF and ventricles: 4*, 5*, 14*, 15*, 24* (CSF, mostly basal cisterns), 43*, 44*, 72* (5th ventricle), 122, 193, 197, 213, 215, 221,
  257, 259, 261, 701, 920, 931, 970
- choroid plexus: 31*, 63*
- blood: 30*, 62* (vessel), 168 (hematoma), 902 (artery), 914 (vein)
- exterior, undetermined, background: 1, 6, 29, 40, 45, 61, 224, 917
- head and other non-brain: 98 (dura), 118–121, 123–125, 127, 129–135, 140, 142–149, 151–154, 165, 167, 258, 260, 262–266, 883,
  901, 903, 904, 906–909, 911, 915, 916, 974, 975 (bone, air, fat, muscle, skin, eyes, sinuses, pituitary, …)

Kept as tissue: lesions, white-matter hypointensities and other intensity abnormalities, nerves, optic chiasm and tracts, spinal cord.

**Motion reruns (`motionMode=anchors`):** the decision file records the inputs of the anchor registration (raw echo 1, `ase_base`, the anchors, `volregOpts`) and of the decision (brain mask, thresholds, actions, `motionApplyInterp`). A later run redoes the registration only when the first group changed, the decision when only the second did, and resamples the echoes only when the applied correction changed; otherwise the stage is skipped.

**Re-running preprocessing stages:** `--regenNifti`, `--regenComments`, `--regenHdr`, `--regenMotion`, `--regenAnat` (old name `--regenTransfer`), `--regenRegister`, `--regenTransform`. Each one also forces the stages downstream of it. Without them, existing outputs are kept.

## Fit: model and frames

| key | default | meaning |
|---|---|---|
| `Hct`, `Hct_correction` | 0.42, 0.85 | large-vessel Hct × small/large-vessel ratio |
| `dChi_0` | 1.8e-7 | Δχ between fully oxygenated and fully deoxygenated blood (SI, per unit Hct) |
| `StO2_max` | 0.6 | sets t_c = 1/δω(1 − StO2_max), and t_crit = 1.5·t_c. Used **only** for the regime split. **Decided 2026-12-09:** the t_crit rule at 0.6 with `tCrit_buffer` [3, 12] stays the default ([decisions.md](decisions.md)); 0.6 is a typical, not a maximal, venous saturation. |
| **`tCrit_buffer`** | **`[3, 12]`** (changed from 3) | ms below / above t_crit that are excluded. A scalar means symmetric. |
| `tauRegimeEdges` | `[]` (from t_crit) | An override for comparisons (e.g. An Lab's `[15, 30]`); the default is the t_crit rule (decided 2026-12-09). `[L U]` ms: set the regime split directly, short \|τ\| ≤ L and long \|τ\| ≥ U (both inclusive, as An Lab's fixed 15 / 30 ms). Overrides `StO2_max` and `tCrit_buffer` for the split (`t_crit` is still written to the manifest; `regimeEdges` and `regimeEdgesSource` say which edges were used). With the defaults, t_crit ≈ 18.0 ms at the cohort's B0 gives short ≤ 15, long ≥ 31 ms in 20 of 23 subjects and 14 / 30 in 3 (B0 2.8947–2.8949 T); `[15, 31]` reproduces the default fit exactly (bch046, 2026-12-07). Echo 2's τ starts at 32 ms, so L only moves echo-1 frames, and the long design needs echo-1 long frames (U ≤ about 40). |
| `tauRange` | `[]` (all) | restrict τ to [min max] ms |
| `tauUsePts` | `[]` | 98 × nEchos 0/1 mask of frames to use. `aseFit.sh` also passes preprocessing's `preproc/ase_frame_use.1D` (pipeline key `frameUseName`; motion exclusion) when present: those frames are left out of the fits, the repetition noise (points not usable in every repetition) and the z-shim Gz fit, for every echo |
| **`zshimZeroFrameInFit`** | **false** (changed) | include the z-shim block's zero-moment frame (raw frame 96) in the regime fits |
| `averageReps` | false | average the repetitions before fitting (default: fit them stacked). Each dTE point averages the repetitions whose frame is usable; one is enough (since 2026-11-30; before, a frame excluded in one repetition dropped the point) |
| **`dBCorr`** | **true** (changed 2026-12-07) | through-slice z-shim correction, each echo with its own Gz (settings in `quality.zshim_*`). Safe only with the z-shim checks (bits 6–8) on at their calibrated values: `ASE_fitting` warns, without refusing, about every setting that weakens them (`zshimQCCheck`; warnings also in the manifest, `dBCorrQCWarnings`) |
| `physBd_R2`, `physBd_R2P`, `physBd_vCBV`, `physBd_OEF` | [0 Inf], [0 Inf], [0 1], [0 1] | plausible ranges: output maps are clipped to them, and the quality bit 0 test uses them |
| `physBdClipVal` | null | null = clip to the bound; a number = set out-of-range values to it |
| `normErr` | true | normalize the error map by mean signal |
| `nEchosUsed` | null (all) | fit only the first k echoes of the header (1: echo 1 alone, a single-echo reference); the other echo files are ignored, R2 is not estimated with one echo |
| `minOverlapFrac` | 0.25 | minimum fraction of an ASE voxel inside a region for it to count as a member |
| `fitOutputs` | maps, model, sorted, quality, zshim, tables | output groups written, each in its own folder of the run (outputs.md, Fit run); add `raw` for unclipped `_raw` maps and ROI columns. `sorted` is `_aseSorted` (about 65 MB, the data as fitted, for the FSLeyes plot) and, with `tables`, `_roiMembership.csv.gz`; `aseSweep.sh` leaves it out unless `--saveSorted` or a condition sets `fitOutputs`. Replaces `writeOpts`, `writeRawMaps` and `saveSorted` (2026-12-14) |
| `overwriteOpts` | every group | output groups whose files may be replaced |
| `compressOutputs` | true | write the run's images as `.nii.gz` (added 2026-12-08; before, `.nii`) |
| `sortedEncoding` | int16 | `int16`: scaled integers (slope in the header and the manifest), 0 = no value, only voxels in `brainMaskFile`; `single`: float32, NaN = no value |
| `brainMaskFile` | `""` (`aseFit.sh`: the session's `brainMaskName`, `preproc/ase_brain_mask.nii.gz`) | voxels kept in `_aseSorted` with int16; empty = every voxel with a value |
| `roiVoxelMedians` | true | the ROI table also gets the medians of the voxel maps (`OEF_med` …), even when no map is written (the voxel fits then run in memory); added 2026-12-03 |
| `warnSegIssues`, `verbose` | true, true | |

## Fit: `quality` block (`matlab/quality/qualityDefaults.m`)

**Master switches.** All off by default, so default outputs never depend on them:

| key | default | meaning |
|---|---|---|
| **`enabled`** | **true** (changed 2026-12-07) | build the voxel quality mask and apply it to ROI stats (turns on whatever diagnostics the enabled criteria need) |
| `repNoise` | false | write σ / SNR maps |
| `zshimEstimate` | false | write Gz maps without correcting |
| `fitExtensions` | false | write vCBV_quad, SEs, z, kZ and per-echo R2′ |
| `noiseWeighting` | false | weight ROI membership by echo-1 SNR² |
| `minVoxKept` | 5 | regions with fewer kept effective voxels get NaN |

**z-shim settings.** Used when `dBCorr` or a z-shim criterion is on:

| key | default | meaning |
|---|---|---|
| `zshim_GzRange`, `zshim_GzStep` | [−150 150], 1 | Gz search grid (µT/m) |
| `zshim_minMoments` | 4 | fewest usable z-shim frames (after motion exclusion) to fit Gz; fewer: Gz is NaN with a warning, or an error with `dBCorr` |
| `zshim_weightF2` | true | weight corrected frames by F² (false = old behaviour: unweighted, NaN below `zshim_Fmin`) |
| `zshim_Fcut` | 0.1 | frames with F below this are dropped |
| `zshim_Fmin` | 0.5 | "heavily attenuated" threshold for bit 8 |
| `zshim_jointGz` | false | one Gz fitted to both echoes. Available but off: it is biased where the echoes disagree. |

**Criteria** (bit numbers as in [pipeline.md](pipeline.md#4-corrections-and-diagnostics-all-optional)):

| key(s) | default | notes |
|---|---|---|
| `useBounds` | true | bit 0 |
| `useQuadSign`, `quadSign_kZmin` | true, 2 | bit 1: k/SE(k) > 2 |
| `useVcbvZ`, `vcbvZ_max` | true, 10.75 | bit 2: p99 of clean deep WM, dB fit (calibration 2026-12-07; noDB value 9.56, not applied) |
| `useSNR`, `snr_min` | true, 10 | bit 3 |
| `useCSF`, `csf_max` | true, 0.2 | bit 4 "(CSF)": non-tissue fraction (mostly CSF; also vessel labels, choroid plexus, exterior) > `csf_max`; needs `qualityMaskFiles` |
| `useVein`, `vein_mode`, `vein_relK`, `vein_refTissueMin`, `vein_vCBVmax` | true, `relative`, 4.53, 0.9, 0.15 | bit 5, "high vCBV" (named for large veins; mostly catches artifact-inflated vCBV). `vein_relK`: p99 of clean deep WM, dB fit (2026-12-07; noDB 5.72). Relative mode: threshold = `vein_relK` × the median vCBV of tissue voxels (CSF < 10%, plausible fit). `vein_vCBVmax` is used only in `absolute` mode. |
| `useZshimEdge` | true | bit 6 |
| `useZshimEcho`, `zshimEcho_maxDiff` | true, 9.05 | bit 7 (µT/m): p99 of clean deep WM (2026-12-07); the reference of `zshimQCCheck`. Ignores gradient strength: decisions.md, open question 9 |
| `useZshimFrac`, `zshimFrac_max` | true, 0.3 | bit 8: kept (the clean-WM p99, 0.119, is unstable for this near all-or-nothing statistic; decisions.md, open question 9) |
| `useR2PEcho`, `r2pEcho_pMax` | **false**, 0.01 | bit 9: off, because it flags a systematic model effect rather than bad voxels |
| `useImErrS0`, `imErrS0_max` | **false**, 0.061 | bit 10 "imErr/S0": unnormalized imErr / echo-1 spin-echo signal > `imErrS0_max` (needs `repNoise`). Calibrated (clean-WM p99, dB, 2026-12-10) and left off: at that threshold the mask already excludes ~96% of what it flags (decisions.md) |

## Group statistics (`hemoGroupStats.sh` → `hemoGroupROIStats.m`)

Defaults from the `group` and `paths` sections; the flags replace them for one run.

| flag | default | meaning |
|---|---|---|
| `--covTable` | none: built from `participants.tsv` and `sessions.tsv` ([sessions.md](sessions.md)) | **Defines the sessions.** Header line (may start with `#`), one row per session, first column the session ID (`sub-X_ses-Y`). `#` rows are excluded (a subject with an `exclude` reason); `NA` = missing. The data list is not used. The table used is kept in the run as `covariates.txt`. |
| `--select` (repeatable) | `group.select` (study file: `group=ctrl,mdt`) | row filters, all must hold: `col=a,b`, `col!=a`, `col>x`, `col>=x`, `col<x`, `col<=x`. `--selectAll` uses every row. |
| `--covariates` | `age` | covariate columns (`""` = none). Numeric ones are centred on the cohort mean. |
| `--categorical` | none | numeric columns to treat as categorical (e.g. `sex`); text columns always are (reference = first level in sorted order) |
| `--stats` | `OEF,R2P,vCBV` | measures to model: fit ROI-table columns, regional-source measures `<source>.<measure>` (`ncrc.bER_z`; [regional sources](regional-sources.md)), and derived measures by name (`group.derived`; [derived measures](derived-measures.md)). `--listMeasures` lists every name. |
| `group.derived` (settings only) | none | derived measures: `{name: {"expr": "fit.OEF * asl.CBF_pcasl_med", "doc": ...}}`, computed per subject and region and usable in `--stats` ([derived measures](derived-measures.md)) |
| `--regionalCovariates` | `group.regionalCovariates` (none) | regional-source measures added to every model with the subject's value of the same region (`OEF ~ age + ncrc_bER_z` per region); centred per region ([regional sources](regional-sources.md)) |
| `--minVox` | 0 | use a subject's ROI value only if its `nVox` ≥ this |
| `--minN` | 5 | minimum subjects for a model (and ≥ coefficients + 2) |
| `--fitTag` | none = latest run | each subject's latest run tagged `<label>`; no fallback to other runs |
| `--settingsCheck` | `error` | `error` / `warn` / `off` when the chosen runs' `config_resolved.json` "fit" sections differ (output-only keys ignored) |
| `--tag` | none | a label for this group run, to tell apart several runs on the same fits (other covariates, selection, …): the folder becomes `<timestamp>[_<fitTag>]__<label>` (double underscore), and the label is recorded in `group_manifest.json` (`tag`) and the report. Letters, digits, `.`, `-`, single `_`. |
| `--outPath` | `<allSubjDir>/group` (`paths.groupStatsDir`) | results go to `<outPath>/<timestamp>[_<fitTag>][__<tag>]/` |
| `--colorBy` | `group.colorBy` (study file: `group`) | covariate-table column the group plots color subjects by, one color per level (`""` = one color). The viewer can switch to another column. |
| `--markerBy` | `group.markerBy` (study file: `sex`) | column the plots choose marker shapes by, one per level in sorted order (`""` = circles) |
| `--subsetLine` | `group.subsetLine` (none) | a filter in the `--select` form (`age<40`, `group=ctrl`): the plots add, dashed, the model refitted on those subjects. Off when empty. |
| (setting only) | `group.wideTable` (none) | extra columns of `group_ROI_wide.csv`, at the end of the table (columns, then region flags, in the order given): `columns` {name: a fit ROI-table column, or a regional source's table column as `<source>.<column>`} (`{"nVox": "nVox_kept", "totalVox": "nVox", "ncrcVox": "ncrc.nVox"}`; a source named here is read even if no stat uses it), `regionFlags` {name: [region patterns] or a file, one region per line as `<code> <name>` (`174 Pons`), `#` comments, every line checked against the LUT(s) of `paths.segLUTs` (a name not there or a different code stops the run; patterns only in a list), absolute or from the study file's folder (`{"aPriori": "regions/aPriori.txt"}`)}: 1/0, `labelCode` a column name (`"code"`): each region's code in the LUT(s) of `paths.segLUTs`, right after the region column (blank, with a note in the report, for a region not in them), `dropRegions` [region patterns or codes] or a file as in `regionFlags`: those regions' rows left out (`["Brain-Stem"]` or `[16]`; a code is looked up in the LUT, one not there stops the run, now that Midbrain, Pons and Medulla_Oblongata are there; the wide table only: models and the other tables keep them), `recode` {column: {value: label}} (`{"sex": {"1": "M", "2": "F"}}`; the wide table only: models, term names and plots keep the table's coding), `rename` {column: new name} (`{"roi": "region"}`; applied last, so the other keys use the usual names). Checked by `lib/hemoWideTable.py` (`show` prints it resolved). Since 2026-12-17. |
| `--paint` + `--templateDir`, `--templateNames`, `--LUTs`, … | off | paint the result with `hemoPaintStats.sh --table`; columns default to every `<stat>_adjMean` and `<stat>_<term>_t` (`--paintStats` to choose) |

The three plot settings change no statistics: their columns are checked against the covariate table before any work, written to `group_ROI_long.csv` (with `inSubset` for the subset line) and recorded in `group_manifest.json` (`plot`), so the viewer and `Scripts/groupAgeFigure.m` need nothing else. Nothing is read from subject names.

Model per ROI and stat: `value ~ 1 + covariates` (`fitlm`). A subject's value is used when finite and above `minVox`; subjects with a missing covariate are left out. q = Benjamini–Hochberg FDR across ROIs, per stat and term.

## Regional sources (`regional.sources`; `hemoRegionStats.sh`)

Per-subject volumes from outside the pipeline (NCRC coupling maps, …), cut into regions by the source's own labels: each source names its measures' and labels' files by path patterns (`{subj}`, `*`). Definition, outputs and use in group statistics: [regional-sources.md](regional-sources.md). `hemoRegionStats.sh` flags: `--source <name>`, `--subjects`, `--overwrite`, `--dryRun`, `--list`.

## Unpacking, recons and FreeSurfer (`unpack`, `recon`, `freesurfer`; `hemoUnpack.py`, `hemoRecon.py`)

Raw sessions (unsorted files) sorted into series folders by `dcmunpack` ([unpack.md](unpack.md)).

| key | default | meaning |
|---|---|---|
| `unpack.rawDir` | empty (study file: `../../../o2co2_ase/raw_data/{id}`) | a raw session's folder, `{id}` the source ID; raw when it holds files and `convert.dicomDir` is missing or empty. The series folders go to `convert.dicomDir`, the logs and `unpack.json` to `convert.dicomDir` + `.unpack` |
| `recon.t1` | `[]` (study file: `["acq-memprage_rec-rmsnorm_T1w", "acq-memprage_rec-rms_T1w"]`) | the T1 the recon stage uses: names after `sub-<s>_ses-<t>_` in the session's `anat/`, first present wins ([recon.md](recon.md)) |
| `recon.brainstem` | `true` | the recon stage also runs `segmentBS.sh` (brainstem substructures) |
| `freesurfer.home` | empty (study file: `/usr/local/freesurfer/stable7.4.1`) | the FreeSurfer the pipeline runs, in a clean environment (`LD_LIBRARY_PATH` and the login shell's FreeSurfer variables cleared) |

## DICOM to BIDS (`convert`, `paths.bidsRoot`; `hemoConvert.py`)

The BIDS dataset of the restructured pipeline (branch `hemostat`; [architecture-plan.md](architecture-plan.md)). Rules, outputs and records: [bids-convert.md](bids-convert.md).

| key | default | meaning |
|---|---|---|
| `paths.bidsRoot` | empty (study file: `../..`) | the BIDS dataset written by the conversion; relative: from `allSubjDir` |
| `dicomDir` | empty (study file: `../../../o2co2_ase/raw_data/{id}/dcm`) | one session's series folders, `{id}` the source ID (e.g. `bch046_250816`) |
| `idPattern` | `^(?P<subject>[A-Za-z]+[0-9]+)_(?P<session>[0-9]+)$` | splits a source ID into subject and session |
| `sessions` | `[]` (every folder `dicomDir` matches) | source IDs to convert |
| `rules` | `{}` (study file: T1, ASE, PASL, pCASL and its fieldmaps) | named rules, first match wins: `match` (header field → condition: a list of first values, `{"is": ...}`, `{"has": ...}` or a regular expression; [bids-convert.md](bids-convert.md#rules)), `datatype`, `suffix`, `entities`; optional `ignore`, `sidecar`, `unconfirmed`, `aslcontext`, `minVolumes`, `commentScript` |
| `dcm2niix`, `dcm2niixArgs` | `dcm2niix`, `-z y -ba y` | the converter and its options |
| `covTable` | empty (study file: `../../../ase/cov_table_ase`) | the covariate table `tables` turns into `participants.tsv` and `sessions.tsv` (moved from `paths.covTable`, 2026-12-17) |
| `seedList` | empty (study file: `../../../ase/datalist_ase`) | the legacy datalist: seeds each session's `ase_run` in `sessions.tsv` from its echo-1 series (column `ase.acquisition.echo1Col`); a disagreement with a value already there is a conflict ([sessions.md](sessions.md)) |
| `scansColumns` | `["PulseSequenceDetails", "hemo:SliceOrientation", "SliceThickness", "hemo:EchoIndex", "hemo:ImageComponent", "EchoTime", "RepetitionTime", "AcquisitionTime"]` | the header fields `scans.tsv` lists for each file, described in `scans.json` |
| `sessionColumns` | `["age"]` | covariate-table columns that go to `sessions.tsv`; the rest go to `participants.tsv` |
| `datasetName` | empty (the folder name) | `Name` in `dataset_description.json`, written once |
| `validate.deno` | `deno` (study file: `~/bin/deno`) | the Deno that runs the BIDS validator (`hemoSubmit.sh validate`; [bids-convert.md](bids-convert.md#validation)) |
| `validate.validator` | `jsr:@bids/validator@3.1.1` | the validator, version pinned |

## Painting (`hemoPaintStats.sh` → `hemoPaintROIStats.m`)

| flag | default | meaning |
|---|---|---|
| `--templateDir`, `--templateNames` | `paths.templateDir`, `paths.templateNames` (study file: `/autofs/…/yen/templates`, the MDH templates) | template segmentation(s) |
| `--LUTs` | `GM_WM_long.txt` | **painting LUT(s).** Regions are placed in LUT order; a region that overlaps an earlier one is dropped whole (no trimming) and listed in the report. List only the regions to paint. |
| `--targetStats` | `OEF,R2P,vCBV` | table columns to paint |
| `--fitTag`, `--allRuns` | latest run | per-subject mode: which run(s) to paint |
| `--table`, `--outDir` | — | table mode: paint one table (e.g. `group_ROI_Stats.csv`) |
| `--fillValue` | **NaN** (changed) | value outside painted regions and for regions without a value (was 0, which looked like a real value) |
| `--omitCodes`, `--omitNames` | none | LUT entries not to paint |
