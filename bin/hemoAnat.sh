#!/bin/bash

# The anatomy stage (docs/anatomy.md): per session, the FreeSurfer anatomy in T1 space in the BIDS derivatives,
# with the recon linked into derivatives/freesurfer and the recon's input traced to the raw T1.
#
#   hemoAnat.sh run|check [--sessions a,b] [--overwrite] [--config <file>] [--set key=value]...
#
# All the work is in lib/hemoAnat.py. It needs a Python with nibabel and numpy: $HEMO_PYTHON when set, else
# python3 if it has them, else FreeSurfer's fspython. And AFNI (3dcalc, 3dUnifize) on PATH.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
py=${HEMO_PYTHON:-}
if [[ -z $py ]]; then
	for c in python3 fspython; do
		if command -v "$c" > /dev/null 2>&1 && "$c" -c 'import nibabel, numpy' 2> /dev/null; then py=$c; break; fi
	done
fi
if [[ -z $py ]]; then
	echo "Error: no Python with nibabel and numpy (tried python3, fspython); set HEMO_PYTHON" >&2; exit 2
fi
exec "$py" "$scriptDir/../lib/hemoAnat.py" "$@"
