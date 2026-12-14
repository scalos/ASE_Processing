# Documentation

| page | read it for |
|---|---|
| [pipeline.md](pipeline.md) | how the pipeline works: diagrams of preprocessing and fitting, frame / regime layout, signal model, optional corrections, quality criteria |
| [settings.md](settings.md) | every config key with its default and meaning, and how to override it |
| [outputs.md](outputs.md) | every file written by preprocessing, a fit run, painting and group statistics, including the ROI table columns |
| [slurm.md](slurm.md) | running preprocessing, fitting and calibration sweeps on the MLSC SLURM cluster (`aseSubmit.sh`): one job per subject (sweeps: per condition), run folders, settings, timing |
| [fsleyes.md](fsleyes.md) | viewing sessions and fit runs in FSLeyes (`fsleyes_ase` plugin, `aseView.sh`): install, the ASE plot, panels, presets, placeholders; decisions made while building it |
| [asesync.md](asesync.md) | the local mirror of the cluster data (`asesync`, `asepull`, `asestatus`, `asefree`): setup, commands, settings; design in [asesync-cluster-mirror-plan.md](asesync-cluster-mirror-plan.md) |
| [decisions.md](decisions.md) | method decisions (what changed, when, and why) and open questions |
| [anat-route-report.md](anat-route-report.md) | proposal with evidence: take the anatomy from the FreeSurfer recon instead of the BOLD pipeline's `session_afni_nortc` (one-subject comparison, figures, decisions needed) |
| [calibration-sweep-plan.md](calibration-sweep-plan.md) | the cohort calibration (planning): sweeping motion, z-shim and quality settings in three stages, metrics, sweep tooling, cleanup, compute |
| [calibration-metrics.md](calibration-metrics.md) | definitions of every calibration metric: common frame set, regions (with label codes), residuals, repetition mismatch, Gz agreement, context metrics, paired comparisons, stage 3 statistics and thresholds, the motion comparison report |
| [roi-vs-voxel-report.md](roi-vs-voxel-report.md) | ROI fit vs voxel median as regional summaries: observations on three subjects, hypotheses for each parameter's bias, what can and cannot be concluded about physiology, how to settle it, interim recommendation |
| [calibration-plan.md](calibration-plan.md) | the earlier calibration plan, superseded by the sweep plan; kept for its decisions and log |
| [quality-mask-plan.md](quality-mask-plan.md) | the original work order (action plan) for the November 2026 quality-mask build |
| [motion-correction-plan.md](motion-correction-plan.md) | echo-1 motion estimates follow the τ-dependent ASE contrast: chosen approach (short-τ anchor frames, threshold decision), the bch046 check, the per-subject and cohort reports, the An's-lab jump rule, the first cohort results and the three-subject correction on / off comparison (2026-12-01) |
| [quality-mask-report.md](quality-mask-report.md) | detailed lab log of the November 2026 quality-mask work and review: all numbers, simulations and checks behind decisions.md |
| `../AnLab_Comp/results/report.md` | comparison with the AnLab pipeline on the same subject |

## Quick start

