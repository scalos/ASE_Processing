# Quick start

From a fresh checkout to group statistics. Details: [settings](settings.md), [outputs](outputs.md), [SLURM](slurm.md), [viewer](fsleyes.md), [mirror](asesync.md).

## Requirements

| what | where | used for |
|---|---|---|
| MATLAB (tested: R2025b on the laptop, 26.1 on the cluster) with the Image Processing and Statistics and Machine Learning toolboxes | both | the fit, group statistics, motion and quality steps (`niftiread`, `fitlm`, ...) |
| MATLAB Compiler | cluster | compiled builds for SLURM jobs (`hemoSubmit.sh`; `slurm.compiled`) |
| AFNI (`dcm2niix_afni`, `3dvolreg`, `3dAllineate`, `3dcalc`, ...) and `dcm2niix` | wherever preprocessing runs | DICOM conversion, motion correction, registration. `asePreProcess.sh` checks for the tools a run needs before it starts |
| FreeSurfer (`mri_convert`) | wherever preprocessing runs | the anatomy from each subject's recon (`anatomy.fsSubjDir`, `anatomy.fsRecon`) |
| Python 3.9 or later, standard library only | both | settings (`lib/hemoConfig.py`), provenance, session layout, the mirror tools |
| bash 4 or later (macOS ships 3.2: use Homebrew's) | both | the commands in `bin/` |
| FSLeyes, with the `fsleyes_hemo` plugin | laptop | viewing sessions, fit runs and group runs (`hemoView.sh`, [install](fsleyes.md)) |
| rsync 3, ssh access to the cluster | laptop | the mirror (`asesync`, [setup](asesync.md)) |

Preprocessing and fitting run on the cluster (SLURM, through `hemoSubmit.sh`); the laptop is for the viewer, the mirror and quick tests (`hemolocal`).

## Setup, once per machine

```bash
git clone https://github.com/scalos/ASE_Processing.git && cd ASE_Processing
bash tools/install-shortcuts.sh        # aseFit, hemoSubmit, hemoView, ... without bash bin/....sh
bash tools/asesync/install.sh          # laptop only: the mirror commands (docs/asesync.md)
```

The shortcuts go to `~/.local/bin` or `~/bin`, whichever is already on `PATH` (`--bin <dir>` to choose); each runs this checkout's `bin/<name>.sh`, so a `git pull` or a branch change reaches them. In tcsh (the cluster's login shell), run `rehash` once in shells already open, or log in again. Below, `aseFit` means `bash bin/aseFit.sh` if you skip them.

**Settings.** `config/schema.json` holds every setting and its default; the study file (`config/study.json`, or `--config <file>`, or `$HEMO_CONFIG`) holds what this study changes: where the data are (`paths.allSubjDir`), the subject selection, the cluster account. `--set section.key=value` changes one setting for one run. See [settings](settings.md).

## A typical round

```bash
# 1. stages, one job per session (hemoSubmit stages lists them); each checks the one before it is current
hemoSubmit convert --sessions <id>                    # DICOMs to the BIDS dataset; no --sessions: every DICOM session
hemoSubmit anat --sessions <id>                       # FreeSurfer recon to the session's anatomy
hemoSubmit ase.preprocess --sessions <id>             # header, motion, registration, masks
hemoSubmit status --follow                            # progress; SLURM mails when the run ends

# 2. fit: one tagged fit run per session
hemoSubmit ase.fit --sessions <id> -- --tag <label>   # options after -- go to aseFit.sh (e.g. --fit dBCorr=true)

# 3. look at it (laptop: pull the run into the mirror first; docs/asesync.md)
hemoView <id> --preset "Fit review" --run <label>

# 4. group statistics: every subject of the covariate table that passes group.select
hemoGroupStats --fitTag <label> --paint            # --tag <name> labels this group run
hemoView <allSubjDir>/group_stats/<run>            # opens with the "Group statistics" preset

# 5. other regional data (NCRC coupling, ...): tables per subject, then in the group model
hemoRegionStats --source ncrc
hemoGroupStats --fitTag <label> --stats OEF,ncrc.bER_z --regionalCovariates ncrc.bER_z --paint
```

- What failed: each run writes a run log in `<allSubjDir>/logs/` (`paths.logDir`); `hemoSubmit ase.preprocess --retry <run log>` (or another stage) resubmits the sessions it does not list as completed.
- `hemoSubmit ... --dryRun` shows the jobs without submitting them.
- A hand-made region file such as `anat_fs_wmgmbs_ase` (`Scripts/makeRegionSeg.m`) is not remade by preprocessing: make it again after a new registration, before the fits that use it.
- Calibration sweeps: `aseSweep --spec calibration/sweeps/<name>.json --dryRun`, then `hemoSubmit ase.sweep --spec ...` ([calibration sweep plan](calibration-sweep-plan.md)).
- Regional sources (step 5) are defined in the settings (`regional.sources`); see [regional sources](regional-sources.md). After pulling a version that adds a command, run `bash tools/install-shortcuts.sh` again for its shortcut.
- Sessions are `sub-X_ses-Y` in `hemoProc/derivatives/hemostat`; each one's ASE run is the `ase_run` column of `sessions.tsv` ([sessions](sessions.md)).

## Quick tests on the laptop

`hemolocal run <script> ...` runs a command on a disposable copy of the test subject in `~/hemo_local`, refreshed from the cluster (see [asesync](asesync.md), Local working copy). Nothing there is kept; real runs go through the cluster.
