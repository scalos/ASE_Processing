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
#   - Motion sweeps (a "motion" block in the spec): before fitting, each subject of a unit is decided
#     again from the session's anchor registration, in each session's sweeps/<sweep>/ folder
#     (since 2026-12-02; before, in the session folder itself) (aseSweepMotionDecide.m: ase_frame_use_<tag>.1D,
#     ase_motion_decision_<tag>.json), and ase_eK_proc_<tag>.nii.gz is linked to the sweep's corrected
#     or raw image set (ase_eK_proc_sw-<sweep>-corr|raw.nii.gz, built once per subject with AFNI, as
#     asePreProcess.sh stage 7 does). The session's own files are not touched.
# Written for basic bash (no mapfile, no associative arrays, no external dependencies).

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"

specFile=""
allSubjDir=""
statusOf=""
only=""
dryRun=0
collect=0
configFile=""
matlabBin=matlab
aseSubjDir=session_ase
fitsSubdir=fits
sweepRoot=sweeps

usage() {
cat <<EOF
Usage:
  $0 --spec <file.json> [options]     plan and run a sweep
  $0 --status <name|sweepDir> [--allSubjDir <path>]

Options:
  --spec <file>          Sweep spec (see CoreMatFiles/aseSweepPlan.m; examples in calibration/sweeps/)
  --allSubjDir <path>    Subjects folder (default: the spec's allSubjDir, then the config's)
  --only <c1,c2,...>     Run only these conditions
  --dryRun               Plan and print the progress table and time estimate; fit nothing
  --collect              After the units: metrics, summaries and figure (aseSweepCollect.m) in
                         <sweepDir>/metrics. Alone with --status <name>: collect only, no fitting
  --status <name|dir>    Print the progress table of a sweep (name in <allSubjDir>/$sweepRoot, or its folder)
  --config <file>        Config passed to aseSweepPlan.m and aseFit.sh (default: BashFiles/ase_config.json)
  --matlabBin <path>     [$matlabBin]
  --aseSubjDir <dir>     [$aseSubjDir]   (where finished runs are looked for)
  --fitsSubdir <dir>     [$fitsSubdir]
  -h | --help
EOF
}

need_arg() { if [[ $# -lt 2 ]]; then echo "Error: $1 requires an argument" >&2; exit 1; fi; }

while [[ $# -gt 0 ]]; do
	case $1 in
		--spec)        need_arg "$@"; specFile=$2;   shift 2 ;;
		--allSubjDir)  need_arg "$@"; allSubjDir=$2; shift 2 ;;
		--only)        need_arg "$@"; only=$2;       shift 2 ;;
		--dryRun)      dryRun=1; shift ;;
		--collect)     collect=1; shift ;;
		--status)      need_arg "$@"; statusOf=$2;   shift 2 ;;
		--config)      need_arg "$@"; configFile=$2; shift 2 ;;
		--matlabBin)   need_arg "$@"; matlabBin=$2;  shift 2 ;;
		--aseSubjDir)  need_arg "$@"; aseSubjDir=$2; shift 2 ;;
		--fitsSubdir)  need_arg "$@"; fitsSubdir=$2; shift 2 ;;
		-h|--help)     usage; exit 0 ;;
		*) echo "Unknown option: $1 (use --help)" >&2; exit 1 ;;
	esac
done
if [[ -z $specFile && -z $statusOf ]]; then usage; exit 1; fi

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

