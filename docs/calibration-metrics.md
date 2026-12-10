# Calibration metrics: definitions

This page defines every metric the calibration sweeps report: what each one measures, how it is computed, how conditions are compared, and what to watch for when reading it. The plan and the choice of metrics per stage are in [calibration-sweep-plan.md](calibration-sweep-plan.md).

| where | what |
|---|---|
| `CoreMatFiles/aseSweepCollect.m` | collects the metrics of a sweep (`aseSweep.sh --collect`); builds the comparison sets, the regions and the paired comparisons |
| `CoreMatFiles/sweepMetrics/` | one function per metric group (`metricResidualCommon`, `metricRepMismatch`, `metricZshim`, `metricFrameUse`, `metricValues`, `metricRoiChange`); `sweepMetricInfo.m` lists every metric with its unit, role and comparison |
| `Scripts/calibrateQuality.m` | stage 3: quality-threshold statistics, thresholds and flag rates (section 6) |
| `Scripts/motionComparisonReport.m` | per-subject motion comparison for a meeting (section 7) |

## 1. Building blocks

### Runs and conditions
A sweep fits every subject under several conditions (sets of settings). For each subject and condition, the collection uses the **latest completed run** with the condition's tag (`sw-<sweep>-<condition>`; completed = `config_resolved.json` exists). Everything a metric needs comes from that run: its maps and coefficients, its manifest (the frames used in each regime), its frame-use file, its images and, for motion sweeps, its motion decision.

### Images
The metrics read the **run's own images** (`sorted_ASE_Files` in the run manifest), as natural-log signal ln S at every brain voxel. For motion sweeps these are the condition's image set: raw frames when the decision is "no correction", motion-corrected frames otherwise. Values ≤ 0 are treated as missing. Single acquisitions are used throughout: repetitions are never averaged here, even if the fit averaged them.

### Regimes and τ
A frame of echo e with dTE has τ = dTE + TE_e − TE_1 (ms). The fit splits frames into a short regime (τ ≤ t_crit − 3 ms by default) and a long regime (τ > t_crit + 12 ms); the transition band and the z-shim block are not fitted. The **regime frames of a run** are the frames it actually used in each regime: the manifest's `longInds_good` / `shortInds_good`, kept only where `usePts_full` is true (this drops the z-shim block and frames excluded by the frame use).

### Comparison sets (since 2026-12-03: pairwise by default)
A sweep asks one question per condition: **does it do better than the reference** (the current default)? So each condition and the reference must be scored on the same frames. Frames a condition excludes are not a random sample (in a motion sweep they are the in-motion frames, which fit worst), so scoring each condition on its own frames would reward it for leaving them out. Counting frames cannot correct that, because the bias depends on how bad the dropped frames were.

- **`pairwise`** (the default): for each subject and condition, the frames **that condition and the reference both use**, separately for the long and the short regime (also `commonUse`: frames both keep at all, for the repetition mismatch; and with `dBCorr`, the z-shim voxel-frames neither dropped). The condition and the reference are both scored on that set, and the paired change comes from those two values. The reference row is scored on its own frames. A condition's set depends only on itself and the reference, so no other condition narrows it, and there is no need to know in advance which condition is strictest. With a reference that excludes nothing (the current default), each condition's set is its own frames, and a no-exclusion condition such as `noMC` is scored on every frame. Values of different conditions are on different frame sets: compare their paired changes, not their values.
- **`all`**: one set per subject, the frames that **every** condition of the sweep uses (the method before 2026-12-03). Values are comparable across conditions, but the strictest condition sets everyone's frames.

Chosen with the spec's `"common"` or `aseSweepCollect(..., 'common', ...)`; written to `metrics/common.txt`. A subject without a reference run is scored on each run's own frames, with no paired change. Frames that both runs of a pair exclude are never scored.

When conditions use different echoes (e.g. echo 1 alone vs both echoes), the set contains only frames of the echoes they share.

**Remaining bias of exclusion.** Even on the same frames, a run fitted to fewer frames fits them more closely; the fit-size correction below removes most of it, not all. On bch046 (little motion), a condition that excluded 36 frames without real motion (`tight`) still scored −1.5% on the long-regime residual against `correct`. An exclusion gain of that order is no evidence that excluding helps.

