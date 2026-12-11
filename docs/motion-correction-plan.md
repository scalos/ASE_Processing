# Motion correction and ASE contrast: problem and plan

Status: **implemented and merged (2026-11-30)**; `motionMode=anchors` is the default. First cohort run done; the thresholds are being reconsidered (see "Cohort results" below). **Added 2026-12-01:** an optional jump rule matching An's lab (implementation step 6), for the calibration sweep ([calibration-sweep-plan.md](calibration-sweep-plan.md), stage 1).

## Design (agreed 2026-11-25 to 2026-11-30)

### Estimating motion
- **Anchor frames.** Motion is estimated only on sweep frames with dTE ≤ `motionAnchorMaxDTE` (default 8 ms: 18 frames, one every 5 frames ≈ 19 s; kept after calibration stages 1b/1c, decisions.md 2026-12-07; 17 ms was the default from 2026-12-04 to 2026-12-07), each registered to the base, frame 45 (the middle spin echo, `ase_base`; frame 0 before 2026-12-02). The window is a setting, so it can be narrowed to dTE = 0 alone.
- **Other frames** get transforms interpolated linearly (all 12 matrix entries) in acquisition order. Motion between two anchors is ignored: if it is large, the next anchor shows it; if it is small, it cannot be separated from the contrast-driven estimates anyway (known limitation, accepted).
- **Z-shim block:** never used for motion; it holds the last anchor's transform. **Echo 2** always reuses echo 1's transforms.

### Measuring it
- **Displacement** of a transform T: for each brain-mask voxel centre x, d = T·x − x (mm); divide each component by the voxel size along its axis (1.72, 1.72, 4.8 mm) and take the length. The frame's value is the maximum over the brain mask (`ase_brain_mask.nii.gz`, stage 6: FreeSurfer's whole-brain `brainmask.mgz` including sulcal CSF, holes filled; it replaced an aseg-based mask that left the sulci out, which moved bch046's metric from 0.231 to 0.238 voxels; `3dAutomask` of `ase_base` when there is no anatomy). Linear interpolation means interpolated frames never exceed their anchors.
- **D** = displacement of each frame from frame 0. **J** = displacement between consecutive anchors (T_next·x − T_prev·x), the jump.
- Computed in MATLAB (`matlab/preproc/aseMotionDecide.m`), called by `asePreProcess.sh` stage 7 after the anchor registration; the same function feeds `motionReport.m`, so the figure always shows what the pipeline decided. (A first version in `awk` gave the same results; replaced 2026-11-30 to keep one implementation. With `motionMode=anchors`, preprocessing needs MATLAB; `motionMode=echo1` runs without it.)

### Deciding (all thresholds in voxels; placeholders until calibrated)
1. **Run level:** max D < `motionThreshLow` (0.3) → no correction and no exclusion; the raw frames are used. Otherwise every frame is corrected with the interpolated transforms, then rules 2 and 3 mark frames.
2. **In motion:** J between anchors n and m > `motionJumpThresh` → the frames strictly between n and m (anchors kept: their positions are measured) get `motionJumpAction` (`correct` | `exclude`, default `exclude`: their interpolated transforms are a guess).
3. **High motion:** any frame with D > `motionThreshHigh` (1.0), in motion or settled, gets `motionHighAction` (`correct` | `exclude`, default `exclude`). Rationale: beyond this offset the data are no longer comparable with frame 0's position even after the head settles. Receive-coil sensitivity, the shim (dropout, EPI distortion, through-slice dephasing), through-plane partial volume and the z-shim Gz (measured at the final position) all change. With the interleaved dTE order, such a step is read as τ-dependence: bias, not noise. Excitation itself recovers within about one TR.
   - *An's-lab jump rule* (`motionJumpRule = parameters`, step 6, done 2026-12-01). Instead of J, a jump between anchors n and m is flagged when any translation (dS, dL, dP) changes by more than `motionJumpTransMM` (2 mm) or any rotation (roll, pitch, yaw) by more than `motionJumpRotRad` (0.04 rad = 2.29°). This is An's lab's `cal_motion_frame_by_thresholds` (AnLab_Comp/Data_and_scripts), applied between anchors instead of between frames; same flagged frames and `motionJumpAction` as rule 2. The default rule (`displacement`) is unchanged.
4. **Escalation (hooks, thresholds to set when needed):** a repetition losing more than a set fraction of its frames is dropped whole; a subject is flagged when a regime keeps too few points or the z-shim block keeps too few moments.

### Using the result
- **Frame use:** preprocessing writes `ase_frame_use.1D` (one 0/1 per frame, same for both echoes); `aseFit` ANDs it into `tauUsePts`.
- **One repetition is allowed per dTE point:** averaging uses the repetitions that remain (noise factor 1/√n per point); `estimateRepNoise` uses the dTE points with both repetitions (NaN below a minimum); a dataset acquired with one repetition must run through the same code.
- **Z-shim:** Gz from the surviving moments; NaN and a flag below a minimum (with `dBCorr`, a clear error).

