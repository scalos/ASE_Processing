#!/bin/bash

# Calibration sweep runner (docs/calibration-sweep-plan.md).
# A sweep spec (JSON) lists conditions (fit overrides); aseSweepPlan.m expands it into units, one per
# condition, and this script runs each unit as one aseFit.sh call with the tag sw-<sweep>-<condition>.
# Units run one after another here; each one is independent (own subject list, failure log, status
# file and lock), so a job service could run them instead.
#   - Rerunnable: subjects that already have a completed run (config_resolved.json) with the unit's
#     tag are skipped; a unit with nothing left is "up to date".
#   - Progress: <sweepDir>/sweep.log (and the terminal) gets a line per unit and per fitted subject,
#     with the estimated end of the unit and of the sweep; aseFit output goes to logs/<cond>.log.
#   - --status prints the progress table from another terminal, without starting anything.
#   - --sweepDir runs units of a sweep planned before (no planning: the plan is not rewritten), e.g.
#     one unit per SLURM task (hemoSubmit.sh ase.sweep), with --only <condition>. Units can then run at the
#     same time: each subject's motion image set is built by one of them (a lock in the session's
#     sweep folder; the others wait for it), and each unit starts its builds at a different subject.
#   - --prepSets <subject> (with --sweepDir; motion sweeps): only the motion decisions, image sets and
#     links of one subject, for every unit it still needs; no fitting. hemoSubmit.sh runs it as one task per
#     subject before the units, so the sets (minutes each) are built in parallel and the units only fit.
#   - MATLAB steps (planning, motion decisions, collecting) run hemoMatlab.m entries, with MATLAB or,
#     with --matlabCompiled, a compiled build (bin/hemoCompile.sh; also passed to aseFit.sh).
#   - Motion sweeps (a "motion" block in the spec): before fitting, each subject of a unit is decided
#     again from the session's anchor registration, in each session's sweeps/<sweep>/ folder
#     (since 2026-12-02; before, in the session folder itself) (aseSweepMotionDecide.m: ase_frame_use_<tag>.1D,
#     ase_motion_decision_<tag>.json), and ase_eK_proc_<tag>.nii.gz is linked to the sweep's corrected
#     or raw image set (ase_eK_proc_sw-<sweep>-corr|raw.nii.gz, built once per subject with AFNI, as
#     asePreProcess.sh stage 7 does). The session's own files are not touched.
#   - Anchor windows (motionAnchorMaxDTE other than the session's): the window's anchor frames are
#     registered to the base again (3dvolreg, as stage 7 part A; once per subject and window, in the
#     session's sweeps/<sweep>/ folder), MATLAB interpolates and decides from them, and the window gets
#     its own corrected set (corr-w<window>).
# Written for basic bash (no mapfile, no associative arrays, no external dependencies).
# Test hook: SQUEUE (command used instead of squeue).

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"

specFile=""
allSubjDir=""
statusOf=""
only=""
dryRun=0
collect=0
saveSorted=0           # 1: sweep fits keep aseSorted (--saveSorted)
keepImages=0           # 1: keep the per-window corrected image sets after collecting (--keepImages)
plannedDir=""            # --sweepDir: run units of this planned sweep, without planning
prepSubject=""           # --prepSets: only the image sets of this subject (no fitting)
# settings: config/schema.json < study file (--config) < --set and these flags; passed on to aseFit.sh.
# allSubjDir is not one of them: --allSubjDir, else the spec's, else the config's (cfgAllSubjDir).
configFlagKeys="aseSubjDir fitsSubdir matlabBin matlabCompiled matlabRuntime"
source "$scriptDir/../lib/hemoConfigLib.sh"
ase_config_load "$configFlagKeys" "$@"
cfgAllSubjDir=$allSubjDir; allSubjDir=""
SQUEUE=${SQUEUE:-squeue}
# this runner's SLURM job (an array task as <array job>_<task>), recorded with its locks and status
slurmJob=""
if [[ -n ${SLURM_ARRAY_JOB_ID:-} && -n ${SLURM_ARRAY_TASK_ID:-} ]]; then slurmJob=${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}
elif [[ -n ${SLURM_JOB_ID:-} ]]; then slurmJob=$SLURM_JOB_ID; fi

