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
   2.1. **Age is confounded with site in PASL** (the older ones are all mdh), so site cannot be ruled out.
4. **Noise:** PASL sets negative voxels to 0.00001 (4–12% of brain voxels, most in the older subjects) and
   caps at 150; region means of PASL are biased by both (upwards in noisy WM, downwards at high flow).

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
- **Open:** whether raw ASL exists for the 9 analysed subjects without CBF ([cbf-plan.md](cbf-plan.md)).
