# DICOM to BIDS (`hemoConvert.py`)

Step B of [architecture-plan.md](architecture-plan.md) (branch `hemostat`, 2026-12-17). The converter turns each
session's DICOM series into a [BIDS](https://bids-specification.readthedocs.io) dataset, `paths.bidsRoot`
(`hemoProc/` beside `ase/` on the cluster). It reads the DICOMs only. It never writes into `ase/` or `o2co2_ase/`.

```
bin/hemoConvert.sh list  [--sessions bch046_250816]   # what each series would become; converts nothing
bin/hemoConvert.sh run   [--sessions a,b] [--overwrite] [--noTables]   # --noTables: the sessions only
bin/hemoConvert.sh tables                              # the dataset files, participants.tsv and sessions.tsv
bin/hemoConvert.sh validate                            # the BIDS validator (run it as a job: hemoSubmit.sh validate)
```

Common options as in every pipeline script: `--config <study file>`, `--set section.key=value`.

## How a session is converted

1. **Sessions.** A session is one folder of DICOM series, `convert.dicomDir` with `{id}`
   (`../o2co2_ase/raw_data/{id}/dcm`). Its source ID (`bch046_250816`) is split by `convert.idPattern` into
   subject `bch046` and session `250816`. Without `--sessions` (or `convert.sessions`), every folder that matches
   is a session.
2. **Inventory.** Every series folder (a folder named by digits; `deleteme`, `log` and the like are skipped) is
   run through `dcm2niix` for its sidecars only. A series `dcm2niix` cannot read is not converted (reason: unreadable).