# a completed run of this subject with this tag (config_resolved.json is written after the fit)
subject_done() {
	local d
	for d in "$allSubjDir/$1/$aseSubjDir/$fitsSubdir"/*_"$2"; do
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
# measured seconds per fitted subject over the sweep's finished units (empty if none yet)
measured_rate() {
	local f s t=0 n=0
	for f in "$sweepDir"/units/*.status; do
		[[ -e $f ]] || continue
		s=$(kv "$f" seconds); [[ -n $s ]] || continue
		n2=$(kv "$f" fitted); [[ -n $n2 && $n2 -gt 0 ]] || continue
		t=$((t + s)); n=$((n + n2))
	done
	((n > 0)) && echo $((t / n))
}
rate_now() { local r; r=$(measured_rate); if [[ -n $r ]]; then echo "$r"; else echo "$expectedSec"; fi; }
rate_src() { if [[ -n $(measured_rate) ]]; then echo measured; else echo expected; fi; }
config_allSubjDir() {
	local c=${configFile:-$scriptDir/ase_config.json}
	[[ -e $c ]] && sed -n 's/^[[:space:]]*"allSubjDir"[[:space:]]*:[[:space:]]*"\(.*\)".*/\1/p' "$c" | head -n 1
}

# progress table: one row per planned unit, live counts of finished runs
print_status() {
	local cond tag nS todo st start end secs fitted rem=0 row
	printf '%-44s %-9s %9s %10s %16s %16s\n' condition state done duration started ended
	while IFS=$'\t' read -r cond tag nS _; do
		[[ $cond == condition || -z $cond ]] && continue
		todo=$(count_todo "$cond" "$tag")
		local sf="$sweepDir/units/$cond.status"
		st=$(kv "$sf" state); [[ -z $st ]] && st=pending
		start=$(kv "$sf" start); end=$(kv "$sf" end); secs=$(kv "$sf" seconds)
		if [[ $st == running ]]; then
			local pid host; pid=$(kv "$sf" pid); host=$(kv "$sf" host)
			if [[ $host == "$(hostname)" ]] && ! kill -0 "$pid" 2>/dev/null; then st=stopped; fi
			secs=$(( $(now) - start ))
		fi
		((todo == 0)) && [[ $st == pending ]] && st=done
		row=$(printf '%-44s %-9s %4d/%-4d %10s %16s %16s' "$cond" "$st" $((nS - todo)) "$nS" \
			"$([[ -n $secs ]] && dur "$secs")" "$([[ -n $start ]] && clock "$start")" \
			"$([[ -n $end && $st != running ]] && clock "$end")")
		echo "$row"
		rem=$((rem + todo))
	done < "$sweepDir/plan.tsv"
	local r; r=$(rate_now)
	echo "Subject fits left: $rem; at $(dur "$r") per subject ($(rate_src)): about $(dur $((rem * r))), ending about $(clock $(( $(now) + rem * r )))"
}

