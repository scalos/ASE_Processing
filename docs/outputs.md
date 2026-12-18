# Outputs reference

## Preprocessing (`<subject>/session_ase/`)

### Session layout (since 2026-12-11)

Every session file name is a setting (`session.*` in `config/schema.json`, marked `"file"`), and the default names include their folder, so the layout below is the settings' and can be changed there. `lib/aseConfig.py` lists the folders (`session_dirs`) and names (`session_files`); preprocessing creates the folders. The session manifest records the layout it was written with (`layout`: folders and names). Its `fitRuns` lists the session's fit runs; it is written at preprocessing and brought up to date after every fit (`aseFit.sh`, through `aseProvenance.py fitrun`; since 2026-12-15).

| folder | content |
|---|---|
| top level | `ase_hdr.json`, `manifest.json` |
| `raw/` | converted series (`ase_<series>.nii.gz`, gzipped since 2026-12-11) and the DICOM header files |
| `preproc/` | the base, the motion-corrected echoes, motion parameters, transforms, frame use, the motion decision, the brain mask, the ASE → anatomy matrices and their settings stamps |
| `anat/` | the anatomy grid: FreeSurfer volumes, registration target, tissue mask, `ase_base_al` (the ASE base on the anatomy grid) |
| `anat_ase/` (`ase.files.aseGridDir`) | segmentations and masks moved to the ASE grid (`*_ase.nii.gz`; also `anat_fs_wmgmbs_ase` from `Scripts/makeRegionSeg.m`) |
| `motion_qc/` (`ase.files.motionQCDir`) | the motion report, its report-only registrations and the QC images |
| `fits/`, `sweeps/` | fit runs and calibration sweeps, as before |

Each folder has its own `provenance/` for the records of its files. The legacy `anatSource=afni` names (`anat_fs_*_al*`, `transferNames`) stay at the top level.

**Older sessions** (flat): `python3 lib/aseLayout.py migrate <allSubjDir | session> [--apply] [--dropQCVolumes]`. Without `--apply` it lists what it would do. With it, each file the settings name moves from its old name (the name without its folder) to its new one, `.nii` series are gzipped (checked by decompressing), settings stamps follow their files, and the names and MD5s inside the stamps, the header and the motion decision are updated so the pipeline sees nothing changed. Provenance records move with their files; records and fit-run manifests that name a moved file follow it, and any relative path in a record becomes absolute. It never overwrites: a file whose new name exists stays and is reported. Fit runs stay as they are (flat inside). The session manifest records each migration (`layout.migrations`: old → new names, gzipped, dropped, left). `--dropQCVolumes` removes the 4D motion QC images when `ase.preproc.motionQCVolumes` is false. It refuses to write into a local mirror: run it on the cluster. Tested 2026-12-11 on bch046 (aselocal): provenance states unchanged; a rerun of preprocessing redid only the new motion QC summaries; a fit gave identical maps. A full rerun in the new layout (`--regenNifti --regenRegister` and a fit) gave the same session images (20), fit maps (35) and ROI table as the old layout.