### Pipeline order, outputs and reruns
- **Order (stages renumbered):** 1–3 convert, comments, header → 4 anatomy → 5 register `ase_base` → anatomy → 6 brain mask on the ASE grid → **7 motion** (anchors, interpolate, decide, apply) → 8 segmentations → 9 quality masks. `ase_base` is raw echo-1 frame 0, so registration does not need motion correction; stages 8–9 do not depend on motion.
- **Outputs:** `ase_eK_proc.nii.gz` always (raw frames when not corrected; both echoes resampled with `motionApplyInterp`), `ase_e1_mc_mat.aff12.1D` (interpolated transforms, applied or not), `ase_frame_use.1D`, and `ase_motion_decision.json`.
- **Decision file:** written last, only after all motion outputs were written (deleted on failure). It records two groups of inputs and the result:
  - A, registration: checksums of the raw echo-1 NIfTI and `ase_base`, the anchor list, `volregOpts`;
  - B, decision: the brain-mask checksum (or "automask"), the thresholds and actions, `motionApplyInterp`, a schema version;
  - results: D and J per anchor, the metric, the decision, the excluded frames and why.
- **Reruns:** an A input changed or `--regenMotion` → redo registration and decision; only B changed → recompute the decision and resample only if the transforms or frame use changed (otherwise just rewrite the file); nothing changed → skip ("motion decision up to date"). `--regenNifti` forces everything, as now. The log says why it reran.

## Implementation steps

1. **Renumber and reorder the stages.** *Done 2026-11-30:* old and new script on identical fresh copies of bch046 gave the same 29 outputs (images identical in every frame, text files byte-identical); a rerun is a no-op.
2. **New motion stage:** anchors only, interpolation, the metric (checked against `motionReport.m`), the decision rules, `ase_frame_use.1D`, the decision file and rerun logic. *Done 2026-11-30* (`motionMode=anchors`, now the default; `BashFiles/aseMotionDecide.awk`). Checks on bch046:
   - the anchor-only 3dvolreg matrices equal the anchor rows of an every-frame run (difference 0), and the displacements equal `motionReport.m`'s at all 18 anchors to 4 decimals (then in `awk`; the MATLAB `aseMotionDecide.m` that replaced it gives identical frame use, matrices and parameters, and D and J within 5e-5 voxels);
   - default settings: decision **none** (0.231 voxels at frame 55, `fsrecon` brain mask; 0.240 with the automask fallback), nothing excluded, the raw frames copied;
   - forced cases: `motionThreshLow` 0.1 → correct; `motionJumpThresh` 0.1 → the frames between anchors 0–5, 15–20, 50–55 and 65–70 excluded; `motionThreshHigh` 0.2 → 31 high frames, repetition 2 dropped (23 of 45 excluded); `motionHighAction=correct` keeps them flagged but used;
   - reruns: unchanged inputs skip; a threshold change redoes only the decision (and resamples only when the applied correction changes); a new anchor window or a missing decision file redoes the registration; switching to `echo1` removes the anchors outputs; `perEcho` is refused.
3. **Fitting:** frame use from preprocessing; averaging over the repetitions that remain; repetition noise, z-shim and the noise factor with missing frames; test with one repetition (bch046 with repetition 2 removed). *Done 2026-11-30:*
   - `aseFit.sh` passes `ase_frame_use.1D` (`frameUseFile`) and notes how many frames it excludes; `combineAseReps` averages the usable repetitions per point (noise factor 1/√n); `estimateRepNoise` uses the points usable in every repetition (NaN below 10); Gz is fitted from the usable z-shim moments (NaN below `zshim_minMoments` = 4, an error with `dBCorr`); the low-SNR criterion is unavailable when there is no noise estimate; noise weighting falls back to unweighted.
   - With every frame used, all 30 output maps of a bch046 fit (averaged, repetition noise, z-shim, fit extensions) are identical to the previous code. With 16 sweep and 2 z-shim frames excluded the fit runs (32 points from one repetition, Gz from 6 moments, also with `dBCorr`); with 5 z-shim frames excluded Gz is skipped (an error with `dBCorr`). bch046 with repetition 2 removed fits normally (brain medians R2′ 7.32 vs 7.27, vCBV 0.148 vs 0.148, OEF 0.211 vs 0.211), with the noise and SNR criterion reported unavailable. 4 new unit tests (41 pass).
