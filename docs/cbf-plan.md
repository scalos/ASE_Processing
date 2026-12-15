# CBF and CBF × OEF: plan (draft, 2026-12-15)

Goal: bring the ASL CBF maps of `o2co2_ase/analyzed/<subj>/session_{pcasl,pasl}` into the analysis, so that
CBF and CBF × OEF can be modelled like OEF (per region against age and sex, beside coupling), and later be
mapped per voxel. CBF is a **per-subject** quantity (one map per scan session, independent of the ASE fit);
CBF × OEF is a **per-fit** quantity (it changes with every refit of OEF).

Decided 2026-12-15: **regions first** (CBF as a regional source, CBF × OEF per region); voxel maps second.

## What the data are

Checked 2026-12-15 in the mirror (file histories, `3dinfo`-style header reads):

- **Who has CBF:** 13 subjects, 4 pCASL (bch001, bch039, bch040, mdh199) and 9 PASL (bch044, bch045, bch046,
  bch048, mdh186, mdh200, mdh202, mdh205, mdh209). No subject has both. Of the 18 subjects of the current
  group analysis, 9 have CBF (2 pCASL, 7 PASL); bch006–bch019 and mdh196–mdh198 have no ASL session folder.
  They have no ASL series at all (checked 2026-12-15, [cbf-sequence-comparison.md](cbf-sequence-comparison.md)).
- **Versions:** `<seq>_<series>_CBF_al.nii.gz`, the CBF in the collaborators' anatomy space
  (`anat_fs_brain_al+orig`, 256³ at 1 mm; every subject), `_CBF_al_al.nii.gz` warped to TT_N27 (10 subjects),
  and blurred copies (`_blur4`, `_blur5`) for their voxelwise group tests.
- **Processing differs by sequence:**
  - **PASL**: quantified in the collaborators' AFNI script: M0 from the first control image
    (`a/(1-exp(-1800/1249))/0.730285`), a slice-dependent transit / T1 decay term
    (`600*exp(-(1800+43*slice)/1664)`), labeling efficiency 0.95, blood–brain partition 0.98, × 6,000,000 to
    ml/100 g/min; then **clipped**: values above 150 set to 150, negative values set to 0.00001.
  - **pCASL**: `parametric/native_space/perfusion.nii.gz`, an FSL `oxford_asl`-style output, aligned to the
    anatomy unchanged. In `oxford_asl`, `perfusion` is the **uncalibrated** map (`perfusion_calib` is the one in
    ml/100 g/min), so the two sequences may not share units: see the comparison below.

## Structure

### Phase 1 (this branch): CBF as a regional source

A regional source `asl` (docs/regional-sources.md), nothing new in the pipeline:

- **Measure `CBF`**: a pattern list, first match: the pCASL map, then the PASL map, both `*_CBF_al.nii.gz`
  (anatomy space, every subject).
- **Labels**: the subject's own `anat_fs_aparc_aseg_al+orig` and `anat_fs_wmparc_al+orig` from
  `session_afni_nortc` (the same anatomy space, so nothing is resampled), the same FreeSurfer regions as the
  ASE fit's.
- **Background**: the subject's `anat_fs_brain_al+orig` (viewer only).
- `aseRegionStats.sh --source asl` then writes `<subj>/session_asl/tables/asl_ROI_Stats.csv` (mean, median per
  region), and a group run can use `--stats asl.CBF` or `--regionalCovariates asl.CBF`; the wide table carries
  `asl_CBF` for every run that uses the source.

### Phase 1b: what the group analysis still needs (proposed; needs your decisions)

1. **Which sequence** each subject has, as a covariate: the region tables record the file each measure came
   from, but the group statistics read covariates only from the covariate table. Options: (a) a `asl_seq`
   column added to the covariate table by hand (it is the collaborators' file: better a copy of ours); (b) a
   generic "variant" per source measure (patterns named `{"pcasl": ..., "pasl": ...}`), recorded in the table
   and offered to the group statistics as a subject column `asl_CBF_variant`. (b) keeps it automatic.
2. **CBF × OEF per region**: a derived measure in the group statistics, the product of the subject's region
   values (for example `--derived "CBFxOEF=OEF*asl.CBF"`), modelled and written like any stat. Per region this is
   the product of the region values (ROI-fit OEF × mean CBF), not the mean of a voxelwise product; the two
   differ where CBF and OEF vary together inside a region. Named CBF × OEF, not CMRO2: CMRO2 also needs the
   arterial O2 content (Hct, SaO2), which we do not have per subject (docs/decisions.md, hematocrit note).
3. **Units:** CBF × OEF is only comparable across subjects if CBF is: it depends on the sequence comparison.

### Phase 2: voxel maps (later)

- **CBF on the ASE grid, per subject** (`<subj>/session_asl/maps/CBF_ase.nii.gz`): the CBF maps are in the
  collaborators' `anat_fs_brain_al` space, the ASE is registered to our FreeSurfer T1 (`preproc/
  ase_base_al_mat.aff12.1D`). Needed: the transform between FreeSurfer T1 and `anat_fs_brain_al` (theirs, in
  `session_afni_nortc`), composed with the inverse of ours; one resampling (no nearest-neighbour chain as in
  `_al_al`).
- **CBF × OEF per fit run** (`<run>/maps/..._CBFxOEF.nii.gz`, or a separate `derived/` group in
  `fit.fitOutputs`): the product on the ASE grid, with the quality mask; region summaries of it then come
  from the fit's own regions, and the voxel median of the product is available beside the product of the
  region values.
- Partial volume: ASL voxels are 3–4 mm, smoothed by the warps; GM CBF in WM-adjacent ASE voxels is diluted.

## Comparing pCASL and PASL

[cbf-sequence-comparison.md](cbf-sequence-comparison.md) (2026-12-15): **not comparable as they are, and the
regional plan does not survive the check.** pCASL reads about a third of PASL with a different GM/WM contrast;
normalizing by each subject's tissue mean removes the scale but not a regional distortion: young PASL subjects
do not even agree with each other (r 0.27), with the single-delay arrival artifact (distal cortex low, regions
by the large arteries high). Named WM parcels mostly carry the neighbouring cortex. Until ASL can be
reprocessed (or PASL's timing is known), use CBF only coarsely (per-subject GM, whole brain or lobes), one
sequence at a time; the per-region source (Phase 1) stays useful for that and for checks, and Phase 1b's
derived CBF × OEF per region is on hold.
