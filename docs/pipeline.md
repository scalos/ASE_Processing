# ASE pipeline: how it works

This page explains, step by step, how raw ASE DICOMs become OEF, R2′, vCBV and R2 maps and ROI tables. For every setting, see [settings.md](settings.md); for every output file, see [outputs.md](outputs.md).

## 1. Overview

```mermaid
flowchart TD
    subgraph IN["Inputs, per subject"]
        DCM["ASE echoes in the BIDS dataset<br/>(hemoConvert; run: ase_run in sessions.tsv)"]
        ANAT["anatomy stage outputs<br/>(hemoAnat, from the FreeSurfer recon)"]
    end

    subgraph PRE["asePreProcess.sh: run once per subject; existing outputs are skipped"]
        S1["1. copy the chosen run's echoes, sidecars and image comments<br/>into raw/ (de-obliqued)"]
        S2["2. (the dTE / z-moment table comes with the echoes)"]
        S3["3. combined header ase_hdr.json<br/>(TEs, dTEs, z-moments, slice thickness)"]
        S4["4. link the anatomy stage's volumes, target and tissue mask<br/>(stops if they are missing or not current)"]
        S5["5. register ase_base (raw echo-1 spin echo, by default the middle one:<br/>frame 45, repetition 2) to the anatomy (12 parameters by default); inverse matrix"]
        S6["6. brain mask → ASE grid (ase_brain_mask)"]
        S7["7. motion: 3dvolreg on the short-τ anchor frames, interpolated;<br/>decision (none / correct), frame use and motion report (MATLAB);<br/>echo 1's transforms for all echoes"]
        S8["8. segmentations → ASE space (nearest neighbour)"]
        S9["9. quality masks → ASE grid (linear = fractions)"]
        S1 --> S2 --> S3 --> S5
        S4 --> S5 --> S6 --> S7
        S5 --> S8 --> S9
    end

    subgraph FIT["aseFit.sh → runASEFromConfig.m → ASE_fitting.m"]
        F1["voxelwise fit → maps"]
        F2["quality diagnostics and mask (optional)"]
        F3["ROI fit on region-averaged signal → ROI_Stats.csv"]
        F1 --> F2 --> F3
    end

    DCM --> S1
    ANAT --> S4
    S7 --> FIT
    S3 --> FIT
    S7 --> F3
    S8 --> F2

    FIT --> OUT["fits/{timestamp}[_tag]/<br/>maps · ROI_Stats.csv · manifest.json · config_resolved.json"]
    OUT --> VIEW["hemoView.sh → FSLeyes (fsleyes_hemo)"]
    OUT --> PAINT["hemoPaintStats.sh → one subject's ROI values painted on templates"]
    OUT --> GROUP["hemoGroupStats.sh → hemoGroupROIStats.m<br/>per-ROI model across subjects<br/>(covariates from participants.tsv and sessions.tsv)"]
    GROUP --> GPAINT["hemoPaintStats.sh --table → group results painted on templates"]
    OUT --> MANAGE["hemoManageSessions.sh → list / prune fit runs and sweep files"]
```

**Anatomy.** Since 2026-11-24 the anatomy comes straight from the FreeSurfer recon: `T1`, `aseg`, `aparc+aseg`, `wmparc` and the brainstem labels, all on FreeSurfer's own grid. Since 2026-12-17 the anatomy stage (`hemoAnat`, nibabel) converts them and builds the registration target; preprocessing stage 4 links its outputs (before: `mri_convert` in stage 4). The ASE base is registered once to the unifized T1 brain, and the labels are resampled once into ASE space. The old route took BOLD-aligned copies from the o2co2 BOLD pipeline's `session_afni_nortc`; it was removed on 2026-12-17. `hemoAnat.sh` makes the same anatomy in the BIDS derivatives ([anatomy.md](anatomy.md)). Evidence and figures: [anat-route-report.md](anat-route-report.md).

**Settings** ([settings.md](settings.md)), in every script: `config/schema.json` (every key and its default) < the study file (`config/study.json`, or `--config`) < `--set key=value` and command-line flags. One loader, `lib/hemoConfig.py`, merges and checks them for bash, MATLAB and Python.
- Fit options are the `"fit"` section. Override them with `aseFit.sh --set fit.<key>=<value>` or `--fit key=value`.
- Each fit run records the merged settings (`config_full.json`) next to MATLAB's `config_resolved.json`.

