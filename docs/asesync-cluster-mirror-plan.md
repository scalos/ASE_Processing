# asesync: cluster mirror plan

Dec 1, 2026 · @Sam · built Dec 2, 2026 on branch `asesync`: user page [asesync.md](asesync.md)

## Goal

Replace manual sftp pulls with a local mirror of the cluster's data tree. Every cluster file shows up on the Mac under the same path. Small review files download automatically, and large files download on request with one command. Copying runs one way only: cluster to Mac.

Today a pull means opening sftp, navigating to a path you have to remember, and running `get`. Nothing records what is already local or whether it has changed on the cluster since.

## Decisions

| Question | Choice | Why |
| --- | --- | --- |
| How placeholders look | Same filename as on the cluster, 0 bytes, gray Finder tag, modification time set to the cluster's | The mirror matches the cluster exactly, so paths copy between the two unchanged |
| What is mirrored | The `ase/` and `o2co2_ase/` folders of `/autofs/space/guasha_004/users/crbc/yen`, every file included (`include=ase o2co2_ase`) | 1,763 of the 2,057 links under `ase/` point into `o2co2_ase/` (FreeSurfer, raw DICOMs, `session_afni_nortc`); mirroring both keeps those links working and every mirror path maps to exactly one cluster path |
| What can be pulled | Anything, raw DICOMs and FreeSurfer files included; the auto-pull rules only decide what downloads without asking | No file is ever out of reach from the mirror |
| Interface | Command line only; no Finder right-click actions planned | Quick Actions would need Terminal windows, absolute paths and extra permissions for little gain |
| Mirror location | `ASE_Code/mirror/`, inside the repo, with `/mirror/` in `.gitignore` | Claude sessions working in the repo can read pulled results; Dropbox has room for the data |
| Claude access | A note in the repo's `CLAUDE.md` explains placeholders and `asepull` | So Claude treats a 0-byte file under `mirror/` as a placeholder and knows how to fetch it |
| Code location | Scripts in the repo (`BashFiles/asesync.sh` and helpers); personal settings in `~/.config/asesync/config` | Collaborators reuse the scripts with their own host and paths |
| Language | Bash entry point, Python 3 standard library for the bookkeeping, ssh and rsync calls; tests in Python | MATLAB start-up is too slow for a command-line tool; no extra dependencies |
| Host | `guasha` (key login, no Duo; GNU find 4.8, rsync 3.2.7; login shell tcsh) | Checked Dec 2, 2026 |

### Living in the repo and in Dropbox

Because `/mirror/` is in `.gitignore`, git never sees the data. Dropbox still syncs it, which is fine for space but has side effects:

- Every pulled file also uploads to Dropbox, so a large batch keeps Dropbox busy for a while.
- Other computers linked to this Dropbox download the mirror too, unless the folder is set to online-only there. If `ASE_Code` is shared, collaborators receive it as well.
- On other computers, placeholders are plain empty files: only the Mac that runs `asesync` keeps the records. Run `asesync` from one Mac only, so two copies of `.asesync/` never conflict.

For Claude: Claude Code's search tools skip git-ignored files by default, so a repo-wide search does not wade through thousands of placeholders, while any mirror path can still be opened directly. The `CLAUDE.md` note tells Claude to check whether a file is a placeholder and to run `asepull` before reading it.

## Design

The mirror is an ordinary folder plus a small bookkeeping folder. The bookkeeping, not file sizes, decides what is real, so a genuinely empty file on the cluster is never mistaken for a placeholder.

### Layout

- `ASE_Code/mirror/<path relative to the remote root>`: same tree as the cluster, including empty folders: `mirror/ase/<subject>/…` and `mirror/o2co2_ase/…`.
- `ASE_Code/mirror/.asesync/index.tsv`: the last cluster listing, one row per entry: type, size (bytes), modification time, relative path, link target.
- `ASE_Code/mirror/.asesync/state.tsv`: one row per downloaded file: path, size and modification time at download.
- `ASE_Code/mirror/.asesync/log` and `lock`: a log of each run, and a lock so two runs never overlap.

### Listing the cluster

One ssh call runs GNU `find` under each included folder and prints type, size, time, path and link target for every entry; nothing is skipped. The output comes back compressed. Measured Dec 2, 2026: 32,826 entries (`ase/` 7,895, `o2co2_ase/` 24,931) listed in 1.3 s. `asesync <subtree>` lists only part of the tree. A path whose parent runs through a link (`ase/<subject>/fsrecon/mri/aseg.mgz`) is listed at its real location in `o2co2_ase/`.

### File states

