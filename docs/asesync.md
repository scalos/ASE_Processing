# asesync: a local mirror of the cluster data

`asesync` keeps `ASE_Code/mirror/` in step with the cluster's data tree. Every cluster file appears there under the same path. Small review files download by themselves; anything else downloads with one command. Copying runs one way only, cluster to Mac: nothing is ever copied to the cluster or deleted there.

Design and decisions: [asesync-cluster-mirror-plan.md](asesync-cluster-mirror-plan.md). Code: `tools/asesync/asesync.sh` (entry point) and `tools/asesync/asesync.py`. Tests: `python3 tests/test_asesync.py`.

## Setup

```bash
brew install rsync                     # rsync 3.x; the macOS rsync has no overall progress
tools/asesync/install.sh           # config + commands in ~/.local/bin; prints lines for ~/.zshrc
```

Add the printed alias line to `~/.zshrc`:

```bash
alias asesync='noglob asesync' asepull='noglob asepull' asestatus='noglob asestatus' asefree='noglob asefree'
```

With `noglob`, a pattern such as `fits/*/*OEF*` reaches `asepull` unexpanded and is matched against the cluster listing. Without it, zsh expands patterns itself against the local placeholders, or stops with "no matches found". Either quote patterns or use the aliases.

Then run `asesync` once to create the mirror (about 33,000 entries; the listing takes a few seconds).

## What the mirror holds

The remote root is `/autofs/space/guasha_004/users/crbc/yen`, and two of its folders are mirrored (`include=ase o2co2_ase`):

- `mirror/ase/`: the subject folders, sweeps, group statistics.
- `mirror/o2co2_ase/`: the older tree that most links under `ase/` point into (`analyzed/` for `session_afni_nortc`, `raw_data/` for DICOMs, `fsrecon/` for FreeSurfer).

Cluster links are recreated as relative links, so `mirror/ase/bch001_231231/fsrecon/mri/aseg.mgz` opens the file in `mirror/o2co2_ase/fsrecon/bch001_231231/mri/` once it is downloaded.

Each file is in one of these states:

| state | what you see | how it changes |
| --- | --- | --- |
| placeholder | 0 bytes, gray Finder tag, the cluster's modification time | `asepull` downloads it |
| downloaded | the real file | becomes stale when the cluster copy changes |
| stale | downloaded, but changed on the cluster since (e.g. a re-run) | `asepull`, or `asesync` for auto-pull types, refreshes it |
| orphaned | downloaded, but gone from the cluster | kept; `asefree` refuses it, since it is the only copy |
| local only | a file you made in the mirror | never touched |

The bookkeeping in `mirror/.asesync/` decides what is real, not file sizes, so an empty file on the cluster is never mistaken for a placeholder. In a shell, a placeholder can be recognized by its extended attribute: `xattr -p user.asesync <file>` prints the cluster size and time.

## Commands

Every command accepts a mirror path (absolute, or relative to the current folder), a cluster path pasted from a cluster terminal, or a path relative to the mirror. A bare path that doesn't start with `ase/` or `o2co2_ase/` is read in `ase/`, so `bch046` means `ase/bch046`.

### asesync: update the mirror

```bash
asesync                     # whole mirror
asesync bch046              # one subject
asesync --dry-run           # what would change
```

`asesync` lists the cluster, adds placeholders for new files, removes placeholders for deleted files, and downloads files that match the auto-pull rules and are missing or stale. It reports newly orphaned files and conflicts: local files that asesync didn't make, sitting at a cluster path. Conflicts are left alone.

**Cleaning up.** Two options remove local files. Both list what they would remove, with the total size, and ask `y/N` before doing it. `--yes` skips the question; `--dry-run` only lists. Neither runs if the listing reported errors.

```bash
asesync --prune             # delete downloaded files that are gone from the cluster (orphaned)
asesync --prune --force     # ... including orphans changed locally since download
asesync --exact             # make the mirror match the cluster exactly (warns first)
asesync bch046 --exact      # the same, for one subject only
```

- **`--prune`** deletes orphaned files, and folders left empty that are no longer on the cluster. Orphans changed locally are kept unless `--force` is given. Files you made in the mirror stay.
- **`--exact`** does everything `--prune --force` does, and also:
  - deletes every local-only file and folder;
  - turns downloaded files changed locally, and local files sitting at cluster paths, back into placeholders. Auto-pull types are downloaded again in the same run.

  What `--exact` deletes can't be recovered from the cluster.

