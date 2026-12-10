#!/bin/bash
#SBATCH --job-name=calImErrS0
#SBATCH --account=yen
#SBATCH --partition=basic,pubcpu
#SBATCH --licenses=matlab:1
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
#SBATCH --time=06:00:00
#SBATCH --output=/autofs/space/guasha_004/users/crbc/yen/ase/sweeps/s3-quality-w8/logs/calImErrS0_%j.out
# Calibrate quality bit 10 (imErr / S0) on the stage 3 fits at 8 ms (no refit), with the split of the
# 12/7 calibration (calibration/s3-split.tsv: mdh186 role "other"). Same thresholds as 12/7 for vcbvZ,
# zshimEcho and vein, plus imErrS0_max; set "calibrated+imErrS0" is the calibrated set with the bit on.
# imErr / S0 comes from the runs' unnormalized imErr / (SNR_e1 x sigma_e1) (Scripts/private/loadRun.m).
# Output: <sweep>/calibration/<timestamp>_imErrS0. Submit from mlsc-login (the checkout on regime-edges):
#   sbatch calibration/jobs/imerr_s0_calibration.sbatch
REPO=/autofs/space/guasha_004/users/crbc/yen/ASE_Processing
ROOT=/autofs/space/guasha_004/users/crbc/yen/ase
SD=$ROOT/sweeps/s3-quality-w8
OUT=$SD/calibration/$(date +%Y%m%d_%H%M%S)_imErrS0
MATLAB=/usr/pubsw/common/matlab/26.1/bin/matlab

cd "$REPO" || exit 1
echo "commit $(git -C "$REPO" rev-parse --short HEAD) ($(git -C "$REPO" branch --show-current)), $(hostname), $(date)"
"$MATLAB" -nodisplay -singleCompThread -batch "addpath(genpath('$REPO')); calibrateQuality('$ROOT', 'sweep', 's3-quality-w8', 'splitFile', '$REPO/calibration/s3-split.tsv', 'outDir', '$OUT');"
rc=$?
echo "done $(date), exit $rc; output $OUT"
exit $rc
