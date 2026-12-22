#!/bin/bash

# asePreProcess.sh: prepares each session's ASE data for fitting, from the BIDS dataset (hemoConvert.sh) and the
# anatomy stage (hemoAnat.sh). Sessions: sub-<s>_ses-<t>, working folder <allSubjDir>/sub-<s>/ses-<t>/<aseSubjDir>
# (docs/sessions.md). The ASE run: the ase_run column of sessions.tsv, or the session's only run.
# Per session, per echo (1..nEchos) of that run:
#   1. copy the BIDS NIfTI (all frames, acquisition order) into raw/, de-oblique; copy its sidecar and the
#      image comments the converter read (dTE / z-moment per frame)
#   3. build the combined json header (all echos)
#   4. anatomy: link the anatomy stage's outputs (FreeSurfer volumes, registration target, tissue mask;
#      derivatives sub-<s>/ses-<t>/anat/) into the session under the names below. They must be current:
#      run hemoAnat.sh first. See docs/anatomy.md.
#   5. register ase_base (raw echo-1 spin echo of repetition <baseSpinEcho>, default the middle one; or frame <baseFrame>)
#      to the anatomical (3dAllineate,
#      registerDof parameters) and make the inverse matrix. The settings are recorded next to the
#      matrix; a change re-registers.
#   6. brain mask on the ASE grid (brainMaskName): the anatomy's whole brain (fsrecon: FreeSurfer's
#      skull-stripped brainmask.mgz, which includes the sulcal CSF that aseg leaves out, or
#      brainMaskSource) resampled linearly, thresholded at brainMaskThresh, enclosed holes filled. Empty
#      brainMaskName = off. Used for the motion decision (docs/motion-correction-plan.md).
#   7. motion -> <aseProcName> (all echoes use echo 1's per-frame transforms: all echoes of a frame
#      come from the same excitation). motionMode=anchors (default): 3dvolreg on the short-tau
#      anchor frames only (dTE <= motionAnchorMaxDTE), transforms interpolated to the other frames,
#      then a decision in MATLAB (matlab/preproc/aseMotionDecide.m): no correction when the largest brain displacement is
#      below motionThreshLow, else correct and mark in-motion / high-motion frames (excluded by
#      default) in <frameUseName>. The decision and its inputs go to <motionDecisionName>; a later
#      run redoes only what its changed inputs need. motionMode=echo1: 3dvolreg on every echo-1
#      frame, applied to all echoes (the method before 2026-11-30). See docs/motion-correction-plan.md.
#      motionQC=true (default): summary images, raw and corrected echo 1, for checking the correction in a
#      viewer (motionQCDir); motionQCVolumes=true also keeps the 4D images they are made from.
#   8. transform segmentations into ASE space (nearest neighbor)
#   9. resample quality masks (qualityMaskNames) onto the ASE grid (linear -> fractions 0..1)
# Stages 4-6 come before motion correction because the motion decision needs the brain mask;
# registration only uses ase_base, which is made before motion correction.
# Existing outputs are skipped unless regenerated. Regenerating an upstream stage forces its
# downstream stages (and overwrites). Settings: config/schema.json < study file < --set and flags.
# Stages 4-6, 8 and 9 are skipped when segNames is empty.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
startDir=$PWD                       # relative --failFile paths are taken from here

# ---------------- settings: config/schema.json < study file (--config) < --set and the flags below ----------------
# Every key, its default and meaning: config/schema.json (docs/settings.md). Flags that set a key directly:
configFlagKeys="allSubjDir dataList aseSubjDir nEchos"
source "$scriptDir/../lib/hemoConfigLib.sh"
ase_config_load "$configFlagKeys" "$@"
echo "Using config: $configStudy${configArgs[*]:+ (${configArgs[*]})}"
singleSubjID=""

# regeneration / logging / retry
regenNifti=0; regenComments=0; regenHdr=0; regenMotion=0
regenTransfer=0; regenRegister=0; regenTransform=0
omitFailLog=0; retryMostRecent=0; retryFromFile=""
failFileArg=""; cohortOnly=0
logPrefix="prepASE_failures"

seriesTok='%SERIES%'
echoTok='%ECHO%'
nl=$'\n'
runTimestamp=$(date +%Y%m%d_%H%M%S)

usage() {
cat <<EOF
Usage: $0 [options]

  --config <file>        Study file (default: \$HEMO_CONFIG, else config/study.json); config/schema.json
                         holds every key and its default
  --set key=value        Override any setting (repeatable), e.g. --set segSuffix=_ase or
                         --set ase.preproc.motionQC=true
  --allSubjDir <path>    Top-level directory containing subject folders
  --singleSubjID <id>    One session only, sub-<s>_ses-<t> (default: every session of the BIDS dataset)
  --dataList <file>      Session list in allSubjDir (first column sub-<s>_ses-<t>) instead of every session
  --aseSubjDir <dir>     The session's ASE folder (in <allSubjDir>/sub-<s>/ses-<t>/)
  --nEchos <n>           Number of echos

Regeneration (overwrites; downstream stages are forced too):
  --regenNifti           copy the BIDS echoes, sidecars and comments again (forces header and motion)
  --regenComments        the same (old name)
  --regenHdr             combined json header only
  --regenMotion          motion correction (motionMode=anchors: anchor registration and decision)
  --regenAnat            redo stage 4 (FreeSurfer conversion); forces registration and
                         segmentation transforms. --regenTransfer is the old name.
  --regenRegister        re-register ase_base to anatomical (forces segmentation transforms)
  --regenTransform       segmentation transforms, quality-mask and brain-mask resampling only

Logging / retry:
  --omitFailLog | --retryMostRecent | --retryFromFile <file> | --help
  --failFile <file>      write the run log (completed subjects, failures) here instead of
                         <paths.logDir>/prepASE_failures_<timestamp>.txt (default <allSubjDir>/logs;
                         hemoSubmit.sh: one per session)
  --cohortOnly           process no subject: only the cohort motion figure (hemoSubmit.sh's final job)

On a SLURM node, AFNI uses the job's cores (OMP_NUM_THREADS = SLURM_CPUS_PER_TASK unless set), and
MATLAB runs single-threaded when the job has one core. Cluster runs: bin/hemoSubmit.sh ase.preprocess.
EOF
}

need_arg() {
	if [[ $# -lt 2 ]]; then echo "Error: $1 requires an argument" >&2; exit 1; fi
}

# ---- parse flags ----
while [[ $# -gt 0 ]]; do
	case "$1" in
		--config|--set|--allSubjDir|--dataList|--aseSubjDir|--nEchos)
		                   need_arg "$@"; shift 2 ;;     # settings: read by ase_config_load
		--singleSubjID)    need_arg "$@"; singleSubjID=$2;   shift 2 ;;
		--retryFromFile)   need_arg "$@"; retryFromFile=$2;  shift 2 ;;
		--regenNifti)      regenNifti=1;      shift ;;
		--regenComments)   regenComments=1;   shift ;;
		--regenHdr)        regenHdr=1;        shift ;;
		--regenMotion)     regenMotion=1;     shift ;;
		--regenTransfer|--regenAnat) regenTransfer=1; shift ;;
		--regenRegister)   regenRegister=1;   shift ;;
		--regenTransform)  regenTransform=1;  shift ;;
		--omitFailLog)     omitFailLog=1;     shift ;;
		--retryMostRecent) retryMostRecent=1; shift ;;
		--failFile)        need_arg "$@"; failFileArg=$2; shift 2 ;;
		--cohortOnly)      cohortOnly=1;      shift ;;
		-h|--help)         usage; exit 0 ;;
		*)
			echo "Unknown option: $1" >&2
			echo "Usage: $0 [options]  (use --help for details)" >&2
			exit 1 ;;
	esac
done

# ---- cores of a SLURM job: AFNI's OpenMP threads; MATLAB single-threaded on one core ----
if [[ -n ${SLURM_CPUS_PER_TASK:-} ]]; then export OMP_NUM_THREADS=${OMP_NUM_THREADS:-$SLURM_CPUS_PER_TASK}; fi
matlabOpts=""
[[ ${SLURM_CPUS_PER_TASK:-} == 1 ]] && matlabOpts="-singleCompThread"

# ---- resolve paths to absolute (script cd's into subject dirs later) ----
if [[ ! -d $allSubjDir ]]; then echo "Error: allSubjDir not found: $allSubjDir" >&2; exit 1; fi
allSubjDir="$(cd "$allSubjDir" && pwd)"
if [[ -n $retryFromFile && -e $retryFromFile ]]; then
	retryFromFile="$(cd "$(dirname "$retryFromFile")" && pwd)/$(basename "$retryFromFile")"
fi

# ---- validate settings ----
is_int() { [[ $1 =~ ^[0-9]+$ ]]; }
for k in nEchos; do
	if ! is_int "${!k}"; then echo "Error: $k must be a non-negative integer (got: ${!k})" >&2; exit 1; fi
done
if ((nEchos < 1)); then echo "Error: nEchos must be >= 1" >&2; exit 1; fi
for k in rawNii pattern_dicomHdr pattern_dteHdr; do
	if [[ ${!k} != *"$seriesTok"* ]]; then echo "Error: $k must contain $seriesTok (got: ${!k})" >&2; exit 1; fi
done
for k in aseProcName motionParamName; do
	if ((nEchos > 1)) && [[ ${!k} != *"$echoTok"* ]]; then
		echo "Error: $k must contain $echoTok when nEchos > 1 (got: ${!k})" >&2; exit 1
	fi
done

if [[ ! $xventExcludeLabels =~ ^[0-9]+(,[0-9]+)*$ ]]; then
	echo "Error: xventExcludeLabels must be comma-separated label numbers (got: $xventExcludeLabels)" >&2; exit 1
fi
if [[ -n $brainMaskName && ! $brainMaskThresh =~ ^0?\.[0-9]+$ ]]; then
	echo "Error: brainMaskThresh must be a fraction between 0 and 1 (got: $brainMaskThresh)" >&2; exit 1
fi
case $motionMode in
	anchors|echo1) ;;
	perEcho) echo "Error: motionMode=perEcho was removed (2026-11-30): echo 2 is never registered across TE; use anchors or echo1" >&2; exit 1 ;;
	*) echo "Error: motionMode must be anchors or echo1 (got: $motionMode)" >&2; exit 1 ;;
esac
for k in motionAnchorMaxDTE motionThreshLow motionJumpThresh motionJumpTransMM motionJumpRotRad motionThreshHigh motionRepDropFrac; do
	if [[ ! ${!k} =~ ^[0-9]+([.][0-9]+)?$|^[.][0-9]+$ ]]; then echo "Error: $k must be a non-negative number (got: ${!k})" >&2; exit 1; fi
done
for k in motionReportFullReg motionQC motionQCVolumes; do
	if [[ ${!k} != true && ${!k} != false ]]; then echo "Error: $k must be true or false (got: ${!k})" >&2; exit 1; fi
done
if [[ -n $baseFrame ]]; then
	if ! is_int "$baseFrame"; then echo "Error: baseFrame must be empty or a non-negative integer (got: $baseFrame)" >&2; exit 1; fi