4. **Report.** *Done 2026-11-30:* `matlab/preproc/motionReport.m` draws `aseMotionDecide`'s result: displacement from frame 0 against `threshLow` / `threshHigh` (high frames ringed), the jump between consecutive anchors against `motionJumpThresh` (in-motion intervals shaded), two strips per frame: its flag (none / in motion / high / both: a possible problem) and its action (not corrected / corrected / excluded / excluded with its repetition: what was done), the six parameters, the displacement map, and the decision with counts. Examples: [bch046, default settings](figures/motion/motion_report_bch046.png) (no correction; with the every-frame registration) and [bch046 with test thresholds](figures/motion/motion_report_bch046_test_thresholds.png) (low 0.1, jump 0.1, high 0.2: chosen only to show the markings, including a dropped repetition). Stage 7 writes it to the session (`motionReportName`); `motionReportFullReg` adds the every-frame registration in grey (≈ 2 min; 22 s for the 18 anchors). Run alone, it recomputes the decision from the session's anchor files and recorded settings, or registers the anchors itself for sessions without them. 5 unit tests on a synthetic session (`tests/test_aseMotionDecide.m`). Stage checks repeated with the MATLAB decision: same decisions and exclusions in every forced case, the rerun triggers, `motionReportFullReg` added without redoing the decision, and failures (MATLAB missing, a bad code folder, an error inside the stage) stop the subject and leave no decision file, so the next run redoes it.
5. **Evaluation** on bch046 (fit residuals, maps, Gz agreement, repetition noise against the current pipeline), then calibrate the thresholds on cluster subjects with more motion. *bch046 done 2026-11-30* (below); calibration on the cluster pending ([calibration-sweep-plan.md](calibration-sweep-plan.md)).
6. **An's-lab jump rule.** *Done 2026-12-01* (checks at the end of this step). Planned changes, as built:
   - `aseMotionDecide.m`: settings `jumpRule` (`displacement` default | `parameters`), `jumpTransMM` (2), `jumpRotRad` (0.04). Per pair of consecutive anchors, ΔT = largest |change| of dS, dL, dP (mm) and ΔR = largest |change| of roll, pitch, yaw (3dvolreg degrees → rad); flag when ΔT > `jumpTransMM` or ΔR > `jumpRotRad`. Flagged frames and actions as rule 2. ΔT and ΔR per anchor in the result and the decision JSON, with the new settings.
   - `asePreProcess.sh` / `ase_config.json`: keys `motionJumpRule`, `motionJumpTransMM`, `motionJumpRotRad` (defaults, pipeline keys, flags, MATLAB call); added to the decision's B inputs, so changing them redoes only the decision; `motionSchema` 1 → 2 (existing sessions recompute their decision once, identical under the default rule).
   - `motionReport.m`: under the parameter rule the jump panel shows max(ΔT / `jumpTransMM`, ΔR / `jumpRotRad`) per anchor against 1, labelled with the limit that was hit (one axis, no `yyaxis`). `motionCohortReport.m`: the largest-jump column and the jump calibration curve use the same ratio; the CSV gains `jumpRule`, `maxJumpTrans_mm`, `maxJumpRot_rad`.
   - Tests (`tests/test_aseMotionDecide.m`): a pure 1.5 mm through-plane shift (0.31 voxels) is flagged by the displacement rule at 0.3 but not by the parameter rule; a 0.05 rad rotation is flagged by the parameter rule; the default rule is unchanged.
   - Docs: settings.md, outputs.md (decision JSON fields), this section.
   - **Remaining differences from An's lab** (accepted 2026-12-01):

     | | An's lab | adapted rule |
     |---|---|---|
     | compared | consecutive frames (3.8 s), `mcflirt` (mutual information) on every frame | consecutive anchors (19 s), 3dvolreg on anchors only (free of contrast-driven shifts) |
     | excluded | only the frame after the jump | the frames between the two anchors (anchors kept) |
     | echoes | echo 2 registered and flagged separately | echo 2 uses echo 1's transforms and flags |

     Over 19 s, slow drift adds to the jump, so the adapted rule usually flags at least where theirs would. The exception is a movement that returns within one anchor interval: their frame-to-frame rule would flag it, the anchor difference may not. A closer match, if ever needed: apply the rule frame to frame on the every-frame registration (`motionReportFullReg`), which brings back the contrast-driven shifts.
   - **Checks (2026-12-01):**
     - Unit tests: 3 new (a 1.5 mm through-plane shift flagged only by the displacement rule; a 0.05 rad rotation flagged only by the parameter rule; the new decision-file fields); all 50 tests pass.
     - bch046, default settings: the schema change recomputed only the decision. Same result (none, 0.2375 voxels, nothing excluded); `ase_eK_proc`, frame use and transforms unchanged; a second run skips.
     - bch046 under An's limits (low 0, parameters 2 mm / 0.04 rad, high 3): corrected, nothing excluded. Its largest change between anchors is 0.16 mm and 0.0024 rad, far under the limits.
     - Forced limits (0.1 mm / 0.001 rad): 9 anchor intervals flagged (6 by rotation, 3 by translation), 36 frames excluded; the report labels each bar by the limit hit. Back to the defaults: the raw frames are copied again (identical voxel data).
     - The cohort report reads decision files with and without the new fields (older ones: NaN in the new CSV columns).

## Feedback from the motion presentation (2026-12-01), built 2026-12-02

Three requests from the meeting, built on branch `motion-feedback` and checked on a local copy of bch046.

### 1. Displacement after correction, in the report

