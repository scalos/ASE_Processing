# hemostat: from ASE fitting to a multi-modality pipeline (plan, 2026-12-17)

The repo began as a tool to fit ASE data. With ASL processed from raw data (docs/cbf-plan.md), and NCRC
coupling to be derived from raw fMRI and physio later, it becomes a general pipeline for cerebral
oxygenation, flow and their coupling. This plan restructures it **before** ASL is added, so that ASL (and
later NCRC) are extensions, not exceptions. The user plans to reprocess everything anyway, which makes
changes to the data layout and settings cheapest now.

## Decisions (2026-12-17)

- **Name: hemostat**, command prefix `hemo` (`hemoSubmit.sh`, `lib/hemo*.py`). The ASE modality keeps `ase`
  for what is ASE-specific (`ase.fit`, `aseFit`). The GitHub repo (`scalos/ASE_Processing`) is renamed at the
  final merge; GitHub redirects the old URL.
- **The project name never appears in settings keys, record fields or data folders below the root**: stages
  are `anat`, `ase.preprocess`, `ase.fit`, `asl`; settings sections `anatomy`, `ase.*`, `asl.*`; records say
  `"stage": "ase.fit"`. A later rename then touches code only. (The data root and BIDS's
  `derivatives/<pipeline>/` folder are the exceptions: both are named once, in settings.)
- **Multiple sessions per subject**, even though the current data have one each.
- **BIDS** for raw data (validator-clean), BIDS-style naming for derivatives.
- **NCRC from raw** will follow the collaborators' processing (AFNI); planned when raw processing starts.
- **Main stays clean** (below): all of this happens on the branch `hemostat`, merged to main once, at the end.

## Branches and safety