# ---------- motion sweeps: decisions and image sets ----------
# ensure_set <subject> <corr|raw> <nEchos> <raw files, comma-separated> <transforms> <base> <interp>
ensure_set() {
	local sb="$allSubjDir/$1/$aseSubjDir" kind=$2 nE=$3 raws=$4 mat=$5 base=$6 interp=$7 e rawf tgt tmp
	local sub="sweeps/$name"                         # the sweep's own folder in the session
	[[ $nE =~ ^[1-9][0-9]*$ ]] || { echo "ensure_set: bad echo count '$nE' for $1" >> "$unitLog"; return 1; }
	mkdir -p "$sb/$sub" || return 1
	for ((e = 1; e <= nE; e++)); do
		tgt="$sub/ase_e${e}_proc_sw-${name}-${kind}.nii.gz"
		[[ -e $sb/$tgt ]] && continue
		rawf=$(cut -d, -f"$e" <<< "$raws")
		tmp="$sub/ase_e${e}_proc_sw-${name}-${kind}.tmp$$.nii.gz"
		if [[ $kind == corr ]]; then
			( cd "$sb" && 3dAllineate -1Dmatrix_apply "$mat" -source "$rawf" -master "$base" \
				-final "$interp" -prefix "$tmp" -overwrite ) >> "$unitLog" 2>&1
		else
			( cd "$sb" && 3dTcat -prefix "$tmp" -overwrite "$rawf" ) >> "$unitLog" 2>&1
		fi
		if [[ $? -ne 0 || ! -e $sb/$tmp ]]; then rm -f "$sb/$tmp"; return 1; fi
		mv -f "$sb/$tmp" "$sb/$tgt" || return 1
	done
	return 0
}
# prep_motion <cond> <tag>: decisions for the subjects in units/<cond>.todo, then image links
prep_motion() {
	local cond=$1 tag=$2 res="$sweepDir/units/$1.decisions.tsv" s sb t1 e
	local subj ok decision applied nEx rep nE raws mat base msg kind
	while IFS= read -r s; do                               # no stale links or frame use from earlier attempts
		[[ -z $s ]] && continue
		sb="$allSubjDir/$s/$aseSubjDir"
		rm -f "$sb/sweeps/$name/ase_frame_use_$tag.1D" "$sb/sweeps/$name/ase_motion_decision_$tag.json" "$sb/sweeps/$name"/ase_e*_proc_"$tag".nii.gz
	done < "$sweepDir/units/$cond.todo"
	rm -f "$res"
	log "  $cond: motion decisions (MATLAB)"
	"$matlabBin" -batch "addpath(genpath('$(mq "$repoDir/CoreMatFiles")'), genpath('$(mq "$repoDir/Aux_Mat_Functions")')); aseSweepMotionDecide('$(mq "$allSubjDir")', '$(mq "$sweepDir/units/$cond.todo")', '$tag', '$(mq "$sweepDir/units/$cond.motion")', 'resultFile', '$(mq "$res")', 'aseSubjDir', '$(mq "$aseSubjDir")', 'outDir', 'sweeps/$(mq "$name")');" >> "$unitLog" 2>&1
	if [[ ! -s $res ]]; then log "  $cond: the motion decisions failed (see logs/$cond.log); no subject can be fitted"; return 1; fi
	while IFS=$'\t' read -r subj ok decision applied nEx rep nE raws mat base msg; do
		[[ $subj == subject || -z $subj ]] && continue
		[[ $rep == - ]] && rep=""
		if [[ $ok != 1 ]]; then log "  $cond: $subj: no motion decision: $msg"; continue; fi
		kind=raw; [[ $decision == correct ]] && kind=corr
		t1=$(now)
		if ! ensure_set "$subj" "$kind" "$nE" "$raws" "$mat" "$base" "$applied"; then
			log "  $cond: $subj: building the $kind image set failed (see logs/$cond.log)"; continue
		fi
		sb="$allSubjDir/$subj/$aseSubjDir"
		for ((e = 1; e <= nE; e++)); do
			ln -sfn "ase_e${e}_proc_sw-${name}-${kind}.nii.gz" "$sb/sweeps/$name/ase_e${e}_proc_$tag.nii.gz"
			[[ -e $sb/sweeps/$name/ase_e${e}_proc_$tag.nii.gz ]] || { log "  $cond: $subj: image link for echo $e is broken"; continue 2; }
		done
		t1=$(( $(now) - t1 ))
		log "  $cond: $subj: $decision, $nEx frame(s) excluded${rep:+, repetition $rep dropped}; $kind images$( ((t1 > 1)) && printf ' (built in %s)' "$(dur "$t1")")"
	done < "$res"
	return 0
}

# run_collect: metrics of every completed run (MATLAB)
run_collect() {
	log "Collecting metrics (aseSweepCollect.m) into $sweepDir/metrics"
	if "$matlabBin" -batch "addpath('$(mq "$repoDir/CoreMatFiles")'); aseSweepCollect('$(mq "$sweepDir")', 'aseSubjDir', '$(mq "$aseSubjDir")', 'fitsSubdir', '$(mq "$fitsSubdir")');" \
		>> "$sweepDir/logs/collect.log" 2>&1; then
		log "Metrics written: $sweepDir/metrics (metrics.csv, summary.csv, sweep_metrics.png)"
	else
		log "Collecting the metrics failed: see $sweepDir/logs/collect.log"; return 1
	fi
}