The top panel of `motion_report.png` now also shows what is left after correction (decision `correct` only; otherwise the key says no correction was applied):

- **Green squares:** the corrected anchor frames (`ase_e1_proc`) registered to the base again with the same `3dvolreg` (`ase_e1_mc_after*.1D`, seconds). By construction this is close to zero: the correction applies exactly the transforms estimated at the anchors, so the curve checks that the correction was applied and shows the resampling and registration floor. It cannot judge the interpolated frames between anchors.
- **Green dots** (`motionReportFullReg=true`): every corrected frame registered (about 2 min), next to the grey every-frame registration of the raw data. Both read some ASE contrast as motion, so the gap between grey and green is what the correction changed at each frame.

bch046 (base at frame 45, correction forced with `motionThreshLow=0`): at the anchors, up to 0.22 voxels before and at most 0.017 after (median 0.006). Every sweep frame: median 0.197 voxels before, 0.141 after (repetition 1: 0.238 → 0.143; repetition 2: 0.172 → 0.136). What stays after correction is mostly ASE contrast that registration reads as motion, so 0.14 voxels is roughly this method's floor here, not motion that was missed.

### 2. Comparing raw and corrected volumes in fsleyes

With `motionQC=true`, stage 7 writes `session_ase/motion_qc/` (outputs.md): echo 1 raw (`_raw`) and corrected (`_mc`) as the anchor frames (4D), their standard deviation, and, with two repetitions, each sweep frame of repetition 2 minus the same frame of repetition 1 (same dTE, so only motion and noise are left) and its RMS. Motion shows as bright rims at the brain edge and the ventricles, which should fade after correction. The non-anchor frames are not useful to compare by eye: their contrast changes far more than the motion.

From `session_ase`:

```bash
# one map per condition: flick between the two top overlays (or use the opacity slider)
fsleyes ase_base.nii.gz \
  motion_qc/repdiff_rms_raw.nii.gz -cm hot -dr 0 60 \
  motion_qc/repdiff_rms_mc.nii.gz  -cm hot -dr 0 60 \
  ase_brain_mask.nii.gz -ot mask -o -mc 0 1 1

# the anchor frames as movies against the brain-mask outline: raw jitters, corrected stays put
fsleyes motion_qc/anchors_raw.nii.gz motion_qc/anchors_mc.nii.gz ase_brain_mask.nii.gz -ot mask -o -mc 1 0 0
```

`anchors_std_*` reads the same way as `repdiff_rms_*`. Display ranges are a starting point: the brain mean of `repdiff_rms` is about 20 on bch046. Whether fsleyes steps two 4D overlays together when they are linked in the overlay list has not been checked; otherwise set the volume of each.

bch046 (base at frame 45, corrected), brain means: repetition-difference RMS 22.9 raw → 20.1 corrected (−12%), anchor standard deviation 22.9 → 21.7 (−5%).

### 3. Choice of the spin echo used as `ase_base`

New setting `baseSpinEcho`: the spin echo of repetition 1, 2, … or `middle` (the spin echo nearest the middle of the series); **`middle` is the default since 2026-12-02**. `baseFrame` still takes any frame and, when set, takes precedence (`baseFrame=0` gives the old base). With 2 repetitions the spin echoes are frames 0 and 45 of 98, so `middle` is frame 45, and slow drift is split around the base instead of growing from frame 0.

- `ase_base_settings.txt` records the frame the base was made from. A change rebuilds `ase_base` and forces everything that depends on it: registration to the anatomy, brain mask, motion (anchors, decision, report, QC images), segmentations and quality masks. Asking for the same frame another way (`middle` → `2`) redoes nothing. Bases made before this was recorded are taken as frame 0. Reconverting echo 1 now also rebuilds the base (before, the old base was kept).
- The decision file records `baseFrame`, and the report marks it and labels the axis "displacement from the base". Displacements, `motionThreshLow` and `motionThreshHigh` are all relative to the base, so a new base means a new calibration: stage 1 of the calibration sweep is rerun with it.
- bch046 with the base at frame 45: the largest anchor displacement is 0.22 voxels at frame 5 (0.24 at frame 55 with the base at frame 0).

**Checks:** a run with the defaults recorded the existing base as frame 0 and redid nothing else; `baseSpinEcho=middle` rebuilt the base from frame 45 and redid stages 5–9; a rerun, and `baseSpinEcho=2`, skip; `baseSpinEcho=3` (2 repetitions) and `baseSpinEcho=first` stop with a clear message. A first version reused the every-frame registration made against the old base; it is now removed whenever the anchors are registered again. MATLAB tests: 66 pass (one new: the base frame is recorded and does not change the displacements).

## Evaluation on bch046 (2026-11-30)

The test session was brought up to date first (`fsrecon` anatomy and registration, brain mask from `brainmask.mgz`, `motionMode=anchors`; the previous motion and registration files were kept in a local scratch copy, removed 2026-12-08). Its decision: **no correction** (0.238 voxels). Three versions of the same session, identical registration, fitted with the same settings (config defaults, stacked repetitions, quality mask and all diagnostics, ROI statistics):

