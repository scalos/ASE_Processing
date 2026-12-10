#!/bin/bash
# asesync.sh: one-way mirror of the cluster's data tree (cluster -> Mac). See docs/asesync.md.
#
# Installed (BashFiles/asesync/install.sh) as four commands, all links to this script:
#   asesync   [subtree] [--dry-run]          list the cluster, update placeholders, auto-pull review files
#             [--prune | --exact] [--yes]    also delete orphans (--prune) or match the cluster exactly (--exact)
#   asepull   <path or glob>... | shortcuts   download files or folders
#   asestatus [path] [--stale] [--list KIND]  placeholders, downloaded, stale, orphaned
#   asefree   <path>... [--dry-run]           turn downloaded files back into placeholders
#   aselocal  setup | run <script> ... | path  disposable working copy of the test subjects (aselocal.py)
# Called as asesync.sh, the first argument may name the command: asesync.sh pull <path>.
# Each command's --help gives its options. Settings: ~/.config/asesync/config.

src="${BASH_SOURCE[0]}"
while [[ -L $src ]]; do                 # follow the install links back to the repo
	dir="$(cd "$(dirname "$src")" && pwd)"
	src="$(readlink "$src")"
	[[ $src == /* ]] || src="$dir/$src"
done
scriptDir="$(cd "$(dirname "$src")" && pwd)"

case "$(basename "$0")" in
	aselocal)  exec python3 "$scriptDir/asesync/aselocal.py" "$@" ;;
	asepull)   cmd=pull ;;
	asestatus) cmd=status ;;
	asefree)   cmd=free ;;
	*)         cmd=sync
	           case "$1" in sync|pull|status|free|speedtest) cmd=$1; shift ;; esac ;;
esac

exec python3 "$scriptDir/asesync/asesync.py" "$cmd" "$@"
