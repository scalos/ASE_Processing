#!/bin/bash
# hemoSubmit.sh: run a pipeline stage on the MLSC SLURM cluster, one job per session (docs/slurm.md).
#
#   hemoSubmit.sh <stage> [options] [-- stage options]   submit a run of a stage (hemoSubmit.sh stages lists them):
#       unpack            raw DICOM sessions (unsorted files, as exported) into one folder per series (dcmunpack,
#                         hemoUnpack.sh), one raw session per task; every raw session by default
#       convert           DICOM to BIDS (hemoConvert.sh), one DICOM session per task; the final job writes the
#                         dataset files and participants.tsv / sessions.tsv (hemoConvert.sh tables)
#       recon             FreeSurfer recon-all and the brainstem substructures (hemoRecon.sh) on a converted
#                         session's T1, one session per task; needs convert; every session with a T1 and no recon
#       anat              the anatomy stage (hemoAnat.sh), one session per task; needs convert
#       validate          the BIDS validator on the whole dataset (hemoConvert.sh validate, with Deno), one task;
#                         its report: <paths.logDir>/bids_validation_<timestamp>.txt
#       ase.preprocess    ASE preprocessing (asePreProcess.sh); needs anat; the final job: cohort motion figure
#       ase.fit           ASE fits (aseFit.sh, e.g. -- --tag init); needs ase.preprocess
#       ase.sweep         a calibration sweep (aseSweep.sh) --spec <file>, one condition per task
#   hemoSubmit.sh stages                    the stages, their prerequisites and what they do
#   hemoSubmit.sh status [<run folder or name>] [--follow [--interval <s>] [--keepIdle <pct>%]]   progress
#                         of a run (default: latest): its tasks (running: where; pending: why) and the
#                         partitions' load; --follow shows it again every <s> seconds (30) until the run
#                         has ended. --keepIdle: an adaptive cap on the run's tasks running at once, set
#                         at every update so that about <pct>% of its partitions' CPUs stay idle (between
#                         --minTasks, 4, and --maxTasks, all; --yield: not raised while other users' jobs
#                         wait there for Resources or Priority); recorded in the run's cap.txt
#   hemoSubmit.sh move [<run>] --partition <p[,p2]> [--only <names>] [--dryRun]   move a run's pending tasks
#                         (all, or these units / sessions) to other partitions (scontrol update); running
#                         and finished tasks are left alone; each move is added to the run's moves.txt
#
# Run it on the MLSC login node (mlsc.nmr.mgh.harvard.edu), from the repository checkout. Before anything is
# made, the sessions are checked against the stage's prerequisite (lib/hemoStages.py): each must have the
# earlier stage's outputs, current (unpack, convert: none; anat: converted; ase.preprocess: the anatomy stage current;
# ase.fit: preprocessed, its ASE-grid segmentations and quality masks current). If some are not ready the
# command lists them and submits nothing (--skipNotReady: submit the ready ones). A run:
#   1. makes a run folder <allSubjDir>/<runRoot>/<timestamp>_<stage> with the session list, the options,
#      a snapshot of the code at the checkout's HEAD (git archive; every job runs this snapshot, so
#      pulling or editing during the run changes nothing) and the job scripts;
#   2. submits a job array, one task per session: the stage's script for that session, its output in
#      logs/<session>.log and its result (completed / failed, with the reasons) in status/<session>.txt;
#   3. submits a final job that starts when every task has ended (whatever their outcome): the stage's own
#      step (convert: the dataset tables; ase.preprocess: the cohort motion figure), the run log
#      <paths.logDir>/<stage>_failures_<timestamp>.txt (default <allSubjDir>/logs; merged from the status
#      files, so --retry and the scripts' --retryFromFile work with it) and summary.txt (per session: outcome,
#      time, memory, from sacct). SLURM mails the final job's end (mailType).
# A sweep (docs/calibration-sweep-plan.md) is planned here first (aseSweep.sh --dryRun, with the compiled
# build: seconds, no license), then runs one task per unit (condition) of the plan: aseSweep.sh --sweepDir
# <sweep> --only <condition>, all the unit's subjects in one compiled fit process. Motion sweeps first run an
# image-sets stage, one task per subject (aseSweep.sh --prepSets <subject>: decisions, corrected / raw image
# sets, links, a few minutes), so the sets are built in parallel; the units start after it and only fit. Its final job writes the
# sweep's manifest, collects the metrics (aseSweep.sh --status --collect) and writes summary.txt (per unit:
# outcome, subjects fitted / left, time, memory). Submitting again fits only what is left. When the code
# version has no compiled build yet, the compile job runs first (stages that use MATLAB: ase.preprocess,
# ase.fit, ase.sweep); a sweep waits for it here (sbatch --wait, a few minutes; --noWait: submit only the
# compile job, and run the command again after).
#
# Options (defaults from the config's "slurm" section, then these):
#   --config <file>       study file (default: $HEMO_CONFIG, else config/study.json); merged with
#                         config/schema.json into the run's config.json, which every job reads
#   --allSubjDir <path>   the pipeline's derivatives folder (default: the config's paths.allSubjDir)
#   --sessions <a,b,...>  these sessions: sub-<s>_ses-<t> or source IDs (bch046_250816) (default: every session:
#                         unpack: every raw session; convert: every DICOM session; the others: the BIDS dataset's, or paths.dataList's;
#                         not for sweeps). Checked before anything is made or submitted
#   --retry <file>        the sessions not listed as completed (+session) in this run log (not for sweeps)
#   --skipNotReady        submit the sessions that are ready and leave out the others (listed)
#   --noCheck             no prerequisite check (the stage's scripts still check their own inputs)
#   --spec <file>         sweep: the sweep spec (calibration/sweeps/<name>.json)
#   --only <c1,c2,...>    sweep: only these conditions
#   --noCollect           sweep: the final job does not collect the metrics
#   --noWait              sweep without a build: submit only the compile job instead of waiting for it
#   --partition <p[,p2]>  partition(s) of the run's jobs (slurm.partition); with several, each job starts in
#                         the first that can run it, e.g. basic,pubcpu or basic,pubcpu,rtx8000. MLSC etiquette:
#                         CPU-only jobs generally on basic; on the GPU partitions (rtx6000, rtx8000, dgx-a100)
#                         only with good reason and a look at the load, since their cores are what GPU jobs
#                         need (about 3-16 per GPU)
#   --cpus <n> --mem <m> --time <d-hh:mm:ss>   per session or unit (slurm.<stage's resources>: unpack, convert, validate, anat,
#                         asePreprocess, aseFit, aseSweep)
#   --compiled auto|no    auto (slurm.compiled): the MATLAB steps run as a compiled build (no license,
#                         no limit on tasks at once); built by a compile job first if this version of
#                         the MATLAB code has no build in <allSubjDir>/<binRoot>. no: MATLAB itself.
#   --maxConcurrent <n>   tasks running at once (compiled or no MATLAB: slurm.maxConcurrent, 0 = no limit;
#                         MATLAB: slurm.maxMatlabJobs, as MLSC allows 5 licensed MATLAB jobs per user)
#   --mail <type>         END, FAIL, ALL or NONE, for the final job (slurm.mailType)
#   --dryRun              make the run folder and print the sbatch commands; submit nothing
# Everything after -- goes to the stage's script, e.g. convert -- --overwrite; anat -- --overwrite;
# ase.preprocess -- --set motionQC=true --regenMotion; ase.fit -- --tag init --fit normErr=false.
# Test hooks: SBATCH, SACCT, SQUEUE, SINFO, SCONTROL (commands used instead of the SLURM ones).

set -u
scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"
SBATCH=${SBATCH:-sbatch}
SACCT=${SACCT:-sacct}
SQUEUE=${SQUEUE:-squeue}
SINFO=${SINFO:-sinfo}
SCONTROL=${SCONTROL:-scontrol}

usage() { awk 'NR > 1 && !/^#/ {exit} NR > 1 {sub(/^# ?/, ""); print}' "$0"; }   # the header comment
# the run's list of tasks: units.txt (a sweep) or subjects.txt
list_file() { if [[ -e $1/units.txt ]]; then echo "$1/units.txt"; else echo "$1/subjects.txt"; fi; }
die() { echo "Error: $*" >&2; exit 1; }

# cfg <file> <dotted.key>: a value of the merged settings (every key has a value there; python3: present on
# MLSC and macOS)
cfg() {
	python3 - "$1" "$2" "${3-}" <<-'PY'
	import json, sys
	f, key, dflt = sys.argv[1:4]
	v = json.load(open(f))
	for k in key.split("."):
	    v = v.get(k) if isinstance(v, dict) else None
	print(dflt if v is None else v)
	PY
}

# ===================================================================== status
# job_state <job id>: its SLURM state, first word (empty until sacct knows it)
job_state() { local st; st=$("$SACCT" -X -n -P -j "$1" -o State 2>/dev/null | head -n 1); echo "${st%% *}"; }
# ended <state>: a state a job does not leave
ended() { case $1 in COMPLETED|FAILED|CANCELLED|TIMEOUT|OUT_OF_MEMORY|NODE_FAIL|PREEMPTED|BOOT_FAIL|DEADLINE) return 0 ;; *) return 1 ;; esac; }

