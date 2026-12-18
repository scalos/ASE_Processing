# Calibration sweep: plan

**Status (2026-12-07):** stages 1–3 decided: per-echo `dBCorr` and the quality mask on by default, thresholds calibrated and reviewed bit by bit (decisions.md, 2026-12-07; figure `docs/figures/quality/quality_calibration_s3w8_dB.png`). Stage 2b (regime boundaries, covering `tCrit_buffer` and StO2_max) run 2026-12-07 on the new defaults, with the tissue masks rebuilt (87 labels): U matters, L does not (item 5). Next: choose the boundaries (keep the t_crit rule or fix them); compare An Lab's `imErr < 30` with the mask voxel by voxel: **done 2026-12-08** (`Scripts/compareMaskImErr.m`, `calibration/20261207_vein_no186/imErrCompare`; meeting page 12/8): same total exclusion (brain 38.0 / 38.5%), Dice 0.79; imErr's raw cut-off follows brightness (brightest decile 76% vs 47%), imErr / S0 at the same budget tracks the mask. Open: whether to add an imErr / S0 bit. **Mask on / off at production settings** (sweep `s3b-mask-onoff`, 2026-12-08, 23 subjects; `Scripts/roiFitVsMedianFigure.m`, `docs/figures/quality/roi_fit_vs_median_mask.png`): on the same ROIs, the median |ROI fit − voxel median| falls from 1.37 to 0.62 OEF points (bias +1.15 → +0.22; r 0.67 → 0.94), vCBV 0.99 → 0.68 points, R2′ 0.39 → 0.28 s⁻¹.

**Status (2026-12-04, end of day):** branch `slurm-sweep` (pushed; not yet merged into main, no PR yet). Sweeps run on SLURM (slurm.md, Sweeps).
1. **Stage 1 decided:** correct every subject, exclude nothing (decisions.md, 2026-12-03); the defaults stay.
2. **Stages 1b and 1c decided** (`s1b-anchors`, `s1c-anchors`): **`motionAnchorMaxDTE` = 8 ms** (18 anchors, one every 5 frames; decisions.md, 2026-12-07). 17 ms was chosen on 2026-12-04 and reverted on 2026-12-07: its gains are small (repetition mismatch −1.8%, ROI |ΔOEF| 0.09 points) and it sits at the edge of the dTE coupling. The sessions are at 8 ms, so sweeps need no motion block or corrected set of their own. **Stages 2 and 3 below were run at 17 ms** (`corr-w17`) and are being rerun at 8 ms as `s3-quality-w8` and `s2-zshim-w8` (2026-12-07; same conditions, no motion block: all 23 sessions are at the stage 1 settings, 8 ms, base frame 45, nothing excluded, so the fits use the session images). Steps: (1) submit both (`aseSubmit.sh sweep --spec calibration/sweeps/s3-quality-w8.json`, then `s2-zshim-w8.json`); (2) `calibrateQuality(rootDir, 'sweep', 's3-quality-w8', 'splitFile', '<repo>/calibration/s3-split.tsv')`, and again with `vein_relK` as for `20261204_vein`; (3) collect `s2-zshim-w8` again at the new `zshimEcho_maxDiff` (`outDir` `metrics_zshim<value>`); (4) compare with the 17 ms results; the 17 ms sweeps' session files were removed 2026-12-07 (`hemoManageSessions.sh --sweep 's*' --keepRuns`), their fit runs and summary folders kept. Joined figure: `docs/figures/motion/anchor_windows_s1b-s1c.png`. Both sweeps are finished records: their reference `correct` took the window from the config (8 ms then), so planning them again now would give it 17 ms; do not resubmit them.
3. **Stage 2 run; decision open, with the user** (`s2-zshim`, 2026-12-04, 23 subjects; results and figures below, Stage 2 section). Rescored at the calibrated zshimEcho 10.3 µT/m (`sweeps/s2-zshim/metrics_zshim10.3`, no refit): 71% of the brain and 46% of the inferior third pass the z-shim checks; on those voxels every dB variant still agrees within about 0.3 (residual −2.3% brain / −3.1% inferior, R2′ −1.26 s⁻¹, vCBV −2.6 points, OEF +0.4 points against noDB), as at 20 µT/m. Recommended (not decided): per-echo `dB` with the z-shim checks on at the calibrated thresholds; the case for noDB is the same coverage without relying on the gradient model.
4. **Stage 3 run and calibrated** (`s3-quality`, 2026-12-04, 23 subjects × noDB / dB, none failed; split `calibration/s3-split.tsv`). Results so far only on the meeting page (`docs/meetings/index.html`, 12/4, Stage 3 results); outputs `sweeps/s3-quality/calibration/20261204_132619` and `20261204_vein` (with vein_relK). p99 of clean deep WM: vcbvZ 11.3 (noDB) / 12.1 (dB), zshimEcho 10.3, vein 5.7 / 4.5. Clean-WM false exclusion (validation median) 31% at the defaults → 6–7% calibrated; mdh186 (15%) is the one over 10%. Calibrated, the mask still excludes 82% of susceptibility cortex (mostly the implausible-values bit, 58%), 66% of the inferior third, a third of the brain, 27% of superior cortex. The ROI-fit vs voxel-median gap shrinks with the mask in 23/23 subjects (`docs/figures/quality/s3_roi_vs_voxel_gap.png`, `Scripts/roiVoxelGapFigure.m`; runs at the default thresholds).
4b. **Stage 3 at 8 ms calibrated** (`s3-quality-w8`, 2026-12-07, 23 subjects × noDB / dB; same split; `calibration/20261207_104352` and `20261207_vein`, SLURM job 10720082). p99 of clean deep WM: vcbvZ **9.6** (noDB) / **10.8** (dB) (17 ms: 11.3 / 12.1), zshimEcho **9.05** µT/m (10.3), vein 5.7 / 4.5 (unchanged). Clean-WM false exclusion (validation median): at the defaults 21% (17 ms: 31%), calibrated 5.6% noDB / 7.0% dB (6.1 / 7.0); over 10%: mdh186 (18.1% noDB, 17.2% dB; 17 ms 14.2 / 15.4) and, noDB only, bch019 (10.5%; 8.1). Calibrated, the mask excludes (noDB / dB) 34 / 38% of the brain, 62 / 67% of the inferior third, 80 / 83% of susceptibility cortex, 26 / 31% of superior cortex: as at 17 ms within 2 points. Lower vcbvZ at 8 ms is consistent with less ASE contrast read as motion (not tested). **mdh186 left out of validation** (2026-12-07, role `other` in `s3-split.tsv`): acquired with another protocol, TE 93.2 / 125.2 ms instead of 61.2 / 93.2 (its z-moments confirm it: echo 1's are the others' echo 1 × 76/44) and 10 z-shim frames instead of 8; its excess flags are mostly vcbvZ (10.3% against a median of 0.5%), which the noDB fit gets from the sweep, not the z-shim block. Rerun (`calibration/20261207_no186`, `20261207_vein_no186`, job 10720592): thresholds identical (mdh186 was a validation subject); validation (n = 8) false exclusion 5.1% noDB (max 10.5%, bch019) / 6.1% dB (max 9.3%, none over 10%); the mask excludes 34 / 38% of the brain, 62 / 67% of the inferior third, 80 / 83% of susceptibility cortex, 25 / 29% of superior cortex. Whether mdh186 stays in group statistics is open. Stage 2 at 8 ms collected at zshimEcho 9.05 (`s2-zshim-w8/metrics_zshim9.05`, job 10720157, 23 subjects, none missing): **the same as at 17 ms within about 0.01–0.07 in every number.** The z-shim checks keep 69% of the brain and 44% of the inferior third (17 ms at 10.3: 71% / 46%; the tighter threshold). On those voxels every dB variant agrees: long residual −2.4% brain (IQR −3.3 to −1.5) / −3.3% inferior (IQR −4.5 to −2.5), R2′ −1.23 s⁻¹ (−2.15 inferior), vCBV −2.6 points (−4.4), OEF +0.4 points (−0.6) against noDB. Over the whole inferior third per-echo `dB` still raises the residual (+30%, IQR +11 to +50%), where echo 2's Gz fails. noDB absolute values unchanged (brain OEF 0.225, vCBV 0.134, R2′ 8.25 s⁻¹). The recommendation stands (per-echo `dB` with the z-shim checks on at the calibrated thresholds; not decided).
5. **Stage 2b run** (2026-12-07, `s2b-edges-odd.json`: regime boundaries set directly with `tauRegimeEdges` = [L U] ms, L 7:2:23 × U 25:2:41, 81 conditions × 23 subjects, reference [15, 31], production defaults; figures `docs/figures/regime/`, made by `Scripts/regimeEdgesFigure.m`). **U drives the result, L hardly matters.** WM ROI fit: U ±2 ms moves OEF +0.34 / −0.46 points (about −0.2 points per ms, between-subject SD 1.74), L ±2 ms ±0.04; vCBV and R2′ rise with U, and faster past about 31 ms. The current rule's path over StO2_max 0.40–0.70 moves WM OEF +0.9 → −1.5 points (GM alike; BS smaller, with a small L effect). An Lab's fixed [15, 30] lies within about 0.2 OEF points of the reference (between U 29 and 31). ROI fit and voxel median agree. Choice of boundaries not yet made.