### asepull: download

```bash
asepull bch046/session_ase/fits/20261201_120000_calib1          # a folder
asepull 'bch046/session_ase/fits/*_calib1/*OEF*'                # a pattern (quote it, or use noglob)
asepull bch046/fsrecon/mri/aseg.mgz                             # through a link: lands in o2co2_ase/
asepull /autofs/space/guasha_004/users/crbc/yen/ase/bch046/session_ase/ase_hdr.json   # a cluster path
```

`asepull` refreshes the listing of the paths first, so it works without a recent `asesync`. It prints the file count, size and estimated time (`412 files, 18.6 GB, about 26 min at 12 MB/s`), then starts at once, with rsync showing overall progress. Patterns: `*` and `?` stay within one folder, `**` spans folders. A folder's links are followed: pulling `session_afni_nortc` pulls the files its links point to.

Ctrl-C stops safely: finished files are recorded, the interrupted file stays a placeholder, and the same command resumes. A file changed locally since download is not overwritten without `--force`. `--dry-run` prints the count and size only.

**Shortcuts for the pipeline** (layout in [outputs.md](outputs.md)):

| command | downloads |
| --- | --- |
| `asepull bch046 latest` | the newest untagged fit run of the subject |
| `asepull bch046 latest calib1` | the newest run tagged `calib1` |
| `asepull bch046 latest calib1 --maps OEF,R2P,qualityMask` | only those maps of that run, found through its `_manifest.json` |
| `asepull --all latest calib1 --maps OEF` | that map from every subject's newest `calib1` run |
| `asepull --sweep s1-motion --maps OEF` | that map from the newest run of every condition `sw-s1-motion-<condition>` of every subject |
| `asepull bch046 preproc` | the files for checking preprocessing (`preproc_set` in the config) |

A run folder without a `_manifest.json` is still being written (the fit writes the manifest last), so the shortcuts skip it and say so. When `latest` finds nothing, the message lists the tags that exist. Map names are the keys of the manifest's `paths` (`OEF`, `R2P`, `vCBV`, `R2`, `OEF_raw`, `qualityMask`, `ROI_Stats`, …). An unknown name lists them.

### asestatus: what is where

```bash
asestatus                   # counts and sizes for the whole mirror
asestatus bch046            # one subject
asestatus --stale           # every stale file
asestatus --list orphaned   # every file of one kind (placeholder, downloaded, stale, orphaned, edited, conflict, missing, local)
```

`asestatus` reads the bookkeeping only and does not contact the cluster: run `asesync` first for current stale counts.

### asefree: give disk space back

```bash
asefree bch046/session_ase/fits
asefree --dry-run 'bch*/session_ase/fits/*_sw-*'
```

`asefree` turns downloaded files back into placeholders. It refuses files changed since download, and orphaned files.

## Settings

`~/.config/asesync/config`; lines are `key=value`. It lists every setting with its value, so it is the one place to see and change them. `install.sh` writes it with all the defaults; run on an existing config, it keeps your values and adds any setting the config lacks (a commented-out `# key=...` line becomes the setting in place), so re-run it after an update. The list and defaults live in `SETTINGS` in `asesync.py`. A config that lacks a setting still works (the default is used) but every command says which are missing.

