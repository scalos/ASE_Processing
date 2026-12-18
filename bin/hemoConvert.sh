#!/bin/bash

# DICOM to BIDS (docs/bids-convert.md): every session's series are matched against convert.rules and the
# matching ones written to the BIDS dataset paths.bidsRoot, with a record per session in sourcedata/.
#
#   hemoConvert.sh list|run|tables|validate [--sessions a,b] [--overwrite] [--noTables] [--config <file>] [--set key=value]...
#
# All the work is in lib/hemoConvert.py; this wrapper only finds it.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$scriptDir/../lib/hemoConvert.py" "$@"