- `main` is the production ASE pipeline (after PR #44). It is used for any ASE results needed in the
  meantime, on the current data tree (`<cluster>/yen/ase`), with the current settings and compiled build.
- `hemostat` branches from main. Each step below is a feature branch from `hemostat` with its PR based on
  `hemostat` (as #43 was stacked on cbf-source). Nothing is merged to main as we go.
- Fixes needed on main are made on a short branch from main, merged to main, then **merged forward** into
  `hemostat`. Never the other way.
- One final PR `hemostat` → `main`, after the verification below.
- **Data:** the new pipeline works in a separate root beside `ase/`: `<cluster>/yen/hemoProc` (name to
  confirm). It reads raw DICOMs from `o2co2_ase/raw_data` (read only, as now) and never writes into `ase/` or
  `o2co2_ase/`. Main's runs and the new pipeline's runs cannot touch each other's data.
- **Cluster code:** production keeps its main checkout and compiled MATLAB build; `hemostat` gets its own
  checkout and build folder (`slurm.binRoot`), so a submit from one never runs the other's code.
- **Mirror:** `hemoProc` is added to the asesync mirror beside `ase/` and `o2co2_ase/`; `hemolocal` gets a
  `hemostat` mode on the new layout (test subject bch046) while main's mode stays as it is.

## Data layout (BIDS)

`hemoProc/` is a BIDS dataset:

```
hemoProc/
  dataset_description.json  README  participants.tsv (+ .json)   # sex, group, ... per subject
  .bidsignore                                                    # the ase/ data type
  sourcedata/sub-bch046/ses-250816/dicom/<series>/  -> o2co2_ase/raw_data/bch046_250816/dcm/<series>
  sub-bch046/
    sub-bch046_sessions.tsv                                      # age ... per session
    ses-250816/
      anat/  sub-bch046_ses-250816_T1w.nii.gz (+ .json)
      perf/  ..._asl.nii.gz  ..._asl.json  ..._aslcontext.tsv
      fmap/  ..._acq-pcasl_dir-AP_epi.nii.gz  ..._dir-PA_epi.nii.gz
      func/  (later: resting BOLD, ..._physio.tsv.gz)
      ase/   ..._echo-1_part-mag_ase.nii.gz (+ .json with dTE, z-shim per frame)   # not a BIDS type
  derivatives/
    freesurfer/sub-bch046_ses-250816/  -> o2co2_ase/fsrecon/bch046_250816 (as now; rerun later if wanted)
    hemostat/                         dataset_description.json (GeneratedBy)
      sub-bch046/ses-250816/
        anat/   T1-space products: brain mask, segmentations, tissue posteriors   (step A)
        ase/    preproc/ motion_qc/ anat_ase/ fits/<run>/{maps,model,quality,zshim,tables}
        asl/    preproc/ anat_asl/ maps/ quality/
      group/<run>/{tables,painted}  group_manifest.json
      logs/
```

- **Identity:** subject `bch046`, session `250816`, from today's `bch046_250816` (`<subject>_<yymmdd>`; to be
  checked for every folder before conversion). Records, manifests, group tables and the viewer key by
  (subject, session). Group runs need a session rule (default: the only session; error if a subject has
  several and none is chosen).
- **Covariates:** the covariate table becomes `participants.tsv` (per subject: sex, group, ...) and
  `sessions.tsv` (per session: age, ...). Excluding a subject (mdh186) moves from a commented row to an
  exclusion setting or column, decided in step C.
- **ASE in BIDS:** BIDS has no ASE data type; the `ase/` folder is listed in `.bidsignore` and named in BIDS
  style, so the dataset still validates. The per-frame values now built from the image comments go into the
  ASE sidecar as custom fields.
- **ASL in BIDS** needs, per run: labeling type, post-labeling delays, label duration (pCASL) or bolus cut-off
  (PASL, TI1), background suppression, M0 type, number of pairs, preparation TR, and an `aslcontext.tsv`
  (label / control / m0scan / noRF per volume). Most of these are not in the DICOMs: they come from the
  settings (step B), which records the timing we are missing anyway.

## Steps (in this order)

### B. DICOM → BIDS conversion (first)

A stage `convert` per session: link the DICOM series into `sourcedata/`, read every series header once
(inventory: number, description, image type, files, protocol), pick series by **rules in the settings** per
modality (`ase`: `a_ep2d_ase_*` magnitude/phase per echo; `asl.pcasl`: `mbPCASLhr_PA` + its two
`SpinEchoFieldMap` series; `asl.pasl`: `pasl_2d`, the later run if several; `anat`: the T1), convert with
`dcm2niix`, write the BIDS names, sidecars and `aslcontext.tsv`. The ASE comment script runs here (it needs
the DICOMs) instead of in preprocessing. Subsumes the deferred "DICOM naming and image comments" item and
`Scripts/linkO2co2Ase.sh` / `dcm.index.dat`. Ends with the BIDS validator.

Decided 2026-12-17: our own converter on dcm2niix, with the rules in the study settings; repeated runs kept as
`run-1`, `run-2` (which one is used is decided downstream); placeholders allowed for values not known yet, marked
unconfirmed. **Built** on branch `bids-convert`: `lib/hemoConvert.py`, docs/bids-convert.md.

### C. Settings split

Shared sections (`paths`, `anatomy`, `group`, `regional`, `slurm`, `matlab`) and one section per modality
(`ase.acquisition`, `ase.preproc`, `ase.fit`, `asl.*`, later `ncrc.*`). Today's `acquisition`, `session` and
`preproc` are ASE settings under general names; `session` also holds anatomy names (`fsVolumes`,
`segNames`). A new `schemaVersion` with an automatic migration of older study files.

Decided 2026-12-17: no migration and no old names (nothing outside the repo uses them): old sections are refused
with a hint. Exclusions: an `exclude` column in `participants.tsv` (the reason; `n/a` = included). **Built** on
branch `settings-split` (from `bids-convert`): sections `paths`, `anatomy`, `ase.acquisition`, `ase.files`,
`ase.preproc`, `ase.fit`, `matlab`, `group`, `regional`, `convert`, `slurm` (schemaVersion 3; docs/settings.md).
Group statistics still read the covariate table and its `#` rows; they move to `participants.tsv` / `sessions.tsv`
(and its `exclude`) with the switch to BIDS derivatives.

### A. Anatomy as its own stage

Today `asePreProcess.sh` stages 4, 8 and 9 (FreeSurfer volumes, segmentations, tissue posteriors, quality
masks) write into `session_ase/anat/`. They become the stage `anat`, once per session, writing
`derivatives/hemostat/.../anat/` in T1 space. Each modality keeps only its own grid copies (`anat_ase/`,
`anat_asl/`). ASE preprocessing then starts from NIfTI + sidecar (step B) and registration.

Provenance in the new layout (discussed 2026-12-17, to settle at the start of step A): records stay beside each
derived file (`provenance/`, as now); a raw BIDS file counts as current when its MD5 matches the session's
`convert.json`, so chains reach the DICOM series; `GeneratedBy` in the derivatives' `dataset_description.json` and
`Sources` (BIDS URIs) in output sidecars; stage names in records (`"stage": "ase.fit"`); group manifests record the
MD5 of `participants.tsv` (exclusions). Paths inside `hemoProc`: the user leans to dataset-relative BIDS URIs
(`bids:raw:...`, `bids:hemostat:...`) instead of absolute paths; absolute only for inputs outside it. No backfill.

Decided 2026-12-17 (start of step A): drop the AFNI anatomy route completely; BIDS URIs in records; keep linking the
recons (`derivatives/freesurfer/sub-X_ses-Y`, relative); the ASE run used per session goes in a `sessions.tsv`
column, seeded from the datalist, explicit, with a conflict (or more than one candidate and no choice) stopping
for manual intervention, never resolved silently. Split in two:

- **A1 (built 2026-12-17, branch `anat-stage`, docs/anatomy.md):**
  - `bin/hemoAnat.sh run|check` (`lib/hemoAnat.py`) writes per session, in `derivatives/hemostat/sub-X/ses-Y/anat/`:
    the FreeSurfer volumes as NIfTI (BIDS names, settings `anatomy.derivedVolumes`), the registration target and
    the tissue mask, sidecars with `Sources`, and records with BIDS URIs.
  - The raw T1 trace: the recon's `mri/orig/001.mgz` against the session's raw T1s.
  - `lib/hemoProvenance.py` writes and reads BIDS URIs (`bids::`, `bids:<DatasetLinks name>:`), and checks raw
    inputs against `convert.json`.
  - The AFNI route is removed from `asePreProcess.sh`, `aseFit.sh`, the settings and `linkO2co2Ase.sh` (no more
    `ase/<subj>/session_afni_nortc` links). `asePreProcess.sh` made its own anatomy until A2.
  - The converter's `sourcedata/.../dicom` link is relative (new conversions).
  - Checked on bch046: all eight outputs identical to stage 4's `anat_fs_*`; the trace finds `rec-rmsnorm`
    (identical voxels); staleness follows a changed raw T1 down to the registration target; `asePreProcess.sh`
    still runs and keeps its registration.
- **A2 (built 2026-12-17, on `anat-stage`; [sessions.md](sessions.md)):**
  - Sessions are `sub-X_ses-Y`; `paths.allSubjDir` is the derivatives dataset (`hemoProc/derivatives/hemostat`,
    `bidsRoot` `../..`); the ASE folder is `sub-X/ses-Y/ase/` (`aseSubjDir` default `ase`). Every stage, the
    submission script, sweeps, the session manager, the viewer, regional sources and `hemolocal` use them
    (`lib/hemoSessions.py`, `hemoConfigLib.sh`, `matlab/io/aseSessionRoot.m`). `paths.dataList` is now an
    optional subset list of session IDs (default: every BIDS session); `paths.covTable` moved to
    `convert.covTable`; new `convert.seedList` (the legacy datalist).
  - The run choice: `ase_run` in `sessions.tsv`, seeded by `hemoConvert.sh tables` from the seed list; a
    disagreement is a CONFLICT and `tables` fails; several runs and no choice stop the session.
  - Stage 1 copies the chosen run's echoes, sidecars and comments from BIDS into `raw/` (other runs' copies
    removed); stage 4 links A1's outputs and stops when they are not current.
  - Group stats build their covariate table from `participants.tsv` (+ `sessions.tsv`): `exclude` subjects
    are `#` rows; the table and its sources' MD5s are kept in the run.
  - Converter: runs numbered per acquisition (echoes and parts share a run). No converted session has two runs
    of one acquisition (mdh209's aborted run is not converted), so nothing needs reconverting.
  - Removed: `hemoManageSessions.sh --migrate` / `--legacy` (`lib/aseLayout.py`); the unused settings
    `fsSubjDir`, `rawDataDir`, `dcmIndexFile`, `echoSpacing`.
  - Checked on bch046 (laptop, against main's cluster session): raw echoes, base, anatomy and motion
    parameters identical; the registration within ~0.1 mm (laptop AFNI; same inputs and settings); a rerun
    redoes nothing; switching `ase_run` to `acq-3e` and back redid the session and cleaned `raw/`; a fit
    completes on the new layout.

### D. Submission by stage

`hemoSubmit.sh <stage>` from a short table of stages and prerequisites (`convert`, `anat`,
`ase.preprocess`, `ase.fit`, `ase.sweep`, `asl`, later `ncrc`), replacing the fixed `preprocess / fit /
sweep` of `aseSubmit.sh`.

- **Built (2026-12-18, `anat-stage`)**, decided with the user: `bin/aseSubmit.sh` became `bin/hemoSubmit.sh`
  (no alias); stages in `lib/hemoStages.py` (`stages` lists them); sessions by `--sessions` (`sub-X_ses-Y` or
  source IDs); `convert` and `anat` are SLURM arrays too (no MATLAB, build or license; status from the exit
  code; `convert` writes the dataset tables once, in its final job, `hemoConvert.sh run --noTables` per task).
- **Prerequisites are checked, not chained:** a session whose earlier stage is missing or out of date stops the
  submission (reasons per session); `--skipNotReady` submits the ready ones, `--noCheck` skips the check.
  `anat` needs the conversion record; `ase.preprocess` needs `hemoAnat` outputs current; `ase.fit` needs the
  header, processed echoes, segmentations and quality masks current.
- Resources per stage: `slurm.convert`, `anat`, `asePreprocess`, `aseFit`, `aseSweep`, `aseSweepSets`,
  `aseSweepFinish` (were `prep`, `fit`, `sweep`, ...). Run folders `<timestamp>_<stage>`; the ASE stages keep
  their run log names (`prepASE_failures`, `fitASE_failures`), the new ones `convert_failures`, `anat_failures`.
- Also on 2026-12-18: `hemoAnat --overwrite` keeps an output holding the same image (adc4dc5); a conversion
  clears scratch folders an earlier, killed conversion of its session left (aad05d7); regional sources in
  `<session>/<source>/` (55744be).

### Rename

Scripts, libraries, viewer package, docs to `hemo*` / hemostat, done as one mechanical step once A–D
stand (so the large diffs above stay readable). Old record fields (`"madeBy": "asePreProcess ..."`) stay as
history. Local: the repo folder (`ASE_Code`) can be renamed too; Claude's memory for the project is keyed by
that path and has to move with it.

- **Done (2026-12-18, `anat-stage`)**, decided with the user: the shared parts became `hemo*`, the ASE
  modality keeps `ase*`.
  - bin: `hemoCompile`, `hemoGroupStats`, `hemoManageSessions`, `hemoRegionStats`, `hemoView`,
    `hemoPaintStats` (was `paintStats`); `asePreProcess`, `aseFit`, `aseSweep` keep their names.
  - lib: `hemoConfig`, `hemoConfigLib.sh`, `hemoProvenance`, `hemoSources`, `hemoDerived`, `hemoWideTable`;
    `aseSidecars` keeps its name. Settings keep their names (the `ase.*` sections are the modality's).
  - MATLAB: `hemoMatlab` (compiled: `run_hemoMatlab.sh`), `hemoLoadConfig`, `hemoSessionName`,
    `hemoGroupROIStats`, `hemoPaintROIStats`; fitting, motion and sweep functions keep `ase`.
  - Viewer: package `fsleyes_hemo` (command `fsleyes-hemo`), panels "Hemo file info / manifests / session
    files / regions", tools "Load / Save hemo preset"; "ASE plot" keeps its name. Presets saved with the old
    panel names still load; user presets stay in `~/.config/ase_fsleyes/presets`.
  - `ASE_CONFIG` → `HEMO_CONFIG` (an `ASE_CONFIG` left set stops with a message), `aselocal` → `hemolocal`
    (`ASE_LOCAL` → `HEMO_LOCAL`; a working copy made by aselocal is taken over); no aliases.
  - Not changed: `asesync` (to become standalone), meeting notes, record fields.
  - **At the final merge:** `CLAUDE.md` is git-ignored (one copy for every branch, main still on the old
    names): update its `aselocal`, `aseRegionStats`, `aseProvenance`, `aseSubmit` mentions then.

### ASL (then)

The stage `asl` per session: FSL `oxford_asl` for both sequences (pCASL multi-delay with M0 calibration and
topup from the spin-echo pair; PASL single TI with its M0 volume), registered to the session's T1 (our
FreeSurfer anatomy), maps on the ASE grid for voxel products. Details: docs/cbf-plan.md (to be updated).

- **Built (2026-12-18, `anat-stage`; [asl.md](asl.md)):** `hemoAsl.sh run | check | plan`, stage `asl` (needs
  `anat`; sessions with a `perf/*_asl.nii.gz` only). Everything from the BIDS files (aslcontext, per-volume
  delays, sidecar timing, SliceTiming, B0FieldSource field maps); topup and AFNI motion correction and
  registration around `oxford_asl` (model and voxelwise calibration only); CBF / arrival time in the run's space,
  on the T1 grid and on the ASE grid (composed matrices). FSL from `asl.fslDir` (cluster: 6.0.7.24, not on PATH).
  Checked on the laptop: bch046 PASL (cortex 44.7, WM 28.3 ml/100 g/min; composition order checked) and mdh199
  pCASL. The collaborators' pCASL script (read 2026-12-18) differs in four ways, listed in asl.md (volume
  blocks, `--sliceband`, uncalibrated `perfusion`, the calibration TR).

### E. Pipeline outputs as regional sources

Stage outputs (ASL CBF) become regional sources like external ones, so group runs use `asl.CBF` as they now
use the collaborators' maps. The collaborators' maps stay, renamed (e.g. `aslcollab`), for comparison.

- **Done (2026-12-18), settings only:** the source `asl` reads the stage's `space-T1w` maps (`CBF_pasl`,
  `CBF_pcasl`, `ATT_pcasl`, and `rCBF_*` as before), cut by the session's own aparc+aseg, wmparc and brainstem
  labels from the anatomy stage (same grid, nothing resampled); the collaborators' maps are `aslcollab`. Group
  runs keep the names `asl.CBF_pasl`, `asl.rCBF_pasl`. The stage writes its resampled maps with the target
  grid's header, so `regionTable`'s grid check accepts them against the anatomy stage's labels.

