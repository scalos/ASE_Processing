#!/bin/bash

# FreeSurfer recon-all and the brainstem substructures on a converted session's T1 (docs/recon.md).
#
#   hemoRecon.sh list|run [--sessions a,b] [--config <file>] [--set key=value]...
#
# All the work is in lib/hemoRecon.py; this wrapper only finds it.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$scriptDir/../lib/hemoRecon.py" "$@"