usage() {
cat <<EOF
Usage:
  $0 --spec <file.json> [options]     plan and run a sweep
  $0 --status <name|sweepDir> [--allSubjDir <path>]

Options:
  --spec <file>          Sweep spec (see matlab/sweeps/aseSweepPlan.m; examples in calibration/sweeps/)
  --sweepDir <dir>       Instead of --spec: run units of the sweep already planned in <dir> (its
                         plan is not rewritten; --only selects units). Used by hemoSubmit.sh ase.sweep
  --prepSets <subject>   With --sweepDir, motion sweeps: only this subject's motion decisions, image
                         sets and links, for every unit (or --only units) it still needs; no fitting
  --allSubjDir <path>    Subjects folder (default: the spec's allSubjDir, then the config's)
  --only <c1,c2,...>     Run only these conditions (with --spec, also plan only these)
  --dryRun               Plan and print the progress table and time estimate; fit nothing
  --collect              After the units: metrics, summaries and figure (aseSweepCollect.m) in
                         <sweepDir>/metrics. Alone with --status <name>: collect only, no fitting
  --status <name|dir>    Print the progress table of a sweep (name in <allSubjDir>/$sweepRoot, or its folder)
  --config <file>        Study file (default: \$HEMO_CONFIG, else config/study.json); with --set key=value,
                         passed on to aseSweepPlan.m and aseFit.sh
  --matlabBin <path>     [$matlabBin]
  --matlabCompiled <dir> Run the MATLAB steps and fits with a compiled build (bin/hemoCompile.sh)
  --matlabRuntime <dir>  MATLAB (or Runtime) root of that build's version
  --aseSubjDir <dir>     [$aseSubjDir]   (where finished runs are looked for)
  --fitsSubdir <dir>     [$fitsSubdir]
  --keepImages           Keep the per-window corrected image sets (sweeps/<name>/*_corr-w<W>) after a
                         successful --collect of a sweep with no subjects left. Default: deleted then
                         (about 0.5 GB per subject and window; a rerun rebuilds them)
  --saveSorted           Keep each fit's aseSorted (the data as fitted, for the viewer; about 65 MB per
                         run; fitOutputs group "sorted"). Default: not written in sweeps, unless a
                         condition's fit overrides set fitOutputs (e.g. "fitOutputs": [..., "sorted"])
  -h | --help
EOF
}

need_arg() { if [[ $# -lt 2 ]]; then echo "Error: $1 requires an argument" >&2; exit 1; fi; }

while [[ $# -gt 0 ]]; do
	case $1 in
		--spec)        need_arg "$@"; specFile=$2;   shift 2 ;;
		--sweepDir)    need_arg "$@"; plannedDir=$2; shift 2 ;;
		--prepSets)    need_arg "$@"; prepSubject=$2; shift 2 ;;
		--config|--set|--aseSubjDir|--fitsSubdir|--matlabBin|--matlabCompiled|--matlabRuntime)
		               need_arg "$@"; shift 2 ;;     # settings: read by ase_config_load
		--allSubjDir)  need_arg "$@"; allSubjDir=$2; shift 2 ;;
		--only)        need_arg "$@"; only=$2;       shift 2 ;;
		--dryRun)      dryRun=1; shift ;;
		--collect)     collect=1; shift ;;
		--status)      need_arg "$@"; statusOf=$2;   shift 2 ;;
		--saveSorted)  saveSorted=1; shift ;;
		--keepImages)  keepImages=1; shift ;;
		-h|--help)     usage; exit 0 ;;
		*) echo "Unknown option: $1 (use --help)" >&2; exit 1 ;;
	esac
done
if [[ -z $specFile && -z $statusOf && -z $plannedDir ]]; then usage; exit 1; fi
[[ -n $specFile && -n $plannedDir ]] && { echo "Error: give --spec or --sweepDir, not both" >&2; exit 1; }
[[ -n $prepSubject && -z $plannedDir ]] && { echo "Error: --prepSets needs --sweepDir (a planned sweep)" >&2; exit 1; }

# ---------- helpers ----------
now() { date +%s; }
clock() { date -d "@$1" '+%a %H:%M' 2>/dev/null || date -r "$1" '+%a %H:%M'; }
dur() {
	local s=${1%.*}; ((s < 0)) && s=0
	if ((s >= 3600)); then printf '%dh%02dm' $((s / 3600)) $(((s % 3600) / 60))
	else printf '%dm%02ds' $((s / 60)) $((s % 60)); fi
}
kv() { [[ -e $1 ]] && awk -F= -v k="$2" '$1 == k {sub(/^[^=]*=/, ""); print; exit}' "$1"; }
log() {
	local line="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
	echo "$line"
	[[ -n $sweepLog ]] && echo "$line" >> "$sweepLog"
}
mq() { local sq="'"; printf '%s' "${1//$sq/$sq$sq}"; }
json_s() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\t'/\\t}; s=${s//$'\n'/\\n}; printf '"%s"' "$s"; }
# json_obj key value [key value ...]: a JSON object of strings; a value "[a,b]" given as @list:a,b is an array
json_obj() {
	local out="" k v i items
	while [[ $# -gt 1 ]]; do
		k=$1; v=$2; shift 2
		if [[ $v == @list:* ]]; then
			items=""; IFS=',' read -r -a L <<< "${v#@list:}"
			for i in "${L[@]}"; do items+="${items:+, }$(json_s "$i")"; done
			out+="${out:+, }$(json_s "$k"): [$items]"
		else
			out+="${out:+, }$(json_s "$k"): $(json_s "$v")"
		fi
	done
	printf '{%s}\n' "$out"
}
# find MATLAB (not needed with a compiled build): shell aliases (e.g. zsh) are not visible to bash,
# so fall back to a standard install
find_matlab() {
	if [[ -n $matlabCompiled ]]; then
		[[ -x $matlabCompiled/run_hemoMatlab.sh ]] || { echo "Error: matlabCompiled has no run_hemoMatlab.sh: $matlabCompiled" >&2; return 1; }
		[[ -d $matlabRuntime ]] || { echo "Error: matlabRuntime (the build's MATLAB or Runtime root) not found: '$matlabRuntime'" >&2; return 1; }
		return 0
	fi
	command -v "$matlabBin" > /dev/null 2>&1 && return 0
	local found=""
	[[ $matlabBin == matlab ]] && found=$(ls -1d /Applications/MATLAB_R*.app/bin/matlab 2>/dev/null | sort | tail -n 1)
	if [[ -n $found && -x $found ]]; then matlabBin=$found; return 0; fi
	echo "Error: MATLAB executable not found: $matlabBin (set --matlabBin)" >&2; return 1
}
# matlab_entry <entry> <args JSON text>: hemoMatlab('<entry>', <args file>) with MATLAB or the compiled build
matlab_entry() {
	local entry=$1 af rc
	af=$(mktemp "${TMPDIR:-/tmp}/aseSweep_args.XXXXXX") || return 1
	printf '%s' "$2" > "$af"
	if [[ -n $matlabCompiled ]]; then
		# the build's cache in its own temporary folder, removed below: TMPDIR is /scratch/<job> in a
		# SLURM job; on the login node (planning) it would otherwise stay in /tmp
		local mcr
		mcr=$(mktemp -d "${TMPDIR:-/tmp}/mcr_cache.XXXXXX") || { rm -f "$af"; return 1; }
		env -u FREESURFER_HOME -u FSFAST_HOME MCR_CACHE_ROOT="$mcr" \
			"$matlabCompiled/run_hemoMatlab.sh" "$matlabRuntime" "$entry" "$af"
		rc=$?
		rm -rf "$mcr" "$af"
		return $rc
	else
		"$matlabBin" -batch "addpath(genpath('$(mq "$repoDir/matlab")')); hemoMatlab('$entry', '$(mq "$af")');"
	fi
	rc=$?
	rm -f "$af"
	return $rc
}

# owner_state <file with host=, pid=, job=>: alive, dead or unknown. A recorded SLURM job is asked
# about with squeue (works from any node); else the process, when it ran on this host; else unknown.
owner_state() {
	local f=$1 h p j out rc
	[[ -e $f ]] || { echo dead; return; }
	h=$(kv "$f" host); p=$(kv "$f" pid); j=$(kv "$f" job)
	if [[ -n $j ]] && command -v "$SQUEUE" > /dev/null 2>&1; then
		out=$("$SQUEUE" -h -j "$j" -o %T 2>&1); rc=$?
		if ((rc == 0)); then
			case $(echo $out) in
				"") echo dead ;;                                    # no longer in the queue
				PENDING*|RUNNING*|CONFIGURING*|COMPLETING*|SUSPENDED*|REQUEUE*|RESIZING*|SIGNALING*|STAGE_OUT*) echo alive ;;
				*) echo dead ;;                                     # COMPLETED, FAILED, TIMEOUT, CANCELLED, OUT_OF_MEMORY, NODE_FAIL, ...
			esac
			return
		fi
		[[ $out == *"Invalid job id"* ]] && { echo dead; return; }   # purged from the controller
	fi
	if [[ -n $h && $h == "$(hostname)" && -n $p ]]; then
		if kill -0 "$p" 2>/dev/null; then echo alive; else echo dead; fi
		return
	fi
	echo unknown
}

# a completed run of this subject with this tag (config_resolved.json is written after the fit)
subject_done() {
	local d
	for d in "$(ase_session_base "$1")/$fitsSubdir"/*_"$2"; do
		[[ -e $d/config_resolved.json ]] && return 0
	done
	return 1
}
# number of a unit's subjects without a completed run
count_todo() {
	local cond=$1 tag=$2 s n=0
	while IFS= read -r s; do
		[[ -z $s ]] && continue
		subject_done "$s" "$tag" || n=$((n + 1))
	done < "$sweepDir/units/$cond.subjects"
	echo $n
}
tag_of() { awk -F'\t' -v c="$1" 'NR > 1 && $1 == c {print $2; exit}' "$sweepDir/plan.tsv"; }
# unit_meas <cond> <tag>: "<seconds> <subjects fitted>" of the unit's latest run, so far (empty if none
# fitted yet): a finished run from its status file; a running one from its start, the subjects it had
# to fit then (todo) and those still without a run now. Includes the unit's prep (motion decisions,
# image sets), so it is wall time per subject.
unit_meas() {
	local sf="$sweepDir/units/$1.status" st s n t0 td
	st=$(kv "$sf" state)
	case $st in
		running)
			t0=$(kv "$sf" start); td=$(kv "$sf" todo)
			[[ -n $t0 && -n $td ]] || return 0
			n=$((td - $(count_todo "$1" "$2")))
			((n > 0)) && echo "$(( $(now) - t0 )) $n" ;;
		done|partial)
			s=$(kv "$sf" seconds); n=$(kv "$sf" fitted)
			[[ -n $s && -n $n ]] && ((n > 0)) && echo "$s $n" ;;
	esac
	return 0
}
# measured seconds per fitted subject, pooled over the sweep's units, running ones included (empty if
# none has fitted a subject yet)
measured_rate() {
	local cond tag m t=0 n=0
	while IFS=$'\t' read -r cond tag _; do
		[[ $cond == condition || -z $cond ]] && continue
		m=$(unit_meas "$cond" "$tag"); [[ -n $m ]] || continue
		t=$((t + ${m% *})); n=$((n + ${m#* }))
	done < "$sweepDir/plan.tsv"
	((n > 0)) && echo $((t / n))
	return 0
}
# median seconds per subject of earlier sweeps in the same folder (their manifests), as the first guess
prior_rate() {
	local m
	for m in "$(dirname "$sweepDir")"/*/manifest.tsv; do
		[[ -e $m && $m != "$sweepDir/manifest.tsv" ]] || continue
		awk -F'\t' 'NR > 1 && $11 ~ /^[0-9]+$/ && $11 > 0 {print $11}' "$m"
	done | sort -n | awk '{v[NR] = $1} END {if (NR) print v[int((NR + 1) / 2)]}'
}
# rate_now: measured, else earlier sweeps, else the spec's expectedSecPerSubject; rateSrc says which
# (call it directly, not in $( ), to keep rateSrc)
rate_now() {
	rateNow=$(measured_rate); rateSrc=measured
	[[ -n $rateNow ]] || { rateNow=$(prior_rate); rateSrc="median of earlier sweeps"; }
	[[ -n $rateNow ]] || { rateNow=$expectedSec; rateSrc="spec's guess"; }
}
hm() { date -d "@$1" '+%H:%M' 2>/dev/null || date -r "$1" '+%H:%M'; }

# progress table: one row per planned unit, live counts of finished runs. A running unit's end comes
# from its own measured time per subject (or the pooled one, marked ~, before its first subject).
# Units running at the same time (SLURM, or several runners): the sweep ends with the last of them,
# and units not started yet are listed apart; one runner: units one after another, times added up.
print_status() {
	local cond tag nS todo st start end secs row m per mark eta rem=0 r src nRun=0 par=0 runEnd=0 pendU=0 pendS=0
	rate_now; r=$rateNow; src=$rateSrc
	printf '%-36s %-9s %9s %9s %8s %8s %10s\n' condition state done duration started ends "per subj."
	while IFS=$'\t' read -r cond tag nS _; do
		[[ $cond == condition || -z $cond ]] && continue
		todo=$(count_todo "$cond" "$tag")
		local sf="$sweepDir/units/$cond.status"
		st=$(kv "$sf" state); [[ -z $st ]] && st=pending
		start=$(kv "$sf" start); end=$(kv "$sf" end); secs=$(kv "$sf" seconds)
		per=""; mark=""; eta=""
		if [[ $st == running ]]; then
			[[ $(owner_state "$sf") == dead ]] && st=stopped
			secs=$(( $(now) - start ))
		fi
		((todo == 0)) && [[ $st == pending ]] && st=done
		m=$(unit_meas "$cond" "$tag")
		[[ -n $m ]] && per=$(( ${m% *} / ${m#* } ))
		if [[ $st == running ]]; then
			nRun=$((nRun + 1)); [[ -n $(kv "$sf" job) ]] && par=1
			[[ -n $per ]] || { per=$r; mark="~"; }
			eta=$(( $(now) + todo * per ))
			((eta > runEnd)) && runEnd=$eta
		elif [[ $st == pending || $st == stopped ]] && ((todo > 0)); then
			pendU=$((pendU + 1)); pendS=$((pendS + todo))
		fi
		[[ -n $end && $st != running ]] && eta=$end
		row=$(printf '%-36s %-9s %4d/%-4d %9s %8s %8s %10s' "$cond" "$st" $((nS - todo)) "$nS" \
			"$([[ -n $secs ]] && dur "$secs")" "$([[ -n $start ]] && hm "$start")" \
			"$([[ -n $eta ]] && hm "$eta")" "$([[ -n $per ]] && echo "$mark$(dur "$per")")")
		echo "$row"
		rem=$((rem + todo))
	done < "$sweepDir/plan.tsv"
	((nRun > 1)) && par=1
	if ((par == 1)); then                              # units at the same time
		echo "Subject fits left: $rem. Running units: the last ends about $(clock "$runEnd") (each at its own measured time per subject)."
		((pendU > 0)) && echo "Not started: $pendU unit(s), $pendS subject fit(s); about $(dur $(( pendS / pendU * r ))) each once running ($(dur "$r") per subject, $src)."
	else                                               # one after another
		echo "Subject fits left: $rem; at $(dur "$r") per subject ($src): about $(dur $((rem * r))), ending about $(clock $(( $(now) + rem * r )))"
	fi
	echo "  (per subj.: wall time, the unit's prep included; ~: none of that unit fitted yet, the pooled rate)"
}

# ---------- motion sweeps: decisions and image sets ----------
# ensure_set <subject> <corr|raw> <nEchos> <raw files, comma-separated> <transforms> <base> <interp>
ensure_set() {
	local sb="$(ase_session_base "$1")" kind=$2 nE=$3 raws=$4 mat=$5 base=$6 interp=$7 e rawf tgt tmp
	local sub="sweeps/$name"                         # the sweep's own folder in the session
	[[ $nE =~ ^[1-9][0-9]*$ ]] || { echo "ensure_set: bad echo count '$nE' for $1" >> "$unitLog"; return 1; }
	mkdir -p "$sb/$sub" || return 1
	for ((e = 1; e <= nE; e++)); do                  # all there: nothing to build, no lock
		[[ -e $sb/$sub/ase_e${e}_proc_sw-${name}-${kind}.nii.gz ]] || break
	done
	((e > nE)) && return 0
	# one builder per subject and set (units can run at the same time, on other hosts): the others wait;
	# a lock older than 30 min is taken as left by a builder that ended
	setLock="$sb/$sub/.build_${kind}.lock"
	local waited=0
	while ! mkdir "$setLock" 2>/dev/null; do
		if [[ -n $(find "$setLock" -maxdepth 0 -mmin +30 2>/dev/null) ]]; then
			rm -rf "$setLock"; echo "ensure_set: $1: stale $kind lock removed" >> "$unitLog"; continue
		fi
		((waited == 0)) && echo "ensure_set: $1: waiting for another unit building the $kind set" >> "$unitLog"
		waited=1; sleep 5
	done
	for ((e = 1; e <= nE; e++)); do
		tgt="$sub/ase_e${e}_proc_sw-${name}-${kind}.nii.gz"
		[[ -e $sb/$tgt ]] && continue
		rawf=$(cut -d, -f"$e" <<< "$raws")
		tmp="$sub/ase_e${e}_proc_sw-${name}-${kind}.tmp_$(hostname -s)_$$.nii.gz"
		if [[ $kind == corr || $kind == corr-w* ]]; then          # corrected (a window's own too), else raw
			( cd "$sb" && 3dAllineate -1Dmatrix_apply "$mat" -source "$rawf" -master "$base" \
				-final "$interp" -prefix "$tmp" -overwrite ) >> "$unitLog" 2>&1
		else
			( cd "$sb" && 3dTcat -prefix "$tmp" -overwrite "$rawf" ) >> "$unitLog" 2>&1
		fi
		if [[ $? -ne 0 || ! -e $sb/$tmp ]]; then rm -f "$sb/$tmp"; rm -rf "$setLock"; setLock=""; return 1; fi
		mv -f "$sb/$tmp" "$sb/$tgt" || { rm -rf "$setLock"; setLock=""; return 1; }
	done
	rm -rf "$setLock"; setLock=""
	return 0
}
# win_info <subject> <W>: "<session window>|<anchors of window W>|<raw echo-1 NIfTI>|<volregOpts>|<base>" from the
# session's motion decision and header (anchors: 0-based sweep frames with dTE <= W, as asePreProcess.sh's
# motion_frames picks them); W in $1's second argument. python3: standard library only.
win_info() {
	python3 - "$(ase_session_base "$1")" "$2" "$rawNii" "$baseName" "$motionDecisionName" "$hdrFileName" <<-'PY'
	import json, os, sys
	sd, W, rawNii, base, decName, hdrName = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6]
	J = json.load(open(os.path.join(sd, decName)))
	h = json.load(open(os.path.join(sd, hdrName)))
	e = sorted(h["echos"], key=lambda x: x["echo"])[0]
	d = e["dTE_ms"]; nSweep = int(round(e["MaxDTE_ms"] / e["StepDTE_ms"])) + 1; nReps = len(d) // nSweep
	anchors = [f for f in range(nSweep * nReps) if d[f] <= W + 1e-9]
	raw = rawNii.replace("%SERIES%", str(e["series"]))
	print("%s|%s|%s|%s|%s" % (J["settings"]["anchorMaxDTE_ms"], ",".join(map(str, anchors)), raw, J["settings"]["volregOpts"], base))
	PY
}

# register_window <subject> <window>: the window's anchors registered to the base (3dvolreg, as
# asePreProcess.sh stage 7 part A) into the session's sweeps/<sweep>/ folder, once per subject and window
# (a lock, like the image sets); nothing for the session's own window
register_window() {
	local subj=$1 W=$2 sb="$(ase_session_base "$1")" sub="sweeps/$name" info sessW anch raw vro base mat par fr t0 waited=0
	info=$(win_info "$subj" "$W" 2>> "$unitLog") || { echo "register_window: $subj: cannot read its decision / header" >> "$unitLog"; return 1; }
	IFS='|' read -r sessW anch raw vro base <<< "$info"
	awk -v a="$W" -v b="$sessW" 'BEGIN { exit !(a - b < 1e-9 && b - a < 1e-9) }' && return 0   # the session's window
	[[ -n $anch ]] || { echo "register_window: $subj: no sweep frame has dTE <= $W ms" >> "$unitLog"; return 1; }
	mat="$sub/ase_e1_mc_anchor_mat_w$W.aff12.1D"; par="$sub/ase_e1_mc_anchor_w$W.1D"; fr="$sub/ase_e1_mc_anchor_w$W.frames"
	[[ -e $sb/$mat && -e $sb/$par && -e $sb/$fr ]] && return 0
	mkdir -p "$sb/$sub" || return 1
	setLock="$sb/$sub/.reg_w$W.lock"
	while ! mkdir "$setLock" 2>/dev/null; do
		if [[ -n $(find "$setLock" -maxdepth 0 -mmin +30 2>/dev/null) ]]; then rm -rf "$setLock"; continue; fi
		((waited == 0)) && echo "register_window: $subj: waiting for another unit registering window $W" >> "$unitLog"
		waited=1; sleep 5
	done
	if [[ ! -e $sb/$mat || ! -e $sb/$par || ! -e $sb/$fr ]]; then
		t0=$(now)
		# temporary names keep the .aff12.1D suffix last (3dvolreg adds it to a name without it)
		local tmat="$sub/.anchor_mat_w$W.tmp_$(hostname -s)_$$.aff12.1D" tpar="$sub/.anchor_w$W.tmp_$(hostname -s)_$$.1D"
		if ! ( cd "$sb" && 3dvolreg $vro -base "$base" -dfile "$tpar" -1Dmatrix_save "$tmat" \
				-prefix NULL "${raw}[$anch]" ) >> "$unitLog" 2>&1 || [[ ! -s $sb/$tmat || ! -s $sb/$tpar ]]; then
			rm -f "$sb/$tmat" "$sb/$tpar"; rm -rf "$setLock"; setLock=""
			echo "register_window: $subj: 3dvolreg of the window-$W anchors failed" >> "$unitLog"; return 1
		fi
		mv -f "$sb/$tmat" "$sb/$mat" && mv -f "$sb/$tpar" "$sb/$par" && echo "$anch" > "$sb/$fr" \
			|| { rm -rf "$setLock"; setLock=""; return 1; }
		log "  $subj: anchor window $W ms: $(awk -F, '{print NF}' <<< "$anch") anchor frames registered in $(dur $(( $(now) - t0 )))"
	fi
	rm -rf "$setLock"; setLock=""
	return 0
}

# prep_motion <cond> <tag> [<subject list> <result file>]: decisions for the subjects in the list
# (default units/<cond>.todo), then their image sets and links
prep_motion() {
	local cond=$1 tag=$2 todoF=${3:-$sweepDir/units/$1.todo} res=${4:-$sweepDir/units/$1.decisions.tsv} s sb t1 e
	local subj ok decision applied nEx rep nE raws mat base msg win kind
	while IFS= read -r s; do                               # no stale links or frame use from earlier attempts
		[[ -z $s ]] && continue
		sb="$(ase_session_base "$s")"
		rm -f "$sb/sweeps/$name/ase_frame_use_$tag.1D" "$sb/sweeps/$name/ase_motion_decision_$tag.json" "$sb/sweeps/$name"/ase_e*_proc_"$tag".nii.gz
	done < "$todoF"
	rm -f "$res"
	# an anchor window other than the session's: each subject's anchors registered for it first
	local W; W=$(kv "$sweepDir/units/$cond.motion" motionAnchorMaxDTE)
	if [[ -n $W ]]; then
		while IFS= read -r s; do
			[[ -z $s ]] && continue
			register_window "$s" "$W" || log "  $cond: $s: anchor registration for window $W ms failed (see $(basename "$unitLog"))"
		done < "$todoF"
	fi
	log "  $cond: motion decisions (MATLAB)"
	matlab_entry sweepMotionDecide "$(json_obj allSubjDir "$allSubjDir" subjects "$todoF" tag "$tag" \
		motionFile "$sweepDir/units/$cond.motion" resultFile "$res" aseSubjDir "$aseSubjDir" outDir "sweeps/$name" \
		hdrFileName "$hdrFileName" baseName "$baseName" rawNii "$rawNii" motionDecisionName "$motionDecisionName" \
		motionAnchorMatName "$motionAnchorMatName" motionAnchorParName "$motionAnchorParName" motionMatName "$motionMatName")" >> "$unitLog" 2>&1
	if [[ ! -s $res ]]; then log "  $cond: the motion decisions failed (see $(basename "$unitLog")); no subject can be fitted"; return 1; fi
	# rows in an order that starts at a different subject for each unit (its line in plan.tsv), so units
	# running at the same time build different subjects' image sets
	local rows=() nR i0 j uIdx
	while IFS= read -r j; do [[ -n $j && $j != subject$'\t'* ]] && rows+=("$j"); done < "$res"
	nR=${#rows[@]}
	uIdx=$(awk -F'\t' -v c="$cond" 'NR > 1 && $1 == c {print NR - 2; exit}' "$sweepDir/plan.tsv")
	i0=0; ((nR > 0)) && i0=$(( ${uIdx:-0} % nR ))
	for ((j = 0; j < nR; j++)); do
		IFS=$'\t' read -r subj ok decision applied nEx rep nE raws mat base msg win <<< "${rows[$(( (i0 + j) % nR ))]}"
		[[ -z $subj ]] && continue
		[[ $rep == - ]] && rep=""
		if [[ $ok != 1 ]]; then log "  $cond: $subj: no motion decision: $msg"; continue; fi
		kind=raw; [[ $decision == correct ]] && kind=corr
		[[ $kind == corr && -n $win && $win != - ]] && kind="corr-w$win"     # the window's own corrected set
		t1=$(now)
		if ! ensure_set "$subj" "$kind" "$nE" "$raws" "$mat" "$base" "$applied"; then
			log "  $cond: $subj: building the $kind image set failed (see $(basename "$unitLog"))"; continue
		fi
		sb="$(ase_session_base "$subj")"
		for ((e = 1; e <= nE; e++)); do
			ln -sfn "ase_e${e}_proc_sw-${name}-${kind}.nii.gz" "$sb/sweeps/$name/ase_e${e}_proc_$tag.nii.gz"
			[[ -e $sb/sweeps/$name/ase_e${e}_proc_$tag.nii.gz ]] || { log "  $cond: $subj: image link for echo $e is broken"; continue 2; }
		done
		t1=$(( $(now) - t1 ))
		log "  $cond: $subj: $decision, $nEx frame(s) excluded${rep:+, repetition $rep dropped}; $kind images$( ((t1 > 1)) && printf ' (ready in %s)' "$(dur "$t1")")"
	done
	return 0
}

# run_collect: metrics of every completed run (MATLAB); a sensitivity sweep: its tables and figures
run_collect() {
	if [[ $(kv "$sweepDir/sweep.env" analysis) == sensitivity ]]; then
		log "Collecting the sensitivity tables and figures (aseSweepSensitivity.m) into $sweepDir/sensitivity"
		if matlab_entry sweepSensitivity "$(json_obj sweep "$sweepDir" aseSubjDir "$aseSubjDir" fitsSubdir "$fitsSubdir")" \
			>> "$sweepDir/logs/collect.log" 2>&1; then
			log "Metrics written: $sweepDir/sensitivity (values.csv, summary.csv, slopes.csv, sensitivity_*.png)"
		else
			log "Collecting the metrics failed: see $sweepDir/logs/collect.log"; return 1
		fi
		return 0
	fi
	log "Collecting metrics (aseSweepCollect.m) into $sweepDir/metrics"
	if matlab_entry sweepCollect "$(json_obj sweep "$sweepDir" aseSubjDir "$aseSubjDir" fitsSubdir "$fitsSubdir" \
		brainMaskName "$brainMaskName" motionDecisionName "$motionDecisionName" xventName "$(ase_grid_name "$xventName")" asegName "$(ase_grid_name "${segNames%%,*}")")" \
		>> "$sweepDir/logs/collect.log" 2>&1; then
		log "Metrics written: $sweepDir/metrics (metrics.csv, summary.csv, sweep_metrics.png)"
	else
		log "Collecting the metrics failed: see $sweepDir/logs/collect.log"; return 1
	fi
}

# prune_sets: after a successful collect, when no unit has subjects left, delete the per-window corrected
# image sets (ase_e*_proc_sw-<name>-corr-w<W>.nii.gz) in each session's sweeps/<name>/ folder and the
# links left pointing at nothing. They are only for fitting; the motion decisions, frame-use files, the
# shared corrected and raw sets and every fit stay. --keepImages keeps them.
prune_sets() {
	((keepImages == 1)) && return 0
	local cond tag nS ov d f n=0 kb=0 sz
	while IFS=$'\t' read -r cond tag nS ov; do
		[[ $cond == condition || -z $cond ]] && continue
		if [[ ! -e $sweepDir/units/$cond.subjects ]] || (( $(count_todo "$cond" "$tag") > 0 )); then
			log "Per-window image sets kept: unit $cond has subjects left to fit"; return 0
		fi
	done < "$sweepDir/plan.tsv"
	for d in "$allSubjDir"/sub-*/ses-*/"$aseSubjDir/sweeps/$name"; do
		[[ -d $d ]] || continue
		for f in "$d"/ase_e*_proc_sw-"$name"-corr-w*.nii.gz; do
			[[ -f $f && ! -L $f ]] || continue
			sz=$(du -k "$f" 2>/dev/null | cut -f1); kb=$((kb + ${sz:-0})); n=$((n + 1))
			rm -f "$f"
		done
		for f in "$d"/*; do [[ -L $f && ! -e $f ]] && rm -f "$f"; done
	done
	((n > 0)) && log "Deleted $n per-window image set file(s), $((kb / 1024)) MB (--keepImages keeps them)"
	return 0
}

# write_manifest: manifest.tsv from the plan and the unit status files (written whole, then moved into
# place: units running at the same time each write it at their end)
write_manifest() {
	local cond tag nS ov sf left st s e tmp="$sweepDir/manifest.tsv.tmp_$(hostname -s)_$$"
	{
		printf 'condition\ttag\tstate\tnSubjects\tnDone\tstart\tend\tseconds\tfitted\tfailed\tsecPerSubject\tfitOverrides\n'
		while IFS=$'\t' read -r cond tag nS ov; do
			[[ $cond == condition || -z $cond ]] && continue
			sf="$sweepDir/units/$cond.status"; left=$(count_todo "$cond" "$tag")
			st=$(kv "$sf" state); [[ -z $st ]] && st=pending
			s=$(kv "$sf" start); e=$(kv "$sf" end)
			printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$cond" "$tag" "$st" "$nS" $((nS - left)) \
				"$([[ -n $s ]] && clock "$s")" "$([[ -n $e ]] && clock "$e")" "$(kv "$sf" seconds)" "$(kv "$sf" fitted)" \
				"$(kv "$sf" failed)" "$(kv "$sf" secPerSubject)" "$ov"
		done < "$sweepDir/plan.tsv"
	} > "$tmp" && mv -f "$tmp" "$sweepDir/manifest.tsv"
}

# ---------- status only ----------
if [[ -n $statusOf ]]; then
	if [[ -d $statusOf ]]; then
		sweepDir=$(cd "$statusOf" && pwd)
		allSubjDir=$(cd "$sweepDir/../.." && pwd)
	else
		[[ -z $allSubjDir ]] && allSubjDir=$cfgAllSubjDir
		sweepDir="$allSubjDir/$sweepRoot/$statusOf"
	fi
	[[ -e $sweepDir/plan.tsv ]] || { echo "Error: no sweep plan in $sweepDir" >&2; exit 1; }
	sweepLog=""
	expectedSec=$(kv "$sweepDir/sweep.env" expectedSecPerSubject); expectedSec=${expectedSec%.*}
	echo "Sweep $(kv "$sweepDir/sweep.env" name): $sweepDir"
	print_status
	if ((collect == 1)); then
		sweepLog="$sweepDir/sweep.log"
		write_manifest
		find_matlab || exit 1
		run_collect || exit 1
		name=$(kv "$sweepDir/sweep.env" name)
		[[ -n $name ]] && prune_sets
	fi
	exit 0
fi

find_matlab || exit 1
if [[ -n $plannedDir ]]; then
	# ---------- a sweep planned before: its plan as it is ----------
	[[ -d $plannedDir && -e $plannedDir/plan.tsv && -e $plannedDir/sweep.env ]] \
		|| { echo "Error: no sweep plan in $plannedDir (plan it with --spec first)" >&2; exit 1; }
	sweepDir=$(cd "$plannedDir" && pwd)
	allSubjDir=$(cd "$sweepDir/../.." && pwd)
	name=$(kv "$sweepDir/sweep.env" name)
	sweepRel="$(basename "$(dirname "$sweepDir")")/$(basename "$sweepDir")"
	specFile="$sweepDir/spec.json"
	units=$(kv "$sweepDir/sweep.env" units)
	if [[ -n $only ]]; then                                # these units, in the plan's order
		sel=""
		for c in ${units//,/ }; do [[ ",$only," == *",$c,"* ]] && sel+="${sel:+,}$c"; done
		for c in ${only//,/ }; do
			[[ ",$units," == *",$c,"* ]] || { echo "Error: no unit $c in the plan of $sweepDir" >&2; exit 1; }
		done
		units=$sel
	fi
else
	# ---------- plan (MATLAB) ----------
	[[ -e $specFile ]] || { echo "Error: spec not found: $specFile" >&2; exit 1; }
	specFile=$(cd "$(dirname "$specFile")" && pwd)/$(basename "$specFile")
	info=$(mktemp)
	planArgs=(specFile "$specFile" allSubjDir "$allSubjDir" infoFile "$info" repo "$repoDir")
	planCfg=$(mktemp); ase_config_resolve "$planCfg"; planArgs+=(config "$planCfg")
	[[ -n $only ]] && planArgs+=(only "@list:$only")
	echo "Planning the sweep (MATLAB)..."
	matlab_entry sweepPlan "$(json_obj "${planArgs[@]}")" \
		|| { echo "Error: planning failed (see above)" >&2; rm -f "$info" "$planCfg"; exit 1; }
	rm -f "$planCfg"
	sweepDir=$(kv "$info" sweepDir); allSubjDir=$(kv "$info" allSubjDir); name=$(kv "$info" name); sweepRel=$(kv "$info" sweepRel)
	rm -f "$info"
	[[ -n $sweepDir && -e $sweepDir/plan.tsv ]] || { echo "Error: the planner wrote no plan" >&2; exit 1; }
	units=$(kv "$sweepDir/sweep.env" units)
fi
sweepLog="$sweepDir/sweep.log"
expectedSec=$(kv "$sweepDir/sweep.env" expectedSecPerSubject); expectedSec=${expectedSec%.*}
isMotion=$(kv "$sweepDir/sweep.env" motion)
if [[ $isMotion == 1 ]]; then
	for t in 3dAllineate 3dTcat; do
		command -v $t > /dev/null 2>&1 || { echo "Error: motion sweep needs AFNI ($t not on PATH)" >&2; exit 1; }
	done
fi

if ((dryRun == 1)); then
	echo "Dry run: sweep $name in $sweepDir"
	print_status
	exit 0
fi

# ---------- image sets of one subject (--prepSets) ----------
if [[ -n $prepSubject ]]; then
	[[ $isMotion == 1 ]] || { echo "Sweep $name has no motion conditions: no image sets to build"; exit 0; }
	setLock=""
	trap '[[ -n $setLock ]] && rm -rf "$setLock"' EXIT
	trap 'log "Interrupted"; exit 130' INT TERM
	unitLog="$sweepDir/logs/sets_$prepSubject.log"
	echo "===== $(date) image sets of $prepSubject =====" >> "$unitLog"
	t0=$(now); nPrep=0; nFail=0
	for cond in ${units//,/ }; do
		tag=$(tag_of "$cond")
		grep -qxF -- "$prepSubject" "$sweepDir/units/$cond.subjects" 2>/dev/null || continue
		subject_done "$prepSubject" "$tag" && continue          # fitted already: needs nothing
		tf="$sweepDir/units/.sets_${prepSubject}_$cond.todo"; rf="$sweepDir/units/.sets_${prepSubject}_$cond.tsv"
		echo "$prepSubject" > "$tf"
		if prep_motion "$cond" "$tag" "$tf" "$rf" && [[ -e $(ase_session_base "$prepSubject")/sweeps/$name/ase_e1_proc_$tag.nii.gz ]]; then
			nPrep=$((nPrep + 1))
		else
			nFail=$((nFail + 1))
		fi
		rm -f "$tf" "$rf"
	done
	log "  sets $prepSubject: $nPrep unit(s) ready, $nFail failed, in $(dur $(( $(now) - t0 )))"
	((nFail == 0)) || exit 1
	exit 0
fi

# ---------- run ----------
heldLock=""; setLock=""
cleanup() { [[ -n $heldLock ]] && rm -rf "$heldLock"; [[ -n $setLock ]] && rm -rf "$setLock"; }
trap cleanup EXIT
trap 'log "Interrupted"; exit 130' INT TERM

unitList=()
IFS=',' read -r -a unitList <<< "$units"
nU=${#unitList[@]}
totalTodo=0
for cond in "${unitList[@]}"; do totalTodo=$((totalTodo + $(count_todo "$cond" "$(tag_of "$cond")"))); done
rate_now; r=$rateNow
log "Sweep $name: $nU unit(s), $totalTodo subject fit(s) to do; about $(dur $((totalTodo * r))) at $(dur "$r") per subject ($rateSrc), ending about $(clock $(( $(now) + totalTodo * r )))"
log "  folder $sweepDir; spec $specFile"

k=0; nPartial=0
for cond in "${unitList[@]}"; do
	k=$((k + 1))
	tag=$(tag_of "$cond")
	ud="$sweepDir/units"; sf="$ud/$cond.status"

	# lock: one runner per unit. A lock whose owner has ended is taken over: its SLURM job is no longer
	# running (squeue, from any node), or its process on this host has ended
	lock="$ud/$cond.lock"
	if ! mkdir "$lock" 2>/dev/null; then
		# a runner writes its owner file right after taking the lock: none after a short wait = stale
		[[ -e $lock/owner ]] || sleep 2
		lh=$(kv "$lock/owner" host); lp=$(kv "$lock/owner" pid); lj=$(kv "$lock/owner" job)
		lst=$(owner_state "$lock/owner")
		if [[ $lst == dead ]]; then
			rm -rf "$lock"; mkdir "$lock" || { log "Unit $cond: cannot take its lock; skipped"; continue; }
			log "Unit $cond: stale lock removed (process $lp on $lh${lj:+, SLURM job $lj})"
		elif [[ $lst == alive ]]; then
			log "Unit $cond: already running (host $lh, process $lp${lj:+, SLURM job $lj}); skipped"; continue
		else
			log "Unit $cond: locked by process $lp on $lh, which cannot be checked from here; skipped. If it is not running, remove $lock"
			continue
		fi
	fi
	heldLock=$lock
	printf 'host=%s\npid=%s\njob=%s\n' "$(hostname)" "$$" "$slurmJob" > "$lock/owner"

	todoFile="$ud/$cond.todo"; : > "$todoFile"; nTodo=0; nS=0
	while IFS= read -r s; do
		[[ -z $s ]] && continue
		nS=$((nS + 1))
		subject_done "$s" "$tag" || { echo "$s" >> "$todoFile"; nTodo=$((nTodo + 1)); }
	done < "$ud/$cond.subjects"
	if ((nTodo == 0)); then
		[[ $(kv "$sf" state) == done ]] || printf 'state=done\nfitted=0\n' > "$sf"
		log "Unit $k/$nU $cond: up to date ($nS of $nS subjects have a run tagged $tag)"
		rm -rf "$lock"; heldLock=""; continue
	fi

	rate_now; r=$rateNow
	later=$((totalTodo - nTodo))
	t0=$(now)
	sweepEnd=""; ((nU > 1)) && sweepEnd="; sweep ends about $(clock $((t0 + totalTodo * r)))"
	log "Unit $k/$nU $cond: $nTodo of $nS subjects to fit (tag $tag); unit about $(dur $((nTodo * r))) at $(dur "$r") per subject ($rateSrc), ends about $(clock $((t0 + nTodo * r)))$sweepEnd"
	printf 'state=running\nstart=%s\nhost=%s\npid=%s\njob=%s\ntodo=%s\n' "$t0" "$(hostname)" "$$" "$slurmJob" "$nTodo" > "$sf"

	unitLog="$sweepDir/logs/$cond.log"
	echo "===== $(date) unit $cond =====" >> "$unitLog"
	[[ $isMotion == 1 ]] && prep_motion "$cond" "$tag"
	args=()
	while IFS= read -r a; do [[ -n $a ]] && args+=("$a"); done < "$ud/$cond.args"
	cfg=(${configArgs[@]+"${configArgs[@]}"})      # the same settings (study file, --set, flags)
	# sweeps do not keep the fitted data (aseSorted, fitOutputs group "sorted") unless asked: --saveSorted,
	# or the condition sets fitOutputs itself
	case " ${args[*]-} " in
		*fitOutputs=*) ;;
		*) ((saveSorted == 1)) || cfg+=(--fit "fitOutputs=$(python3 "$aseLibDir/hemoConfig.py" get ase.fit.fitOutputs \
			${configArgs[@]+"${configArgs[@]}"} | tr ',' '\n' | grep -vx sorted | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().split()))')") ;;
	esac
	bash "$scriptDir/aseFit.sh" --allSubjDir "$allSubjDir" --dataList "$sweepRel/units/$cond.todo" \
		--logPrefix "$allSubjDir/$sweepRel/logs/fitASE_failures_$cond" "${cfg[@]}" "${args[@]}" 2>&1 \
		| tee -a "$unitLog" \
		| { c=0; skip=0; seen=''; while IFS= read -r line; do
			case $line in
				"Current Subject: "*)
					# printed by runWithProgress after each subject that finished ("Current Subject: <id> (i/n)");
					# subjects that failed print nothing, so count finished ones here
					sid=${line#Current Subject: }; sid=${sid% (*}
					c=$((c + 1)); el=$(( $(now) - t0 )); per=$((el / c))
					sweepEnd=""; ((nU > 1)) && sweepEnd="; sweep ends about $(clock $(( $(now) + per * (nTodo - c + later) )))"
					log "  $cond: $c of $nTodo fitted ($sid); $(dur "$per") per subject (measured); unit ends about $(clock $((t0 + per * nTodo)))$sweepEnd"
					;;
				"ERROR for "*|"Error"*) log "  $cond: $line" ;;
				"Skipping "*)                              # aseFit repeats skips in its summary: log once
					skip=0; case $seen in *"|$line|"*) ;; *) skip=1; seen+="|$line|"; log "  $cond: $line" ;; esac ;;
				"  - "*) ((skip == 1)) && log "  $cond: $line" ;;
				*) skip=0 ;;
			esac
		done; }
	fitStatus=${PIPESTATUS[0]}

	t1=$(now); secs=$((t1 - t0))
	left=$(count_todo "$cond" "$tag"); fitted=$((nTodo - left))
	state=done; ((left > 0)) && { state=partial; nPartial=$((nPartial + 1)); }
	per=""; ((fitted > 0)) && per=$((secs / fitted))
	printf 'state=%s\nstart=%s\nend=%s\nseconds=%s\ntodo=%s\nfitted=%s\nfailed=%s\nsecPerSubject=%s\naseFitStatus=%s\n' \
		"$state" "$t0" "$t1" "$secs" "$nTodo" "$fitted" "$left" "$per" "$fitStatus" > "$sf"
	totalTodo=$((totalTodo - fitted - left))
	msg="Unit $k/$nU $cond: $state in $(dur "$secs"): $fitted fitted, $left without a run"
	((left > 0)) && msg+=" (see logs/$cond.log and logs/fitASE_failures_${cond}_*.txt)"
	log "$msg"
	if ((k < nU)); then
		rate_now; r=$rateNow
		log "  sweep: $totalTodo subject fit(s) left; at $(dur "$r") per subject ($rateSrc): ends about $(clock $(( $(now) + totalTodo * r )))"
	fi
	rm -rf "$lock"; heldLock=""
done

# ---------- manifest ----------
write_manifest
log "Sweep $name finished: $nU unit(s), $nPartial with subjects left; manifest $sweepDir/manifest.tsv"
((collect == 1)) && run_collect && ((nPartial == 0)) && prune_sets
((nPartial > 0)) && exit 2
exit 0
