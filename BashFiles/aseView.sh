#!/bin/bash
# aseView.sh: view an ASE session or fit result.
#
# Usage: aseView.sh [options] <session | subject folder | fit run | group stats run | file | manifest.json>
#   Default: FSLeyes with the fsleyes_ase plugin (fsleyes-ase), "Layout" preset: the views and panels,
#   no volumes; load files from the ASE session files panel, or name a preset (--preset "Fit review").
#   A fit run folder opens that run with "Fit review" (unless --preset); a file opens with it loaded.
#   Presets that load fit files (Fit review, Quality, Z-shim) use the run you name: a fit run folder, or
#   --run; otherwise FSLeyes asks which (nothing is preselected).
#   A group statistics run (group_stats/<run>, painted) opens with "Group statistics": the painted maps
#   on the MDH brain, t-maps shown where p < 0.05, and the ASE regions panel.
#   Needs fsleyes_ase installed in FSLeyes' Python (see docs/fsleyes.md).
#   --matlab opens the old MATLAB ASE_Viewer instead: a directory is searched (recursively) for the
#   newest *_manifest.json; MATLAB runs without the desktop and exits when the viewer window closes.
#
# Options:
#   --preset <name>      FSLeyes load preset (default "Layout", or "Fit review" for a fit run folder;
#                        --list-presets lists them)
#   --run <name|tag>     fit run for presets that load fit files (folder name, or its tag e.g. finalQuality)
#   --list-presets       list the FSLeyes load presets (built-in and your own) and exit
#   --download           download placeholder files the preset needs (asepull) instead of leaving them out
#   --fsleyes <path>     FSLeyes executable (default: fsleyes on PATH, $FSLDIR/bin/fsleyes)
#   --matlab             use the MATLAB ASE_Viewer
#   --matlabBin <path>   MATLAB executable (default: matlab on PATH, else newest /Applications/MATLAB_R*.app)
#   --matdir <path>      MATLAB code location (default: repo containing this script)
#   -h|--help
scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
matdir="$(cd "$scriptDir/.." && pwd)"
matlabBin=matlab
target=""
useMatlab=0
preset=""
run=""
download=0
fsleyesBin=""
listPresets=0

usage() { sed -n '2,/^[^#]/p' "$0" | grep '^#' | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
	case "$1" in
		--matlabBin) [[ $# -ge 2 ]] || { echo "Error: --matlabBin requires an argument" >&2; exit 1; }; matlabBin=$2; shift 2 ;;
		--preset)    [[ $# -ge 2 ]] || { echo "Error: --preset requires an argument" >&2; exit 1; };    preset=$2;    shift 2 ;;
		--download)  download=1; shift ;;
		--run)       [[ $# -ge 2 ]] || { echo "Error: --run requires an argument" >&2; exit 1; };       run=$2;       shift 2 ;;
		--list-presets) listPresets=1; shift ;;
		--fsleyes)   [[ $# -ge 2 ]] || { echo "Error: --fsleyes requires an argument" >&2; exit 1; };   fsleyesBin=$2; shift 2 ;;
		--matlab)    useMatlab=1; shift ;;
		--matdir)    [[ $# -ge 2 ]] || { echo "Error: --matdir requires an argument" >&2; exit 1; };    matdir=$2;    shift 2 ;;
		-h|--help)   usage; exit 0 ;;
		-*)          echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
		*)           if [[ -n $target ]]; then echo "Error: only one manifest/directory allowed" >&2; exit 1; fi
		             target=$1; shift ;;
	esac
done

# ---- FSLeyes launcher: fsleyes-ase on PATH, else the plugin in FSLeyes' own Python ----
run_launcher() {
	if command -v fsleyes-ase > /dev/null 2>&1; then
		exec fsleyes-ase "$@"
	fi
	fsl=${fsleyesBin:-$(command -v fsleyes 2>/dev/null)}
	[[ -z $fsl && -n $FSLDIR ]] && fsl=$FSLDIR/bin/fsleyes
	py=""
	for c in "$(dirname "$fsl")/python" "$FSLDIR/bin/python" "$FSLDIR/bin/fslpython"; do
		[[ -x $c ]] && "$c" -c 'import fsleyes_ase' 2>/dev/null && { py=$c; break; }
	done
	if [[ -z $py ]]; then
		echo "Error: fsleyes_ase is not installed in FSLeyes' Python (see docs/fsleyes.md), or use --matlab" >&2
		exit 1
	fi
	local args=("$@")
	[[ -n $fsl && $listPresets -eq 0 ]] && ! [[ " ${args[*]} " == *" --fsleyes "* ]] && args+=(--fsleyes "$fsl")
	exec "$py" -m fsleyes_ase.launch "${args[@]}"
}

if [[ $listPresets -eq 1 ]]; then run_launcher --list-presets; fi
if [[ -z $target ]]; then usage >&2; exit 1; fi
if [[ ! -e $target ]]; then echo "Error: not found: $target" >&2; exit 1; fi

# ---- FSLeyes (default) ----
if [[ $useMatlab -eq 0 ]]; then
	args=("$target")
	[[ -n $preset ]] && args+=(--preset "$preset")
	[[ -n $run ]] && args+=(--run "$run")
	[[ $download -eq 1 ]] && args+=(--download)
	[[ -n $fsleyesBin ]] && args+=(--fsleyes "$fsleyesBin")
	# a manifest: open its fit run folder
	if [[ -f $target && $target == *_manifest.json ]]; then args[0]=$(dirname "$target"); fi
	run_launcher "${args[@]}"
fi

# ---- resolve the manifest ----
if [[ -d $target ]]; then
	manifest=$(find "$target" -name '*_manifest.json' -type f -print0 2>/dev/null \
		| xargs -0 ls -1t 2>/dev/null | head -n 1)
	if [[ -z $manifest ]]; then echo "Error: no *_manifest.json found under $target" >&2; exit 1; fi
elif [[ -f $target ]]; then
	manifest=$target
fi
manifest="$(cd "$(dirname "$manifest")" && pwd)/$(basename "$manifest")"
if [[ ! -d $matdir ]]; then echo "Error: matdir not found: $matdir" >&2; exit 1; fi
matdir="$(cd "$matdir" && pwd)"

# ---- locate matlab (shell aliases aren't visible to bash) ----
if ! command -v "$matlabBin" > /dev/null 2>&1; then
	found=""
	[[ $matlabBin == matlab ]] && found=$(ls -1d /Applications/MATLAB_R*.app/bin/matlab 2>/dev/null | sort | tail -n 1)
	if [[ -n $found && -x $found ]]; then
		matlabBin=$found
	else
		echo "Error: MATLAB executable not found: $matlabBin (use --matlabBin)" >&2; exit 1
	fi
fi

# mq <str>: escape single quotes for a MATLAB string literal
mq() { local sq="'"; printf '%s' "${1//$sq/$sq$sq}"; }

echo "Opening viewer for: $manifest"
cmd="try"
cmd+=" addpath(genpath('$(mq "$matdir")'));"
cmd+=" V = ASE_Viewer('$(mq "$manifest")'); V.initWindow;"
cmd+=" fprintf('Viewer open; close the window to exit.\n');"
cmd+=" uiwait(V.window);"
cmd+=" catch ME; fprintf(2,'%s\n',getReport(ME)); exit(1); end;"
cmd+=" exit(0);"

exec "$matlabBin" -nodesktop -nosplash -r "$cmd"
