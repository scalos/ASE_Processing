#!/bin/bash

# asePreProcess.sh: prepares ASE subject directories for fitting, starting from raw DICOMs.
# Per subject, per echo series:
#   1. convert dicoms -> 4D nifti (all frames, acquisition order) + dcm2niix json sidecar; de-oblique
#   2. build the dTE / z-moment / image-comment header (separate script, see commentScript)
#   3. build the combined json header (all echos)
#   4. anatomy. anatSource=fsrecon (default): convert the FreeSurfer volumes (fsVolumes) from
#      <fsSubjDir>/mri with mri_convert, and build the registration target (T1 x step(aseg),
#      3dUnifize) and the xvent tissue mask (aparc+aseg > 0 minus the ventricles) on FreeSurfer's
#      own grid. anatSource=afni (legacy): copy the BOLD-aligned "_al" volumes from transferSrcDir
#      (+orig -> nifti). See docs/anat-route-report.md.                                [if missing]
#   4b. optional (anatSource=afni only): build a tissue fraction (tissueFracName) from SynthSeg
#       posteriors (tissuePosteriorName): 1 - sum(background, CSF, ventricle posteriors) [if missing]
#   5. register ase_base (raw echo-1 spin echo of repetition <baseSpinEcho>, default the middle one; or frame <baseFrame>)
#      to the anatomical (3dAllineate,
#      registerDof parameters) and make the inverse matrix. The settings are recorded next to the
#      matrix; a change re-registers.
#   6. brain mask on the ASE grid (brainMaskName): the anatomy's whole brain (fsrecon: FreeSurfer's
#      skull-stripped brainmask.mgz, which includes the sulcal CSF that aseg leaves out; afni:
#      brainMaskSource) resampled linearly, thresholded at brainMaskThresh, enclosed holes filled. Empty
#      brainMaskName = off. Used for the motion decision (docs/motion-correction-plan.md).
#   7. motion -> <aseProcName> (all echoes use echo 1's per-frame transforms: all echoes of a frame
#      come from the same excitation). motionMode=anchors (default): 3dvolreg on the short-tau
#      anchor frames only (dTE <= motionAnchorMaxDTE), transforms interpolated to the other frames,
#      then a decision in MATLAB (CoreMatFiles/aseMotionDecide.m): no correction when the largest brain displacement is
#      below motionThreshLow, else correct and mark in-motion / high-motion frames (excluded by
#      default) in <frameUseName>. The decision and its inputs go to <motionDecisionName>; a later
#      run redoes only what its changed inputs need. motionMode=echo1: 3dvolreg on every echo-1
#      frame, applied to all echoes (the method before 2026-11-30). See docs/motion-correction-plan.md.
#      motionQC=true: raw and corrected echo-1 images for checking the correction in a viewer (motionQCDir).
#   8. transform segmentations into ASE space (nearest neighbor)
#   9. resample quality masks (qualityMaskNames) onto the ASE grid (linear -> fractions 0..1)
# Stages 4-6 come before motion correction because the motion decision needs the brain mask;
# registration only uses ase_base, which is made before motion correction.
# Existing outputs are skipped unless regenerated. Regenerating an upstream stage forces its
# downstream stages (and overwrites). Settings: script defaults < config "pipeline" section < flags.
# Stages 4-6, 8 and 9 are skipped when segNames is empty.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
startDir=$PWD                       # relative --failFile paths are taken from here

# ---------------- defaults (all can be set in the config "pipeline" section) ----------------
allSubjDir="/autofs/space/guasha_004/users/crbc/yen/ase"
singleSubjID=""
dataList="datalist_ase"
echo1Col=28
echoSpacing=2
nEchos=2
aseSubjDir=session_ase
rawDataDir=raw_data/dcm
dcmIndexFile=dcm.index.dat          # subject-relative (sits next to session_ase)
scannerCode=3
commentScript=Siemens_ase_XA30.sh
rawNii="ase_%SERIES%.nii"
pattern_dicomHdr="dcm_hdr_%SERIES%.json"
pattern_dteHdr="dcm_hdr_%SERIES%_dtes.txt"
aseProcName="ase_e%ECHO%_proc.nii.gz"
motionParamName="ase_e%ECHO%_mc.1D"
hdrFileName=ase_hdr.json
volregOpts="-Fourier -twopass -twodup"
motionMode="anchors"                # anchors | echo1 (see stage 7)
motionMatName="ase_e1_mc_mat.aff12.1D"   # per-frame echo-1 transforms (applied or not)
motionApplyInterp="wsinc5"          # 3dAllineate -final when applying the transforms
# ---- motionMode=anchors (thresholds in voxels: displacement components / voxel size; placeholders
#      until calibrated, see docs/motion-correction-plan.md) ----
motionAnchorMaxDTE=8                # anchor frames: sweep frames with dTE <= this (ms)
motionThreshLow=0.3                 # largest displacement from frame 0 below this: no correction
motionJumpRule=displacement         # jump between consecutive anchors: displacement (motionJumpThresh, voxels) |
                                    # parameters (An's lab: any translation > motionJumpTransMM or rotation > motionJumpRotRad)
motionJumpThresh=0.5                # displacement between consecutive anchors above this: in motion
motionJumpTransMM=2                 # parameters rule: largest change of dS, dL, dP (mm)
motionJumpRotRad=0.04               # parameters rule: largest change of roll, pitch, yaw (rad)
motionJumpAction=exclude            # in-motion frames (strictly between the two anchors): exclude | correct
motionThreshHigh=1.0                # displacement from frame 0 above this: high motion
motionHighAction=exclude            # high-motion frames: exclude | correct
motionRepDropFrac=0.5               # a repetition with more than this fraction excluded is dropped whole
motionAnchorMatName="ase_e1_mc_anchor_mat.aff12.1D"   # 3dvolreg matrices of the anchor frames
motionAnchorParName="ase_e1_mc_anchor.1D"             # 3dvolreg -dfile of the anchor frames
motionDecisionName="ase_motion_decision.json"         # decision, its inputs and results
frameUseName="ase_frame_use.1D"                       # one 0/1 per frame (1 = use), for aseFit
motionReportName="motion_report.png"                  # per-subject motion figure (empty = none)
motionCohortReportName="motion_cohort.png"            # cohort motion figure in allSubjDir after a multi-subject run (empty = none)
motionReportFullReg=false            # true: also register every frame (~2 min) to show it in the report
motionFullMatName="ase_e1_mc_full_mat.aff12.1D"       # every-frame registration (report only)
motionFullParName="ase_e1_mc_full.1D"
motionAfterMatName="ase_e1_mc_after_mat.aff12.1D"   # corrected anchor frames registered to the base again (report)
motionAfterParName="ase_e1_mc_after.1D"
motionAfterFullMatName="ase_e1_mc_after_full_mat.aff12.1D"   # motionReportFullReg: every corrected frame (report)
motionAfterFullParName="ase_e1_mc_after_full.1D"
motionQC=false                       # true: images for checking the correction in a viewer, in motionQCDir
motionQCDir=motion_qc
matlabBin=matlab                     # motionMode=anchors runs the decision and report in MATLAB
matdir=""                            # MATLAB code location (empty = this repository)
matlabCompiled=""                    # folder of a compiled build (BashFiles/aseCompile.sh): no MATLAB license used
matlabRuntime=""                     # MATLAB (or Runtime) root of the build's version, for matlabCompiled
baseName=ase_base.nii.gz
baseSpinEcho=middle                  # the spin echo that becomes baseName: of repetition 1, 2, ... or middle (the
                                     #     spin echo nearest the middle of the series; frame 45 of 98 with 2 repetitions)
