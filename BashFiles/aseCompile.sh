#!/bin/bash
# aseCompile.sh: compile the pipeline's MATLAB steps (CoreMatFiles/aseMatlab.m and everything it
# calls) into one program that runs without a MATLAB license (docs/slurm.md).
#
# Usage: aseCompile.sh <outDir> [--mcc <path>]
#   <outDir> receives run_aseMatlab.sh, the program, and BUILD (source version, mcc, date). It is
#   built in <outDir>.tmp.<pid> and moved into place only when complete.
#   Run it with:  <outDir>/run_aseMatlab.sh <MATLAB root or Runtime> <entry> <args.json>
#   (the root must be the same MATLAB version as the mcc that built it).
# Compiling takes one of the site's MATLAB Compiler licenses (2 at Martinos) for a few minutes; on
# MLSC run it as a job (aseSubmit.sh does), not on the login node.

set -u
scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/.." && pwd)"
out=""; mccBin=mcc
while [[ $# -gt 0 ]]; do
	case "$1" in
		--mcc) mccBin=$2; shift 2 ;;
		-h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) out=$1; shift ;;
	esac
done
[[ -n $out ]] || { echo "Usage: aseCompile.sh <outDir> [--mcc <path>]" >&2; exit 1; }
command -v "$mccBin" > /dev/null 2>&1 || { echo "Error: mcc not found ($mccBin)" >&2; exit 1; }
[[ -e $out/run_aseMatlab.sh ]] && { echo "Already built: $out"; exit 0; }

tmp="$out.tmp.$$"
rm -rf "$tmp"; mkdir -p "$tmp" || exit 1
incl=()
while IFS= read -r d; do incl+=(-I "$d"); done < <(find "$repoDir/CoreMatFiles" "$repoDir/Aux_Mat_Functions" -type d -not -name '.*')
# MATLAB files the dependency analysis misses, added when the MATLAB has them (paths below matlabroot):
#   R2026a: niftiinfo -> affine3d -> images.internal.affine3dImpl calls coder.gpu.internal.isGpuEnabled
#   (a .p file of GPU Coder's shared folder); without it the build fails with undefinedVarOrClass
extras=(toolbox/shared/gpucoder/gpucoder/+coder/+gpu/+internal/isGpuEnabled.p)
mroot=$(cd "$(dirname "$(command -v "$mccBin")")/.." && pwd -P)
for x in "${extras[@]}"; do [[ -e $mroot/$x ]] && incl+=(-a "$mroot/$x") && echo "Adding $x"; done
echo "Compiling $repoDir/CoreMatFiles/aseMatlab.m with $(command -v "$mccBin") -> $out"
t0=$(date +%s)
# mcc builds in the user's startup.m (userpath). At Martinos it adds FreeSurfer's MATLAB folders when
# FREESURFER_HOME / FSFAST_HOME are set: unset here (and when the build runs), so they stay out.
if ! env -u FREESURFER_HOME -u FSFAST_HOME "$mccBin" -m -R -nodisplay -R -nosplash "${incl[@]}" -d "$tmp" -o aseMatlab "$repoDir/CoreMatFiles/aseMatlab.m"; then
	rm -rf "$tmp"; echo "Error: mcc failed" >&2; exit 1
fi
[[ -e $tmp/run_aseMatlab.sh ]] || { rm -rf "$tmp"; echo "Error: mcc made no run_aseMatlab.sh" >&2; exit 1; }
{
	echo "source $(cat "$repoDir/MATLAB_TREE" 2>/dev/null || git -C "$repoDir" rev-parse --short HEAD 2>/dev/null || echo unknown)"
	echo "mcc $(command -v "$mccBin")"
	echo "matlabroot $(cd "$(dirname "$(command -v "$mccBin")")/.." && pwd -P)"
	echo "built $(date) on $(hostname) in $(( $(date +%s) - t0 )) s"
} > "$tmp/BUILD"
mkdir -p "$(dirname "$out")"
if [[ -e $out/run_aseMatlab.sh ]]; then             # another run built it meanwhile: keep that one (in use)
	rm -rf "$tmp"; echo "Already built meanwhile: $out"; exit 0
fi
rm -rf "$out" && mv "$tmp" "$out" || { echo "Error: cannot move $tmp to $out" >&2; exit 1; }
cat "$out/BUILD"
