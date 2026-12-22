#!/bin/bash

# Regional tables of a regional source (docs/regional-sources.md): per-subject volumes from outside the
# ASE pipeline, cut into regions by labels on their own grid. The source (regional.sources.<name> in the
# settings) names, per subject, its volumes (one per measure) and label volumes by path patterns.
#
# For each subject: <allSubjDir>/sub-<s>/ses-<t>/<source>/
#   inputs/                    links to the volumes and labels (AFNI datasets converted to NIfTI)
#   tables/<source>_ROI_Stats.csv   one row per region of the LUT: nVox, <measure>, <measure>_med,
#                              <measure>_nFinite; with its provenance record in tables/provenance/
#   manifest.json              the source, its measures and labels (absolute paths, and where they come from)
# A subject whose table is current (inputs and measure names unchanged) is skipped unless --overwrite. Group statistics use
# the tables through group.stats (<source>.<measure>) and group.regionalCovariates.

need_arg() {
	if [[ $# -lt 2 ]]; then
		echo "Error: $1 requires an argument" >&2
		exit 1
	fi
}
mq() { printf '%s' "${1//\'/\'\'}"; }

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"
configFlagKeys="allSubjDir matDir:matdir matlabBin"
source "$scriptDir/../lib/hemoConfigLib.sh"
ase_config_load "$configFlagKeys" "$@"
[[ -n $matdir ]] || matdir=$repoDir

usage() {
cat <<EOF
Usage: $0 --source <name> [options]

  --source <name>         The regional source (regional.sources in the settings); --list shows them
  --subjects <a,b>        Only these subjects [every subject of the data list]
  --overwrite             Redo tables that are current
  --dryRun                Show each subject's files; change nothing
  --list                  List the sources and their measures, then exit
  --config <file>         Study file (default: \$HEMO_CONFIG, else config/study.json)
  --set key=value         Override a setting (repeatable)
  --allSubjDir <path>     [$allSubjDir]
  --matDir <path>         MATLAB code location [$matdir]
  --matlabBin <path>      [$matlabBin]
  -h, --help
EOF
}

source_=""
subjects=""
overwrite=0
dryRun=0
list=0
while [[ $# -gt 0 ]]; do
	case "$1" in
		--config|--set|--allSubjDir|--matDir|--matlabBin)
		              need_arg "$@"; shift 2 ;;            # settings: read by ase_config_load
		--source)     need_arg "$@"; source_=$2;   shift 2 ;;
		--subjects)   need_arg "$@"; subjects=$2;  shift 2 ;;
		--overwrite)  overwrite=1;                 shift ;;
		--dryRun)     dryRun=1;                    shift ;;
		--list)       list=1;                      shift ;;
		-h|--help)    usage; exit 0 ;;
		*)
			echo "Unknown option: $1" >&2
			echo "Usage: $0 --source <name> [options]  (use --help for details)" >&2
			exit 1
			;;
	esac
done

py=(python3 "$repoDir/lib/hemoSources.py")
if ((list)); then
	"${py[@]}" list ${configArgs[@]+"${configArgs[@]}"}; exit $?
fi
[[ -n $source_ ]] || { echo "Error: --source is required (--list shows the sources)" >&2; exit 1; }

tmpDir=$(mktemp -d)
trap '[[ -n $tmpDir && -d $tmpDir ]] && rm -rf "$tmpDir"' EXIT
trap 'exit 130' INT TERM
jobs="$tmpDir/jobs.json"

prep=(prepare --source "$source_" --jobs "$jobs")
[[ -n $subjects ]] && prep+=(--subjects "$subjects")
((overwrite)) && prep+=(--overwrite)
((dryRun)) && prep+=(--dryRun)
"${py[@]}" "${prep[@]}" ${configArgs[@]+"${configArgs[@]}"} || exit 1
((dryRun)) && exit 0
n=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["jobs"]))' "$jobs") || exit 1
((n > 0)) || { echo "Nothing to do."; exit 0; }

"$matlabBin" -batch "addpath(genpath('$(mq "$matdir/matlab")')); hemoMatlab('regionStats', '$(mq "$jobs")')" \
	|| echo "MATLAB reported an error; recording the tables that were written." >&2
"${py[@]}" record --jobs "$jobs" ${configArgs[@]+"${configArgs[@]}"}
