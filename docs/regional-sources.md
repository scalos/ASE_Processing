# Regional sources: other per-subject data in the group analysis

A **regional source** is a set of per-subject volumes made outside the ASE pipeline that can be cut into the same regions as the ASE fits: for example neuro-cardiorespiratory coupling (NCRC) maps from the resting-state analysis, or, later, CBF or coupling maps made from the raw data. Each source brings its own label volumes on its own grid; nothing is resampled. Its regional values enter the group statistics in two ways:

- **as a measure** next to OEF, R2′ and vCBV (`--stats OEF,ncrc.RERt`): the same model, painting and viewer plots; for example coupling against age;
- **as a regional covariate** (`--regionalCovariates ncrc.RERt`): every model gets the subject's value **of the same region** as a term, for example `OEF ~ age + sex + ncrc_RERt` per region.

Subject-level covariates (one value per subject) need none of this: add a column to the covariate table.

## Defining a source (settings: `regional.sources`)

In the study file, one entry per source:

```json
"regional": {"sources": {"ncrc": {
  "doc": "what the values are and where they come from",
  "measures": {
    "RERt": "../o2co2_ase/analysis_group_ncrc/{subj}_bold_rest_*_RERt_delay_al.nii.gz",
    "HR":   ["../o2co2_ase/analysis_group_ncrc/{subj}_bold_rest_*_ekg_RRmaxt_delay_al.nii.gz",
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
- **`background`** (optional): anatomy on the volumes' grid, for viewers only (the Regional sources preset loads it underneath); a pattern like the others, recorded absolute in the source's `manifest.json`. Adding or changing it reaches subjects whose tables are up to date on the next `aseRegionStats` run, without redoing their tables.

`aseRegionStats --list` shows the sources and their measures.

## Making the tables (`aseRegionStats.sh`)

```bash
aseRegionStats --source ncrc --dryRun            # each subject's files, nothing changed
aseRegionStats --source ncrc                     # every subject of the data list (--subjects a,b for some)
```

It runs MATLAB once for all subjects, which takes seconds per subject. A subject is

- **done** when its labels and at least one measure are found. A missing measure is a note, and its columns are missing from that subject's table;
- **skipped** when its labels or every measure are missing (the reason is printed), or when its table is current: its record matches its inputs, so redoing it would change nothing. `--overwrite` redoes it.

Per subject, in `<allSubjDir>/<subj>/session_<source>/`:

| file | content |
|---|---|
| `inputs/` | links to the measure volumes (`<measure>.nii.gz`) and labels, relative so they also resolve in the mirror; AFNI labels as converted NIfTI with their records (`inputs/provenance/`) |
| `tables/<source>_ROI_Stats.csv` | one row per LUT region (row names as in the fit's ROI tables): `nVox` (the region's voxels in the labels, 0 when it is not in them), then per measure `<measure>` (mean of the finite voxel values), `<measure>_med` (median), `<measure>_nFinite` |
| `tables/provenance/<source>_ROI_Stats.json` | its record: inputs (volumes, labels, LUTs) with MD5, settings, code version |
| `manifest.json` | the source, each measure's file and where it comes from, the labels, LUTs and table; every path absolute |

## Group statistics

```bash
aseGroupStats --fitTag <label> --stats OEF,ncrc.RERt --regionalCovariates ncrc.RERt --paint
```

(or `group.stats` and `group.regionalCovariates` in the settings).

- **Names:** `ncrc.RERt` is named `ncrc_RERt` in the results: `ncrc_RERt_adjMean`, `ncrc_RERt_age_t`, and as a term `OEF_ncrc_RERt_beta`. `ncrc.RERt_med` uses the medians.
- **As a measure:** the subject's table gives the value, and its `nVox` is used for `minVox`. A subject without the table has no values of it, and the report lists such subjects.
- **As a regional covariate:** every model gets the term, using that region's value. It is centred per region, so `adjMean` is the region's mean at the mean coupling. A subject without a value for a region is left out of that region's models only. A measure is never its own covariate: `ncrc.RERt` as a stat is modelled without it.
- **Outputs:** `group_ROI_long.csv` gets a column per regional covariate (the raw values), `group_subjects.csv` a column `<source>Table` per source used, and `group_manifest.json` the settings (`regionalCovariates`) and `sourceTables`, each subject's table by absolute path.
- **Viewer:** a regional covariate is a model term like age. Choosing it in the regions panel plots the value against the coupling, with the model's line. Two presets ([fsleyes.md](fsleyes.md)): **Regional covariate** opens a painted group run on OEF against the covariate (t map where p < 0.05; the plot and regions panel start on that term); **Regional sources** opens a subject's source volumes and labels from `session_<source>/manifest.json` (`aseView <subject> --preset "Regional sources" --source ncrc`; without `--source` it asks which). The NCRC maps are on the MDH template's grid (MNI 1 mm), so a subject's coupling map can be loaded beside the group run's painted maps.

## NCRC (`ncrc`, the study file)

- **What the maps are:** coupling (Fisher z of the Hilbert-transform cross-correlation) of resting-state BOLD with breath-by-breath bER (`RERt`), heart rate (`HR`), ΔO2 and ΔCO2. They come from the o2co2_ase AFNI analysis and are in MNI space (1 mm).
- **Labels:** each subject's own FreeSurfer aparc+aseg and wmparc, warped to MNI by the same analysis (`o2co2_ase/analyzed/<subj>/session_afni_nortc/*_al_al+tlrc`, read there directly rather than through the link folders in `ase/<subj>/`). The region is the same anatomy as the fit's region in ASE space, sampled on another grid.
- **Why not the shared masks:** the `mask_<code>` files in `analysis_group_ncrc` are the MDH template's labels (our painting template). They overlap a subject's own region only partly (bch046: Dice 0.67–0.87), so they are not used.
- **Coverage (2026-12-14):** maps exist for 19 subjects. bch001, mdh199, mdh206 and mdh209 have none, and HR comes from the pulse oximeter for 2 subjects.
- **The unsmoothed maps (`_delay_al`) are used.** Averaging within a region already smooths, and the `_blur5`/`_blur6` versions spread coupling across region borders.