3. **Rules.** Each sidecar is matched against `convert.rules`, in order; the first rule whose every `match`
   field fits decides (how to write them: [Rules](#rules), below). Its status ends up as one of three:
   - `converted`: in the dataset. Problems found on the way (fewer volumes than `minVolumes` with
     `belowMinVolumes` warn, a short pCASL run, missing ASL fields, ...) are printed as
     `warning (converted, check): ...` and kept in the record's `warnings`: the file is there, check it.
   - `not converted`, with a reason: no rule matches, unreadable by dcm2niix, the split-off part of an aborted run,
     fewer volumes than `minVolumes` with `belowMinVolumes` skip, or dcm2niix failing. Printed as
     `<folder>    NOT CONVERTED: <reason>` and kept in the record's `notConverted`; the DICOMs stay in
     `sourcedata/`.
   - `ignored`: a rule with `"ignore": true` (known, left out on purpose); only counted in the log.

   Each session ends with `<n> converted, <n> not converted, <n> ignored by rule`. `list` cannot count volumes
   (it reads sidecars only); it marks an output whose folder has fewer DICOM files than `minVolumes`.
4. **Conversion.** The series with an output to convert go through `dcm2niix` (`convert.dcm2niixArgs`). Each
   output is named `sub-<s>_ses-<t>[_<entity>-<v>...]_<suffix>` in `sub-<s>/ses-<t>/<datatype>/`. Its entities
   come from the rule, and can use sidecar fields, the computed fields (`{hemo:EchoIndex}`) or a regular expression's
   named groups. Several outputs of one
   rule with the same entities get `run-1`, `run-2`, ... in the order of the source folders. A run is one
   acquisition: its echoes and parts share the run number, and a repeated echo/part starts the next run (fixed
   2026-12-17: before, echo 2 of a second run could be numbered `run-1`; reconvert a session with several runs
   of one acquisition with `--overwrite`). dcm2niix splits
   the partial last volume of an aborted run into an output of its own, renumbered (series 022 of mdh209 gives
   series 22 and 1022). The part with the folder's own series number is converted and keeps the folder's place;
   the split-off part (a partial volume) is not converted, so it takes no run number. Outputs that are not
   converted (above) take no run number either: runs are numbered after them. The kept part's split is a warning. **Every run is kept**: which one the
   pipeline uses is decided later, by the stage that uses it (ASE: the `ase_run` column of `sessions.tsv`,
   [sessions.md](sessions.md)).
5. **Sidecars.** The `dcm2niix` sidecar, plus the rule's `sidecar` fields (`"{RepetitionTime}"` copies a field),
   plus `SourceSeries` (the series folder). Fields listed in the rule's `unconfirmed` are written, and also
   named in `UnconfirmedFields`.
6. **ASL.** A rule's `aslcontext` gives the volume types: `head`, then `repeat` as often as fits, then `tail`.
   From them the converter writes `<name>_aslcontext.tsv` and `TotalAcquiredPairs`, and with `pldBlocks`
   (`[[delay, pairs], ...]`) `PostLabelingDelay` per volume. The last block may be short (a warning). A volume
   count that does not fit is a warning, and no aslcontext is written. Required ASL fields that are missing are
   left out and listed as warnings.
7. **ASE.** A rule with `"commentScript": true` runs `ase.acquisition.commentScript` (the XA30 image-comment
   script) on the series. Its output (per frame: DICOM, acquisition number, time, comment with dTE and
   z-moment) is saved beside the NIfTI as `<name>.comments.txt`; a frame count that differs from the image's
   is a warning (the comments cover the whole series folder, the kept part of a split series has fewer frames).
   ASE has no BIDS data type. Its folder `ase/` is listed in `.bidsignore`, so the dataset still validates.

Checked on bch046 (2026-12-17): the converted `echo-1_part-mag_ase.nii.gz` of its 2-echo run has the same voxels, frame
for frame, as `session_ase/raw/ase_022.nii.gz` from `asePreProcess.sh`. The headers differ only because
preprocessing de-obliques its copy (and will keep doing so).

## Rules

A rule names what a series is from its **header fields only**: never from the series or protocol name
(`SeriesDescription`, `ProtocolName`), so renaming a protocol on the console changes nothing. Every
identification is in the settings (`convert.rules`), none in the code; a series no rule matches is reported as
not converted, never guessed. Each rule's `match` maps a field to a condition:

| condition | holds when | example |
|---|---|---|
| `["A", "B", ...]` | the field's values start with these | `"ImageType": ["ORIGINAL", "PRIMARY", "M"]` |
| `{"is": v}` | the field is exactly `v` (a value, or a list of values) | `"ScanningSequence": {"is": ["GR", "IR"]}` |
| `{"has": v}` | one of the field's values is `v` (a list: each of them is) | `"ImageTypeText": {"has": "NORM"}` |
| `"text"` | the regular expression is found in the field | `"PulseSequenceDetails": "ep2d_ase"` |

Fields with several values (`ImageType`, `ScanningSequence`, `SequenceVariant`: DICOM shows them joined by `\`)
are compared value by value, so no backslashes are written. A field the sidecar lacks fails the condition.

Besides the sidecar's fields, rules can match and name with four computed from the header
(`DERIVED_DOC` in `lib/hemoConvert.py`). Their names start with `hemo:`, so a rule shows at a glance which
values the pipeline computed and which dcm2niix read, and no dcm2niix field can ever share a name with one:

- `hemo:SliceOrientation`: `axial`, `sagittal` or `coronal`, the scanner axis closest to the slice normal
  (`ImageOrientationPatientDICOM`).
- `hemo:PhaseEncodingAnatomical`: `AP`, `PA`, `LR`, `RL`, `SI` or `IS`, the phase-encoding direction in the head (from
  where to where), from `PhaseEncodingDirection` (an axis of dcm2niix's image) and `ImageOrientationPatientDICOM`.
  It names the pCASL and its field maps (`dir-PA`, `dir-AP`) whatever their slice orientation. Checked against the
  AP/PA of every pCASL and field-map series of the cohort and mdh210-212.
- `hemo:ImageComponent`: `mag`, `phase`, `real` or `imag`, from `ImageType`.
- `hemo:EchoIndex`: `EchoNumber`, or 1 when the sidecar has none. dcm2niix leaves `EchoNumber` out of a series'
  first echo (XA30 and XA60 ASE), so 1 is the one value this assumes.

The study's rules (2026-12-21) identify the T1 by its MPRAGE header (`GR`/`IR`, `MP`, 3D) and its RMS
combination by `ImageType` `OTHER`, ASE and pCASL by their sequence program (`PulseSequenceDetails`), PASL by the
`ArterialSpinLabelingType` dcm2niix reads, and the pCASL field maps by program; the direction in their names
(`dir-AP`, `dir-PA`) is computed from the header.
They reproduce the earlier name-based decisions for every series of the 23 cohort sessions, and classify
mdh210-212 (XA60, renamed T1 and ASE protocols). ASE takes no `acq` label: a session's ASE scans are `run-1`,
`run-2`, ... in series order, and what tells them apart (orientation, slice thickness, echo times) is in the
session's `scans.tsv`.

**`scans.tsv`.** `filename`, `source_series`, `source_description` (the protocol name, for reference), then the
columns `convert.scansColumns` names: sidecar fields or computed ones, `n/a` where a file has none. Each column is
described in the session's `scans.json`. Change the list and reconvert to change the table.

## What a converted dataset holds

```
hemoProc/
  dataset_description.json  README  .bidsignore           written once (edit freely afterwards)
  participants.tsv (+ .json)                               per subject: covariate-table columns but sessionColumns, exclude
  sub-bch046/sub-bch046_sessions.tsv (+ sessions.json)     per session: sessionColumns
  sub-bch046/ses-250816/
    anat/sub-bch046_ses-250816_acq-memprage_rec-rmsnorm_T1w.nii.gz (+ .json)
    ase/sub-bch046_ses-250816_run-1_echo-1_part-mag_ase.nii.gz (+ .json, .comments.txt)
    perf/sub-bch046_ses-250816_acq-pasl_asl.nii.gz (+ .json, _aslcontext.tsv)
    sub-bch046_ses-250816_scans.tsv (+ scans.json)         every file, its source series and the
                                                           convert.scansColumns of its header
  sourcedata/sub-bch046/ses-250816/
    dicom -> .../o2co2_ase/raw_data/bch046_250816/dcm      the session's DICOMs (a link)
    convert.json                                           the record (below)
```

**Tables.** They come from the covariate table (`convert.covTable`), for the sessions in the dataset only.
Columns in `convert.sessionColumns` (default `age`) belong to the session; the others belong to the subject.
`NA` becomes `n/a`.

**Excluding a subject:** the `exclude` column of `participants.tsv` holds why a subject is left out of group
statistics, `n/a` when it is included. Edit it there: writing the tables again keeps every value already in it, and
fills it only for a subject new to the table (`commented out in the covariate table` for a row commented out with
`#`, as mdh186). BIDS has no standard field for this; any column in `participants.tsv` is allowed when
`participants.json` describes it, which the converter does. Group statistics leave these subjects out
([sessions.md](sessions.md)).

**The ASE run:** `sessions.tsv` has an `ase_run` column, the ASE run each session's preprocessing uses. A value
already there is kept; `n/a` is seeded from `convert.seedList` (the legacy datalist). A seed that disagrees with the
value there is reported as a CONFLICT and `tables` exits with an error after writing the tables
([sessions.md](sessions.md)).

**The record** (`sourcedata/.../convert.json`, `"stage": "convert"`) holds:
- when the conversion ran, and the code and `dcm2niix` versions;
- the rules and options it used;
- every series: its file count, and each output with its description, image type, rule and status;
- every file written, with its MD5;
- the warnings, and the unconfirmed fields per file.

A session with a record is skipped. `--overwrite` first removes the files its record lists, then converts again.

A conversion works in a scratch folder `<bidsRoot>/.convert_<source ID>_<random>`, removed when it ends. A run that
was killed leaves it behind; the next conversion of that session removes it (and says so) before it starts.

## The study's rules (`config/study.json`, 2026-12-17)

| rule | series | becomes |
|---|---|---|
| `T1w_setter`, `T1w_echoes` | `ABCD_T1w_MPR_vNav_setter`, the single echoes of the multi-echo MPRAGE | ignored |
| `T1w_rms_norm` | `ABCD_T1w_MPR_vNav RMS`, prescan-normalized (`NORM`): the image FreeSurfer was run on | `anat/..._acq-memprage_rec-rmsnorm_T1w` |
| `T1w_rms` | the same without normalization | `anat/..._acq-memprage_rec-rms_T1w` |
| `ase` | `a_ep2d_ase_*_<n>e_*_<mag|phase>_e<k>` | `ase/..._acq-<n>e_echo-<k>_part-<mag|phase>_ase` (+ comments) |
| `pasl` | `pasl_2d` | `perf/..._acq-pasl_asl`: M0 first, then label–control pairs |
| `pcasl` | `mbPCASLhr_PA` | `perf/..._acq-pcasl_dir-PA_asl`: pairs, 2 no-RF, 2 M0; delays per volume |
| `pcasl_fieldmap` | `PCASLhr_SpinEchoFieldMap_AP` / `_PA` | `fmap/..._acq-pcasl_dir-<AP|PA>_epi` (B0FieldIdentifier `pcasl`) |

Everything else (BOLD, SWI, diffusion, the scanner's derived ASL series, ...) is `unmatched`: listed, and not
converted until a rule is added.

**Where the ASL values come from, and what is still open:**

- **PASL**: the protocol printout (`Mindfulness_64ch_260201.pdf`). PICORE with Q2TIPS, bolus (TI1) 600 ms, TI
  1800 ms, a 100 mm labeling slab, no background suppression. In the data (bch046), volume 1 is M0 and label
  comes first. **Open:** the end of the Q2TIPS saturation train (`BolusCutOffDelayTime`), which the printout
  does not show.
- **pCASL** (CMRR `CMRR_XFL_mbPCASL`, the HCP Lifespan protocol): label 1.5 s; delays 0.2, 0.7, 1.2, 1.7 and
  2.2 s with 6, 6, 6, 10 and 15 pairs; label first; no background suppression. First taken from the
  collaborators' `oxford_asl` script, **confirmed 2026-12-23**:
  - label duration: the protocol printout (`RGE_64ch_pace_20231231.pdf`, mbPCASLhr_PA, "Labeling Duration
    1500000 us") and the DICOM protocol text (`sWipMemBlock.alFree[47] = 1500000`, mdh199, bch039, bch040);
  - delays: neither the printout nor the headers list them (the printout's single "Postlabeling delay",
    `alFree[48]`, 1.6146 s in bch039 and bch040 and 1.6419 s in mdh199, is not one of them). The DICOMs' acquisition
    times (private `(0021,1104)`, per volume) give them: the volume spacing (label + delay + readout) is constant
    within five blocks of 12, 12, 12, 20 and 30 volumes and steps by 0.500 s between blocks (mdh199 2.323, 2.823,
    3.323, 3.823, 4.323 s; bch039 and bch040 0.030 s longer each). With 1.5 s label and the 0.595 s readout the first block's delay
    is 0.23-0.26 s, 0.2 s plus 30-60 ms of other pulses. The schedule is the HCP-Aging one (Juttukonda et al.,
    NeuroImage 2021: 3T Prisma, TR 3580 ms, TE 19 ms, SMS 6, 60 slices, "without background suppression");
  - no background suppression: the HCP protocol; and in mdh199 the control signal of every block fits a
    saturation recovery from a pre-saturation at the start of labeling (T1 about 1.0 s in WM-like voxels and 1.45 s in GM-like ones),
    with the M0 equal to the fitted fully relaxed signal (median ratio 1.00).

  The volume layout comes from the data: mdh199 has 90 volumes, the full design. bch039 and bch040 have 86, with
  only 13 pairs in the last block, so they are converted with a short-run warning. The 2 `noRF` volumes are
  noise (no excitation).
- The ASL processing stage will refuse runs whose timing is unconfirmed or missing. A placeholder never becomes
  a CBF value silently.

## Validation

`bin/hemoSubmit.sh validate` submits one job that runs `hemoConvert.sh validate` on the whole dataset. It writes the
validator's full report to `<paths.logDir>/bids_validation_<timestamp>.txt` (by default
`derivatives/hemostat/logs/`), headed by the command, the validator's version and the result: the number of
kinds of error and warning. The job counts as done when the validator finishes, whatever it reports; it fails
only when the validator could not run. The run's own log (`slurm/<run>/logs/dataset.log`) holds the same output.

- **Deno** runs the validator (`validate.deno`; study file `~/bin/deno`). It is one executable, installed in the
  home folder from its GitHub release (`denoland/deno`, `deno-x86_64-unknown-linux-gnu.zip`, with its
  `.sha256sum`). The validator (`validate.validator`, pinned: `jsr:@bids/validator@3.1.1`) is downloaded by Deno
  on first use into `~/.cache/deno`.
- **Why a job:** Deno's JavaScript engine reserves a large range of address space when it starts, which the MLSC
  login node's cap on virtual memory refuses ("Fatal process out of memory: Oilpan: CagedHeap reservation").
  The validation itself is light: a few minutes, mostly listing folders.
- **`LD_LIBRARY_PATH`** is cleared for Deno, as for FreeSurfer: a login setup's old MATLAB libraries break it.
- **Known issues (2026-12-21, not yet fixed):** `participants.tsv` lists only subjects with a covariate-table row;
  `.bidsignore`'s `**/ase/` does not cover the `ase` folders themselves (`**/ase` would); the aslcontext file is
  named `..._asl_aslcontext.tsv` instead of `..._aslcontext.tsv`; PASL lacks `BolusCutOffDelayTime` and pCASL
  `BackgroundSuppression` (protocol values); sessions converted before `scans.json` existed lack column
  descriptions.

## Not yet

- **A volume signal check**, e.g. no-RF volumes near zero and M0 brighter than the pairs. It needs NIfTI data,
  not just headers.
- **BOLD and physio** (NCRC), with rules once raw processing starts.
- **Submission through SLURM**, as a stage (step D). For now, `run` goes session by session in one process:
  about 2 minutes for bch046, most of it the ASE series.
