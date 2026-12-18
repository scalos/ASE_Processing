#!/usr/bin/env python3
"""hemolocal: a disposable local working copy of test subjects, built from the asesync mirror.

Local builds and quick tests run here; real runs and formal analysis go through the cluster.

  hemolocal setup   [--dry-run]           download each test subject's files into the mirror (once)
  hemolocal run     [--keep] [--offline] <script> [args...]
                                         refresh, rebuild the working copy, run a pipeline script on it
  hemolocal refresh [--offline]           re-download what the cluster changed; download placeholders
  hemolocal reset                         rebuild the working copy from the mirror (outputs are discarded)
  hemolocal path                          print the working copy's subjects folder (--allSubjDir)
  hemolocal status                        what the mirror still lacks; whether a working copy exists
  hemolocal clean                         delete the working copy

How it works. The data are downloaded once, into the mirror (asepull), and kept there: the mirror stays
the one local store of cluster data, checked against the cluster before every run. The working copy
(local_work_root, default ~/hemo_local; HEMO_LOCAL overrides) has the cluster's layout and is rebuilt from
the mirror with APFS clones: as fast as links and no extra disk space, but a write only changes the
clone, never the mirror. Each run starts from a fresh copy, so earlier outputs are discarded; --keep
skips the rebuild, to chain stages (preprocess, then fit). Nothing in the working copy is kept.

Settings (asesync config): local_work_root, local_subjects (space-separated test sessions: source IDs such
as bch046_250816, or sub-<s>_ses-<t>), local_skip (subfolders of a session's derivatives folder not copied,
e.g. ase/fits). A test session's copy: its raw BIDS folder, its derivatives folder (allSubjDir/sub-<s>/ses-<t>)
and recon link, the subject's sessions.tsv, its conversion record and the dataset's tables. Pipeline scripts get --config <root>/ase_config.local.json:
the merged settings (lib/hemoConfig.py: config/schema.json and the study file) with the cluster root
replaced by the working copy's root. Full description:
docs/asesync.md (Local working copy).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))   # hemoConfig
import asesync as A  # noqa: E402
import hemoConfig as C  # noqa: E402

MARKER = ".hemolocal"
OLD_MARKER = ".aselocal"          # working copies made before the rename (2026-12-18): taken over


def session_of(name: str) -> tuple[str, str]:
    """(subject, session) BIDS labels of a test session: sub-<s>_ses-<t>, or a source ID (convert.idPattern)."""
    import re
    m = re.match(r"^sub-([A-Za-z0-9]+)_ses-([A-Za-z0-9]+)$", name)
    if m:
        return m.group(1), m.group(2)
    m = re.match(C.load()["convert"]["idPattern"], name)
    if not m:
        raise A.AseError(f"local_subjects: {name} is neither sub-<s>_ses-<t> nor a source ID (convert.idPattern)")
    lab = lambda x: re.sub(r"[^A-Za-z0-9]", "", x)       # noqa: E731
    return lab(m.group("subject")), lab(m.group("session"))


def layout(m: "A.Mirror", subjs: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Mirror-relative (session roots, optional roots, shared files) of the test sessions. Roots: each
    session's raw BIDS folder; optional (made by the pipeline, may not exist yet): its derivatives folder
    and recon link; shared: the tables and dataset descriptions the stages read, the subject's sessions.tsv,
    the conversion record, and the settings' files under the mirror (segmentation LUTs, the conversion's seed
    list and covariate table)."""
    p = C.load()["paths"]
    sd = subjdir(m)
    bids = m.remote_to_rel(os.path.normpath(p["bidsRoot"])) if p["bidsRoot"] else None
    if bids is None:
        raise A.AseError(f"the pipeline's paths.bidsRoot {p['bidsRoot']} is not under the mirror's remote_root")
    j = lambda *x: "/".join(y for y in x if y)           # noqa: E731
    roots, optional, shared = [], [], []
    for s in subjs:
        sub, ses = session_of(s)
        roots.append(j(bids, f"sub-{sub}", f"ses-{ses}"))
        optional += [j(sd, f"sub-{sub}", f"ses-{ses}"), j(bids, "derivatives", "freesurfer", f"sub-{sub}_ses-{ses}")]
        shared += [j(bids, f"sub-{sub}", f"sub-{sub}_sessions.tsv"),
                   j(bids, "sourcedata", f"sub-{sub}", f"ses-{ses}", "convert.json")]
    shared += [j(bids, f) for f in ("dataset_description.json", "participants.tsv", "participants.json", "sessions.json")]
    shared += [j(sd, "dataset_description.json"), j(bids, "derivatives", "freesurfer", "dataset_description.json")]
    c = C.load()["convert"]
    for f in p["segLUTs"].split(",") + [c["seedList"], c["covTable"]]:
        r = m.remote_to_rel(os.path.normpath(f)) if f else None
        if r:
            shared.append(r)
    return roots, optional, list(dict.fromkeys(shared))


REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


# ---------------------------------------------------------------- settings and safety

def subjdir(m: A.Mirror) -> str:
    """The subjects folder relative to the mirror root: the pipeline's paths.allSubjDir, which must be
    under the mirror's remote_root ("" when it is the root itself)."""
    asd = C.load()["paths"]["allSubjDir"]
    rel = m.remote_to_rel(asd)
    if rel is None:
        raise A.AseError(f"the pipeline's paths.allSubjDir {asd} is not under the mirror's remote_root {m.rroot}")
    return rel


def work_root(cfg: dict) -> str:
    r = os.environ.get("HEMO_LOCAL") or cfg["local_work_root"]
    return os.path.realpath(os.path.expanduser(r))


def subjects(cfg: dict) -> list[str]:
    s = cfg["local_subjects"].split()
    if not s:
        raise A.AseError("no local_subjects set in the asesync config")
    return s


def check_root(m: A.Mirror, root: str, create: bool) -> None:
    """The working copy is deleted and rebuilt, so its root must be a folder hemolocal made: never the
    mirror, a git work tree, or a folder with other contents."""
    home = os.path.realpath(os.path.expanduser("~"))
    if root in ("/", home) or os.path.dirname(root) == "/":
        raise A.AseError(f"local_work_root {root} is too broad: use a dedicated folder such as ~/hemo_local")
    if A.under(root, m.root) or A.under(m.root, root):
        raise A.AseError(f"local_work_root {root} overlaps the mirror {m.root}: they must be separate")
    head = root
    while not os.path.isdir(head):
        head = os.path.dirname(head)
    r = subprocess.run(["git", "-C", head, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode == 0:
        raise A.AseError(f"local_work_root {root} is inside the git repo {r.stdout.strip()}: put it outside")
    marker = os.path.join(root, MARKER)
    if os.path.exists(os.path.join(root, OLD_MARKER)) and not os.path.exists(marker):
        os.rename(os.path.join(root, OLD_MARKER), marker)
    if os.path.exists(marker):
        return
    if os.path.isdir(root) and os.listdir(root):
        raise A.AseError(f"{root} exists and was not made by hemolocal (no {MARKER} file): "
                         "choose an empty or new folder for local_work_root")
    if create:
        os.makedirs(root, exist_ok=True)
        with open(marker, "w") as f:
            f.write("hemolocal working copy (tools/asesync/hemolocal.py): everything here is disposable "
                    "and rebuilt from the asesync mirror. Keep nothing here.\n")


# ---------------------------------------------------------------- what a test subject needs

def wanted(m: A.Mirror, cfg: dict, subjs: list[str], offline: bool) -> list[str]:
    """Mirror-relative files of the test sessions (following links, e.g. into o2co2_ase), without the
    skipped subfolders of their derivatives folders, plus the shared files. Lists the cluster first unless
    offline (then the last listing is used)."""
    roots, optional, shared = layout(m, subjs)
    if offline:
        files, unlisted = [], set()
        for r in roots + optional + shared:
            if r in m.index:
                files += A.expand_entry(m, r, unlisted)
    else:
        files, missing = A.resolve_paths(m, roots + optional + shared)
        gone = [x for x in missing if x in roots]
        if gone:
            raise A.AseError(f"not found on the cluster: {', '.join(gone)}")
    skip = [r + "/" + s.strip("/") for r in optional for s in cfg["local_skip"].split()]
    return [f for f in dict.fromkeys(files) if not any(A.under(f, s) for s in skip)]


def refresh(m: A.Mirror, cfg: dict, offline: bool, quiet: bool) -> int:
    """Download the test subjects' placeholders and every file the cluster changed since download."""
    if not offline:
        try:
            files = wanted(m, cfg, subjects(cfg), offline=False)
        except A.AseError as ex:
            print(f"hemolocal: cannot reach the cluster ({ex}); using the mirror as it is", file=sys.stderr)
            offline = True
    if offline:
        files = wanted(m, cfg, subjects(cfg), offline=True)
        holes = [f for f in files if A.is_placeholder(m.path(f)) or not os.path.lexists(m.path(f))]
        if holes:
            print(f"hemolocal: {len(holes)} file(s) not downloaded and the cluster was not checked; "
                  "run hemolocal setup when it can be reached", file=sys.stderr)
        return 0
    res = m.pull(files)                            # says what it downloads, if anything
    if not quiet or res.get("rc") is not None or res["edited"] or res["conflicts"] or res["adopted"]:
        A.report_pull(m, res)
    m.save()
    if res.get("rc") is not None:
        m.log(f"hemolocal refresh: {len(res['done'])} files, {A.human(res['bytes'])}")
    return 1 if (res["failed"] or res["interrupted"]) else 0


# ---------------------------------------------------------------- the working copy

_libc = None


def clone(src: str, dst: str) -> None:
    """APFS clone (copy-on-write); a plain copy where cloning is not possible."""
    global _libc
    if sys.platform == "darwin":
        if _libc is None:
            _libc = ctypes.CDLL(None, use_errno=True)
        if _libc.clonefile(os.fsencode(src), os.fsencode(dst), 0) == 0:
            return
    shutil.copy2(src, dst)


def build(m: A.Mirror, cfg: dict, root: str) -> dict:
    """Rebuild the working copy: every test subject's tree (without the skipped subfolders) with its
    links kept relative, the folders those links point to, and the shared files. Returns counts."""
    for name in os.listdir(root):
        if name != MARKER:
            p = os.path.join(root, name)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    subjs = subjects(cfg)
    sdr = subjdir(m)
    roots, optional, shared = layout(m, subjs)
    skip = {r + "/" + k.strip("/") for r in optional for k in cfg["local_skip"].split()}
    queue = roots + [r for r in optional + shared if os.path.lexists(m.path(r))]
    done, n = set(), {"files": 0, "links": 0, "placeholders": []}

    def copy_entry(rel: str) -> None:
        if rel in done or any(A.under(rel, s) for s in skip):
            return
        done.add(rel)
        src, dst = m.path(rel), os.path.join(root, rel)
        if os.path.islink(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            t = os.readlink(src)
            os.symlink(t, dst)
            n["links"] += 1
            tgt = os.path.normpath(os.path.join(os.path.dirname(rel), t)) if not os.path.isabs(t) else None
            if tgt and not tgt.startswith(".."):
                queue.append(tgt)
        elif os.path.isdir(src):
            os.makedirs(dst, exist_ok=True)
            for name in sorted(os.listdir(src)):
                if name != ".DS_Store":
                    copy_entry(rel + "/" + name)
        elif os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if A.is_placeholder(src):
                n["placeholders"].append(rel)
            clone(src, dst)
            for x in (A.XATTR, A.TAG_XATTR):       # a working-copy file is just a file
                A.rmx(dst, x)
            n["files"] += 1

    while queue:
        copy_entry(queue.pop(0))
    os.makedirs(os.path.join(root, sdr) if sdr else root, exist_ok=True)
    write_config(m, root)
    return n


def write_config(m: A.Mirror, root: str) -> str:
    """The merged settings with the cluster root replaced by the working copy's root."""
    rr = m.rroot.rstrip("/")

    def local(v):
        if isinstance(v, str):
            return root + v[len(rr):] if v == rr or v.startswith(rr + "/") else v
        if isinstance(v, dict):
            return {k: local(x) for k, x in v.items()}
        if isinstance(v, list):
            return [local(x) for x in v]
        return v
    cfg = local(C.load())
    out = os.path.join(root, "ase_config.local.json")
    with open(out, "w") as f:
        json.dump(cfg, f, indent=2)
    return out


def report_build(n: dict, root: str) -> int:
    if n["placeholders"]:
        print(f"hemolocal: {len(n['placeholders'])} file(s) in the working copy are placeholders (not "
              "downloaded); run hemolocal setup. First few:", file=sys.stderr)
        for r in n["placeholders"][:5]:
            print("  " + r, file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------- commands

def find_script(name: str) -> str:
    if os.path.exists(name):
        return name
    p = os.path.join(REPO, "bin", name)
    if os.path.exists(p):
        return p
    raise A.AseError(f"{name}: no such script (looked here and in bin/)")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="hemolocal", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="download the test subjects into the mirror (once; then refresh)")
    s.add_argument("--dry-run", action="store_true", help="show the download size only")
    s = sub.add_parser("refresh", help="re-download what the cluster changed; download placeholders")
    s.add_argument("--offline", action="store_true", help="do not contact the cluster")
    sub.add_parser("reset", help="rebuild the working copy from the mirror (discards outputs)")
    s = sub.add_parser("run", help="refresh, rebuild, then run a pipeline script on the working copy")
    s.add_argument("--keep", action="store_true", help="do not rebuild: keep earlier outputs (chaining)")
    s.add_argument("--offline", action="store_true", help="do not contact the cluster")
    s.add_argument("script", help="e.g. aseFit.sh (looked up in bin/)")
    s.add_argument("args", nargs=argparse.REMAINDER)
    sub.add_parser("path", help="print the working copy's subjects folder")
    sub.add_parser("status", help="what the mirror lacks for the test subjects; the working copy")
    sub.add_parser("clean", help="delete the working copy")
    a = p.parse_args(argv)
    try:
        cfg = A.load_config()
        m = A.Mirror(cfg, dry=getattr(a, "dry_run", False))
        m.open(lock=a.cmd in ("setup", "refresh", "run"))
        root = work_root(cfg)
        if a.cmd == "path":
            check_root(m, root, create=False)
            sd = subjdir(m)
            print(os.path.join(root, sd) if sd else root)
            return 0
        if a.cmd == "setup":
            print(f"Test subjects: {' '.join(subjects(cfg))}; mirror: {m.root}")
            return refresh(m, cfg, offline=False, quiet=False)
        if a.cmd == "refresh":
            return refresh(m, cfg, offline=a.offline, quiet=False)
        if a.cmd == "status":
            files = wanted(m, cfg, subjects(cfg), offline=True)
            ph = sum(1 for f in files if A.is_placeholder(m.path(f)) or not os.path.lexists(m.path(f)))
            print(f"Test subjects: {' '.join(subjects(cfg))}: {len(files)} files, {ph} not downloaded "
                  f"(last cluster listing; hemolocal refresh checks it again)")
            built = os.path.exists(os.path.join(root, "ase_config.local.json"))
            print(f"Working copy: {root} ({'built' if built else 'not built'})")
            return 0
        if a.cmd == "clean":
            check_root(m, root, create=False)
            if os.path.isdir(root):
                shutil.rmtree(root)
            print(f"Deleted {root}")
            return 0
        check_root(m, root, create=True)
        if a.cmd == "reset":
            n = build(m, cfg, root)
            print(f"Working copy rebuilt: {root} ({n['files']} files, {n['links']} links)")
            return report_build(n, root)
        # run
        script = find_script(a.script)
        if refresh(m, cfg, offline=a.offline, quiet=True):
            return 1
        cfgFile = os.path.join(root, "ase_config.local.json")
        if not a.keep or not os.path.exists(cfgFile):
            n = build(m, cfg, root)
            if report_build(n, root):
                return 1
        else:
            write_config(m, root)
        if m.lockf is not None:                    # the script may run for a long time: free the mirror
            m.lockf.close()
            m.lockf = None
        args = list(a.args)
        if "--config" not in args:
            args = ["--config", cfgFile] + args
        print(f"hemolocal: {os.path.basename(script)} on {root}", file=sys.stderr)
        return subprocess.call(["bash", script] + args)
    except A.AseError as ex:
        print(f"hemolocal: {ex}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