| | old: every frame (`echo1`) | anchors, corrected (`motionThreshLow=0`) | anchors, not corrected (default) |
|---|---|---|---|
| RMS_L / RMS_S, brain | 0.0281 / 0.0108 | 0.0280 / 0.0110 | 0.0298 / 0.0118 |
| RMS_L / RMS_S, CSF border (tissue next to CSF) | 0.0289 / 0.0112 | 0.0290 / 0.0115 | 0.0316 / 0.0128 |
| RMS_L / RMS_S, inferior third | 0.0731 / 0.0200 | 0.0715 / 0.0202 | 0.0722 / 0.0210 |
| repetition noise σ, echo 1 / 2 | 9.01 / 7.43 | 9.32 / 7.74 | 10.02 / 8.26 |
| \|Gz echo 1 − Gz echo 2\| (µT/m) | 3.30 | 2.89 | 2.90 |
| flagged implausible / quadSign / vcbvZ (% brain) | 22.2 / 13.6 / 24.6 | 20.5 / 12.0 / 22.1 | 20.5 / 11.6 / 20.8 |
| quality-kept (% brain); ROI fraction excluded | 41.7; 0.470 | 44.6; 0.438 | 45.4; 0.429 |
| median R2′ / vCBV / OEF, brain | 8.28 / 0.153 / 0.214 | 8.25 / 0.153 / 0.213 | 8.25 / 0.153 / 0.213 |
| median R2′ / OEF, inferior third | 13.73 / 0.162 | 13.92 / 0.159 | 13.94 / 0.159 |

Voxelwise median |difference| over the brain, as % of the old median: anchors corrected vs old: R2′ 10.4%, vCBV 9.1%, OEF 4.4%; anchors not corrected vs old: 10.5%, 8.9%, 4.5%; anchors corrected vs not: 1.9%, 1.6%, 0.9%. ROI table (149 regions): mean |OEF difference| 0.006 old vs anchors, 0.003 anchors corrected vs not.

Reading:
- **Anchors vs the old per-frame registration.** With anchors (corrected or not), fewer voxels fail the criteria that react to a τ-dependent distortion of the decay (implausible, quadSign, vcbvZ: 1.7–3.8 points fewer), the two echoes' Gz agree better (2.9 vs 3.3 µT/m), and about 3–4% more of the brain passes the quality mask. That is the expected effect of no longer reading contrast as motion. The old method's slightly lower residuals and repetition noise do not argue for it: registering every frame to frame 0 also pulls each frame toward frame 0's appearance, and its τ-correlated shift is the same in both repetitions at a given dTE, so it cannot show up in σ.
- **Correcting or not with anchors.** Correcting lowers the residuals (brain RMS_L 0.0298 → 0.0280, −6%; CSF border −8%) and the repetition noise (−7%), with the maps changing by 1–2% voxelwise. So even this subject's 0.24-voxel real motion is measurable in fit quality, although it barely moves the parameters. This bears on `motionThreshLow`: on bch046, 0.3 voxels skips a correction that does help the fit a little. To weigh against the cohort before choosing the threshold.

**Cohort figure** (*done 2026-11-30*): `matlab/preproc/motionCohortReport.m` reads every subject's decision file and draws, per subject sorted by motion, the largest displacement and largest jump against the thresholds (coloured by decision) next to a heatmap of displacement per frame with the excluded frames marked; then calibration curves (the share of subjects corrected, or with in-motion or high frames, for any threshold; the share of sweep frames flagged for any jump or high threshold) at the current settings, and a summary (decisions, excluded frames, dropped repetitions, subjects without a decision file, whether the settings agree). It also writes a table with one row per subject. `asePreProcess.sh` draws it in `allSubjDir` after a multi-subject run (`motionCohortReportName`); by hand: `motionCohortReport('<allSubjDir>')`. Tested on a synthetic cohort (22 made-up subjects decided by `aseMotionDecide` with random motion and shifts, plus bch046 and one missing subject): [figures/motion/motion_cohort_synthetic.png](figures/motion/motion_cohort_synthetic.png) — the subjects are not real; the figure only shows the layout.

## Cohort results (cluster, 23 subjects, 2026-11-30)

The first cohort run used the default settings (low 0.3, jump 0.5 → exclude, high 1.0 → exclude, repetition dropped above 0.5). From `motion_cohort.csv`:

| | |
|---|---|
| decision | 18 corrected (9 with frames excluded), 5 not corrected |
| frames excluded | 303 of 2256 (13.4%) |
| repetitions dropped | 4 subjects (mdh198, mdh202, mdh199, mdh206) |
| largest displacement | median 0.66, max 2.10 voxels |
| largest jump | median 0.39, max 1.18 voxels |
| sweep frames flagged | 5.4% in motion; 6.0% high |