## 2. The acquisition, and how frames are used

Each subject has two echo series from **the same excitations**:
- Echo 2 is read out 32 ms after echo 1 in every frame, so both echoes share the same head position (checked from the DICOM acquisition times).
- Each echo has 98 frames: 2 repetitions of a 45-point sweep, plus an 8-frame z-shim block at the end.
- In the sweep, dTE runs from 0 to 44 ms in 1 ms steps.

How the scanner acquires one run (test subject):

![ASE acquisition timing: DICOM file order, dTE order, z-shim moments, slice timing and echo timing](figures/acquisition_timing_bch046.png)

*Figure: each DICOM file is one volume (all 30 slices) at one dTE, one file per echo every TR (3.8 s). The dTE order is interleaved (0, 44, 35, 26, 17, 8, …: steps of −9 ms, wrapping), so neighbouring files differ strongly in contrast, which matters for motion correction ([motion-correction-plan.md](motion-correction-plan.md)). Slices are interleaved (even first, 127 ms apart); a file's DICOM frame time is slice 1's excitation, not the series start. Both echoes come from the same excitation, 32 ms apart. The bottom-right panel draws the pulse sequence in the style of An et al. 2003, Fig. 1: each echo is a 64-line EPI train (0.49 ms per line, 31.4 ms per train) centred on its TE, and the π pulse moves dTE/2 earlier, so the spin echo lands dTE before echo 1 (τ = dTE for echo 1, dTE + 32 ms for echo 2, as in the fit). Timing is from the header; gradient amplitudes, lobe shapes and the z-shim lobe's position are schematic. Generated by `Scripts/acquisitionTimingFigure.m` from the session's DICOM header tables.*

**τ, the dephasing time**, is the offset from the spin echo: τ = dTE for echo 1 and τ = dTE + 32 ms for echo 2.

The fit splits the frames by τ around t_crit = 1.5 · t_c:

![How the default fit uses each acquired frame](figures/frame_layout.png)

*Figure: every frame of one repetition (each τ is acquired twice), placed on the τ axis and colored by how the default fit uses it.*
- **Short regime:** echo-1 frames with τ ≤ t_crit − 3 ms.
- **Excluded:** the transition band.
- **Long regime:** τ > t_crit + 12 ms. That covers both echoes; echo 2 lies entirely in the long regime, because its τ starts at TE₂ − TE₁ = 32 ms.
- **Z-shim block:** 8 frames per echo at each echo's longest τ, with different z-moments. Used only to estimate the through-slice gradient Gz; never in the regime fits, including its zero-moment frame.
- Generated by `Scripts/makeDocFigures.m` from the test subject's header.

- **t_c** = 1 / δω, where δω = (4/3)·π·γ·Δχ₀·Hct·(1 − StO2_max)·B0. B0 is the **actual** field from the header (`B0_T` = imaging frequency / 42.5775 MHz/T, e.g. 2.892 T on the Prisma), not the nominal 3 T. With the defaults (Δχ₀ = 0.18 ppm, Hct = 0.42 × 0.85, StO2_max = 0.6) that gives t_c = 12.0 ms and t_crit = 18.0 ms.
- **The excluded band** comes from `tCrit_buffer` = [3, 12]. The short regime ends at t_crit − 3 ms (τ ≤ 15 ms) and the long regime starts at t_crit + 12 ms (τ ≥ 31 ms). The upper side is wider on purpose: when the tissue's true t_c is longer than assumed, the decay is still curving at 20 ms (see [decisions.md](decisions.md)).

## 3. The signal model and the fit

**Long regime** (τ well past t_c), fitted on both echoes:

  ln S = [ln C + vCBV] − R2 · TE − R2′ · τ        (design [1, −TE, −τ])

**Short regime** (τ < t_c), echo 1, after adding back R2·TE from the long fit:

  ln S + R2 · TE = ln C + k · τ²        (design [1, τ²]; k < 0 is expected)