elif [[ ! $baseSpinEcho =~ ^[1-9][0-9]*$ && $baseSpinEcho != middle ]]; then
	echo "Error: baseSpinEcho must be a repetition number (1, 2, ...) or middle (got: $baseSpinEcho); or set baseFrame" >&2; exit 1
fi
if [[ $motionJumpRule != displacement && $motionJumpRule != parameters ]]; then
	echo "Error: motionJumpRule must be displacement or parameters (got: $motionJumpRule)" >&2; exit 1
fi
for k in motionJumpAction motionHighAction; do
	if [[ ${!k} != correct && ${!k} != exclude ]]; then echo "Error: $k must be correct or exclude (got: ${!k})" >&2; exit 1; fi
done
# what the motion decision depends on besides its input files (recorded in motionDecisionName)
motionSchema=2                      # bump when aseMotionDecide.m's rules change (2: jump rules)
motionSettingsA="anchorMaxDTE=$motionAnchorMaxDTE volregOpts=$volregOpts"   # the base itself: its checksum (motion_sigA)
motionSettingsB="schema=$motionSchema threshLow=$motionThreshLow jumpRule=$motionJumpRule jumpThresh=$motionJumpThresh jumpTransMM=$motionJumpTransMM jumpRotRad=$motionJumpRotRad jumpAction=$motionJumpAction threshHigh=$motionThreshHigh highAction=$motionHighAction repDropFrac=$motionRepDropFrac applyInterp=$motionApplyInterp"
case $registerDof in
	12) regWarp=affine_general ;;
	9)  regWarp=shift_rotate_scale ;;
	6)  regWarp=shift_rotate ;;
	*)  echo "Error: registerDof must be 12, 9 or 6 (got: $registerDof)" >&2; exit 1 ;;
esac
if [[ " $allineateOpts " == *" -warp "* ]]; then
	echo "Error: allineateOpts contains -warp; set registerDof instead" >&2; exit 1
fi
# what stage 5 was run with; recorded next to the matrix so a change forces a new registration
# ("anatSource=fsrecon" stays in the text so the matrices made before the AFNI route was removed are kept)
regSettings="anatSource=fsrecon regBaseName=$regBaseName registerDof=$registerDof allineateOpts=$allineateOpts"
regStampName="${tformName%.aff12.1D}_settings.txt"
baseStampName="${baseName%.gz}"; baseStampName="${baseStampName%.nii}_settings.txt"   # the frame ase_base was made from