| file (default name) | from stage | content |
|---|---|---|
| `raw/ase_<series>.nii.gz`, `raw/dcm_hdr_<series>.json` | 1 | converted echo series (98 frames) and dcm2niix sidecar |
| `raw/dcm_hdr_<series>_dtes.txt` | 2 | per frame: DICOM file, frame index, acquisition time (ms since midnight), dTE / z-moment / rep / echo |
| `ase_hdr.json` | 3 | combined header: actual field `B0_T` (from the imaging frequency) and nominal `MagneticFieldStrength`, `ImagingFrequency`; per echo: TE, dTEs, z-moments, `SliceThickness_mm` |
| `anat/anat_fs_T1`, `anat_fs_aseg`, `anat_fs_aparc_aseg`, `anat_fs_wmparc`, `anat_fs_bstem`, `anat_fs_brainmask` (`.nii.gz`) | 4 | FreeSurfer volumes converted with `mri_convert` (FreeSurfer's 256³ 1 mm grid, not resampled); list in `fsVolumes` |
| `anat/anat_fs_brain.nii.gz` | 4 | registration target: T1 × step(aseg), 3dUnifize |
| `anat/anat_fs_xvent_mask.nii.gz` | 4 | tissue mask: aparc+aseg > 0 minus the ventricles, CSF and choroid plexus (`xventExcludeLabels`) |
| `preproc/ase_base.nii.gz`, `preproc/ase_base_settings.txt` | 5 | raw echo-1 frame `baseFrame` (default 0, the first spin echo) or the spin echo of repetition `baseSpinEcho`: registration and motion reference (made before motion correction); and the frame it was made from (a change rebuilds it) |
| `anat/ase_base_al.nii.gz`, `preproc/ase_base_al_mat.aff12.1D`, `preproc/ase_base_al_inv_mat.aff12.1D` | 5 | ASE → anatomy registration (`ase_base_al` = the ASE base on the anatomy grid) |
| `preproc/ase_base_al_mat_settings.txt` | 5 | the settings the matrix was made with (`anatSource`, target, `registerDof`, `allineateOpts`); a mismatch on a later run re-registers |
| `preproc/ase_brain_mask.nii.gz`, `preproc/ase_brain_mask_settings.txt` | 6 | whole-brain mask on the ASE grid (byte, 1 = brain): `brainmask.mgz` (`fsrecon`) or `anat_fs_brain_al_mask` (`afni`), brain fraction > `brainMaskThresh`, enclosed holes filled; and the settings it was made with |
| `preproc/ase_e<k>_proc.nii.gz`, `preproc/ase_e<k>_mc.1D` | 7 | motion-corrected echoes (the raw frames when the decision is no correction) and per-frame motion parameters (echo 1's, copied for every echo; `anchors`: interpolated, one row per frame: frame, roll, pitch, yaw, dS, dL, dP) |
| `preproc/ase_e1_mc_mat.aff12.1D` | 7 | per-frame echo-1 transforms (`anchors`: interpolated, written whether applied or not) |
| `preproc/ase_e1_mc_anchor_mat.aff12.1D`, `preproc/ase_e1_mc_anchor.1D` | 7 | `anchors`: 3dvolreg matrices and parameters of the anchor frames |
| `preproc/ase_frame_use.1D` | 7 | `anchors`: one 0/1 per frame (1 = use); in-motion, high-motion and dropped-repetition frames are 0 |
| `motion_qc/motion_report.png` | 7 | `anchors`: motion figure (displacement from the base and jumps against the thresholds, with the displacement left after correction in green; per frame, its flag (in motion / high) and action (not corrected / corrected / excluded); parameters, displacement map, decision) |
| `motion_qc/ase_e1_mc_full_mat.aff12.1D`, `ase_e1_mc_full.1D` | 7 | `motionReportFullReg=true` only: every echo-1 frame registered, for the report's comparison |
| `motion_qc/ase_e1_mc_after_mat.aff12.1D`, `ase_e1_mc_after.1D` | 7 | `correct` decisions, for the report: the corrected anchor frames registered to the base again |
| `motion_qc/ase_e1_mc_after_full_mat.aff12.1D`, `ase_e1_mc_after_full.1D` | 7 | `correct` and `motionReportFullReg=true`: every corrected echo-1 frame registered to the base |
| `motion_qc/` images | 7 | `motionQC=true` (default since 2026-12-11): echo 1 raw (`_raw`) and corrected (`_mc`; identical to raw when not corrected): `anchors_std_*` (standard deviation of the anchor frames) and, with two or more repetitions, `repdiff_rms_*` (RMS of each sweep frame of repetition r minus the same frame of repetition 1: same dTE, so only motion and noise remain); about 7 MB. `motionQCVolumes=true` also keeps the 4D images they come from, `anchors_*` and `repdiff_*` (about 100 MB). Motion shows as bright rims at tissue edges. Viewing: docs/motion-correction-plan.md |
| `preproc/ase_motion_decision.json` | 7 | `anchors`: the decision (`none` / `correct`), the metric and worst frame, the displacement and jump at each anchor (voxels; also the largest translation (mm) and rotation (rad) change since the previous anchor, and the anchors with a jump under the chosen `jumpRule`), the flagged and excluded frames, the brain mask used, the settings, and the recorded inputs (`sigA`, `sigB`) that decide reruns |
| `anat_ase/anat_fs_aparc_aseg_ase.nii.gz`, `anat_fs_wmparc_ase.nii.gz`, `anat_fs_bstem_ase.nii.gz` | 8 | segmentations in ASE space (on the 1 mm anatomical grid; ROI membership is sub-sampled from these) |
| `anat_ase/anat_fs_xvent_mask_ase.nii.gz` | 9 | tissue fraction on the ASE grid, used for the (CSF) criterion (bit 4) |

With the legacy `anatSource=afni`, stage 4 instead copies `anat_fs_*_al.nii.gz` from `session_afni_nortc` (BOLD-aligned), the stage 8–9 outputs carry `_al` (`anat_fs_aparc_aseg_al_ase.nii.gz`, …), and stage 4b can build the SynthSeg tissue fraction `anat_fs_tissueFrac_al.nii.gz`.

## Provenance (`provenance/` beside the files)

Every `*_ase` file has a record, `provenance/<name>.json` in its own folder (`anat_ase/provenance/` in the current layout). Every path in a record is absolute, as on the machine that wrote it: the file itself, each input and the manifest it belongs to (records written before 2026-12-14 can hold paths relative to their folder; they are still read). Anything reading records elsewhere maps the machine's part of the path to its own: `aseProvenance.py check` and the viewer find a cluster path under the asesync mirror holding the file. The session and `motion_qc` manifests list their files by absolute path too. It holds the step that made the file, when, the code version, the settings, and each input with its MD5. Stages 8 and 9 write them for the segmentations and quality masks; `Scripts/makeRegionSeg.m` writes one for `anat_fs_wmgmbs_ase`. `lib/aseProvenance.py check` reports a file as:

- **current:** the file and its inputs are unchanged since it was made, and so is every input with a record of its own, down the chain;
- **stale:** an input changed or is gone (e.g. a new registration matrix), or the file itself changed afterwards;
- **unknown:** it has no record (made before 2026-12-02, or by hand).

In the local asesync mirror ([asesync.md](asesync.md); since 2026-12-08) the records' cluster paths are read under the mirror root (`remote_root` from the asesync config). A file there that is not downloaded (a placeholder), or whose download is older than the cluster copy, has no MD5 to compare, so two more results:

- **probably stale:** such an input changed on the cluster after the file was made (its cluster modification time in the last `asesync` listing), and nothing is known to be stale;
- **unverified:** only such files could not be checked; everything downloaded is current. `asepull` the files named, or check on the cluster, for a definite answer.

On the cluster the check is unchanged.

Where it is checked:

- **`asePreProcess.sh`** redoes any `*_ase` file of stages 8–9 that is not current. Its run log gives the reason ("note: redoing …").
- **`aseFit.sh`** skips a subject when a segmentation or quality mask it would use is not current, and names the file and the input that changed. `--allowStale` fits anyway, with a warning.
- **On request:** `python3 lib/aseProvenance.py report <allSubjDir>` lists every `*_ase` file of every session that is not current (`--all`: every file).

`anat_fs_wmgmbs_ase` is not remade by preprocessing: after a new registration it is stale until `makeRegionSeg` is run again.

### Sidecars and directory manifests (since 2026-12-08; for the FSLeyes viewer, [fsleyes.md](fsleyes.md))

Every NIfTI of a session now has a record, the same `provenance/<name>.json`, which doubles as its **sidecar**: besides the provenance fields it may hold `description` (one line), `manifest` (the directory manifest it belongs to), `frames` (one row per volume, with the field the 1D plot uses as its x-axis), `display` (FSLeyes overlay type, color map, range, lookup table) and, for `_aseSorted`, `encoding`. The rules that turn file names into descriptions are in `lib/aseSidecars.py`.

- Files without a real record get one marked `"provenance": "unknown"`: `check` reports them as unknown, and they never make a file made from them stale.
- `asePreProcess.sh` writes the session's sidecars after stage 9 (`aseProvenance.py session`), plus `session_ase/manifest.json` (acquisition, stages, settings, motion summary, fit runs, layout, files) and `motion_qc/manifest.json`.
- `aseFit.sh` writes each fit run's sidecars after the fit (`aseProvenance.py fitrun --code <commit>`): real records, with the MD5 of every input. The run's own `_manifest.json` is its directory manifest.
- Sessions processed earlier: `python3 lib/aseProvenance.py backfill <allSubjDir>` (descriptions only, provenance unknown; real records are kept).
- `python3 lib/aseProvenance.py storage <allSubjDir> [--csv f]`: disk use per file class (raw, processed, segmentations, anatomy, QC, fit maps, aseSorted, other fit files, sweep image sets) per session and in total.
- `python3 lib/aseProvenance.py compress <root> [--dryRun]`: gzips the `.nii` files of fit runs made before 2026-12-08. Each file is checked against the original before the `.nii` is removed. The run's manifest paths and every provenance record naming a moved file are updated; an MD5 is updated only where it matched the old file, so a stale record stays stale. Raw series are not touched (see [fsleyes.md](fsleyes.md#decisions-2026-12-08)).

## Cohort (`allSubjDir`, after a multi-subject preprocessing run)

| file | contents |
|---|---|
| `motion_cohort.png` | motion across the cohort: per subject, largest displacement and jump against the thresholds, displacement per frame, calibration curves for the thresholds, summary (`motionCohortReportName`) |
| `motion_cohort.csv` | one row per subject: decision, largest displacement (voxels, mm), largest jump (voxels), largest translation (mm) and rotation (rad) change between anchors, jump rule and the number of anchors with a jump, worst frame, frames excluded, repetitions dropped, brain mask, settings |

## Fit run (`<subject>/session_ase/fits/<timestamp>[_<tag>]/`, prefix `ase_fit_results`)

The run folder is `<timestamp>` or, with `aseFit.sh --tag <label>`, `<timestamp>_<label>`.

Images are written as `.nii.gz` since 2026-12-08 (`compressOutputs`; before, `.nii`, and the manifest paths had no extension). Readers in this repository accept either.

**Layout (since 2026-12-14).** Each output group chosen in `ase.fit.fitOutputs` has its own folder, with its own `provenance/`; file names keep the `ase_fit_results_` prefix. Runs written before then are flat (every file in the run folder) and stay so; readers accept both (they find files through the manifest's paths, or by name in the run folder and its group folders).

```
fits/<timestamp>[_<tag>]/
  ase_fit_results_manifest.json  config_full.json  config_resolved.json
  maps/     OEF R2P vCBV R2 (+ _raw)
  model/    coefficients, RMS, imErr, alternative estimates (+ aseSorted)
  quality/  quality mask and its diagnostics
  zshim/    z-shim estimates
  tables/   ROI_Stats.csv (+ roiMembership.csv.gz with sorted)
```

`fitOutputs` (default `["maps", "model", "sorted", "quality", "zshim", "tables"]`) lists the groups written; `raw` adds the unclipped maps and ROI columns. A group left out is still computed when another needs it (the quality mask feeds the ROI table), only not written. `overwriteOpts` lists the groups whose files may be replaced. Sweeps leave out `sorted` unless `aseSweep.sh --saveSorted` or the spec sets `fitOutputs`. These replace `writeOpts` (maps / coeffs / stats), `writeRawMaps` and `saveSorted`.

**Always written** (run folder):
- **`_manifest.json`:** the frame map (τ, TE, echo, source frame), which frames were used, t_crit, all fit options including the resolved `quality` block, and the absolute path of every file below. With the quality mask on (since 2026-12-08): `qualityBits` (per bit: name, enabled, available, voxels flagged over the whole field of view) and `qualityInfo` (the vein reference and threshold), read by the viewer's Quality preset.
- **`config_resolved.json`**, **`config_full.json`:** the configuration that produced the run.

**`maps/`** (`maps`):

| file | content |
|---|---|
| `_OEF`, `_R2P`, `_vCBV`, `_R2` | parameter maps, clipped to `physBd_*` (R2, R2′ in 1/s) |
| `_<map>_raw` | unclipped versions (group `raw`) |

**`model/`** (`model`; `_aseSorted` with `sorted`):

| file | content |
|---|---|
| `_CoeffsLong` | 4D: [intercept, R2, R2′] (2 echoes) |
| `_CoeffsShort` | 4D: [intercept, k] |
| `_RMS_L`, `_RMS_S` | log-space fit RMS per regime |
| `_imErr` | RMS misfit of the full Bessel ASE model over all used frames (no z-shim correction), normalized by mean signal when `normErr` |
| `_vCBV_quad`, `_vCBV_SE`, `_vCBVquad_SE` | fitExtensions: curvature-based vCBV and standard errors |
| `_R2P_e1`, `_R2P_e2`, `_R2P_Fstat` | fitExtensions: per-echo long-regime R2′ and the joint-vs-split F statistic |
| `_aseSorted` | 4D: the data as fitted, one volume per frame in manifest order (`taus_full`, `TEs_full`, `frameEcho`, `frameSrc`), after the z-shim correction when `dBCorr`, before the frame mask (excluded frames are kept, `usePts_full` says which). Group `sorted` (default on; off in sweeps), about 65 MB. Stored as int16 with a scale factor (`sortedEncoding`), 0 = no value (outside `brainMaskFile`, NaN, ≤ 0); the manifest's `aseSorted` block gives the encoding. What the FSLeyes plot shows |

**`quality/`** (`quality`), each when the matching feature is on:

| file | feature | content |
|---|---|---|
| `_qualityMask`, `_qualityFlags` | `quality.enabled` | 1 = kept; 16-bit flag map (bit b = criterion b) |
| `_sigma_e<k>`, `_SNR_e<k>` | repNoise | repetition-noise σ (signal units) and spin-echo SNR |
| `_imErrS0` | `repNoise` | imErr / S0: unnormalized full-model RMS misfit / echo-1 spin-echo signal (bit 10), whatever `normErr` |
| `_vCBV_z`, `_kZ` | fitExtensions | z of the vCBV difference (k < 0 only); k / SE(k) (bit 1) |
| `_csfFrac` | quality masks | (CSF) fraction: share of the voxel that is not brain tissue (1 − tissue fraction; mostly CSF, also vessel labels, choroid plexus, exterior) |

**`zshim/`** (`zshim`), with the z-shim estimate:

| file | content |
|---|---|
| `_Gz_e<k>`, `_zshimAmp_e<k>`, `_zshimAtten_e<k>`, `_zshimEdge_e<k>` | per-echo Gz (µT/m), z-shim profile amplitude, measured attenuation y(M=0)/A, edge bits (1 = grid edge, 2 = peak outside the sampled moments) |
| `_GzJoint` | joint Gz used for the correction (`zshim_jointGz`) |
| `_zshimFracLow` | fraction of used long frames with F < `zshim_Fmin` |

**`tables/`** (`tables`, requires segmentations): the ROI table below, and with `sorted` also `_roiMembership.csv.gz` (about 1 MB): one row per region and member voxel: `region` (row of the ROI table), `voxel` (1-based, column-major), `frac` (fraction inside the region) and `weight` (the weight the ROI fit gave it, after the quality, noise and z-shim weighting). With `_aseSorted` it reproduces each ROI's fitted curve.

## ROI table (`tables/_ROI_Stats.csv`; group `tables`, requires segmentations)

One row per region of the LUT. **The values come from fitting each region's averaged signal, not from averaging the voxel maps.** These differ: in GM the ROI-fit OEF is about 0.27 while voxel medians are about 0.22. Use the `_med` columns for voxel medians.

| columns | content |
|---|---|
| `OEF`, `R2P`, `vCBV`, `R2` | ROI-fit values, clipped to `physBd_*` |
| `B_L_1..3`, `RMS_L`, `nFrames_L`, `B_S_1..2`, `RMS_S`, `nFrames_S` | long / short coefficients, fit RMS and frames used |
| `nVox` | effective voxel count (occupancy-weighted) |
| `<map>_raw` | unclipped ROI values (group `raw`) |
| `nVox_kept`, `fracExcluded`, `fracExcl_b<k>_<name>` | with `quality.enabled`: kept voxels, total excluded fraction, and the fraction each criterion flags (overlapping) |
| `OEF_med`, `R2P_med`, `vCBV_med`, `R2_med` | medians of the raw voxel maps over the region's voxels: kept voxels with `quality.enabled`, else every member voxel (`roiVoxelMedians`, default true since 2026-12-03) |

## Painted maps (`paintStats.sh`)

- **`<outName>.nii.gz`** (default `template_painted_<stat>.nii.gz`, in the fit run's `painted/` folder, or the run folder for runs before 2026-12-14; table mode: in `--outDir`): every voxel of a region holds that region's value; NaN outside painted regions and for regions without a value.
- **`<outName with %STAT% → paint_report>.txt`:** regions placed and dropped (overlap, not in the template, omitted), table rows not in the LUT, placed regions with no table row, and per column the regions whose value is NaN.
- **`<outName with %STAT% → regions>.nii.gz`** (since 2026-12-10): the regions actually painted, as their LUT codes (int32, 0 elsewhere): dropped regions are absent, so it says exactly where each value was painted. **`<..regions>.lut`**: their names as an FSLeyes lookup table (`code r g b name`).
- **`<outName with %STAT% → manifest>.json`** (since 2026-12-10): table, templates, LUTs, background (`--background`, default `MDH_brain_al.nii` in the template folder; recorded for viewers, not used for painting), fill value, the regions file and LUT, the regions dropped, and the file of each painted column. The FSLeyes Group statistics preset and regions panel read it.
- Columns painted by default: per-subject tables `OEF,R2P,vCBV`; `--table` (group) every column ending in `_adjMean`, `_t` or `_p` (`aseGroupStats.sh --paint`: the same for its stats). Template names default to `MDH_aparc_aseg_brainstemSs_al.nii,MDH_wmparc_al.nii`.

## Calibration sweep (`<allSubjDir>/sweeps/<name>/`, `aseSweep.sh`)

Each condition's fit runs are ordinary fit runs tagged `sw-<name>-<condition>` in each subject's `fits/`. The sweep folder holds:

| file | contents |
|---|---|
| `spec.json` | the spec as last planned |
| `plan.tsv` | one row per condition: name, tag, number of subjects, fit overrides (compact JSON). A condition whose overrides change under the same name is refused |
| `sweep.env` | name, expected seconds per subject, units of the last plan |
| `units/<cond>.subjects`, `.args`, `.todo` | the unit's subjects, its `aseFit.sh` arguments, the subjects still to fit at its last start |
| `units/<cond>.status` | `state` (running / done / partial), start and end (epoch s), seconds, subjects to do / fitted / failed, seconds per subject, `aseFit.sh` exit status |
| `units/<cond>.lock/` | present while a runner works on the unit (`owner`: host, pid) |
| `sweep.log` | the progress log: a line per unit and per fitted subject, with the estimated end of the unit and of the sweep (units run as SLURM tasks write their lines into it as they go) |
| `logs/<cond>.log`, `logs/fitASE_failures_<cond>_<timestamp>.txt` | `aseFit.sh` output and failure log of each unit run |
| `manifest.tsv` | written at the end of a run: per condition, state, subjects done, times, fitted / failed, seconds per subject, overrides |
| `units/<cond>.motion`, `units/<cond>.decisions.tsv` | motion sweeps: the condition's resolved motion settings; each subject's decision at the last unit start |

| `metrics/metrics.csv` | `aseSweepCollect.m` (`aseSweep.sh --collect`): one row per subject, condition, metric and region: `value`, `paired` (change against the reference condition of the same subject: relative, difference or none, column `compare`), `site` |
| `metrics/summary.csv` | per condition, metric and region: n, median and quartiles of the values and of the paired change, and the paired median per site |
| `metrics/anchor_windows.png` | sweeps whose conditions differ in anchor window (`sweepAnchorFigure.m`), all against the window: top row, alignment (paired change against the reference window, %: repetition mismatch e1 brain / CSF border, e2 brain, long residual brain / inferior third, short residual brain; ROI |ΔOEF| in percentage points); below, contrast read as motion (the anchors' motion estimates against dTE: slope, dTE share, change across the window per parameter, combined in voxels). Each subject and the median; shared y-limits for comparable panels. Several sweeps with the same reference window: `aseSweepAnchorWindows({sweepDirs}, '<file>.png')` joins them by window (also `<file>.csv`, and `<file>_duplicates.csv`: agreement of windows run in more than one sweep) |
| `metrics/missing.csv`, `metrics/sweep_metrics.png` | subject / condition pairs without a completed run; the figure (one panel per main metric: each subject's change against the reference, median per condition; every subject has its own color and marker and the same height within each row, with a key of subject IDs; `aseSweepCollect(..., 'redraw', true)` redraws it from `metrics.csv`) |
| `metrics/reference.txt`, `metrics/common.txt` | the reference condition and the comparison sets used (`pairwise`: each condition with the reference on the frames both keep, so `value`s of different conditions are on different frames and only `paired` compares them; `all`: one set per subject; docs/calibration-metrics.md) |
| `logs/collect.log` | MATLAB output of the collection |

Metric names, units and definitions: `matlab/sweeps/metrics/sweepMetricInfo.m`.

**Motion sweeps** also write, in each subject's `session_ase/sweeps/<sweep>/` (since 2026-12-02; before, in `session_ase/` itself; the session's own files are not touched). `aseManageSessions.sh --sweep <name>` lists and removes them (the whole `sweeps/<name>/` folder per subject, with its fit runs; `--keepRuns` keeps the runs):

| file | contents |
|---|---|
| `ase_frame_use_<tag>.1D`, `ase_motion_decision_<tag>.json` | the condition's frame use and decision, from the session's anchor registration |
| `ase_eK_proc_sw-<sweep>-corr.nii.gz`, `ase_eK_proc_sw-<sweep>-raw.nii.gz` | the sweep's corrected image set (the session's interpolated transforms applied as stage 7 does; identical to stage 7's output) and raw set; built once per subject when first needed |
| `ase_eK_proc_<tag>.nii.gz` | link to the corrected or raw set, as the condition's decision says; what the condition's fit reads |
| `ase_e1_mc_anchor_w<W>.frames`, `ase_e1_mc_anchor_mat_w<W>.aff12.1D`, `ase_e1_mc_anchor_w<W>.1D` | an anchor window W other than the session's (`motionAnchorMaxDTE` in the sweep): its anchor frames (0-based) and their registration to the base (3dvolreg, as stage 7 part A); once per subject and window |
| `ase_e1_mc_mat_w<W>.aff12.1D`, `ase_eK_proc_sw-<sweep>-corr-w<W>.nii.gz` | that window's interpolated per-frame transforms and its own corrected image set |

The per-window sets (`*-corr-w<W>`) are deleted after a successful `aseSweep.sh --collect` of a sweep with no subjects left (since 2026-12-08; `--keepImages` keeps them; a rerun rebuilds them). The shared corrected and raw sets, decisions and fit runs stay.

The image sets depend on the session's anchor registration: after re-preprocessing that changes it (`--regenMotion`, new raw data), remove the sweep's files and rerun it.


## Sensitivity sweep (`<allSubjDir>/sweeps/<name>/sensitivity/`, `aseSweepSensitivity.m`)

A sweep with `"analysis": "sensitivity"` (aseSweepPlan.m) writes `axes.tsv` (each condition's value on every axis) and, collected from the runs' ROI tables only:

| file | contents |
|---|---|
| `values.csv` | subject, condition, axis values, region (WM, GM, BS, and the cortical lobes frontal, parietal, temporal, occipital, cingulate, insula: nVox-weighted means of their aparc parcels), param (OEF, R2P, vCBV, R2), summary (`roi`: ROI fit, `vox`: voxel median), value, paired change against the reference (`diff`, `rel`) |
| `summary.csv` | per condition, region, param and summary: n, median value, median change (`medianDiff`, `medianRel`, `relP25`, `relP75`), `sdRef` (between-subject SD at the reference), `shiftSD` (median change / sdRef), `nFiniteOEF` |
| `slopes.csv` | per axis: the local slope at the reference (other axes at the reference), per unit and in % of the reference value per unit, median over subjects |
| `sensitivity_main.png`, `sensitivity_lobes.png` | one axis (200 dpi): change against the setting (OEF and vCBV in %, so their changes in percentage points; R2′ and R2 in 1/s), per region and parameter, ROI fit and voxel median: median, IQR (dotted), each subject; the reference value above each panel; reference dashed; × where no subject has a value |
| `sensitivity_roi_*.png`, `sensitivity_vox_*.png`, `sensitivity_slices.png` | two axes (200 dpi): heatmaps of the median change (units as above) per region and parameter (one color scale per parameter, the reference outlined with its value above the panel, values in the cells), and the lines through the reference along each axis |

## Regional sources (`<subj>/session_<source>/`, `aseRegionStats.sh`)

`inputs/` (links to the source's volumes and labels), `tables/<source>_ROI_Stats.csv` (per region: `nVox`, and per measure the mean, `_med`, `_nFinite`) with its record, and `manifest.json`. See [regional-sources.md](regional-sources.md).

## Group statistics (`<outPath>/<timestamp>[_<fitTag>][__<tag>]/`, `aseGroupStats.sh`)

Since 2026-12-14 the tables are in `tables/` and the painting in `painted/`; `group_report.txt` and `group_manifest.json` stay at the top. Older runs are flat; neither the viewer nor `Scripts/groupAgeFigure.m` reads them (run the group statistics again).

| file | content |
|---|---|
| `tables/group_ROI_Stats.csv` | one row per ROI (row names as in the subject tables, so it can be painted). Per stat: `_n` (subjects used), `_mean`, `_sd`, `_adjMean` (mean at the cohort's mean covariates), and per model term `_<term>_beta`, `_se`, `_t`, `_p`, `_q` (FDR across ROIs). Term names follow `fitlm`: `age`, `sex_2`, `group_mdt`. |
| `tables/group_ROI_long.csv` | every value that entered: subject × ROI × stat, `nVox`, covariates (raw), the plot columns (`group.colorBy`, `markerBy`) and, with `group.subsetLine`, `inSubset` (1 = in the subset) |
| `tables/group_ROI_wide.csv` | the same values side by side (since 2026-12-15): one row per included subject × ROI, the covariate table's columns, each fit stat, the source stats asked for and every other measure (mean) of each regional source used, also those not modelled (`ncrc_bER_z`, `ncrc_HR_z` …); as the tables give them, before `minVox`. With `group.wideTable` (since 2026-12-17), at the end of the table: chosen fit or regional-source table columns under new names (`nVox` = `nVox_kept`, `totalVox` = `nVox`, `ncrcVox` = `ncrc.nVox`), then 1/0 region flags (`aPriori`); each region's LUT code right after the region column (`code`); rows of chosen regions left out (`Brain-Stem`); covariate values relabelled (`sex` 1/2 → M/F; this table only); and any column renamed (`roi` → `region`) |
| `tables/group_subjects.csv` | every selected subject: included or not, reason, fit run used, `<source>Table` per regional source used (`""` = none), covariates |
| `group_report.txt` | inputs, filters, covariate coding and centring, subjects (run used or reason left out), subject folders with a matching fit but no table row, settings check, ROIs per stat and q < 0.05 counts, ROIs without a model |
| `group_manifest.json` | the run: settings (selection, covariates, regional covariates, stats, minimum counts), the regional-source tables used (`sourceTables`), each derived measure's formula and the meaning of its inputs (`derived`; [derived-measures.md](derived-measures.md)), the plot settings (`plot`: colorBy, markerBy, subsetLine), the settings check, each included subject's fit run, and the tables, report and painting, every path absolute |
| `painted/painted_<column>.nii.gz`, `painted_regions.nii.gz` / `.lut`, `painted_paint_report.txt`, `painted_manifest.json` | with `--paint`; the painting manifest names its table, templates, LUTs and maps by absolute path |