### Group outputs (requested 2026-12-17)

The wide table (`group_ROI_wide.csv`) gets two additions, next to `group.wideTable` (main since 2026-12-17:
extra fit / source columns, region flags, recoded covariates, appended at the end):

- **A column dictionary**, `group_ROI_wide.json` (the BIDS convention for a `.tsv`): per column, what it is and
  where it came from (fit ROI table, regional source and its `doc`, covariate table, derived measure, region
  flag and its list, recode), so names like `nVox_kept` or `bER_z_nFinite` explain themselves. The same for the
  long table and `group_ROI_Stats.csv`.
- **Any column order:** `group.wideTable.order`, a list of column names with `*` for every column not named, in
  its current place (`["subject", "roi", "age", "sex", "*", "nVox", "totalVox", "aPriori"]`); names that match no
  column are noted in the report.

Done with the switch to BIDS derivatives, when the group outputs' names and locations change anyway.

### NCRC (later)

Resting BOLD + physio through the collaborators' AFNI processing, as a stage `ncrc`. Planned when raw
processing starts; it needs `func/` and `_physio` in step B, and AFNI-format anatomy may be needed from step A.

## Verification before the final merge

- Unit tests for every new module (conversion rules, identity, settings migration, stage table).
- bch046 end to end with `hemolocal` on the new layout, compared with main's outputs.
- The whole cohort on the cluster from `hemostat` into `hemoProc`: ASE maps and group tables equal to a
  main run with the same settings (or differences explained), ASL for the 11 subjects with raw ASL, the BIDS
  validator run (decided 2026-12-21: full compliance can wait; its known issues are listed in
  bids-convert.md, Validation).