baseFrame=""                         # any echo-1 frame (0-based) instead; when set, it takes precedence
baseAlName=ase_base_al.nii.gz
# ---- anatomy (stage 4) ----
anatSource=fsrecon                  # fsrecon | afni (legacy: BOLD-aligned volumes from transferSrcDir)
# fsrecon: FreeSurfer subject folder, subject-relative or absolute; %SUBJ% is replaced by the subject ID
fsSubjDir=fsrecon
# fsrecon: <file in fsSubjDir/mri>=<name in aseSubjDir>, comma-separated. T1.mgz and aseg.mgz make the
# registration target, aparc+aseg.mgz the xvent mask; the others are only segmentations.
fsVolumes="T1.mgz=anat_fs_T1.nii.gz,aseg.mgz=anat_fs_aseg.nii.gz,aparc+aseg.mgz=anat_fs_aparc_aseg.nii.gz,wmparc.mgz=anat_fs_wmparc.nii.gz,brainstemSsLabels.v13.FSvoxelSpace.mgz=anat_fs_bstem.nii.gz,brainmask.mgz=anat_fs_brainmask.nii.gz"
xventName=anat_fs_xvent_mask.nii.gz          # fsrecon: aparc+aseg > 0 minus xventExcludeLabels
# every non-tissue label of FreeSurferColorLUT: CSF and ventricles, choroid plexus, vessels, exterior/undetermined,
# head and other non-brain structures (groups in docs/settings.md). recon-all's aparc+aseg uses only 4,5,14,15,24,30,
# 31,43,44,62,63,72 of them; the rest covers other segmenters. Lesions and hypointensities count as tissue.
xventExcludeLabels="1,4,5,6,14,15,24,29,30,31,40,43,44,45,61,62,63,72,98,118,119,120,121,122,123,124,125,127,129,130,131,132,133,134,135,140,142,143,144,145,146,147,148,149,151,152,153,154,165,167,168,193,197,213,215,221,224,257,258,259,260,261,262,263,264,265,266,701,883,901,902,903,904,906,907,908,909,911,914,915,916,917,920,931,970,974,975"
# "auto" = the names for anatSource (fsrecon: anat_fs_brain, anat_fs_aparc_aseg, anat_fs_wmparc,
# anat_fs_bstem, anat_fs_xvent_mask; afni: the "_al" names). An empty segNames means no ROI stats.
regBaseName=auto
segNames=auto
qualityMaskNames=auto                        # tissue fractions resampled to the ASE grid; empty = none
registerDof=12                      # ase_base -> anatomy: 12 (affine, default), 9 (+ scale), 6 (rigid)
allineateOpts="-twopass -cost lpa+ -autoweight -fineblur 1 -cmass"   # no -warp here: use registerDof
tformName=ase_base_al_mat.aff12.1D
tformApplyName=ase_base_al_inv_mat.aff12.1D
# afni (legacy) only:
transferSrcDir=session_afni_nortc
transferNames="anat_fs_brain_al.nii.gz,anat_fs_brain_al_mask.nii.gz,anat_fs_xvent_mask_al.nii.gz,anat_fs_bstem_al.nii.gz"
segSuffix="_ase"
# Optional SynthSeg tissue fraction (off by default). To use it instead of xvent, set
#   tissuePosteriorName=anat_fs_al_posteriors.nii.gz  and  qualityMaskNames=anat_fs_tissueFrac_al.nii.gz
# (and qualityMaskNames for aseFit.sh). Note SynthSeg's cortex extends into FreeSurfer's sulcal CSF.
tissuePosteriorName=""                             # SynthSeg posteriors (NIfTI) in transferSrcDir; empty = off (afni only)
tissueFracName="anat_fs_tissueFrac_al.nii.gz"      # built from the posteriors (anatomical grid)
posteriorNonTissueVols="0,3,4,11,12,16,21,22"      # 0-based sub-bricks: background, L lat/inf-lat vent,
                                                   #   3rd, 4th vent, CSF (label 24), R lat/inf-lat vent
posteriorNVols=33                                  # expected sub-bricks (SynthSeg standard label set)
# ---- brain mask on the ASE grid (stage 6) ----
brainMaskName=ase_brain_mask.nii.gz          # empty = not made
brainMaskSource=auto                         # auto: the brainmask.mgz entry of fsVolumes (fsrecon) or anat_fs_brain_al_mask.nii.gz (afni)
brainMaskThresh=0.5                          # brain fraction of an ASE voxel needed to count as brain

pipelineKeys="allSubjDir dataList echo1Col echoSpacing nEchos aseSubjDir rawDataDir dcmIndexFile scannerCode commentScript rawNii pattern_dicomHdr pattern_dteHdr aseProcName motionParamName hdrFileName volregOpts motionMode motionMatName motionApplyInterp baseName baseFrame baseSpinEcho baseAlName anatSource fsSubjDir fsVolumes xventName xventExcludeLabels registerDof regBaseName allineateOpts tformName tformApplyName transferSrcDir transferNames segNames segSuffix qualityMaskNames tissuePosteriorName tissueFracName posteriorNonTissueVols posteriorNVols brainMaskName brainMaskSource brainMaskThresh motionAnchorMaxDTE motionThreshLow motionJumpRule motionJumpThresh motionJumpTransMM motionJumpRotRad motionJumpAction motionThreshHigh motionHighAction motionRepDropFrac motionAnchorMatName motionAnchorParName motionDecisionName frameUseName motionReportName motionCohortReportName motionReportFullReg motionFullMatName motionFullParName motionAfterMatName motionAfterParName motionAfterFullMatName motionAfterFullParName motionQC motionQCDir matlabBin matdir matlabCompiled matlabRuntime"

# regeneration / logging / retry
regenNifti=0; regenComments=0; regenHdr=0; regenMotion=0
regenTransfer=0; regenRegister=0; regenTransform=0
omitFailLog=0; retryMostRecent=0; retryFromFile=""
failFileArg=""; cohortOnly=0
logPrefix="prepASE_failures"
configFile=""

seriesTok='%SERIES%'
echoTok='%ECHO%'
nl=$'\n'
runTimestamp=$(date +%Y%m%d_%H%M%S)

