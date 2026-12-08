#!/bin/bash
#SBATCH --job-name=maskImErr
#SBATCH --account=yen
#SBATCH --partition=basic,pubcpu
#SBATCH --licenses=matlab:1
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
#SBATCH --time=04:00:00
#SBATCH --output=/autofs/space/guasha_004/users/crbc/yen/ase/sweeps/s3-quality-w8/logs/maskImErr_%j.out
# The quality mask against An Lab's imErr < 30, voxel by voxel (Scripts/compareMaskImErr.m), on the
# stage 3 fits at 8 ms, subjects and roles of the vein_no186 calibration (mdh186 role "other").
# Output: <calibration>/imErrCompare. Submit from mlsc-login: sbatch calibration/jobs/mask_vs_imerr.sbatch
REPO=/autofs/space/guasha_004/users/crbc/yen/ASE_Processing
SD=/autofs/space/guasha_004/users/crbc/yen/ase/sweeps/s3-quality-w8
CAL=$SD/calibration/20261207_vein_no186
MATLAB=/usr/pubsw/common/matlab/26.1/bin/matlab

cd "$REPO" || exit 1
echo "commit $(git -C "$REPO" rev-parse --short HEAD) ($(git -C "$REPO" branch --show-current)), $(hostname), $(date)"
"$MATLAB" -nodisplay -singleCompThread -batch "addpath(genpath('$REPO')); compareMaskImErr('$CAL');"
rc=$?
echo "done $(date), exit $rc"
exit $rc
