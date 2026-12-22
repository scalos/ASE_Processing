# Regional sources: other per-subject data in the group analysis

A **regional source** is a set of per-subject volumes made outside the ASE pipeline that can be cut into the same regions as the ASE fits: for example neuro-cardiorespiratory coupling (NCRC) maps from the resting-state analysis, or, later, CBF or coupling maps made from the raw data. Each source brings its own label volumes on its own grid; nothing is resampled. Its regional values enter the group statistics in two ways:

- **as a measure** next to OEF, R2′ and vCBV (`--stats OEF,ncrc.bER_z`): the same model, painting and viewer plots; for example coupling against age;
- **as a regional covariate** (`--regionalCovariates ncrc.bER_z`): every model gets the subject's value **of the same region** as a term, for example `OEF ~ age + sex + ncrc_bER_z` per region.

Subject-level covariates (one value per subject) need none of this: add a column to the covariate table.

## Defining a source (settings: `regional.sources`)

In the study file, one entry per source:

```json
"regional": {"sources": {"ncrc": {
  "doc": "what the values are and where they come from",
  "measures": {
    "bER_z": "../o2co2_ase/analysis_group_ncrc/{subj}_bold_rest_*_RERt_delay_al.nii.gz",
    "HR_z": ["../o2co2_ase/analysis_group_ncrc/{subj}_bold_rest_*_ekg_RRmaxt_delay_al.nii.gz",
             "../o2co2_ase/analysis_group_ncrc/{subj}_bold_rest_*_spo_RRmaxt_delay_al.nii.gz"]
  },
  "labels": ["../o2co2_ase/analyzed/{subj}/session_afni_nortc/anat_fs_aparc_aseg_al_al+tlrc.HEAD",
             "../o2co2_ase/analyzed/{subj}/session_afni_nortc/anat_fs_wmparc_al_al+tlrc.HEAD"],
  "luts": "",
  "background": "../templates/MDH_brain_al.nii"
}}}
```

- **Source name:** letters and digits (no `_`). **Measure names:** letters, digits and `_`.
- **Patterns:** a path, absolute or from `allSubjDir`, with `{subj}` for the subject ID and `*` for any text (here the resting-state series number). A pattern must match exactly one file. A list is tried in order, and the first pattern that matches is used (HR: the ECG when there is one, else the pulse oximeter).
- **Labels:** the source's own label volumes, on the volumes' grid. A code may appear in several label volumes if it covers the same voxels (as in the fit). AFNI datasets (`+tlrc.HEAD`) are converted to NIfTI with `3dAFNItoNIFTI`, so AFNI must be on the PATH.
- **`luts`:** the region list, empty for `paths.segLUTs`, the fit's own LUT. With the same LUT, region names match the fit's ROI tables, so the two join by name.
- **`background`** (optional): anatomy on the volumes' grid, for viewers only (the Regional sources preset loads it underneath); a pattern like the others (one template for every subject, or `{subj}` for each subject's own anatomy), recorded absolute in the source's `manifest.json`. An AFNI dataset is converted to NIfTI in `inputs/` (FSLeyes reads no AFNI), with its record, and the copy is what the manifest names. Adding or changing it reaches subjects whose tables are up to date on the next `hemoRegionStats` run, without redoing their tables.

`hemoRegionStats --list` shows the sources and their measures.

### Missing values and normalized measures

Two optional keys of a source, and one shared setting (added 2026-12-16 for ASL; the `asl` source in the study
file uses all three):

```json
"regional": {
  "references": {"corticalGM": ["ctx-lh-*", "ctx-rh-*"]},
  "sources": {"asl": {
    "measures": {"CBF_pasl": "...", "CBF_pcasl": "..."},
    "missing": 0,
    "normalized": {"rCBF_pasl": {"measure": "CBF_pasl", "by": "corticalGM", "op": "divide", "stat": "median"}}
  }}
}
```

- **`missing`:** a value or list of values that mean "no data" in the source's volumes, such as 0 outside an
  acquisition's slab. They are in no region value (mean, median, reference) and not counted in `_nFinite`, so
  `_nFinite` against `nVox` gives a region's coverage. Without it every finite voxel counts, so a region the
  slab covers partly would be pulled towards 0.