# show_status <run folder>: the run's jobs; a sweep's progress table until its summary exists
show_status() {
	local run=$1 jobs=$1/jobs.txt arr fin cmp
	arr=$(sed -n 's/^array=//p' "$jobs"); fin=$(sed -n 's/^finish=//p' "$jobs"); cmp=$(sed -n 's/^compile=//p' "$jobs")
	echo "Run $run"
	sed -n 's/^/  /p' "$run/COMMIT"
	if [[ -z $arr ]]; then                          # a sweep's compile-only submission
		echo "Compile job $cmp: $(job_state "$cmp") (only the build: submit the sweep again once it completed)"
		return 0
	fi
	local lf; lf=$(list_file "$run")
	echo "$( [[ $lf == */units.txt ]] && echo Units || echo Subjects ): $(wc -l < "$lf" | tr -d ' '); array job $arr, final job $fin"
	[[ -e $run/sweep.txt ]] && echo "Sweep folder: $(sed -n 's/^sweepDir=//p' "$run/sweep.txt")"
	[[ -n $cmp ]] && echo "Compile job $cmp: $(job_state "$cmp")"
	local sets; sets=$(sed -n 's/^sets=//p' "$jobs")
	if [[ -n $sets ]]; then
		echo "Image sets, array job $sets ($(wc -l < "$run/set_subjects.txt" | tr -d ' ') subjects):$("$SACCT" -X -n -P -j "$sets" -o State 2>/dev/null | awk '
			{ s = $1; sub(/ .*/, "", s); n[s]++ } END { for (k in n) printf " %s %d", k, n[k] }')"
	fi
	"$SACCT" -X -n -P -j "$arr" -o JobID,State 2>/dev/null | awk -F'|' '
		{ s = $2; sub(/ .*/, "", s); n[s]++ }
		END { for (k in n) printf "  %-12s %d\n", k, n[k] }'
	# where tasks run, and why the others wait (Resources = no node with room, Priority = others first)
	if command -v "$SQUEUE" > /dev/null 2>&1; then
		local q; q=$("$SQUEUE" -h -j "$arr" -r -o '%K|%T|%P|%N|%M|%r' 2>/dev/null)
		if [[ -n $q ]]; then
			awk -F'|' -v lf="$lf" '
				BEGIN { while ((getline l < lf) > 0) name[++n] = l }
				$2 == "RUNNING" { printf "  running: %-30s on %s (%s), %s\n", name[$1], $3, $4, $5 }
				$2 == "PENDING" { k = $6 " (" $3 ")"; p[k] = p[k] (p[k] == "" ? "" : ", ") name[$1]; np++
				                  if ($6 == "Priority" || $6 == "Resources") movable = 1 }
				END { for (k in p) printf "  pending, waiting for %s: %s\n", k, p[k]
				      if (movable) printf "  (to move pending tasks: hemoSubmit.sh move <run> --partition <p[,p2]> [--only <names>])\n" }' <<< "$q"
		fi
	fi
	echo "Final job: $(job_state "$fin")"
	show_partitions "$run"
	if [[ -e $run/summary.txt ]]; then echo; cat "$run/summary.txt"; return 0; fi
	if [[ -e $run/sweep.txt ]]; then                # the sweep's own table: units' progress and end estimate
		local sd; sd=$(sed -n 's/^sweepDir=//p' "$run/sweep.txt")
		echo
		bash "$run/code/bin/aseSweep.sh" --status "$sd" 2>&1 | sed 1d
		if [[ -e $sd/sweep.log ]]; then echo; echo "sweep.log:"; tail -n 6 "$sd/sweep.log" | sed 's/^/  /'; fi
	fi
}

# show_partitions <run folder>: load of every partition (sinfo: CPUs allocated / total, idle; squeue:
# pending jobs of all users, a job listed for several partitions counted in each); * = this run's
show_partitions() {
	command -v "$SINFO" > /dev/null 2>&1 || return 0
	local mine pend
	mine=$(sed -n 's/^#SBATCH --partition=//p' "$1/prep_array.sbatch" 2>/dev/null | head -n 1)
	pend=$("$SQUEUE" -h -t PENDING -o '%P' 2>/dev/null | awk '                # "basic=12 pubcpu=3 ..."
		{ m = split($0, P, ","); for (j = 1; j <= m; j++) if (P[j] != "") q[P[j]]++ }
		END { for (k in q) printf "%s=%d ", k, q[k] }')
	echo
	echo "Partitions (* this run's):"
	"$SINFO" -h -o '%R|%a|%C|%D' 2>/dev/null | awk -F'|' -v mine=",$mine," -v pend="$pend" '
		BEGIN { n = split(pend, L, " "); for (i = 1; i <= n; i++) { split(L[i], kv, "="); q[kv[1]] = kv[2] }
		        printf "  %-12s %-6s %15s %7s %6s %9s\n", "partition", "state", "CPUs used/total", "idle", "nodes", "pending" }
		!seen[$1]++ { split($3, c, "/")
		              printf "  %-12s %-6s %15s %7s %6s %9d\n", $1 (index(mine, "," $1 ",") ? "*" : ""), $2, c[1] "/" c[4], c[2], $4, q[$1] }'
}

# run_finished <run folder>: its last job has ended (the final job; a compile-only run: the compile job)
run_finished() {
	local jobs=$1/jobs.txt j
	j=$(sed -n 's/^finish=//p' "$jobs"); [[ -n $j ]] || j=$(sed -n 's/^compile=//p' "$jobs")
	ended "$(job_state "$j")"
}

# resolve_run [<run folder or name>]: the run folder (default: the latest), echoed
resolve_run() {
	local run=${1:-} root
	root=$(python3 "$repoDir/lib/hemoConfig.py" get paths.allSubjDir)/$(python3 "$repoDir/lib/hemoConfig.py" get slurm.runRoot) \
		|| die "cannot read the settings"
	if [[ -z $run ]]; then
		run=$(ls -1d "$root"/[0-9]*_[0-9]*_* 2>/dev/null | sort | tail -n 1)    # <timestamp>_<stage>
		[[ -n $run ]] || die "no run folder in $root"
	elif [[ ! -d $run ]]; then
		[[ -d $root/$run ]] && run=$root/$run || die "no run folder $run"
	fi
	[[ -e $run/jobs.txt ]] || die "$run was not submitted (no jobs.txt; a dry run?)"
	echo "$run"
}

# array_active <array>: a task of the array is still pending or running (squeue: sacct's first row is one
# task only, which may have ended while others wait)
array_active() { [[ -n $("$SQUEUE" -h -j "$1" -t PENDING,RUNNING -r -o '%K' 2>/dev/null | head -n 1) ]]; }

# array_caps <run>: every array of the run and its cap as SLURM holds it now (ArrayTaskThrottle; 0: none),
# one "<what> <id>: <cap>" per array, joined by "; "; what stays when the watcher stops
array_caps() {
	local run=$1 jobs=$1/jobs.txt out="" a what n c
	for what in sets array; do
		a=$(sed -n "s/^$what=//p" "$jobs");  [[ -n $a ]] || continue
		if [[ $what == sets ]]; then n=$(wc -l < "$run/set_subjects.txt" | tr -d ' '); what="image sets"
		else n=$(wc -l < "$(list_file "$run")" | tr -d ' '); what=$([[ -e $run/units.txt ]] && echo units || echo subjects); fi
		if ! array_active "$a"; then c="done (no task left)"
		else
			c=$("$SCONTROL" show job "$a" 2>/dev/null | sed -n 's/.*ArrayTaskThrottle=\([0-9]*\).*/\1/p' | head -n 1)
			case $c in
				"") c="unknown" ;;
				0)  c="no cap (all $n at once)" ;;
				*)  c="$c at once (of $n)" ;;
			esac
		fi
		out+="${out:+; }$what $a: $c"
	done
	echo "$out"
}