| key | default | meaning |
| --- | --- | --- |
| `host` | `guasha` | ssh alias from `~/.ssh/config` |
| `remote_root` | `/autofs/space/guasha_004/users/crbc/yen` | the cluster folder the mirror is relative to |
| `include` | `ase o2co2_ase` | folders of `remote_root` to mirror; empty means all of it |
| `subjects_dir` | `ase` | where subject folders live, for the shortcuts and bare paths |
| `remote_aliases` | | other spellings of `remote_root` accepted in pasted paths |
| `local_root` | `<repo>/mirror` | the mirror; must be git-ignored if inside a repo |
| `auto_pull_types` | `json csv tsv txt 1D png log md mat` | extensions `asesync` downloads by itself… |
| `auto_pull_max_mb` | `5` | …when not larger than this |
| `preproc_set` | `ase_base_al.nii.gz anat_fs_brain.nii.gz ase_brain_mask.nii.gz motion_report.png` | files for `asepull <subject> preproc` |
| `ase_subdir`, `fits_subdir` | `session_ase`, `fits` | the subject layout |
| `ssh_cmd` | `ssh` | ssh command for listings and rsync |
| `rsync` | first rsync 3.x found | local rsync |
| `rsync_extra` | | extra rsync options, e.g. `--bwlimit=20m` |
| `remote_rsync`, `remote_find` | `rsync`, `find` | cluster programs (`find` must be GNU find) |
| `local_work_root` | `~/ase_local` | aselocal working copy; outside the mirror and any git repo (`ASE_LOCAL` overrides) |
| `local_subjects` | `bch046_250816` | aselocal test subjects (space-separated) |
| `local_skip` | `session_ase/fits` | subject subfolders aselocal does not copy |