- Then the stack folded into one branch (`hemostat` fast-forwarded to `anat-stage`, which holds every step),
  one PR `hemostat` → main, and the repo rename.

## Status (2026-12-21): before the final merge

- **Built since 12/18:** header-only conversion rules (computed fields `hemo:*`), ASE runs named `run-N`,
  `scans.tsv` columns, and the stages `unpack` (dcmunpack), `recon` (recon-all + brainstem) and `validate`
  (BIDS validator, report in `logs/`). New sessions mdh210-212 (XA60) unpacked and converted; recon running.
- **Done 2026-12-21 (verification):**
  1. The 23 cohort sessions reconverted with the new rules (run `20261221_150624_convert`): every `ase_run`
     `acq-2e` replaced by `run-1` (bch045 and bch046 have `run-1` and `run-2`; `run-1` is the run main used).
  2. Then `anat` (`20261221_151857`), `ase.preprocess` (`20261221_152004`) and `ase.fit -- --tag qualityNew`
     (`20261221_161809`): 23/23 each, no failures.
  3. Regional sources `ncrc`, `asl`, `aslcollab` (the collaborators' source was `asl_collab` until b2b2cab:
     source names are letters and digits only, as columns are named `<source>_<measure>`). Group runs in
     `hemoProc/derivatives/hemostat/group/`: `20261221_165048_qualityNew__ncrcAgeSex` and
     `20261221_165157_qualityNew__aslAgeSex`, with main's settings (select group=ctrl,mdt; age, sex; minVox 0,
     minN 5). Compared with main's `20261215_152005_qualityNew__ncrcAgeSex` and
     `20261216_102416_qualityNew__aslAgeSex` by `Scripts/groupCompare.py` (ASL run with
     `--rename asl_CBF_pasl=aslcollab_CBF_pasl,asl_rCBF_pasl=aslcollab_rCBF_pasl`):
     - the same 18 subjects; NCRC `bER_z` and the collaborators' CBF / rCBF identical;
     - OEF, R2', vCBV (means and medians): r >= 0.995, at most 0.4% of values move more than half an SD;
     - model terms (age, sex, `ncrc_bER_z`): t r >= 0.99; 0-4 regions per term change significance
       (p < .05 uncorrected);
     - by session: 9 bit-identical; bch046, bch048, mdh196 differ only at rounding; bch015, bch017, bch018,
       bch039, bch044, mdh197, mdh205 differ by a median 0.1-0.35% (up to ~8% in a region).
     - **Explained 2026-12-22:** motion correction is identical in all 23; only the ASE-to-T1 matrix
       (`ase_base_al_mat.aff12.1D`) differs, in exactly these 7 (and bch001, mdh199; mdh186 also differs in
       motion, excluded). The registration target's voxels are identical, but its origin differs by one
       float32 step (~1.5e-5 mm, e.g. bch015 `qoffset_x` 129.80661 vs 129.806625): main converts the
       FreeSurfer volumes with `mri_convert`, `hemoAnat` with nibabel, and they round the origin differently.
       The 13 unchanged sessions have identical headers. `3dAllineate` (`-twopass -cost lpa+`) is
       deterministic (same files, same matrix, on any node; 8 test runs, job 10826303) but converges to a
       slightly different solution (bch015: ~0.4 deg, ~0.1 mm) from that perturbation. Both answers are
       equally valid: the differences are the registration's own precision, not a change in the branch.
