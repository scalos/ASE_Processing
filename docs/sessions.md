# Sessions: IDs, folders, the ASE run choice, covariates

Since step A2 of the [architecture plan](architecture-plan.md) (2026-12-17), every stage after conversion works on the
sessions of the BIDS dataset ([bids-convert.md](bids-convert.md)) and writes into its derivatives.

## Session IDs and folders

A session is named `sub-<subject>_ses-<session>` (BIDS labels: letters and digits), e.g. `sub-bch046_ses-250816`.
This is what `--singleSubjID`, `hemoSubmit.sh --sessions`, sweep unit lists, `group.select` tables and the viewer
use. The source ID (`bch046_250816`) appears only in conversion (`convert.idPattern`) and the seed list.

| what | where |
|---|---|
| raw (converted) data | `<bidsRoot>/sub-X/ses-Y/{anat,ase,perf}/` |
| derivatives (`paths.allSubjDir`) | `<bidsRoot>/derivatives/hemostat/` (study: `/autofs/…/yen/hemoProc/derivatives/hemostat`) |
| a session's derivatives | `<allSubjDir>/sub-X/ses-Y/` |
| anatomy stage ([anatomy.md](anatomy.md)) | `<allSubjDir>/sub-X/ses-Y/anat/` |
| ASE session (`ase.files.aseSubjDir`, default `ase`) | `<allSubjDir>/sub-X/ses-Y/ase/` (`raw/ preproc/ anat/ anat_ase/ motion_qc/ fits/ sweeps/`, [outputs.md](outputs.md)) |
| regional sources | `<allSubjDir>/sub-X/ses-Y/<source>/` ([regional-sources.md](regional-sources.md)) |
| run logs, sweeps, group runs | `<allSubjDir>/logs/`, `sweeps/`, `group/` |

`paths.bidsRoot` is relative to `allSubjDir` (study: `../..`). Which sessions are processed: every session of the
BIDS dataset (`sub-*/ses-*`), or those listed in `paths.dataList` when it is set (a file of session IDs, `#` lines
skipped). Preprocessing and fits run on every session; excluded subjects are left out only at group statistics.

Code: `lib/hemoSessions.py` (Python and the command line), `ase_session_ids` / `ase_session_root` /
`ase_session_base` in `lib/hemoConfigLib.sh` (bash), `matlab/io/aseSessionRoot.m` (MATLAB).

```
python3 lib/hemoSessions.py ids [--subset <list>]       # the session IDs
python3 lib/hemoSessions.py dir <ID>                    # a session's ASE folder
python3 lib/hemoSessions.py ase-run <ID>                # its ASE run: "label<TAB>how", then the echo files
python3 lib/hemoSessions.py ase-runs                    # every session's runs and choice
python3 lib/hemoSessions.py covtable <out>              # the covariate table group statistics use
```

(each takes `--config <file>` and `--set key=value`).

## The ASE run of a session

A session can hold more than one ASE acquisition (bch046: a 2-echo and a 3-echo run; mdh210: four orientation and
slice-thickness variants). The one preprocessed is the `ase_run` column of the subject's `sub-X_sessions.tsv`, in
plain sight and edited by hand when needed. Its value is the run's label: the file name's entities without `echo`
and `part` (`run-2`), and `run-1` for a session's only run (its files carry no run entity). What each run is
(orientation, slice thickness, echo times) is listed in the session's `scans.tsv`.

- `hemoConvert.sh tables` fills it: a value already there is kept; an empty one (`n/a`) is seeded from
  `convert.seedList` (the legacy `datalist_ase`: its echo-1 series, column `ase.acquisition.echo1Col`, found in the
  session's `scans.tsv`). When the seed list disagrees with a value already there, `tables` writes the tables,
  reports a **CONFLICT** per session and exits with an error: change the column or the seed list by hand.
- A value that names no run the session has (an old label such as `acq-2e` after reconversion) is replaced by
  the seed, or `n/a`, with a message.
- Preprocessing: `n/a` with exactly one run uses that run; `n/a` with several runs, or a value that is not one of the
  session's runs, stops the session with a message (no guessing).
- Changing `ase_run` redoes the session from stage 1: the new run's echoes are copied into `raw/` (with their
  sidecars and image comments) and the other run's copies and records are removed.

## Covariates and exclusion

`hemoGroupStats.sh` builds its covariate table from the dataset unless `--covTable` names one:
`participants.tsv` (one row per subject: `age`, `sex`, `group`, …, and `exclude`) joined with each subject's
`sessions.tsv` (per-session columns), one row per session. A subject whose `exclude` is not `n/a` is written as a
`#` row, i.e. left out, and listed when the run starts. The table is kept in the group run as `covariates.txt`,
with the MD5s of the files it came from in `covariates_sources.tsv`. `participants.tsv` comes from
`convert.covTable` (the legacy `cov_table_ase`) through `hemoConvert.sh tables`; edit `exclude` there or in
`participants.tsv` directly (a later `tables` keeps it).