**Open items (end of 2026-12-04), in order:**
1. *Decisions (user):* dBCorr; whether the calibrated thresholds (and the quality mask, still off) become the defaults; whether excluding a third of the brain (27% of superior cortex) is acceptable.
2. *Docs:* write stage 3 into this plan (Stage 3 section, log), decisions.md and calibration-metrics.md. In calibration-metrics.md (coupling): at windows ≤ 8 ms the dTE slope is identified only by the two spin echoes (without them dTE is collinear with the drift terms; share 0), and the chance share is 9% at 4 ms, 3.5% at 8, 1.5% at 17: the high shares below 13 ms are not leakage. motion-correction-plan.md line 8: anchors are registered to frame 45 (middle spin echo) since 2026-12-02, not frame 0.
3. *Checks:* mdh186 (over the false-exclusion target; OEF outlier in the gap figure); the ROI-vs-voxel gap at the calibrated thresholds; echo 2's z-shim edge flags (`zshimEdge` bit 1, peak outside the sampled moments) against the sampled range: about −35 to +87 µT/m for echo 1 (τ 44 ms), −20 to +50 for echo 2 (τ 76 ms).
4. *Later:* the `corr-w17` sets of `s2-zshim` and `s3-quality` (about 180 MB per subject per sweep) can be pruned once those sweeps are rerun or set aside. (Done: stage 2b; the `slurm-sweep` PR, #23; `__pycache__` in .gitignore.)

Cluster jobs that are not sweeps (calibrateQuality, a re-collection): write the sbatch file locally and copy it over (tcsh breaks quoting), `--account=yen`, `--licenses=matlab:1`, MATLAB string lists in `-batch` as `{'a','b'}`.

This plan replaces Phases 1–4 of [calibration-plan.md](calibration-plan.md); that file is kept for its history, decisions and log.

**Metric definitions:** [calibration-metrics.md](calibration-metrics.md).

**Goal:** choose the motion, z-shim and quality defaults for the o2co2 cohort from measured effects, not from one subject. Do this by running the cohort under many settings (conditions), measuring each condition with a fixed set of metrics, and comparing.

## 1. Principles (agreed 2026-12-01)

1. **Three stages, one after another,** each starting from the previous stage's choices:
   1. **Motion:** frame use and correction (`motionThreshLow`, `motionJumpThresh`, `motionJumpAction`, …).
   2. **Z-shim and fit model:** `dBCorr` first; later perhaps `zshim_Fcut` and `tCrit_buffer`.
   3. **Quality thresholds:** the voxel quality mask.

   The baseline for each stage is the current config, revisited at the start of every stage.
2. **Each condition against the reference, on the frames both keep.** The reference is the current default, taken as optimal until a condition does better. Conditions that exclude frames would otherwise look better simply because the hardest frames are gone (lower residuals, different repetition-noise points). For each subject and condition, the decision metrics are computed on the frames that condition and the reference both keep (pairwise comparison sets, since 2026-12-03; [calibration-metrics.md](calibration-metrics.md#comparison-sets-since-2026-12-03-pairwise-by-default)):
   - the condition's and the reference's fits (coefficient maps) are scored by predicting those frames;
   - the repetition mismatch uses the same-dTE pairs both keep in both repetitions.

   Until 2026-12-03 the set was the frames *every* condition keeps, so the strictest condition narrowed every comparison (still available: `"common": "all"`). Frames both runs of a pair exclude are never scored.
3. **No between-subject spread as a target.** The cohort may differ in OEF by age and sex, so the between-subject CV is reported as context only. It is never used to choose a setting.
4. **No ground truth.** Every metric is a proxy, so each decision rests on several metrics that agree, plus a look at the maps.
5. **Built for the current cluster, portable to a job service.** Each unit of work (one condition for a list of subjects) is one command line, safe to rerun, writes its own status file, and shares no output files with other units. `aseSweep.sh` runs the units one after another today; submitting each one as a job later changes only that loop. Metric collection is a separate step that runs after all units finish.

## 2. Stages

### Stage 1: motion

**Design (2026-12-01, `calibration/sweeps/s1-motion.json`):** every subject is corrected (`motionThreshLow = 0`) and the high-motion rule is off (`motionThreshHigh = 3` voxels), which keeps repetition 2 and the z-shim block for the drift subjects ([motion-correction-plan.md](motion-correction-plan.md), cohort results). Only the handling of jumps between anchors varies:

| condition | jump handling |
|---|---|
| `correct` (reference) | jumps corrected, nothing excluded |
| grid `motionJumpThresh` 0.3, 0.5, 0.75, 1.0 | displacement between consecutive anchors above the threshold: the frames between the two anchors excluded |
| `anlab` | An's lab rule: a parameter change > 2 mm or > 0.04 rad between anchors, frames excluded |

Whether to correct at all (`motionThreshLow`) and the high-motion rule are left out of this stage: with the anchor method every correction applies the same contrast-free transforms, so the open question is what to do with frames during a jump. For subjects whose jumps stay under 2 mm / 0.04 rad, `anlab` reduces to `correct`; the cohort CSV's `maxJumpTrans_mm` / `maxJumpRot_rad` columns show how many subjects it affects.

**Base frame (2026-12-02).** The first stage 1 round was measured from frame 0. Following the motion presentation, the base is now the middle spin echo (`baseSpinEcho = middle`, frame 45 of 98; [motion-correction-plan.md](motion-correction-plan.md)), so stage 1 is rerun after the cohort is preprocessed again from registration onward. The new round needs a new sweep name: with the old name the runner would count every subject as done, and the old image sets were built from frame-0 anchors (remove them with `hemoManageSessions.sh --sweep s1-motion`).

**Cheap by design.** The decision only chooses between two image sets per subject:
- the raw frames;
- the frames corrected with the interpolated anchor transforms. Those transforms do not depend on any threshold.

So the sweep builds both image sets once per subject. Then, per condition and subject, it writes only a decision and a frame-use file (`aseMotionDecide`, seconds). Conditions that give a subject the same image set and the same frame use are fitted once and shared.

| decision metrics | context |
|---|---|
| fit residual on the common frame set: brain, CSF border, inferior third | frames excluded, repetitions dropped, Gz available, points left per regime |
| repetition mismatch at the same dTE, on the common frames (alignment, independent of the fit) | per-ROI change in OEF / R2′ / vCBV against the baseline |
| agreement between the two echoes' Gz | data lost per site (bch vs mdh) |

### Stage 1b: anchor window (2026-12-03)

Stage 1 settled what to do with the motion estimates (correct every subject, exclude nothing). The estimates themselves come from the anchor frames, the sweep frames with dTE ≤ `motionAnchorMaxDTE` (8 ms: 18 anchors, one every 5 frames), a window chosen on bch046 alone (motion-correction-plan.md, anchor check). A larger window samples motion more densely but reads more ASE contrast as motion; a smaller one reads less contrast but leaves long gaps (25 frames at 4 ms). `calibration/sweeps/s1b-anchors.json`: reference `correct` (8 ms), and 0, 4, 13 and 17 ms, all correcting every subject and excluding nothing, so every condition is scored on all frames. Main metric: the repetition mismatch (alignment without the fit), since the images differ between windows; the residuals support it.

| window (ms) | anchors | largest gap (frames) |
|---|---|---|
| 0 | 2 (the spin echoes, frames 0 and 45) | 45; after frame 45 (the base, the last anchor) its transform is held, so repetition 2 and the z-shim block are not corrected: a straight-line drift across repetition 1 only, a lower bound between `noMC` and the other windows |
| 4 | 10 | 25 |
| **8 (default)** | **18** | **5** |
| 13 | 28 | 5 |
| 17 | 36 | 4 |

A window other than the session's registers its anchors again (per subject, in the image-sets stage; seconds) and builds its own corrected set (`corr-w<W>`, about 2.5 min per subject on the cluster). Check on a bch046 copy: 10 and 28 anchors registered; frames that are anchors in both windows identical to the 8 ms set, the others different; one subject: 4 ms repetition mismatch +4.3%, residual +1.7%; 13 ms −0.5%, −0.3%.

**Stage 1b results (2026-12-03, `s1b-anchors`, 23 subjects; pairwise against 8 ms):** fewer anchors align worse, more align slightly better. Repetition mismatch (echo 1, brain): 0 ms +9.7%, 4 ms +2.6%, 13 ms −1.1% (IQR −2.1 to −0.4), 17 ms −1.8%; long-regime residual +5.8%, +1.6%, −0.7%, −0.8%; short-regime residual +11.4%, +2.9%, −2.6%, −3.9%. ROI OEF changes small (median |ΔOEF| 0.0004–0.0011). The repetition mismatch cannot see contrast read as motion (both repetitions share the dTE schedule), so the anchors' dTE coupling was measured directly (`metricAnchorCoupling`, `anchor_windows.png`): it does not grow from 8 to 17 ms (spread about 0.1 mm / 0.1°, 0.07–0.09 voxels combined). The trend still improves at 17 ms, so the turning point lies beyond: **stage 1c** (`s1c-anchors.json`): 8 ms (reference) against 13, 17, 22, 26, 30, 35 and 44 ms (every sweep frame; 90 anchors).

**Stage 1c results (2026-12-04, `s1c-anchors`, 23 subjects; joined with 1b in `docs/figures/motion/anchor_windows_s1b-s1c.png`; the 13 and 17 ms runs of both sweeps agree exactly):** alignment keeps improving with the window (repetition mismatch, echo 1, brain: 22 ms −2.7%, 26 −3.0%, 30 −3.7%, 35 −3.7%, 44 −4.8%), but the anchors' dTE coupling grows beyond 17 ms: the share of dS / dP variation that dTE explains is lowest at 13–17 ms (about 12% / 5%) and 27–66% / 17–45% from 22 ms; combined spread 0.073 voxels (8 ms), 0.076 (13), 0.092 (17), 0.11 (22), 0.13 (26), 0.16 (30), 0.18 (35), 0.26 (44). The short-regime residual reaches −3.9% at 17 ms and stays there (every short-regime frame is then an anchor); the long-regime residual levels off near 22 ms (−1.6%) with more subjects worse beyond. ROI |ΔOEF| median 0.04 (13 ms), 0.09 (17), 0.18 (30), 0.46 (44) percentage points. **Decision: 17 ms**, the widest window before the coupling grows (decisions.md, 2026-12-04). 17 ms anchors: frames 5k and 5k+4 (0, 4, 5, 9, …, 85, 89), alternately 1 frame (3.8 s) and 4 frames (15.2 s) apart; the z-shim block holds frame 89's transform.

### Stage 2: z-shim and fit model

**Conditions (2026-12-03, `s2-zshim.json`):** reference `noDB` (the current default); `dB` (current z-shim defaults), `dB-joint` (one Gz from both echoes), `dB-drop` (frames with F < 0.5 left out instead of F² weights), `dB-fcut03` (`zshim_Fcut` 0.3); `echo1` as a reference only. Quality mask off. Motion: stage 1 settings with the 17 ms window from stages 1b/1c, in the spec's baseline (the sessions are still at 8 ms; the sweep builds `corr-w17` per subject, shared by every condition). `tCrit_buffer` moved to its own sensitivity sweep (stage 2b). New context metric `zshimInfo*` (precision kept, calibration-metrics.md); residuals of variants that leave out different voxel-frames are read next to it, not alone.

**Single echo vs both echoes (for comparison with An's lab).** Two conditions show what the second echo contributes:
- the pipeline fitted with echo 1 only (`aseFit.sh --nEchos 1`). The long regime then has only echo 1's τ ≥ 31 ms, and R2 is unavailable. Whether the current code runs cleanly this way is to be checked on one subject first;
- An & Lin's 2003 design (`Scripts/anLin2003DesignFit.m`: echo 1, identical τ averaged, a linear fit over 20–40 ms). It is a separate script, not a pipeline setting, so it runs once per subject. Its xvent file name is still the afni route's `anat_fs_xvent_mask_al_ase` and needs updating for `anatSource = fsrecon`.

Both are compared to the two-echo baseline on ROI values and coverage. They are references, not candidates for the default.

**Stage 2 results (2026-12-04, `s2-zshim`, 23 subjects, all conditions complete; under discussion, nothing decided).** Figures: `docs/figures/zshim/` (`Scripts/zshimStage2Figures.m`). Paired medians against `noDB` [IQR].

1. **Every subject was fitted at 17 ms**, corrected, nothing excluded (the units' decisions).
2. **All voxels:** long residual brain `dB` −2.5%, `dB-joint` −2.9%, `dB-drop` −17%, `dB-fcut03` −14%; **inferior third `dB` +30% [+10, +47], worse in 22 of 23 subjects**, `dB-joint` +0.5%, `dB-drop` −32%, `dB-fcut03` −24%. The short-regime residual falls 7% for `dB-drop` / `dB-fcut03` and not at all for `dB`: their gains come from the voxel-frames they leave out of the scoring, not from better fits (calibration-metrics.md, caution under `zshimInfo`).
3. **Why per-echo `dB` is worse in the inferior third** (maps of bch001, mdh186, bch046: `s2_inferior_maps.png`, `s2_residual_vs_gzdiff.png`): echo 2's own Gz is unreliable there. Inferior third: the Gz fit hits the grid edge in 33–40% of voxels for echo 2 against 3–14% for echo 1, and sits at the ±150 µT/m search limit in 6–32% (mdh186: a whole frontal block at −150). Echo 1's Gz is smooth. Per-echo `dB` corrects echo 2's frames with those values, and the voxel residual grows with the disagreement of the two estimates: no change below about 40 µT/m, about 2× (log₂ ≈ 1) above 70. The joint Gz follows echo 1 (median difference 1.5–2 µT/m, 5–11 from echo 2) and stays near neutral. Both echoes see the same gradient; 32 ms later, echo 2's signal in strong gradients is dephased beyond what the z-shim model fits. The scoring was checked: per-echo runs write no joint map, so they are scored with the Gz they were fitted with (`zshimLogF`, `ASE_fitting.m`).
4. **ROI coverage** (`s2_roi_regions.png`). `roiFinite_OEF` counts OEF = 1 (the bound) as finite; counting only valid ROIs (0 < OEF < 1), per subject of 166: `noDB` 154, **`dB` 161** (higher in all 23), `dB-fcut03` 161, `dB-joint` 151, `dB-drop` 143, `echo1` 159. In susceptibility cortex (inferior temporal, medial / lateral orbitofrontal, entorhinal, temporal pole, fusiform, parahippocampal; 14 ROIs per subject): valid `noDB` 48%, `dB` 92%, `dB-fcut03` 92%, `dB-joint` 51%, `echo1` 75%; OEF of the valid ROIs `noDB` 0.41 [0.28–0.65], `dB` 0.24 [0.19–0.31], `dB-joint` 0.40 [0.26–0.58], against 0.27 [0.25–0.30] in superior cortex (every condition about the same there). Every ROI lost under `dB-joint` has vCBV = 0 (OEF undefined): 193 subject-ROI cases, mostly inferior temporal (17 and 16 of 23 subjects), medial orbitofrontal (15), entorhinal, temporal pole. Per-echo `dB`'s ROI values there look physiological, but its voxel-level correction in the same regions is unreliable (point 3), so they may partly be wrong voxels averaging out.
5. **On voxels the quality mask's z-shim checks keep** (region `inferiorZshimOK` / `zshimOK`, collected again 2026-12-04 without refitting; calibration-metrics.md): **the four dBCorr variants agree.** Long residual brain −2.3% to −2.4%, inferior −2.9% to −3.2% (IQR below 0 for all), precision kept 0.945 (inferior); `dB` and `dB-fcut03` identical. Parameter changes there: R2′ −1.3 1/s (brain; −2.5 inferior), vCBV −2.7 percentage points (−5.0 inferior), OEF +0.4 points (−0.6 inferior). **The checks keep 75% of the brain [73–78%], 52% of the inferior third [47–56%]**, 77% of cortex, 90% of WM, 93% of brainstem. Bit 7's threshold (`zshimEcho_maxDiff` = 20 µT/m) is still a placeholder.
6. **`echo1`** (reference only): OEF +4.5 points, vCBV −3.8 points, R2′ −1.3 1/s (z-shim-checked voxels); residual not comparable (fewer frames, no R2 term).

**Reading so far.** Turning `dBCorr` on improves the fit wherever the gradient estimate is trustworthy, in every subject, and lowers R2′ and vCBV as removing a macroscopic gradient should. Which variant is irrelevant there. The variants differ only in voxels where echo 2's gradient estimate fails, which the quality mask would remove, and there is about half of the inferior third. Open: (a) whether stage 3 keeps the z-shim bits (and at which `zshimEcho_maxDiff`), since that decides how much of the inferior brain is lost; (b) whether a correction for the flagged voxels is worth building, e.g. echo 1's Gz used for both echoes (not an option today), or leaving out echo 2's frames where its estimate fails.

| decision metrics | context |
|---|---|
| fit residual on the common frame set, inferior third and susceptibility regions | ROI value shifts in the frontal and temporal regions |
| ROIs with a finite OEF (coverage) | noise amplification (effective F² weight) |
| | between-subject CV of ROI OEF |

### Sensitivity sweeps and stage 2b (`tCrit_buffer`), 2026-12-03

Some settings are not chosen by a contest against the reference but characterised: how much do the fitted values move when the setting moves? (`tCrit_buffer` now; later `StO2_max` and other fit parameters.) A residual cannot choose them fairly (a boundary that leaves the transition frames out always looks better), so a sensitivity sweep reads only the fitted values:

- **Spec:** `"analysis": "sensitivity"` and `"axes"` (a fit setting, or one element of an array setting, `tCrit_buffer[1]`); every combination becomes a condition; the reference defaults to the configured value. Fits write only the ROI table (`fitOutputs ["tables"]`, about 70 KB per run), with the ROI fit and the voxel median (`roiVoxelMedians`).
- **Collection** (`aseSweepSensitivity.m`, by `aseSweep.sh --collect` and the SLURM final job): per region (WM, GM, BS, the cortical lobes) and parameter, the change against the reference (median and IQR across subjects, in units and %), in units of the cohort's between-subject SD, the local slope at the reference per unit of each axis, ROI coverage; figures: lines for one axis, heatmaps and slices for two (outputs.md).
- **Stage 2b** (`s2b-edges-odd.json`, redesigned 2026-12-07): the regime boundaries set directly (`tauRegimeEdges`), L 7:2:23 × U 25:2:41 ms, 81 conditions, on the stage 2–3 defaults. (Was `s2b-tcrit.json`: both ends of `tCrit_buffer` over 3:1:12 ms; it could not move the window past t_crit.) Cost: about 0.15 GB on guasha; about 10 s per fit on a laptop with tables only, so roughly 5–10 min per condition on the cluster, about 30–45 min with ~35 tasks at once.
- **Demo (local, 4 subjects: bch044, mdh198, mdh202, bch046; coarse grid 3/6/9/12 on both ends):** the long end matters, the short end hardly (it changes only vCBV and OEF, and mostly in the ROI fits): moving the long end from 12 to 3 ms raises OEF by about 6–9% and lowers vCBV by 6–10% (all regions), about 0.4–0.8% per ms at [3, 12]. `StO2_max` (0.5–0.75, 1D demo): OEF −10 to −12% at 0.75, vCBV +20%; at 0.8 no fit at all (t_crit 36 ms: the long regime starts beyond echo 1's τ, so R2 and R2′ cannot be separated).

### Stage 3: quality thresholds

The diagnostic maps come from fits with quality enabled and every diagnostic (fit output group `raw`, `normErr = false`). Thresholds are then applied to the saved maps with `computeVoxelQuality` itself, with no refitting, so dense grids are cheap. This builds on `Scripts/calibrateQuality.m` (its segmentation default, `auto`, picks the fsrecon route's `anat_fs_aparc_aseg_ase`).

**Design as run (`s3-quality.json`, 2026-12-04):**
- **Two diagnostic fits per subject: `noDB` and `dB`** (per-echo Gz, the current z-shim defaults). Stage 2 is on hold, and calibration-plan.md decision 3 (2026-11-18) already asked for both. The z-shim statistics (`zshimEcho`, `zshimFrac`, edge) come from the Gz estimates and are the same in both runs; the fit-based ones (vcbvZ, kZ, vein, r2pEcho, imErr) differ. `dB-joint` is left out: on voxels passing the z-shim checks it matches `dB`, and its edge maps come from the joint fit.
- **Motion:** stage 1 with the 17 ms window in the spec's baseline (the sessions are at 8 ms; the sweep builds `corr-w17`, as stage 2 did).
- **Split** (`calibration/s3-split.tsv`, passed as `splitFile`): the 19 healthy subjects of the sweep (ctrl + mdt), strata group × site, each sorted by age and alternated, the starting role switching after each odd stratum. Calibration 10 (ctrl 6, mdt 4; bch 6, mdh 4; age mean 49, 20–80), validation 9 (ctrl 5, mdt 4; bch 6, mdh 3; age mean 45, 20–71). AD `mdh199`, ipv `mdh206` / `mdh209` and covid `bch001` are reported only.
- **p95 next to p99** (`comparePcts`, default 95): thresholds.csv has both, and flag rates are computed for a `calibratedP95` set too. A p99 can be set by a few voxels (bch046: one 23-voxel cluster of failed echo-2 fits put the zshimEcho p99 at 73 µT/m, against a p95 of 5.6).
- **Where the flags fall:** besides clean deep WM (which sets the thresholds), the tissues `inferior` (lowest third of the slices with brain, as the sweep region), `suscCortex` (inferior temporal, medial / lateral orbitofrontal, entorhinal, temporal pole, fusiform, parahippocampal) and `superiorCortex` (superior frontal, pre- / postcentral, superior parietal, paracentral, precuneus). Clean deep WM says how strict a threshold is in tissue that should be kept, not whether flagged inferior voxels are truly bad; summary.txt lists the combined and z-shim-bit flag rates per tissue. Check on bch046's example runs (one subject, older runs): the clean-WM zshimEcho p99 (5.9 µT/m) would flag 70% of susceptibility cortex.
- **Back to stage 2:** collect `s2-zshim` again with the calibrated threshold (`aseSweepCollect(..., 'zshimQuality', struct('zshimEcho_maxDiff', <value>))`, no refit) and read the residuals, values and `zshimPass` on the voxels that threshold keeps.

**What it uses:**
- **Calibration tissue:** clean deep WM. The definition is still open: see [calibration-plan.md](calibration-plan.md) on mask size.
- **Per-criterion target:** about 1% false exclusion (clean-WM p99), and below 10% combined, for every validation subject.
- **Healthy cohort** (ctrl + mdt), split into calibration and validation halves (`calibration/s3-split.tsv`), with leave-one-subject-out on top.

**An's lab filter, for comparison.** Their README recommends using only voxels whose fitting error is below 30 in ROIs. Their `Error` map is the RMS residual of the full static-dephasing (Bessel) model, in raw signal units (`computeOEF_3e_WithoutDB_mc.m`). Our `imErr` is the same kind of quantity when `normErr = false` (`computeASEError.m`): Bessel-model RMS over the used frames, unnormalized. Stage 3 adds it as a comparison threshold set: `imErr < 30`, alone and next to the calibrated mask, reported with the same metrics. Differences to keep in mind:
- their data are smoothed before fitting (Gaussian, 10 mm FWHM truncated to ±2 mm on a 1 mm grid within the brain mask: about a 5 mm box, 3 × 3 voxels in-plane and one slice), which lowers the RMS, so 30 is stricter on our unsmoothed data (bch046, the voxels of both brain masks, no fit counted as excluded: their Error median 13.9, our noDB imErr 19.5 where both have a value; 27% vs 41% of the brain at 30; our cut-off for their share about 53, and at that cut-off our exclusion per signal decile matches theirs, so their filter has the same brightness dependence);
- their fit has no z-shim correction (the code's sinc term gets dB = 0), so our noDB fit is the like-for-like one; their Error excludes motion-flagged frames, ours keeps them (stage 1 flags none). Checked against their README and code 2026-12-08 (`AnLab_Code/ASE_AnLab_UT_updatedDCM`). They also write `Error_Norm` (Error / first spin echo), not used by their README.

**Mask on / off at production settings** (`calibration/sweeps/s3b-mask-onoff.json`, 2026-12-08): two conditions, `maskOn` (the defaults) and `maskOff` (`quality.enabled = false`), everything else the production config, with `roiVoxelMedians` so each ROI has both its ROI fit and the median of its (kept) voxels. `Scripts/roiFitVsMedianFigure.m(mirrorAse)` plots ROI fit against voxel median for OEF, vCBV and R2′ in both conditions (ROIs with ≥ 20 kept voxels) and writes the points as CSV. Result in the status line above: the mask removes most of the ROI fit's upward OEF bias; the 425–500 ROIs left with < 20 kept voxels were the worst without the mask (median OEF gap 3.0 points, vCBV 11).

So it is a like-for-like rule, not identical numbers. On bch046, their own `Error` < 30 kept 88% of ROI voxels ([AnLab report](../AnLab_Comp/results/report.md)). The stage 3 diagnostic fit writes `imErr` unnormalized (`normErr = false`); the normalized version is the unnormalized one divided by the mean valid signal, so both are available.

| decision metrics | context |
|---|---|
| false exclusion in clean deep WM, per criterion and combined, per validation subject | flag rates per tissue, group and site |
| selection bias: per-ROI change against no mask | ROIs that lose most voxels (`minVoxKept`) |
| | per-subject spread of each threshold; leave-one-subject-out range; between-subject CV |

## 3. Components

| component | what it does |
|---|---|
| **sweep spec** (`calibration/sweeps/<name>.json`, in the repo) | sweep name, stage, subjects (or a cov-table selection), baseline, conditions (name + fit and/or motion overrides), grid shorthand |
| **`bin/aseSweep.sh`** | expands the spec into units; for each unit runs prep (stage 1: decision and frame use) and `aseFit.sh --tag sw-<sweep>-<cond>` with the overrides; skips units whose run exists with a matching `config_resolved.json`; writes `<sweepDir>/manifest.tsv` (unit, condition, subjects, tag, overrides, status, start, end) |
| **stage 1 prep** (MATLAB + AFNI) | per subject: the corrected image set (once), and per condition the decision and frame use via `aseMotionDecide` |
| **metric functions** (`matlab/sweeps/metrics/`, MATLAB) | one interface: `rows = metricX(run, ctx)` → table rows (subject, condition, metric, region, value). `ctx` holds the subject's masks, segmentation, common frame set and baseline run, loaded once and cached |
| **`aseSweepCollect.m`** | runs every metric over every unit into one long CSV; adds cohort-level summaries (per-site, calibration / validation split, spread); writes a summary figure following the cluster figure rules ([README](README.md#figures-drawn-on-the-cluster)) |
| **`hemoManageSessions.sh`** (renamed from `aseManageFits.sh` and extended) | listing and pruning of fit runs and sweep files in `session_ase/`, below |

### Progress and timing

The log should show at a glance how far a sweep has got and when it will finish:
- **Per subject** (from `aseFit.sh`'s output): subject k of n, elapsed time.
- **Per unit:** start, end, duration, subjects fitted / failed; then the running mean time per subject, the estimated end of the unit and of the whole sweep (remaining units × subjects × mean time).
- **Time per subject (since 2026-12-03):** measured as wall time (the unit's prep included) from every unit that has fitted a subject, running units too (their start, and the subjects fitted since), pooled over the sweep. Before any measurement: the median of earlier sweeps' manifests in the same folder, else the spec's `expectedSecPerSubject`. Each estimate says which it used. (Before: only finished units counted, so with every unit running at once on SLURM the spec's guess stayed in use almost to the end.)
- **`aseSweep.sh --status <sweep>`:** a progress table without starting anything, usable from another terminal while a sweep runs: per unit its state, subjects done, duration, start, (expected) end and measured time per subject (`~` before its first subject: the pooled rate). **Units at the same time** (a SLURM job recorded in the status, or more than one running): the sweep ends with the last running unit, and units not started yet are listed apart with their expected duration once running. **One runner:** units one after another, the remaining subject fits × the rate. A unit run as its own SLURM task does not estimate the whole sweep in its log lines.
- **Manifest:** stores each unit's measured durations; later sweeps take their first guess from them.

### Naming and cleanup

Everything a sweep writes carries its name, so pruning can never touch a preprocessing output:
- fit runs: `fits/<timestamp>_sw-<sweep>-<cond>`;
- in `session_ase/sweeps/<sweep>/` (since 2026-12-02; before, in `session_ase/`): `ase_frame_use_sw-<sweep>-<cond>.1D`, `ase_motion_decision_sw-<sweep>-<cond>.json`, and the stage 1 corrected image set `ase_eK_proc_sw-<sweep>-corr.nii.gz`;
- per sweep: `<allSubjDir>/sweeps/<sweep>/` (spec copy, manifest, status files, logs, metric tables).

`hemoManageSessions.sh` (the renamed `aseManageFits.sh`) gains:
- `--list` (the default): runs per tag and subject, with sizes;
- selection by `--tag <glob>`, `--sweep <name>` (which also covers the session-level files above), `--olderThan <date>`, and the existing keep / remove latest N;
- `--delete`, needed to remove anything; without it, a dry run shows what would go and the space freed.

Fixes on the way:
- `--rmLatestN` skips subjects with fewer runs than N instead of removing all of their runs;
- unused `singleSubjDir` / `v`.

## 4. Compute

| item | estimate |
|---|---|
| one full diagnostic fit (bch046, measured 2026-12-01 on a laptop) | 26 s including MATLAB start; peak 6.2 GB RAM; up to 4 cores; no GPU |
| on the cluster, allowing for slower CPUs | about 1 min per subject → 20–30 min per condition (23 subjects) |
| disk | 75 MB per subject and condition → about 1.7 GB per condition; 2.7 TB free on guasha_004 |
| stage 1 prep (corrected image set, once per subject) | not measured: AFNI resampling of 2 × 98 frames |

Several units can run at the same time if cores and MATLAB licences allow, because no two units write the same file. `aseFit.sh` names its failure log by the second it starts (`fitASE_failures_<timestamp>.txt`), so concurrent units need their own log prefix.

## 5. Before the first batch

1. **Preprocessing:** most likely current. The full cohort run of 2026-11-30 (motion stage) used `anatSource = fsrecon`, so anatomy, registration, brain mask and segmentations were redone with it. To confirm on the cluster: `grep -L 'anatSource=fsrecon' */session_ase/ase_base_al_mat_settings.txt` prints nothing; every session has `anat_fs_aparc_aseg_ase.nii.gz`; bch045 passes in the newest `prepASE_failures_*.txt`.
2. After step 0 (the jump rule): one preprocessing pass that only recomputes each motion decision (schema 2; seconds per subject, no registration), which also writes the new cohort CSV columns.
3. Phase 0 QC: motion and a registration check per subject.
4. The calibration / validation split and the clean-WM definition wait until stage 3 (decided 2026-12-01).

## 6. Implementation steps

0. An's-lab jump rule in the motion stage ([motion-correction-plan.md](motion-correction-plan.md), step 6). *Done 2026-12-01.* Before stage 1 on the cluster: one `asePreProcess.sh` run of the cohort (decision only, schema 2) to fill the new cohort CSV columns.
1. Sweep spec format and `aseSweep.sh` (expansion, skip logic, manifest, progress and timing, `--status`), tested on a local copy of bch046 with a two-condition fit-only sweep. *Done 2026-12-01:*
   - **Spec** (`matlab/sweeps/aseSweepPlan.m` documents it; example `calibration/sweeps/example-local.json`): name, subjects (or a data list), `expectedSecPerSubject`, extra `aseFitArgs` (`%ALLSUBJDIR%` replaced), a baseline `fit` block, named conditions and/or a grid (`{"key": "quality.vcbvZ_max", "values": [...]}`, crossed with the named conditions). Overrides merge key by key, as `aseFit.sh --fit` does. `pipeline` (motion) blocks are refused until step 2.
   - **Runner** (`bin/aseSweep.sh`): plans in MATLAB, then runs each unit as one `aseFit.sh` call with its own subject list (`--dataList`) and failure log (new `aseFit.sh --logPrefix`). A subject counts as done when a run with the unit's tag has `config_resolved.json`. Per-unit status files and locks (a lock whose owner process has ended, or that has no owner, is taken over). `--dryRun`, `--only`, `--status`. Exit 0 when every unit is done, 2 when subjects are left.
   - **Progress and timing:** `sweep.log` gets the sweep's total and end estimate at the start, a line per unit (subjects to fit, end of the unit and of the sweep), and a line per fitted subject (time per subject, updated end estimates); subjects skipped by `aseFit.sh` are logged with the reason. Estimates use the spec's expected time until a unit has finished, then the measured mean.
   - **Checks:** 6 unit tests of the planner (merging, grid and crossing, array values, `only` and `%ALLSUBJDIR%`, changed condition refused, invalid specs); 56 tests pass. On a local copy of bch046: the example sweep fitted it under both conditions (26 s and 30 s; `dBCorr` false / true in each `config_resolved.json`); a rerun skips both units; a changed condition is refused; a missing subject leaves the unit `partial` (exit 2) with the reason in the log, and a rerun fits only what is left; a lock held by a live process makes a second runner skip the unit, and is taken over once that process has ended.
   - **Not yet:** motion (`pipeline`) conditions (step 2); removing runs (step 4).
2. Stage 1 prep (corrected image set, per-condition decision and frame use) and sharing identical units. *Done 2026-12-01* (sharing identical units: not built, see below):
   - **Spec:** a `motion` block in the baseline and in conditions (config key names), grid keys `motion.<key>`; `motionApplyInterp` is refused (every set resampled again); `motionAnchorMaxDTE` was refused too until 2026-12-03 (stage 1b: now each window is registered again per subject). A motion block anywhere makes every condition of the sweep a motion condition. Named conditions with `"crossGrid": false` stand next to a grid instead of being crossed with it.
   - **Per unit, before fitting:** `matlab/sweeps/aseSweepMotionDecide.m` decides each subject from the session's anchor files (one MATLAB call per unit) and writes `ase_frame_use_<tag>.1D` and `ase_motion_decision_<tag>.json`; `aseSweep.sh` builds the sweep's corrected or raw image set once per subject (AFNI, as stage 7) and links `ase_eK_proc_<tag>.nii.gz` to it; `aseFit.sh` gets `--aseProcName` and the new `--frameUseName`. Subjects that cannot be decided are logged and left without a run.
   - **Checks** (`calibration/sweeps/example-motion-local.json`, bch046, high rule off): low 0.3 → no correction, raw set (identical to the raw series); low 0 → corrected (the corrected set is identical to stage 7's output); An's rule → corrected, nothing excluded; forced 0.1 mm / 0.001 rad → 36 frames excluded, as in step 0, and the fit notes the 36. Each run read its own linked images and frame use; the session's decision and frame use are unchanged; a rerun skips every unit. The corrected set took 33 s to build (once). 59 tests pass (planner motion conditions, standalone conditions, undecidable subjects).
   - **Duplicate conditions:** with `motionJumpAction = correct` the jump threshold changes nothing that is fitted, so the stage 1 spec uses the grid only for `exclude` and three standalone `correct` conditions. Conditions that turn out identical for a given subject (e.g. two lower thresholds both below its displacement) are still fitted separately; sharing them would save time but tie runs together, so it waits until the run time is known.
   - **Draft spec for the cohort:** `calibration/sweeps/s1-motion.json`, 16 units (12 grid + 3 correct + An's lab), about 6 h at 1 min per subject.
3. Metric functions and `aseSweepCollect.m`, starting with the stage 1 metrics; unit tests on a synthetic session. *Done 2026-12-01 (stage 1 metrics):*
   - **Collection** (`matlab/sweeps/aseSweepCollect.m`; `aseSweep.sh --collect`, also after a run): for each subject, the latest completed run of every condition; the common frame set (frames every condition uses, overall and per regime); regions: brain, CSF border (brain tissue next to non-tissue brain voxels in-plane, from the xvent mask), inferior third (slices), cerebral WM, cortex. Each metric is also paired with the reference condition of the same subject (the spec's `reference`, default the first condition). Outputs: `metrics/metrics.csv`, `summary.csv` (with per-site paired medians), `missing.csv`, `sweep_metrics.png`.
   - **Metrics** (`matlab/sweeps/metrics/`, one interface `rows = f(run, ctx)`; list and definitions in `sweepMetricInfo.m`):
     - decision: `residualLong`, `residualShort` (RMS residual of each regime on the common frame set, predicted from the run's own coefficients with the fitter's models); `repMismatch_e<k>` (RMS of ln S rep 1 − rep 2 at the same dTE, on pairs every condition keeps, / √2: alignment without the fit); `gzEchoDiff`;
     - context: frame use (`nExcluded`, `repsDropped`, `corrected`, frames per regime, common set size), `gzAvailable`, voxel medians of OEF / R2′ / vCBV / R2, ROI changes against the reference (`roiAbsDiff_*`, `roiDiff_OEF`, `roiFinite_OEF`, `roiLost_OEF`).
   - **Fit-size correction.** Common frames are in every run's own fit set, so a run fitted to fewer frames fits them more closely (in-sample residuals shrink by about √(1 − p/n)). Each regime's residual is scaled by √(n/(n − p)) with the run's own frame count. On the forced-exclusion example this moved `tight` from −7.2% to −6.3% (against −4.9% for correcting without exclusion). Part of the remaining gap may still be in-sample fitting of model misfit, so a condition that excludes frames can look slightly better on the residuals than it is; the repetition mismatch has no such bias (it is identical for conditions with the same images).
   - **Checks:** each run's residual on its own regime frames equals the fitter's RMS_L / RMS_S maps (brain medians to 5 digits, for a full and an excluding run), which validates the prediction and the frame mapping. On the bch046 motion example (reference: no correction), correcting lowers the long-regime residual by 4.9% (brain), 7.2% (CSF border), 1.1% (inferior third), the short-regime residual by 6.8%, and the repetition mismatch by 10% (CSF border 15%), in line with the hand evaluation of 2026-11-30. 5 synthetic unit tests (known noise, common set only, fit-size correction, dBCorr, repetition mismatch, frame use); 64 tests pass.
   - **Not yet:** residuals for `dBCorr` runs (z-shim-corrected data and weights; NaN for now, needed for stage 2); stage 3 runs through `calibrateQuality.m` (step 5).
4. `hemoManageSessions.sh` (rename `aseManageFits.sh`): listing, selection, dry run. *Done 2026-12-01:*
   - Without a selection it lists every fit run and sweep file per subject with sizes; with one, it lists what would go (dry run) unless `--delete` is given. Selection: `--tag <glob>`, `--untagged`, `--olderThan <date>`, `--sweep <name|glob>` (runs and session files, `--sweepFolder` for the sweep's own folder), `--keepLatestN` / `--rmLatestN` (per subject, among the filtered runs), `--allRuns`. It can only touch run folders in `fits/` and sweep files in `session_ase/`.
   - **Names are matched exactly.** `--sweep` reads the sweep's tags from its `plan.tsv` and compares whole names, because sweep and condition names can begin other names. A first version matched by prefix and, on the local test copy, removed `example-motion`'s runs together with `example`'s; caught in testing and fixed (only test runs were affected; recreated). The planner now also refuses a tag that another sweep in the same folder already has (sweep `a` / condition `b-c` and sweep `a-b` / condition `c` would both be `sw-a-b-c`), and the condition names `corr` and `raw` in motion sweeps (they would clash with the image-set names).
   - Checks on the local test copy: listing; dry runs by tag, sweep, date, keep-latest; `--sweep example` next to `example-motion` and `correct-low0` next to `correct-low0.15` select only their own items; deletion of one sweep leaves the other complete; `--delete` without a selection is refused. 65 tests pass (tag clash test added).
   - Fixes from the old script: `--rmLatestN` with fewer runs than N now selects all of them; unused variables gone; old flags `--fitDir` and `--clearAllFits` still accepted.
5. Stage 3: adapt `calibrateQuality.m` to read sweep runs (and fix its default segmentation); add the `imErr < 30` comparison set. *Done 2026-12-01:*
   - `calibrateQuality(rootDir, 'sweep', '<name>')` takes the run tags and subjects from the sweep's plan and writes to `<sweep>/calibration/<timestamp>/`. The default segmentation is now `auto`: the fsrecon route's `anat_fs_aparc_aseg_ase`, else the afni route's `_al_ase`, per subject.
   - **An's-lab set** `anlabImErr30` (`imErrMax`, default 30): a voxel is kept only if its unnormalized `imErr` is below 30 (no fit counts as excluded); reported in `flagRates.csv` with the other sets, and `imErr` in `distributions.csv`. A run fitted with `normErr = true` gets a note instead (the normalized error cannot be converted back).
   - Fixed on the way: with no calibration subjects, the per-subject threshold columns were empty and broke the summary (now NaN).
   - Check (`calibration/sweeps/example-quality-local.json`, bch046): `imErr` in clean deep WM median 6.1, p99 22.5; in the brain median 16, p95 108. The An's-lab set excludes 0.9% of clean deep WM and 33% of the brain, against 11% / 41% for the current defaults; much stricter than An's own filter on their smoothed data (it kept 88% of ROI voxels), as expected for unsmoothed data.
   - Draft cohort spec: `calibration/sweeps/s3-quality.json` (one diagnostic fit per subject; `dBCorr` from stage 2, motion settings from the sessions after stage 1).
6. Comparison references: single-echo pipeline fit; `anLin2003DesignFit.m` updated for the fsrecon file names. *Done 2026-12-01:*
   - **Single echo:** new fit option `nEchosUsed` (fit only the first k echoes of the header; `aseFit.sh` still passes every echo file). Two places assumed an R2 map and failed with one echo: the vein reference tissue in `computeVoxelQuality.m` and the ROI medians of the quality columns in `ASE_fitting.m`; both now skip a missing map. The sweep metrics take each run's echo count from its manifest, so a single-echo condition is compared on echo 1's frames only (the common set). Check (`calibration/sweeps/example-echo-local.json`, bch046): echo 1 alone gives brain OEF 0.254 vs 0.213 with both echoes, vCBV 0.110 vs 0.153, R2′ 6.5 vs 8.2; ROI OEF +0.034 (median). Its long-regime residual is lower (−28%) only because it fits those frames alone: for this comparison the residual is not a quality measure.
   - **`anLin2003DesignFit.m`:** finds the fsrecon (or afni) aseg and xvent files itself, and samples the aseg (1 mm grid) onto the ASE grid by occupancy; on bch046 it gives WM vCBV 5.3%, OEF 0.34 (raw), in line with decisions.md.
   - **Bug found on the way, in `aseSweepCollect.m`:** its WM and cortex regions read `anat_fs_aparc_aseg_ase` as if it were on the ASE grid; it is on the 1 mm grid (outputs.md), so those two regions were wrong (brain, CSF border and inferior third were not affected). Both now use `matlab/rois/asegOccupancy.m` (occupancy ≥ 0.5, via `segToAseMembership`, as `calibrateQuality.m` does).
   - Draft cohort spec: `calibration/sweeps/s2-zshim.json` (dBCorr off / on, echo 1 alone). It needs the residual metrics for dBCorr runs first.
7. Docs: settings, outputs, README. *Done 2026-12-02:* the sweep's flags and fit options in settings.md, its outputs in outputs.md, the commands in README.md.

8. Residuals for `dBCorr` runs (needed by stage 2). *Done 2026-12-02:*
   - Every condition is scored against the **raw** images. A `dBCorr` run fitted S / F, so its prediction gets ln F back (`matlab/sweeps/metrics/zshimLogF.m`: F rebuilt from the run's own `GzJoint` or `Gz_e<k>` map with the fitter's `zshimAttenuation`, F = 1 without a Gz estimate). Z-shim off and on are then compared on the same data, and the residual is unweighted (in raw log space the noise does not depend on F).
   - Voxel-frames that any `dBCorr` condition of a subject left out of its fit (F below `zshim_Fcut`, or `zshim_Fmin` without F² weights) are left out for every condition of that subject (`ctx.zshimDrop`), so the sets match.
   - Checks: 3 unit tests (model × F with known noise gives the plain run's residual; a dropped voxel-frame is left out of the plain run too; a `dBCorr` run without Gz maps is an error); 68 MATLAB tests pass. bch046 (`example-local.json`, base at frame 45, corrected): z-shim on vs off, long-regime residual brain −6.8%, WM −6.6%, cortex −7.0%, **inferior third +13.8%**; short regime unchanged (F ≈ 1 at short τ), as it should be. Whether the inferior-third increase holds across the cohort is a stage 2 question.

## Runbook (2026-12-02)

What to run, in order, and what each stage decides for the next. The sweeps themselves are settled before running (section 7). Everything runs on the cluster, one sweep at a time. Since 2026-12-03 a sweep can run on SLURM with one job per condition: `bash bin/hemoSubmit.sh ase.sweep --spec <spec>` (until 2026-12-18 `aseSubmit.sh sweep`) instead of `aseSweep.sh --spec <spec> --collect` ([slurm.md](slurm.md#sweeps)).

**0. Preprocessing with the new base.** `baseSpinEcho = middle` is the config default, so the next run rebuilds every subject's `ase_base` from the middle spin echo and redoes registration, brain mask, motion, segmentations and quality masks (stages 5–9).

```bash
bash bin/asePreProcess.sh --set motionQC=true          # every subject of datalist_ase; motion_cohort.png at the end
matlab -batch "addpath(genpath('matlab')); addpath('Scripts'); makeRegionSeg('<allSubjDir>')"   # WM / GM / BS segmentation, from the new aparc+aseg
bash bin/hemoManageSessions.sh --sweep s1-motion        # the first stage 1 round (frame-0 base): what removing it frees
bash bin/hemoManageSessions.sh --sweep s1-motion --delete
```

Check `motion_cohort.png` and a few `motion_report.png` (Phase 0 QC: motion and registration per subject).

**1. Stage 1: motion** (a new sweep name; `s1-motion.json` is the template). Decides the jump handling (`motionJumpThresh`, `motionJumpAction`, or An's rule) and, from the same runs, whether the high-motion rule stays off.

```bash
bash bin/aseSweep.sh --spec calibration/sweeps/<stage-1 spec>.json --dryRun
bash bin/aseSweep.sh --spec calibration/sweeps/<stage-1 spec>.json --collect
```

Then set the chosen motion settings in the study file (`config/study.json`) and rerun `asePreProcess.sh`: only the motion decision (part B) and, where it changed, the resampling are redone.

**1b. Stage 1b: anchor window** (`s1b-anchors.json`, above). Decides `motionAnchorMaxDTE`; if it changes, every session's motion stage is redone with it before stage 2 (registration of the anchors and the resampling; seconds and minutes per subject). **Done 2026-12-04 (with 1c): 17 ms, and the sessions were deliberately not redone; stage 2 onward set the window in their specs' baseline instead.**

**2. Stage 2: z-shim and fit model** (`s2-zshim.json`: `dBCorr` off / on, echo 1 alone as a reference). Decides `dBCorr` (and its weighting) for the fit defaults. `Scripts/anLin2003DesignFit.m` is the An & Lin 2003 comparison.

**3. Stage 3: quality thresholds** (`s3-quality.json`: diagnostic fits `noDB` and `dB` per subject, 17 ms motion window). Steps:
   1. `bash bin/hemoSubmit.sh ase.sweep --spec calibration/sweeps/s3-quality.json` (login node; the final job collects the sweep metrics as usual).
   2. `calibrateQuality('<allSubjDir>', 'sweep', 's3-quality', 'splitFile', '<repo>/calibration/s3-split.tsv')` proposes the thresholds (output in `sweeps/s3-quality/calibration/<timestamp>`; read summary.txt first). MATLAB, a few minutes per subject and run: a one-core SLURM job, or on the Mac from the mirror after pulling the runs' maps.
   3. Stage 2 again at the calibrated z-shim threshold: `aseSweepCollect('s2-zshim', 'allSubjDir', '<allSubjDir>', 'zshimQuality', struct('zshimEcho_maxDiff', <calibrated>), 'outDir', '<allSubjDir>/sweeps/s2-zshim/metrics_zshim<value>')` (no refit; a one-core job as on 2026-12-04).

Results come to the Mac with `asepull sweeps/<name>/metrics` (or `asesync sweeps/<name>`).

## 7. Open decisions

- Stage 1 grid (section 2).
- How many units to run at once on the cluster: on SLURM every unit at once by default (`slurm.maxConcurrent` 0, compiled MATLAB needs no license); `--maxConcurrent` limits it if the shared disk or the queue suffers. Revisit after the first sweep's measured times.
- Clean-WM mask definition, and a more robust rule than p99 for zshimEcho (from the 2026-11-18 test run): at stage 3.
- Calibration / validation split: at stage 3, after the Phase 0 QC.
- Whether to move to the Martinos job service (waiting on the help desk).

## 8. Log

| date | step | result |
|---|---|---|
| 2026-12-01 | plan started | three stages; common frame set; no between-subject CV target; built for the current cluster, portable to a job service |
| 2026-12-01 | additions | single echo vs both echoes (stage 2); `imErr < 30` comparison set (stage 3); An's-lab motion condition with a new parameter jump rule (stage 1); `aseManageFits.sh` → `hemoManageSessions.sh` |
| 2026-12-01 | steps 0–6 built | motion jump rule; sweep runner, motion sweeps, metrics and collection, session cleanup, stage 3 via calibrateQuality, single-echo and An & Lin references; see section 6. Paused with the open items above |
| 2026-12-01 | resource check | bch046 full diagnostic fit: 26 s, 6.2 GB peak, ≤ 4 cores, no GPU (laptop) |
| 2026-12-01 | stage 1 design | always correct, high rule off; sweep only the jump handling (`s1-motion.json`) |
| 2026-12-02 | stage 1, first round | run on the cohort (base: frame 0); collected. Base changed to the middle spin echo after the motion presentation: stage 1 is rerun with it |
| 2026-12-02 | ready to run | `dBCorr` residuals (step 8); `baseSpinEcho = middle` the default; runbook. Which sweeps to run: to be discussed |
| 2026-12-03 | pairwise comparison sets | each condition scored with the reference on the frames both keep, instead of the frames every condition keeps (the strictest condition no longer narrows the others). bch046: `noMC` now scored on all 118 long frames (was 67 with `tight` in the sweep); `tight` (36 frames excluded, no real motion) still −1.5% vs `correct`: the remaining bias of exclusion |
| 2026-12-03 | stage 1b run; stage 1c set up | 1b: 13 and 17 ms beat 8 ms on alignment (repetition mismatch −1.1% / −1.8%), 0 and 4 ms worse; dTE coupling of the anchors not growing to 17 ms. New: `metricAnchorCoupling` and `anchor_windows.png` (alignment and coupling against the window; `aseSweepAnchorWindows` joins sweeps); `s1c-anchors.json` (13–44 ms) to find the turning point |
| 2026-12-03 | stage 1b set up (`s1b-anchors.json`) | anchor-window conditions in sweeps: per-subject registration of the window's anchors and its own corrected set (image-sets stage). Caught in testing: windowed sets were first built as raw copies (the build only corrected sets named exactly `corr`); fixed, and a test now checks it |
| 2026-12-03 | stage 1 decided (`s1-motion-mid`) | correct every subject, exclude nothing: the defaults stay. noMC worse in all 23 (residual +7.9% median, repetition mismatch +11.6%); exclusion ≤ 0.7% unless a repetition is dropped (then the comparison favours fitting less data). Run: 6 units on SLURM, ~1 h per corrected unit, bottleneck the corrected image sets (2.5 min per subject, built inside the units). Details: decisions.md |
| 2026-12-03 | sweeps on SLURM | `aseSubmit.sh sweep`: planned on the login node, one task per unit, final job collects. `aseSweep.sh --sweepDir` runs planned units; units at the same time share each subject's image set under a lock. Not yet run on the cluster |
| 2026-12-04 | stages 1b/1c decided | 1b collected again on the cluster (coupling rows); 1c collected (23 subjects, none missing); joined figure `docs/figures/motion/anchor_windows_s1b-s1c.png`. `motionAnchorMaxDTE` = 17 ms (config and `asePreProcess.sh` default); sessions not preprocessed again; `s2-zshim.json` baseline carries the window (plan checked: every unit at 17 ms) |
| 2026-12-04 | stage 2 run and analysed (not decided) | 23 subjects at 17 ms. Per-echo `dB` +30% inferior residual from unreliable echo-2 Gz; `dB-joint` loses susceptibility ROIs (vCBV = 0); on voxels passing the quality mask's z-shim checks all variants agree (residual −2.3% brain, −2.9% inferior). New: regions `zshimOK` / `inferiorZshimOK` and metric `zshimPass` in the collector (collected again on the cluster, no refit), `pathMap`; figures `docs/figures/zshim/` from `Scripts/zshimStage2Figures.m` |
| 2026-12-04 | stage 2 on hold; stage 3 ready | Stage 2 waits for the calibrated z-shim thresholds (echo 2's diverging Gz marks a model failure; no variant chosen by residuals). `s3-quality.json`: noDB and dB diagnostic fits, 17 ms window. Split `calibration/s3-split.tsv` (10 calib / 9 valid, balanced by group, site, age). `calibrateQuality`: `splitFile`, p95 thresholds next to p99 (`comparePcts`, set `calibratedP95`), tissues `inferior` / `suscCortex` / `superiorCortex`, flag rates per tissue in summary.txt. `aseSweepCollect`: `zshimQuality` (thresholds for the z-shim regions). Checked on a local copy of bch046 and a stage 2 subject |
| 2026-12-07 | anchor window reverted | `motionAnchorMaxDTE` back to 8 ms (decisions.md 2026-12-07): the gains of 17 ms are small and it sits at the edge of the dTE coupling; stages 2 and 3 were run at 17 ms |
| 2026-12-07 | stages 2 and 3 again at 8 ms | specs `s3-quality-w8`, `s2-zshim-w8` (no motion block; session images); session files of the earlier sweeps removed, fit runs kept |
| 2026-12-07 | stage 3 at 8 ms calibrated | vcbvZ 9.6 / 10.8, zshimEcho 9.05, vein 5.7 / 4.5; false exclusion 5.6% / 7.0%; mdh186 18% (and bch019 10.5% noDB) over 10%; regional exclusion as at 17 ms |
| 2026-12-07 | stage 2 at 8 ms collected at zshimEcho 9.05 | as at 17 ms: on voxels passing the z-shim checks (69% brain, 44% inferior) every dB variant gives residual −2.4% / −3.3% inferior, R2′ −1.23, vCBV −2.6 points, OEF +0.4 points against noDB |
| 2026-12-07 | mdh186 out of validation | protocol deviation (TE 93.2 / 125.2 ms, 10 z-shim frames); split role `other`, honoured by calibrateQuality; thresholds unchanged, validation false exclusion 5.1% / 6.1%, bch019 (10.5%, noDB) the only one over 10% |
| 2026-12-07 | defaults set (bit-by-bit review) | `dBCorr` true; `quality.enabled` true; vcbvZ 10.75, zshimEcho 9.05, vein_relK 4.53 (dB values); other bits kept, bit 9 off; bit 5 renamed "high vCBV"; bits 7–8 as gradient-strength rules later (decisions.md, open question 9); tissue mask with every non-tissue FreeSurfer label |
| 2026-12-07 | stage 2b run (`s2b-edges-odd`) | U (long-regime start) dominates: about −0.2 OEF points per ms; L negligible; StO2_max 0.40–0.70 spans +0.9 to −1.5 OEF points in WM (SD between subjects 1.74); An Lab's [15, 30] within 0.2 points. Figures `docs/figures/regime/` |
