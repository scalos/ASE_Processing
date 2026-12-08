#!/bin/bash
# install.sh: set up asesync for this user. Safe to run again.
#   - writes ~/.config/asesync/config from the template below if there is none (mirror: <repo>/mirror)
#   - links asesync, asepull, asestatus, asefree in ~/.local/bin to BashFiles/asesync.sh
#   - prints the lines to add to ~/.zshrc (PATH if needed, and noglob aliases so globs reach asepull)
# Usage: BashFiles/asesync/install.sh [--bin <dir>]

scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repoDir="$(cd "$scriptDir/../.." && pwd)"
binDir="$HOME/.local/bin"
[[ $1 == --bin && -n $2 ]] && binDir=$2

cfgDir="$HOME/.config/asesync"
cfg="$cfgDir/config"
if [[ -e $cfg ]]; then
	echo "Config exists, left as is: $cfg"
else
	mkdir -p "$cfgDir"
	cat > "$cfg" <<EOF
# asesync settings (docs/asesync.md). Lines are key=value; # starts a comment.
host=guasha                                            # ssh alias from ~/.ssh/config
remote_root=/autofs/space/guasha_004/users/crbc/yen
include=ase o2co2_ase                                  # folders of remote_root to mirror (ase links into o2co2_ase)
subjects_dir=ase                                       # subject folders; a bare path like bch046 means ase/bch046
# remote_aliases=                                      # other spellings of remote_root in pasted paths
local_root=$repoDir/mirror                             # must be git-ignored

auto_pull_types=json csv tsv txt 1D png log md mat     # downloaded by asesync when under the cap
auto_pull_max_mb=5

preproc_set=ase_base_al.nii.gz anat_fs_brain.nii.gz ase_brain_mask.nii.gz motion_report.png

# ssh_cmd=ssh
# rsync=                                               # empty: first rsync 3.x found (Homebrew, PATH)
# rsync_extra=                                         # e.g. --bwlimit=20m
# remote_rsync=rsync
# remote_find=find                                     # GNU find on the cluster
# ase_subdir=session_ase
# fits_subdir=fits
EOF
	echo "Wrote $cfg"
fi

mkdir -p "$binDir"
for c in asesync asepull asestatus asefree aselocal; do
	ln -sfn "$repoDir/BashFiles/asesync.sh" "$binDir/$c"
done
chmod +x "$repoDir/BashFiles/asesync.sh" "$scriptDir/asesync.py"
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