# adjust_cap <run> <keep %> <min tasks> <max tasks> <yield 0/1>: the run's active array (image sets while
# they run, else the units / subjects) gets a cap on tasks running at once (ArrayTaskThrottle) such that
# about <keep %> of its partitions' CPUs stay idle: running + (idle CPUs - keep% of the CPUs) / cores per
# task, between min and max. With yield, it is not raised while other users' jobs wait in those
# partitions for Resources or Priority (jobs held for other reasons do not count). Without it, SLURM's
# priorities decide who goes first; small tasks mostly fill gaps the waiting jobs cannot use (backfill).
# ArrayTaskThrottle 0 is SLURM's "no cap". Prints one line; appends changes to <run>/cap.txt.
adjust_cap() {
	local run=$1 keep=$2 minT=$3 maxT=$4 yield=${5:-0} jobs=$1/jobs.txt a sb lf parts cpt idle tot run_ pend others reserve target cur nT
	a=$(sed -n 's/^sets=//p' "$jobs"); sb=$run/sets.sbatch; lf=$run/set_subjects.txt
	local setsActive=0                                # the image-sets array while it has not ended
	if [[ -n $a ]] && array_active "$a"; then setsActive=1; fi
	if ((setsActive == 0)); then
		a=$(sed -n 's/^array=//p' "$jobs"); sb=$run/prep_array.sbatch; lf=$(list_file "$run")
	fi
	[[ -n $a ]] || return 0
	command -v "$SINFO" > /dev/null 2>&1 && command -v "$SQUEUE" > /dev/null 2>&1 || { echo "Cap: no sinfo / squeue here"; return 0; }
	parts=$(sed -n 's/^#SBATCH --partition=//p' "$sb" | head -n 1)
	cpt=$(sed -n 's/^#SBATCH --cpus-per-task=//p' "$sb" | head -n 1);  [[ $cpt =~ ^[0-9]+$ ]] || cpt=1
	nT=$(wc -l < "$lf" | tr -d ' ');  [[ -n $maxT ]] || maxT=$nT
	read -r idle tot < <("$SINFO" -h -o '%R|%C' 2>/dev/null | awk -F'|' -v p=",$parts," '
		index(p, "," $1 ",") && !seen[$1]++ { split($2, c, "/"); i += c[2]; t += c[4] } END { print i + 0, t + 0 }')
	run_=$("$SQUEUE" -h -j "$a" -t RUNNING -r -o '%K' 2>/dev/null | grep -c .)
	pend=$("$SQUEUE" -h -j "$a" -t PENDING -r -o '%K' 2>/dev/null | grep -c .)
	others=$("$SQUEUE" -h -t PENDING -p "$parts" -o '%u|%r' 2>/dev/null | \
		awk -F'|' -v me="${USER:-$(id -un)}" '$1 != me && ($2 == "Resources" || $2 == "Priority")' | grep -c .)
	reserve=$(( (tot * keep + 99) / 100 ))
	target=$(( run_ + (idle - reserve) / cpt ))
	cur=$(sed -n 's/.*ArrayTaskThrottle=\([0-9]*\).*/\1/p' <<< "$("$SCONTROL" show job "$a" 2>/dev/null | head -n 20)" | head -n 1)
	[[ -n $cur && $cur != 0 ]] || cur=$maxT                       # 0: no cap (all tasks)
	if ((yield == 1 && others > 0 && target > cur)); then target=$cur; fi   # others waiting: do not grow
	((target < minT)) && target=$minT
	((target > maxT)) && target=$maxT
	# the details, one per line under the cap
	local which="units"; [[ $sb == */sets.sbatch ]] && which="image sets"
	[[ -e $run/subjects.txt && ! -e $run/units.txt ]] && which="subjects"
	local room=$(( idle - reserve )) roomT=$(( (idle - reserve) / cpt )) yl="not yielding (--yield to hold the cap for them)"
	((yield == 1)) && yl="yielding: the cap is not raised while any wait"
	local details
	details=$(printf '  partitions:  %s: %s CPUs, %s idle\n' "$parts" "$tot" "$idle"
		printf '  reserve:     %s CPUs kept idle (%s%%)\n' "$reserve" "$keep"
		printf '  room:        %s CPUs above the reserve = %s task(s) of %s core(s)\n' "$room" "$roomT" "$cpt"
		printf '  array:       %s (%s): %s running, %s pending\n' "$a" "$which" "$run_" "$pend"
		printf "  others:      %s job(s) of other users waiting for resources; %s" "$others" "$yl")
	local capsLine='  if the watcher stops, the caps stay: '
	# a cap only acts on pending tasks; with none left SLURM keeps no pending record of the array and
	# refuses the update ("no longer pending"), so it is not tried
	if ((pend == 0)); then
		printf 'Cap: not needed now (no pending task left in this array)\n%s\n%s%s\n' "$details" "$capsLine" "$(array_caps "$run")"
		return 0
	fi
	local head="Cap: $target task(s) at once"
	if [[ $target != "$cur" ]]; then
		local err
		if err=$("$SCONTROL" update JobId="$a" ArrayTaskThrottle="$target" 2>&1); then
			printf '%s\tarray %s\tcap %s -> %s\tidle %s of %s\treserve %s\trunning %s\tpending %s\tothers waiting %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" \
				"$a" "$cur" "$target" "$idle" "$tot" "$reserve" "$run_" "$pend" "$others" >> "$run/cap.txt"
			head+=" (was $cur)"
		else
			head="Cap: could not set ArrayTaskThrottle=$target (scontrol: $(tr '\n' ' ' <<< "$err" | sed 's/ *$//'))"
		fi
	fi
	printf '%s\n%s\n%s%s\n' "$head" "$details" "$capsLine" "$(array_caps "$run")"
}

run_status() {
	local run="" root follow=0 interval=30 keep="" minT=4 maxT="" yield=0
	while [[ $# -gt 0 ]]; do
		case $1 in
			--follow|-f) follow=1; shift ;;
			--interval)  [[ $# -ge 2 ]] || die "--interval needs a number of seconds"; interval=$2; shift 2 ;;
			--keepIdle)  [[ $# -ge 2 ]] || die "--keepIdle needs a percentage"; keep=${2%\%}; shift 2 ;;
			--minTasks)  [[ $# -ge 2 ]] || die "--minTasks needs a number"; minT=$2; shift 2 ;;
			--maxTasks)  [[ $# -ge 2 ]] || die "--maxTasks needs a number"; maxT=$2; shift 2 ;;
			--yield)     yield=1; shift ;;
			*)           run=$1; shift ;;
		esac
	done
	[[ $interval =~ ^[1-9][0-9]*$ ]] || die "--interval must be a whole number of seconds"
	[[ -z $keep || ( $keep =~ ^[0-9]+$ && $keep -le 90 ) ]] || die "--keepIdle must be a percentage from 0 to 90 (e.g. 25%)"
	[[ -z $keep || $follow == 1 ]] || die "--keepIdle needs --follow (the cap is adjusted at every update)"
	[[ $minT =~ ^[1-9][0-9]*$ ]] || die "--minTasks must be a positive whole number"
	[[ -z $maxT || $maxT =~ ^[1-9][0-9]*$ ]] || die "--maxTasks must be a positive whole number"
	run=$(resolve_run "$run") || exit 1
	if ((follow == 0)); then show_status "$run"; return 0; fi
	# global, not local: the EXIT trap runs after this function has returned (set -u)
	statusTmp=$(mktemp "${TMPDIR:-/tmp}/hemoSubmit_status.XXXXXX") || die "cannot make a temporary file"
	trap 'rm -f "${statusTmp:-}"' EXIT
	local out=$statusTmp
	while true; do
		show_status "$run" > "$out" 2>&1            # whole, then shown at once (no flicker)
		if [[ -n $keep ]] && ! run_finished "$run"; then echo >> "$out"; adjust_cap "$run" "$keep" "$minT" "$maxT" "$yield" >> "$out" 2>&1; fi
		if [[ -t 1 ]]; then printf '\033[H\033[2J'; else echo "----- $(date '+%Y-%m-%d %H:%M:%S')"; fi
		cat "$out"
		if run_finished "$run"; then echo; echo "The run has ended."; return 0; fi
		echo; echo "Updated $(date '+%H:%M:%S'); again every ${interval}s until the run has ended (Ctrl-C stops watching; the jobs go on)"
		sleep "$interval"
	done
}

# ===================================================================== submit a stage
# run_submit <stage> [options] [-- script options]
run_submit() {
	local kind=$1; shift
	local stage_script stage_args stage_unitOpt stage_failFile stage_matlab stage_resources stage_prereq stage_finish stage_units
	eval "$(python3 "$repoDir/lib/hemoStages.py" shell "$kind")" || die "no stage $kind (hemoSubmit.sh stages lists them)"
	local script=$stage_script isSweep=0
	[[ $stage_units == sweep ]] && isSweep=1
	local config="" allSubjDir="" subjects="" retry="" cpus="" mem="" time="" maxc="" mail="" dry=0 compiled=""
	local spec="" only="" collect=1 noWait=0 partitionArg="" skipNotReady=0 noCheck=0
	local prepArgs=()
	while [[ $# -gt 0 ]]; do
		case "$1" in
			--config)        config=$2; shift 2 ;;
			--allSubjDir)    allSubjDir=$2; shift 2 ;;
			--sessions)      subjects=$2; shift 2 ;;
			--retry)         retry=$2; shift 2 ;;
			--skipNotReady)  skipNotReady=1; shift ;;
			--noCheck)       noCheck=1; shift ;;
			--cpus)          cpus=$2; shift 2 ;;
			--mem)           mem=$2; shift 2 ;;
			--time)          time=$2; shift 2 ;;
			--maxConcurrent) maxc=$2; shift 2 ;;
			--mail)          mail=$2; shift 2 ;;
			--compiled)      compiled=$2; shift 2 ;;
			--spec)          spec=$2; shift 2 ;;
			--only)          only=$2; shift 2 ;;
			--noCollect)     collect=0; shift ;;
			--noWait)        noWait=1; shift ;;
			--partition)     partitionArg=$2; shift 2 ;;
			--dryRun)        dry=1; shift ;;
			--)              shift; prepArgs=("$@"); break ;;
			-h|--help)       usage; exit 0 ;;
			*)               die "unknown option $1 ($script options go after --)" ;;
		esac
	done
	for a in "${prepArgs[@]+"${prepArgs[@]}"}"; do
		case $a in
			--singleSubjID|--failFile|--allSubjDir|--config|--cohortOnly|--retryMostRecent|--retryFromFile|matlabCompiled=*|matlabRuntime=*|--matlabCompiled|--matlabRuntime|--logPrefix|--omitFailLog|--sessions|--noTables)
				die "$a is set by hemoSubmit.sh (use --sessions, --retry, --allSubjDir, --config)" ;;
			--spec|--sweepDir|--only|--status|--collect|--dryRun)
				((isSweep == 1)) && die "$a is set by hemoSubmit.sh (use --spec, --only, --noCollect, --dryRun before --)" ;;
		esac
	done
	if ((isSweep == 1)); then
		[[ -n $spec ]] || die "sweep needs --spec <file>"
		[[ -e $spec ]] || die "spec not found: $spec"
		spec=$(cd "$(dirname "$spec")" && pwd)/$(basename "$spec")
		[[ -z $subjects && -z $retry ]] || die "--sessions and --retry are not for sweeps: the spec lists the subjects, and a sweep submitted again fits only what is left"
	else
		[[ -z $spec && -z $only && $collect == 1 && $noWait == 0 ]] || die "--spec, --only, --noCollect and --noWait are for sweeps"
	fi

	# ---- submitting needs SLURM: only the MLSC login node has it (a dry run works anywhere) ----
	if ((dry == 0)) && ! command -v "$SBATCH" > /dev/null 2>&1; then
		die "$SBATCH not found on $(hostname -s): submit from the MLSC login node (ssh mlsc), or add --dryRun"
	fi

	# ---- the code snapshot comes from the checkout's HEAD ----
	git -C "$repoDir" rev-parse --git-dir > /dev/null 2>&1 || die "$repoDir is not a git checkout"
	local commit branch dirty
	commit=$(git -C "$repoDir" rev-parse --short HEAD)
	branch=$(git -C "$repoDir" rev-parse --abbrev-ref HEAD)
	dirty=$(git -C "$repoDir" status --porcelain --untracked-files=no -- bin lib matlab config)
	local mtree                                   # the build's version: the MATLAB code and the compile recipe
	mtree=$( { git -C "$repoDir" rev-parse HEAD:matlab
	           git -C "$repoDir" rev-parse HEAD:bin/hemoCompile.sh; } | git hash-object --stdin | cut -c1-12)

	# ---- settings: the merged config (schema < study file), its "slurm" section < options ----
	local cfgSrc
	cfgSrc=$(mktemp) || die "mktemp failed"
	cfgTmp=$cfgSrc; trap 'rm -f "${cfgTmp:-}"' EXIT   # global: the trap runs after this function returns
	python3 "$repoDir/lib/hemoConfig.py" resolve --out "$cfgSrc" ${config:+--config "$config"} \
		|| { rm -f "$cfgSrc"; die "cannot read the settings${config:+ ($config)}"; }
	[[ -n $allSubjDir ]] || allSubjDir=$(cfg "$cfgSrc" paths.allSubjDir)
	[[ -d $allSubjDir ]] || die "allSubjDir not found: $allSubjDir"
	allSubjDir=$(cd "$allSubjDir" && pwd)
	local logDir                                     # run logs (paths.logDir: relative to this allSubjDir)
	logDir=$(python3 "$repoDir/lib/hemoConfig.py" get paths.logDir ${config:+--config "$config"} \
		--set "paths.allSubjDir=$allSubjDir") || die "cannot read paths.logDir"
	[[ -n $logDir ]] || logDir=$allSubjDir           # empty: allSubjDir itself
	local account partition runRoot license dataList
	account=$(cfg "$cfgSrc" slurm.account);       [[ -n $account ]] || die "no slurm.account in $cfgSrc"
	partition=${partitionArg:-$(cfg "$cfgSrc" slurm.partition)}
	[[ $partition =~ ^[A-Za-z0-9_.-]+(,[A-Za-z0-9_.-]+)*$ ]] || die "--partition: one or more partition names, comma-separated (got '$partition')"
	runRoot=$(cfg "$cfgSrc" slurm.runRoot)
	license=$(cfg "$cfgSrc" slurm.matlabLicense)
	dataList=$(cfg "$cfgSrc" paths.dataList)
	[[ -n $cpus ]] || cpus=$(cfg "$cfgSrc" slurm.$stage_resources.cpus)
	[[ -n $mem ]]  || mem=$(cfg "$cfgSrc" slurm.$stage_resources.mem)
	[[ -n $time ]] || time=$(cfg "$cfgSrc" slurm.$stage_resources.time)
	[[ $stage_matlab == none ]] && compiled=auto      # no MATLAB: no license, no build
	[[ -n $compiled ]] || compiled=$(cfg "$cfgSrc" slurm.compiled)
	case $compiled in auto|no) ;; *) die "--compiled must be auto or no (got $compiled)" ;; esac
	if [[ -z $maxc ]]; then
		if [[ $compiled == auto ]]; then maxc=$(cfg "$cfgSrc" slurm.maxConcurrent); else maxc=$(cfg "$cfgSrc" slurm.maxMatlabJobs); fi
	fi
	local matlabRoot binRoot ccpus cmem ctime
	matlabRoot=$(cfg "$cfgSrc" slurm.matlabRoot)
	binRoot=$(cfg "$cfgSrc" slurm.binRoot)
	ccpus=$(cfg "$cfgSrc" slurm.compile.cpus); cmem=$(cfg "$cfgSrc" slurm.compile.mem); ctime=$(cfg "$cfgSrc" slurm.compile.time)
	[[ -n $mail ]] || mail=$(cfg "$cfgSrc" slurm.mailType)
	local fcpus fmem ftime
	fcpus=$(cfg "$cfgSrc" slurm.finish.cpus); fmem=$(cfg "$cfgSrc" slurm.finish.mem); ftime=$(cfg "$cfgSrc" slurm.finish.time)
	if ((isSweep == 1)); then                       # its final job collects the metrics (6 conditions x 23 subjects: 8 min)
		fcpus=$(cfg "$cfgSrc" slurm.aseSweepFinish.cpus); fmem=$(cfg "$cfgSrc" slurm.aseSweepFinish.mem)
		ftime=$(cfg "$cfgSrc" slurm.aseSweepFinish.time)
	fi
	[[ $cpus =~ ^[1-9][0-9]*$ ]] || die "--cpus must be a positive integer"
	[[ $mem =~ ^[1-9][0-9]*[KMGT]?$ ]] || die "--mem must be a size such as 8G or 500M (got '$mem')"
	[[ $time =~ ^([0-9]+-)?[0-9]+(:[0-9]{2}){0,2}$ ]] || die "--time must be [d-]hh[:mm[:ss]], e.g. 0-02:00:00 (got '$time')"
	[[ $maxc =~ ^[0-9]+$ ]] || die "--maxConcurrent must be a whole number (0: no limit)"
	[[ $compiled == no && $maxc == 0 ]] && die "--compiled no needs a --maxConcurrent limit (MLSC: at most 5 MATLAB jobs)"
	case $mail in END|FAIL|ALL|NONE) ;; *) die "--mail must be END, FAIL, ALL or NONE (got $mail)" ;; esac

	# ---- the sessions (units), checked; then their prerequisite ----
	local list=() stageCfg=(${config:+--config "$config"} --set "paths.allSubjDir=$allSubjDir")
	if ((isSweep == 0)); then
		local ids sub=""                            # default: every session (paths.dataList's, if set)
		[[ -n $dataList && $stage_units == session ]] && { sub=$dataList; [[ $sub == /* ]] || sub="$allSubjDir/$sub"; }
		if [[ -n $subjects ]]; then
			local s hint=""
			for s in ${subjects//,/ }; do
				if [[ -f $s || -f $allSubjDir/$s ]]; then
					hint=$'\n'"\"$s\" is a file: to submit the sessions a run log did not complete, use --retry <run log>"
				fi
			done
			ids=$(python3 "$repoDir/lib/hemoStages.py" units "$kind" --sessions "$subjects" "${stageCfg[@]}") \
				|| { [[ -n $hint ]] && echo "${hint#$'\n'}" >&2; exit 1; }      # hemoStages.py said which
		else
			ids=$(python3 "$repoDir/lib/hemoStages.py" units "$kind" ${sub:+--subset "$sub"} "${stageCfg[@]}") \
				|| die "cannot list the sessions"
		fi
		while IFS= read -r s; do [[ -n $s ]] && list+=("$s"); done <<< "$ids"
	fi
	if [[ -n $retry ]]; then
		[[ -e $retry ]] || die "run log not found: $retry"
		local keep=() s
		for s in "${list[@]}"; do grep -qxF "+$s" "$retry" || keep+=("$s"); done
		echo "Retry: $((${#list[@]} - ${#keep[@]})) of ${#list[@]} sessions completed in $retry; submitting the other ${#keep[@]}"
		list=("${keep[@]+"${keep[@]}"}")
	fi
	((isSweep == 1)) || ((${#list[@]} > 0)) || die "no sessions to process"
	if ((isSweep == 0)) && [[ -n $stage_prereq ]] && ((noCheck == 0)); then
		local sessDir i a chk ready=() notReady=() u why
		sessDir=$(cfg "$cfgSrc" ase.files.aseSubjDir)
		for ((i = 0; i < ${#prepArgs[@]}; i++)); do        # the script's own override, after --
			a=${prepArgs[i]}
			if [[ $a == --aseSubjDir ]] && ((i + 1 < ${#prepArgs[@]})); then sessDir=${prepArgs[i + 1]}
			elif [[ $a == --set ]] && ((i + 1 < ${#prepArgs[@]})) && [[ ${prepArgs[i + 1]} =~ ^(ase\.files\.)?aseSubjDir=(.*)$ ]]; then
				sessDir=${BASH_REMATCH[2]}
			fi
		done
		echo "Checking the prerequisite ($stage_prereq) of ${#list[@]} session(s)..."
		local unitsTmp; unitsTmp=$(mktemp) || die "mktemp failed"
		printf '%s\n' "${list[@]}" > "$unitsTmp"
		chk=$(python3 "$repoDir/lib/hemoStages.py" check "$kind" --units "$unitsTmp" --aseSubjDir "$sessDir" "${stageCfg[@]}")
		local rc=$?; rm -f "$unitsTmp"
		((rc <= 1)) || die "the prerequisite check failed: $chk"
		while IFS=$'\t' read -r u why; do
			[[ -n $u ]] || continue
			if [[ $why == ready ]]; then ready+=("$u"); else notReady+=("  $u: $why"); fi
		done <<< "$chk"
		# every session must have its answer: a check that crashed (exit 1 with no lines) is not "not ready"
		((${#ready[@]} + ${#notReady[@]} == ${#list[@]})) \
			|| die "the prerequisite check answered for $((${#ready[@]} + ${#notReady[@]})) of ${#list[@]} session(s); nothing submitted"
		if ((${#notReady[@]} > 0)); then
			if ((skipNotReady == 0)); then
				die "${#notReady[@]} of ${#list[@]} session(s) not ready for $kind; nothing submitted (--skipNotReady: submit the ${#ready[@]} ready ones):"$'\n'"$(printf '%s\n' "${notReady[@]}")"
			fi
			echo "Left out, not ready for $kind (${#notReady[@]}):"
			printf '%s\n' "${notReady[@]}"
			((${#ready[@]} > 0)) || die "no session is ready for $kind"
			list=("${ready[@]}")
		fi
	fi
	local n=${#list[@]}

	# ---- the run folder ----
	local stamp run
	stamp=$(date +%Y%m%d_%H%M%S)
	run=$allSubjDir/$runRoot/${stamp}_$kind
	mkdir -p "$run/code" "$run/logs" "$run/status" || die "cannot create $run"
	((isSweep == 1)) || printf '%s\n' "${list[@]}" > "$run/subjects.txt"
	local parts=(bin lib matlab config)
	[[ -n $(git -C "$repoDir" ls-tree HEAD calibration) ]] && parts+=(calibration)   # sweeps: %REPO%/calibration/luts
	git -C "$repoDir" archive HEAD "${parts[@]}" | tar -x -C "$run/code" || die "git archive failed"
	echo "$mtree" > "$run/code/MATLAB_TREE"
	echo "commit $commit" > "$run/code/COMMIT"                # the code version provenance records name
	mv "$cfgSrc" "$run/config.json"; cfgSrc="$run/config.json"; cfgTmp=""
	{
		echo "commit $commit"
		echo "branch $branch"
		echo "checkout $repoDir"
		echo "matlab code $mtree"
		if [[ -n $dirty ]]; then echo "uncommitted changes in the checkout (NOT in this snapshot):"; printf '%s\n' "$dirty" | sed 's/^/  /'; fi
	} > "$run/COMMIT"
	printf '%q ' "${prepArgs[@]+"${prepArgs[@]}"}" > "$run/options.txt"; echo >> "$run/options.txt"

	# ---- MATLAB: a compiled build of this code version (made first if missing), or MATLAB itself ----
	local bin="" needBuild=0 licLine="#SBATCH --license=$license" arrayLine="#SBATCH --array=1-$n"
	[[ $stage_matlab == none ]] && licLine="# (no MATLAB in this stage)"
	if [[ $compiled == auto && $stage_matlab != none ]]; then
		bin=$allSubjDir/$binRoot/${mtree}_$(basename "$(cd "$matlabRoot" 2>/dev/null && pwd -P || echo "$matlabRoot")")
		[[ -x $bin/run_hemoMatlab.sh ]] || needBuild=1
		if [[ $stage_matlab == set ]]; then prepArgs+=(--set "matlabCompiled=$bin" --set "matlabRuntime=$matlabRoot")
		else prepArgs+=(--matlabCompiled "$bin" --matlabRuntime "$matlabRoot"); fi
		licLine="# (compiled MATLAB: no license)"
		cat > "$run/compile.sbatch" <<-EOF
		#!/bin/bash
		#SBATCH --job-name=hemo_compile
		#SBATCH --account=$account
		#SBATCH --partition=$partition
		#SBATCH --nodes=1
		#SBATCH --ntasks-per-node=1
		#SBATCH --cpus-per-task=$ccpus
		#SBATCH --mem=$cmem
		#SBATCH --time=$ctime
		#SBATCH --output=$run/logs/compile.out
		# the MATLAB steps of this code version, compiled with the MATLAB the jobs run with
		bash "$run/code/bin/hemoCompile.sh" "$bin" --mcc "$matlabRoot/bin/mcc"
		EOF
	fi

	# ---- a sweep: plan it now (the compiled build, or MATLAB on this node), one task per unit ----
	local sweepDir="" cmpDone="" nSets=0
	if ((isSweep == 1)); then
		if ((needBuild == 1)); then
			echo "Run folder: $run"
			echo "MATLAB: compiled; no build of this version yet ($bin). Planning the sweep needs it."
			if ((dry == 1)); then
				echo "Dry run: nothing submitted. Submitting without --dryRun compiles first (a few minutes), then plans and submits."
				return 0
			fi
			if ((noWait == 1)); then
				cmpDone=$("$SBATCH" --parsable "$run/compile.sbatch") || die "sbatch (compile job) failed"
				cmpDone=${cmpDone%%;*}
				printf 'compile=%s\nsubmitted=%s\n' "$cmpDone" "$(date)" > "$run/jobs.txt"
				echo "Submitted compile job $cmpDone (a few minutes). Once it has completed (bash bin/hemoSubmit.sh status $(basename "$run")),"
				echo "submit the sweep again with the same command."
				return 0
			fi
			# wait for the build here (the array's size comes from the plan, and planning needs the build);
			# the waiting process uses no CPU. Ctrl-C stops waiting; the compile job goes on.
			echo "Compiling first: compile job submitted, waiting for it (a few minutes; Ctrl-C stops waiting, the job goes on)..."
			cmpDone=$("$SBATCH" --parsable --wait "$run/compile.sbatch")
			cmpDone=${cmpDone%%;*}; cmpDone=${cmpDone%%$'\n'*}
			if [[ ! -x $bin/run_hemoMatlab.sh ]]; then
				[[ -e $run/logs/compile.out ]] && tail -n 20 "$run/logs/compile.out" >&2
				die "the compile job${cmpDone:+ $cmpDone} made no build (log: $run/logs/compile.out); nothing else submitted"
			fi
			echo "Built: $bin${cmpDone:+ (compile job $cmpDone)}"
			needBuild=0
		fi
		cp "$spec" "$run/spec.json"
		local planCmd=(bash "$run/code/bin/aseSweep.sh" --spec "$spec" --allSubjDir "$allSubjDir" --config "$run/config.json" --dryRun)
		[[ -n $only ]] && planCmd+=(--only "$only")
		echo "Planning the sweep..."
		if ! "${planCmd[@]}" "${prepArgs[@]+"${prepArgs[@]}"}" > "$run/logs/plan.log" 2>&1; then
			cat "$run/logs/plan.log" >&2; die "planning the sweep failed (log: $run/logs/plan.log)"
		fi
		sed -n '/^condition /,$p' "$run/logs/plan.log"
		sweepDir=$(sed -n 's/^Dry run: sweep [^ ]* in //p' "$run/logs/plan.log" | tail -n 1)
		[[ -n $sweepDir && -e $sweepDir/sweep.env ]] || die "no sweep folder in the planner's output ($run/logs/plan.log)"
		local units u
		units=$(sed -n 's/^units=//p' "$sweepDir/sweep.env" | head -n 1)
		list=()
		for u in ${units//,/ }; do
			if [[ -z $only || ",$only," == *",$u,"* ]]; then list+=("$u"); fi
		done
		((${#list[@]} > 0)) || die "the plan has no units${only:+ among $only}"
		printf '%s\n' "${list[@]}" > "$run/units.txt"
		printf 'sweepDir=%s\nspec=%s\n' "$sweepDir" "$spec" > "$run/sweep.txt"
		if [[ $(sed -n 's/^motion=//p' "$sweepDir/sweep.env" | head -n 1) == 1 ]]; then
			# image-sets stage: every subject of these units, once (in the units' order)
			for u in "${list[@]}"; do cat "$sweepDir/units/$u.subjects"; done | awk 'NF && !seen[$0]++' > "$run/set_subjects.txt"
			nSets=$(wc -l < "$run/set_subjects.txt" | tr -d ' ')
			((nSets > 0)) || rm -f "$run/set_subjects.txt"
		fi
		n=${#list[@]}
		arrayLine="#SBATCH --array=1-$n"
	fi
	((maxc > 0)) && arrayLine+="%$maxc"

	local sargs="" a
	for a in "${prepArgs[@]+"${prepArgs[@]}"}"; do sargs+=" $(printf '%q' "$a")"; done
	local mailLine=""
	[[ $mail != NONE ]] && mailLine="#SBATCH --mail-type=$mail"
	local setArgs="" i                               # the --set options alone (for the convert tables step)
	for ((i = 0; i < ${#prepArgs[@]}; i++)); do
		[[ ${prepArgs[i]} == --set ]] && ((i + 1 < ${#prepArgs[@]})) && setArgs+=" --set $(printf '%q' "${prepArgs[i + 1]}")"
	done
	local cohortLine="# (no final step for this stage)"
	case $stage_finish in
		collect)
			cohortLine="# (sweep: the units write the manifest; no metrics: --noCollect)"
			((collect == 1)) && cohortLine="bash \"$run/code/bin/aseSweep.sh\" --config \"$run/config.json\" --status \"$sweepDir\" --collect$sargs > \"$run/logs/collect.log\" 2>&1 || echo \"collecting the metrics failed: logs/collect.log\"" ;;
		cohort)
			cohortLine="bash \"$run/code/bin/asePreProcess.sh\" --config \"$run/config.json\" --allSubjDir \"$allSubjDir\" --cohortOnly$sargs > \"$run/logs/cohort.log\" 2>&1 || echo \"cohort figure failed: logs/cohort.log\"" ;;
		tables)
			cohortLine="bash \"$run/code/bin/hemoConvert.sh\" tables --config \"$run/config.json\" --set \"paths.allSubjDir=$allSubjDir\"$setArgs > \"$run/logs/tables.log\" 2>&1 || echo \"the dataset tables failed: logs/tables.log\"" ;;
	esac

	local taskLines
	if ((isSweep == 1)); then
		taskLines="# one unit (condition) of the sweep per task (line SLURM_ARRAY_TASK_ID of units.txt), with the run's code snapshot
unit=\$(sed -n \"\${SLURM_ARRAY_TASK_ID}p\" \"$run/units.txt\")
echo \"task \$SLURM_ARRAY_TASK_ID: unit \$unit on \$(hostname), \$SLURM_CPUS_PER_TASK core(s), \$(date)\"
bash \"$run/code/bin/aseSweep.sh\" --config \"$run/config.json\" --sweepDir \"$sweepDir\" \\
	    --only \"\$unit\"$sargs > \"$run/logs/\$unit.log\" 2>&1"
	elif ((stage_failFile == 1)); then
		taskLines="# one session per task (line SLURM_ARRAY_TASK_ID of subjects.txt), with the run's code snapshot
subj=\$(sed -n \"\${SLURM_ARRAY_TASK_ID}p\" \"$run/subjects.txt\")
echo \"task \$SLURM_ARRAY_TASK_ID: \$subj on \$(hostname), \$SLURM_CPUS_PER_TASK core(s), \$(date)\"
bash \"$run/code/bin/$script\" --config \"$run/config.json\" --allSubjDir \"$allSubjDir\" \\
	    $stage_unitOpt \"\$subj\" --failFile \"$run/status/\$subj.txt\"$sargs > \"$run/logs/\$subj.log\" 2>&1"
	else
		# a script without a status file of its own: the status from its exit code, the reason from its log
		local unitArg=""                              # validate: one task, no unit option
		[[ -n $stage_unitOpt ]] && unitArg=" $stage_unitOpt \"\$subj\""
		taskLines="# one session per task (line SLURM_ARRAY_TASK_ID of subjects.txt), with the run's code snapshot
subj=\$(sed -n \"\${SLURM_ARRAY_TASK_ID}p\" \"$run/subjects.txt\")
echo \"task \$SLURM_ARRAY_TASK_ID: \$subj on \$(hostname), \$SLURM_CPUS_PER_TASK core(s), \$(date)\"
bash \"$run/code/bin/$script\" $stage_args --config \"$run/config.json\" --set \"paths.allSubjDir=$allSubjDir\" \\
	   $unitArg$sargs > \"$run/logs/\$subj.log\" 2>&1
rc=\$?
{
	echo \"Run started: \$(date)\"; echo \"Completed subjects:\"
	if ((rc == 0)); then echo \"+\$subj\"
	else
		why=\$(grep -E '(failed|FAILED|Error)' \"$run/logs/\$subj.log\" | grep -v '^Done:' | tail -n 1 | cut -c1-300)
		printf 'Failed %s:\\n  - %s\\n' \"\$subj\" \"\${why:-$script exited with \$rc; see $run/logs/\$subj.log}\"
	fi
	grep -E '(warning|WARNING)' \"$run/logs/\$subj.log\" > /dev/null && printf 'Warnings for %s:\\n  - see %s\\n' \"\$subj\" \"$run/logs/\$subj.log\"
} > \"$run/status/\$subj.txt\"
( exit \$rc )"
	fi
	cat > "$run/prep_array.sbatch" <<-EOF
	#!/bin/bash
	#SBATCH --job-name=hemo_$kind
	#SBATCH --account=$account
	#SBATCH --partition=$partition
	#SBATCH --nodes=1
	#SBATCH --ntasks-per-node=1
	#SBATCH --cpus-per-task=$cpus
	#SBATCH --mem=$mem
	#SBATCH --time=$time
	$licLine
	$arrayLine
	#SBATCH --output=$run/logs/slurm_%a.out
	$taskLines
	rc=\$?
	echo "exit \$rc, \$(date)"
	exit \$rc
	EOF

	cat > "$run/finish.sbatch" <<-EOF
	#!/bin/bash
	#SBATCH --job-name=hemo_${kind}_finish
	#SBATCH --account=$account
	#SBATCH --partition=$partition
	#SBATCH --nodes=1
	#SBATCH --ntasks-per-node=1
	#SBATCH --cpus-per-task=$fcpus
	#SBATCH --mem=$fmem
	#SBATCH --time=$ftime
	$licLine
	#SBATCH --output=$run/logs/finish.out
	$mailLine
	# after every task: the stage's own step (convert: the dataset tables; ase.preprocess: the cohort figure;
	# a sweep: the metrics); run log, summary
	$cohortLine
	bash "$run/code/bin/hemoSubmit.sh" finish "$run"
	EOF

	local scpus smem stime
	if ((nSets > 0)); then                            # a motion sweep's image-sets stage, before the units
		scpus=$(cfg "$cfgSrc" slurm.aseSweepSets.cpus); smem=$(cfg "$cfgSrc" slurm.aseSweepSets.mem)
		stime=$(cfg "$cfgSrc" slurm.aseSweepSets.time)
		local setsArray="#SBATCH --array=1-$nSets"; ((maxc > 0)) && setsArray+="%$maxc"
		cat > "$run/sets.sbatch" <<-EOF
		#!/bin/bash
		#SBATCH --job-name=hemo_sweep_sets
		#SBATCH --account=$account
		#SBATCH --partition=$partition
		#SBATCH --nodes=1
		#SBATCH --ntasks-per-node=1
		#SBATCH --cpus-per-task=$scpus
		#SBATCH --mem=$smem
		#SBATCH --time=$stime
		$licLine
		$setsArray
		#SBATCH --output=$run/logs/sets_slurm_%a.out
		# one subject per task (line SLURM_ARRAY_TASK_ID of set_subjects.txt): its motion decisions, image sets
		# and links for every unit of the sweep; the units start after this array and only fit
		subj=\$(sed -n "\${SLURM_ARRAY_TASK_ID}p" "$run/set_subjects.txt")
		echo "task \$SLURM_ARRAY_TASK_ID: image sets of \$subj on \$(hostname), \$(date)"
		bash "$run/code/bin/aseSweep.sh" --config "$run/config.json" --sweepDir "$sweepDir" \\
		    --prepSets "\$subj"$sargs > "$run/logs/sets_\$subj.log" 2>&1
		rc=\$?
		echo "exit \$rc, \$(date)"
		exit \$rc
		EOF
	fi

	echo "Run folder: $run"
	echo "Code: $branch @ $commit (snapshot of $repoDir)"
	if [[ -n $dirty ]]; then
		echo "WARNING: the checkout has uncommitted changes in the pipeline code; the jobs run the committed code ($commit), not them:"
		printf '%s\n' "$dirty" | sed 's/^/  /'
	fi
	local limit="at most $maxc at once"; ((maxc == 0)) && limit="no limit on tasks at once"
	local what="Sessions: $n; per session"; ((isSweep == 1)) && what="Units: $n ($sweepDir); per unit"
	[[ $stage_units == dataset ]] && what="The whole dataset, one task:"
	echo "$what $cpus core(s), $mem, $time; $limit; account $account, partition $partition; mail $mail"
	if ((isSweep == 0)); then                        # the sessions themselves (all of them up to 12)
		local shown
		shown=$(head -n 12 "$run/subjects.txt" | paste -sd ' ' -)
		((n > 12)) && shown+=" ... ($((n - 12)) more: $run/subjects.txt)"
		echo "  $shown"
	fi
	((nSets > 0)) && echo "Image sets first: $nSets subject(s), one task each ($scpus core(s), $smem, $stime); the units start after them"
	if [[ $stage_matlab == none ]]; then
		echo "MATLAB: not used by this stage"
	elif [[ $compiled == auto ]]; then
		if ((needBuild == 1)); then echo "MATLAB: compiled; no build of this version yet: a compile job builds $bin first"
		else echo "MATLAB: compiled build $bin"; fi
	else
		echo "MATLAB: MATLAB itself ($license per task)"
	fi
	local dep=""
	if ((dry == 1)); then
		echo "Dry run: nothing submitted. To submit:"
		((needBuild == 1)) && echo "  $SBATCH --parsable $run/compile.sbatch" && dep=" --dependency=afterok:<compile job> --kill-on-invalid-dep=yes"
		((nSets > 0)) && echo "  $SBATCH --parsable $run/sets.sbatch" && dep=" --dependency=afterany:<sets array>"
		echo "  $SBATCH --parsable$dep $run/prep_array.sbatch"
		echo "  $SBATCH --parsable --dependency=afterany:<array job> $run/finish.sbatch"
		return 0
	fi
	local cmp="" arr fin sets=""
	if ((nSets > 0)); then                            # sweeps have their build by now (waited for above)
		sets=$("$SBATCH" --parsable "$run/sets.sbatch") || die "sbatch (image sets) failed"
		sets=${sets%%;*}
		# afterany: a subject whose sets task failed is prepared again by its units
		arr=$("$SBATCH" --parsable --dependency=afterany:"$sets" "$run/prep_array.sbatch") \
			|| die "sbatch (array) failed; image-sets array $sets is submitted"
	elif ((needBuild == 1)); then
		cmp=$("$SBATCH" --parsable "$run/compile.sbatch") || die "sbatch (compile job) failed"
		cmp=${cmp%%;*}
		arr=$("$SBATCH" --parsable --dependency=afterok:"$cmp" --kill-on-invalid-dep=yes "$run/prep_array.sbatch") \
			|| die "sbatch (array) failed; compile job $cmp is submitted"
	else
		arr=$("$SBATCH" --parsable "$run/prep_array.sbatch") || die "sbatch (array) failed"
	fi
	arr=${arr%%;*}
	[[ -z $cmp ]] && cmp=$cmpDone                     # a sweep's build, made above while this command waited
	{ [[ -n $cmp ]] && echo "compile=$cmp"; [[ -n $sets ]] && echo "sets=$sets"; printf 'array=%s\nsubmitted=%s\nlogDir=%s\n' "$arr" "$(date)" "$logDir"; } > "$run/jobs.txt"   # before the final job can start
	fin=$("$SBATCH" --parsable --dependency=afterany:"$arr" "$run/finish.sbatch") || die "sbatch (final job) failed; array $arr is submitted"
	fin=${fin%%;*}
	printf 'finish=%s\n' "$fin" >> "$run/jobs.txt"
	echo "Submitted: ${cmp:+compile job $cmp, }${sets:+image sets $sets ($nSets tasks), }array job $arr ($n tasks), final job $fin"
	echo "Progress: bash bin/hemoSubmit.sh status $(basename "$run")"
}

# ===================================================================== finish (the final job)
# acct_get <file> <task index> <column 2-5>: state / elapsed / memory / partition of an array task (or -)
acct_get() { awk -F'|' -v i="$2" -v c="$3" '$1 == i { print $c; found = 1 } END { if (!found) print "-" }' "$1"; }

# acct_tasks <array job> <out file>: index|state|elapsed|memory|partition per task (memory from the batch step)
acct_tasks() {
	: > "$2"
	[[ -n $1 ]] || return 0
	"$SACCT" -n -P -j "$1" -o JobID,State,Elapsed,MaxRSS,Partition 2>/dev/null | awk -F'|' -v a="$1" '
		{ id = $1; split($2, st, " ") }
		id ~ "^" a "_[0-9]+$"        { i = substr(id, length(a) + 2); S[i] = st[1]; E[i] = $3; P[i] = $5 }
		id ~ "^" a "_[0-9]+\\.batch$" { i = substr(id, length(a) + 2); sub(/\..*/, "", i); M[i] = $4 }
		END { for (i in S) printf "%s|%s|%s|%s|%s\n", i, S[i], E[i], (M[i] == "" ? "-" : M[i]), (P[i] == "" ? "-" : P[i]) }' > "$2"
}
# kvf <file> <key>: a key=value line's value
kvf() { [[ -e $1 ]] && sed -n "s/^$2=//p" "$1" | head -n 1; }

