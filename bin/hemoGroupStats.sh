#!/bin/bash

# Group statistics on per-subject ROI tables (hemoGroupROIStats.m), then optional painting of the
# results onto template(s) (hemoPaintStats.sh --table). Replaces batch_groupStats.csh (voxelwise
# 3dttest++ on painted maps): the model is fit once per ROI, which is what the painted maps
# amounted to, but with missing ROIs left out rather than counted as 0 and with FDR across ROIs.
#
# Subjects come from the covariate table: every uncommented row passing --select. The data list
# is not used. Selected subjects without a usable fit, and subject folders with a fit but no row
# in the table, are reported (group_report.txt).
#
# Output: <outPath>/<timestamp>[_<fitTag>][__<tag>]/ group_report.txt, group_manifest.json (absolute paths of
#         everything below), tables/ (group_ROI_Stats.csv, group_ROI_long.csv, group_subjects.csv), and
#         with --paint painted/ (painted_<column>.nii.gz, painted_regions, painted_manifest.json,
#         painted_paint_report.txt). Runs before 2026-12-14 are flat.

need_arg() {
	if [[ $# -lt 2 ]]; then
		echo "Error: $1 requires an argument" >&2
		exit 1
	fi
}
make_cell() {
	local out="{" first=1 item
	for item in "$@"; do
		((first)) || out+=","
		out+="'${item//\'/\'\'}'"
		first=0
	done
	echo "${out}}"
}
mq() { printf '%s' "${1//\'/\'\'}"; }
make_str() {   # a b c -> ["a","b","c"]  (MATLAB string array; empty -> strings(0,1))
	local out="[" first=1 item
	(($# == 0)) && { echo "strings(0,1)"; return; }
	for item in "$@"; do
		((first)) || out+=","
		out+="\"${item//\"/\"\"}\""
		first=0
	done
	echo "${out}]"
}

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"

# ---- settings: config/schema.json < study file (--config) < --set and the flags below ----
# Model defaults (group.select, covariates, categorical, stats, minVox, minN, settingsCheck, paintStats)
# and paths (paths.groupStatsDir) come from the settings; flags replace them. The covariates: participants.tsv
# and sessions.tsv of the BIDS dataset (lib/hemoSessions.py covtable), unless --covTable names a table.
covTable=""
configFlagKeys="allSubjDir outPath:groupStatsDir minVox minN settingsCheck colorBy markerBy subsetLine matDir:matdir matlabBin"
source "$scriptDir/../lib/hemoConfigLib.sh"
ase_config_load "$configFlagKeys" "$@"
[[ -n $matdir ]] || matdir=$repoDir
outPath=$groupStatsDir
selectDefault=("${select[@]+"${select[@]}"}")
selects=()
covArr=("${covariates[@]+"${covariates[@]}"}")
catArr=("${categorical[@]+"${categorical[@]}"}")
statArr=("${stats[@]+"${stats[@]}"}")
rcArr=("${regionalCovariates[@]+"${regionalCovariates[@]}"}")
paintStatsList=$(IFS=,; echo "${paintStats[*]-}")   # empty: <stat>_adjMean and every <stat>_<term>_t and _p
fitTag=""
tag=""
fitsRelDir="$aseSubjDir/$fitsSubdir"
tableName="${outPref}_ROI_Stats.csv"
paint=0
paintArgs=()

usage() {
cat <<EOF
Usage: $0 [options]

Subjects and model:
Defaults below come from the settings (config/schema.json < study file); flags replace them.
  --config <file>         Study file (default: \$HEMO_CONFIG, else config/study.json)
  --set key=value         Override a setting (repeatable), e.g. --set group.minN=6
  --allSubjDir <path>     Directory containing the subject folders [$allSubjDir]
  --covTable <file>       Covariate table instead of the BIDS dataset's: header line (may start with #), one
                          row per session, first column the session ID (sub-<s>_ses-<t>); '#' rows excluded.
                          Default: participants.tsv + sessions.tsv (subjects with an exclude reason left out),
                          written into the run as covariates.txt with the MD5s of its sources
  --select <filter>       Row filter, repeatable (all must hold): col=a,b  col!=a  col>x  col>=x
                          col<x  col<=x   [group.select: ${selectDefault[*]-none}]
  --selectAll             Use every uncommented row (no filter)
  --covariates <a,b>      Covariate columns ("" = none) [$(IFS=,; echo "${covArr[*]-}")]
  --categorical <a,b>     Numeric columns to treat as categorical (e.g. sex); text columns always are
  --stats <a,b>           Measures to analyse: fit ROI-table columns (OEF, OEF_med), regional-source
                          measures <source>.<measure> (ncrc.bER_z; hemoRegionStats.sh) and derived measures
                          by name (group.derived) [$(IFS=,; echo "${statArr[*]-}")]
  --listMeasures          List every measure name (fit columns, source measures, derived measures) and exit
  --regionalCovariates <a,b>  Regional-source measures (<source>.<measure>) added to every model with the
                          subject's value of the same region ("" = none) [$(IFS=,; echo "${rcArr[*]-}")]
  --minVox <n>            Use an ROI value only if its nVox >= n [$minVox]
  --minN <n>              Minimum subjects for a model (also >= coefficients + 2) [$minN]

Plots (recorded in group_manifest.json; their columns written to group_ROI_long.csv):
  --colorBy <col>        Covariate-table column to color subjects by ("" = one color) [$colorBy]
  --markerBy <col>        Column to choose marker shapes by ("" = circles) [$markerBy]
  --subsetLine <filter>   A filter like --select: the plots add the model on those subjects ("" = off) [$subsetLine]

Fits:
  --fitTag <label>        Use each subject's latest run tagged <label> (aseFit.sh --tag) [latest run]
  --fitsRelDir <path>     Fits folder relative to each subject [$fitsRelDir]
  --tableName <name>      [$tableName]
  --settingsCheck <m>     error | warn | off: fit settings must match across subjects [$settingsCheck]

Output:
  --tag <label>           Label this group run, to tell apart several runs on the same fits: the folder
                          becomes <timestamp>[_<fitTag>]__<label>; also in group_manifest.json and the report
  --outPath <path>        Results go to <outPath>/<timestamp>[_<fitTag>][__<tag>] [$outPath]

Painting (optional; runs hemoPaintStats.sh --table on the result):
  --paint                 Paint the group table onto the template(s)
  --paintStats <a,b>      Columns to paint [<stat>_adjMean, and every <stat>_<term>_t and _p]
  --templateDir, --templateNames, --background, --LUTs, --omitCodes, --omitNames, --fillValue
                          Passed to hemoPaintStats.sh (see hemoPaintStats.sh --help)

  --matDir <path>         MATLAB code location [$matdir]
  --matlabBin <path>      [$matlabBin]
  -h, --help
EOF
}

selectAll=0
while [[ $# -gt 0 ]]; do
	case "$1" in
		--covTable)      need_arg "$@"; covTable=$2;      shift 2 ;;
		--config|--set|--allSubjDir|--outPath|--minVox|--minN|--settingsCheck|--colorBy|--markerBy|--subsetLine|--matDir|--matlabBin)
		                 need_arg "$@"; shift 2 ;;        # settings: read by ase_config_load
		--select)        need_arg "$@"; selects+=("$2");  shift 2 ;;
		--selectAll)     selectAll=1;                     shift ;;
		--covariates)    need_arg "$@"; covArr=(); [[ -n $2 ]] && IFS=',' read -r -a covArr <<< "$2"; shift 2 ;;
		--categorical)   need_arg "$@"; catArr=(); [[ -n $2 ]] && IFS=',' read -r -a catArr <<< "$2"; shift 2 ;;
		--stats)         need_arg "$@"; IFS=',' read -r -a statArr <<< "$2"; shift 2 ;;
		--regionalCovariates) need_arg "$@"; rcArr=(); [[ -n $2 ]] && IFS=',' read -r -a rcArr <<< "$2"; shift 2 ;;
		--fitTag)        need_arg "$@"; fitTag=$2;        shift 2 ;;
		--tag)           need_arg "$@"; tag=$2;           shift 2 ;;
		--fitsRelDir)    need_arg "$@"; fitsRelDir=$2;    shift 2 ;;
		--tableName)     need_arg "$@"; tableName=$2;     shift 2 ;;
		--paint)         paint=1;                         shift ;;
		--paintStats)    need_arg "$@"; paintStatsList=$2; shift 2 ;;
		--templateDir|--templateNames|--background|--LUTs|--omitCodes|--omitNames|--fillValue)
		                 need_arg "$@"; paintArgs+=("$1" "$2"); shift 2 ;;
		--listMeasures)  python3 "$repoDir/lib/hemoDerived.py" list ${configArgs[@]+"${configArgs[@]}"}; exit $? ;;
		-h|--help)       usage; exit 0 ;;
		*)
			echo "Unknown option: $1" >&2
			echo "Usage: $0 [options]  (use --help for details)" >&2
			exit 1
			;;
	esac
