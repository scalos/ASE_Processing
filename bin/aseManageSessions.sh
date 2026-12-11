#!/bin/bash

# List and prune fit runs and calibration-sweep files in each subject's session folder
# (formerly aseManageFits.sh).
#
# Without --delete nothing is removed: the selected items are listed with their sizes (a dry run).
# Only three kinds of item can ever be selected:
#   - fit runs: folders <aseSubjDir>/<fitsSubdir>/<timestamp>[_<tag>]
#   - sweep files written by aseSweep.sh: since 2026-12-02 everything in the subject's
#     <aseSubjDir>/sweeps/<sweep>/ (frame use, motion decisions, image sets, among them the anchor
#     windows' corr-w<W> sets, and the anchor windows' registrations); before, in <aseSubjDir> itself,
#     by exact name: ase_frame_use_<tag>.1D, ase_motion_decision_<tag>.json, ase_e<k>_proc_<tag>.nii.gz
#     and the image sets ase_e<k>_proc_sw-<sweep>-corr|raw.nii.gz; and with --sweepFolder the sweep's
#     own folder in <allSubjDir>/sweeps/
#   - with --legacy, the anatomy of the old afni route in <aseSubjDir> (BOLD-aligned, from
#     session_afni_nortc): anat_fs_*_al.nii*, anat_fs_*_al_ase.nii*, anat_fs_*_al_mask.nii*. Unused
#     with anatSource=fsrecon; refused when the config's anatSource is afni. ase_base_al* (the
#     registration to the FreeSurfer anatomy) never matches.
#   - --migrate moves sessions written in the old flat layout into the session subfolders
#     (lib/aseLayout.py; docs/outputs.md, Session layout): a dry run unless --apply.
# --sweep takes the sweep's exact tags from its plan (<allSubjDir>/sweeps/<name>/plan.tsv) and compares
# whole names: sweep and condition names can begin other names (example / example-motion,
# correct-low0 / correct-low0.15), so prefixes are never used. A subject's sweeps/<sweep>/ folder holds
# only that sweep's files, so it is selected whole (folder name equal to the sweep's name).
# --sweep selects the sweep's fit runs too; --keepRuns leaves them (session files only).
# Preprocessing outputs never match.
# Written for basic bash (no mapfile, no associative arrays, no external dependencies).

# settings: config/schema.json < study file (--config) < --set and these flags (lib/aseConfig.py)
configFlagKeys="allSubjDir dataList aseSubjDir"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../lib/aseConfigLib.sh"
ase_config_load "$configFlagKeys" "$@"
singleSubjID=""
tagGlob=""
sweep=""
sweepFolder=0
keepRuns=0
legacy=0
migrate=0
migrateApply=0
dropQCVolumes=0
olderThan=""
untagged=0
keepLatestN=""
rmLatestN=""
allRuns=0
doDelete=0
quiet=0