# finish_sweep <run>: summary.txt per unit, from the sweep's unit status files and sacct
finish_sweep() {
	local run=$1 sweepDir sum acct arr u i st sf state fitted left secs note nok=0 nbad=0
	sweepDir=$(kvf "$run/sweep.txt" sweepDir)
	sum=$run/summary.txt; acct=$run/.acct.txt
	arr=$(sed -n 's/^array=//p' "$run/jobs.txt" 2>/dev/null)
	acct_tasks "$arr" "$acct"
	printf '%-36s %-8s %-7s %-6s %-10s %-10s %-10s %s\n' unit outcome fitted left elapsed memory partition notes > "$sum"
	i=0
	while IFS= read -r u; do
		i=$((i + 1))
		sf=$sweepDir/units/$u.status
		st=$(acct_get "$acct" "$i" 2)
		state=$(kvf "$sf" state); fitted=$(kvf "$sf" fitted); left=$(kvf "$sf" failed); note=""
		case $state in
			done)    nok=$((nok + 1)); [[ ${fitted:-0} == 0 ]] && note="up to date: nothing left to fit" ;;
			partial) nbad=$((nbad + 1)); note="subjects without a run: see logs/$u.log and the sweep's logs/$u.log" ;;
			*)       nbad=$((nbad + 1)); state=ended
			         note="no result: the task ended early ($st); see logs/$u.log and logs/slurm_$i.out" ;;
		esac
		# a unit whose status is from an earlier run (this task never reached it): ended
		if [[ $state != ended && $st != COMPLETED && $st != FAILED && $st != - ]]; then
			state=ended; note="the task ended early ($st); see logs/$u.log"; nok=$((nok - 1)); nbad=$((nbad + 1))
		fi
		printf '%-36s %-8s %-7s %-6s %-10s %-10s %-10s %s\n' "$u" "$state" "${fitted:--}" "${left:--}" \
			"$(acct_get "$acct" "$i" 3)" "$(acct_get "$acct" "$i" 4)" "$(acct_get "$acct" "$i" 5)" "$note" >> "$sum"
	done < "$run/units.txt"
	local cmp cst
	cmp=$(sed -n 's/^compile=//p' "$run/jobs.txt" 2>/dev/null)
	{
		echo
		if [[ -n $cmp ]]; then
			cst=$("$SACCT" -X -n -P -j "$cmp" -o State 2>/dev/null | head -n 1); cst=${cst%% *}
			echo "Compile job $cmp: ${cst:-unknown}$([[ ${cst:-} != COMPLETED ]] && echo " (the tasks did not run: see logs/compile.out)")"
		fi
		local sets; sets=$(sed -n 's/^sets=//p' "$run/jobs.txt" 2>/dev/null)
		if [[ -n $sets ]]; then
			echo "Image sets (array job $sets, $(wc -l < "$run/set_subjects.txt" | tr -d ' ') subjects):$("$SACCT" -X -n -P -j "$sets" -o State 2>/dev/null | awk '
				{ s = $1; sub(/ .*/, "", s); n[s]++ } END { for (k in n) printf " %s %d", k, n[k] }')"
		fi
		echo "$nok unit(s) done, $nbad with subjects left or ended early, of $(wc -l < "$run/units.txt" | tr -d ' '). Sweep: $sweepDir"
		if ((nbad > 0)); then
			echo "Submitting the sweep again (same --spec) fits only what is left."
		fi
		if [[ ! -e $run/logs/collect.log ]]; then
			echo "Metrics: not collected (--noCollect)"
		elif grep -q "Metrics written:" "$run/logs/collect.log"; then
			echo "Metrics: $(sed -n 's/.*Metrics written: //p' "$run/logs/collect.log" | tail -n 1)"
		else
			echo "Metrics: collecting failed (see logs/collect.log and the sweep's logs/collect.log)"
		fi
	} >> "$sum"
	cat "$sum"
}

