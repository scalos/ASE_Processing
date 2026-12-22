# Running the pipeline on the MLSC cluster (SLURM)

`bin/hemoSubmit.sh <stage>` runs a stage of the pipeline on the Martinos MLSC cluster, with one job per session, so a cohort run takes about as long as its slowest session plus the queue wait. Calibration sweeps run with one job per condition ([Sweeps](#sweeps)), so a sweep takes about as long as one condition over the cohort. Cluster guide: https://it.martinos.org/mlsc-cluster/

## Stages

`bash bin/hemoSubmit.sh stages` lists them (`lib/hemoStages.py` defines them):

| stage | script (one task per) | needs, checked before submitting | final job also |
|---|---|---|---|
| `unpack` | `hemoUnpack.sh run` (raw session) | the session folder is raw: files, no series folders yet ([unpack.md](unpack.md)) | |
| `convert` | `hemoConvert.sh run --noTables` (DICOM session) | the session's DICOM folder | `hemoConvert.sh tables` (participants.tsv, sessions.tsv, dataset files) |
| `recon` | `hemoRecon.sh run` (session) | `convert`, a T1 of `recon.t1`, and no recon (nor attempt) yet ([recon.md](recon.md)) | |
| `anat` | `hemoAnat.sh run` (session) | `recon`: the session's `sourcedata/.../convert.json` and its recon (`anatomy.fsRecon`, with `mri/`) | |
| `asl` | `hemoAsl.sh run` (session with an ASL run; others are left out) | `anat`: its outputs current | |
| `ase.preprocess` | `asePreProcess.sh` (session) | `anat`: its outputs current | the cohort motion figure |
| `ase.fit` | `aseFit.sh` (session) | `ase.preprocess`: header and processed echoes, segmentations and quality masks current | |
| `validate` | `hemoConvert.sh validate` (one task: the whole dataset; no `--sessions`) | | |
| `ase.sweep` | `aseSweep.sh --only` (condition) | | collects the metrics |

- **Sessions:** `--sessions` takes `sub-X_ses-Y` or source IDs (`bch046_250816`), comma-separated; without it, every session: for `unpack` every raw session (`unpack.rawDir`), for `convert` every DICOM session with series folders (`convert.dicomDir`), otherwise every session of the BIDS dataset (`paths.dataList`'s with one). `unpack` and `convert` name their tasks by source ID, the others by `sub-X_ses-Y`.
- **Prerequisites:** a session whose earlier stage is missing or out of date stops the submission, with the reason per session; nothing is submitted. `--skipNotReady` submits the ready ones and lists the others; `--noCheck` skips the check (the stage's own script still checks what it needs). Earlier stages are never submitted for you.
- **MATLAB:** only the ASE stages use it: `convert` and `anat` need no build, compile job or license.
- **Run logs:** `<paths.logDir>/<log>_<timestamp>.txt` as the scripts write them (`prepASE_failures`, `fitASE_failures`; the new stages `convert_failures`, `anat_failures`), so `--retry <run log>` resubmits what it does not list as completed.
- **Options after `--`** go to the stage's script (`-- --overwrite` for `convert` and `anat`). The script sets the session option, `--config`, `--allSubjDir` and the run log itself (and `--noTables` for `convert`).
- Until 2026-12-18 this was `aseSubmit.sh preprocess | fit | sweep --subjects ...`.

## Setup

- **Login:** `ssh mlsc` (host `mlsc.nmr.mgh.harvard.edu`). Your Slurm account is shown by `sshare -U -u $USER`; the lab's is `yen`.
- **Code:** the cluster checkout is `/autofs/space/guasha_004/users/crbc/yen/hemostat` (`git pull` there). `ASE_Processing` beside it is the pre-hemostat code for the old `ase/` tree, kept as it is (not pulled: the current code does not run on that tree). Commit before submitting: the jobs run a snapshot of the checkout's HEAD.
- **Data:** compute nodes see `/autofs/space/guasha_004` (checked 2026-12-02), along with AFNI 26.0.10, `dcm2niix`, FreeSurfer, `matlab` and `mcc`.
- **Settings:** the `slurm` section of the settings (defaults in `config/schema.json`, this study's account, partitions and MATLAB in `config/study.json`). Each run gets the merged settings as `<run>/config.json`, which every job reads:

| key | default | meaning |
|---|---|---|
| `account`, `partition` | `yen`, `basic,pubcpu` | Slurm account and partition(s) (`basic`: CPU nodes, 24 cores and 373 GB each; `pubcpu`: the public CPU node leo, 48 cores, used when basic has no room); a comma list lets each job start in the first that can run it ([Partitions](#partitions)); `--partition` for one run |
| `runRoot` | `slurm` | run folders go to `<allSubjDir>/<runRoot>/` |
| `mailType` | `END` | mail from the final job: `END`, `FAIL`, `ALL` or `NONE` (`--mail` for one run) |
| `compiled` | `auto` | `auto`: the MATLAB steps run as a compiled build (no license); `no`: MATLAB itself (`--compiled` for one run) |
| `matlabRoot` | `/usr/pubsw/common/matlab/26.1` | the MATLAB that compiles the build and runs it (one version for both) |
| `binRoot` | `slurm/bin` | compiled builds go to `<allSubjDir>/<binRoot>/<MATLAB code version>_<MATLAB version>/` |
| `maxConcurrent` | 0 | compiled, or a stage without MATLAB: tasks running at once (0: no limit) |
| `maxMatlabJobs` | 5 | not compiled: tasks running at once (MLSC allows 5 licensed MATLAB jobs per user) |
| `matlabLicense` | `matlab:1` | not compiled: `--license` of every job that runs MATLAB |
| `convert.*`, `anat.*` (`cpus`, `mem`, `time`) | 1, `4G`, 30 min | per session (a conversion about 50 s, the anatomy stage about 35 s); `--cpus`, `--mem`, `--time` for one run |
| `recon.*` | 4, `8G`, 1 day | per session; the cores are recon-all's threads |
| `unpack.*` | 1, `2G`, 3 h | per raw session (dcmunpack's scan: about 30 min for 1700 files) |
| `asl.*` | 2, `8G`, 3 h | per session ([asl.md](asl.md); a PASL run took 7 min on a laptop) |
| `asePreprocess.*` | see below | per session |
| `aseFit.*` | 1, `8G`, 1 h | per session, fitting (a full diagnostic fit peaked at 6.2 GB; one core: see [Cores per task](#cores-per-task)) |
| `aseSweep.*` | 1, `8G`, 3 h | per sweep unit (one condition, all its sessions one after another) |
| `aseSweepSets.*` | 2, `8G`, 1 h | per session, a motion sweep's image-sets stage (a corrected set: about 2.5 min) |
| `aseSweepFinish.*` | 2, `16G`, 2 h | a sweep's final job, which collects the metrics (6 conditions of the cohort: 8 min) |
| `finish.cpus`, `finish.mem`, `finish.time` | 1, `4G`, 30 min | the final job |
| `compile.cpus`, `compile.mem`, `compile.time` | 2, `8G`, 30 min | the compile job |

## Conversion and anatomy

```bash
bash bin/hemoSubmit.sh convert --sessions bch006_241028,bch014_241029 -- --overwrite
bash bin/hemoSubmit.sh anat --sessions bch006_241028,bch014_241029 -- --overwrite
bash bin/hemoAnat.sh check --sessions bch006_241028,bch014_241029      # on the login node: current, and the raw T1 traced
```

Each task converts (or runs the anatomy stage for) one session with the run's code snapshot. `convert` writes the dataset's tables once, in its final job, so tasks never write `participants.tsv` / `sessions.tsv` at the same time; a single session can still be converted on the login node with `hemoConvert.sh run` ([bids-convert.md](bids-convert.md)). These scripts write no status file of their own: a task's status comes from the script's exit code, the failure reason from the last failing line of its log.

## Preprocessing

On the MLSC login node, from the checkout:

```bash
bash bin/hemoSubmit.sh ase.preprocess --dryRun                          # make the run folder, show the jobs
bash bin/hemoSubmit.sh ase.preprocess -- --set motionQC=true            # every session of the BIDS dataset (or paths.dataList's)
bash bin/hemoSubmit.sh ase.preprocess --sessions sub-bch046_ses-250816,sub-mdh198_ses-250412
bash bin/hemoSubmit.sh status                                           # the latest run (or: status <run>)
bash bin/hemoSubmit.sh status --follow                                  # shown again every 30 s until the run has ended (--interval <s>)
bash bin/hemoSubmit.sh ase.preprocess --retry <allSubjDir>/logs/prepASE_failures_<run>.txt   # what did not complete
```

Before anything is made or submitted, every session is checked: it must be a session of the dataset, and its prerequisites must be current ([Stages](#stages)). If one is missing, nothing is submitted and the sessions are listed with the reason. `--mem` and `--time` are checked for SLURM's formats as well.

Everything after `--` goes to `asePreProcess.sh` (`--set key=value`, `--regenMotion`, …). The script sets `--singleSubjID`, `--allSubjDir`, `--config` and the run log itself.

A run:

1. makes a **run folder** `<allSubjDir>/slurm/<timestamp>_<stage>/` (`..._ase.preprocess/`) holding:
   - `subjects.txt`, `options.txt`;
   - `code/` with `COMMIT` (branch, commit, uncommitted changes left out);
   - `config.json`, the job scripts `prep_array.sbatch` and `finish.sbatch`;
   - `logs/<subject>.log` (each subject's full output);
   - `status/<subject>.txt` (completed, or the failure reasons);
   - `summary.txt`.
2. submits a **job array**, one task per subject, at most `maxMatlabJobs` at once;
3. submits a **final job** that starts once every task has ended, whatever the outcome. It:
   - draws the cohort motion figure (`asePreProcess.sh --cohortOnly`);
   - writes the usual run log `<paths.logDir>/prepASE_failures_<timestamp>.txt` (default `<allSubjDir>/logs`; before 2026-12-14 `<allSubjDir>` itself), so `--retry`, and `--retryFromFile` locally, work as before;
   - writes `summary.txt`: per subject the outcome (done, failed, or ended early: killed for time or memory), time and memory, from `sacct`;
   - is the job SLURM mails about.

The subject outputs go to the subject folders as usual. The run folders sit inside the mirror, so `asesync slurm` brings the summaries and logs to the Mac.

Inside the jobs, AFNI uses the job's cores (`OMP_NUM_THREADS`), and MATLAB runs single-threaded on one core.

## Fitting

```bash
bash bin/hemoSubmit.sh ase.fit -- --tag init --fit normErr=false    # every session, aseFit.sh options after --
bash bin/hemoSubmit.sh ase.fit --sessions bch046_250816 -- --tag test
bash bin/hemoSubmit.sh ase.fit --retry <allSubjDir>/logs/fitASE_failures_<run>.txt -- --tag init
```

The same machinery as preprocessing:
- a run folder `<allSubjDir>/slurm/<timestamp>_ase.fit/`;
- one task per subject (`aseFit.sh --singleSubjID`), running the compiled build;
- a final job that merges the run log `fitASE_failures_<timestamp>.txt` and writes `summary.txt`, with no cohort figure.

Each subject's fit lands in its own `fits/<timestamp>[_<tag>]/` as usual; the timestamps differ between subjects by when each task started. A session whose segmentations or quality masks are not current is not submitted ([Stages](#stages)); `aseFit.sh` also skips one itself (provenance; `--noCheck`, and `--allowStale` after `--`, fit anyway).

`aseFit.sh` hands every MATLAB fit to `hemoMatlab('fit', <jobs.json>)` (`matlab/entry/hemoMatlab.m`), in one MATLAB session or one compiled process for all its subjects. Checked on bch046: the MATLAB and compiled fits gave byte-identical maps and ROI tables.

## Sweeps

```bash
bash bin/hemoSubmit.sh ase.sweep --spec calibration/sweeps/<name>.json --dryRun    # plan it, show the units and jobs
bash bin/hemoSubmit.sh ase.sweep --spec calibration/sweeps/<name>.json            # submit
bash bin/hemoSubmit.sh ase.sweep --spec calibration/sweeps/<name>.json --only correct,anlab --noCollect
bash bin/hemoSubmit.sh status --follow                                        # the latest run, refreshed until it has ended
bash bin/aseSweep.sh --status <name>                                         # the sweep's own progress table
```

A unit is one condition of the sweep, fitted for every subject of the spec ([calibration-sweep-plan.md](calibration-sweep-plan.md)). A run:

1. **plans the sweep on the login node.** The run's code snapshot runs `aseSweep.sh --spec <file> --dryRun` with the compiled build (seconds, no MATLAB license): it writes the plan into `<allSubjDir>/sweeps/<name>/` as a local run would, and the run folder `<allSubjDir>/slurm/<timestamp>_ase.sweep/` gets `units.txt` (one line per unit), `sweep.txt` (the sweep folder and spec), `spec.json` and `logs/plan.log`.
   - **No build yet** for this version of the MATLAB code: the command submits the compile job and waits for it (`sbatch --wait`, a few minutes; the waiting uses no CPU), then plans and submits. The array's size comes from the plan, and planning needs the build, so this is the one step that cannot be left to a SLURM dependency. If the compile fails, the end of `logs/compile.out` is shown and nothing else is submitted. Ctrl-C stops waiting (the compile job goes on: submit again once it has completed). `--noWait` submits only the compile job and stops, as before 2026-12-03.
   - With `--compiled no`, planning starts MATLAB on the login node.
2. **motion sweeps:** submits an **image-sets array, one task per subject** (`aseSweep.sh --sweepDir <sweep> --prepSets <subject>`): the subject's motion decisions for every unit, its corrected and / or raw image set, built once, and the links each unit's fit reads. Subjects in `set_subjects.txt`, logs in `logs/sets_<subject>.log`.
3. submits a **job array, one task per unit**, which starts after the image-sets array has ended, whatever its outcome (a subject whose sets task failed is prepared again by its units): `aseSweep.sh --sweepDir <sweep> --only <unit>`, which fits all the unit's subjects in one compiled process. Its output goes to `logs/<unit>.log`; the sweep keeps its own logs and status files as before.
4. submits a **final job** after every task: it writes the sweep's `manifest.tsv`, collects the metrics (`aseSweep.sh --status <sweep> --collect`, `logs/collect.log`; skipped with `--noCollect`), and writes `summary.txt` per unit (done, partial: subjects left, or ended early; fitted, left, time and memory from `sacct`).

**Image sets.** In motion sweeps, every unit of a subject uses the same image set (corrected or raw), built once. Building a corrected set takes about 2.5 min per subject on the cluster; in the first stage 1 run (2026-12-03) each unit built its subjects' sets before fitting, mostly one after another, so a corrected unit took about 1 h against 22 min for one without correction. Since then the image-sets stage builds them all in parallel first (a few minutes), and the units only fit. Locally (`aseSweep.sh --spec`) the units still build them as they go. When units do build (a local run, or a sets task that failed), a unit that needs a set another unit is building waits for it (a lock in the session's `sweeps/<name>/`; a lock older than 30 min is treated as left behind), and each unit starts at a different subject, so the cohort's sets are built in parallel. Checked on two copies of bch046: two units at once each built one subject's set and used the other's; with one subject, one unit waited for the other's build.

**One runner per unit.** Each unit has a lock (`sweeps/<name>/units/<unit>.lock`) that records the runner's node, process and SLURM job. A unit whose lock is held is skipped, unless the holder has ended: its SLURM job is no longer running (`squeue`, which works from any node), or, without a job, its process on the same node has ended. A task killed outright (out of memory, node failure) therefore doesn't block the unit when the sweep is submitted again. When the holder can't be checked (no job recorded and another node, or SLURM not answering), the unit is skipped and the log names the lock to remove by hand. `aseSweep.sh --status` shows such units as `stopped`.

**Watching a sweep.** Until the final job has written `summary.txt`, `hemoSubmit.sh status` also shows the sweep's own progress table (per unit: state, subjects done, start, expected end and measured time per subject; the last running unit's end; units not started yet) and the last lines of `sweep.log`. Times are measured from the running units as they go ([calibration-sweep-plan.md](calibration-sweep-plan.md#progress-and-timing)). With `--follow` it refreshes every 30 s (`--interval <s>`) and stops when the final job has ended; Ctrl-C stops watching without touching the jobs.

**Again.** A sweep submitted again (same spec) fits only the subjects without a completed run of each unit, so it serves as the retry; units with nothing left end in seconds. `--sessions` and `--retry` are not used for sweeps. Options after `--` go to `aseSweep.sh` (e.g. `--aseSubjDir`); `--spec`, `--only`, `--dryRun` belong before it.

**Expected time:** a stage-1-like motion sweep (6 units, 23 subjects): the image sets a few minutes, then each unit about 23 min (about 1 min per subject, as `noMC` took), plus the queue wait and the collection (about 15 min: pairwise comparison sets score the reference once per condition).

Stage 3's `calibrateQuality` runs after the sweep, as before.

## Partitions

`--partition` (or `slurm.partition`) takes one partition or a comma list; with a list, SLURM starts each job in the first listed partition that can run it, so tasks spread over them when `basic` is busy:

```bash
bash bin/hemoSubmit.sh ase.sweep --spec <spec> --partition basic,pubcpu
bash bin/hemoSubmit.sh ase.sweep --spec <spec> --partition basic,pubcpu,rtx8000   # GPU nodes' cores too: see below
```

From the MLSC guide (2026-12-03): `pubcpu` is the donated public node "leo" (48 cores, about 16 GB per core, no GPU). The GPU partitions (`rtx6000`, `rtx8000`, `dgx-a100`) also run CPU-only jobs, but the etiquette page asks to "generally, submit CPU-only jobs to the basic partition. If you have good reason to deviate from this guideline, adjust your usage to cluster load": GPU jobs need the cores next to each GPU (about 3 per GPU on rtx8000, 4 on rtx6000, 16 on dgx-a100), and CPU jobs holding them leave GPUs idle. The default is therefore `basic,pubcpu` (since 2026-12-03); adding a GPU partition is a choice per run (`--partition basic,pubcpu,rtx8000`), and `--partition basic` keeps a run off `pubcpu`. The `yen` account may use `pubcpu` (checked 2026-12-03 with `sbatch --test-only -p pubcpu -A yen --mem=1G --time=00:05:00 --wrap true`: it would start on leo; MLSC refuses any job without memory and time, and `--test-only` submits nothing).

**Moving pending tasks** of a submitted run (`hemoSubmit.sh move`): the run folder knows the array job and which task is which unit or subject, so tasks are named, not numbered. Only pending tasks move (`scontrol update`); running and finished ones are reported and left alone. Each move is added to the run's `moves.txt`, and `summary.txt` shows where each task actually ran (`partition` column, from `sacct`).

```bash
bash bin/hemoSubmit.sh move --partition basic,pubcpu --dryRun              # every pending task of the latest run: what would move
bash bin/hemoSubmit.sh move <run> --only anlab --partition basic,pubcpu    # one unit (or subjects: --only mdh198_250412,...)
```

Tasks are not moved automatically: which partitions to use, the GPU ones in particular, stays a decision per run.

**What `status` shows.** Per task: where it runs (partition, node, time so far) and, for pending tasks, why they wait, with the `move` command when moving could help. Below, the load of every partition (`sinfo`: CPUs in use / total, idle CPUs, nodes; `squeue`: pending jobs of all users, a job listed for several partitions counted in each), this run's partitions marked `*`. Pending reasons: `Resources` (no node with room: more partitions help), `Priority` (other jobs are ahead, e.g. by fairshare, which MLSC counts per group account: more partitions help only where those jobs are not queued), `Dependency` (waiting for the compile job or the array).

## Cores per task

What other users feel is the cores a run holds, not the number of its tasks, so a task should ask for the cores it uses. The fit is mostly single-threaded: on a laptop (2026-12-03), two subjects took 37 s with one MATLAB thread, 30 s with two (1.23 times faster) and 27 s with four (1.37). Thirty cores as one-core tasks therefore finish a fit run or a sweep about 1.6 times sooner than as two-core tasks, at the same load. Fits and sweep units use one core since then. Preprocessing keeps four: its registration and resampling (AFNI) use them (1195 s → 828 s), and a subject's wait matters there; the image-sets stage keeps two for the same reason.

## Sharing the partitions: an adaptive cap

```bash
bash bin/hemoSubmit.sh status --follow --keepIdle 25%      # [--minTasks 4] [--maxTasks <n>]
```

While it watches, `status --follow` sets the run's cap on tasks running at once (SLURM's `ArrayTaskThrottle`, changed with `scontrol update`) at every update so that about 25% of its partitions' CPUs stay idle: running tasks + (idle CPUs − 25% of the partitions' CPUs) / cores per task, between `--minTasks` (4, so the run always moves) and `--maxTasks` (all its tasks). Only the run's own partitions count (with `basic,pubcpu`: their 768 CPUs; the GPU partitions are ignored). By default other users' waiting jobs do not stop it growing: SLURM's priorities decide who goes first, and the idle cores a waiting job cannot use (it needs a whole node, or more memory) are what small one-core tasks fill (backfill). `--yield` holds the cap while other users' jobs wait in those partitions for `Resources` or `Priority` (jobs held for other reasons, e.g. dependencies or their own group limits, do not count). The cap is printed with its details on separate lines: the partitions (CPUs, idle), the reserve in CPUs, the room above it (in CPUs and in tasks of the array's cores), the array (running, pending) and other users' jobs waiting for resources. A cap only holds back pending tasks: when every task of the array has started, SLURM keeps no pending record of it and refuses an update, so none is tried ("Cap: not needed now"); a refused update shows SLURM's message. (Before 2026-12-03 it always yielded, to any pending job, and read SLURM's "no cap", `ArrayTaskThrottle=0`, as 0: on a busy cluster the cap fell to the minimum and stayed there.) A lower cap stops no running task; it only holds new ones back. It acts on the image-sets array while that runs, then on the units' (or subjects') array; every change goes to the run's `cap.txt`. It only works while the watcher runs (keep the terminal open, or use `tmux`). When it stops, SLURM keeps each array's last cap; the watcher only ever sets the array that is active, so an array that has not started yet (the units, while the image sets run) keeps the cap it was submitted with (none, unless `slurm.maxConcurrent`). Every update therefore ends with "if the watcher stops, the caps stay:" and each array's cap as SLURM holds it then, also when nothing needs capping. Our pending tasks hold nothing; SLURM itself shares the cluster by group fairshare, so the cap is a courtesy on top of that.

## Resources and timing

bch046 on a `basic` node, base rebuilt from the middle spin echo (stages 5–9), 2026-12-02:

| part | 1 core | 4 cores |
|---|---|---|
| registration to the anatomy (3dAllineate, `lpa+`, two passes) | 1195 s | 828 s |
| motion: anchors, decision, QC images, report; segmentations; quality masks | 468 s | 170 s |
| total | 1663 s (27.7 min) | 998 s (16.6 min) |
| peak memory | 3.7 GB | 2.1 GB |

So the defaults are 4 cores, 8 GB and 1 hour per subject. The registration scales poorly with cores and is the bulk of a rerun that rebuilds the base; reruns that skip it (e.g. only the motion stage) take about 3 minutes.

**With MATLAB itself (`--compiled no`) the MATLAB limit sets the wall time.** At most 5 tasks run at once, and SLURM holds each task's MATLAB license for the whole task, including the registration. The 23 subjects therefore run in 5 rounds, about 85 minutes for a base rebuild, instead of about 17 minutes with all subjects at once. The compiled build (the default) removes that limit.

## Compiled MATLAB

The pipeline's MATLAB steps (motion decision, motion report, cohort figure) go through one entry point, `matlab/entry/hemoMatlab.m`, with JSON arguments. `bin/hemoCompile.sh` compiles it with `mcc` into one program. The program needs no MATLAB license, which MLSC asks for non-interactive jobs ("in practice all non-interactive jobs using MATLAB should be compiled").

- **When it builds:** a build is made once per version of the MATLAB code (the git tree of `matlab/`) and MATLAB release. Changes to the bash scripts don't need one.
  - When a run's code has no build, `hemoSubmit.sh` first submits a compile job: a few minutes, and one of the site's 2 MATLAB Compiler licenses.
  - The array waits for that job; if the compile fails, SLURM cancels the tasks and `summary.txt` says so.
  - Two runs building the same version at once keep the first finished build.
- **Running it:** the tasks call `<build>/run_hemoMatlab.sh <matlabRoot> <entry> <args.json>`. Its cache (`MCR_CACHE_ROOT`) goes to a new folder under `TMPDIR` for each call, removed afterwards, so parallel jobs don't share one in the home folder. MLSC sets `TMPDIR=/scratch/$SLURM_JOBID` in every job (the node's local scratch, removed when the job ends; MLSC asks for it instead of `/tmp`). Outside a job, e.g. a sweep planned on the login node, `TMPDIR` is unset and the folder is made in `/tmp`, then removed. Every other temporary file of the pipeline also goes through `mktemp` / `TMPDIR`.
- **Using it outside `hemoSubmit.sh`:** `asePreProcess.sh --set matlabCompiled=<build> --set matlabRuntime=<matlabRoot>`. Without them it starts MATLAB as before.
- **Startup files:** `mcc` builds in the user's `startup.m`. At Martinos that file adds FreeSurfer's MATLAB folders when `FREESURFER_HOME` / `FSFAST_HOME` are set, so both are unset while compiling and running.
- **Files `mcc` misses:** `hemoCompile.sh` adds MATLAB files that the dependency analysis does not find, when the MATLAB in use has them. R2026a: `niftiinfo` → `affine3d` calls GPU Coder's `coder.gpu.internal.isGpuEnabled` (a `.p` file), and a build without it fails with `undefinedVarOrClass`. The build's version includes `hemoCompile.sh`, so a changed recipe gets a new build.
- **Checked on the Mac (R2025b):** the compiled motion decision equals the one from MATLAB in all 30 recorded fields, the report is byte-for-byte the same size, and the cohort figure is made. On macOS the compiled program needs a Java runtime.

## Trial run (2026-12-02)

Copies of bch046, bch044 and mdh198 in `ase_slurm_test/trial/`, plus one made-up subject, run with `--set motionQC=true --set motionReportFullReg=true` on the config's motion settings (always correct, nothing excluded):

- **First submission:**
  - the compile job (28 s) and the dependencies worked;
  - the made-up subject was skipped and reported;
  - the bases were rebuilt from frame 45 and registered (about 18 min per subject).
  - The compiled motion decision failed in all three subjects: R2026a needed GPU Coder's `isGpuEnabled` in the build, which is now added.
- **Second submission:**
  - a new build;
  - all three subjects done in 10.7–11.8 min each, in parallel, with 1.1 GB peak memory: the motion stage with both every-frame registrations, but not the base registrations, which the first submission had done;
  - decision `correct` with nothing excluded, base frame 45, 8 QC images, the "after correction" curves;
  - the cohort figure, `summary.txt` and the merged run log.

## Not yet

- Nothing open. Sweeps have run on the cluster (stages 1, 1b, 2026-12-03; 1c running); the sweep figure renders correctly from the compiled build there (stage 1).

Tests: `python3 tests/test_aseSweepLock.py` (the unit lock, with a fake `squeue`) and `python3 tests/test_hemoSubmit.py`, with a fake `sbatch`/`sacct` and a stub pipeline; no cluster needed.
