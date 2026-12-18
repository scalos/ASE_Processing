#!/bin/bash
# hemoAsl.sh: the ASL stage (lib/hemoAsl.py; docs/asl.md). Per session, every ASL run to CBF (and arrival
# time) maps in the run's space, on the T1 grid and on the ASE grid.
#
# Usage: hemoAsl.sh run   [--sessions a,b] [--overwrite] [--config FILE] [--set K=V ...]
#        hemoAsl.sh check [--sessions a,b]       the state of every output
#        hemoAsl.sh plan  [--sessions a,b]       what each run would do, from the BIDS files; runs nothing
# Needs a Python with nibabel and numpy (HEMO_PYTHON, else python3 or fspython that has them), FSL
# (asl.fslDir or $FSLDIR) and AFNI on PATH.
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
exec "$py" "$scriptDir/../lib/hemoAsl.py" "$@"