run_finish() {
	local run=$1 allSubjDir stamp arr out sum s f i acct
	[[ -d $run ]] || die "no run folder $run"
	[[ -e $run/units.txt ]] && { finish_sweep "$run"; return; }
	allSubjDir=$(dirname "$(dirname "$run")")
	stamp=$(basename "$run"); local kind=${stamp##*_}; stamp=${stamp%_*}
	local logName                                     # the ASE scripts' own names (--retryMostRecent looks for them)
	case $kind in ase.preprocess) logName=prepASE_failures ;; ase.fit) logName=fitASE_failures ;; *) logName=${kind}_failures ;; esac
	arr=$(sed -n 's/^array=//p' "$run/jobs.txt" 2>/dev/null)
	local logDir; logDir=$(sed -n 's/^logDir=//p' "$run/jobs.txt" 2>/dev/null)
	[[ -n $logDir ]] || logDir=$allSubjDir           # runs submitted before 2026-12-14 kept no logDir
	mkdir -p "$logDir" || die "cannot create the run log folder $logDir"
	out=$logDir/${logName}_${stamp}.txt
	sum=$run/summary.txt
	# task index | state | elapsed | memory (memory is reported on the batch step)
	acct=$run/.acct.txt
	acct_tasks "$arr" "$acct"
	local nok=0 nfail=0 outcome note st
	{
		echo "Run started: $(sed -n 's/^submitted=//p' "$run/jobs.txt" 2>/dev/null) (SLURM run $(basename "$run"))"
		echo "Completed subjects:"
		while IFS= read -r s; do
			f=$run/status/$s.txt
			if [[ -e $f ]] && grep -qxF "+$s" "$f"; then echo "+$s"; fi
		done < "$run/subjects.txt"
	} > "$out"
	printf '%-18s %-8s %-10s %-10s %-10s %s\n' subject outcome elapsed memory partition notes > "$sum"
	i=0
	while IFS= read -r s; do
		i=$((i + 1))
		f=$run/status/$s.txt
		note=""
		st=$(acct_get "$acct" "$i" 2)
		if [[ -e $f ]] && grep -qxF "+$s" "$f"; then
			outcome=done; nok=$((nok + 1))
			grep -q '^Warnings for' "$f" && note="warnings (see the run log)"
		elif [[ -e $f ]] && grep -Eq "^(Failed|Skipping) $s:" "$f"; then
			outcome=failed; nfail=$((nfail + 1))
			note=$(grep -E -A1 "^(Failed|Skipping) $s:" "$f" | sed -n '2p' | sed 's/^ *- //' | cut -c1-90)
		else
			outcome=ended; nfail=$((nfail + 1))
			note="no result: the task ended early ($st); see logs/$s.log and logs/slurm_$i.out"
			printf 'Failed %s:\n  - the SLURM task ended without a result (state %s); see %s\n' "$s" "$st" "$run/logs/$s.log" >> "$out"
		fi
		printf '%-18s %-8s %-10s %-10s %-10s %s\n' "$s" "$outcome" "$(acct_get "$acct" "$i" 3)" "$(acct_get "$acct" "$i" 4)" "$(acct_get "$acct" "$i" 5)" "$note" >> "$sum"
	done < "$run/subjects.txt"
	# failures and warnings, as asePreProcess.sh writes them
	for f in "$run"/status/*.txt; do
		[[ -e $f ]] || continue
		awk '/^(Run started|Completed subjects:)/ || /^\+/ {next} {print}' "$f" >> "$out"
	done
	local cmp cst
	cmp=$(sed -n 's/^compile=//p' "$run/jobs.txt" 2>/dev/null)
	{
		echo
		if [[ -n $cmp ]]; then
			cst=$("$SACCT" -X -n -P -j "$cmp" -o State 2>/dev/null | head -n 1); cst=${cst%% *}
			echo "Compile job $cmp: ${cst:-unknown}$([[ ${cst:-} != COMPLETED ]] && echo " (the tasks did not run: see logs/compile.out)")"
		fi
		echo "$nok done, $nfail failed or ended early, of $(wc -l < "$run/subjects.txt" | tr -d ' '). Run log: $out"
		if [[ $kind == ase.preprocess ]]; then
			if grep -q "Cohort motion report:" "$run/logs/cohort.log" 2>/dev/null; then
				echo "Cohort figure: $(sed -n 's/^Cohort motion report: //p' "$run/logs/cohort.log")"
			else
				echo "Cohort figure: not made (see logs/cohort.log)"
			fi
		elif [[ $kind == convert ]]; then
			if [[ -e $run/logs/tables.log ]] && ! grep -q "^Error" "$run/logs/tables.log"; then
				echo "Dataset tables: written (participants.tsv, sessions.tsv; logs/tables.log)"
			else
				echo "Dataset tables: not written (see logs/tables.log); run hemoConvert.sh tables"
			fi
		fi
	} >> "$sum"
	cat "$sum"
}

# ===================================================================== move
# run_move [<run>] --partition <p[,p2]> [--only <names>] [--dryRun]: pending tasks to other partitions
run_move() {
	local run="" part="" only="" dry=0
	while [[ $# -gt 0 ]]; do
		case $1 in
			--partition) [[ $# -ge 2 ]] || die "--partition needs a value"; part=$2; shift 2 ;;
			--only)      [[ $# -ge 2 ]] || die "--only needs a value"; only=$2; shift 2 ;;
			--dryRun)    dry=1; shift ;;
			-*)          die "unknown option $1 (move: --partition, --only, --dryRun)" ;;
			*)           run=$1; shift ;;
		esac
	done
	[[ -n $part ]] || die "move needs --partition <p[,p2]>"
	[[ $part =~ ^[A-Za-z0-9_.-]+(,[A-Za-z0-9_.-]+)*$ ]] || die "--partition: one or more partition names, comma-separated (got '$part')"
	run=$(resolve_run "$run") || exit 1
	local arr lf; arr=$(sed -n 's/^array=//p' "$run/jobs.txt")
	[[ -n $arr ]] || die "$run has no array job (a compile-only submission?)"
	lf=$(list_file "$run")
	local names=() l
	while IFS= read -r l; do names+=("$l"); done < "$lf"
	local idx=() i n
	if [[ -n $only ]]; then                          # names -> task numbers (line of the run's list)
		for n in ${only//,/ }; do
			i=$(grep -nxF -- "$n" "$lf" | head -n 1 | cut -d: -f1)
			[[ -n $i ]] || die "$n is not in this run ($lf)"
			idx+=("$i")
		done
	else
		for ((i = 1; i <= ${#names[@]}; i++)); do idx+=("$i"); done
	fi
	command -v "$SQUEUE" > /dev/null 2>&1 || die "$SQUEUE not found: run this on the MLSC login node"
	local q; q=$("$SQUEUE" -h -j "$arr" -r -o '%K|%T|%P|%r' 2>/dev/null)
	local nm=0 st cur why line
	for i in "${idx[@]}"; do
		n=${names[$((i - 1))]}
		line=$(awk -F'|' -v i="$i" '$1 == i' <<< "$q" | head -n 1)
		st=$(cut -d'|' -f2 <<< "$line"); cur=$(cut -d'|' -f3 <<< "$line"); why=$(cut -d'|' -f4 <<< "$line")
		if [[ $st != PENDING ]]; then
			[[ -z $st ]] && st=$(job_state "${arr}_$i") && st="${st:-not in the queue} (no longer queued)"
			printf '  %-30s task %-3s %s: left alone\n' "$n" "$i" "${st}${cur:+ on $cur}"
			continue
		fi
		if ((dry == 1)); then
			printf '  %-30s task %-3s pending (%s, %s): would move to %s\n' "$n" "$i" "$why" "$cur" "$part"
			continue
		fi
		if "$SCONTROL" update JobId="${arr}_$i" Partition="$part"; then
			printf '  %-30s task %-3s moved: %s -> %s (was waiting for %s)\n' "$n" "$i" "$cur" "$part" "$why"
			printf '%s\ttask %s\t%s\t%s -> %s\twaiting for %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$i" "$n" "$cur" "$part" "$why" >> "$run/moves.txt"
			nm=$((nm + 1))
		else
			printf '  %-30s task %-3s: scontrol update failed (see above)\n' "$n" "$i"
		fi
	done
	if ((dry == 1)); then echo "Dry run: nothing moved."
	elif ((nm > 0)); then echo "$nm task(s) moved; recorded in $run/moves.txt"
	else echo "No task moved."; fi
}

cmd=${1:-}
[[ -n $cmd ]] && shift
case $cmd in
	stages)     python3 "$repoDir/lib/hemoStages.py" list ;;
	status)     run_status "$@" ;;
	move)       run_move "$@" ;;
	finish)     run_finish "$1" ;;
	-h|--help|"") usage ;;
	preprocess|fit|sweep|prep)
		die "$cmd is now a stage name: ase.preprocess, ase.fit or ase.sweep (hemoSubmit.sh stages)" ;;
	*)
		if python3 "$repoDir/lib/hemoStages.py" shell "$cmd" > /dev/null 2>&1; then run_submit "$cmd" "$@"
		else die "unknown command $cmd (a stage: $(python3 "$repoDir/lib/hemoStages.py" list | awk 'NR > 1 {printf "%s%s", (NR > 2 ? ", " : ""), $1}'); or status, move, stages)"; fi ;;
esac
