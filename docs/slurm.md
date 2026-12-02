# Running the pipeline on the MLSC cluster (SLURM)

`BashFiles/aseSubmit.sh` runs preprocessing on the Martinos MLSC cluster, with one job per subject, so a cohort rerun takes about as long as its slowest subject plus the queue wait. Fitting and sweeps will follow the same pattern later. Cluster guide: https://it.martinos.org/mlsc-cluster/

## Setup

- **Login:** `ssh mlsc` (host `mlsc.nmr.mgh.harvard.edu`). Your Slurm account is shown by `sshare -U -u $USER`; the lab's is `yen`.
- **Code:** the cluster checkout is `/autofs/space/guasha_004/users/crbc/yen/ASE_Processing` (`git pull` there). Commit before submitting: the jobs run a snapshot of the checkout's HEAD.
- **Data:** compute nodes see `/autofs/space/guasha_004` (checked 2026-12-02), along with AFNI 26.0.10, `dcm2niix`, FreeSurfer, `matlab` and `mcc`.
- **Settings:** the `slurm` section of `BashFiles/ase_config.json`:

| key | default | meaning |
|---|---|---|
| `account`, `partition` | `yen`, `basic` | Slurm account and partition (`basic`: CPU nodes, 24 cores and 373 GB each) |
| `runRoot` | `slurm` | run folders go to `<allSubjDir>/<runRoot>/` |
| `mailType` | `END` | mail from the final job: `END`, `FAIL`, `ALL` or `NONE` (`--mail` for one run) |
| `maxMatlabJobs` | 5 | tasks running at once: every task starts MATLAB, and MLSC allows 5 licensed MATLAB jobs per user |
| `matlabLicense` | `matlab:1` | `--license` of every job that runs MATLAB |
| `prep.cpus`, `prep.mem`, `prep.time` | see below | per subject; `--cpus`, `--mem`, `--time` for one run |
| `finish.cpus`, `finish.mem`, `finish.time` | 1, `4G`, 30 min | the final job |

## Preprocessing

On the MLSC login node, from the checkout:

```bash
bash BashFiles/aseSubmit.sh preprocess --dryRun                          # make the run folder, show the jobs
bash BashFiles/aseSubmit.sh preprocess -- --set motionQC=true            # every subject of datalist_ase
bash BashFiles/aseSubmit.sh preprocess --subjects bch046_250816,mdh198_250412
bash BashFiles/aseSubmit.sh status                                       # the latest run (or: status <run>)
bash BashFiles/aseSubmit.sh preprocess --retry <allSubjDir>/prepASE_failures_<run>.txt   # what did not complete
```

Everything after `--` goes to `asePreProcess.sh` (`--set key=value`, `--regenMotion`, …). The script sets `--singleSubjID`, `--allSubjDir`, `--config` and the run log itself.

A run:

1. makes a **run folder** `<allSubjDir>/slurm/<timestamp>_prep/` holding:
   - `subjects.txt`, `options.txt`;
   - `code/` with `COMMIT` (branch, commit, uncommitted changes left out);
   - `config.json`, the job scripts `prep_array.sbatch` and `finish.sbatch`;
   - `logs/<subject>.log` (each subject's full output);
   - `status/<subject>.txt` (completed, or the failure reasons);
   - `summary.txt`.
2. submits a **job array**, one task per subject, at most `maxMatlabJobs` at once;
3. submits a **final job** that starts once every task has ended, whatever the outcome. It:
   - draws the cohort motion figure (`asePreProcess.sh --cohortOnly`);
   - writes the usual run log `<allSubjDir>/prepASE_failures_<timestamp>.txt`, so `--retry`, and `--retryFromFile` locally, work as before;
   - writes `summary.txt`: per subject the outcome (done, failed, or ended early: killed for time or memory), time and memory, from `sacct`;
   - is the job SLURM mails about.

The subject outputs go to the subject folders as usual. The run folders sit inside the mirror, so `asesync slurm` brings the summaries and logs to the Mac.

Inside the jobs, AFNI uses the job's cores (`OMP_NUM_THREADS`), and MATLAB runs single-threaded on one core.

## Resources and timing

bch046 on a `basic` node, base rebuilt from the middle spin echo (stages 5–9), 2026-12-02:

| part | 1 core | 4 cores |
|---|---|---|
| registration to the anatomy (3dAllineate, `lpa+`, two passes) | 1195 s | 828 s |
| motion: anchors, decision, QC images, report; segmentations; quality masks | 468 s | 170 s |
| total | 1663 s (27.7 min) | 998 s (16.6 min) |
| peak memory | 3.7 GB | 2.1 GB |

So the defaults are 4 cores, 8 GB and 1 hour per subject. The registration scales poorly with cores and is the bulk of a rerun that rebuilds the base; reruns that skip it (e.g. only the motion stage) take about 3 minutes.

**The MATLAB limit sets the wall time.** At most 5 tasks run at once, and SLURM holds each task's MATLAB license for the whole task, including the registration. The 23 subjects therefore run in 5 rounds, about 85 minutes for a base rebuild, instead of about 17 minutes with all subjects at once. Compiling the MATLAB steps removes that limit.

## Not yet

- **Compiled MATLAB:** every task now starts MATLAB, so at most 5 run at once. A compiled build (`mcc`, MATLAB Runtime R2026b) needs no license and lifts that limit. The MATLAB steps already go through one entry point, `CoreMatFiles/aseMatlab.m`, so only the build and its lookup are missing.
- **Fitting and sweeps** on SLURM.

Tests: `python3 Tests/test_aseSubmit.py`, with a fake `sbatch`/`sacct` and a stub pipeline; no cluster needed.
