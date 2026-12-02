# ROI fit vs voxel median: how regional values are summarized

**Status:** discussion and hypotheses (2026-12-01); nothing tested yet. Open question 6 in [decisions.md](decisions.md). Data: three subjects of the motion check (`calibration/sweeps/pi-motion-3subj.json`; results in [motion-correction-plan.md](motion-correction-plan.md#three-subject-comparison-2026-12-01)).

**Question:** a region's OEF, R2, R2′ and vCBV can be summarized in two ways that differ by up to about 40%. Which is closer to the physiological values, and which should the group analyses report?

## 1. The two summaries

| | ROI fit | voxel median |
|---|---|---|
| what is fitted | the region's **averaged signal**, once (`ASE_fitting.m`, ROI path; `_ROI_Stats.csv`) | every voxel separately (the parameter maps) |
| voxels included | ASE voxels the region covers by ≥ 25% (`minOverlapFrac`), **weighted by coverage** | brain-mask voxels the region covers by ≥ 50%, unweighted |
| summary | the fitted values | the median over the voxels |
| bounds | applied to the fitted values | maps clipped to the physiological bounds (`physBd_*`); OEF NaN where vCBV ≤ 0 or R2′ ≤ 0 (left out) |

Regions (aparc+aseg labels; also `calibration/luts/README.md`): WM 2, 41; GM cortex 3, 42, 1000–2999 plus deep GM 10, 11, 12, 13, 17, 18, 26, 28 / 49, 50, 51, 52, 53, 54, 58, 60; BS 16. The ROI fits use the extra segmentation `anat_fs_wmgmbs_ase` (`Scripts/makeRegionSeg.m`, codes 60001–60003); the voxel medians use the same labels via `Aux_Mat_Functions/asegOccupancy.m`. Both come from the same fit runs and data (quality mask off).

## 2. Observations (mdh198, bch044, bch046; no motion correction)

Voxel median relative to the ROI fit (`Scripts/roiVsVoxelFigure.m`; table: [figures/roi_vs_voxel/parameters_3subj.csv](figures/roi_vs_voxel/parameters_3subj.csv)):

| | WM | GM | BS |
|---|---|---|---|
| OEF | −15 to −20% | **−30 to −43%** | −8 to −10% |
| R2′ | −13 to −25% | −8 to −19% | −5 to −9% |
| R2 | +2 to +4% | +5 to +13% | **+12 to +28%** |
| vCBV | −2 to −13% | +5 to +12% (all three) | −1 to −11% |

![ROI fit vs voxel median, no correction](figures/roi_vs_voxel/roi_vs_voxel_noMC.png)

*Filled circles: ROI fit; open squares: voxel median; one colour per subject; labels: voxel median relative to the ROI fit.*

- The pattern is the same in all three subjects, and it **does not depend on motion correction**: with every frame corrected the gaps move by a point or two ([figure](figures/roi_vs_voxel/roi_vs_voxel_MC.png)). It is a property of the summaries, not of motion.
- The **voxel-median OEF is nearly constant**: 0.216–0.223 in WM and GM in all three subjects. The ROI-fit OEF ranges from 0.25 to 0.39 and is higher in GM than in WM by 0.06–0.11.
- Both summaries give vCBV of 12–17% in every region.

## 3. Hypotheses (untested)

Two facts behind most of them:
- **An ROI fit is a fit to a mixture.** The log of an average of exponential decays has, at each τ, a slope equal to the signal-weighted mean of the voxels' decay rates; voxels with more signal, or slower decay, count for more.
- **A median ignores tails, a mean (and a mixture) does not.** The two summaries also include different voxels: the ROI fit takes more boundary (partial-volume) voxels.

| parameter | observation | hypothesis | confidence | test |
|---|---|---|---|---|
| R2′ | ROI fit higher | Voxel R2′ distributions are right-skewed (bounded below, negative values clipped to 0; a tail of high values from veins, iron-rich deep GM and air–tissue boundaries). The ROI slope follows the signal-weighted mean, which lies above the median. In the long regime (31–44 ms) a voxel with R2′ = 20 s⁻¹ still keeps about half its signal, so the tail still counts. | moderate | ROI fit vs voxel mean; skewness of R2′ per region |
| R2 | voxel median higher, small in WM, large in GM and BS | **CSF partial volume.** R2 comes from the difference between the echoes (TE 61 / 93 ms). Voxels with CSF (long T2) lose less signal between the echoes, so in the averaged signal they carry more weight at the later echo and pull the region's apparent R2 down. Predicts WM small, GM (sulcal CSF) and BS (cisterns, 4th ventricle) large, as observed. The 25% coverage rule adds boundary voxels. | fairly high | ROI fit with 50% coverage, or with voxels of CSF fraction > 0 removed: the R2 gap should shrink |
| vCBV | GM: voxel median higher; WM, BS: lower | Two effects in opposite directions. (1) **Mixing lowers the ROI vCBV:** vCBV is the gap between the long-regime line extrapolated to τ = 0 and the short-regime intercept; a mixture's ln S curves upward (curvature = spread of decay rates), so the extrapolated line falls short. Largest in the most heterogeneous region (GM: cortex, CSF, WM, pial vessels). (2) **Clipping lowers the voxel median where single voxels are noisy (WM):** low-signal single-voxel fits at or below 0 are clipped to 0 and stay in the median. | low to moderate (WM especially) | fraction of WM voxels clipped at 0; ROI fit vs mean of the unclipped (`_raw`) maps |
| OEF | voxel median lower, most in GM | Follows from the above: OEF = R2′ / (vCBV × constant); in GM the ROI R2′ is higher **and** the ROI vCBV lower, so the ROI OEF is much higher; in WM and BS the vCBV effects partly cancel. Also, a median of ratios is not a ratio of fits, and the voxel OEF drops voxels with vCBV ≤ 0 or R2′ ≤ 0 and caps at 1. | moderate (follows from the rows above) | as above |
| voxel OEF ≈ 0.22 everywhere | — | Either real near-uniformity of OEF (plausible physiologically), or a property of the per-voxel estimator: noise in the ratio, clipping and exclusions, or the regime split (its boundary depends on the assumed `StO2_max`). | open | voxel OEF histograms per region; how the median moves with `StO2_max` and `tCrit_buffer` |

## 4. Can we say which is closer to physiology?

**No, not from these data.** There is no ground truth, and:

1. **The model and fitting choices affect absolute values more than the summary does.** vCBV is 12–17% with either summary; literature values for venous CBV are a few percent (An & Lin 2003: about 4% GM, 3–3.5% WM with flow suppression; approximate figures, not re-checked against the papers). Both are inflated by the same upstream causes already listed in [decisions.md](decisions.md): the fitting window and regime split (open question 2; An & Lin's own 20–40 ms design gives 4–6% vCBV on this data) and the missing flow-crushing gradients. Absolute OEF and vCBV should not be read as physiological with either summary until those are settled.
2. **Each summary has its own bias:**
   - **ROI fit: model mismatch.** The static-dephasing model describes one voxel of tissue; fitting it to an averaged mixture of tissue, CSF and vessels breaks that assumption (the R2 pattern is the clearest sign). It is likely sensitive to segmentation, coverage and partial volume, hence to region size and atrophy: a concern for group comparisons with older or atrophic subjects.
   - **Voxel median: noise and non-linearity.** Each fit follows the model, but single voxels are noisy, OEF is a ratio of two noisy estimates, and clipping and exclusions trim the distribution.
3. **Plausibility cuts both ways.** The ROI-fit GM OEF (0.31–0.39) is closer to typical PET values (about 0.35–0.45; approximate), but possibly for the wrong reason (mixing), and its GM > WM gap is larger than the usual near-uniformity of OEF. The voxel median shows near-uniformity, but at a level (0.22) that looks low.

## 5. What would settle it

1. **Simulation with known truth** (most direct): synthetic regions with realistic mixtures (tissue, CSF partial volume, vessels) and measured noise levels, through both summaries; which recovers the true OEF and vCBV? `Scripts/regimeBoundarySim.m` is a starting point. This tests the estimator, which is the question here.
2. **An independent global OEF:** e.g. TRUST (sagittal-sinus venous oxygenation) or PET in any of these subjects; one whole-brain number to compare both summaries against. (Is anything like this in the o2co2 protocol?)
3. **Internal checks on one subject** (about an hour): voxel mean and signal-weighted mean next to the median; ROI fits with 50% coverage; fractions of clipped and excluded voxels per region. If the ROI fit moves a lot with coverage while the voxel median does not, the ROI fit is the more fragile summary.
4. **Robustness for group analyses:** the summary least sensitive to partial volume and processing choices (motion, quality mask) gives fairer group comparisons, even with an offset in absolute level.

## 6. Interim recommendation (2026-12-01)

Report both summaries, and limit conclusions to comparisons within one summary (between conditions or groups), not absolute physiological values. A leaning, not a conclusion: voxel-based summaries with the quality mask for group comparisons, as An's lab does (it averages voxel values filtered by the fitting error), with explicit caveats on the absolute level. To be revisited after the simulation (5.1) and the internal checks (5.3).
