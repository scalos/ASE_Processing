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
| Subjects in the 18-subject group run | 7 | 2 |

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
   caps at 150. In the maps aligned to the anatomy the negatives are exact 0 (the final `3dAllineate`
   resampling; at most 0.1% of cortex keeps 0.00001), so downstream they read as no data. Checked 2026-12-16 on
   all 13: these zeros are small patches at every height and depth, not the slab (at most 1–3 mm missing at the
   top) and not a brain mask (values outside the brain); 1.6–11% of cortex in PASL, under 0.2% in young pCASL.
   Region values therefore leave out the lowest voxels, and PASL's are biased by the clip and the cap (upwards
   in noisy WM, downwards at high flow).

## Regional pattern: can relative CBF be pooled? (2026-12-15)

The idea: with output maps only, divide each region by the subject's own tissue mean (GM regions by mean cortical
GM CBF, WM regions by mean cerebral WM CBF). That removes the scale difference, and a relative CBF × OEF index per
region could then be modelled against age and sex across both sequences. Test: do the young subjects (30 or
younger: 3 pCASL aged 18–20, 3 PASL aged 23–27) share a regional pattern? `Scripts/cbfRegionalPattern.py --wm`;
table `figures/cbf/cbf_relative_regions.csv`.

| Correlation of region profiles (r) | Cortical GM (68) | WM, wmparc (68) |
|---|---|---|
| pCASL subject vs pCASL subject | 0.91 | 0.90 |
| PASL subject vs PASL subject | **0.27** | **0.33** |
| pCASL subject vs PASL subject | 0.15 | 0.31 |

- **pCASL is consistent across subjects; PASL is not, even in young adults.**
- **The PASL differences are systematic.** Against pCASL, PASL reads about 30% low in superior / inferior parietal,
  supramarginal and paracentral cortex (distal, late-arrival territory) and 2.6–3.8× high in entorhinal,
  parahippocampal, temporal pole and thalamus (next to the large arteries). The WM under the same regions shows
  the same pattern. This is the known artifact of single-delay ASL imaged before the label has arrived: label
  still in the large arteries, not yet in distal tissue. It grows with arrival time, so with age.
- **Not slab coverage:** PASL covers 93–100% of those regions in the young subjects (78–90% in some regions of
  the older mdh subjects, a second, smaller problem there).
- **WM parcels mostly carry the neighbouring cortex:** each wmparc region's relative CBF correlates with its
  adjacent cortex at r = 0.74–0.77 (pCASL) and 0.69–0.87 (PASL). They are not independent WM measurements.

**Conclusion (output maps only):** relative CBF cannot be pooled region by region, and PASL's regional values
are themselves distorted, increasingly with age; pCASL is consistent but has 2 subjects in the 18-subject group
run (PASL 7). A regional CBF × OEF analysis of age and sex is not supported by these maps. Usable: coarse
per-subject CBF (whole-brain or lobe GM), with the caveats above. A regional index needs reprocessed ASL, or at
least the PASL timing settings from the collaborators. Named WM regions should be left out; at most one deep-WM
value per subject.

## Subjects and ASL

24 subjects in the covariate table (2 excluded): 13 with ASL, none with both sequences; every ASL acquisition
was processed. In the 18-subject group run (20261215_152005): PASL bch044, bch045, bch046, bch048, mdh200,
mdh202, mdh205; pCASL bch039, bch040; the other 9 have no ASL. Outside it: pCASL bch001 (covid), mdh199 (AD);
PASL mdh209 (ipv), mdh186 (excluded).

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
- **What is not available (checked 2026-12-16):** the whole `o2co2_ase` mirror and `3dinfo -history` of all 13
  maps. The shared folders hold only the final aligned maps (no `dM`, native CBF, M0, slice offsets, oxford_asl
  output or logs; no ASL NIfTIs in `analyzed/<subj>/nii`); the ASL DICOM series were not in `raw_data` then, and
  the raw DICOMs are gone from the paths the series lists record (bch: the collaborators' cluster folder
  `crbc/yoyo`, which no longer exists; mdh: `/mnt/hogwarts`, not reachable). Superseded 2026-12-17: see **Raw ASL
  in `raw_data`** below. The 9 PASL histories are identical apart from run numbers; bch045 used run 120,
  mdh209 the second of two runs (34).
- **pCASL:** only the last step is recorded: `parametric/native_space/perfusion.nii.gz` aligned to the anatomy
  with the topup-corrected b0 (`hifi_PCASL_b0`). The quantification itself (an FSL `oxford_asl` / BASIL-type
  run: post-labeling delays, label duration, whether an M0 calibration was applied, whether transit time was
  fitted) happened elsewhere and is not visible from here. **To ask the collaborators**, with the PASL
  constants above for comparison.
- **Raw ASL in `raw_data` (2026-12-17):** the ASL series were copied into `o2co2_ase/raw_data/<subj>/dcm/<series>`
  on 2026-12-17 (05:17–05:19, `dcmunpack -copy-only` run from `analyzed/<subj>`; each subject's
  `log/dcmunpack.log` records the last run) for 11 of the 13 subjects: pCASL `mbPCASLhr_PA` with both
  `PCASLhr_SpinEchoFieldMap` series (bch039 030, bch040 031, mdh199 022), PASL `pasl_2d` (bch044 026, bch046 032,
  bch048 030, mdh186 030, mdh200 021, mdh202 030, mdh205 030, mdh209 030 and 034). The scanner's `MoCoSeries`,
  `Perfusion_Weighted` and `relCBF` were not copied. Still missing: bch001 (pCASL 048), bch045 (PASL 120).
  Checked in two subjects (`dcm2niix`, mean brain signal per volume):
  - **pCASL (bch039, 030):** XA30 enhanced DICOM, one file per volume; 86 volumes, 86×86×60, TR 3.58 s,
    multiband 6. Volumes 1–82: label–control pairs, label first, in five signal blocks of 6, 6, 6, 10 and 13
    pairs (the post-labeling-delay blocks); 83–84: almost no signal (no-RF / noise scans, not M0); **85–86: M0**.
    So pCASL can be calibrated from the raw data. Not in the headers: delays and label duration.
  - **PASL (bch046, 032):** Siemens `ep2d_asl`; 121 volumes, 64×64×27 (4 mm slices, 5 mm apart), TR 3.8 s,
    slices about 43 ms apart (the `43*slice` term above); **volume 1: M0**, then 60 pairs. Not in the headers:
    TI and TI1.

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