usage() {
cat <<EOF
Usage: $0 [options]

  --config <file>        JSON config; its "pipeline" section sets defaults
                         (default: ase_config.json next to this script, if present)
  --set key=value        Override any pipeline key (repeatable), e.g. --set segSuffix=_ase
                         Keys: $pipelineKeys
  --allSubjDir <path>    Top-level directory containing subject folders
  --singleSubjID <id>    Process one subject only (default: all in dataList)
  --dataList <file>      Subject list in allSubjDir
  --aseSubjDir <dir>     Subject-relative ase directory
  --nEchos <n>           Number of echos

Regeneration (overwrites; downstream stages are forced too):
  --regenNifti           dicom -> nifti + sidecar (forces header and motion correction)
  --regenComments        dTE / image-comment header (forces combined header)
  --regenHdr             combined json header only
  --regenMotion          motion correction (motionMode=anchors: anchor registration and decision)
  --regenAnat           redo stage 4: FreeSurfer conversion (fsrecon) or transfer (afni); forces
                         registration and segmentation transforms. --regenTransfer is the old name.
  --regenRegister        re-register ase_base to anatomical (forces segmentation transforms)
  --regenTransform       segmentation transforms, quality-mask and brain-mask resampling only

Logging / retry:
  --omitFailLog | --retryMostRecent | --retryFromFile <file> | --help
  --failFile <file>      write the run log (completed subjects, failures) here instead of
                         <allSubjDir>/prepASE_failures_<timestamp>.txt (aseSubmit.sh: one per subject)
  --cohortOnly           process no subject: only the cohort motion figure (aseSubmit.sh's final job)

On a SLURM node, AFNI uses the job's cores (OMP_NUM_THREADS = SLURM_CPUS_PER_TASK unless set), and
MATLAB runs single-threaded when the job has one core. Cluster runs: BashFiles/aseSubmit.sh.
EOF
}

need_arg() {
	if [[ $# -lt 2 ]]; then echo "Error: $1 requires an argument" >&2; exit 1; fi
}

# keys that no longer do anything (2026-11-20: Dimon removed, dcm2niix converts every series)
removedKeys="dcm2niixMinFiles dimonOpts"

set_key() {
	local kv=$1 k v
	if [[ $kv != *=* ]]; then echo "Error: --set expects key=value (got: $kv)" >&2; exit 1; fi
	k=${kv%%=*}; v=${kv#*=}
	case " $removedKeys " in
		*" $k "*) echo "Warning: pipeline key $k was removed (dcm2niix now converts every series); ignored" >&2; return 0 ;;
	esac
	case " $pipelineKeys " in
		*" $k "*) ;;
		*) echo "Error: unknown pipeline key: $k" >&2; exit 1 ;;
	esac
	printf -v "$k" '%s' "$v"
}

# cfg_get <pipeline-section-text> <key>: value, or return 1 if missing/null
cfg_get() {
	local line val
	line=$(printf '%s\n' "$1" | grep "^[[:space:]]*\"$2\"[[:space:]]*:" | head -n 1)
	[[ -n $line ]] || return 1
	val=${line#*:}
	val=$(printf '%s' "$val" | sed 's/^[[:space:]]*//; s/[[:space:]]*,[[:space:]]*$//; s/[[:space:]]*$//')
	[[ $val == null ]] && return 1
	if [[ $val == \"*\" ]]; then val=${val#\"}; val=${val%\"}; fi
	printf '%s' "$val"
}

# ---- locate and load config (before flags, so flags win) ----
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
	if [[ ${args[i]} == --config ]]; then
		if ((i + 1 >= ${#args[@]})); then echo "Error: --config requires an argument" >&2; exit 1; fi
		configFile=${args[i+1]}
	fi
done
if [[ -z $configFile && -e $scriptDir/ase_config.json ]]; then
	configFile="$scriptDir/ase_config.json"
fi
if [[ -n $configFile ]]; then
	if [[ ! -e $configFile ]]; then echo "Error: config file not found: $configFile" >&2; exit 1; fi
	pipeSec=$(tr -d '\r' < "$configFile" | awk '/"pipeline"[[:space:]]*:/ {f=1; next} f && /^[[:space:]]*}/ {exit} f')
	if [[ -z $pipeSec ]]; then
		echo "Warning: no \"pipeline\" section found in $configFile (script defaults used)"
	fi
	for key in $pipelineKeys; do
		if val=$(cfg_get "$pipeSec" "$key"); then printf -v "$key" '%s' "$val"; fi
	done
	for key in $removedKeys; do
		if cfg_get "$pipeSec" "$key" > /dev/null; then
			echo "Warning: config key $key was removed (dcm2niix now converts every series); ignored" >&2
		fi
	done
	echo "Using config: $configFile"
fi

# ---- parse flags ----
while [[ $# -gt 0 ]]; do
	case "$1" in
		--config)          need_arg "$@"; shift 2 ;;
		--set)             need_arg "$@"; set_key "$2"; shift 2 ;;
		--allSubjDir)      need_arg "$@"; allSubjDir=$2;     shift 2 ;;
		--singleSubjID)    need_arg "$@"; singleSubjID=$2;   shift 2 ;;
		--dataList)        need_arg "$@"; dataList=$2;       shift 2 ;;
		--aseSubjDir)      need_arg "$@"; aseSubjDir=$2;     shift 2 ;;
		--nEchos)          need_arg "$@"; nEchos=$2;         shift 2 ;;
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
for k in nEchos echo1Col echoSpacing scannerCode; do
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

# anatomy source and the names that depend on it
case $anatSource in
	fsrecon)
		[[ $regBaseName == auto ]] && regBaseName=anat_fs_brain.nii.gz
		[[ $segNames == auto ]] && segNames="anat_fs_aparc_aseg.nii.gz,anat_fs_wmparc.nii.gz,anat_fs_bstem.nii.gz"
		[[ $qualityMaskNames == auto ]] && qualityMaskNames=$xventName
		if [[ -n $tissuePosteriorName ]]; then
			echo "Error: tissuePosteriorName (SynthSeg tissue fraction) is only available with anatSource=afni" >&2; exit 1
		fi
		if [[ ! $xventExcludeLabels =~ ^[0-9]+(,[0-9]+)*$ ]]; then
			echo "Error: xventExcludeLabels must be comma-separated label numbers (got: $xventExcludeLabels)" >&2; exit 1
		fi ;;
	afni)
		[[ $regBaseName == auto ]] && regBaseName=anat_fs_brain_al.nii.gz
		[[ $segNames == auto ]] && segNames="anat_fs_aparc_aseg_al.nii.gz,anat_fs_wmparc_al.nii.gz"
		[[ $qualityMaskNames == auto ]] && qualityMaskNames=anat_fs_xvent_mask_al.nii.gz
		[[ $brainMaskSource == auto ]] && brainMaskSource=anat_fs_brain_al_mask.nii.gz ;;
	*) echo "Error: anatSource must be fsrecon or afni (got: $anatSource)" >&2; exit 1 ;;