- **Test suite done 2026-12-22** (Mac mini, 262889b): Python 235 passed (asesync's 62 need `gfind` and
  rsync 3.x: `brew install findutils rsync`), MATLAB 110 passed, viewer 73 passed and 1 skipped
  (`test_placeholder`: no user extended attributes on macOS). Found there: the group-stats and paint manifests
  normalized paths with `java.io.File`, and MATLAB on Apple silicon has no Java without a JDK; now plain
  MATLAB (`matlab/io/absPath.m`, 262889b). A cluster group run from the branch confirms it there.
- **Left before the merge:** fold the stack, one PR `hemostat` -> main when the user asks (user merges).
  Production checkout decided 2026-12-22: `ASE_Processing` stays as it is for now (main's new code does not
  run on the old `ase/` tree, so it is not pulled there). Repo rename and CLAUDE.md names after this push.
- **After the merge:** mdh210-212 through anat and preprocessing (they need covariate rows and an `ase_run`);
  the ASL calibration question (pCASL reads high; undecided, first thing after the merge;
  `Scripts/aslPipelineCompare.py`, `docs/figures/asl/`); BIDS fixes; the exclusion rule and run choice
  revisited.

## Status (2026-12-18, end of day)

- **Where things stand:** every step but NCRC from raw is built on `anat-stage` (7fc4c47, pushed, no PR):
  B, C, A1, A2, D (`hemoSubmit.sh <stage>`), Rename (`hemo*`), ASL (`hemoAsl.sh`, stage `asl`), E (source
  `asl` from the stage, `aslcollab` the collaborators'), group outputs (column dictionaries, `order`, folder
  `group/`). All test suites pass on the laptop (Python, 18 MATLAB group-stats tests, 74 viewer tests with
  `fsleyes_hemo` installed). NCRC from raw is left for a future build.
