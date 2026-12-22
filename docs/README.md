# Documentation

| page | read it for |
|---|---|
| [quickstart.md](quickstart.md) | **start here:** requirements, setup (shortcuts, mirror), a typical round from preprocessing to group statistics |
| [pipeline.md](pipeline.md) | how the pipeline works: diagrams of preprocessing and fitting, frame / regime layout, signal model, optional corrections, quality criteria |
| [settings.md](settings.md) | every config key with its default and meaning, and how to override it |
| [regional-sources.md](regional-sources.md) | other per-subject regional data (NCRC coupling, …) in the group analysis: defining a source, `hemoRegionStats.sh`, measures and regional covariates in group statistics |
| [derived-measures.md](derived-measures.md) | measures computed from others per subject and region (OEF × CBF): `group.derived`, `hemoGroupStats --listMeasures`, records |
| [architecture-plan.md](architecture-plan.md) | **hemostat** (2026-12-17, branch `hemostat`): restructuring into a multi-modality pipeline: BIDS, sessions, anatomy stage, stages by name, ASL; branches and safety for main |
| [unpack.md](unpack.md) | Raw DICOM sessions (unsorted files) into one folder per series with FreeSurfer's `dcmunpack`: the `unpack` stage, `hemoUnpack.py`, before `convert` |
| [recon.md](recon.md) | FreeSurfer recons for new sessions: the `recon` stage (`recon-all` and `segmentBS.sh`, `hemoRecon.py`), between `convert` and `anat` |
| [bids-convert.md](bids-convert.md) | DICOM to BIDS (branch `hemostat`, step B): `hemoConvert.py`, the rules in `convert.rules`, what a session becomes, records, warnings and placeholders |
| [asl.md](asl.md) | The ASL stage (branch `hemostat`): `hemoAsl.py`, every ASL run to CBF and arrival time with oxford_asl, from the BIDS files; outputs, settings, and the differences from the collaborators' processing |
| [anatomy.md](anatomy.md) | The anatomy stage (branch `hemostat`, step A1): `hemoAnat.py`, the FreeSurfer anatomy in the BIDS derivatives, the recon link, the raw T1 trace, BIDS-URI records |
| [sessions.md](sessions.md) | Sessions on the BIDS layout (step A2): IDs `sub-X_ses-Y`, folders in `hemoProc/derivatives/hemostat`, the ASE run choice (`ase_run` in `sessions.tsv`), covariates and exclusion for group statistics |
| [cbf-plan.md](cbf-plan.md) | CBF and CBF × OEF (draft): the `asl` regional source, what group runs still need, voxel maps later |
| [cbf-sequence-comparison.md](cbf-sequence-comparison.md) | pCASL against PASL CBF (2026-12-15): different units and GM/WM contrast; not to be pooled yet |
| [outputs.md](outputs.md) | every file written by preprocessing, a fit run, painting and group statistics, including the ROI table columns |
| [slurm.md](slurm.md) | running preprocessing, fitting and calibration sweeps on the MLSC SLURM cluster (`hemoSubmit.sh <stage>`): one job per session (sweeps: per condition), run folders, settings, timing |
| [fsleyes.md](fsleyes.md) | viewing sessions and fit runs in FSLeyes (`fsleyes_hemo` plugin, `hemoView.sh`): install, the ASE plot, panels, presets, placeholders; decisions made while building it |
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

See [quickstart.md](quickstart.md).