esac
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
for k in motionReportFullReg motionQC; do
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
regSettings="anatSource=$anatSource regBaseName=$regBaseName registerDof=$registerDof allineateOpts=$allineateOpts"
regStampName="${tformName%.aff12.1D}_settings.txt"
baseStampName="$(basename "$baseName" .nii.gz)_settings.txt"   # the frame ase_base was made from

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
# provenance records of derived files (BashFiles/aseProvenance.py; docs/outputs.md): prov <command> ...;
# prov_reason <file>: why it is not current (empty when current)
prov() { python3 "$scriptDir/aseProvenance.py" "$@"; }
prov_reason() { python3 "$scriptDir/aseProvenance.py" check --quiet "$1" 2>&1 | head -n 1; }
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
	codeVersion=$(sed -n 's/^commit //p' "$scriptDir/../COMMIT" 2>/dev/null | head -n 1)   # aseSubmit.sh snapshot
	[[ -n $codeVersion ]] || codeVersion=unknown
fi

matlab_label() { if [[ -n $matlabCompiled ]]; then printf 'compiled build %s' "$matlabCompiled"; else printf '%s' "$matlabBin"; fi; }
# run_matlab <entry> <args.json> <log>: one MATLAB step (CoreMatFiles/aseMatlab.m), output to the log;
# the compiled build when matlabCompiled is set (its cache in a temporary folder under TMPDIR, which a
# SLURM job sets to /scratch/<job>; removed after the call, so none is left in /tmp outside a job), else MATLAB
run_matlab() {
	if [[ -n $matlabCompiled ]]; then
		local mcr rc
		mcr=$(mktemp -d "${TMPDIR:-/tmp}/mcr_cache.XXXXXX") || return 1
		env -u FREESURFER_HOME -u FSFAST_HOME MCR_CACHE_ROOT="$mcr" \
			"$matlabCompiled/run_aseMatlab.sh" "$matlabRuntime" "$1" "$2" > "$3" 2>&1
		rc=$?
		rm -rf "$mcr"
		return $rc
	else
		"$matlabBin" $matlabOpts -batch "addpath(genpath('$(mq "$matdir/CoreMatFiles")'), genpath('$(mq "$matdir/Aux_Mat_Functions")')); aseMatlab('$1', '$(mq "$2")')" > "$3" 2>&1
	fi
}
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