usage() {
cat <<EOF
Usage: $0 [selection] [--delete]

Without a selection: list every fit run and sweep file per subject (nothing selected).
Without --delete:     list what the selection would remove, with sizes (dry run).

Settings:
  --config <file>          Study file (default: \$ASE_CONFIG, else config/study.json)
  --set key=value          Override a setting (repeatable)
Subjects:
  --allSubjDir <path>      [$allSubjDir]
  --singleSubjID <id>      One subject only (default: every subject in dataList)
  --dataList <file>        Subject list in allSubjDir [$dataList]
  --aseSubjDir <dir>       [$aseSubjDir]
  --fitsSubdir <dir>       [$fitsSubdir]

Selection (fit runs must match every run filter given):
  --tag <glob>             Runs whose tag matches, e.g. 'sw-s1-motion-*' or 'calDiag-*'
  --untagged               Runs without a tag
  --olderThan <date>       Runs started before this date (YYYYMMDD or YYYY-MM-DD)
  --sweep <name|glob>      Everything of a sweep (or of the sweeps whose folder names match the glob):
                           runs with its tags and its session files (frame use, decisions, image sets
                           and links), by exact name from <allSubjDir>/sweeps/<name>/plan.tsv
  --sweepFolder            With --sweep: also its folder <allSubjDir>/sweeps/<name> (plan, logs, metrics)
  --keepRuns               With --sweep: only the session files (each subject's sweeps/<name>/ and the
                           older files in the session folder); the sweep's fit runs are kept
  --legacy                 The old afni route's anatomy in the session folder (anat_fs_*_al*, 8 files per
                           subject); unused with anatSource=fsrecon
  --migrate                Old flat sessions -> the session subfolders (raw/, preproc/, anat/, anat_ase/,
                           motion_qc/): lists the moves; with --apply does them (never overwrites;
                           records follow; lib/aseLayout.py). Run on the cluster, not in a local mirror
  --apply                  With --migrate: do it
  --dropQCVolumes          With --migrate: also remove the 4D motion QC images (summaries kept)
  --keepLatestN <n>        Per subject, select all but the n latest runs (of those matching the filters)
  --rmLatestN <n>          Per subject, select the n latest runs (of those matching the filters)
  --allRuns                Every run (the old --clearAllFits)

  --delete                 Remove the selection
  --quiet                  Only the totals
  -h | --help

Examples:
  $0                                          # what is there
  $0 --sweep example-motion                   # what removing that sweep would free
  $0 --sweep example-motion --delete          # remove its runs and session files
  $0 --sweep 's*' --keepRuns --delete         # every s* sweep's session files; fit runs and sweep folders kept
  $0 --legacy                                 # the old afni-route anatomy files: what removing them frees
  $0 --migrate                                # what moving old flat sessions into subfolders would do
  $0 --migrate --apply --dropQCVolumes        # do it, and drop the 4D motion QC images
  $0 --tag 'calDiag-*' --keepLatestN 1 --delete
EOF
}

need_arg() { if [[ $# -lt 2 ]]; then echo "Error: $1 requires an argument" >&2; exit 1; fi; }

while [[ $# -gt 0 ]]; do
	case $1 in
		--config|--set|--allSubjDir|--dataList|--aseSubjDir)
		                need_arg "$@"; shift 2 ;;      # settings: read by ase_config_load
		--singleSubjID) need_arg "$@"; singleSubjID=$2; shift 2 ;;
		--fitsSubdir|--fitDir) need_arg "$@"; fitsSubdir=${2##*/}; shift 2 ;;
		--tag)          need_arg "$@"; tagGlob=$2;      shift 2 ;;
		--untagged)     untagged=1; shift ;;
		--olderThan)    need_arg "$@"; olderThan=${2//-/}; shift 2 ;;
		--sweep)        need_arg "$@"; sweep=$2;        shift 2 ;;
		--sweepFolder)  sweepFolder=1; shift ;;
		--keepRuns)     keepRuns=1; shift ;;
		--legacy)       legacy=1; shift ;;
		--migrate)      migrate=1; shift ;;
		--apply)        migrateApply=1; shift ;;
		--dropQCVolumes) dropQCVolumes=1; shift ;;
		--keepLatestN)  need_arg "$@"; keepLatestN=$2;  shift 2 ;;
		--rmLatestN)    need_arg "$@"; rmLatestN=$2;    shift 2 ;;
		--allRuns|--clearAllFits) allRuns=1; shift ;;
		--delete)       doDelete=1; shift ;;
		--quiet)        quiet=1; shift ;;
		-h|--help)      usage; exit 0 ;;
		*) echo "Unknown option: $1 (use --help)" >&2; exit 1 ;;
	esac
done

if ((migrate == 1)); then
	target=$allSubjDir
	[[ -n $singleSubjID ]] && target="$allSubjDir/$singleSubjID/$aseSubjDir"
	margs=()
	((migrateApply == 1)) && margs+=(--apply)
	((dropQCVolumes == 1)) && margs+=(--dropQCVolumes)
	exec python3 "$aseLibDir/aseLayout.py" migrate "$target" ${configArgs[@]+"${configArgs[@]}"} ${margs[@]+"${margs[@]}"}
