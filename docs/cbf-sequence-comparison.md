# pCASL against PASL: how comparable are the CBF maps? (2026-12-15)

Whole-brain CBF of the 13 subjects with ASL ([cbf-plan.md](cbf-plan.md)): 4 pCASL, 9 PASL, **no subject scanned
with both**, so every comparison is between people. Each map in the collaborators' anatomy space, cut by the
subject's own aparc+aseg in that space (grids identical in all 13). Script `Scripts/cbfSequenceComparison.py`;
table `figures/cbf/cbf_sequence_wholebrain.csv`; figure below.

![Whole-brain CBF by sequence against age](figures/cbf/cbf_sequence_comparison.png)

| | PASL (n = 9) | pCASL (n = 4) |
|---|---|---|
| Cortical GM CBF (map units) | 53.4 (between-subject CV 0.21) | 18.8 (CV 0.33) |
| Cerebral WM CBF | 36.5 | 7.9 |
| **GM / WM** (unit-free) | **1.50** (SD 0.29) | **2.36** (SD 0.19) |
| Spatial CV within GM | 0.65 | 0.51 |
| Brain voxels at the 150 clip / at ≈ 0 | 1.2% / 4–12% | 0 / under 1% |
| Ages | 23–72 (bch 23–53, mdh 53–72) | 18, 20, 20 (bch) and 82 (mdh199) |
| Subjects of the current group analysis | 7 | 2 |

## Findings

1. **Different units, as the processing suggested.** PASL is quantified by the collaborators' AFNI script in
   ml/100 g/min (clipped to 0–150); pCASL is oxford_asl's `perfusion` map, normally the uncalibrated one.
   pCASL GM reads about a third of PASL. Age-matched (30 or younger: 3 pCASL, 3 PASL) the ratio is 2.7 in GM
   and 3.7 in WM. Typical healthy GM CBF is 40–60 ml/100 g/min, so PASL is in range and pCASL is not.
2. **Not only a scale factor: the GM/WM contrast differs.** pCASL 2.4–2.5 in the young, PASL 1.7–2.0 in the
   young and 1.1–1.5 in the older subjects. A single calibration factor would not make them agree; neither
   would normalizing each map by its whole-brain mean (region values would still differ by tissue).
3. **PASL's GM/WM falls steeply with age** (r = −0.85, p = 0.004, n = 9), and its GM spatial CV rises (r = 0.67,
   p = 0.05), with more voxels at zero in the older subjects. This is the pattern expected from a single
   inflow time (TI 1800 ms in the quantification) when arterial transit time lengthens with age: label not yet
   arrived in GM, residual signal in vessels and WM. The one older pCASL subject (mdh199, 82) keeps GM/WM
   2.1. bch and mdh are the same site and scanner, so this is not a site effect; within PASL, age and
   subject group overlap (the older ones are all mdh), but nothing about the acquisition differs between them.
4. **Noise:** PASL sets negative voxels to 0.00001 (4–12% of brain voxels, most in the older subjects) and
   caps at 150; region means of PASL are biased by both (upwards in noisy WM, downwards at high flow).

## What can be traced of the processing (from the cluster, 2026-12-15)

Sources: each map's AFNI `HISTORY_NOTE`, and the DICOM series lists (`o2co2_ase/raw_data/<subj>/log/
series-info.dat`). The collaborators' working folders and raw DICOMs (`/autofs/space/guasha_004/users/crbc/yoyo/
o2co2_yoyo/raw_data/`) are outside our mirror.

- **Acquisitions:** PASL is the Siemens `pasl_2d` (each session also has the scanner's inline
  `Perfusion_Weighted` series; mdh209 has two PASL runs, CBF from the second). pCASL is `mbPCASLhr_PA`, the
  HCP-style multiband pCASL, with `PCASLhr_SpinEchoFieldMap_AP` / `_PA` for distortion correction.
- **Who had ASL:** the subjects without CBF (bch006–bch019, mdh196–mdh198, mdh206) have **no ASL series** in
  their sessions: nothing left to process. bch001's series list has no names; bch045 has no series list.
- **PASL, traced from the history (bch046, run 032):** TR 3.8 s; volume 0 kept as M0; motion correction
  (`3dvolreg`); volumes 5–120 used (the first five dropped); label–control difference by surround subtraction
  (`d*(b-2a+c)` with the neighbouring volumes); M0 corrected for saturation (`a/(1-exp(-1800/1249))/0.730285`);
  CBF = ΔM · 0.98 / (2 · 0.95 · M0 · 600 · exp(-(1800 + 43·slice)/1664)) × 6,000,000, i.e. TI 1800 ms plus 43 ms
  per slice, bolus (TI1) 600 ms, blood T1 1664 ms, labeling efficiency 0.95, partition coefficient 0.98; then
  clipped to 0–150 (negatives to 0.00001); aligned to the anatomy. Single TI: no transit-time correction.
  Not traced: how `dM` was averaged (that step's history is cut).
- **pCASL:** only the last step is recorded: `parametric/native_space/perfusion.nii.gz` aligned to the anatomy
  with the topup-corrected b0 (`hifi_PCASL_b0`). The quantification itself (an FSL `oxford_asl` / BASIL-type
  run: post-labeling delays, label duration, whether an M0 calibration was applied, whether transit time was
  fitted) happened elsewhere and is not visible from here. **To ask the collaborators**, with the PASL
  constants above for comparison.

## What this means for the analysis

- **Do not pool raw CBF across the two sequences**, and do not take CBF × OEF across them, until both are in the
  same units from the same model.
- **Best fix: one quantification for both.** Ask the collaborators for pCASL's calibrated map
  (`perfusion_calib` in oxford_asl's `native_space`, if it was run with an M0) and the acquisition parameters
  (PLD, label duration, background suppression; PASL's TI, bolus duration), or reprocess both with the same
  tool (oxford_asl can model PASL too). A calibrated pCASL would fix finding 1, not 2 and 3.
- **Meanwhile:** PASL alone covers 7 of the 18 analysed subjects; its age effects on CBF (and so CBF × OEF)
  are at risk from the transit-time bias of finding 3, which grows with age. pCASL has 2 analysed subjects:
  too few for a sequence covariate.
- **Settled:** the 9 analysed subjects without CBF were never scanned with ASL (above).