# ---------------- helpers ----------------
is_num() { [[ $1 =~ ^-?[0-9]+([.][0-9]+)?([eE][-+]?[0-9]+)?$ ]]; }
subst_series() { local s=${1//"$seriesTok"/$2}; printf '%s' "$s"; }
subst_echo()   { local s=${1//"$echoTok"/$2};   printf '%s' "$s"; }
strip_nii()    { local b=${1%.gz}; b=${b%.nii}; printf '%s' "$b"; }

# json_num <file> <key>: value of a top-level "key": number line (dcm2niix layout)
json_num() {
	tr -d '\r' < "$1" | sed -n "s/^[[:space:]]*\"$2\"[[:space:]]*:[[:space:]]*\([-+0-9.eE]*\)[[:space:]]*,\{0,1\}[[:space:]]*$/\1/p" | head -n 1
}
dte_field() { tr -d '\r' < "$1" | sed -n "$2"; }
count_lines() { printf '%s\n' "$1" | grep -c .; }
file_md5() {
	if command -v md5sum > /dev/null 2>&1; then md5sum < "$1" | awk '{print $1}'; else md5 -q "$1"; fi
}
# json_str <file> <key>: value of a top-level "key": "string" line (as written by this script)
mq() { local sq="'"; printf '%s' "${1//$sq/$sq$sq}"; }   # MATLAB single-quoted string content
# json_s <text>: a JSON string; json_n <number>: a JSON number (".5" -> "0.5")
json_s() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\t'/\\t}; s=${s//$'\n'/\\n}; printf '"%s"' "$s"; }
json_n() { local v=$1; [[ $v == .* ]] && v="0$v"; printf '%s' "$v"; }
# provenance records of derived files (lib/hemoProvenance.py; docs/outputs.md): prov <command> ...;
# prov_reason <file>: why it is not current (empty when current)
prov() { python3 "$scriptDir/../lib/hemoProvenance.py" "$@"; }
prov_reason() { python3 "$scriptDir/../lib/hemoProvenance.py" check --quiet "$1" 2>&1 | head -n 1; }
# prov_setting <file> <key>: the setting recorded when <file> was made (empty: no record or no such key)
prov_setting() {
	local d b; d=$(dirname "$1"); b=$(basename "$1"); b=${b%.gz}; b=${b%.nii}
	python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("settings", {}).get(sys.argv[2], ""))' \
		"$d/provenance/$b.json" "$2" 2>/dev/null
}
codeVersion=$(git -C "$scriptDir/.." rev-parse --short HEAD 2>/dev/null)
if [[ -n $codeVersion ]]; then
	[[ -n $(git -C "$scriptDir/.." status --porcelain --untracked-files=no 2>/dev/null) ]] && codeVersion+="+uncommitted"
else
	codeVersion=$(sed -n 's/^commit //p' "$scriptDir/../COMMIT" 2>/dev/null | head -n 1)   # hemoSubmit.sh snapshot
	[[ -n $codeVersion ]] || codeVersion=unknown
fi

matlab_label() { if [[ -n $matlabCompiled ]]; then printf 'compiled build %s' "$matlabCompiled"; else printf '%s' "$matlabBin"; fi; }
# run_matlab <entry> <args.json> <log>: one MATLAB step (matlab/entry/hemoMatlab.m), output to the log;
# the compiled build when matlabCompiled is set (its cache in a temporary folder under TMPDIR, which a
# SLURM job sets to /scratch/<job>; removed after the call, so none is left in /tmp outside a job), else MATLAB
run_matlab() {
	if [[ -n $matlabCompiled ]]; then
		local mcr rc
		mcr=$(mktemp -d "${TMPDIR:-/tmp}/mcr_cache.XXXXXX") || return 1
		env -u FREESURFER_HOME -u FSFAST_HOME MCR_CACHE_ROOT="$mcr" \
			"$matlabCompiled/run_hemoMatlab.sh" "$matlabRuntime" "$1" "$2" > "$3" 2>&1
		rc=$?
		rm -rf "$mcr"
		return $rc
	else
		"$matlabBin" $matlabOpts -batch "addpath(genpath('$(mq "$matdir/matlab")')); hemoMatlab('$1', '$(mq "$2")')" > "$3" 2>&1
	fi
}
relpath() { python3 -c 'import os, sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' "$1" "$2"; }
json_str() { sed -n "s/^[[:space:]]*\"$2\"[[:space:]]*:[[:space:]]*\"\(.*\)\"[[:space:]]*,\{0,1\}[[:space:]]*$/\1/p" "$1" | head -n 1; }

# motion_frames <header>: frame layout of echo 1 from the combined header (first echo entry):
# sets mfN (frames), mfSweep, mfReps, mfAnchors (0-based sweep frames with dTE <= motionAnchorMaxDTE,
# comma-separated), mfSE (0-based sweep frames with dTE = 0, the spin echoes, one per repetition;
# "-" if none); returns 1 with mfErr set if the header cannot be read
motion_frames() {
	local out
	mfErr=""
	out=$(tr -d '\r' < "$1" | awk -v maxDte="$motionAnchorMaxDTE" '
		/"dTE_ms"[[:space:]]*:/ && !d { s = $0; sub(/.*\[/, "", s); sub(/\].*/, "", s); n = split(s, D, ","); d = 1 }
		/"MaxDTE_ms"[[:space:]]*:/ && !mx { s = $0; sub(/.*:[[:space:]]*/, "", s); sub(/,.*/, "", s); mx = s + 0; hm = 1 }
		/"StepDTE_ms"[[:space:]]*:/ && !st { s = $0; sub(/.*:[[:space:]]*/, "", s); sub(/,.*/, "", s); st = s + 0 }
		END {
			if (!d || !hm || st <= 0) { print "ERR"; exit }
			nSweep = int(mx / st + 0.5) + 1; nReps = int(n / nSweep)
			a = ""; se = ""
			for (f = 0; f < nSweep * nReps; f++) {
				if (D[f+1] + 0 <= maxDte) a = (a == "" ? f : a "," f)
				if (D[f+1] + 0 == 0) se = (se == "" ? f : se "," f)
			}
			print n, nSweep, nReps, (se == "" ? "-" : se), a
		}')
	if [[ $out == ERR || -z $out ]]; then mfErr="could not read dTE_ms / MaxDTE_ms / StepDTE_ms from $1"; return 1; fi
	read -r mfN mfSweep mfReps mfSE mfAnchors <<< "$out"
	if [[ -z $mfAnchors ]]; then mfErr="no sweep frame has dTE <= motionAnchorMaxDTE ($motionAnchorMaxDTE ms) in $1"; return 1; fi
	return 0
}

# base_frame <header>: the echo-1 frame that becomes baseName: baseFrame if set, else the spin echo of
# repetition baseSpinEcho (middle: the spin echo nearest the middle of the series). Sets bfFrame and bfWhy;
# returns 1 with bfErr set
base_frame() {
	local se k
	bfErr=""
	if [[ -n $baseFrame ]]; then bfFrame=$baseFrame; bfWhy="frame $baseFrame (baseFrame)"; return 0; fi
	motion_frames "$1" || { bfErr=$mfErr; return 1; }
	if [[ $mfSE == - ]]; then bfErr="baseSpinEcho: no spin echo (dTE = 0) among the sweep frames in $1"; return 1; fi
	IFS=',' read -ra se <<< "$mfSE"
	if [[ $baseSpinEcho == middle ]]; then
		k=$(awk -v n="$mfN" -v s="$mfSE" 'BEGIN { m = (n - 1) / 2; c = split(s, a, ","); b = 1
			for (i = 2; i <= c; i++) if ((a[i] - m)^2 < (a[b] - m)^2) b = i; print b }')
	else
		k=$baseSpinEcho
	fi
	if ((k > ${#se[@]})); then bfErr="baseSpinEcho=$baseSpinEcho, but $1 has ${#se[@]} spin echo(es) (frames $mfSE)"; return 1; fi
	bfFrame=${se[k-1]}; bfWhy="spin echo of repetition $k of ${#se[@]}, frame $bfFrame"
	return 0
}
base_stamp() { printf 'frame=%s raw=%s' "$bfFrame" "$(subst_series "$rawNii" "${echoNums[0]}")"; }

gammaBarMHz=42.577478518      # proton gyromagnetic ratio / 2pi (MHz/T), CODATA 2018
dteExpr='s/.*_DTE=\([-0-9.]*\)us_.*/\1/p'
zmExpr='s/.*ZMoment=\([^T]*\)Tms\/m.*/\1/p'
maxExpr='s/.*_MaxDTE=\([-0-9.]*\)us.*/\1/p'
stepExpr='s/.*_dTE=\([-0-9.]*\)us.*/\1/p'

log_raw() { if ((omitFailLog == 0)); then printf '%s' "$1" >> "$failFile"; fi; }
record_fail() { printf '%s' "$1"; failLog+=$1; log_raw "$1"; ((nfail++)); }

# segmentation / quality-mask lists
segArr=(); qmArr=()
[[ -n $segNames ]] && IFS=',' read -ra segArr <<< "$segNames"
[[ -n $qualityMaskNames ]] && IFS=',' read -ra qmArr <<< "$qualityMaskNames"
nSeg=${#segArr[@]}
nQm=${#qmArr[@]}
# stage-4 items: the anatomy stage's outputs, linked into the session. xferList = the name in the session;
# xferSrcList = the anatomy stage's name: sub-<s>_ses-<t>_<xferSrcList>.nii.gz in <session>/anat/
xferList=(); xferSrcList=()
fsBrainmask=""
derivedPairs=$(python3 -c 'import json, sys
for k, v in json.loads(sys.argv[1]).items():
    if v: print("%s\t%s" % (k, v))' "$anatomy_derivedVolumes") || { echo "Error: anatomy.derivedVolumes is not a JSON object" >&2; exit 1; }
derived_name() { printf '%s\n' "$derivedPairs" | awk -F'\t' -v k="$1" '$1 == k {print $2; f=1} END {exit !f}'; }
if ((nSeg > 0)); then
	IFS=',' read -ra fsItems <<< "$fsVolumes"
	for item in "${fsItems[@]}"; do
		if [[ $item != *=* || -z ${item%%=*} || -z ${item#*=} ]]; then
			echo "Error: fsVolumes entries must be <file>=<name> (got: $item)" >&2; exit 1
		fi
		src=$(derived_name "${item%%=*}") || continue     # not made by the anatomy stage: not linked
		xferSrcList+=("$src"); xferList+=("${item#*=}")
		[[ ${item%%=*} == brainmask.mgz ]] && fsBrainmask=${item#*=}
	done
	xferSrcList+=("$regTargetName" "$tissueMaskName"); xferList+=("$regBaseName" "$xventName")
fi
nXfer=${#xferList[@]}
if [[ $brainMaskSource == auto ]]; then
	if [[ -n $fsBrainmask ]]; then
		brainMaskSource=$fsBrainmask
	elif [[ -n $brainMaskName ]]; then
		echo "Error: brainMaskSource=auto needs a brainmask.mgz entry in fsVolumes and anatomy.derivedVolumes (or set brainMaskSource)" >&2; exit 1
	fi
fi
# what stage 6 was made with; recorded next to the mask so a change rebuilds it
brainMaskStampName="${brainMaskName%.gz}"; brainMaskStampName="${brainMaskStampName%.nii}_settings.txt"
brainMaskSettings="source=$brainMaskSource thresh=$brainMaskThresh fillHoles=1"
# the xvent mask is built when a later stage uses it
needXvent=0
if ((nSeg > 0)); then
	for e in "${qmArr[@]}" "${segArr[@]}"; do [[ $e == "$xventName" ]] && needXvent=1; done
fi

xfer_index() { local j; for ((j = 0; j < nXfer; j++)); do [[ ${xferList[j]} == "$1" ]] && { printf '%d' "$j"; return 0; }; done; return 1; }

# xfer_required <name>: a later stage reads it: the registration target, the xvent mask when used, the brain
# mask source and the quality masks; a missing segmentation is left out with a warning (as aseFit.sh does).
xfer_required() {
	local e
	[[ $1 == "$regBaseName" ]] && return 0
	((needXvent == 1)) && [[ $1 == "$xventName" ]] && return 0
	[[ -n $brainMaskName && $1 == "$brainMaskSource" ]] && return 0
	for e in "${qmArr[@]}"; do [[ $e == "$1" ]] && return 0; done
	return 1
}

# avail <name>: file exists in subjBase or is scheduled to be made
avail() {
	local j
	[[ -e $subjBase/$1 ]] && return 0
	[[ $1 == "$regBaseName" && $brainDo == 1 ]] && return 0
	[[ $1 == "$xventName" && $xventDo == 1 ]] && return 0
	for ((j = 0; j < nXfer; j++)); do
		[[ ${xferList[j]} == "$1" && ${xferDo[j]} == 1 ]] && return 0
	done
	return 1
}

# tools
needTools="3dinfo 3drefit 3dvolreg 3dcalc"
[[ $motionMode == echo1 ]] && ((nEchos > 1)) && needTools+=" 3dAllineate"
[[ $motionMode == anchors ]] && needTools+=" 3dAllineate 3dAutomask 3dTcat"
[[ $motionMode == anchors && $motionQC == true ]] && needTools+=" 3dTstat"
((nSeg > 0)) && needTools+=" 3dAllineate cat_matvec python3"
((nSeg > 0)) && [[ -n $brainMaskName ]] && needTools+=" 3dmask_tool"
for t in $needTools; do
	if ! command -v "$t" > /dev/null 2>&1; then
		echo "Error: $t not found on PATH" >&2
		exit 1
	fi
done
# motionMode=anchors decides in MATLAB: locate it (shell aliases are not visible to bash, so fall back
# to a standard install), and the code (matdir, default: this repository)
if [[ $motionMode == anchors ]]; then
	[[ -z $matdir ]] && matdir="$(cd "$scriptDir/.." && pwd)"
	if [[ ! -e $matdir/matlab/preproc/aseMotionDecide.m ]]; then
		echo "Error: matdir has no matlab/preproc/aseMotionDecide.m: $matdir" >&2; exit 1
	fi
	if [[ -n $matlabCompiled ]]; then
		[[ -x $matlabCompiled/run_hemoMatlab.sh ]] || { echo "Error: matlabCompiled has no run_hemoMatlab.sh: $matlabCompiled" >&2; exit 1; }
		[[ -d $matlabRuntime ]] || { echo "Error: matlabRuntime (the build's MATLAB or Runtime root) not found: '$matlabRuntime'" >&2; exit 1; }
		echo "MATLAB steps: compiled build $matlabCompiled (runtime $matlabRuntime)"
	elif ! command -v "$matlabBin" > /dev/null 2>&1; then
		found=""
		[[ $matlabBin == matlab ]] && found=$(ls -1d /Applications/MATLAB_R*.app/bin/matlab 2>/dev/null | sort | tail -n 1)
		if [[ -n $found && -x $found ]]; then
			echo "Note: '$matlabBin' not on PATH; using $found"
			matlabBin=$found
		else
			echo "Error: MATLAB not found ($matlabBin). motionMode=anchors needs it for the motion decision:" >&2
			echo "       set matlabBin (config or --set), or run without MATLAB with --set motionMode=echo1" >&2
			exit 1
		fi
	fi
fi
echo "Anatomy: FreeSurfer recon, registration $registerDof parameters ($regWarp)"

# AFNI build in use, and whether its 3dAllineate knows the registration cost (old builds,
# e.g. 18.0.22, lack lpa+ and would otherwise fail on every subject)
afniVer=$(3dvolreg -ver 2>&1 | head -n 1 | sed "s/^++ 3dvolreg: //")
echo "AFNI: $(dirname "$(command -v 3dvolreg)") (${afniVer:-version unknown})"
if ((nSeg > 0)) && [[ $allineateOpts =~ -cost[[:space:]]+([^[:space:]]+) ]]; then
	allineateCost=${BASH_REMATCH[1]}
	if ! 3dAllineate -HELP 2>/dev/null | grep -qF -- "$allineateCost"; then
		echo "Error: this AFNI's 3dAllineate does not know the cost '$allineateCost' (from allineateOpts)." >&2
		echo "       Put a newer AFNI first on PATH, e.g. /usr/pubsw/packages/AFNI/26.0.10 on the cluster." >&2
		exit 1
	fi
fi

# ---------------------------------------------------------------------------
# planning: which stages run for a subject, and are their inputs available?
# ---------------------------------------------------------------------------
check_subject() {
	local ei series nii side dte proc mc nraw j k name base idx srcErr
	missingReasons=""; ok=1
	echoNums=(); doNiiE=(); doSideE=(); doCommE=(); doMotionE=(); xferDo=(); segDo=(); qmDo=()
	anyNii=0; anySide=0; anyComm=0; anyMotion=0
	doRegister=0; doInverse=0; doHdr=0; brainDo=0; xventDo=0; bmDo=0; baseDo=0

	# the session's ASE run (hemoSessions.py: ase_run in sessions.tsv, or the only run; never guessed)
	local runOut
	if ! runOut=$(python3 "$scriptDir/../lib/hemoSessions.py" ase-run "$subjID" ${configArgs[@]+"${configArgs[@]}"} 2>&1); then
		missingReasons+="  - ${runOut#Error: }${nl}"
		return 1
	fi
	IFS=$'\t' read -r aseRun aseHow <<< "$(printf '%s\n' "$runOut" | head -n 1)"   # the run label, how it was chosen
	bidsNii=(); bidsJson=(); bidsCmt=()
	while IFS= read -r nii; do
		bidsNii+=("$nii"); bidsJson+=("${nii%.nii*}.json"); bidsCmt+=("${nii%.nii*}.comments.txt")
	done < <(printf '%s\n' "$runOut" | tail -n +2)

	for ((ei = 0; ei < nEchos; ei++)); do
		for f in "${bidsNii[ei]}" "${bidsJson[ei]}" "${bidsCmt[ei]}"; do
			[[ -s $f ]] || { ok=0; missingReasons+="  - not found (or empty) in the BIDS dataset: $f${nl}"; }
		done
		((ok == 1)) || return 1
		series=$(json_str "${bidsJson[ei]}" SourceSeries)
		[[ $series =~ ^[0-9]+$ ]] || { missingReasons+="  - no SourceSeries in ${bidsJson[ei]}${nl}"; return 1; }
		echoNums+=("$series")
		nii=$(subst_series "$rawNii" "$series")
		side=$(subst_series "$pattern_dicomHdr" "$series")
		dte=$(subst_series "$pattern_dteHdr" "$series")
		proc=$(subst_echo "$aseProcName" "$((ei + 1))")
		mc=$(subst_echo "$motionParamName" "$((ei + 1))")

		# the copies of echo ei: redone together when one is missing, or its BIDS file changed since
		doNiiE[ei]=0; doSideE[ei]=0; doCommE[ei]=0; doMotionE[ei]=0
		if ((regenNifti == 1 || regenComments == 1)) || [[ ! -e $subjBase/$nii || ! -e $subjBase/$side || ! -e $subjBase/$dte ]]; then
			doNiiE[ei]=1
		else
			for f in "$nii" "$side" "$dte"; do
				why=$(prov_reason "$subjBase/$f")
				if [[ $why == stale* ]]; then
					doNiiE[ei]=1; warnMsg+="  - note: copying echo $((ei + 1)) again: ${why#*: }${nl}"; break
				fi
			done
		fi
		if ((doNiiE[ei] == 1)); then doSideE[ei]=1; doCommE[ei]=1; anyNii=1; anySide=1; anyComm=1; fi
		if ((regenMotion == 1 || doNiiE[ei] == 1)) || [[ ! -e $subjBase/$proc || ! -e $subjBase/$mc ]]; then
			doMotionE[ei]=1; anyMotion=1
		fi
	done

	# echo1 mode over outputs made by motionMode=anchors: redo, so no stale frame exclusion remains
	if [[ $motionMode == echo1 && -e $subjBase/$motionDecisionName ]]; then anyMotion=1; fi
	if [[ $motionMode == echo1 ]] && ((anyMotion == 1)); then
		# echoes > 1 reuse echo 1's transforms, so all echoes are redone together. Existing outputs
		# (e.g. from motionMode=perEcho) are left alone unless regenerated with --regenMotion.
		for ((ei = 0; ei < nEchos; ei++)); do doMotionE[ei]=1; done
	fi

	if ((regenHdr == 1 || anyNii == 1 || anySide == 1 || anyComm == 1)) || [[ ! -e $subjBase/$hdrFileName ]]; then
		doHdr=1
	fi
	plan_base

	# ---- anatomical transfer, registration, segmentation transforms ----
	if ((nSeg > 0)); then
		for ((j = 0; j < nXfer; j++)); do
			name=${xferList[j]}; src="$anatDir/sub-${sessSub}_ses-${sessSes}_${xferSrcList[j]}.nii.gz"; xferDo[j]=0
			if [[ ! -e $src ]]; then
				if xfer_required "$name"; then
					ok=0; missingReasons+="  - the anatomy stage's $(basename "$src") is not in $anatDir: run hemoAnat.sh first${nl}"
				else
					warnMsg+="  - warning: the anatomy stage made no $(basename "$src"); $name left out${nl}"
				fi
				continue
			fi
			why=$(prov_reason "$src")
			if [[ -n $why ]]; then
				ok=0; missingReasons+="  - the anatomy stage's $(basename "$src") is not current (${why%% *}): run hemoAnat.sh run${nl}"
				continue
			fi
			if ((regenTransfer == 1)) || [[ ! -L $subjBase/$name || ! -e $subjBase/$name ]]; then
				xferDo[j]=1
			elif [[ $(readlink "$subjBase/$name") != "$(relpath "$src" "$(dirname "$subjBase/$name")")" ]]; then
				xferDo[j]=1; warnMsg+="  - note: relinking $name: it pointed elsewhere${nl}"
			elif why=$(prov_reason "$subjBase/$name") && [[ -n $why ]]; then
				xferDo[j]=1; warnMsg+="  - note: relinking $name: ${why#*: }${nl}"
			fi
		done
		idx=$(xfer_index "$regBaseName") && brainDo=${xferDo[idx]}
		idx=$(xfer_index "$xventName") && xventDo=${xferDo[idx]}

		if ((regenRegister == 1 || brainDo == 1 || baseDo == 1)) || [[ ! -e $subjBase/$tformName ]]; then doRegister=1; fi
		# a matrix made with other settings (e.g. the old BOLD-aligned anatomy) is not reused
		if ((doRegister == 0)); then
			if [[ ! -e $subjBase/$regStampName ]]; then
				doRegister=1
				warnMsg+="  - note: existing $tformName has no record of its settings; re-registering to the FreeSurfer anatomy${nl}"
			elif [[ $(cat "$subjBase/$regStampName") != "$regSettings" ]]; then
				doRegister=1
				warnMsg+="  - note: registration settings changed since $tformName was made; re-registering${nl}"
			fi
		fi
		if [[ $tformApplyName != "$tformName" ]]; then
			if ((doRegister == 1)) || [[ ! -e $subjBase/$tformApplyName ]]; then doInverse=1; fi
		fi
		if ((doRegister == 1)) && ! avail "$regBaseName"; then
			ok=0; missingReasons+="  - registration target $regBaseName not available${nl}"
		fi

		for ((k = 0; k < nSeg; k++)); do
			name=${segArr[k]}; base=$(strip_nii "$name")
			segDo[k]=0
			if ! avail "$name"; then
				warnMsg+="  - warning: segmentation $name not available; left out${nl}"   # aseFit.sh warns too
				continue
			fi
			srcNew=0
			if [[ $name == "$xventName" ]]; then srcNew=$xventDo
			elif idx=$(xfer_index "$name"); then srcNew=${xferDo[idx]}; fi
			if ((regenTransform == 1 || doRegister == 1 || srcNew == 1)) || [[ ! -e $subjBase/$(ase_grid_name "$name") ]]; then
				segDo[k]=1
			elif why=$(prov_reason "$subjBase/$(ase_grid_name "$name")") && [[ -n $why ]]; then
				segDo[k]=1; warnMsg+="  - note: redoing $(ase_grid_name "$name"): ${why##*: }${nl}"
			fi
		done

		# quality masks: same matrix, but onto the ASE grid (master = baseName)
		for ((k = 0; k < nQm; k++)); do
			name=${qmArr[k]}; base=$(strip_nii "$name")
			srcNew=0
			if [[ $name == "$xventName" ]]; then
				srcNew=$xventDo
			elif idx=$(xfer_index "$name"); then
				srcNew=${xferDo[idx]}
			fi
			if ! avail "$name"; then
				ok=0; missingReasons+="  - quality mask $name not available (not in fsVolumes, not built)${nl}"
				continue
			fi
			qmDo[k]=0
			if ((regenTransform == 1 || doRegister == 1)) || [[ ! -e $subjBase/$(ase_grid_name "$name") ]] || ((srcNew == 1)); then
				qmDo[k]=1
			elif why=$(prov_reason "$subjBase/$(ase_grid_name "$name")") && [[ -n $why ]]; then
				qmDo[k]=1; warnMsg+="  - note: redoing $(ase_grid_name "$name"): ${why##*: }${nl}"
			fi
		done

		# brain mask on the ASE grid: same matrix; redone with the registration or its source
		if [[ -n $brainMaskName ]]; then
			srcNew=0
			if idx=$(xfer_index "$brainMaskSource"); then srcNew=${xferDo[idx]}; fi
			if ! avail "$brainMaskSource"; then
				ok=0; missingReasons+="  - brain mask source $brainMaskSource not available (fsrecon: brainmask.mgz in the recon's mri folder; or set brainMaskSource, or brainMaskName= to skip the mask)${nl}"
			elif ((regenTransform == 1 || doRegister == 1 || srcNew == 1)) || [[ ! -e $subjBase/$brainMaskName ]]; then
				bmDo=1
			elif [[ ! -e $subjBase/$brainMaskStampName || $(cat "$subjBase/$brainMaskStampName") != "$brainMaskSettings" ]]; then
				bmDo=1; warnMsg+="  - note: $brainMaskName was made with other settings (or before they were recorded); rebuilding${nl}"
			fi
		fi
	fi

	plan_motion_anchors
	((ok == 1))
}

# ase_base is rebuilt (baseDo=1) when echo 1 is reconverted or its source frame changes (baseFrame,
# baseSpinEcho); that forces the registration and the motion stage. A base made before the source
# was recorded is taken to be frame 0 (the only choice then).
plan_base() {
	local hdr=$subjBase/$hdrFileName want
	if ((doNiiE[0] == 1)) || [[ ! -e $subjBase/$baseName ]]; then baseDo=1; return 0; fi
	[[ -e $hdr ]] || return 0                       # resolved when the header exists (stage 3)
	if ! base_frame "$hdr"; then ok=0; missingReasons+="  - $bfErr${nl}"; return 0; fi
	want=$(base_stamp)
	if [[ -e $subjBase/$baseStampName ]]; then
		[[ $(cat "$subjBase/$baseStampName") == "$want" ]] && return 0
		baseDo=1; warnMsg+="  - note: the base frame changed: rebuilding $baseName from $bfWhy (forces registration and motion)${nl}"
	elif ((bfFrame != 0)); then
		baseDo=1; warnMsg+="  - note: rebuilding $baseName (made from frame 0) from $bfWhy (forces registration and motion)${nl}"
	fi
	return 0
}

# motionMode=anchors: part A (anchor registration) and part B (decision, outputs) are redone only
# when their recorded inputs (sigA / sigB in motionDecisionName) changed. Sets motionDoA,
# motionDoB, motionWhy, and anyMotion=1 when either is needed.
motion_sigA() {
	local nii1
	nii1=$(subst_series "$rawNii" "${echoNums[0]}")
	motion_frames "$subjBase/$hdrFileName" || return 1
	printf 'anchors=%s;raw=%s;base=%s;%s' "$mfAnchors" "$(file_md5 "$subjBase/$nii1")" \
		"$(file_md5 "$subjBase/$baseName")" "$motionSettingsA"
}
motion_sigB() {
	local m="automask"
	if [[ -n $brainMaskName && -e $subjBase/$brainMaskName ]]; then m=$(file_md5 "$subjBase/$brainMaskName"); fi
	printf 'mask=%s;%s' "$m" "$motionSettingsB"
}
plan_motion_anchors() {
	local dec=$subjBase/$motionDecisionName f ei sig
	motionDoA=0; motionDoB=0; motionWhy=""
	[[ $motionMode == anchors ]] || return 0
	if ((anyMotion == 1)); then
		motionDoA=1; motionWhy="motion outputs missing or regenerated"
	elif ((baseDo == 1)); then
		motionDoA=1; motionWhy="$baseName rebuilt ($bfWhy)"
	elif ((doHdr == 1)); then
		motionDoA=1; motionWhy="header rebuilt"
	elif [[ ! -e $dec ]]; then
		motionDoA=1; motionWhy="no $motionDecisionName (first anchors run)"
	elif [[ ! -e $subjBase/$baseName ]]; then
		motionDoA=1; motionWhy="$baseName missing"
	else
		for f in "$motionAnchorMatName" "$motionAnchorParName" "$motionMatName" "$frameUseName"; do
			[[ -e $subjBase/$f ]] || { motionDoA=1; motionWhy="$f missing"; }
		done
		for ((ei = 0; ei < nEchos; ei++)); do
			[[ -e $subjBase/$(subst_echo "$aseProcName" "$((ei + 1))") ]] || { motionDoA=1; motionWhy="motion-corrected echo missing"; }
		done
		if ((motionDoA == 0)); then
			if ! sig=$(motion_sigA); then
				ok=0; missingReasons+="  - $mfErr${nl}"; return 0
			fi
			[[ $sig == "$(json_str "$dec" sigA)" ]] || { motionDoA=1; motionWhy="anchor registration inputs changed (raw data, base, anchors or volregOpts)"; }
		fi
	fi
	if ((motionDoA == 1)); then
		motionDoB=1
	elif [[ -n $motionReportName && ! -e $subjBase/$motionReportName ]]; then
		motionDoB=1; motionWhy="$motionReportName missing"
	elif [[ $motionReportFullReg == true && ( ! -e $subjBase/$motionFullMatName || ! -e $subjBase/$motionFullParName ) ]]; then
		motionDoB=1; motionWhy="every-frame registration requested for the report"
	elif [[ -n $motionReportName && $(json_str "$dec" applied) != none ]] && \
			[[ ! -e $subjBase/$motionAfterMatName || ( $motionReportFullReg == true && ! -e $subjBase/$motionAfterFullMatName ) ]]; then
		motionDoB=1; motionWhy="registration after correction, for the report"
	elif [[ $motionQC == true ]] && qc_missing "$subjBase"; then
		motionDoB=1; motionWhy="motion QC images requested"
	elif ((bmDo == 1 || doRegister == 1)); then
		motionDoB=1; motionWhy="brain mask rebuilt"
	elif [[ $(motion_sigB) != "$(json_str "$dec" sigB)" ]]; then
		motionDoB=1; motionWhy="decision inputs changed (brain mask or motion settings)"
	fi
	((motionDoA == 1 || motionDoB == 1)) && anyMotion=1
	return 0
}

# ---------------------------------------------------------------------------
# stages (run with cwd = subjBase; set procErr and return 1 on failure)
# ---------------------------------------------------------------------------
# take_single_output <dir> <glob> <dest>: move the one file matching glob in dir to dest, remove dir
take_single_output() {
	local d=$1 g=$2 dest=$3 matches=()
	takeErr=""
	shopt -s nullglob
	matches=("$d"/$g)
	shopt -u nullglob
	if ((${#matches[@]} != 1)); then
		takeErr="expected 1 output matching $g, got ${#matches[@]}"
		((${#matches[@]} > 0)) && takeErr+=" ($(basename -a "${matches[@]}" | tr '\n' ' '))"
		rm -rf "$d"; return 1
	fi
	mv "${matches[0]}" "$dest" || { takeErr="could not move output to $dest"; rm -rf "$d"; return 1; }
	rm -rf "$d"
}

# stage 1: the session's copies of the BIDS echoes (de-obliqued), their sidecars and image comments
stage_nifti() {
	local ei series nii side dte
	for ((ei = 0; ei < nEchos; ei++)); do
		((doNiiE[ei] == 1)) || continue
		series=${echoNums[ei]}
		nii=$(subst_series "$rawNii" "$series")
		side=$(subst_series "$pattern_dicomHdr" "$series")
		dte=$(subst_series "$pattern_dteHdr" "$series")
		echo "[$subjID] Copying echo $((ei + 1)) (series $series, run $aseRun: $aseHow) from the BIDS dataset -> $nii"
		rm -f "$nii" "$side" "$dte"
		if ! cp "${bidsNii[ei]}" "$nii" || ! cp "${bidsJson[ei]}" "$side" || ! cp "${bidsCmt[ei]}" "$dte"; then
			rm -f "$nii" "$side" "$dte"
			procErr+="  - could not copy echo $((ei + 1)) from ${bidsNii[ei]}${nl}"; return 1
		fi
		# de-oblique (as the old conversion did; AFNI reads the transform from the NIfTI header)
		if 3dinfo "$nii" 2> /dev/null | grep -q 'Data Axes Tilt:.*Oblique'; then
			echo "[$subjID] De-obliquing $nii"
			if ! 3drefit -deoblique "$nii"; then
				procErr+="  - 3drefit -deoblique failed for $nii${nl}"; return 1
			fi
		fi
		prov write "$nii" --madeBy "asePreProcess stage 1 (ASE echo from the BIDS dataset, de-obliqued)" \
			--input "${bidsNii[ei]}" --setting aseRun="$aseRun" --code "$codeVersion" && \
		prov write "$side" --madeBy "asePreProcess stage 1 (the echo's BIDS sidecar)" --input "${bidsJson[ei]}" \
			--code "$codeVersion" && \
		prov write "$dte" --madeBy "asePreProcess stage 1 (the echo's image comments, read by hemoConvert)" \
			--input "${bidsCmt[ei]}" --code "$codeVersion" \
			|| { procErr+="  - could not write the provenance records of echo $((ei + 1))${nl}"; return 1; }
	done
	drop_other_runs
	return 0
}

# drop_other_runs: raw/ holds the chosen run only; copies of other series (an earlier ase_run) and their
# records are removed. raw/ is only ever copied from the BIDS dataset, so nothing is lost.
drop_other_runs() {
	local pat f keep ei
	for pat in "$rawNii" "$pattern_dicomHdr" "$pattern_dteHdr"; do
		for f in $(subst_series "$pat" '*'); do
			[[ -e $f ]] || continue
			keep=0
			for ((ei = 0; ei < nEchos; ei++)); do
				[[ $f == "$(subst_series "$pat" "${echoNums[ei]}")" ]] && keep=1
			done
			((keep == 1)) && continue
			echo "[$subjID] Removing $f (not a series of run $aseRun)"
			rm -f "$f" "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hemoProvenance as P; print(P.record_path(sys.argv[2]))' "$scriptDir/../lib" "$f")"
		done
	done
}

# build_header <outfile>: one json for all echos (frames in acquisition/header order)
build_header() {
	local out=$1
	local ei series echoLabel dte side nii nLines ntNii
	local dteRaw zmRaw maxRaw stepRaw v nu
	local b0e fe te te_ms dteMs maxMs stepMs zmCsv proc sth sthLine
	local B0="" freq="" blocks="" block
	local firstDte="" firstZm=""
	hdrErr=""

	for ((ei = 0; ei < nEchos; ei++)); do
		series=${echoNums[ei]}; echoLabel=$((ei + 1))
		nii=$(subst_series "$rawNii" "$series")
		side="$subjBase/$(subst_series "$pattern_dicomHdr" "$series")"
		dte="$subjBase/$(subst_series "$pattern_dteHdr" "$series")"
		proc=$(subst_echo "$aseProcName" "$echoLabel")

		b0e=$(json_num "$side" MagneticFieldStrength)
		fe=$(json_num "$side" ImagingFrequency)
		te=$(json_num "$side" EchoTime)
		for v in "$b0e" "$fe" "$te"; do
			if ! is_num "$v"; then
				hdrErr+="  - missing/invalid MagneticFieldStrength, ImagingFrequency or EchoTime in $side${nl}"; return 1
			fi
		done
		if [[ -z $B0 ]]; then
			B0=$b0e; freq=$fe
		else
			[[ $b0e == "$B0" ]]  || warnMsg+="  - warning: MagneticFieldStrength for echo $echoLabel ($b0e) differs from echo 1 ($B0)${nl}"
			[[ $fe == "$freq" ]] || warnMsg+="  - warning: ImagingFrequency for echo $echoLabel ($fe) differs from echo 1 ($freq)${nl}"
		fi
		te_ms=$(awk -v t="$te" 'BEGIN{printf "%.10g", t*1000}')
		# slice thickness (mm; needed for z-shim correction). Optional: omitted from the header if absent.
		sth=$(json_num "$side" SliceThickness)
		sthLine=""
		if is_num "$sth"; then
			sthLine=$(printf '\n      "SliceThickness_mm": %s,' "$sth")
		else
			warnMsg+="  - warning: SliceThickness not found in $side (z-shim correction will be unavailable)${nl}"
		fi

		nLines=$(tr -d '\r' < "$dte" | grep -c '_DTE=')
		if ((nLines == 0)); then hdrErr+="  - no '_DTE=' entries found in $dte${nl}"; return 1; fi
		ntNii=$(3dinfo -nt "$nii" 2> /dev/null)   # relative: AFNI splits paths on spaces
		if [[ ! $ntNii =~ ^[0-9]+$ ]] || ((ntNii != nLines)); then
			hdrErr+="  - frame count mismatch for series $series: $nii has '$ntNii' frames but $dte has $nLines rows${nl}"; return 1
		fi
		dteRaw=$(dte_field "$dte" "$dteExpr")
		zmRaw=$(dte_field "$dte" "$zmExpr")
		maxRaw=$(dte_field "$dte" "$maxExpr")
		stepRaw=$(dte_field "$dte" "$stepExpr")
		for v in "$dteRaw" "$zmRaw" "$maxRaw" "$stepRaw"; do
			if [[ $(count_lines "$v") -ne $nLines ]]; then
				hdrErr+="  - could not parse DTE/ZMoment/MaxDTE/dTE from every line of $dte${nl}"; return 1
			fi
		done
		for v in $dteRaw $zmRaw $maxRaw $stepRaw; do
			if ! is_num "$v"; then hdrErr+="  - non-numeric value '$v' parsed from $dte${nl}"; return 1; fi
		done
		nu=$(printf '%s\n' "$maxRaw"  | sort -u | grep -c .)
		((nu > 1)) && warnMsg+="  - warning: MaxDTE varies between lines of $dte (using first)${nl}"
		nu=$(printf '%s\n' "$stepRaw" | sort -u | grep -c .)
		((nu > 1)) && warnMsg+="  - warning: dTE step varies between lines of $dte (using first)${nl}"

		dteMs=$(printf '%s\n' "$dteRaw" | awk '{printf "%.10g\n", $1/1000}' | paste -sd, -)
		maxMs=$(printf '%s\n' "$maxRaw"  | head -n 1 | awk '{printf "%.10g", $1/1000}')
		stepMs=$(printf '%s\n' "$stepRaw" | head -n 1 | awk '{printf "%.10g", $1/1000}')
		zmCsv=$(printf '%s\n' "$zmRaw" | paste -sd, -)

		if [[ -z $firstDte ]]; then
			firstDte=$dteMs; firstZm=$zmCsv
		else
			[[ $dteMs == "$firstDte" ]] || warnMsg+="  - warning: dTE values for echo $echoLabel differ from echo 1${nl}"
			# echo k's z-moments are echo 1's scaled by the ratio of their dephasing times (e.g. 76/44 ms),
			# zero at the same frames; warn only if they are not a constant multiple
			zmCheck=$(awk -v a="$firstZm" -v b="$zmCsv" 'BEGIN {
				n = split(a, x, ","); m = split(b, y, ",")
				if (n != m) { print "a different number of frames"; exit }
				r = ""
				for (i = 1; i <= n; i++) {
					if ((x[i] + 0 == 0) != (y[i] + 0 == 0)) { print "zero at different frames"; exit }
					if (x[i] + 0 != 0) {
						q = y[i] / x[i]
						if (r == "") r = q
						else if (q / r > 1.01 || q / r < 0.99) { print "not a constant multiple"; exit }
					}
				}
				print "ok" }')
			[[ $zmCheck == ok ]] || warnMsg+="  - warning: ZMoment values for echo $echoLabel vs echo 1: $zmCheck (expected echo 1's scaled by the dephasing-time ratio)${nl}"
		fi

		block=$(printf '    {\n      "echo": %d,\n      "series": "%s",\n      "EchoTime_ms": %s,%s\n      "nFrames": %d,\n      "MaxDTE_ms": %s,\n      "StepDTE_ms": %s,\n      "dTE_ms": [%s],\n      "ZMoment": [%s],\n      "file": "%s"\n    }' \
			"$echoLabel" "$series" "$te_ms" "$sthLine" "$nLines" "$maxMs" "$stepMs" "$dteMs" "$zmCsv" "$proc")
		blocks+="${blocks:+,$nl}$block"
	done

	# actual field strength from the proton imaging frequency (MagneticFieldStrength is the nominal
	# value, e.g. 3 for a 2.89 T Prisma); used by aseFit.sh for t_crit and the OEF scale
	b0T=$(awk -v f="$freq" -v g="$gammaBarMHz" 'BEGIN { printf "%.6f", f / g }')
	{
		printf '{\n'
		printf '  "subject": "%s",\n' "$subjID"
		printf '  "created": "%s",\n' "$runTimestamp"
		printf '  "units": {"MagneticFieldStrength": "T", "ImagingFrequency": "MHz", "B0_T": "T", "EchoTime": "ms", "dTE": "ms", "MaxDTE": "ms", "StepDTE": "ms", "ZMoment": "Tms/m"},\n'
		printf '  "frame_order": "acquisition (header row) order; frame i of each echo file matches dTE_ms[i] and ZMoment[i]; not sorted",\n'
		printf '  "MagneticFieldStrength": %s,\n' "$B0"
		printf '  "ImagingFrequency": %s,\n' "$freq"
		printf '  "B0_T": %s,\n' "$b0T"
		printf '  "B0_source": "ImagingFrequency / %s MHz/T (proton gamma/2pi)",\n' "$gammaBarMHz"
		printf '  "nEchos": %d,\n' "$nEchos"
		printf '  "echos": [\n%s\n  ]\n' "$blocks"
		printf '}\n'
	} > "$out.tmp" && mv "$out.tmp" "$out"
}

stage_header() {
	((doHdr == 1)) || return 0
	echo "[$subjID] Building header: $hdrFileName"
	if ! build_header "$subjBase/$hdrFileName"; then
		rm -f "$subjBase/$hdrFileName.tmp"
		procErr+=$hdrErr; return 1
	fi
	return 0
}

# base volume for motion correction / registration: frame <baseFrame> of echo 1, or the spin echo of
# repetition <baseSpinEcho> (made when missing, or when its source frame changed: see plan_base)
# motionMode=echo1: estimate motion on echo 1, apply the same per-frame transforms to all echoes
stage_motion_echo1() {
	local ei series nii proc mc mc1
	series=${echoNums[0]}
	nii=$(subst_series "$rawNii" "$series")
	proc=$(subst_echo "$aseProcName" 1)
	mc1=$(subst_echo "$motionParamName" 1)
	echo "[$subjID] Motion correcting echo 1 -> $proc (transforms -> $motionMatName)"
	rm -f "$mc1" "$motionMatName"
	if ! 3dvolreg $volregOpts -base "$baseName" -dfile "$mc1" -1Dmatrix_save "$motionMatName" \
			-prefix "$proc" -overwrite "$nii"; then
		rm -f "$proc" "$mc1" "$motionMatName"
		procErr+="  - 3dvolreg failed for $nii${nl}"; return 1
	fi
	if [[ ! -e $proc || ! -s $motionMatName ]]; then
		procErr+="  - expected output not found after 3dvolreg: $proc / $motionMatName${nl}"; return 1
	fi
	for ((ei = 1; ei < nEchos; ei++)); do
		series=${echoNums[ei]}
		nii=$(subst_series "$rawNii" "$series")
		proc=$(subst_echo "$aseProcName" "$((ei + 1))")
		mc=$(subst_echo "$motionParamName" "$((ei + 1))")
		if [[ $(3dinfo -nv "$nii" 2>/dev/null) != $(3dinfo -nv "$(subst_series "$rawNii" "${echoNums[0]}")" 2>/dev/null) ]]; then
			procErr+="  - echo $((ei + 1)) has a different number of frames than echo 1; cannot reuse its transforms${nl}"; return 1
		fi
		echo "[$subjID] Applying echo-1 transforms to echo $((ei + 1)) -> $proc ($motionApplyInterp)"
		if ! 3dAllineate -1Dmatrix_apply "$motionMatName" -source "$nii" -master "$baseName" \
				-final "$motionApplyInterp" -prefix "$proc" -overwrite; then
			rm -f "$proc"
			procErr+="  - 3dAllineate (apply echo-1 motion) failed for $nii${nl}"; return 1
		fi
		cp -f "$mc1" "$mc"                     # same motion as echo 1, by construction
	done
	return 0
}

ensure_base() {
	local nii1
	nii1=$(subst_series "$rawNii" "${echoNums[0]}")
	if [[ -e $baseName ]] && ((baseDo == 0)); then
		# a base from before the source was recorded: record it if it is the frame asked for
		if [[ ! -e $baseStampName ]] && base_frame "$hdrFileName" && ((bfFrame == 0)); then base_stamp > "$baseStampName"; fi
		return 0
	fi
	base_frame "$hdrFileName" || { procErr+="  - $bfErr${nl}"; return 1; }
	rm -f "$baseName" "$baseStampName"
	echo "[$subjID] Creating $baseName from $nii1[$bfFrame] ($bfWhy)"
	if ! 3dcalc -a "${nii1}[${bfFrame}]" -expr a -prefix "$baseName"; then
		rm -f "$baseName"
		procErr+="  - could not create $baseName from $nii1${nl}"; return 1
	fi
	base_stamp > "$baseStampName"
	baseDo=0
	return 0
}

stage_motion() {
	((anyMotion == 1)) || return 0
	ensure_base || return 1
	case $motionMode in
		anchors) stage_motion_anchors ;;
		echo1)   rm -f "$motionDecisionName" "$frameUseName" "$motionAnchorMatName" "$motionAnchorParName"
		         stage_motion_echo1 ;;
	esac
}

# motionMode=anchors (docs/motion-correction-plan.md). Part A: 3dvolreg on the anchor frames.
# Part B: interpolate and decide in MATLAB (aseMotionDecide.m, which also draws motionReport), write the per-frame transforms, parameters and
# frame use; resample the echoes only when the applied correction changed. The decision file is
# written last, so a failed run leaves none and is redone.
# motion_qc: images for checking the correction in a viewer (motionQC=true), raw and corrected echo 1
# side by side (identical when the decision is 'none'): anchors_<v> (the anchor frames, 4D),
# anchors_std_<v> (their standard deviation), and with two or more repetitions repdiff_<v> (each
# sweep frame of repetition r minus the same frame of repetition 1: same dTE, so motion and noise
# only) and repdiff_rms_<v>. Motion shows as bright rims at edges. Needs motion_frames' mf* values.
motion_qc() {
	local raw proc d=$motionQCDir v tag f r nS=$mfSweep
	raw=$(subst_series "$rawNii" "${echoNums[0]}"); proc=$(subst_echo "$aseProcName" 1)
	qc_clear; mkdir -p "$d" || return 1
	for v in "raw:$raw" "mc:$proc"; do
		tag=${v%%:*}; f=${v#*:}
		3dTcat -prefix "$d/anchors_$tag.nii.gz" "${f}[$mfAnchors]" > /dev/null 2>&1 || return 1
		3dTstat -stdev -prefix "$d/anchors_std_$tag.nii.gz" "$d/anchors_$tag.nii.gz" > /dev/null 2>&1 || return 1
		if ((mfReps >= 2)); then
			for ((r = 1; r < mfReps; r++)); do
				3dcalc -a "${f}[0..$((nS - 1))]" -b "${f}[$((r * nS))..$(((r + 1) * nS - 1))]" -expr 'b-a' \
					-datum float -prefix "$d/tmp_rd$(printf '%03d' "$r").nii.gz" > /dev/null 2>&1 || return 1
			done
			3dTcat -prefix "$d/repdiff_$tag.nii.gz" "$d"/tmp_rd*.nii.gz > /dev/null 2>&1 || return 1
			rm -f "$d"/tmp_rd*.nii.gz
			3dTstat -l2norm -prefix "$d/tmp_l2.nii.gz" "$d/repdiff_$tag.nii.gz" > /dev/null 2>&1 || return 1
			3dcalc -a "$d/tmp_l2.nii.gz" -expr "a/sqrt($((nS * (mfReps - 1))))" -prefix "$d/repdiff_rms_$tag.nii.gz" \
				> /dev/null 2>&1 || return 1
			rm -f "$d/tmp_l2.nii.gz"
		fi
		# the 4D images (about 100 MB per subject) only on request
		[[ $motionQCVolumes == true ]] || rm -f "$d/anchors_$tag.nii.gz" "$d/repdiff_$tag.nii.gz"
	done
	return 0
}

# qc_clear: remove the motion QC images (not the report or its registrations, which share the folder)
qc_clear() {
	rm -f "$motionQCDir"/anchors_*.nii* "$motionQCDir"/repdiff_*.nii* "$motionQCDir"/tmp_*.nii*
}

# qc_missing <session>: true when the requested motion QC images are not all there
qc_missing() {
	[[ ! -e $1/$motionQCDir/anchors_std_mc.nii.gz ]] && return 0
	[[ $motionQCVolumes == true && ! -e $1/$motionQCDir/anchors_mc.nii.gz ]] && return 0
	return 1
}

stage_motion_anchors() {
	local nii1 nii ei proc nv mask maskLabel res decision applied
	local prevApplied="" resample=0 sigA sigB nAnch tmp=.motion_tmp
	nii1=$(subst_series "$rawNii" "${echoNums[0]}")
	if ! motion_frames "$hdrFileName"; then procErr+="  - $mfErr${nl}"; return 1; fi
	nv=$(3dinfo -nv "$nii1" 2>/dev/null)
	if [[ $nv != "$mfN" ]]; then procErr+="  - $nii1 has '$nv' frames but $hdrFileName lists $mfN${nl}"; return 1; fi
	for ((ei = 1; ei < nEchos; ei++)); do
		nii=$(subst_series "$rawNii" "${echoNums[ei]}")
		if [[ $(3dinfo -nv "$nii" 2>/dev/null) != "$nv" ]]; then
			procErr+="  - echo $((ei + 1)) has a different number of frames than echo 1; cannot reuse its transforms${nl}"; return 1
		fi
	done
	nAnch=$(awk -F, '{print NF}' <<< "$mfAnchors")
	[[ -e $motionDecisionName ]] && prevApplied=$(json_str "$motionDecisionName" applied)
	echo "[$subjID] Motion ($motionWhy)"
	rm -f "$motionDecisionName"
	rm -rf "$tmp"; mkdir -p "$tmp"

	# ---- A: register the anchors ----
	if ((motionDoA == 1)); then
		echo "[$subjID] Registering $nAnch anchor frames (dTE <= $motionAnchorMaxDTE ms) of $nii1 to $baseName"
		rm -f "$motionAnchorMatName" "$motionAnchorParName" "$motionFullMatName" "$motionFullParName"   # both relative to the base
		if ! 3dvolreg $volregOpts -base "$baseName" -dfile "$motionAnchorParName" -1Dmatrix_save "$motionAnchorMatName" \
				-prefix NULL "${nii1}[$mfAnchors]"; then
			rm -f "$motionAnchorMatName" "$motionAnchorParName"; rm -rf "$tmp"
			procErr+="  - 3dvolreg (anchor frames) failed for $nii1${nl}"; return 1
		fi
		resample=1
	fi

	# ---- optional: every frame registered, only for the report's comparison ----
	if [[ $motionReportFullReg == true && ( ! -e $motionFullMatName || ! -e $motionFullParName ) ]]; then
		echo "[$subjID] Registering every frame of $nii1 for the motion report (motionReportFullReg)"
		if ! 3dvolreg $volregOpts -base "$baseName" -dfile "$motionFullParName" -1Dmatrix_save "$motionFullMatName" \
				-prefix NULL "$nii1"; then
			rm -f "$motionFullMatName" "$motionFullParName"; rm -rf "$tmp"
			procErr+="  - 3dvolreg (every frame, for the report) failed for $nii1${nl}"; return 1
		fi
	fi

	# ---- B: decide (MATLAB: matlab/preproc/aseMotionDecide.m, then the report) ----
	if [[ -n $brainMaskName && -e $brainMaskName ]]; then
		mask=$subjBase/$brainMaskName; maskLabel=$brainMaskName
	else
		mask=$subjBase/$tmp/automask.nii.gz; maskLabel="3dAutomask of $baseName"
		if ! 3dAutomask -prefix "$mask" "$baseName" > /dev/null 2>&1; then
			rm -rf "$tmp"; procErr+="  - 3dAutomask of $baseName failed${nl}"; return 1
		fi
		[[ -n $brainMaskName ]] && warnMsg+="  - note: $brainMaskName not available; motion decision used 3dAutomask of $baseName${nl}"
	fi
	sigA=$(motion_sigA) && sigB=$(motion_sigB) || { rm -rf "$tmp"; procErr+="  - could not record the motion inputs${nl}"; return 1; }
	local T=$subjBase/$tmp full=false bfUsed=0
	[[ $motionReportFullReg == true ]] && full=true
	[[ -e $baseStampName ]] && bfUsed=$(sed -n 's/^frame=\([0-9]*\).*/\1/p' "$baseStampName")
	cat > "$T/decide.json" <<-JSON
	{"hdrFile": $(json_s "$subjBase/$hdrFileName"), "baseFile": $(json_s "$subjBase/$baseName"),
	 "maskFile": $(json_s "$mask"), "maskLabel": $(json_s "$maskLabel"),
	 "anchorMatFile": $(json_s "$subjBase/$motionAnchorMatName"), "anchorParFile": $(json_s "$subjBase/$motionAnchorParName"),
	 "anchors": [$mfAnchors], "baseFrame": ${bfUsed:-0}, "anchorMaxDTE": $(json_n "$motionAnchorMaxDTE"),
	 "threshLow": $(json_n "$motionThreshLow"), "jumpRule": $(json_s "$motionJumpRule"), "jumpThresh": $(json_n "$motionJumpThresh"),
	 "jumpTransMM": $(json_n "$motionJumpTransMM"), "jumpRotRad": $(json_n "$motionJumpRotRad"), "jumpAction": $(json_s "$motionJumpAction"),
	 "threshHigh": $(json_n "$motionThreshHigh"), "highAction": $(json_s "$motionHighAction"), "repDropFrac": $(json_n "$motionRepDropFrac"),
	 "applyInterp": $(json_s "$motionApplyInterp"), "volregOpts": $(json_s "$volregOpts"), "sigA": $(json_s "$sigA"),
	 "sigB": $(json_s "$sigB"), "reason": $(json_s "$motionWhy"), "schema": $motionSchema,
	 "outMat": $(json_s "$T/mat.1D"), "outPar": $(json_s "$T/par.1D"), "outUse": $(json_s "$T/use.1D"),
	 "outDecision": $(json_s "$T/decision.json"), "outR": $(json_s "$T/R.mat"), "outResult": $(json_s "$T/result.txt")}
	JSON
	if ! run_matlab motionDecide "$T/decide.json" "$T/matlab.log" || [[ ! -s $T/result.txt ]]; then
		procErr+="  - motion decision in MATLAB failed ($(matlab_label); log below). To preprocess without MATLAB, set motionMode=echo1.${nl}$(grep -v '^ *$' "$T/matlab.log" | tail -n 15 | sed 's/^/      /')${nl}"
		rm -rf "$tmp"; return 1
	fi
	res=$(cat "$T/result.txt")
	rv() { sed -n "s/^$1=//p" <<< "$res"; }
	decision=$(rv decision)
	applied=none; [[ $decision == correct ]] && applied=$motionApplyInterp
	[[ $applied != "$prevApplied" ]] && resample=1
	for ((ei = 0; ei < nEchos; ei++)); do
		[[ -e $(subst_echo "$aseProcName" "$((ei + 1))") ]] || resample=1
	done

	# ---- outputs (the decision file last) ----
	mv -f "$tmp/mat.1D" "$motionMatName" && mv -f "$tmp/use.1D" "$frameUseName" || { rm -rf "$tmp"; procErr+="  - could not write $motionMatName / $frameUseName${nl}"; return 1; }
	for ((ei = 0; ei < nEchos; ei++)); do cp -f "$tmp/par.1D" "$(subst_echo "$motionParamName" "$((ei + 1))")"; done
	if ((resample == 1)); then
		rm -f "$motionAfterMatName" "$motionAfterParName" "$motionAfterFullMatName" "$motionAfterFullParName"
		qc_clear
		for ((ei = 0; ei < nEchos; ei++)); do
			nii=$(subst_series "$rawNii" "${echoNums[ei]}"); proc=$(subst_echo "$aseProcName" "$((ei + 1))")
			rm -f "$proc"
			if [[ $decision == correct ]]; then
				echo "[$subjID] Applying the motion transforms to echo $((ei + 1)) -> $proc ($motionApplyInterp)"
				3dAllineate -1Dmatrix_apply "$motionMatName" -source "$nii" -master "$baseName" \
					-final "$motionApplyInterp" -prefix "$proc" -overwrite || { rm -f "$proc"; rm -rf "$tmp"; procErr+="  - 3dAllineate (apply motion) failed for $nii${nl}"; return 1; }
			else
				echo "[$subjID] No motion correction: copying echo $((ei + 1)) -> $proc"
				3dTcat -prefix "$proc" -overwrite "$nii" > /dev/null 2>&1 || { rm -f "$proc"; rm -rf "$tmp"; procErr+="  - 3dTcat failed for $nii${nl}"; return 1; }
			fi
		done
	else
		echo "[$subjID] Applied correction unchanged ($applied); motion-corrected echoes kept"
	fi

	# ---- the report, drawn once the corrected images exist (it registers them again) ----
	if [[ -n $motionReportName ]]; then
		cat > "$T/report.json" <<-JSON
		{"sessDir": $(json_s "$subjBase"), "decisionMat": $(json_s "$T/R.mat"), "showFullReg": $full,
		 "outFile": $(json_s "$subjBase/$motionReportName"), "volregOpts": $(json_s "$volregOpts"),
		 "procName": $(json_s "$(subst_echo "$aseProcName" 1)"),
		 "hdrFileName": $(json_s "$hdrFileName"), "baseName": $(json_s "$baseName"), "rawNii": $(json_s "$rawNii"),
		 "dicomHdrName": $(json_s "$pattern_dicomHdr"), "decisionName": $(json_s "$motionDecisionName"),
		 "anchorMatName": $(json_s "$motionAnchorMatName"), "anchorParName": $(json_s "$motionAnchorParName"),
		 "maskName": $(json_s "$brainMaskName"),
		 "fullMatName": $(json_s "$motionFullMatName"), "fullParName": $(json_s "$motionFullParName"),
		 "afterMatName": $(json_s "$motionAfterMatName"), "afterParName": $(json_s "$motionAfterParName"),
		 "afterFullMatName": $(json_s "$motionAfterFullMatName"), "afterFullParName": $(json_s "$motionAfterFullParName")}
		JSON
		if ! run_matlab motionReport "$T/report.json" "$T/report.log"; then
			procErr+="  - motion report in MATLAB failed ($(matlab_label); log below)${nl}$(grep -v '^ *$' "$T/report.log" | tail -n 15 | sed 's/^/      /')${nl}"
			rm -rf "$tmp"; return 1
		fi
	fi
	if [[ $motionQC == true ]] && qc_missing .; then
		echo "[$subjID] Motion QC images -> $motionQCDir"
		motion_qc || { qc_clear; rm -rf "$tmp"; procErr+="  - could not make the motion QC images in $motionQCDir${nl}"; return 1; }
	fi

	echo "[$subjID] Motion decision: $decision (max displacement $(rv metric) voxels at frame $(rv worstFrame); $(rv nExcluded) of $mfN frames excluded)"
	[[ -n $motionReportName ]] && echo "[$subjID] Motion report: $motionReportName"
	[[ -n $(rv excluded) ]] && warnMsg+="  - note: motion: frames excluded: $(rv excluded) (in motion: $(rv jumpFrames); high: $(rv highFrames); repetition dropped: $(rv repDropped))${nl}"
	mv -f "$tmp/decision.json" "$motionDecisionName" || { rm -rf "$tmp"; procErr+="  - could not write $motionDecisionName${nl}"; return 1; }
	rm -rf "$tmp"
	return 0
}

# FreeSurfer volumes -> NIfTI (no resampling: they share FreeSurfer's 256^3 grid),
# then the registration target and the xvent mask on that grid (docs/anat-route-report.md)
# stage 4: the anatomy stage's outputs, linked (relative) into the session under the names the later stages use
stage_anat() {
	local j name src
	((nSeg > 0)) || return 0
	for ((j = 0; j < nXfer; j++)); do
		((xferDo[j] == 1)) || continue
		name=${xferList[j]}; src="$anatDir/sub-${sessSub}_ses-${sessSes}_${xferSrcList[j]}.nii.gz"
		echo "[$subjID] Linking $name -> the anatomy stage's $(basename "$src")"
		mkdir -p "$(dirname "$name")" && rm -f "$name" && ln -s "$(relpath "$src" "$(dirname "$subjBase/$name")")" "$name" \
			|| { procErr+="  - could not link $name to $src${nl}"; return 1; }
		prov write "$name" --madeBy "asePreProcess stage 4 (link to the anatomy stage's output)" --input "$src" \
			--code "$codeVersion" || { procErr+="  - could not write the provenance record of $name${nl}"; return 1; }
	done
	return 0
}

stage_register() {
	((nSeg > 0)) || return 0
	if ((doRegister == 1)); then
		ensure_base || return 1
		echo "[$subjID] Registering $baseName to $regBaseName ($registerDof parameters)"
		rm -f "$tformName" "$regStampName"
		if ! 3dAllineate -prefix "$baseAlName" -base "$regBaseName" -master "$regBaseName" -source "$baseName" \
				$allineateOpts -warp "$regWarp" -1Dmatrix_save "$tformName" -overwrite; then
			rm -f "$tformName" "$baseAlName"
			procErr+="  - 3dAllineate registration failed${nl}"; return 1
		fi
		if [[ ! -s $tformName ]]; then
			procErr+="  - transform file not produced: $tformName${nl}"; return 1
		fi
		printf '%s' "$regSettings" > "$regStampName"
	fi
	if ((doInverse == 1)); then
		echo "[$subjID] Creating inverse transform: $tformApplyName"
		rm -f "$tformApplyName"
		if ! cat_matvec "$tformName" -I > "$tformApplyName" || [[ ! -s $tformApplyName ]]; then
			rm -f "$tformApplyName"
			procErr+="  - cat_matvec failed for $tformName${nl}"; return 1
		fi
	fi
	return 0
}

stage_segments() {
	local k seg base out t0 t1
	((nSeg > 0)) || return 0
	for ((k = 0; k < nSeg; k++)); do
		((segDo[k] == 1)) || continue
		seg=${segArr[k]}; out=$(ase_grid_name "$seg")
		echo "[$subjID] Transforming $seg -> $out (matrix: $tformApplyName)"
		t0=$(date +%s)
		if ! 3dAllineate -1Dmatrix_apply "$tformApplyName" -source "$seg" -master "$seg" -prefix "$out" -final NN -overwrite; then
			rm -f "$out"
			procErr+="  - 3dAllineate failed for $seg${nl}"; return 1
		fi
		if [[ ! -e $out ]]; then
			procErr+="  - expected output not found after 3dAllineate: $out${nl}"; return 1
		fi
		prov write "$out" --madeBy "asePreProcess stage 8 (segmentation to ASE space)" --input "$seg" \
			--input "$tformApplyName" --setting interp=NN --setting master="$seg" --code "$codeVersion" \
			|| { procErr+="  - could not write the provenance record of $out${nl}"; return 1; }
		t1=$(date +%s)
		echo "[$subjID]   done in $((t1 - t0))s"
	done
	return 0
}

# quality masks -> ASE grid with linear interpolation, so the result is a fraction (0-1)
stage_qualityMasks() {
	local k qm base out
	((nSeg > 0 && nQm > 0)) || return 0
	for ((k = 0; k < nQm; k++)); do
		((qmDo[k] == 1)) || continue
		ensure_base || return 1
		qm=${qmArr[k]}; out=$(ase_grid_name "$qm")
		echo "[$subjID] Resampling $qm -> $out on the ASE grid (linear; matrix: $tformApplyName)"
		if ! 3dAllineate -1Dmatrix_apply "$tformApplyName" -source "$qm" -master "$baseName" -prefix "$out" -final linear -overwrite; then
			rm -f "$out"
			procErr+="  - 3dAllineate (quality mask) failed for $qm${nl}"; return 1
		fi
		if [[ ! -e $out ]]; then
			procErr+="  - expected output not found after 3dAllineate: $out${nl}"; return 1
		fi
		prov write "$out" --madeBy "asePreProcess stage 9 (quality mask to the ASE grid)" --input "$qm" \
			--input "$tformApplyName" --input "$baseName" --setting interp=linear --setting master="$baseName" \
			--code "$codeVersion" || { procErr+="  - could not write the provenance record of $out${nl}"; return 1; }
	done
	return 0
}

# brain mask -> ASE grid: step(source) resampled linearly (brain fraction per ASE voxel),
# thresholded at brainMaskThresh, enclosed holes filled; settings recorded next to it
stage_brainMask() {
	((nSeg > 0 && bmDo == 1)) || return 0
	ensure_base || return 1
	echo "[$subjID] Building $brainMaskName: step($brainMaskSource) on the ASE grid (linear, fraction > $brainMaskThresh, holes filled; matrix: $tformApplyName)"
	rm -f "$brainMaskName" "$brainMaskStampName" .bm_src_tmp.nii.gz .bm_frac_tmp.nii.gz .bm_thr_tmp.nii.gz
	if ! 3dcalc -a "$brainMaskSource" -expr 'step(a)' -datum float -prefix .bm_src_tmp.nii.gz -overwrite || \
			! 3dAllineate -1Dmatrix_apply "$tformApplyName" -source .bm_src_tmp.nii.gz -master "$baseName" \
				-final linear -prefix .bm_frac_tmp.nii.gz -overwrite || \
			! 3dcalc -a .bm_frac_tmp.nii.gz -expr "ispositive(a-$brainMaskThresh)" -datum byte -prefix .bm_thr_tmp.nii.gz -overwrite || \
			! 3dmask_tool -input .bm_thr_tmp.nii.gz -fill_holes -datum byte -prefix "$brainMaskName" -overwrite; then
		rm -f "$brainMaskName" .bm_src_tmp.nii.gz .bm_frac_tmp.nii.gz .bm_thr_tmp.nii.gz
		procErr+="  - could not build $brainMaskName${nl}"; return 1
	fi
	rm -f .bm_src_tmp.nii.gz .bm_frac_tmp.nii.gz .bm_thr_tmp.nii.gz
	printf '%s' "$brainMaskSettings" > "$brainMaskStampName"
	return 0
}

process_subject() {
	procErr=""
	mkdir -p "$subjBase" && cd "$subjBase" || { procErr+="  - cannot create/enter $subjBase${nl}"; return 1; }
	ase_session_dirs || { procErr+="  - cannot create the session folders (${sessionDirs[*]}) in $subjBase${nl}"; return 1; }
	stage_nifti        || return 1   # 1  (and 2: the comments come with the echoes)
	stage_header       || return 1   # 3
	stage_anat         || return 1   # 4  anatomy
	stage_register     || return 1   # 5
	stage_brainMask    || return 1   # 6
	stage_motion       || return 1   # 7
	stage_segments     || return 1   # 8
	stage_qualityMasks || return 1   # 9
	stage_sidecars                   # descriptions for the viewer; never fails the subject
	return 0
}

# sidecars of every NIfTI file and the session / motion_qc manifests, read by the FSLeyes viewer
# (lib/aseSidecars.py; docs/fsleyes.md). Files without a provenance record get one marked unknown.
stage_sidecars() {
	prov session "$subjBase" ${configArgs[@]+"${configArgs[@]}"} > /dev/null || echo "Warning: could not write the sidecars of $subjBase (the viewer shows less)" >&2
	return 0
}

# ---------------------------------------------------------------------------
# subject list, retry, logging
# ---------------------------------------------------------------------------
cd "$allSubjDir" || { echo "Error: cannot cd to $allSubjDir" >&2; exit 1; }
if [ -z "$singleSubjID" ]; then
	ids=$(ase_session_ids "$dataList") || exit 1
	subjlist=()
	while IFS= read -r line; do [[ -n $line ]] && subjlist+=("$line"); done <<< "$ids"
else
	subjlist=("$singleSubjID")
fi
nsubj=${#subjlist[@]}
if ((cohortOnly == 1)); then subjlist=(); nsubj=0; omitFailLog=1; fi

[[ -n ${logDir-} ]] || logDir=$allSubjDir     # paths.logDir empty: allSubjDir
retryFile=""
if ((retryMostRecent == 1)); then
	retryFile=$(ls -1t "$logDir"/${logPrefix}_*.txt 2>/dev/null | head -n 1)
fi
if [[ -n $retryFromFile ]]; then
	if [[ -n $retryFile && $retryFile != "$retryFromFile" ]]; then
		echo "Warning: --retryMostRecent and --retryFromFile refer to different files; using --retryFromFile ($retryFromFile)"
	fi
	retryFile=$retryFromFile
fi
if [[ -n $retryFile && ! -e $retryFile ]]; then
	echo "Error: retry requested but specified file not found: $retryFile" >&2
	exit 1
fi
completedSubjs=()
if [[ -n $retryFile ]]; then
	while IFS= read -r line; do
		completedSubjs+=("$line")
	done < <(awk '/^\+/ {print substr($1, 2)}' "$retryFile")
	printf 'Skipping completed subjects from file: %s\nCompleted subjects:\n' "$retryFile"
	for subj in "${completedSubjs[@]}"; do printf '  - %s\n' "$subj"; done
fi

failFile=${failFileArg:-"$logDir/${logPrefix}_${runTimestamp}.txt"}
[[ $failFile == /* ]] || failFile="$startDir/$failFile"
if ((omitFailLog == 0)); then
	mkdir -p "$(dirname "$failFile")" || { echo "Error: cannot create the folder of $failFile" >&2; exit 1; }
	echo "Run started: $(date)" > "$failFile"
	echo "Completed subjects:" >> "$failFile"
fi

failLog=""; nfail=0; nok=0

echo "=================================================="
echo "Preprocessing ASE data for $nsubj subject(s)..."
subj_i=0
for subjID in "${subjlist[@]}"; do
	((subj_i++))
	if ((${#completedSubjs[@]} > 0)); then
		if printf '%s\n' "${completedSubjs[@]}" | grep -qxF "$subjID"; then
			echo "Skipping $subjID (already completed)"
			log_raw "+$subjID${nl}"
			continue
		fi
	fi

	warnMsg=""
	if ! ase_session_split "$subjID"; then
		record_fail "Skipping $subjID:${nl}  - not a session ID (sub-<subject>_ses-<session>)${nl}"
		continue
	fi
	subjDir=$(ase_session_root "$subjID")
	subjBase="$subjDir/$aseSubjDir"
	anatDir="$subjDir/anat"

	if ! check_subject; then
		record_fail "Skipping $subjID:${nl}${missingReasons}"
		continue
	fi
	if ! process_subject; then
		record_fail "Failed $subjID:${nl}${procErr}"
		continue
	fi

	if [[ -n $warnMsg ]]; then
		printf 'Warnings for %s:\n%s' "$subjID" "$warnMsg"
		log_raw "Warnings for $subjID:${nl}${warnMsg}"
	fi
	log_raw "+$subjID${nl}"
	((nok++))
	echo "Finished $subjID ($subj_i/$nsubj)"
done
cd "$allSubjDir" || exit 1

echo "=================================================="
echo "Done: $nok succeeded, $nfail failed/skipped."
# cohort motion figure (every subject in the data list that has a decision file); a failure here
# is only reported: the subjects themselves are done
if [[ $motionMode == anchors && -n $motionCohortReportName ]] && ((nsubj > 1 || cohortOnly == 1)); then
	cohortD=$(mktemp -d "${TMPDIR:-/tmp}/aseMotionCohort.XXXXXX")
	cat > "$cohortD/cohort.json" <<-JSON
	{"allSubjDir": $(json_s "$allSubjDir"), "subjects": $(json_s "$(printf '%s,' "${subjlist[@]}")"), "aseSubjDir": $(json_s "$aseSubjDir"),
	 "decisionName": $(json_s "$motionDecisionName"), "outFile": $(json_s "$allSubjDir/$motionCohortReportName")}
	JSON
	if run_matlab motionCohort "$cohortD/cohort.json" "$cohortD/cohort.log"; then
		echo "Cohort motion report: $allSubjDir/$motionCohortReportName (and .csv)"
		rm -rf "$cohortD"
	else
		echo "Warning: cohort motion report failed (log: $cohortD/cohort.log)" >&2
	fi
fi
if ((nfail > 0)); then printf '\nFailure summary:\n%s' "$failLog"; fi
if ((omitFailLog == 0)); then echo "Log: $failFile"; fi
((nfail == 0))