Findings:
- **Most large motion is slow drift, not sudden movement.** In 10 of 23 subjects the largest displacement is at frame 85, the last anchor before the z-shim block. Several subjects drift past 1 voxel with small jumps; the clearest is mdh206 (largest displacement 1.20 voxels, largest jump 0.33). The interpolated correction suits this kind of motion, because the transforms change smoothly.
- **The high-motion rule removes most of the excluded data.** It is measured from frame 0, so a slow drift crosses it late in the scan. That pushes repetition 2 past the 50% rule, and the whole repetition is dropped for the 4 subjects above (53–61 frames each, about 235 of the 303 excluded).
- **The z-shim block is lost with it.** The z-shim frames hold the last anchor's transform, so when that anchor is high, all 8 are excluded. Gz needs at least 4 moments (`zshim_minMoments`), so there is no Gz for mdh198, mdh202, mdh199, mdh206 and mdh197. Those frames were never measured as moving; they inherit the drift.
- **The jump rule catches real events.** bch044 (jumps up to 1.1 voxels mid-scan): 25 frames excluded, both repetitions kept. The jump curve falls steeply: 5.4% of sweep frames are over 0.5. Calls close to the threshold: mdh186 (0.52), mdh209 (0.53).
- **The lower threshold barely separates subjects.** The 5 subjects not corrected are at 0.24–0.28 voxels, just under 0.3. On bch046 (0.24 voxels), correcting still lowered fit residuals by about 6% (evaluation above).
- **Site imbalance.** Six of the 7 subjects with the most motion are `mdh`, and all 4 dropped repetitions are `mdh`. Any exclusion threshold removes more data from one site, which may bias comparisons between sites.

Direction (pending discussion with the PI):
1. **Loosen the high threshold** (about 1.5–2 voxels), and possibly change what it does: `motionHighAction=correct` (flag, keep) and let the jump rule do the excluding, or measure from the median anchor position instead of frame 0. Any of these keeps repetition 2 and the z-shim block for the drift subjects.
2. **Protect the z-shim block:** high motion on held z-shim frames as a flag only, or exclude them only after a jump into the block.
3. **Test before choosing numbers:** repeat the bch046 comparison on one drift subject (mdh206 is the cleanest). Fit it with the high frames excluded and with them corrected, then compare residuals, repetition noise and the maps. If the corrected fit is as good or better, rule 3's default should be `correct`.
4. **Lower threshold:** 0.3 or 0 (correct every subject) changes only the 5 low-motion subjects; the bch046 result leans towards 0.

**Later, only if a subject needs it:** keep the largest group of frames whose positions agree within `motionThreshHigh` (instead of always measuring from frame 0); a data check of the new steady state from same-dTE pairs across repetitions.

## Three-subject comparison (2026-12-01)

Requested by the PI: motion correction on and off for a subject with slow drift (mdh198_250412), one with jumps (bch044_250809) and one with little motion (bch046_250816). Spec `calibration/sweeps/pi-motion-3subj.json` (run on the cluster with `aseSweep.sh --collect`), report `Scripts/motionComparisonReport.m`; metric definitions in [calibration-metrics.md](calibration-metrics.md). All three conditions with the high-motion rule off (3 voxels):
- `noMC`: no correction (lower threshold 3 voxels, above mdh198's 2.1); the reference;
- `MC`: every frame corrected, none excluded (jump threshold 10 voxels);
- `anlab`: corrected, frames between anchors excluded when a parameter changes by more than 2 mm / 0.04 rad.

**An's rule excluded no frames in any of the three subjects** (bch044's largest jump, 1.11 voxels, stays under 2 mm / 0.04 rad), so `anlab` is identical to `MC` here.

**Fit quality, `MC` against `noMC`** ([table](figures/motion/fitQuality_3subj.csv)):

| subject | motion (largest displacement / jump, voxels) | long residual | long residual, CSF border | short residual | repetition mismatch echo 1 / 2 |
|---|---|---|---|---|---|
| mdh198 (drift) | 2.10 / 0.69 | −32% | −41% | −33% | −38% / −35% |
| bch044 (jumps) | 1.51 / 1.11 | −16% | −19% | −20% | −23% / −20% |
| bch046 (little) | 0.24 / 0.14 | −6% | −8% | −7% | −10% / −12% |

Correction makes the data fit the model much better, and the gain grows with motion; the repetition mismatch (no fit involved) falls by more than a third for mdh198.

**Regional values change little.** ROI fits of whole WM / GM: OEF within ±1.1% for all three (mdh198 WM 0.266 → +0.9%, bch044 GM 0.387 → +0.6%); R2 up to +2.6% (mdh198), R2′ within ±1.6%, vCBV down to −2.5% (mdh198 WM). The brainstem moves more (bch044 R2′ +3.6%, vCBV +2.5%). Median |ΔOEF| over the 160 ROIs: 0.0047 (mdh198), 0.0027 (bch044), 0.0006 (bch046); mdh198 loses a finite OEF in 2 ROIs. Reading: misalignment mostly adds scatter that cancels in averages over large regions; the benefit should show at the voxel level and in small or inferior ROIs more than in whole-WM / GM values.