# ---------- status only ----------
if [[ -n $statusOf ]]; then
	if [[ -d $statusOf ]]; then
		sweepDir=$(cd "$statusOf" && pwd)
		allSubjDir=$(cd "$sweepDir/../.." && pwd)
	else
		[[ -z $allSubjDir ]] && allSubjDir=$(config_allSubjDir)
		sweepDir="$allSubjDir/$sweepRoot/$statusOf"
	fi
	[[ -e $sweepDir/plan.tsv ]] || { echo "Error: no sweep plan in $sweepDir" >&2; exit 1; }
	sweepLog=""
	expectedSec=$(kv "$sweepDir/sweep.env" expectedSecPerSubject); expectedSec=${expectedSec%.*}
	echo "Sweep $(kv "$sweepDir/sweep.env" name): $sweepDir"
	print_status
	if ((collect == 1)); then
		sweepLog="$sweepDir/sweep.log"
		if ! command -v "$matlabBin" > /dev/null 2>&1; then
			found=$(ls -1d /Applications/MATLAB_R*.app/bin/matlab 2>/dev/null | sort | tail -n 1)
			[[ -n $found ]] && matlabBin=$found
		fi
		run_collect || exit 1
	fi
	exit 0
fi

# ---------- plan (MATLAB) ----------
# locate matlab: shell aliases (e.g. zsh) are not visible to bash, so fall back to a standard install
if ! command -v "$matlabBin" > /dev/null 2>&1; then
	found=""
	[[ $matlabBin == matlab ]] && found=$(ls -1d /Applications/MATLAB_R*.app/bin/matlab 2>/dev/null | sort | tail -n 1)
	if [[ -n $found && -x $found ]]; then matlabBin=$found
	else echo "Error: MATLAB executable not found: $matlabBin (set --matlabBin)" >&2; exit 1; fi
fi
[[ -e $specFile ]] || { echo "Error: spec not found: $specFile" >&2; exit 1; }
specFile=$(cd "$(dirname "$specFile")" && pwd)/$(basename "$specFile")
info=$(mktemp)
onlyArg=""
if [[ -n $only ]]; then onlyArg=", 'only', [\"${only//,/\",\"}\"]"; fi
cfgArg=""; [[ -n $configFile ]] && cfgArg=", 'config', '$(mq "$configFile")'"
echo "Planning the sweep (MATLAB)..."
"$matlabBin" -batch "addpath(genpath('$(mq "$repoDir/CoreMatFiles")'), genpath('$(mq "$repoDir/Aux_Mat_Functions")')); aseSweepPlan('$(mq "$specFile")', 'allSubjDir', '$(mq "$allSubjDir")', 'infoFile', '$(mq "$info")'${cfgArg}${onlyArg});" \
	|| { echo "Error: planning failed (see above)" >&2; rm -f "$info"; exit 1; }
sweepDir=$(kv "$info" sweepDir); allSubjDir=$(kv "$info" allSubjDir); name=$(kv "$info" name); sweepRel=$(kv "$info" sweepRel)
rm -f "$info"
[[ -n $sweepDir && -e $sweepDir/plan.tsv ]] || { echo "Error: the planner wrote no plan" >&2; exit 1; }
sweepLog="$sweepDir/sweep.log"
expectedSec=$(kv "$sweepDir/sweep.env" expectedSecPerSubject); expectedSec=${expectedSec%.*}
units=$(kv "$sweepDir/sweep.env" units)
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

# ---------- run ----------
heldLock=""
cleanup() { [[ -n $heldLock ]] && rm -rf "$heldLock"; }
trap cleanup EXIT
trap 'log "Interrupted"; exit 130' INT TERM