**Check against the pipeline's settings (2026-12-14).** Three settings repeat the pipeline's: the subjects folder `remote_root/subjects_dir` (the pipeline's `paths.allSubjDir`), `ase_subdir` (`session.aseSubjDir`) and `fits_subdir` (`session.fitsSubdir`). When the mirror (`local_root`) is inside an ASE pipeline checkout (a folder above it holds `lib/aseConfig.py` and `config/schema.json`), each command compares them with that checkout's settings (its schema and study file, or `$ASE_CONFIG`) and, if any differs, prints once which, with both values. It only warns: asesync never reads the pipeline's settings, so it keeps working on its own (and will as a standalone tool). `ASESYNC_NO_PIPELINE_CHECK=1` turns the check off; a mirror outside a checkout is not checked.

### Throttled networks: `asesync speedtest`

Some networks throttle a fast transfer into Martinos: on the MGB Wi-Fi (2026-12-09), a download at several MB/s ran for about 40 MB, then all traffic between the laptop and every Martinos host (guasha, mlsc) fell to about 80 kB/s, uploads included, while the internet stayed fast. The throttle released after about 2 minutes of quiet. A transfer capped at 1 MiB/s (`rsync_extra=--bwlimit=1m`) ran steadily, about 12 times faster than uncapped.

```bash
asesync speedtest            # find the highest rate that is not throttled (a few minutes)
asesync speedtest --write    # and put it in the config (rsync_extra=--bwlimit=...)
```

Run it on each new network (a cable, home VPN, another Wi-Fi). It pulls zeros over ssh (nothing is written) at 0.5, 1, 2, 4, 8, 16, 32 MiB/s, 30 s each, and stops at the first rate not held (at least 80% of the target over the last third of the step): throttled if it collapsed below 30%, limited if the connection simply didn't reach it. After a throttle it waits 150 s, tries the midpoint between the last good rate and the throttled one, and waits again before finishing, so the next pull starts unthrottled. The result: a cap at the highest rate held, or no cap only if every rate was held (with `--write`, any `--bwlimit` is then removed). If even the first rate is not held the result is inconclusive and the config is left alone. `--rates`, `--seconds` and `--cooldown` change the protocol. It takes the mirror lock, so it refuses to run while a pull is running (the pull would skew the numbers).

Login to guasha uses your ssh key, with no Duo or password prompt. If that changes, ssh connection sharing lets one login cover every command for a few hours:

```
Host guasha
    ControlMaster auto
    ControlPath ~/.ssh/cm-%r@%h:%p
    ControlPersist 4h
```

## Safety rules

These are built in and cannot be configured.

1. **One way only.** Nothing is copied to the cluster or deleted there.
2. **Your files stay unless you ask.** `asesync` removes only placeholders, links and empty folders it made. Downloaded files gone from the cluster are kept as orphaned. Only `--prune` and `--exact` delete local files, after listing them and asking.
3. **No overwriting local edits.** A downloaded file whose size or time differs from the record is skipped by `asepull` unless `--force` is given, and refused by `asefree`.
4. **Git-ignored location required.** If `local_root` is inside a git repo but not ignored, every command stops. The repo ignores `/mirror/`.
5. **No half files.** rsync writes into a temp folder outside the mirror (`~/Library/Caches/asesync/<id>/tmp` on a Mac, `~/.cache/asesync` on Linux; `ASESYNC_TMP` overrides; `.asesync/tmp` only if that is on another disk) and moves a file into place only when complete. The temp folder must not be inside Dropbox: Dropbox uploads the temp file and then undoes rsync's move, so the download vanishes from its path about 30 s later. Files are recorded only after they arrive whole.
6. **One run at a time.** A lock stops two commands from changing the mirror at once (`asestatus` only reads, so it does not wait).

If the remote root or an included folder is missing (e.g. the file system is not mounted), `asesync` stops without changing anything. If a listing reports errors (e.g. an unreadable folder), nothing is removed in that run.

## Dropbox

The mirror is inside `ASE_Code`, so Dropbox syncs it. Pulled files upload to Dropbox, and other computers linked to this Dropbox, including collaborators' if they share `ASE_Code`, receive the mirror too, unless they set `mirror/` to online-only. Run `asesync` from one Mac only: the bookkeeping in `.asesync/` belongs to the Mac that runs it. On other computers, placeholders are plain empty files.

## Local working copy: aselocal

For building and quick tests on the laptop, one test subject (bch046) is kept downloaded and a disposable copy of it is rebuilt for every run. Real runs and formal analysis always go through the cluster.

```bash
aselocal setup                                   # once: download the test subject into the mirror (bch046: 3.5 GB, ~15 min)
aselocal run aseFit.sh --singleSubjID bch046_250816 --tag local-x [...]
aselocal run asePreProcess.sh --singleSubjID bch046_250816 [...]
aselocal run --keep aseFit.sh ...                # don't rebuild: fit on the outputs of the previous run
aselocal run aseSweep.sh --spec calibration/sweeps/example-local.json
aselocal path                                    # the copy's subjects folder, for MATLAB tests (--allSubjDir)
aselocal status | refresh | reset | clean
```

- **Downloads live in the mirror.** `setup` pulls the test subject's whole tree except `session_ase/fits` (the session, raw DICOMs, `session_afni_nortc` and `fsrecon` through their links into `o2co2_ase`), plus the files of the subjects folder the settings name (`paths.dataList`, `paths.covTable`, `paths.segLUTs`). The mirror stays the one local store of cluster data.
- **Checked against the cluster before every run.** `run` lists the subject on the cluster and re-downloads what changed (and any placeholder). If the cluster can't be reached it says so and uses the mirror as it is; it refuses if a needed file was never downloaded. `--offline` skips the check.
- **The working copy** (`local_work_root`, default `~/ase_local`; `ASE_LOCAL` overrides) has the cluster's layout and is rebuilt from the mirror for each run with APFS clones: as fast as links and no extra disk space, but a write changes only the clone, never the mirror. So each run starts clean and the previous run's outputs are discarded; nothing there is kept. Its `datalist_ase` lists only the test subjects.
- **Pipeline settings:** scripts get `--config <root>/ase_config.local.json`: the merged settings (`config/schema.json` and the study file) with the cluster root replaced by the working copy's root (`allSubjDir`, `segLUTs`, templates). Pass your own `--config` to override.
- **Safety:** the working copy must be outside the mirror and outside any git repo, and `aselocal` only deletes a folder it made (marked by its `.aselocal` file). It is outside Dropbox by default, so sync can't interfere with runs.
- **Settings** (asesync config, see Settings): `local_work_root`, `local_subjects`, `local_skip`.
- **Example sweeps** `calibration/sweeps/example*-local.json` are the local smoke tests of the sweep machinery.

Anything worth keeping goes to the cluster or into a git-tracked folder, not here. (This replaces `testData/`, removed 2026-12-08.)

## Planned: a standalone mirroring tool (not started)

Agreed 2026-12-09, to be done after the `cleanup` branch is merged. The mirroring core moves into its own public repo, as a general one-way placeholder mirror of any Linux host over ssh, so it can also serve the 47T and 94T scanners. ASE_Code then uses it as a dependency.

**What moves and what stays.** About three quarters of `asesync.py` is already generic and moves: placeholders and their attributes, the `.asesync/` bookkeeping, listing and reconciling, `pull`, `free`, `status`, `--prune`/`--exact`, links, globs, the lock, the git-ignore check, the config machinery and `speedtest`. The ASE-specific parts don't move:

- **Shortcuts are dropped** (`latest [tag]`, `--maps`, `--sweep`, `preproc`, `--all`), with the settings that only serve them (`subjects_dir` and bare subject names, `ase_subdir`, `fits_subdir`, `preproc_set`). The usual way of working is to browse the placeholders and pull files by path, which needs none of them. If "newest folder matching a pattern" is ever missed, a generic `--newest` on pulls covers it.
- **`aselocal` stays in ASE_Code.** Its generic step (clone a subset of a mirror into a disposable working copy) could become a core command; rewriting `ase_config.json`, trimming `datalist_ase` and running pipeline scripts stay here as a thin layer on the package's API.

**Design changes in the new repo:**

- **One config per mirror** instead of one per user. Each mirror holds its own settings (host, remote root, includes), and commands find them by walking up from the path given, as git finds its repo. Several mirrors (this cluster, 47T, 94T) then work side by side with no profile flags. Per-user settings (rsync path, defaults) stay in `~/.config`. A transfer cap belongs to a network and host, so `speedtest --write` writes it into the mirror's config.
- **Generic defaults.** A public repo carries no lab specifics: no host names, cluster paths or user names in defaults, docs or tests. Each mirror's config supplies them; the ASE settings live in ASE_Code (or its setup notes).
- **Packaging:** standard library only, as now; installable with `pip`/`pipx` with the commands as entry points, replacing `install.sh`. Commands get a neutral name.
- **Throttle-aware pulls.** A cap alone only delays the MGB Wi-Fi throttle: at 1 MiB/s it still tripped after about 1.4 GB / 38 min of near-continuous transfer, and it released after about 3 minutes idle, as after a burst (2026-12-09). So every pull (and `aselocal setup`) watches itself and waits the throttle out:
  1. *Cap per network.* Caps are stored per network, keyed by the router's address and the interface (the Wi-Fi name needs location permission on recent macOS). On an unknown network, `speedtest` runs before the first large pull (or asks); a known network reuses its cap. `speedtest` can always be rerun by hand.
  2. *Monitor.* Read rsync's progress; a speed under about 30% of the cap for about 30 s counts as a drop. The window matters: runs of small files legitimately go at 40–60% of the cap.
  3. *Confirm.* Stop rsync and send a 2 MB probe. Slow: throttled, so probe every ~45 s until one is fast, then resume. Fast: not the throttle (e.g. an rsync left stalled by a Wi-Fi drop, also seen 2026-12-09), so resume at once.
  4. *Resume.* Rerun the pull; completed files are recorded and skipped. Keep partial files (`--partial-dir` in the temp folder) so a large file continues instead of restarting.
  5. *Limits and log.* Give up after a set number of trips or when no probe succeeds within a maximum wait (e.g. 15 min), saying so; finished files are kept. Log each trip (time, data since the last resume, time to release), which over time shows per network whether the limit counts data or active time. Optionally lower the cap a step if trips recur.
  6. *Scope.* Built into pulls, on by default, with a flag to turn it off.
- **Existing mirrors carry over:** keep the `.asesync/` file formats and the `user.asesync` attribute (or migrate them once), so `mirror/` isn't downloaded again.

**Requirements to state in the new repo:** the remote needs ssh key login, rsync 3.x and GNU `find` (listings use `find -printf`); the local side is macOS (extended attributes, Finder tags, APFS clones). For scanner consoles: keep `include` narrow and a `--bwlimit` cap so listings and pulls don't load the console during acquisitions, and agree on use with whoever runs the scanners. The tool never writes to the remote.

**Follow-up in ASE_Code once it exists:** depend on the package, reduce `tools/asesync/` to the `aselocal` layer, move this mirror's settings into its own config, and update `CLAUDE.md` and this page.

## For Claude

Search tools skip git-ignored files by default, so the mirror doesn't flood searches. Any mirror path can still be opened directly. Before reading a file under `mirror/`, check whether it is a placeholder (0 bytes, `xattr -p user.asesync` succeeds), and if so run `asepull <path>`. Local builds and tests run in the aselocal working copy (`aselocal run ...`), never in `mirror/` or the repo; delete test outputs you made, and keep nothing there.