```bash
# 1. preprocess (convert, header, anatomy, registration, brain mask, motion correction, segmentations, quality masks)
bash bin/asePreProcess.sh --singleSubjID <id>          # or all subjects in datalist_ase

# 2. fit (settings: config/schema.json < config/study.json < --set / --fit; docs/settings.md)
bash bin/aseFit.sh --singleSubjID <id>
bash bin/aseFit.sh --singleSubjID <id> --fit dBCorr=true --fit 'quality={"enabled":true}'

# 3. look at a run (FSLeyes with the fsleyes_ase plugin, docs/fsleyes.md)
bash bin/aseView.sh <subject>/session_ase/fits/<run>        # that fit run, "Fit review" preset
bash bin/aseView.sh <subject> --preset "Z-shim" --run <tag>   # or without --run: FSLeyes asks which run

# calibration sweep: one tagged fit run per condition and subject (docs/calibration-sweep-plan.md)
bash bin/aseSweep.sh --spec calibration/sweeps/<name>.json --dryRun   # plan, estimate the time
bash bin/aseSweep.sh --spec calibration/sweeps/<name>.json            # run (rerunnable)
bash bin/aseSubmit.sh sweep --spec calibration/sweeps/<name>.json     # or on SLURM, one job per condition (docs/slurm.md)
bash bin/aseSweep.sh --status <name>                                  # progress, from another terminal
bash bin/aseSweep.sh --status <name> --collect                        # metrics, summaries, figure (<sweep>/metrics)
bash bin/aseManageSessions.sh --sweep <name>                          # what removing a sweep would free (add --delete)
bash bin/aseManageSessions.sh --sweep <name> --keepRuns               # only its session files (sweeps/<name>/ per subject); fit runs kept
bash bin/aseManageSessions.sh --legacy                                # the old afni route's anatomy files (anat_fs_*_al*): what removing them frees
bash bin/aseManageSessions.sh --migrate                               # sessions in the old flat layout: what moving them into subfolders does (add --apply; docs/outputs.md)

# 4. group statistics per ROI (subjects from cov_table_ase), painted onto a template
bash bin/aseFit.sh --tag calib1                          # tag the runs to use
bash bin/aseGroupStats.sh --fitTag calib1 --select group=ctrl,mdt --covariates age,sex --categorical sex \
    --paint                                                    # MDH templates and LUT by default
bash bin/aseView.sh <allSubjDir>/group_stats/<run>       # maps, t where p < 0.05, regions panel
```

Each fit run writes `config_resolved.json`, so every result can be traced to its exact settings.

## Code layout

| folder | what is in it |
|---|---|
| `bin/` | the commands you run: `asePreProcess.sh`, `aseFit.sh`, `aseSweep.sh`, `aseGroupStats.sh`, `paintStats.sh`, `aseSubmit.sh`, `aseManageSessions.sh`, `aseView.sh`, `aseCompile.sh` |
| `lib/` | what the commands call, never run directly: the settings loader (`aseConfig.py`, `aseConfigLib.sh`), provenance and sidecars (`aseProvenance.py`, `aseSidecars.py`), DICOM comment decoders (`scanners/`) |
| `config/` | `schema.json` (every setting and its default) and `study.json` (this study) |
| `matlab/` | all MATLAB code, by role: `entry/` (what bash and the compiled build call), `fit/`, `quality/`, `preproc/`, `rois/`, `group/`, `sweeps/` (with `metrics/`), `io/` (NIfTI reading and writing, small helpers). Add it with `addpath(genpath('matlab'))` |
| `tools/asesync/` | the local mirror of the cluster data (`asesync`, `asepull`, `aselocal`); optional |
| `fsleyes_ase/` | the FSLeyes plugin |
| `Scripts/` | one-off analyses and figures for reports |
| `calibration/`, `tests/`, `docs/` | calibration specs and lookup tables, tests, documentation |

## Tests

```matlab
addpath(genpath('matlab'));
runtests('tests')
```

## Figures drawn on the cluster

Report figures (`motionReport.m`, `motionCohortReport.m` and any new ones) are drawn without a display on the cluster, and MATLAB's automatic layout there does not match a laptop. In November 2026 the same code gave a correct motion report locally (R2025b, macOS) but a broken one on the cluster (R2026a, Linux, NVIDIA GPU through Vulkan, no Helvetica). Markers were clipped, the `yyaxis` labels were cut off, a horizontal `ylabel` went missing, a `legend` did not appear, and keys spaced by measured text width overlapped. Switching the renderer to `painters` did not help.

When writing a figure that the pipeline draws:
- **Use plain elements at fixed positions:** `axes(f, 'Position', …)`, `plot`, `patch`, `image` and `text`. These rendered the same on both machines.
- **Avoid** `legend`, `yyaxis`, horizontal `ylabel`s (`'Rotation', 0`) and layout computed from a text object's measured size (`Extent`). Draw keys by hand from patches and text, with widths estimated from the label lengths and room for a wider font (see `keyGrid` in `motionReport.m`). A `tiledlayout` of simple axes (the parameter row of the motion report) has been fine.
- **Check one cluster render before running a cohort:** draw one subject's figure on the cluster and compare it with the local copy, e.g. `matlab -batch "addpath(genpath('matlab')); motionReport('<session_ase>')"`.