**Derived values:**
- vCBV = long intercept − short intercept
- OEF = R2′ / (vCBV · (4/3)·π·γ·Δχ₀·Hct·B0)
- OEF is set to NaN where vCBV ≤ 0 or R2′ ≤ 0.

All fits are least squares in log space. They run voxel by voxel, and, for the ROI table, again on each region's averaged signal.

```mermaid
flowchart TD
    A["read ase_hdr.json + ase_e1/e2_proc<br/>build frame map (echo, source frame, τ, TE)"] --> B{"needZshim?<br/>(dBCorr, or a z-shim<br/>quality criterion)"}
    B -- yes --> C["fit Gz per voxel from the z-shim block<br/>(per echo; optional joint fit)"]
    C --> D{"dBCorr?"}
    D -- yes --> E["divide each frame by F = abs(sinc(γ·Δz·Gz·τ/2))<br/>drop frames with F below 0.1<br/>weight the rest by F² in every fit"]
    D -- no --> G
    E --> G
    B -- no --> G["split frames: short / excluded / long<br/>(t_crit, tCrit_buffer, tauUsePts; z-shim block out)"]
    G --> H["long fit → R2, R2′, intercept<br/>short fit → intercept, k"]
    H --> I["vCBV, OEF; error map"]
    I --> J{"quality features?"}
    J -- yes --> K["noise (σ, SNR), vCBV consistency (z, SE),<br/>k/SE(k), per-echo R2′, (CSF) fraction, imErr / S0<br/>→ flag map, one bit per criterion (11)"]
    J -- no --> L
    K --> L["write maps (bounded; raw optional)"]
    L --> M{"segmentations?"}
    M -- yes --> N["ROI membership (occupancy ≥ 0.25)<br/>× quality mask × z-shim voxel weight<br/>→ average signal per region → same fit<br/>→ ROI_Stats.csv"]
```

## 4. Corrections and diagnostics, all optional

| feature | switch | what it does |
|---|---|---|
| **z-shim (through-slice) correction** | `dBCorr` | Estimates the through-slice field gradient Gz per voxel from the z-shim block, using a sinc slice profile. Divides each frame by its predicted attenuation F. Frames with F < `zshim_Fcut` are dropped; the rest get weight F². ROI averages use one fixed weight per voxel (F² at its worst frame), so every frame averages the same voxel mix. |
| **repetition noise** | `quality.repNoise` | σ from the difference between the two repetitions; SNR = spin-echo signal / σ. |
| **fit extensions** | `quality.fitExtensions` | A second vCBV estimate from the short-regime curvature (vCBV_quad = −0.3·R2′²/k), analytic standard errors, the z-score of the two vCBVs' difference, k/SE(k), and separate R2′ per echo. |
| **quality mask** | `quality.enabled` | Combines the criteria below into a per-voxel flag map (one bit per criterion, stored as a 16-bit integer). Flagged voxels are excluded from ROI averages, and regions left with fewer than `minVoxKept` effective voxels get NaN. |

**Quality criteria** (bit = position in `_qualityFlags`):

