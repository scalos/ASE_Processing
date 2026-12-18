#!/bin/bash
# Command shortcuts for the ASE pipeline: aseFit, asePreProcess, hemoSubmit, ... (every bin/*.sh, without
# .sh), runnable from any folder. Each is a two-line wrapper that runs this checkout's bin/<name>.sh, so a
# git pull or a branch change reaches them; run this again only when bin/ gains a command.
# (Wrappers, not links: the scripts find the repository from their own path.)
#
# Usage: bash tools/install-shortcuts.sh [--bin <dir>] [--remove]
#   --bin <dir>   where to write them. Default: ~/.local/bin or ~/bin, the first on PATH (~/.local/bin if
#                 neither is; the line to add to PATH is printed)
#   --remove      delete the shortcuts this script wrote (any checkout), nothing else
# A file of the same name that this script did not write is never replaced.
set -u
repoDir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MARK="# ASE pipeline shortcut (tools/install-shortcuts.sh)"
binDir="" remove=0
while (($#)); do
	case $1 in
		--bin)    [[ -n ${2-} ]] || { echo "Error: --bin needs a folder" >&2; exit 1; }; binDir=$2; shift 2 ;;
		--remove) remove=1; shift ;;
		-h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) echo "Unknown option: $1 (use --help)" >&2; exit 1 ;;
	esac
done
on_path() { case ":$PATH:" in *":$1:"*) return 0 ;; esac; return 1; }
if [[ -z $binDir ]]; then
	for d in "$HOME/.local/bin" "$HOME/bin"; do
		on_path "$d" && { binDir=$d; break; }
	done
	binDir=${binDir:-$HOME/.local/bin}
fi
binDir=${binDir%/}

n=0 skipped=()
for script in "$repoDir"/bin/*.sh; do
	name=$(basename "$script" .sh)
	dest="$binDir/$name"
	if [[ -e $dest || -L $dest ]] && ! grep -qF "$MARK" "$dest" 2>/dev/null; then
		skipped+=("$dest"); continue                     # not ours: leave it
	fi
	if ((remove)); then
		[[ -e $dest ]] && rm -f "$dest" && n=$((n + 1))
		continue
	fi
	mkdir -p "$binDir" || exit 1
	printf '#!/bin/bash\n%s\nexec bash "%s" "$@"\n' "$MARK" "$script" > "$dest" && chmod +x "$dest" && n=$((n + 1))
done

# shortcuts this script wrote for this checkout whose script is gone (e.g. aseSubmit, now hemoSubmit)
gone=()
if ((!remove)) && [[ -d $binDir ]]; then
	for dest in "$binDir"/*; do
		[[ -f $dest ]] && grep -qF "$MARK" "$dest" 2>/dev/null || continue
		target=$(sed -n 's/^exec bash "\(.*\)" "\$@"$/\1/p' "$dest")
		[[ $target == "$repoDir/bin/"* && ! -e $target ]] && rm -f "$dest" && gone+=("$(basename "$dest")")
	done
fi

if ((remove)); then
	echo "Removed $n shortcut(s) from $binDir"
else
	echo "Wrote $n shortcut(s) to $binDir, running $repoDir/bin:"
	((${#gone[@]})) && echo "Removed ${#gone[@]} whose script is gone: ${gone[*]}"
	(cd "$repoDir/bin" && ls *.sh | sed 's/\.sh$//' | tr '\n' ' '); echo
	on_path "$binDir" || echo "Add $binDir to PATH, e.g. in ~/.zshrc or ~/.bashrc:  export PATH=\"$binDir:\$PATH\"
(tcsh, ~/.cshrc:  setenv PATH $binDir:\$PATH)"
	# csh / tcsh keep a table of the commands on PATH, made when the shell starts: an open shell does not
	# see new commands until 'rehash' (a new login does)
	parent=$(ps -o comm= -p "$PPID" 2>/dev/null)
	case "${parent##*/} ${SHELL##*/}" in
		*csh*) echo "csh / tcsh: run 'rehash' in each open shell so it finds the new commands (new logins do)" ;;
	esac
fi
for f in ${skipped[@]+"${skipped[@]}"}; do echo "Left alone (not written by this script): $f" >&2; done
exit 0