done

# ---- checks ----
[[ -d $allSubjDir ]] || { echo "Error: allSubjDir not found: $allSubjDir" >&2; exit 1; }
allSubjDir="$(cd "$allSubjDir" && pwd)"
if [[ -n $covTable ]]; then
	[[ -e $covTable ]] || { echo "Error: covariate table not found: $covTable" >&2; exit 1; }
	covTable="$(cd "$(dirname "$covTable")" && pwd)/$(basename "$covTable")"
fi
if [[ -n $fitTag && ! $fitTag =~ ^[A-Za-z0-9._-]+$ ]]; then
	echo "Error: --fitTag may contain only letters, digits, \".\", \"_\" and \"-\" (got: $fitTag)" >&2; exit 1
fi
for n in "$minVox" "$minN"; do
	[[ $n =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "Error: --minVox/--minN must be non-negative numbers (got: $n)" >&2; exit 1; }
done
if [[ -n $tag && ! $tag =~ ^[A-Za-z0-9.-]+(_[A-Za-z0-9.-]+)*$ ]]; then
	echo "Error: --tag may contain only letters, digits, \".\", \"-\" and single \"_\" between them (got: $tag)" >&2; exit 1
fi
case $settingsCheck in error|warn|off) ;; *) echo "Error: --settingsCheck must be error, warn or off" >&2; exit 1 ;; esac
if ((${#selects[@]} == 0 && selectAll == 0)); then selects=("${selectDefault[@]+"${selectDefault[@]}"}"); fi
if ((selectAll)) && ((${#selects[@]} > 0)); then
	echo "Error: --selectAll cannot be combined with --select" >&2; exit 1
fi


runName=$(date +%Y%m%d_%H%M%S)
[[ -n $fitTag ]] && runName="${runName}_${fitTag}"
[[ -n $tag ]] && runName="${runName}__${tag}"
outDir="$outPath/$runName"
mkdir -p "$outDir" || exit 1
echo "Output: $outDir"

tmpDir=$(mktemp -d)
cleanup() {
	[[ -n $tmpDir && -d $tmpDir ]] && rm -rf "$tmpDir"
	rmdir "$outDir" 2>/dev/null && echo "Removed empty output folder: $outDir"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# the covariates: from the BIDS dataset (participants.tsv exclude -> '#' rows), kept in the run with their sources
if [[ -z $covTable ]]; then
	covTable="$outDir/covariates.txt"
	python3 "$repoDir/lib/hemoSessions.py" covtable "$covTable" ${configArgs[@]+"${configArgs[@]}"} \
		> "$outDir/covariates_sources.tsv" || { rm -f "$covTable" "$outDir/covariates_sources.tsv"; exit 1; }
	echo "Covariates: participants.tsv and sessions.tsv -> $covTable"
	grep '^#sub-' "$covTable" | sed 's/^#\([^ ]*\).*/  excluded (participants.tsv exclude): \1/'
fi

# derived measures among the stats (group.derived): checked, and handed to MATLAB with what each input means
derivedFile="$tmpDir/derived.json"
python3 "$repoDir/lib/hemoDerived.py" resolve --stats "$(IFS=,; echo "${statArr[*]-}")" --out "$derivedFile" \
	${configArgs[@]+"${configArgs[@]}"} || exit 1

# extra columns of the wide table (group.wideTable): checked, region lists read
wideFile="$tmpDir/wideTable.json"
python3 "$repoDir/lib/hemoWideTable.py" resolve --out "$wideFile" ${configArgs[@]+"${configArgs[@]}"} || exit 1

mfile="$tmpDir/runGroup.m"
cat > "$mfile" <<EOF
addpath(genpath('$(mq "$matdir/matlab")'));
try
    hemoGroupROIStats('$(mq "$allSubjDir")', '$(mq "$covTable")', '$(mq "$outDir")', ...
        'select', $(make_str "${selects[@]}"), 'covariates', $(make_str "${covArr[@]}"), ...
        'categorical', $(make_str "${catArr[@]}"), 'stats', $(make_str "${statArr[@]}"), ...
        'regionalCovariates', $(make_str "${rcArr[@]+"${rcArr[@]}"}"), 'derived', "$(mq "$derivedFile")", 'wideTable', "$(mq "$wideFile")", ...
        'fitTag', "$(mq "$fitTag")", 'tag', "$(mq "$tag")", 'fitsSubdir', "$(mq "$fitsRelDir")", 'tableName', "$(mq "$tableName")", ...
        'minVox', $minVox, 'minN', $minN, 'settingsCheck', "$settingsCheck", ...
        'colorBy', "$(mq "$colorBy")", 'markerBy', "$(mq "$markerBy")", 'subsetLine', "$(mq "$subsetLine")");
catch ME
    fprintf(2, 'ERROR: %s\n', ME.message);
    exit(1);
end
EOF
"$matlabBin" -batch "run('$(mq "$mfile")')" || { echo "Group statistics failed." >&2; exit 1; }

# a column dictionary beside each table (tables/<table>.json, lib/hemoColumns.py)
python3 "$repoDir/lib/hemoColumns.py" describe --run "$outDir" ${configArgs[@]+"${configArgs[@]}"} \
	|| echo "note: the column dictionaries were not written (the tables were)" >&2

if ((paint)); then
	if [[ -z $paintStatsList ]]; then
		# <stat>_adjMean, and t and p of every model term (<stat>_<term>_t, _p), read from the result's
		# header; each column once (OEF_*_t also matches OEF_med_age_t)
		cols=()
		IFS=',' read -r -a header < <(head -n 1 "$outDir/tables/group_ROI_Stats.csv" | tr -d '\r"')
		for s in "${statArr[@]}"; do
			s=${s/./_}                         # <source>.<measure> is <source>_<measure> in the table
			for h in "${header[@]}"; do
				if [[ $h == "${s}_adjMean" || $h == "${s}_"*"_t" || $h == "${s}_"*"_p" ]] \
					&& [[ ",$(IFS=,; echo "${cols[*]}")," != *",$h,"* ]]; then
					cols+=("$h")
				fi
			done
		done
		paintStatsList=$(IFS=,; echo "${cols[*]}")
	fi
	echo "Painting: $paintStatsList"
	bash "$scriptDir/hemoPaintStats.sh" --table "$outDir/tables/group_ROI_Stats.csv" --outDir "$outDir/painted" \
		--targetStats "$paintStatsList" --outName "painted_%STAT%" \
		${configArgs[@]+"${configArgs[@]}"} "${paintArgs[@]}" || { echo "Painting failed (statistics were written)." >&2; exit 1; }
	# the group manifest names the painting (absolute, like everything it holds)
	python3 - "$outDir/group_manifest.json" "$outDir/painted/painted_manifest.json" <<'PY' || echo "note: group_manifest.json not updated with the painting" >&2
import json, os, sys
m, p = sys.argv[1], os.path.abspath(sys.argv[2])
with open(m) as f:
    man = json.load(f)
man["painted"] = p if os.path.isfile(p) else None
with open(m + ".tmp", "w") as f:
    json.dump(man, f, indent=2)
    f.write("\n")
os.replace(m + ".tmp", m)
PY
fi
echo "Done: $outDir"