unitList=()
IFS=',' read -r -a unitList <<< "$units"
nU=${#unitList[@]}
totalTodo=0
for cond in "${unitList[@]}"; do totalTodo=$((totalTodo + $(count_todo "$cond" "$(tag_of "$cond")"))); done
r=$(rate_now)
log "Sweep $name: $nU unit(s), $totalTodo subject fit(s) to do; about $(dur $((totalTodo * r))) at $(dur "$r") per subject ($(rate_src)), ending about $(clock $(( $(now) + totalTodo * r )))"
log "  folder $sweepDir; spec $specFile"

k=0; nPartial=0
for cond in "${unitList[@]}"; do
	k=$((k + 1))
	tag=$(tag_of "$cond")
	ud="$sweepDir/units"; sf="$ud/$cond.status"

	# lock: one runner per unit (a stale lock of a finished process on this host is taken over)
	lock="$ud/$cond.lock"
	if ! mkdir "$lock" 2>/dev/null; then
		# a runner writes its owner file right after taking the lock: none after a short wait = stale
		[[ -e $lock/owner ]] || sleep 2
		lh=$(kv "$lock/owner" host); lp=$(kv "$lock/owner" pid)
		if [[ ! -e $lock/owner ]] || { [[ $lh == "$(hostname)" ]] && ! kill -0 "$lp" 2>/dev/null; }; then
			rm -rf "$lock"; mkdir "$lock" || { log "Unit $cond: cannot take its lock; skipped"; continue; }
			log "Unit $cond: stale lock removed${lp:+ (process $lp on $lh)}"
		else
			log "Unit $cond: already running (host $lh, process $lp); skipped"; continue
		fi
	fi
	heldLock=$lock
	printf 'host=%s\npid=%s\n' "$(hostname)" "$$" > "$lock/owner"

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

	r=$(rate_now)
	later=$((totalTodo - nTodo))
	t0=$(now)
	log "Unit $k/$nU $cond: $nTodo of $nS subjects to fit (tag $tag); unit about $(dur $((nTodo * r))) (ends about $(clock $((t0 + nTodo * r)))); sweep ends about $(clock $((t0 + totalTodo * r)))"
	printf 'state=running\nstart=%s\nhost=%s\npid=%s\ntodo=%s\n' "$t0" "$(hostname)" "$$" "$nTodo" > "$sf"

	unitLog="$sweepDir/logs/$cond.log"
	echo "===== $(date) unit $cond =====" >> "$unitLog"
	[[ $isMotion == 1 ]] && prep_motion "$cond" "$tag"
	args=()
	while IFS= read -r a; do [[ -n $a ]] && args+=("$a"); done < "$ud/$cond.args"
	cfg=(); [[ -n $configFile ]] && cfg=(--config "$configFile")
	bash "$scriptDir/aseFit.sh" --allSubjDir "$allSubjDir" --dataList "$sweepRel/units/$cond.todo" \
		--logPrefix "$sweepRel/logs/fitASE_failures_$cond" "${cfg[@]}" "${args[@]}" 2>&1 \
		| tee -a "$unitLog" \
		| { c=0; skip=0; seen=''; while IFS= read -r line; do
			case $line in
				"Current Subject: "*)
					# printed by runWithProgress after each subject that finished ("Current Subject: <id> (i/n)");
					# subjects that failed print nothing, so count finished ones here
					sid=${line#Current Subject: }; sid=${sid% (*}
					c=$((c + 1)); el=$(( $(now) - t0 )); per=$((el / c))
					log "  $cond: $c of $nTodo fitted ($sid); $(dur "$per") per subject; unit ends about $(clock $((t0 + per * nTodo))); sweep ends about $(clock $(( $(now) + per * (nTodo - c + later) )))"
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
		r=$(rate_now)
		log "  sweep: $totalTodo subject fit(s) left; at $(dur "$r") per subject: ends about $(clock $(( $(now) + totalTodo * r )))"
	fi
	rm -rf "$lock"; heldLock=""
done

# ---------- manifest ----------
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
} > "$sweepDir/manifest.tsv"
log "Sweep $name finished: $nU unit(s), $nPartial with subjects left; manifest $sweepDir/manifest.tsv"
((collect == 1)) && run_collect
((nPartial > 0)) && exit 2
exit 0