- **On the cluster (user):** the 9 sessions with new T1s reprocessed (`ase.preprocess`); the `asl` stage
  submitted for the 11 sessions with ASL (first cluster run of D's asl stage and of `hemoAsl`).
- **Next when resumed:** check the asl run (`hemoSubmit.sh status`, failures); fits with `hemoSubmit.sh ase.fit`
  and a group run from this branch; the same group run from main; compare them region by region (a comparison
  script offered); BIDS validator on `hemoProc`; then fold the stack (`hemostat` ← `anat-stage`), one PR
  `hemostat` → main when asked (user merges), repo rename, CLAUDE.md names.
- **Laptop:** `fsleyes_hemo` installed (`fsleyes-ase` uninstalled; on main reinstall it); `fsleyes_ase/` deleted.
- **Still missing data:** mdh200's T1 visit, bch001 and bch045 T1 and ASL (user asked); the pCASL protocol
  printout (timing unconfirmed).

### Earlier status (2026-12-17)

- **Branches:** `hemostat` (plan, c8348e7); `bids-convert` from it (step B, ee3acff + 3011632), pushed, no PR
  into `hemostat` yet. `main` untouched since PR #44.
- **Cluster:** a separate clone, `hemostat/` beside the production `ASE_Code/` checkout, on `bids-convert`.
  Production runs stay in `ASE_Code/` on `main`.
- **Step B done:** `bin/hemoConvert.sh list` on the cluster: all 23 sessions readable, every series matched or
  ignored, none unmatched. Fixed since: dcm2niix splits the partial last volume of an aborted run into a
  renumbered series (mdh209 022 → 22 + 1022), which scrambled the run numbers; runs are now numbered by source
  folder, and splits are warned about (3011632).
- **Next when resumed:** `git pull` in the cluster clone; `bin/hemoConvert.sh run --sessions bch046_250816`
  (first write: creates `yen/hemoProc`); check it; then `bin/hemoConvert.sh run` for all; then PR
  `bids-convert` → `hemostat` (when asked); then step C.
- **Found by the listing:**
  - no raw T1 in `raw_data` for 12 of 23 sessions (bch001, 006, 014, 017, 018, 019, 039, 045; mdh186, 196,
    197, 200): only ASE / ASL were copied. FreeSurfer used another copy (`mri/orig/001.mgz` in each recon).
    Decision open (question 7).
  - aborted runs, kept as runs with warnings: mdh209 ASE 022–025 (4 frames) and PASL 030 (6 of 121 volumes).
    The complete runs are ASE 026–029 and PASL 034, as in the datalist.
  - bch040 has two AP pCASL fieldmaps (028, 029: run-1, run-2).
  - bch045 and bch046 have both the 2-echo and 3-echo ASE; mdh186 has only the 3-echo.
- **Noted for the anatomy / NCRC steps:** NCRC's labels (aparc+aseg / wmparc in TT_N27) have the whole brainstem
  as Brain-Stem (16) only. Fixed on main for now (PR #45): `Scripts/makeNcrcBrainstemLabels.py` warps each
  subject's brainstem substructures (173–175, 178) through the collaborators' own transforms. With NCRC processed
  from raw they come from our own anatomy.
- **Resumed 2026-12-17:** main (PR #45) merged forward into `hemostat` and `bids-convert`. `hemoConvert.sh run`
  for bch046 checked by the user, then started for every session; `hemoProc` added to the mirror. Step C built
  on `settings-split` (above), stacked on `bids-convert`.
- **Step B finished on the cluster (2026-12-17):** all 23 sessions converted into `yen/hemoProc` (clone on
  `settings-split`). mdh209 redone after the split-fragment fix (728dc1d): ASE 022 = run-1 (aborted, 3 frames),
  026 = run-2; PASL 030 = run-1 (aborted, 6 volumes, no aslcontext), 034 = run-2. bch039 and bch040 pCASL: 86
  volumes (mdh199: 90); `minVolumes` / `pldBlocks` wait for the pCASL protocol printout (question 3).
- **Step A1 built (2026-12-17)** on `anat-stage` (stacked on `settings-split`); see step A above. The user ran
  `hemoAnat.sh run` on the cluster for every session (no issues).
- **Step A2 built (2026-12-17)** on `anat-stage` (40a4b5a + this status); see step A above. The user is running
  bch046's preprocessing on the cluster, then the cohort's; then the fits into `hemoProc/derivatives/hemostat`.
  Cluster order: `git pull`, `hemoConvert.sh tables` (seeds `ase_run`; bch045 and bch046 have two ASE
  acquisitions and stop without it), `aseSubmit.sh preprocess`, `aseSubmit.sh fit`.

## Left to do (2026-12-18)

- **Branches:** `bids-convert` → `settings-split` → `anat-stage`, all pushed, none merged into `hemostat`; PRs
  into `hemostat` only when the user asks.
- **Now (user):** the cohort's A2 preprocessing ran (2026-12-17, all 23); the 9 sessions whose T1 arrived on
  2026-12-18 were reconverted and their anatomy redone (all traced), so their preprocessing is being rerun;
  then fits. Step D is untested on the cluster.
- **To build, in order:**
  1. ASL stage (above). Blocked in part on the pCASL protocol printout (question 3, also pCASL `minVolumes`),
     the end of PASL's Q2TIPS train, and the ASL DICOMs of bch001 and bch045 (question 4).
  2. E. Pipeline outputs as regional sources (above).
  3. ~~Group outputs~~ built 2026-12-18: `tables/<table>.json` column dictionaries (`lib/hemoColumns.py`),
     `group.wideTable.order`, `paths.groupStatsDir` default `group`.
  4. NCRC from raw: **left for a future build** (decided 2026-12-18): needs resting BOLD and physio copied into
     `raw_data` and converted. Until then NCRC stays the external regional source `ncrc`.
- **Next (2026-12-18):** verification of the whole branch (below), then the final merge. The ASL stage is
  running on the cluster.
- **Viewer install (laptop):** `fsleyes_hemo` installed 2026-12-18 (`fsleyes-ase` uninstalled); all 74 viewer
  tests pass. On main, reinstall `fsleyes_ase` to use its viewer. The untracked `fsleyes_ase/` folder on these
  branches holds only caches and the old install's egg-info. CLAUDE.md: see step Rename.
- **Before the final merge:** the verification above (cohort from `hemostat` vs a main run with the same
  settings, ASL for the 11 sessions with raw ASL, BIDS validator clean), then one PR `hemostat` → main and the
  repo rename.
- **Waiting on others:** T1s for bch001, bch045 and mdh200 (its separate T1 visit, `mdh200_250802_t1`), and
  bch001's and bch045's ASL (question 7: the other 9 arrived 2026-12-18); the pCASL printout.
- **After the build (user):** go over the exclusion rule of `participants.tsv` and the conversion's choice of
  `ase_run` / `acq-` labels again; both were explained 2026-12-18 and found convoluted.

## Open questions

1. ~~Root name~~: `hemoProc` (2026-12-17).
2. ~~Converter~~: own, on dcm2niix (2026-12-17).
3. ASL timing: PASL from the protocol printout (TI 1800 ms, TI1 600 ms; the Q2TIPS train's end still open);
   pCASL from the collaborators' script (label 1.5 s, delays 0.2–2.2 s, unconfirmed; background suppression
   unknown). docs/bids-convert.md.
4. bch001 (pCASL 048) and bch045 (PASL 120): their ASL DICOMs are not in `raw_data` yet.
5. ~~Exclusions~~: an `exclude` column in `participants.tsv` (2026-12-17).
6. ~~FreeSurfer~~: keep linking the collaborators' recons; no rerun (2026-12-17).
7. Raw T1 missing for 12 sessions: **decided 2026-12-17: the user asks for the T1 series to be copied into
   `raw_data`**, and the anatomy stage traces back to them. From the scan lists (`raw_data/<id>/log/series-info.dat`;
   the full sets are at `guasha_002/users/phoebe/o2co2/raw_data/<id>`): T1 (ABCD_T1w_MPR_vNav RMS, series 10/11)
   scanned but not copied for bch006, 014, 017, 018, 019, 039; mdh186, 196, 197. mdh200's visit had no T1: its recon
   used `o2co2_yoyo/analyzed/mdh200_250802_t1/nii/anat_011.nii`, a separate T1 visit. bch001 and bch045: no scan
   list here (no series descriptions / no log). Not copied for any session: resting, breath-hold and pace BOLD,
   FLAIR, T2 SPACE (and DWI / SWI for some): resting BOLD (+ physio, not DICOM) is needed for NCRC from raw.
   FreeSurfer (question 6): keep linking the collaborators' recons (2026-12-17).
