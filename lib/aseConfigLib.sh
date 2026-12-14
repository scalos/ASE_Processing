# Sourced by the pipeline scripts: loads the settings (lib/aseConfig.py) into shell variables.
#
#   ase_config_load "<flag keys>" "$@"
#
# Reads --config <file> and every --set key=value in the arguments, and turns each flag --<key> <value>
# whose key is listed in <flag keys> into --set key=<value>, so script flags are the last settings layer
# and go through the same checks. An entry flag:key maps a flag with another name (outPath:groupStatsDir). Then evals the flat sections (key='value'; lists as arrays) and the
# slurm section (slurm_<key>, slurm_<job>_<sub>). Sets:
#   configStudy    the study file used (absolute)
#   configArgs     array: the --config/--set arguments, to pass the same settings on (ase_config_resolve,
#                  other scripts)
# The scripts' own flag loops then skip --config, --set and the listed flags (two words each).
# Exits on a config error. Written for basic bash (no mapfile, no associative arrays).

aseLibDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ase_config_load() {
	local flagKeys=" $1 " a i n out f key
	shift
	local args=("$@")
	n=${#args[@]}
	configArgs=()
	for ((i = 0; i < n; i++)); do
		a=${args[i]}
		case $a in
			--config|--set)
				((i + 1 < n)) || { echo "Error: $a requires an argument" >&2; exit 1; }
				configArgs+=("$a" "${args[i+1]}"); ((i++)) ;;
			--*)
				f=${a#--}; key=""
				if [[ $flagKeys == *" $f "* ]]; then key=$f
				elif [[ $flagKeys == *" $f:"* ]]; then key=${flagKeys#*" $f:"}; key=${key%% *}
				fi
				if [[ -n $key ]]; then
					((i + 1 < n)) || { echo "Error: $a requires an argument" >&2; exit 1; }
					configArgs+=(--set "$key=${args[i+1]}"); ((i++))
				fi ;;
		esac
	done
	out=$(python3 "$aseLibDir/aseConfig.py" shell ${configArgs[@]+"${configArgs[@]}"}) || exit 2
	eval "$out"
}

# ase_config_resolve <file>: the merged settings (same arguments) as JSON, for MATLAB and run records
ase_config_resolve() {
	python3 "$aseLibDir/aseConfig.py" resolve --out "$1" ${configArgs[@]+"${configArgs[@]}"} || exit 2
}

# ase_config_is_flag <flag> "<flag keys>": true for --config, --set and the listed flags
ase_config_is_flag() {
	[[ $1 == --config || $1 == --set || " $2 " == *" ${1#--} "* || " $2 " == *" ${1#--}:"* ]]
}

# ase_grid_name <session name>: the name of its copy on the ASE grid (lib/aseConfig.py grid_name):
# <aseGridDir>/<stem><segSuffix>.nii.gz, or beside the source when aseGridDir is empty
ase_grid_name() {
	local b=${1##*/} d
	b=${b%.gz}; b=${b%.nii}
	if [[ -n $aseGridDir ]]; then d=$aseGridDir; else d=$(dirname "$1"); fi
	[[ $d == . ]] && d="" || d="$d/"
	printf '%s' "$d$b$segSuffix.nii.gz"
}

# ase_session_dirs: create the session subfolders the settings name (sessionDirs), in the current folder
ase_session_dirs() {
	local d
	for d in ${sessionDirs[@]+"${sessionDirs[@]}"}; do mkdir -p "$d" || return 1; done
}