![Motion correction, three subjects](figures/motion/motion_comparison_3subj.png)

*Per subject: % change against `noMC` of OEF, R2, R2′ and vCBV (ROI fits; reference values in brackets) and of the fit-quality metrics.*

The same run also showed how much the two regional summaries (ROI fit vs voxel median) differ, far more than correction changes either: see [roi-vs-voxel-report.md](roi-vs-voxel-report.md).

## Anchor check (bch046, 2026-11-25)

Displacement = largest over brain voxels (3dAutomask of `ase_base`), in voxels, all relative to frame 0.

| anchors (dTE ≤) | frames | largest gap | max displacement | dTE bias left in the anchors (est.) |
|---|---|---|---|---|
| 0 ms | 2 | 45 frames | 0.18 | 0 |
| 4 ms | 10 | 25 | 0.21 | 0.04 |
| **8 ms (default)** | **18** | **5 (19 s)** | **0.24** | **0.09** |
| 9 ms | 20 | 5 | 0.24 | 0.10 |
| 17 ms | 36 | 4 | 0.26 | 0.18 |

Registering every frame (current pipeline) gives 0.47 voxels on the sweep and 1.44 in the z-shim block, so a threshold near half a voxel would have corrected this subject because of contrast alone. Small windows bunch the anchors in the second half of each repetition (dTE 1–4 are acquired at frames 25–40), so 8 ms is the smallest window with an anchor every 5 frames. Among the 8 ms anchors, dTE explains 2% of dP (83% over all frames). With the pipeline brain mask (afni route) the bch046 metric is 0.23 voxels (0.43 mm): **no correction**, which matches the PI's reading of `reg5_motion.png`.

**Report (first version, 2026-11-25):** the check above used an earlier `motionReport` that registered every frame; the current one is described under implementation step 4. Example: [figures/motion/motion_report_bch046.png](figures/motion/motion_report_bch046.png).

## The problem

`asePreProcess.sh` (stage 4, `motionMode = echo1`) runs `3dvolreg -Fourier -twopass` on all 98 echo-1 frames against raw frame 0 (dTE = 0). The other echoes reuse those transforms. The old cluster script (`clusterFiles/batch_preprocess`) did the same for echo 1, so both pipelines share this issue.

3dvolreg finds the rigid transform that makes each frame match the base image by least squares. That assumes each frame differs from the base only by head position. In ASE the contrast changes from frame to frame **by design**:
- the signal decays with τ;
- dropout near the sinuses and skull base grows with τ;
- the z-shim block changes the through-slice dephasing directly.

The sweep is acquired in an interleaved order (dTE = 0, 44, 35, 26, 17, 8, 43, …), so neighbouring frames differ strongly in contrast. 3dvolreg partly reads those contrast changes as head motion.

## Evidence (bch046_250816, echo 1)

**Sweep frames.** After removing slow drift (a quadratic in time), dTE explains this much of each motion parameter's frame-to-frame variation:

| parameter | variance explained by dTE | change from dTE 0 to 44 ms |
|---|---|---|
| dP | 83% | +0.62 mm |
| yaw | 68% | −0.17° |
| dS | 61% | −0.27 mm |
| pitch | 32% | +0.16° |
| roll | 9% | +0.03° |
| dL | 5% | −0.02 mm |

A real head does not move in step with the dTE schedule. The affected directions (anterior–posterior, superior–inferior, pitch) match dropout spreading in the inferior frontal and temporal regions.

**Z-shim block (frames 90–97).** These frames differ only in the applied z-moment, yet the parameters span a 2.5° pitch range and a 1.2 mm dS range. Across the whole 90-frame sweep the ranges are 0.37° and 0.51 mm.

**Cross-echo check.** Before 2026-11-16 echo 2 was registered separately, across TE, against the echo-1 base. That gave a constant offset of about 0.45 mm dS, 0.45° pitch and 0.4 mm dP (and +5% vCBV). This was fixed by `motionMode = echo1`, see [decisions.md](decisions.md). The same mechanism drives the within-echo bias above.

Plot: `docs/figures/preproc_registration/reg5_motion.png` (made by `Scripts/comparePreprocRegistration.m`).

## Reading reg5_motion.png (old vs new preprocessing, bch046)

**Top six panels: motion parameters per frame.** The x-axis is the acquired frame (0–97, scan order); the grey band is the z-shim block (frames 90–97). Each panel is one of 3dvolreg's six rigid-body parameters (dS, dL, dP = shifts toward superior, left, posterior), relative to raw frame 0.

| marker | what it is |
|---|---|
| blue line | new pipeline: one 3dvolreg run over all of echo 1; the same transforms are applied to echo 2 |
| orange circles / squares | old pipeline, echo 1: 3dvolreg run separately on its two dTE-sorted halves (split 1 / split 2) |
| grey circles / squares | old pipeline, echo 2: its own 3dvolreg, registered to the echo-1 base |