| bit | name | flags a voxel when | default threshold | calibrated? |
|---|---|---|---|---|
| 0 | implausible | a raw map is NaN or outside `physBd_*` | bounds | — |
| 1 | quadSign | the short-regime curvature is significantly the wrong sign: k/SE(k) > 2 | 2 | significance level (noise rate 2.3%) |
| 2 | vcbvZ | the two vCBV estimates disagree: \|z\| > `vcbvZ_max` | 10.75 | yes (clean-WM p99, dB, 2026-12-07) |
| 3 | lowSNR | min SNR over echoes < `snr_min` | 10 | rarely active |
| 4 | (CSF) (key `csf`) | (CSF) fraction > `csf_max`: the share of the voxel that is not brain tissue (1 − xvent tissue fraction: unlabelled voxels and every non-tissue FreeSurfer label, so mostly CSF but also vessel labels, choroid plexus and exterior). Large vessels FreeSurfer does not label are bit 5's | 0.2 | — |
| 5 | vein (high vCBV) | vCBV > `vein_relK` × the median vCBV of tissue voxels. Named for large veins; in practice it catches vCBV outliers, mostly artifact-inflated vCBV in susceptibility regions | relative, k = 4.53 | yes (clean-WM p99, dB, 2026-12-07) |
| 6 | zshimEdge | the Gz fit hit the grid edge, or the profile peak is outside the sampled moments | — | — |
| 7 | zshimEcho | \|Gz_e1 − Gz_e2\| > `zshimEcho_maxDiff` | 9.05 µT/m | yes (clean-WM p99, 2026-12-07; ignores gradient strength: decisions.md, open question 9) |
| 8 | zshimFrac | more than 30% of long frames have F < 0.5 | 0.3 | kept (clean-WM p99 0.119 unstable: the statistic is nearly all-or-nothing; decisions.md, open question 9) |
| 9 | r2pEcho | per-echo R2′ F-test p < 0.01 | **off by default** | flags a model effect, not bad voxels |
| 10 | imErr/S0 (key `imErrS0`) | the full-model misfit per unit signal is high: unnormalized imErr (Bessel-model RMS over the used frames) / S0 (echo 1's spin-echo signal, repetition mean) > `imErrS0_max`. Dividing by S0 removes raw imErr's brightness dependence (meeting 12/9). Needs `repNoise` | **off by default**; 0.061 | yes (clean-WM p99, dB, 2026-12-10); off because it adds 0.5 points of brain beyond the mask |

**Calibration (2026-12-07):** stage 3 of the calibration sweep at the 8 ms anchor window, dB fit, mdh186 excluded (`docs/calibration-sweep-plan.md`; figure `docs/figures/quality/quality_calibration_s3w8_dB.png`). The bit-by-bit review of the defaults is in progress; the table is updated as each bit is settled.

## 5. Where each step lives

| step | file |
|---|---|
| preprocessing, stages 1–8 | `bin/asePreProcess.sh` (dTE comments: `lib/scanners/Siemens_ase_XA30.sh`; cohort link tree: `Scripts/linkO2co2Ase.sh`) |
| batch fitting | `bin/aseFit.sh` → `matlab/entry/runASEFromConfig.m` → `matlab/fit/ASE_fitting.m` |
| calibration sweeps | `bin/aseSweep.sh` (plan: `matlab/sweeps/aseSweepPlan.m`; specs in `calibration/sweeps/`) → `aseFit.sh` per condition |
| header parsing | `matlab/preproc/readASEHeader.m` |
| log-linear least squares | `matlab/fit/fitMultiRegressor.m` |
| z-shim | `matlab/fit/fitZshimGradient.m`, `fitZshimGradientJoint.m`, `zshimAttenuation.m` |
| noise, SEs, quality | `matlab/fit/estimateRepNoise.m`, `matlab/fit/vcbvConsistency.m`, `matlab/quality/computeVoxelQuality.m`, `qualityDefaults.m` |
| ROI membership | `matlab/rois/segToAseMembership.m`, `combineSegVols.m` |
| viewing / painting / housekeeping | `bin/hemoView.sh` (FSLeyes plugin `fsleyes_hemo/`), `hemoPaintStats.sh` (`hemoPaintROIStats.m`), `hemoManageSessions.sh` |
| group statistics | `bin/hemoGroupStats.sh` → `matlab/group/hemoGroupROIStats.m` (helpers: `matlab/group/readCovTable.m`, `applyCovFilters.m`, `findFitRun.m`, `bhFDR.m`); derived measures checked by `lib/hemoDerived.py` ([derived-measures.md](derived-measures.md)) |
| regional sources | `bin/hemoRegionStats.sh` → `lib/hemoSources.py` (find, link, records) and `matlab/rois/regionTable.m` (via `hemoMatlab regionStats`); [regional-sources.md](regional-sources.md) |
| analysis scripts | `Scripts/regimeBoundarySim.m` (regime-split bias, with noise), `Scripts/anLin2003DesignFit.m` (An & Lin 2003 design), `Scripts/compareAnatRoutes.m` (anatomy routes, [anat-route-report.md](anat-route-report.md)), `Scripts/makeDocFigures.m` (figures for these docs) |
| tests | `tests/` (run `runtests('tests')` with `addpath(genpath('matlab'))`) |
