#!/bin/bash

# A raw DICOM session (unsorted files) sorted into one folder per series by FreeSurfer's dcmunpack, the layout
# the conversion reads (docs/unpack.md).
#
#   hemoUnpack.sh list|run [--sessions a,b] [--config <file>] [--set key=value]...
#
# All the work is in lib/hemoUnpack.py; this wrapper only finds it.

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$scriptDir/../lib/hemoUnpack.py" "$@"