fi
if ((migrateApply == 1 || dropQCVolumes == 1)); then echo "Error: --apply and --dropQCVolumes go with --migrate" >&2; exit 1; fi

for v in keepLatestN rmLatestN; do
	if [[ -n ${!v} && ! ${!v} =~ ^[0-9]+$ ]]; then echo "Error: --$v needs a whole number" >&2; exit 1; fi
done
if [[ -n $olderThan && ! $olderThan =~ ^[0-9]{8}$ ]]; then echo "Error: --olderThan needs YYYYMMDD or YYYY-MM-DD" >&2; exit 1; fi
if [[ -n $keepLatestN && -n $rmLatestN ]]; then echo "Error: use --keepLatestN or --rmLatestN, not both" >&2; exit 1; fi
if ((sweepFolder == 1)) && [[ -z $sweep ]]; then echo "Error: --sweepFolder needs --sweep" >&2; exit 1; fi
if ((keepRuns == 1)); then
	[[ -n $sweep ]] || { echo "Error: --keepRuns needs --sweep" >&2; exit 1; }
	if [[ -n $tagGlob || -n $olderThan || -n $keepLatestN || -n $rmLatestN ]] || ((untagged == 1 || allRuns == 1)); then
		echo "Error: --keepRuns selects no fit runs; it cannot be combined with --tag, --untagged, --olderThan, --keepLatestN, --rmLatestN or --allRuns" >&2; exit 1
	fi
fi
if [[ -n $sweep && $sweep == *[/]* ]]; then echo "Error: --sweep takes a name or glob, not a path" >&2; exit 1; fi
if ((legacy == 1)) && [[ $anatSource == afni ]]; then
	echo "Error: --legacy: the config's anatSource is afni, so these files are in use" >&2; exit 1
fi

selecting=0
[[ -n $tagGlob || -n $olderThan || -n $sweep || -n $keepLatestN || -n $rmLatestN ]] && selecting=1
((untagged == 1 || allRuns == 1 || legacy == 1)) && selecting=1
runFilter=0
[[ -n $tagGlob || -n $olderThan ]] && runFilter=1
[[ -n $sweep ]] && ((keepRuns == 0)) && runFilter=1
((untagged == 1 || allRuns == 1)) && runFilter=1
if ((doDelete == 1 && selecting == 0)); then
	echo "Error: --delete needs a selection (see --help)" >&2; exit 1
fi

cd "$allSubjDir" || { echo "Error: cannot cd to $allSubjDir" >&2; exit 1; }