| State | Meaning | Becomes |
| --- | --- | --- |
| placeholder | Listed on the cluster, never downloaded: 0 bytes, gray tag | downloaded, after `asepull` |
| downloaded | In `state.tsv`, and the cluster's size and time still match | stale, when the cluster copy changes |
| stale | Downloaded, but the cluster copy has changed since (e.g. a re-run) | downloaded, after `asepull` |
| orphaned | Downloaded, but gone from the cluster | kept; reported by `asestatus` |
| local only | Created by you, not in the index or state | never touched |

### Placeholders

A placeholder is a 0-byte file with the cluster file's name and modification time, so sorting by date in Finder matches the cluster. It carries the gray Finder tag and an extended attribute, `user.asesync`, holding the remote size and time. Downloading removes the tag and attribute.

Symbolic links on the cluster, such as the sweep's `ase_eK_proc_<tag>.nii.gz` and the links into `o2co2_ase/`, are recreated as relative links. They work once their target is downloaded. Pulling a link, or a folder of links, pulls the targets.

## Commands

Four commands cover version 1. Every command accepts a mirror path (absolute, or relative to the current folder) or a cluster path pasted from a cluster terminal, and translates between them.

| Command | What it does | Example |
| --- | --- | --- |
| `asesync [subtree] [--dry-run]` | Lists the cluster, adds and removes placeholders, downloads files matching the auto-pull rules that are missing or stale | `asesync bch046` |
| `asepull <path or glob>…` | Downloads files or whole folders with rsync (resumes, skips what is current); refreshes the index for those paths first | `asepull bch046/session_ase/fits/*_calib1/*OEF*` |
| `asestatus [path] [--stale]` | Counts and lists placeholders, downloaded, stale and orphaned files, with sizes | `asestatus --stale` |
| `asefree <path>` | Turns downloaded files back into placeholders to free disk space; refuses files that differ from what was downloaded | `asefree bch046/session_ase/fits` |

`asepull` never asks for confirmation. Before transferring, it prints the number of files, the total size and an estimated time, e.g. `412 files, 18.6 GB, about 26 min at 12 MB/s`, then starts at once. The estimate uses the average speed of recent pulls, kept in `.asesync/speed`; the first pull uses a default and says so. During the transfer it shows overall progress, speed and time left.

Ctrl-C stops a pull safely: completed files are recorded, the interrupted file stays a placeholder, and running the same command again resumes where it stopped.

### Shortcuts for the pipeline

These use the layout in `docs/outputs.md`. They are phase 2.

- `asepull <subject> latest [tag]`: the newest `fits/<timestamp>[_<tag>]` run of that subject.
- `asepull <subject> latest [tag] --maps OEF,R2P,qualityMask`: only those maps from that run, found through the run's `_manifest.json`.
- `asepull --all latest <tag> --maps OEF`: the same map from every subject's newest run with that tag, for side-by-side review.
- `asepull --sweep <name> --maps OEF`: that map from every subject's runs tagged `sw-<name>-<condition>`.
- `asepull <subject> preproc`: the files for checking preprocessing, e.g. `ase_base_al`, `anat_fs_brain`, `ase_brain_mask`. The exact list goes in the config.

## Config and auto-pull rules

Settings live in `~/.config/asesync/config`, outside the repo. Every cluster file gets a placeholder and can be pulled with `asepull`. The rules below only decide what downloads automatically: a file must match an auto-pull type **and** be under the size cap.

```
host=guasha                       # ssh alias from ~/.ssh/config
remote_root=/autofs/space/guasha_004/users/crbc/yen
include=ase o2co2_ase             # folders of remote_root to mirror
subjects_dir=ase                  # a bare path like bch046 means ase/bch046
local_root=<path to ASE_Code>/mirror   # git-ignored

auto_pull_types=json csv tsv txt 1D png log md mat
auto_pull_max_mb=5

preproc_set=ase_base_al.nii.gz anat_fs_brain.nii.gz ase_brain_mask.nii.gz motion_report.png
```

The default auto-pull types cover what `docs/outputs.md` lists for review: `_manifest.json`, `config_resolved.json`, `ase_motion_decision.json`, `ase_hdr.json`, `_ROI_Stats.csv`, `motion_report.png`, `motion_cohort.*`, the `.1D` motion files, sweep `metrics/` and logs, and the group-statistics tables and report, and small `.mat` files such as `summary.mat`. NIfTIs, large `.mat` files and DICOMs stay placeholders.

### ssh connection sharing

Login to guasha uses an ssh key without Duo, so this is optional. If the cluster asks for Duo or a password, connection sharing means one login covers every command for a few hours. In `~/.ssh/config`:

```
Host cluster
    HostName <cluster host>
    User <user>
    ControlMaster auto
    ControlPath ~/.ssh/cm-%r@%h:%p
    ControlPersist 4h
```

## Safety rules and edge cases

The tools must never put cluster data or local work at risk. These rules are built in, not configurable.

1. **One way only.** No command copies to the cluster, and no command deletes anything there.
2. **Never delete your files.** `asesync` removes only placeholders it created. Downloaded files that disappear from the cluster are kept and reported as orphaned.
3. **Never overwrite local edits.** If a downloaded file's size or time differs from `state.tsv`, it was changed locally: `asepull` skips it unless given `--force`.
4. **Require a git-ignored location.** If `local_root` is inside a git repo but not ignored (`git check-ignore` fails), every command stops with an error, so pulled data can never be committed.
5. **No half files.** rsync writes into a temporary folder and moves the file into place only when complete. `state.tsv` is updated only after a successful transfer.
6. **One run at a time.** A lock file stops two commands from changing the mirror at once.

**Edge cases:**

- **A fit still running:** its run folder is incomplete. `ASE_fitting.m` writes `_manifest.json` last, so its absence marks a run in progress, and the shortcuts skip such runs.
- **Paths with spaces:** quoted throughout; covered by tests.
- **Re-runs that replace files:** show as stale in `asestatus` and refresh on the next `asepull`.
- **Disk space:** `asepull` checks free space against the total before starting.

## Phases and tests

Phase 1 is usable on its own; each later phase adds to it without changing the mirror's format.

**Phase 1: mirror and manual pulls**

- [x] Config file (`BashFiles/asesync/install.sh`); ssh connection sharing not needed (key login)
- [x] Homebrew rsync 3.x installed: the rsync built into recent macOS versions may not support overall progress (`--info=progress2`)
- [x] `asesync`: listing, placeholders, auto-pull, orphan and stale detection
- [x] `asepull` by mirror path, cluster path or glob, with size, time estimate and progress
- [x] `asestatus`
- [x] Safety rules 1–6
- [ ] Trial on one subject (done: `bch001_231231`, 329 entries in 0.7 s), then the whole root (dry run: 32,826 entries in 1.3 s; 29,193 placeholders and 2,528 auto-pulled files, 85.5 MB)

**Phase 2: shortcuts and freeing space**

- [x] `latest [tag]`, `--maps`, `--all`, `--sweep`, `preproc`
- [x] `asefree`
- [x] `docs/asesync.md` page in the repo

**Phase 3: later**

- [ ] Optional scheduled `asesync` (e.g. hourly while on the lab network)

### Tests

The ssh command is a setting, so tests run against a local folder standing in for the cluster, with no cluster needed. Cases:

- A new file appears as a placeholder with the right name, time, tag and attribute.
- Auto-pull downloads small review files and leaves large files as placeholders.
- Any placeholder, including raw DICOMs, downloads with `asepull`.
- A changed cluster file shows as stale and refreshes on `asepull`.
- A deleted cluster file removes its placeholder but keeps a downloaded copy as orphaned.
- A locally edited file is not overwritten without `--force`.
- An interrupted transfer leaves no partial file in place and no `state.tsv` entry.
- Paths with spaces, symlinks and empty files behave correctly.
- A `local_root` inside a git repo that is not git-ignored is refused.

## Open questions

- [x] Cluster host name, and whether it needs VPN or Duo from the Mac: `guasha`, ssh key, no Duo
- [x] Remote root: `allSubjDir` is `/autofs/space/guasha_004/users/crbc/yen/ase`, with `group_stats/` and `sweeps/` under it. Its links point into `o2co2_ase/`, so the mirror covers both (remote root `…/yen`)
- [x] Is `_manifest.json` the last file a fit run writes? Yes (`ASE_fitting.m`)
- [x] Is the cluster's `find` GNU find? Yes, 4.8.0
- [x] Should small `.mat` files auto-pull? Yes (`mat` in `auto_pull_types`)
- [x] Is `ASE_Code` shared in Dropbox? Yes. The mirror stays in `ASE_Code/mirror/` anyway (decided Dec 2, 2026); collaborators can set it to online-only

## Sources

- [Dropbox Help: How to set a file or folder to be ignored](https://help.dropbox.com/sync/ignored-files): the ignore setting is not available on team accounts
- Repo `docs/outputs.md`, `docs/pipeline.md`, `docs/README.md` and `clusterFiles/ase_tree.txt`: output layout, file names and tree size