1. **Orange on blue: old and new echo-1 motion are identical** (RMS difference ≤ 0.002 ° or mm). 3dvolreg registers each frame to the base on its own, so the old repetition split (or any frame order) does not change a frame's transform.
2. **Grey off blue: the old echo-2 registration was wrong.** Echo 2 comes from the same excitation 32 ms later, so its true motion equals echo 1's. The old echo-2 estimates sit at a near-constant offset (dS ≈ −0.5 mm, pitch ≈ +0.4°, dP ≈ +0.4 mm, roll ≈ +0.1°): an error from matching a TE 93 ms image (more decay and dropout) to a TE 61 ms base. The new pipeline applies the echo-1 transforms to echo 2 instead (decision 2026-11-16, worth +5% vCBV).
3. **The blue 5-frame sawtooth is contrast, not motion.** It follows the interleaved dTE order (table above). Both pipelines share it.
4. **The z-shim block has the largest apparent motion**: up to 1.9° pitch and −1.4 mm dS (blue), and 2.7° and −2.4 mm (grey). Same mechanism: the z-moments change the inferior dropout.
5. **The slow trends are probably the real motion, and they are small**: roll rises to about 0.2° by frame 25 and drifts back, dL steps up about 0.1 mm near frame 17, yaw drifts slowly. For this subject the real motion (under about 0.2° and 0.2 mm) is smaller than the contrast-driven sawtooth, so here motion correction mostly adds contrast-driven shifts. Check whether that holds for subjects who move more before choosing an option below.

**Bottom panel: old vs new motion-corrected images.** For each frame: RMS(old − new) / RMS(new) inside the brain, in %. It is a whole-image summary dominated by edges and high-contrast areas, not a per-voxel signal change.
- **Echo 1: about 0.01%.** The images are effectively identical.
- **Echo 2: a steady ~4.5% across the sweep.** This mixes the transform offset in point 2 with an interpolation difference (old: 3dvolreg Fourier; new: 3dAllineate wsinc5). The offset probably dominates (half a millimetre at edges with 1.7 mm voxels costs several percent), but this figure does not separate the two. Re-applying the old echo-2 transforms with wsinc5 would.
- **A spike to 33% in the z-shim block (frames 90–93)**: the two pipelines' transforms disagree most there (the old echo-2 registration's large spurious moves against the echo-1 ones). Neither is right; it shows these frames are the most sensitive to motion handling. They are used only to estimate Gz, never in the decay fits.

**Conclusion for old vs new:** echo-1 motion correction is unchanged, and the new pipeline removes a ~0.5 mm / 0.4° cross-echo misalignment in echo 2. The dTE-locked sawtooth and the z-shim spikes are present in both pipelines and are the subject of this plan.

## Why it matters even though it is sub-voxel

The errors are small: 0.6 mm against 1.72 × 1.72 × 4.8 mm voxels. But they are **correlated with τ, the variable the fit regresses on**. A random registration error would only add noise. A τ-correlated shift adds bias wherever the image changes steeply in space (CSF borders, cortex, the inferior frontal lobe): the shift creates a fake τ-dependence that the fit takes up as R2′ or short-regime curvature.

**Effect on z-shim.** The z-shim frames get spurious transforms before Gz is fitted from them (see the z-shim discussion and `fitZshimGradient.m`).

## Options

| # | approach | idea | effort |
|---|---|---|---|
| 0 | current | 3dvolreg on all echo-1 frames against frame 0 | — |
| 1 | same-contrast estimates, interpolated in time | Estimate motion only between frames with matching contrast: each repetition-2 frame against the repetition-1 frame with the same dTE, and/or only short-τ frames. Interpolate transforms for the other frames from their neighbours in time (3.8 s per frame; real motion is slow). Z-shim frames take the nearest sweep frame's transform. | low (AFNI + a little scripting) |
| 2 | weighted registration | Add a weight mask that excludes the dropout regions (inferior frontal and temporal) | low; reduces the bias but does not remove it |
| 3 | register to the model | Fit the model, predict each frame at its own τ, register each frame to its prediction, refit; repeat 2–3 times | high; the most principled |
| 4 | no correction within the run | Skip motion correction; flag subjects whose real motion (from option 1) is large | none |

## How to evaluate (bch046 first, then a few subjects with more motion)

For options 0, 1, 2 and 4, compare:
1. **Whether the parameters still follow dTE.** Repeat the table above; a good method should be near 0%.
2. **Fit quality:** the RMS residuals (`RMS_L`, `RMS_S`) over the brain and near CSF borders.
3. **The maps:** R2′, vCBV and OEF, especially in the inferior frontal and temporal lobes and at CSF borders.
4. **Z-shim:** Gz maps and how well the two echoes' Gz agree (bit 7) with each option's z-shim transforms.
5. **Between repetitions:** with real motion removed, frames with the same dTE in the two repetitions should match better (the repetition-difference noise σ).

Option 3 only if options 1 and 2 leave a clear bias.