# --sweep: the exact tags (and image-set names) of the matching sweeps, from their plans
sweepTokens="|"; sweepNames=()
if [[ -n $sweep ]]; then
	shopt -s nullglob
	for d in "$allSubjDir"/$sweepRoot/$sweep; do
		[[ -e $d/plan.tsv ]] || continue
		nm=$(basename "$d"); sweepNames+=("$nm")
		sweepTokens+="sw-$nm-corr|sw-$nm-raw|"
		while IFS=$'\t' read -r c t _; do
			[[ $c == condition || -z $t ]] && continue
			sweepTokens+="$t|"
		done < "$d/plan.tsv"
	done
	shopt -u nullglob
	if ((${#sweepNames[@]} == 0)); then
		echo "Error: no sweep plan matches '$sweep' in $allSubjDir/$sweepRoot. The plan lists the sweep's exact tags;" >&2
		echo "       without it, select runs with --tag 'sw-<sweep>-<condition>' (whole tags, no prefixes)." >&2
		exit 1
	fi
fi
in_sweep() { [[ $sweepTokens == *"|$1|"* ]]; }
is_sweep_name() { local nm; for nm in "${sweepNames[@]+"${sweepNames[@]}"}"; do [[ $nm == "$1" ]] && return 0; done; return 1; }
# sweep file name -> its tag (or image-set name); empty if the name is not a sweep file
file_token() {
	local b=$1
	if   [[ $b =~ ^ase_frame_use_(sw-.+)\.1D$ ]]; then printf '%s' "${BASH_REMATCH[1]}"
	elif [[ $b =~ ^ase_motion_decision_(sw-.+)\.json$ ]]; then printf '%s' "${BASH_REMATCH[1]}"
	elif [[ $b =~ ^ase_e[0-9]+_proc_(sw-.+)\.nii\.gz$ ]]; then printf '%s' "${BASH_REMATCH[1]}"
	fi
}
subjlist=()
if [[ -n $singleSubjID ]]; then
	subjlist=("$singleSubjID")
else
	[[ -e $dataList ]] || { echo "Error: data list not found: $allSubjDir/$dataList" >&2; exit 1; }
	while IFS= read -r line; do subjlist+=("$line"); done < <(grep -v '^[[:space:]]*#' "$dataList" | awk 'NF {print $1}')
fi

# ---------- helpers ----------
sizeK() { du -sk "$1" 2>/dev/null | awk '{print $1}'; }
human() {
	awk -v k="$1" 'BEGIN { if (k >= 1048576) printf "%.1fG", k/1048576; else if (k >= 1024) printf "%.0fM", k/1024; else printf "%dK", k }'
}
# run folder name -> tag (empty when untagged); names are <YYYYMMDD_HHMMSS>[_<tag>]
run_tag() { local n=$1; [[ ${#n} -gt 16 && ${n:15:1} == _ ]] && printf '%s' "${n:16}"; }
run_matches() {
	local n=$1 t; t=$(run_tag "$n")
	((allRuns == 1)) && return 0
	if [[ -n $tagGlob ]]; then [[ -n $t ]] && [[ $t == $tagGlob ]] || return 1; fi
	if [[ -n $sweep ]]; then [[ -n $t ]] && in_sweep "$t" || return 1; fi
	if ((untagged == 1)); then [[ -z $t ]] || return 1; fi
	if [[ -n $olderThan ]]; then [[ ${n:0:8} < $olderThan ]] || return 1; fi
	return 0
}

totRunsK=0; totRuns=0; totFilesK=0; totFiles=0; allRunsN=0; allFilesN=0; totLegK=0; totLeg=0
say() { ((quiet == 0)) && printf '%s\n' "$*"; }

for subj in "${subjlist[@]}"; do
	sb="$allSubjDir/$subj/$aseSubjDir"
	[[ -d $sb ]] || continue
	shopt -s nullglob
	runs=( "$sb/$fitsSubdir"/[0-9]*_[0-9]* )
	sfiles=( "$sb"/*sw-* "$sb"/$sweepRoot/*/* )
	shopt -u nullglob
	allRunsN=$((allRunsN + ${#runs[@]}));  allFilesN=$((allFilesN + ${#sfiles[@]}))

	# runs: those matching the filters, in time order (names sort by timestamp)
	cand=()
	for d in "${runs[@]}"; do
		[[ -d $d ]] || continue
		n=$(basename "$d")
		if ((runFilter == 0)) || run_matches "$n"; then cand+=("$d"); fi
	done
	sel=()
	nC=${#cand[@]}
	if [[ -n $keepLatestN ]]; then
		for ((i = 0; i < nC - keepLatestN; i++)); do sel+=("${cand[i]}"); done
	elif [[ -n $rmLatestN ]]; then
		for ((i = nC - rmLatestN; i < nC; i++)); do ((i >= 0)) && sel+=("${cand[i]}"); done
	elif ((runFilter == 1)); then
		sel=("${cand[@]}")
	fi
	# sweep files in the session folder
	fsel=()
	if [[ -n $sweep ]]; then
		for f in "${sfiles[@]}"; do
			if [[ $f == "$sb"/$sweepRoot/*/* ]]; then             # a sweep's own folder: selected whole
				d=${f%/*}; is_sweep_name "${d##*/}" && fsel+=("$f")
			else                                             # older layout: exact names
				tk=$(file_token "$(basename "$f")")
				[[ -n $tk ]] && in_sweep "$tk" && fsel+=("$f")
			fi
		done
	fi

	if ((selecting == 0)); then                        # plain listing
		((${#runs[@]} + ${#sfiles[@]} > 0)) || continue
		say "$subj:"
		for d in "${runs[@]}"; do k=$(sizeK "$d"); say "  run   $(basename "$d")  $(human "$k")"; totRunsK=$((totRunsK + k)); done
		for f in "${sfiles[@]}"; do
			k=$(sizeK "$f"); [[ -L $f ]] && k=0
			say "  file  ${f#"$sb"/}$([[ -L $f ]] && printf ' -> %s' "$(readlink "$f")")  $(human "$k")"
			totFilesK=$((totFilesK + k))
		done
		continue
	fi
	# legacy afni-route anatomy (--legacy)
	lsel=()
	if ((legacy == 1)); then
		shopt -s nullglob
		lsel=( "$sb"/anat_fs_*_al.nii* "$sb"/anat_fs_*_al_ase.nii* "$sb"/anat_fs_*_al_mask.nii* )
		shopt -u nullglob
	fi
	((${#sel[@]} + ${#fsel[@]} + ${#lsel[@]} > 0)) || continue
	say "$subj:"
	for d in "${sel[@]}"; do
		k=$(sizeK "$d"); totRunsK=$((totRunsK + k)); totRuns=$((totRuns + 1))
		say "  run   $(basename "$d")  $(human "$k")"
		((doDelete == 1)) && rm -rf "$d"
	done
	for f in "${fsel[@]}"; do
		k=$(sizeK "$f"); [[ -L $f ]] && k=0
		totFilesK=$((totFilesK + k)); totFiles=$((totFiles + 1))
		say "  file  ${f#"$sb"/}  $(human "$k")"
		((doDelete == 1)) && rm -rf "$f"
	done
	for f in "${lsel[@]+"${lsel[@]}"}"; do
		k=$(sizeK "$f"); totLegK=$((totLegK + k)); totLeg=$((totLeg + 1))
		say "  legacy  $(basename "$f")  $(human "$k")"
		((doDelete == 1)) && rm -f "$f"
	done
	if ((doDelete == 1)); then                        # a sweep's session folder, once empty
		for d in "$sb"/$sweepRoot/*/ "$sb"/$sweepRoot/; do [[ -d $d ]] && rmdir "$d" 2>/dev/null; done
	fi
done

# the sweep's own folder
folderK=0; folders=()
if ((sweepFolder == 1)); then
	shopt -s nullglob
	for nm in "${sweepNames[@]}"; do folders+=("$allSubjDir/$sweepRoot/$nm"); done
	shopt -u nullglob
	for d in "${folders[@]}"; do
		k=$(sizeK "$d"); folderK=$((folderK + k))
		say "sweep folder  $d  $(human "$k")"
		((doDelete == 1)) && rm -rf "$d"
	done
fi

echo "=================================================="
if ((selecting == 0)); then
	echo "Listed: $allRunsN fit run(s) ($(human $totRunsK)), $allFilesN sweep file(s) ($(human $totFilesK)) in ${#subjlist[@]} subject(s)."
	echo "Nothing selected; see --help to choose what to remove."
else
	tot=$((totRunsK + totFilesK + folderK + totLegK))
	verb="Would remove"; ((doDelete == 1)) && verb="Removed"
	echo "$verb: $totRuns fit run(s) ($(human $totRunsK)), $totFiles sweep file(s) ($(human $totFilesK))$( ((sweepFolder == 1)) && printf ', %d sweep folder(s) (%s)' "${#folders[@]}" "$(human $folderK)")$( ((legacy == 1)) && printf ', %d legacy file(s) (%s)' "$totLeg" "$(human $totLegK)"); $(human $tot) in all."
	((doDelete == 0)) && echo "Dry run: nothing removed. Add --delete to remove."
fi
exit 0
