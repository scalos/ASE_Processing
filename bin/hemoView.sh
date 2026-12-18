#!/bin/bash
# hemoView.sh: view an ASE session or fit result.
#
# Usage: hemoView.sh [options] <session | subject folder | fit run | group stats run | file | manifest.json>
#   Default: FSLeyes with the fsleyes_hemo plugin (fsleyes-hemo), "Layout" preset: the views and panels,
#   no volumes; load files from the Hemo session files panel, or name a preset (--preset "Fit review").
#   A fit run folder opens that run with "Fit review" (unless --preset); a file opens with it loaded.
#   Presets that load fit files (Fit review, Quality, Z-shim) use the run you name: a fit run folder, or
#   --run; otherwise FSLeyes asks which (nothing is preselected).
#   A group statistics run (group_stats/<run>, painted) opens with "Group statistics": the painted maps
#   on the MDH brain, t-maps shown where p < 0.05, and the Hemo regions panel.
#   Needs fsleyes_hemo installed in FSLeyes' Python (see docs/fsleyes.md).
#
# Options:
#   --preset <name>      FSLeyes load preset (default "Layout", or "Fit review" for a fit run folder;
#                        --list-presets lists them)
#   --run <name|tag>     fit run for presets that load fit files (folder name, or its tag e.g. finalQuality)
#   --source <name>      regional source for presets that show one (Regional sources; e.g. ncrc)
#   --list-presets       list the FSLeyes load presets (built-in and your own) and exit
#   --download           download placeholder files the preset needs (asepull) instead of leaving them out
#   --fsleyes <path>     FSLeyes executable (default: fsleyes on PATH, $FSLDIR/bin/fsleyes)
#   -h|--help
target=""
preset=""
run=""
source_=""
download=0
fsleyesBin=""
listPresets=0

usage() { sed -n '2,/^[^#]/p' "$0" | grep '^#' | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
	case "$1" in
		--preset)    [[ $# -ge 2 ]] || { echo "Error: --preset requires an argument" >&2; exit 1; };    preset=$2;    shift 2 ;;
		--download)  download=1; shift ;;
		--run)       [[ $# -ge 2 ]] || { echo "Error: --run requires an argument" >&2; exit 1; };       run=$2;       shift 2 ;;
		--source)    [[ $# -ge 2 ]] || { echo "Error: --source requires an argument" >&2; exit 1; };    source_=$2;   shift 2 ;;
		--list-presets) listPresets=1; shift ;;
		--fsleyes)   [[ $# -ge 2 ]] || { echo "Error: --fsleyes requires an argument" >&2; exit 1; };   fsleyesBin=$2; shift 2 ;;
		-h|--help)   usage; exit 0 ;;
		-*)          echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
		*)           if [[ -n $target ]]; then echo "Error: only one manifest/directory allowed" >&2; exit 1; fi
		             target=$1; shift ;;
	esac
done

# ---- FSLeyes launcher: fsleyes-hemo on PATH, else the plugin in FSLeyes' own Python ----
run_launcher() {
	if command -v fsleyes-hemo > /dev/null 2>&1; then
		exec fsleyes-hemo "$@"
	fi
	fsl=${fsleyesBin:-$(command -v fsleyes 2>/dev/null)}
	[[ -z $fsl && -n $FSLDIR ]] && fsl=$FSLDIR/bin/fsleyes
	py=""
	for c in "$(dirname "$fsl")/python" "$FSLDIR/bin/python" "$FSLDIR/bin/fslpython"; do
		[[ -x $c ]] && "$c" -c 'import fsleyes_hemo' 2>/dev/null && { py=$c; break; }
	done
	if [[ -z $py ]]; then
		echo "Error: fsleyes_hemo is not installed in FSLeyes' Python (see docs/fsleyes.md)" >&2
		exit 1
	fi
	local args=("$@")
	[[ -n $fsl && $listPresets -eq 0 ]] && ! [[ " ${args[*]} " == *" --fsleyes "* ]] && args+=(--fsleyes "$fsl")
	exec "$py" -m fsleyes_hemo.launch "${args[@]}"
}

if [[ $listPresets -eq 1 ]]; then run_launcher --list-presets; fi
if [[ -z $target ]]; then usage >&2; exit 1; fi
if [[ ! -e $target ]]; then echo "Error: not found: $target" >&2; exit 1; fi

# ---- FSLeyes ----
args=("$target")
[[ -n $preset ]] && args+=(--preset "$preset")
[[ -n $run ]] && args+=(--run "$run")
[[ -n $source_ ]] && args+=(--source "$source_")
[[ $download -eq 1 ]] && args+=(--download)
[[ -n $fsleyesBin ]] && args+=(--fsleyes "$fsleyesBin")
# a manifest: open its fit run folder
if [[ -f $target && $target == *_manifest.json ]]; then args[0]=$(dirname "$target"); fi
run_launcher "${args[@]}"
