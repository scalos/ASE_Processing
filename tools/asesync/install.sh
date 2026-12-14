#!/bin/bash
# install.sh: set up asesync for this user. Safe to run again.
#   - writes ~/.config/asesync/config with every setting, or adds those it lacks (new: mirror <repo>/mirror)
#   - links asesync, asepull, asestatus, asefree, aselocal in ~/.local/bin to tools/asesync/asesync.sh
#   - prints the lines to add to ~/.zshrc (PATH if needed, and noglob aliases so globs reach asepull)
# Usage: tools/asesync/install.sh [--bin <dir>]

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/../.." && pwd)"
binDir="$HOME/.local/bin"
[[ $1 == --bin && -n $2 ]] && binDir=$2

# Writes the config with every setting and its default, or adds the settings an existing config
# lacks (values already set are kept). The list of settings is SETTINGS in asesync.py.
python3 "$scriptDir/asesync.py" config --local-root "$repoDir/mirror" || exit 1

mkdir -p "$binDir"
for c in asesync asepull asestatus asefree aselocal; do
	ln -sfn "$repoDir/tools/asesync/asesync.sh" "$binDir/$c"
done
chmod +x "$repoDir/tools/asesync/asesync.sh" "$scriptDir/asesync.py"
echo "Linked asesync, asepull, asestatus, asefree, aselocal in $binDir"

rs=""
for d in /opt/homebrew/bin /usr/local/bin "$HOME/.homebrew/bin" $(echo "$PATH" | tr ':' ' '); do
	if [[ -x $d/rsync ]] && "$d/rsync" --version 2>/dev/null | grep -Eq 'rsync +version +v?3'; then rs=$d/rsync; break; fi
done
[[ -n $rs ]] && echo "rsync 3.x: $rs" || echo "Warning: no rsync 3.x found: brew install rsync"

echo
echo "Add to ~/.zshrc:"
case ":$PATH:" in *":$binDir:"*) ;; *) echo "  export PATH=\"$binDir:\$PATH\"" ;; esac
echo "  alias asesync='noglob asesync' asepull='noglob asepull' asestatus='noglob asestatus' asefree='noglob asefree'"
echo "(noglob passes patterns such as fits/*/*OEF* to asepull, which matches them against the cluster listing.)"