### Regions
Defined per subject on the ASE grid (`aseSweepCollect.m`, `Aux_Mat_Functions/asegOccupancy.m`; label codes also in `calibration/luts/README.md`):

| region | definition |
|---|---|
| `brain` | `ase_brain_mask.nii.gz` (preprocessing stage 6: FreeSurfer `brainmask.mgz` on the ASE grid, holes filled) |
| `csfBorder` | brain voxels that are tissue (xvent mask > 0.5) and touch a non-tissue brain voxel in-plane (3 × 3 × 1 neighbourhood): tissue next to CSF, where misalignment changes the signal most |
| `inferior` | brain voxels in the lowest third of the slices that contain brain: the inferior frontal and temporal lobes, near the sinuses and petrous bone |
| `wm` | cerebral white matter, aparc+aseg labels 2, 41 |
| `cortex` | cerebral cortex, labels 3, 42 and 1000–2999 (aparc) |
| `gm` | cortex plus deep GM: 10, 11, 12, 13, 17, 18, 26, 28 (left thalamus, caudate, putamen, pallidum, hippocampus, amygdala, accumbens, ventral DC) and 49, 50, 51, 52, 53, 54, 58, 60 (right) |
| `bs` | brainstem, label 16 |
| `zshimOK` | brain voxels the quality mask's z-shim checks keep (`computeVoxelQuality` bits 6–8: Gz fit at the grid edge in either echo; echo 1 and echo 2 Gz differing by more than `zshimEcho_maxDiff`, 20 µT/m; more than `zshimFrac_max`, 30%, of the long frames with F < `zshim_Fmin`), from the reference run's per-echo z-shim maps (else the first run with them; a joint-Gz run's only as a last resort), so every condition of a subject is scored on the same voxels (since 2026-12-04; `addZshimRegions` in `aseSweepCollect.m`, option `zshimRegions`). The quality mask itself is off in stages 1–2: this region shows what scores would be where the mask would keep the voxels, without refitting |
| `inferiorZshimOK` | `inferior` ∩ `zshimOK` |
| `subject`, `roi` | not voxel regions: one value per run (frame counts), or a summary over the ROI table |

The aparc+aseg in ASE space (`anat_fs_aparc_aseg_ase.nii.gz`) is on the 1 mm anatomical grid, so `wm`, `cortex`, `gm` and `bs` are taken where the label covers **at least half of the ASE voxel** (occupancy from `segToAseMembership`).

Unless stated otherwise, a voxel metric is reported per region as the **median over the region's voxels** (missing values left out).

### Comparison with the reference condition
Subjects differ far more than conditions do, so every value is also compared with the **reference condition of the same subject** (the spec's `reference`, else the first condition). The column `compare` says how (`sweepMetricInfo.m`):

| compare | paired value | read as |
|---|---|---|
| `relative` | value / reference − 1 | fractional change (shown in % in figures) |
| `difference` | value − reference | change in the metric's unit |
| `absolute` | the value itself | no pairing (counts, or metrics that are already a difference from the reference) |

`summary.csv` gives, per condition, metric and region: the number of subjects, the median and quartiles of the values and of the paired change, and the median paired change per site (`pairedMedian_bch`, `pairedMedian_mdh`).

## 2. Decision metrics (used to choose settings)

### `residualLong`, `residualShort`: fit residual on the comparison set
**What:** how well the run's fit describes the frames of its comparison set (pairwise: the frames it and the reference both use): the root-mean-square difference between the measured and the predicted ln S.

**How** (`metricResidualCommon.m`): the prediction uses the run's own coefficient maps and the fitter's models (`ASE_fitting.m`, `fitASERegimes`), with τ and TE in seconds:

| regime | model | coefficients |
|---|---|---|
| long, 2+ echoes | ln S = c − R2·TE − R2′·\|τ\| | `CoeffsLong` = [c, R2, R2′] |
| long, 1 echo | ln S = c − R2′·\|τ\| | `CoeffsLong` = [c, R2′] |
| short | ln S = b₀ + b₁·τ² − R2·TE (no R2·TE term with one echo; b₀ only if every short τ is 0) | `CoeffsShort` = [b₀, b₁] |

Per voxel, over the common frames of that regime (all echoes the run used): r = ln S − prediction, RMS = √(mean r²). Then a **fit-size correction**: RMS × √(n / (n − p)), with n the number of frames in the run's own regime fit and p the number of coefficients (3 or 2 for the long regime, 2 or 1 for the short regime). The region value is the median over voxels.

**Why the correction:** the frames scored are part of every run's own fit, and least squares fits the frames it was given more closely than unseen ones: in-sample residuals shrink by about √(1 − p/n). A run fitted to fewer frames (one that excludes frames) would otherwise look better for that reason alone. With the correction, every condition estimates the same noise level.

**Units:** natural-log units: 0.03 is about a 3% signal mismatch.

**Read:** lower is better (the model describes the data more closely: less misalignment, less τ-correlated distortion).

**Check:** computed on a run's *own* regime frames without the correction, it equals the fitter's `RMS_L` / `RMS_S` maps (bch046, brain medians identical to 5 digits).

**Caveats:**
- An excluding condition can still look slightly better than it is: the correction removes the average in-sample advantage, not all of it (part of the remaining gap may be model misfit absorbed by a smaller fit set). Judge exclusion with `repMismatch` as well.
- Comparing **different models** (e.g. echo 1 alone vs both echoes): a single-echo fit is fitted to echo 1's frames only, so its residual on those frames is lower by construction (−28% on bch046); here the residual is not a quality measure.
- Runs with **z-shim correction** (`dBCorr`): their data are divided by the attenuation F and weighted by F²; this is not modelled yet, so the value is NaN.

### `anchorWindow`, `couplingSlope_<p>`, `couplingShare_<p>`, `couplingSpread_<p>`, `couplingSpread_vox`: contrast read as motion (since 2026-12-03)
**What:** for the anchors of the run's motion decision (sweep frames with dTE ≤ its window), each 3dvolreg parameter p (roll, pitch, yaw in degrees; dS, dL, dP in mm) is fitted as an offset per repetition + slow drift (linear and quadratic in time) + k·dTE. `couplingSlope` is k (per ms of dTE), `couplingShare` the share of the drift-free variation that dTE explains (partial R²), `couplingSpread` |k| × window (the systematic change across the anchors' dTE range), `couplingSpread_vox` the spreads combined, approximately, in voxels (translations / voxel size; rotations × 70 mm / voxel size, pitch and roll through-slice, yaw in-plane; in quadrature). Region "subject".

**Why:** real head motion does not follow the dTE schedule (dTE is interleaved in time), so coupling is ASE contrast read as motion. The repetition mismatch cannot see it, because both repetitions share the schedule: a dTE-dependent false transform misaligns both repetitions' same-dTE frames alike. Widening the anchor window samples motion more densely but includes larger dTE; this metric shows when that starts to cost. `anchor_windows.png` draws it against the window, below the alignment metrics (sweeps whose conditions differ in window; several sweeps with the same reference window joined by `aseSweepAnchorWindows`).

**Stage 1b (23 subjects):** dTE explains 10–20% of the anchors' dS and pitch variation at 8–17 ms (more at 4 ms, whose 10 anchors make the fit unstable); the spread stays at about 0.1 mm (dS), 0.1° (pitch), 0.05 mm (dP), about 0.07–0.09 voxels combined, from 8 to 17 ms.

### `zshimInfoLong`, `zshimInfoShort`, `zshimInfoLow`: precision kept by the z-shim correction (since 2026-12-03)
**What:** the cost side of `dBCorr`. A dBCorr run fits S / F, so a voxel-frame with attenuation F carries noise σ / F; the fit weights it by w (F² with `zshim_weightF2`, else 1; 0 for the frames it leaves out). Per voxel and regime, the effective number of frames is n_eff = (Σw)² / Σ(w²/F²) (with F² weights: ΣF²), and I = n_eff / n, n = the frames in the run's own regime fit. I = 1: nothing lost (every run without dBCorr); I = 0.5: the precision of half the frames, standard errors about 1/√I = 1.4 times larger. Region medians for each regime; `zshimInfoLow`: the fraction of the region's voxels below 0.5 in the long regime. Computed from F rebuilt from the run's Gz maps (`zshimLogF.m`), as the residual does.

**Why:** the residuals show whether the corrected model fits the data better (bias); this shows what it costs in precision. bch046: long regime, `dB` keeps 0.92 of the precision over the brain, 0.78 in the inferior third, where 39% of voxels keep less than half; the short regime 0.998.

**Caution, z-shim variants and the residual:** a dBCorr run leaves out voxel-frames (F below its cutoff), and the pair is scored only on the voxel-frames neither left out. A variant that leaves out more (`dB-drop`: F < 0.5; a higher `zshim_Fcut`) is then scored where its fit did not have to cope with the hardest frames, so its residual looks better for that reason (bch046: `dB-drop` −36% in the inferior third, `dB` +13%). Compare such variants on the residual and `zshimInfo` together.

### `repMismatch_e<k>`: agreement of the two repetitions
**What:** how well the two repetitions of the sweep agree at the same dTE, per echo k. Both repetitions see the same contrast, so with perfect alignment they differ only by noise; misalignment between repetitions (motion, drift) adds to the difference.

**How** (`metricRepMismatch.m`): for each sweep point (dTE) whose frames are in `commonUse` in both repetitions: d = (ln S_rep1 − ln S_rep2) / √2; per voxel, √(mean d²) over those points; region median. The √2 makes it an estimate of the noise level of a single ln S if the repetitions differ by noise alone. With more than two repetitions, every pair of consecutive repetitions counts.

**Units:** log units. **Read:** lower is better.

**Properties:** independent of the fit; uses the same pairs for the condition and the reference, so it has no in-sample bias. It depends only on the images: conditions with the same image set (e.g. two corrected conditions that differ only in which frames they exclude) get the same value. It therefore measures what **correction** does, not what **exclusion** does.

### `gzEchoDiff`: agreement of the two echoes' z-shim gradient
**What:** the through-slice field gradient Gz is estimated separately from each echo's z-shim block. Both echoes come from the same excitation and see the same gradient, so the estimates should agree.

**How** (`metricZshim.m`): |Gz_e1 − Gz_e2| per voxel (µT/m), from the run's `Gz_e1` / `Gz_e2` maps; region median. Needs `quality.zshimEstimate = true` in the fit (otherwise no rows). Each Gz is fitted from the z-shim moments the run's frame use keeps.

**Compare:** difference (µT/m). **Read:** lower is better: misplaced z-shim frames (they hold the last anchor's transform) or excluded moments make the two estimates disagree.

## 3. Context metrics

### Frame use (region `subject`; `metricFrameUse.m`)
| metric | meaning |
|---|---|
| `nExcluded` | frames excluded by the run's frame use (motion decision) |
| `repsDropped` | repetitions dropped whole by the motion decision |
| `corrected` | 1 if the run used motion-corrected images, 0 if raw (NaN if no decision file) |
| `nLong`, `nShort` | frames (all echoes) in the run's long / short regime fit |
| `nCommonLong`, `nCommonShort` | frames scored in each regime (the comparison set: pairwise, the condition's and the reference's shared frames) |

### `gzAvailable`
Fraction of the region with a finite Gz for every echo the run used (`metricZshim.m`). Falls when too few z-shim moments survive the frame use (fewer than `zshim_minMoments`, 4).

### `zshimPass` (since 2026-12-04)
Fraction of the region in `zshimOK` (`metricZshim.m`): the share the quality mask's z-shim checks would keep. The same for every condition of a subject (one voxel set per subject). Context for stage 2: the cost of relying on the mask to remove voxels where the z-shim correction cannot be trusted.

### `OEF`, `R2P`, `vCBV`, `R2`: parameter values
Voxel medians of the run's parameter maps per region (`metricValues.m`), as the fitter wrote them: values outside the physiological bounds are clipped to the bounds (`physBd_*`, `physBdClipVal` empty). R2 is not available with one echo. Compare: difference (in the parameter's unit; R2, R2′ in 1/s).

### ROI changes against the reference (region `roi`; `metricRoiChange.m`)
From the runs' ROI tables (`_ROI_Stats.csv`: each ROI's parameters from a **fit of the region's averaged signal**), over the ROIs present in both the run and the reference run of the same subject. The ROIs are whatever the fit's lookup tables list (with `GM_WM_long.txt`: 162 regions: deep GM, brainstem and its parts, corpus callosum, 68 cortical `ctx-*` and 68 `wm-*` regions; plus WM / GM / BS when the `anat_fs_wmgmbs` segmentation is added), so these are summaries over all ROI types together.

| metric | meaning |
|---|---|
| `roiAbsDiff_OEF`, `roiAbsDiff_R2P`, `roiAbsDiff_vCBV` | median over ROIs of \|value − reference value\| |
| `roiDiff_OEF` | median over ROIs of OEF − reference OEF (signed: a systematic shift) |
| `roiFinite_OEF` | number of ROIs with a finite OEF. **Counts OEF = 1** (the upper bound, where R2′ is large against vCBV) as finite: in stage 2 that hid most of the difference between conditions (`Scripts/zshimStage2Figures.m` counts valid ROIs, 0 < OEF < 1, separately) |
| `roiLost_OEF` | ROIs with a finite OEF in the reference but not in this run |

The reference condition itself gives 0 for the differences.

## 4. The figure (`sweep_metrics.png`)
One panel per main metric: `residualLong` (brain, CSF border, inferior third), `residualShort` (brain), `repMismatch_e1` (brain), `gzEchoDiff` (brain), `nExcluded`, `roiAbsDiff_OEF`. Rows are conditions; each subject is one symbol (the same colour, marker and height within every row and panel; key at the top); the black bar is the median over subjects. Relative metrics are shown as % change against the reference, difference metrics in their unit, absolute ones as values.

## 5. Metric roles per stage
| stage | decision metrics | context |
|---|---|---|
| 1, motion | `residualLong` / `residualShort` (brain, CSF border, inferior third), `repMismatch`, `gzEchoDiff` | frame use, parameter values, ROI changes, per-site medians |
| 2, z-shim and fit model | residuals in the inferior third (all voxels and `inferiorZshimOK`), valid ROI OEF in susceptibility regions (`Scripts/zshimStage2Figures.m`) | `zshimInfo*`, `zshimPass`, `gzEchoDiff`, parameter values, ROI changes; echo 1 alone and An & Lin 2003 as references |
| 3, quality thresholds | false exclusion in clean deep WM, selection bias (section 6) | flag rates per tissue, group and site; threshold spread |

The between-subject spread of OEF is never used to choose a setting (OEF may differ with age and sex in the cohort).

## 6. Stage 3: quality-threshold calibration (`Scripts/calibrateQuality.m`)
Run on one diagnostic fit per subject (every quality diagnostic, `writeRawMaps = true`, `normErr = false`); nothing is refitted: thresholds are applied to the saved maps with `computeVoxelQuality` itself.

**Tissues** (from the aparc+aseg occupancy on the ASE grid): `cleanDeepWM` (cerebral WM occupancy ≥ 0.9, eroded by a 3 × 3 × 3 cube, (CSF) fraction 0), `WM`, `cortex`, `deepGM`, `brain` (occupancy ≥ 0.5); since 2026-12-04 also `inferior` (brain voxels in the lowest third of the slices with brain), `suscCortex` (aparc inferior temporal, medial / lateral orbitofrontal, entorhinal, temporal pole, fusiform, parahippocampal) and `superiorCortex` (superior frontal, pre- / postcentral, superior parietal, paracentral, precuneus), occupancy ≥ 0.5. Only clean deep WM sets thresholds; the others show where flags fall.

**Statistics** (one per criterion, per voxel; `distributions.csv` gives n, mean and percentiles p1–p99 per subject, run and tissue):

| statistic | criterion (quality bit) | definition |
|---|---|---|
| `vcbvZ` | vcbvZ (2) | \|z\| of the difference between the intercept and the short-regime-curvature vCBV estimates |
| `zshimEcho` | zshimEcho (7) | \|Gz_e1 − Gz_e2\| (µT/m) |
| `kZ` | quadSign (1) | z-score of the short-regime curvature (positive = the wrong sign) |
| `snrMin` | lowSNR (3) | lowest SNR over the echoes (repetition noise) |
| `veinRatio` | vein (5) | raw vCBV / the subject's tissue-median vCBV |
| `csf` | (CSF) (4) | (CSF) fraction (not brain tissue) |
| `zshimFrac` | zshimFrac (8) | fraction of long frames attenuated below `zshim_Fmin` |
| `r2pF`, `r2pRelDiff` | r2pEcho (9) | F statistic and relative difference of the per-echo R2′ |
| `imErrS0` | imErr/S0 (10) | unnormalized imErr / echo-1 spin-echo signal (from `_imErrS0`, or imErr / (SNR_e1 × σ_e1) for runs fitted with `normErr` false before it was written) |
| `imErr` | An's lab filter | unnormalized Bessel-model RMS fitting error (raw signal units) |

**Thresholds** (`thresholds.csv`, one row per criterion and percentile: `targetPct` 99 and `comparePcts`, default 95; column `setPct`): per criterion, the p99 of the statistic in clean deep WM (p1 for SNR), pooled over the calibration subjects (`splitFile` or `calibSubjects`; stage 3: `calibration/s3-split.tsv`) (so about 1% of tissue that should be kept is excluded by each criterion alone), with the per-subject minimum / median / maximum and CV, and the leave-one-subject-out range.

**Flag rates** (`flagRates.csv`): fraction of each tissue flagged, per subject, run, threshold set and criterion, and `combined` (any criterion). Threshold sets: `runDefaults` (the run's own quality settings), `calibrated` (with the pooled thresholds of `calibrateFields`), `calibratedP95` (the same at p95), any extra sets given, and `anlabImErr30`: An's lab's filter, a voxel kept only if `imErr` < 30 (no fit counts as excluded). The combined target: below 10% false exclusion in clean deep WM for every validation subject.

**Caveat on `anlabImErr30`:** An's lab computes their error on smoothed data (about a 5 mm box: 3 × 3 voxels in-plane, one slice), which lowers it (bch046: their median 13.9 against our noDB 19.5); on our unsmoothed data the same cut-off is stricter (bch046: 0.9% of clean deep WM but 33% of the brain excluded, against about 12% of ROI voxels for their own filter).

**Voxel by voxel against the mask** (`Scripts/compareMaskImErr.m`, since 2026-12-08; job `calibration/jobs/mask_vs_imerr.sbatch`). Reads a calibration folder's subjects and runs, builds the production mask (the run's quality block with `ase_config.json`'s quality settings) and three error filters on calibrateQuality's tissues: `imErr30` (An Lab's), `relErr` = imErr / S0 (S0 = echo 1's base signal, `SNR_e1 × sigma_e1`) and `noiseErr` = imErr / `sigma_e1`; the last two cut where they exclude, pooled over the brain, the same share as `imErr30`, so only where the exclusions fall differs. Writes `imErrCompare/`: overlap (both, mask only, filter only, Dice), the voxels of each category (OEF, S0 and sigma relative to the brain median, imErr, quality bits), exclusion per S0 decile, and the median OEF each filter keeps. bch046 (dB): Dice 0.79 over the brain; `imErr30` excludes 26% of the middle S0 deciles and 53% of the brightest, `relErr` 28% and 29%: the raw cut-off follows brightness; the voxels only it excludes are 1.6× the brain's median signal. With `writeMaps` (default true) it also writes `imErrCompare/maps/<subject>_<run>_maskVsImErr.nii.gz` (uint8: 1 kept by both, 2 excluded by the mask only, 3 by the filter only, 4 by both; 0 outside the brain), for FSLeyes with `calibration/luts/maskVsImErr.lut`, and `Scripts/maskImErrMapFigure.m` draws them as axial slices. **Every count and map covers the brain only** (FreeSurfer brain labels on the ASE grid, occupancy ≥ 0.5, CSF excluded), while a fit's `imErr` covers every fitted voxel: thresholding a fit's `imErr` map in a viewer also shows the non-brain voxels at the skull base (bch046: 13,412 voxels with imErr < 30 outside the brain, against 47,678 inside).

## 7. Motion comparison report (`Scripts/motionComparisonReport.m`)
For a motion sweep (e.g. `calibration/sweeps/pi-motion-3subj.json`), after `--collect`:
- `parameters.csv`: OEF, R2, R2′, vCBV per subject, condition and region WM / GM / BS, from two sources: `roiFit` (fit of the region's averaged signal, from the `anat_fs_wmgmbs` segmentation: ROI membership with `minOverlapFrac` 0.25, weighted by occupancy) and `voxelMedian` (median of the maps over voxels at least half covered by the region); value, change and % change against the reference.
- `fitQuality.csv`: the section 2–3 metrics (residuals, repetition mismatch, Gz agreement, frame use) per subject and condition, with the paired change.
- `motion_comparison.png`: per subject, % change against the reference of the four parameters (ROI fits) in WM / GM / BS and of the fit-quality metrics, with the reference values.
- `regions.txt`: the label codes used.