# find the comment script
commentScriptPath=""
if [[ $commentScript == /* ]]; then
	commentScriptPath=$commentScript
elif [[ -e $scriptDir/$commentScript ]]; then
	commentScriptPath=$scriptDir/$commentScript
elif command -v "$commentScript" > /dev/null 2>&1; then
	commentScriptPath=$(command -v "$commentScript")
fi

# segmentation / transfer lists
segArr=(); transferArr=(); qmArr=()
[[ -n $segNames ]] && IFS=',' read -ra segArr <<< "$segNames"
[[ -n $transferNames ]] && IFS=',' read -ra transferArr <<< "$transferNames"
[[ -n $qualityMaskNames ]] && IFS=',' read -ra qmArr <<< "$qualityMaskNames"
nSeg=${#segArr[@]}
nQm=${#qmArr[@]}
# stage-5 items: xferList = names in aseSubjDir; xferSrcList = their source (afni: +orig dataset
# name; fsrecon: file in <fsSubjDir>/mri)
xferList=(); xferSrcList=()
fsT1="" fsAseg="" fsAparc="" fsBrainmask=""
if ((nSeg > 0)) && [[ $anatSource == afni ]]; then
	for name in "${transferArr[@]}" "${segArr[@]}" "${qmArr[@]}"; do
		[[ -n $tissuePosteriorName && $name == "$tissueFracName" ]] && continue   # built, not transferred
		dup=0
		for e in "${xferList[@]}"; do [[ $e == "$name" ]] && dup=1; done
		((dup)) || { xferList+=("$name"); xferSrcList+=("$(strip_nii "$name")+orig"); }
	done
elif ((nSeg > 0)); then
	IFS=',' read -ra fsItems <<< "$fsVolumes"
	for item in "${fsItems[@]}"; do
		if [[ $item != *=* || -z ${item%%=*} || -z ${item#*=} ]]; then
			echo "Error: fsVolumes entries must be <file>=<name> (got: $item)" >&2; exit 1
		fi
		xferSrcList+=("${item%%=*}"); xferList+=("${item#*=}")
		case ${item%%=*} in
			T1.mgz)         fsT1=${item#*=} ;;
			aseg.mgz)       fsAseg=${item#*=} ;;
			brainmask.mgz)  fsBrainmask=${item#*=} ;;
			aparc+aseg.mgz) fsAparc=${item#*=} ;;
		esac
	done
	if [[ -z $fsT1 || -z $fsAseg ]]; then
		echo "Error: fsVolumes must include T1.mgz and aseg.mgz (they make the registration target)" >&2; exit 1
	fi
fi
nXfer=${#xferList[@]}
if [[ $anatSource == fsrecon && $brainMaskSource == auto ]]; then
	if [[ -n $fsBrainmask ]]; then
		brainMaskSource=$fsBrainmask
	elif [[ -n $brainMaskName ]]; then
		echo "Error: brainMaskSource=auto needs a brainmask.mgz entry in fsVolumes (or set brainMaskSource)" >&2; exit 1
	fi
fi
# what stage 6 was made with; recorded next to the mask so a change rebuilds it
brainMaskStampName="${brainMaskName%.gz}"; brainMaskStampName="${brainMaskStampName%.nii}_settings.txt"
brainMaskSettings="source=$brainMaskSource thresh=$brainMaskThresh fillHoles=1"
# fsrecon: the xvent mask is built when a later stage uses it
needXvent=0
if [[ $anatSource == fsrecon ]] && ((nSeg > 0)); then
	for e in "${qmArr[@]}" "${segArr[@]}"; do [[ $e == "$xventName" ]] && needXvent=1; done
	if ((needXvent == 1)) && [[ -z $fsAparc ]]; then
		echo "Error: $xventName is used but fsVolumes has no aparc+aseg.mgz entry" >&2; exit 1
	fi
fi

xfer_index() { local j; for ((j = 0; j < nXfer; j++)); do [[ ${xferList[j]} == "$1" ]] && { printf '%d' "$j"; return 0; }; done; return 1; }

# xfer_required <name>: a later stage reads it (registration target, segmentation, quality mask).
# Other transferNames entries are optional: a missing source is a warning, not a failure.
# fsrecon: the target's inputs (T1, aseg) and, when the xvent mask is used, aparc+aseg are required;
# a missing segmentation is left out with a warning (as aseFit.sh does).
xfer_required() {
	local e
	if [[ $anatSource == fsrecon ]]; then
		[[ $1 == "$fsT1" || $1 == "$fsAseg" ]] && return 0
		((needXvent == 1)) && [[ $1 == "$fsAparc" ]] && return 0
		[[ -n $brainMaskName && $1 == "$brainMaskSource" ]] && return 0
		for e in "${qmArr[@]}"; do [[ $e == "$1" ]] && return 0; done
		return 1
	fi
	[[ $1 == "$regBaseName" ]] && return 0
	for e in "${segArr[@]}" "${qmArr[@]}"; do [[ $e == "$1" ]] && return 0; done
	return 1
}

# avail <name>: file exists in subjBase or is scheduled to be transferred
avail() {
	local j
	[[ -e $subjBase/$1 ]] && return 0
	[[ $anatSource == fsrecon && $1 == "$regBaseName" && $brainDo == 1 ]] && return 0
	[[ $anatSource == fsrecon && $1 == "$xventName" && $xventDo == 1 ]] && return 0
	[[ -n $tissuePosteriorName && $1 == "$tissueFracName" && $tfDo == 1 ]] && return 0
	for ((j = 0; j < nXfer; j++)); do
		[[ ${xferList[j]} == "$1" && ${xferDo[j]} == 1 ]] && return 0
	done
	return 1
}

# tools
needTools="dcm2niix dcm2niix_afni 3dinfo 3drefit 3dvolreg 3dcalc"
[[ $motionMode == echo1 ]] && ((nEchos > 1)) && needTools+=" 3dAllineate"
[[ $motionMode == anchors ]] && needTools+=" 3dAllineate 3dAutomask 3dTcat"
[[ $motionMode == anchors && $motionQC == true ]] && needTools+=" 3dTstat"
((nSeg > 0)) && needTools+=" 3dAllineate cat_matvec python3"
((nSeg > 0)) && [[ -n $brainMaskName ]] && needTools+=" 3dmask_tool"
((nSeg > 0)) && [[ $anatSource == afni ]] && needTools+=" 3dAFNItoNIFTI"
((nSeg > 0)) && [[ $anatSource == fsrecon ]] && needTools+=" 3dUnifize"   # mri_convert: checked when a volume needs converting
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
	if [[ ! -e $matdir/CoreMatFiles/aseMotionDecide.m ]]; then
		echo "Error: matdir has no CoreMatFiles/aseMotionDecide.m: $matdir" >&2; exit 1
	fi
	if [[ -n $matlabCompiled ]]; then
		[[ -x $matlabCompiled/run_aseMatlab.sh ]] || { echo "Error: matlabCompiled has no run_aseMatlab.sh: $matlabCompiled" >&2; exit 1; }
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
echo "Anatomy: anatSource=$anatSource, registration $registerDof parameters ($regWarp)"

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
	doRegister=0; doInverse=0; doHdr=0; tfDo=0; brainDo=0; xventDo=0; bmDo=0; baseDo=0

	if [[ ! -d $subjDir ]]; then
		missingReasons+="  - subject directory not found: $subjDir${nl}"
		return 1
	fi

	local datarow
	datarow=$(awk -v s="$subjID" '$1==s {print; exit}' "$allSubjDir/$dataList")
	datatmp=( $datarow )
	e1Num=${datatmp[echo1Col-1]//ase_/}
	if [[ ! $e1Num =~ ^[0-9]+$ ]]; then
		missingReasons+="  - could not read echo-1 series number from column $echo1Col of $dataList (got '${datatmp[echo1Col-1]}')${nl}"
		return 1
	fi
	local width=${#e1Num}

	for ((ei = 0; ei < nEchos; ei++)); do
		series=$(printf "%0${width}d" $((10#$e1Num + ei * echoSpacing)))
		echoNums+=("$series")
		nii=$(subst_series "$rawNii" "$series")
		side=$(subst_series "$pattern_dicomHdr" "$series")
		dte=$(subst_series "$pattern_dteHdr" "$series")
		proc=$(subst_echo "$aseProcName" "$((ei + 1))")
		mc=$(subst_echo "$motionParamName" "$((ei + 1))")

		doNiiE[ei]=0; doSideE[ei]=0; doCommE[ei]=0; doMotionE[ei]=0
		if ((regenNifti == 1)) || [[ ! -e $subjBase/$nii ]];  then doNiiE[ei]=1;  anyNii=1;  fi
		if ((regenNifti == 1)) || [[ ! -e $subjBase/$side ]]; then doSideE[ei]=1; anySide=1; fi
		if ((regenComments == 1)) || [[ ! -e $subjBase/$dte ]]; then doCommE[ei]=1; anyComm=1; fi
		if ((regenMotion == 1 || doNiiE[ei] == 1)) || [[ ! -e $subjBase/$proc || ! -e $subjBase/$mc ]]; then
			doMotionE[ei]=1; anyMotion=1
		fi

		if ((doNiiE[ei] == 1 || doSideE[ei] == 1 || doCommE[ei] == 1)); then
			if [[ ! -d $rawBase/$series ]]; then
				ok=0; missingReasons+="  - raw dicom directory not found: $rawBase/$series${nl}"
			elif ((doNiiE[ei] == 1)); then
				nraw=$(ls -1 "$rawBase/$series"/MR.* 2>/dev/null | wc -l | tr -d ' ')
				if ((nraw == 0)); then
					ok=0; missingReasons+="  - no MR.* dicom files in $rawBase/$series${nl}"
				fi
			fi
		fi
	done

	# echo1 mode over outputs made by motionMode=anchors: redo, so no stale frame exclusion remains
	if [[ $motionMode == echo1 && -e $subjBase/$motionDecisionName ]]; then anyMotion=1; fi
	if [[ $motionMode == echo1 ]] && ((anyMotion == 1)); then
		# echoes > 1 reuse echo 1's transforms, so all echoes are redone together. Existing outputs
		# (e.g. from motionMode=perEcho) are left alone unless regenerated with --regenMotion.
		for ((ei = 0; ei < nEchos; ei++)); do doMotionE[ei]=1; done
	fi

	if ((anyComm == 1)); then
		if [[ -z $commentScriptPath || ! -x $commentScriptPath ]]; then
			ok=0; missingReasons+="  - comment script not found or not executable: $commentScript${nl}"
		fi
	fi

	if ((regenHdr == 1 || anyNii == 1 || anySide == 1 || anyComm == 1)) || [[ ! -e $subjBase/$hdrFileName ]]; then
		doHdr=1
	fi
	plan_base

	# ---- anatomical transfer, registration, segmentation transforms ----
	if ((nSeg > 0)); then
		local fsMissing=0
		if [[ $anatSource == fsrecon && ! -d $fsBase/mri ]]; then fsMissing=1; fi
		for ((j = 0; j < nXfer; j++)); do
			name=${xferList[j]}; xferDo[j]=0
			if ((regenTransfer == 1)) || [[ ! -e $subjBase/$name ]]; then
				xferDo[j]=1
				srcErr=""
				if [[ $anatSource == fsrecon ]]; then
					if ((fsMissing == 1)); then
						srcErr="FreeSurfer subject folder not found: $fsBase/mri (fsSubjDir=$fsSubjDir)"
						[[ $missingReasons == *"$srcErr"* ]] && srcErr="(same)"
					elif [[ ! -e $fsBase/mri/${xferSrcList[j]} ]]; then
						srcErr="FreeSurfer volume for $name not found: $fsBase/mri/${xferSrcList[j]}"
					fi
				elif [[ ! -e $transferSrc/${xferSrcList[j]}.HEAD ]]; then
					srcErr="source dataset for $name not found: $transferSrc/${xferSrcList[j]}.HEAD"
				elif ! compgen -G "$transferSrc/${xferSrcList[j]}.BRIK*" > /dev/null; then
					srcErr="source dataset for $name has .HEAD but no .BRIK: $transferSrc/${xferSrcList[j]}"
				fi
				if [[ -n $srcErr ]]; then
					if xfer_required "$name"; then
						ok=0; [[ $srcErr == "(same)" ]] || missingReasons+="  - $srcErr${nl}"
					elif [[ $srcErr == "(same)" || $fsMissing == 1 ]]; then
						xferDo[j]=0
					else
						# nothing later needs it (or it is a segmentation, left out of the ROIs): skip it;
						# rerun once the source exists
						xferDo[j]=0
						warnMsg+="  - warning: optional anatomy skipped, $srcErr${nl}"
					fi
				fi
			fi
		done

		# fsrecon: registration target and xvent mask, built on FreeSurfer's grid from the converted volumes
		if [[ $anatSource == fsrecon ]]; then
			if ((regenTransfer == 1 || xferDo[$(xfer_index "$fsT1")] == 1 || xferDo[$(xfer_index "$fsAseg")] == 1)) || \
					[[ ! -e $subjBase/$regBaseName ]]; then
				brainDo=1
			fi
			if ((needXvent == 1)); then
				if ((regenTransfer == 1 || xferDo[$(xfer_index "$fsAparc")] == 1)) || [[ ! -e $subjBase/$xventName ]]; then
					xventDo=1
				elif [[ $(prov_setting "$subjBase/$xventName" excludeLabels) != "$xventExcludeLabels" ]]; then
					# made with other labels, or before the labels were recorded: rebuild (and resample)
					xventDo=1; warnMsg+="  - note: rebuilding $xventName: made without xventExcludeLabels=$xventExcludeLabels${nl}"
				fi
			fi
		fi

		if ((regenRegister == 1 || brainDo == 1 || baseDo == 1)) || [[ ! -e $subjBase/$tformName ]]; then doRegister=1; fi
		# a matrix made with other settings (e.g. the old BOLD-aligned anatomy) is not reused
		if ((doRegister == 0)); then
			if [[ ! -e $subjBase/$regStampName ]]; then
				if [[ $anatSource == fsrecon ]]; then
					doRegister=1
					warnMsg+="  - note: existing $tformName has no record of its settings; re-registering to the FreeSurfer anatomy${nl}"
				fi
			elif [[ $(cat "$subjBase/$regStampName") != "$regSettings" ]]; then
				doRegister=1
				warnMsg+="  - note: registration settings changed since $tformName was made; re-registering${nl}"
			fi
		fi
		if [[ $tformApplyName != "$tformName" ]]; then
			if ((doRegister == 1)) || [[ ! -e $subjBase/$tformApplyName ]]; then doInverse=1; fi
		fi
		if ((doRegister == 1)) && ! avail "$regBaseName"; then
			ok=0; missingReasons+="  - registration target $regBaseName not found in $subjBase (and not listed in transferNames)${nl}"
		fi

		for ((k = 0; k < nSeg; k++)); do
			name=${segArr[k]}; base=$(strip_nii "$name")
			segDo[k]=0
			if ! avail "$name"; then
				# fsrecon: left out of the ROI table (aseFit.sh warns too); afni: caught as a missing transfer
				[[ $anatSource == fsrecon ]] && warnMsg+="  - warning: segmentation $name not available; left out${nl}"
				continue
			fi
			srcNew=0
			if [[ $anatSource == fsrecon && $name == "$xventName" ]]; then srcNew=$xventDo
			elif idx=$(xfer_index "$name"); then srcNew=${xferDo[idx]}; fi
			if ((regenTransform == 1 || doRegister == 1 || srcNew == 1)) || [[ ! -e $subjBase/${base}${segSuffix}.nii.gz ]]; then
				segDo[k]=1
			elif why=$(prov_reason "$subjBase/${base}${segSuffix}.nii.gz") && [[ -n $why ]]; then
				segDo[k]=1; warnMsg+="  - note: redoing ${base}${segSuffix}.nii.gz: ${why##*: }${nl}"
			fi
		done

		# tissue fraction from the SynthSeg posteriors (rebuilt with the transfers)
		if [[ -n $tissuePosteriorName ]]; then
			if ((regenTransfer == 1)) || [[ ! -e $subjBase/$tissueFracName ]]; then
				tfDo=1
				if [[ ! -e $transferSrc/$tissuePosteriorName ]]; then
					ok=0; missingReasons+="  - tissue posteriors not found: $transferSrc/$tissuePosteriorName${nl}"
				fi
			fi
		fi

		# quality masks: same matrix, but onto the ASE grid (master = baseName)
		for ((k = 0; k < nQm; k++)); do
			name=${qmArr[k]}; base=$(strip_nii "$name")
			srcNew=0
			if [[ -n $tissuePosteriorName && $name == "$tissueFracName" ]]; then
				srcNew=$tfDo
			elif [[ $anatSource == fsrecon && $name == "$xventName" ]]; then
				srcNew=$xventDo
			elif idx=$(xfer_index "$name"); then
				srcNew=${xferDo[idx]}
			fi
			if ! avail "$name"; then
				ok=0; missingReasons+="  - quality mask $name not available (not in fsVolumes / transferNames, not built)${nl}"
				continue
			fi
			qmDo[k]=0
			if ((regenTransform == 1 || doRegister == 1)) || [[ ! -e $subjBase/${base}${segSuffix}.nii.gz ]] || ((srcNew == 1)); then
				qmDo[k]=1
			elif why=$(prov_reason "$subjBase/${base}${segSuffix}.nii.gz") && [[ -n $why ]]; then
				qmDo[k]=1; warnMsg+="  - note: redoing ${base}${segSuffix}.nii.gz: ${why##*: }${nl}"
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
	elif [[ $motionQC == true && ! -d $subjBase/$motionQCDir ]]; then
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

stage_nifti() {
	local ei series nii side niiBase sideBase zopt tmpOut
	for ((ei = 0; ei < nEchos; ei++)); do
		series=${echoNums[ei]}
		nii=$(subst_series "$rawNii" "$series")
		side=$(subst_series "$pattern_dicomHdr" "$series")

		if ((doNiiE[ei] == 1)); then
			echo "[$subjID] Converting series $series -> $nii"
			niiBase=$(strip_nii "$nii")
			rm -f "$subjBase/$nii" "$rawBase/$nii"
			# dcm2niix for every series: it handles classic, mosaic and enhanced (multi-frame)
			# DICOMs and is needed anyway for the json sidecar. (The old cluster script used Dimon
			# for small series; on XA30 data both give identical pixels and only the header origin
			# differs: docs/figures/preproc_registration/reg1_conversion.png.)
			zopt=""; [[ $nii == *.gz ]] && zopt="-z y"
			# dcm2niix may append suffixes (e.g. _e2 for multi-echo); write to a temp dir and rename
			tmpOut=$(mktemp -d "$subjBase/.dcm2niix.XXXXXX")
			if ! dcm2niix_afni -b n $zopt -f "$niiBase" -o "$tmpOut" "$rawBase/$series"; then
				rm -rf "$tmpOut"
				procErr+="  - dcm2niix_afni failed for $rawBase/$series${nl}"; return 1
			fi
			if ! take_single_output "$tmpOut" "*.nii*" "$subjBase/$nii"; then
				procErr+="  - dcm2niix_afni for $rawBase/$series: $takeErr${nl}"; return 1
			fi
			if [[ ! -e $subjBase/$nii ]]; then
				procErr+="  - expected nifti not found after conversion: $subjBase/$nii${nl}"; return 1
			fi
		fi

		if ((doSideE[ei] == 1)); then
			echo "[$subjID] Writing dcm2niix sidecar for series $series -> $side"
			sideBase=${side%.json}
			rm -f "$subjBase/$side"
			tmpOut=$(mktemp -d "$subjBase/.dcm2niix.XXXXXX")
			if ! dcm2niix -b o -f "$sideBase" -o "$tmpOut" "$rawBase/$series" > /dev/null; then
				rm -rf "$tmpOut"
				procErr+="  - dcm2niix (sidecar) failed for $rawBase/$series${nl}"; return 1
			fi
			if ! take_single_output "$tmpOut" "*.json" "$subjBase/$side"; then
				procErr+="  - dcm2niix (sidecar) for $rawBase/$series: $takeErr${nl}"; return 1
			fi
			if [[ ! -e $subjBase/$side ]]; then
				procErr+="  - sidecar not found after dcm2niix: $subjBase/$side (check pattern_dicomHdr)${nl}"; return 1
			fi
		fi

		# de-oblique (idempotent; same test as the old script)
		if 3dinfo "$nii" 2> /dev/null | grep -q 'Data Axes Tilt:.*Oblique'; then
			echo "[$subjID] De-obliquing $nii"
			if ! 3drefit -deoblique "$nii"; then
				procErr+="  - 3drefit -deoblique failed for $nii${nl}"; return 1
			fi
		fi
	done
	return 0
}

stage_comments() {
	local ei series dte
	for ((ei = 0; ei < nEchos; ei++)); do
		((doCommE[ei] == 1)) || continue
		series=${echoNums[ei]}
		dte=$(subst_series "$pattern_dteHdr" "$series")
		echo "[$subjID] Reading image comments for series $series -> $dte"
		# the script's own messages go to the log: its errors on failure, its notes as warnings
		cmtLog=$(mktemp)
		if ! "$commentScriptPath" "$rawBase/$series" "$indexFile" "$series" "$scannerCode" "$subjBase/$dte" > "$cmtLog" 2>&1; then
			cat "$cmtLog"
			rm -f "$subjBase/$dte"
			procErr+="  - comment script failed for series $series:${nl}$(sed 's/^/      /' "$cmtLog")${nl}"
			rm -f "$cmtLog"; return 1
		fi
		cat "$cmtLog"
		while IFS= read -r line; do
			warnMsg+="  - note: ${line#Note: }${nl}"
		done < <(grep '^Note:' "$cmtLog")
		rm -f "$cmtLog"
	done
	return 0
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
	rm -rf "$d"; mkdir -p "$d" || return 1
	for v in "raw:$raw" "mc:$proc"; do
		tag=${v%%:*}; f=${v#*:}
		3dTcat -prefix "$d/anchors_$tag.nii.gz" "${f}[$mfAnchors]" > /dev/null 2>&1 || return 1
		3dTstat -stdev -prefix "$d/anchors_std_$tag.nii.gz" "$d/anchors_$tag.nii.gz" > /dev/null 2>&1 || return 1
		((mfReps >= 2)) || continue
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
	done
	return 0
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

	# ---- B: decide (MATLAB: CoreMatFiles/aseMotionDecide.m, then the report) ----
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
		rm -rf "$motionQCDir"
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
		 "fullMatName": $(json_s "$motionFullMatName"), "fullParName": $(json_s "$motionFullParName"),
		 "afterMatName": $(json_s "$motionAfterMatName"), "afterParName": $(json_s "$motionAfterParName"),
		 "afterFullMatName": $(json_s "$motionAfterFullMatName"), "afterFullParName": $(json_s "$motionAfterFullParName")}
		JSON
		if ! run_matlab motionReport "$T/report.json" "$T/report.log"; then
			procErr+="  - motion report in MATLAB failed ($(matlab_label); log below)${nl}$(grep -v '^ *$' "$T/report.log" | tail -n 15 | sed 's/^/      /')${nl}"
			rm -rf "$tmp"; return 1
		fi
	fi
	if [[ $motionQC == true && ! -d $motionQCDir ]]; then
		echo "[$subjID] Motion QC images -> $motionQCDir"
		motion_qc || { rm -rf "$motionQCDir" "$tmp"; procErr+="  - could not make the motion QC images in $motionQCDir${nl}"; return 1; }
	fi

	echo "[$subjID] Motion decision: $decision (max displacement $(rv metric) voxels at frame $(rv worstFrame); $(rv nExcluded) of $mfN frames excluded)"
	[[ -n $motionReportName ]] && echo "[$subjID] Motion report: $motionReportName"
	[[ -n $(rv excluded) ]] && warnMsg+="  - note: motion: frames excluded: $(rv excluded) (in motion: $(rv jumpFrames); high: $(rv highFrames); repetition dropped: $(rv repDropped))${nl}"
	mv -f "$tmp/decision.json" "$motionDecisionName" || { rm -rf "$tmp"; procErr+="  - could not write $motionDecisionName${nl}"; return 1; }
	rm -rf "$tmp"
	return 0
}

stage_transfer() {
	local j name base
	((nSeg > 0)) || return 0
	if [[ $anatSource == fsrecon ]]; then stage_fsrecon; return; fi
	for ((j = 0; j < nXfer; j++)); do
		((xferDo[j] == 1)) || continue
		name=${xferList[j]}; base=$(strip_nii "$name")
		echo "[$subjID] Transferring $name from $transferSrcDir"
		if ! ( cd "$subjDir" && 3dAFNItoNIFTI -overwrite -prefix "$aseSubjDir/$name" "$transferSrcDir/${base}+orig" ); then
			rm -f "$subjBase/$name"
			procErr+="  - 3dAFNItoNIFTI failed for $transferSrcDir/${base}+orig${nl}"; return 1
		fi
		if [[ ! -e $subjBase/$name ]]; then
			procErr+="  - expected file not found after transfer: $subjBase/$name${nl}"; return 1
		fi
	done
	return 0
}

# anatSource=fsrecon: FreeSurfer volumes -> NIfTI (no resampling: they share FreeSurfer's 256^3 grid),
# then the registration target and the xvent mask on that grid (docs/anat-route-report.md)
stage_fsrecon() {
	local j name src expr="" lab
	for ((j = 0; j < nXfer; j++)); do
		((xferDo[j] == 1)) || continue
		name=${xferList[j]}; src="$fsBase/mri/${xferSrcList[j]}"
		echo "[$subjID] Converting $src -> $name"
		rm -f "$name"
		if ! command -v mri_convert > /dev/null 2>&1; then
			procErr+="  - $name must be converted from $src but mri_convert is not on PATH (source \$FREESURFER_HOME/SetUpFreeSurfer.sh, or set anatSource=afni)${nl}"; return 1
		fi
		if ! mri_convert "$src" "$subjBase/$name" > /dev/null; then
			rm -f "$name"
			procErr+="  - mri_convert failed for $src${nl}"; return 1
		fi
		if [[ ! -e $name ]]; then
			procErr+="  - expected file not found after mri_convert: $subjBase/$name${nl}"; return 1
		fi
	done
	if ((brainDo == 1)); then
		echo "[$subjID] Building registration target $regBaseName: $fsT1 x step($fsAseg), 3dUnifize"
		rm -f "$regBaseName" .anat_brain_tmp.nii.gz
		if ! 3dcalc -a "$fsT1" -b "$fsAseg" -expr 'a*step(b)' -datum float -prefix .anat_brain_tmp.nii.gz -overwrite || \
				! 3dUnifize -prefix "$regBaseName" -overwrite .anat_brain_tmp.nii.gz; then
			rm -f "$regBaseName" .anat_brain_tmp.nii.gz
			procErr+="  - could not build $regBaseName${nl}"; return 1
		fi
		rm -f .anat_brain_tmp.nii.gz
	fi
	if ((xventDo == 1)); then
		for lab in ${xventExcludeLabels//,/ }; do expr+="${expr:++}equals(a,$lab)"; done
		echo "[$subjID] Building $xventName: $fsAparc > 0, minus labels $xventExcludeLabels"
		if ! 3dcalc -a "$fsAparc" -expr "step(a)-step($expr)" -datum byte -prefix "$xventName" -overwrite; then
			rm -f "$xventName"
			procErr+="  - could not build $xventName${nl}"; return 1
		fi
		prov write "$xventName" --madeBy "asePreProcess stage 4 (xvent tissue mask)" --input "$fsAparc" \
			--setting excludeLabels="$xventExcludeLabels" --code "$codeVersion" \
			|| { procErr+="  - could not write the provenance record of $xventName${nl}"; return 1; }
	fi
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
	elif [[ ! -e $regStampName && $anatSource == afni ]]; then
		printf '%s' "$regSettings" > "$regStampName"      # existing legacy registration: record its settings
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
		seg=${segArr[k]}; base=$(strip_nii "$seg"); out=${base}${segSuffix}.nii.gz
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

# tissue fraction = 1 - (background + CSF + ventricle posteriors), on the anatomical grid
stage_tissueFrac() {
	local src nv letters="abcdefghijklmnopqrstuvwxyz" args=() expr="" i v vols
	((nSeg > 0 && tfDo == 1)) || return 0
	src="$transferSrcDir/$tissuePosteriorName"          # relative to subjDir (AFNI dislikes spaces in paths)
	nv=$(cd "$subjDir" && 3dinfo -nv "$src" 2>/dev/null)
	if [[ $nv != "$posteriorNVols" ]]; then
		procErr+="  - $tissuePosteriorName has ${nv:-?} sub-bricks, expected $posteriorNVols (SynthSeg label set)${nl}"; return 1
	fi
	IFS=',' read -ra vols <<< "$posteriorNonTissueVols"
	for ((i = 0; i < ${#vols[@]}; i++)); do
		v=${vols[i]}
		if [[ ! $v =~ ^[0-9]+$ ]] || ((v >= nv)) || ((i >= 26)); then
			procErr+="  - invalid posteriorNonTissueVols entry '$v'${nl}"; return 1
		fi
		args+=("-${letters:i:1}" "${src}[$v]")
		expr+="${expr:++}${letters:i:1}"
	done
	echo "[$subjID] Building $tissueFracName from $tissuePosteriorName (1 - sub-bricks $posteriorNonTissueVols)"
	if ! ( cd "$subjDir" && 3dcalc "${args[@]}" -expr "max(0,min(1,1-($expr)))" -datum float \
			-prefix "$aseSubjDir/$tissueFracName" -overwrite ); then
		rm -f "$subjBase/$tissueFracName"
		procErr+="  - 3dcalc failed building $tissueFracName${nl}"; return 1
	fi
	if [[ ! -e $subjBase/$tissueFracName ]]; then
		procErr+="  - expected output not found after 3dcalc: $subjBase/$tissueFracName${nl}"; return 1
	fi
	return 0
}

# quality masks -> ASE grid with linear interpolation, so the result is a fraction (0-1)
stage_qualityMasks() {
	local k qm base out
	((nSeg > 0 && nQm > 0)) || return 0
	for ((k = 0; k < nQm; k++)); do
		((qmDo[k] == 1)) || continue
		ensure_base || return 1
		qm=${qmArr[k]}; base=$(strip_nii "$qm"); out=${base}${segSuffix}.nii.gz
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
	stage_nifti        || return 1   # 1
	stage_comments     || return 1   # 2
	stage_header       || return 1   # 3
	stage_transfer     || return 1   # 4  anatomy
	stage_tissueFrac   || return 1   # 4b
	stage_register     || return 1   # 5
	stage_brainMask    || return 1   # 6
	stage_motion       || return 1   # 7
	stage_segments     || return 1   # 8
	stage_qualityMasks || return 1   # 9
	stage_sidecars                   # descriptions for the viewer; never fails the subject
	return 0
}

# sidecars of every NIfTI file and the session / motion_qc manifests, read by the FSLeyes viewer
# (BashFiles/aseSidecars.py; docs/fsleyes.md). Files without a provenance record get one marked unknown.
stage_sidecars() {
	prov session "$subjBase" > /dev/null || echo "Warning: could not write the sidecars of $subjBase (the viewer shows less)" >&2
	return 0
}

# ---------------------------------------------------------------------------
# subject list, retry, logging
# ---------------------------------------------------------------------------
cd "$allSubjDir" || { echo "Error: cannot cd to $allSubjDir" >&2; exit 1; }
if [ -z "$singleSubjID" ]; then
	subjlist=()
	while IFS= read -r line; do
		subjlist+=("$line")
	done < <(grep -v '#' "$allSubjDir/$dataList" | awk 'NF {print $1}')
else
	subjlist=("$singleSubjID")
fi
nsubj=${#subjlist[@]}
if ((cohortOnly == 1)); then subjlist=(); nsubj=0; omitFailLog=1; fi

retryFile=""
if ((retryMostRecent == 1)); then
	retryFile=$(ls -1t "$allSubjDir"/${logPrefix}_*.txt 2>/dev/null | head -n 1)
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

failFile=${failFileArg:-"$allSubjDir/${logPrefix}_${runTimestamp}.txt"}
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

	subjDir="$allSubjDir/$subjID"
	subjBase="$subjDir/$aseSubjDir"
	rawBase="$subjDir/$rawDataDir"
	indexFile="$subjDir/$dcmIndexFile"
	transferSrc="$subjDir/$transferSrcDir"
	fsBase=${fsSubjDir//%SUBJ%/$subjID}
	[[ $fsBase == /* ]] || fsBase="$subjDir/$fsBase"
	warnMsg=""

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
	{"allSubjDir": $(json_s "$allSubjDir"), "dataList": $(json_s "$dataList"), "aseSubjDir": $(json_s "$aseSubjDir"),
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