- **`regional.references`:** named sets of regions, by region name patterns (`*` and `?`, matched against the
  source's LUT names). Defined once, usable by every source.
- **`normalized`:** measures made from another measure of the source and a reference, voxel by voxel. The
  reference value is `stat` (`median`, the default, or `mean`) of the measure's voxels pooled over every
  region of the reference (each voxel once, so large regions weigh by their size; `missing` values left out).
  `op`: `divide` (the default; relative values, unit-free), `subtract`, or `zscore` (minus the reference
  value, divided by its spread: the SD with `mean`, 1.4826 × MAD with `median`). A reference of 0 (or no
  spread, for `zscore`) is an error for that subject. A normalized measure is made only for subjects that
  have its measure.

A normalized measure is a measure like the others from there on: a volume `maps/<name>.nii.gz` (float32, on
the measure's grid, NaN where there is no data) with its record, columns `<name>`, `<name>_med`,
`<name>_nFinite` in the table, an entry in the manifest (with its rule and reference value, which the viewer
loads with the other measures), and `<source>.<name>` in group statistics. Its record holds the rule and the
reference value (center, spread, voxel and region counts). Changing a rule, a reference's patterns or
`missing` makes the tables out of date; a normalized measure dropped from the settings loses its volume on
the next run.

## Making the tables (`hemoRegionStats.sh`)

```bash
hemoRegionStats --source ncrc --dryRun            # each subject's files, nothing changed
hemoRegionStats --source ncrc                     # every subject of the data list (--subjects a,b for some)
```

It runs MATLAB once for all subjects, which takes seconds per subject. A subject is

- **done** when its labels and at least one measure are found. A missing measure is a note, and its columns are missing from that subject's table;
- **skipped** when its labels or every measure are missing (the reason is printed), or when its table is current: its record matches its inputs and the source's settings (measure names, `missing`, normalized measures), and each normalized volume is there, so redoing it would change nothing. A measure renamed in the settings (RERt to bER_z, 2026-12-15) makes every table out of date, and its old input link is removed on the redo. `--overwrite` redoes it.

Per session, in `<allSubjDir>/sub-X/ses-Y/<source>/` (since 2026-12-18; was `session_<source>/`). A source may not be named like a folder a session has or BIDS reserves (`ase`, `anat`, `perf`, `func`, …): the settings check refuses it.

| file | content |
|---|---|
| `inputs/` | links to the measure volumes (`<measure>.nii.gz`) and labels, relative so they also resolve in the mirror; AFNI labels as converted NIfTI with their records (`inputs/provenance/`) |
| `tables/<source>_ROI_Stats.csv` | one row per LUT region (row names as in the fit's ROI tables): `nVox` (the region's voxels in the labels, 0 when it is not in them), then per measure `<measure>` (mean of the finite voxel values), `<measure>_med` (median), `<measure>_nFinite` |
| `maps/<name>.nii.gz` | each normalized measure's volume, with its record in `maps/provenance/` |
| `tables/provenance/<source>_ROI_Stats.json` | its record: inputs (volumes, labels, LUTs) with MD5, settings, code version |
| `manifest.json` | the source, each measure's file and where it comes from, the labels, LUTs and table; every path absolute |

## Group statistics

```bash
hemoGroupStats --fitTag <label> --stats OEF,ncrc.bER_z --regionalCovariates ncrc.bER_z --paint
```

(or `group.stats` and `group.regionalCovariates` in the settings).

- **Names:** `ncrc.bER_z` is named `ncrc_bER_z` in the results: `ncrc_bER_z_adjMean`, `ncrc_bER_z_age_t`, and as a term `OEF_ncrc_bER_z_beta`. `ncrc.bER_z_med` uses the medians.
- **As a measure:** the subject's table gives the value, and its `nVox` is used for `minVox`. A subject without the table has no values of it, and the report lists such subjects.
- **As a regional covariate:** every model gets the term, using that region's value. It is centred per region, so `adjMean` is the region's mean at the mean coupling. A subject without a value for a region is left out of that region's models only. A measure is never its own covariate: `ncrc.bER_z` as a stat is modelled without it.
- **Formulas:** a measure computed from a source's columns, the fit's and covariates (OEF × CBF) is a derived measure: [derived-measures.md](derived-measures.md).
- **Outputs:** `group_ROI_wide.csv` has every measure of each source the run uses, modelled or not, beside the fit stats (one row per subject and region); `group_ROI_long.csv` gets a column per regional covariate (the raw values), `group_subjects.csv` a column `<source>Table` per source used, and `group_manifest.json` the settings (`regionalCovariates`) and `sourceTables`, each subject's table by absolute path.
- **Viewer:** a regional covariate is a model term like age. Choosing it in the regions panel plots the value against the coupling, with the model's line. Two presets ([fsleyes.md](fsleyes.md)): **Regional covariate** opens a painted group run on OEF against the covariate (t map where p < 0.05; the plot and regions panel start on that term); **Regional sources** opens a subject's source volumes and labels from `<source>/manifest.json` (`hemoView <subject> --preset "Regional sources" --source ncrc`; without `--source` it asks which). The NCRC maps are on the MDH template's grid (TT_N27 Talairach, 1 mm), so a subject's coupling map can be loaded beside the group run's painted maps.

## NCRC (`ncrc`, the study file)

- **What the maps are:** coupling of resting-state BOLD with a physiological trace: per voxel, the Fisher z of AFNI `3ddelay`'s correlation coefficient with the trace at that voxel's own best-fitting lag (Hilbert-transform delay). The collaborators' `3ddelay` bucket has Delay, Covariance, Correlation coefficient and Variance, with the Fisher z added as sub-brick [4] (`FisherZ`); the files we read (`*_delay_al.nii.gz` in `analysis_group_ncrc`) hold that sub-brick only (their `HISTORY_NOTE`, checked 2026-12-15 on bch046). Measures: **`bER_z`**, coupling with breath-by-breath bER = ΔO2 / ΔCO2 (the physio trace the collaborators call `RERt`, hence its file names; their `RER` is the inverse, ΔCO2 / ΔO2; checked against the traces, bch014); `HR_z`, coupling with heart rate; `deltaO2_z`, `deltaCO2_z`, with each gas alone. Every measure is a Fisher z, hence the `_z` (named 2026-12-15; before: RERt, HR, deltaO2, deltaCO2). They come from the o2co2_ase AFNI analysis, warped to the TT_N27 (Talairach) template at 1 mm (`3dNwarpApply -master TT_N27+tlrc`; grid 161 × 191 × 151), not MNI (corrected 2026-12-15).
- **Labels:** each subject's own FreeSurfer aparc+aseg and wmparc, warped to TT_N27 by the same analysis (`o2co2_ase/analyzed/<subj>/session_afni_nortc/*_al_al+tlrc`, read there directly rather than through the link folders in `ase/<subj>/`). The region is the same anatomy as the fit's region in ASE space, sampled on another grid.
- **Brainstem labels (2026-12-17):** aparc+aseg and wmparc hold the brainstem only as a whole (Brain-Stem, 16), so
  Midbrain, Pons and Medulla_Oblongata had 0 voxels (NaN). `Scripts/makeNcrcBrainstemLabels.py` (one-off) warps each
  subject's FreeSurfer brainstem labels (`fsrecon/<subj>/mri/brainstemSsLabels.v13.FSvoxelSpace.mgz`) to TT_N27 by
  the collaborators' own chain (their AFNI history: the affine to `anat_fs_al+orig`, then their 3dQwarp warp and
  affine), into `<subj>/session_ncrc/labels/brainstemSs_al_al_tlrc.nii.gz`, the third NCRC label file. The
  collaborators' `anat_fs_aparc_aseg.nii` is the recon's aparc+aseg moved by whole voxels (bch046: 20 slices); the
  script finds that shift per subject and skips any subject where it does not match exactly. Checked on bch046:
  rerunning the chain on their aparc+aseg reproduces their TLRC labels (99.9999% of voxels identical); 77% of the
  warped brainstem voxels lie in TLRC Brain-Stem, against 79% in native space (the midbrain reaches into ventral DC
  and the pons into cerebellar white matter, as in the fit's own labels).
- **Why not the shared masks:** the `mask_<code>` files in `analysis_group_ncrc` are the MDH template's labels (our painting template). They overlap a subject's own region only partly (bch046: Dice 0.67–0.87), so they are not used.
- **Coverage (2026-12-14):** maps exist for 19 subjects. bch001, mdh199, mdh206 and mdh209 have none, and HR comes from the pulse oximeter for 2 subjects.
- **The unsmoothed maps (`_delay_al`) are used.** Averaging within a region already smooths, and the `_blur5`/`_blur6` versions spread coupling across region borders.
