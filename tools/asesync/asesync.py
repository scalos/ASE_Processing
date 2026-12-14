#!/usr/bin/env python3
"""asesync: a one-way local mirror of the cluster's data tree.

Commands (run through tools/asesync/asesync.sh, installed as asesync, asepull, asestatus, asefree):
  sync   [subtree] [--dry-run]          list the cluster, keep placeholders current, auto-pull review files
         [--prune | --exact] [--yes]    also delete orphans / make the mirror match the cluster exactly
  pull   <path or glob>... | shortcuts   download files or folders
  status [path] [--stale] [--list KIND]  what is placeholder, downloaded, stale, orphaned
  free   <path>... [--dry-run]           turn downloaded files back into placeholders
  speedtest [--write]                    find the highest transfer rate the network allows unthrottled

Every cluster file has a local copy under the same relative path: a 0-byte placeholder (gray
Finder tag, extended attribute user.asesync = "<size>\t<mtime>", the cluster's modification time)
until it is downloaded. The bookkeeping in <local_root>/.asesync decides what is real:
  index.tsv  the last cluster listing: type, size, mtime, path, link target
  state.tsv  one row per downloaded file: path, size, mtime (the cluster's, at download)
  log, lock, speed, tmp/

Nothing is ever copied to the cluster or deleted there. Full description: docs/asesync.md.
Written for Python 3.9+ with the standard library only.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import errno
import fcntl
import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime

INDEX_HEADER = "# asesync index v1: type\tsize\tmtime\tpath\tlink"
STATE_HEADER = "# asesync state v1: path\tsize\tmtime"
XATTR = "user.asesync"
TAG_XATTR = "com.apple.metadata:_kMDItemUserTags"
GRAY_TAG = plistlib.dumps(["Gray\n1"], fmt=plistlib.FMT_BINARY)
DEFAULT_SPEED = 10e6        # bytes/s, used until a pull has been measured
RUN_RE = re.compile(r"^(\d{8}_\d{6})(?:_(.+))?$")   # fits/<timestamp>[_<tag>]

# Every setting, its default and its comment: the one list. install.sh (through `asesync.py config`)
# writes all of them into the user's config, so the config shows and sets every value in one place.
SETTINGS = [
    ("Cluster", [
        ("host", "guasha", "ssh alias from ~/.ssh/config"),
        ("remote_root", "/autofs/space/guasha_004/users/crbc/yen", "cluster data root"),
        ("include", "ase o2co2_ase", "folders of remote_root to mirror (ase links into o2co2_ase); empty: all"),
        ("subjects_dir", "ase", "subject folders; a bare path like bch046 means ase/bch046"),
        ("remote_aliases", "", "other spellings of remote_root accepted in pasted paths"),
        ("ase_subdir", "session_ase", "a subject's ASE session folder"),
        ("fits_subdir", "fits", "fit runs inside ase_subdir"),
    ]),
    ("Mirror", [
        ("local_root", "", "the mirror; must be git-ignored (install.sh sets <repo>/mirror)"),
        ("auto_pull_types", "json csv tsv txt 1D png log md mat", "downloaded by asesync when under the cap"),
        ("auto_pull_max_mb", "5", "size cap for auto_pull_types"),
        ("preproc_set", "ase_base_al.nii.gz anat_fs_brain.nii.gz ase_brain_mask.nii.gz motion_report.png",
         "files of asepull <subject> preproc"),
    ]),
    ("Transfer", [
        ("ssh_cmd", "ssh", "ssh command"),
        ("rsync", "", "empty: Homebrew rsync, then rsync on PATH (must be 3.x)"),
        ("rsync_extra", "", "extra rsync options, e.g. --bwlimit=20m"),
        ("remote_rsync", "rsync", "rsync on the cluster"),
        ("remote_find", "find", "find on the cluster; must be GNU find (-printf)"),
    ]),
    ("aselocal: disposable working copy of test subjects (docs/asesync.md, Local working copy)", [
        ("local_work_root", "~/ase_local", "outside the mirror and any git repo; ASE_LOCAL overrides"),
        ("local_subjects", "bch046_250816", "test subjects (space-separated)"),
        ("local_skip", "session_ase/fits", "subject subfolders not copied"),
    ]),
]
DEFAULTS = {k: v for _, items in SETTINGS for k, v, _ in items}


class AseError(Exception):
    pass


# ---------------------------------------------------------------- small helpers

def human(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000.0
    return f"{n:.1f} TB"


def human_time(s: float) -> str:
    if s < 60:
        return f"{max(1, round(s))} s"
    if s < 3600:
        return f"{round(s / 60)} min"
    return f"{s / 3600:.1f} h"


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


_UNESC = {"\\\\": "\\", "\\t": "\t", "\\n": "\n"}


def unesc(s: str) -> str:
    return re.sub(r"\\[\\tn]", lambda m: _UNESC[m.group(0)], s)


def under(rel: str, prefix: str) -> bool:
    return prefix == "" or rel == prefix or rel.startswith(prefix + "/")


def isec(mtime: str | float) -> int:
    return int(float(mtime))


def has_glob(s: str) -> bool:
    return any(c in s for c in "*?[")


def glob_regex(pat: str):
    """Shell-style glob over relative paths: * and ? stay within one component, ** spans any."""
    def comp(p: str) -> str:
        out, i = "", 0
        while i < len(p):
            c = p[i]
            if c == "*":
                out += "[^/]*"
            elif c == "?":
                out += "[^/]"
            elif c == "[":
                j = p.find("]", i + 2 if p[i + 1:i + 2] in ("!", "^") else i + 1)
                if j < 0:
                    out += re.escape(c)
                else:
                    body = p[i + 1:j]
                    if body[:1] in ("!", "^"):
                        body = "^" + body[1:]
                    out += "[" + body.replace("\\", "\\\\") + "]"
                    i = j
            else:
                out += re.escape(c)
            i += 1
        return out

    parts = pat.split("/")
    rx = ""
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        if p == "**":
            rx += ".*" if last else "(?:.*/)?"
        else:
            rx += comp(p) + ("" if last else "/")
    return re.compile(rx + r"\Z", re.S)


def literal_prefix(pat: str) -> str:
    """The components of a glob before the first one with a wildcard."""
    out = []
    for p in pat.split("/"):
        if has_glob(p):
            break
        out.append(p)
    return "/".join(out)


# ---------------------------------------------------------------- extended attributes

_libc = None
ENOATTR = getattr(errno, "ENOATTR", 93)


def _lib():
    global _libc
    if _libc is None:
        lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        lib.setxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                                 ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
        lib.setxattr.restype = ctypes.c_int
        lib.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                                 ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
        lib.getxattr.restype = ctypes.c_ssize_t
        lib.removexattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
        lib.removexattr.restype = ctypes.c_int
        _libc = lib
    return _libc


XATTR_NOFOLLOW = 1


def setx(path: str, name: str, value: bytes) -> None:
    if sys.platform != "darwin":
        os.setxattr(path, name, value, follow_symlinks=False)
        return
    if _lib().setxattr(os.fsencode(path), name.encode(), value, len(value), 0, XATTR_NOFOLLOW) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), path)


def getx(path: str, name: str) -> bytes | None:
    if sys.platform != "darwin":
        try:
            return os.getxattr(path, name, follow_symlinks=False)
        except OSError:
            return None
    buf = ctypes.create_string_buffer(1024)
    n = _lib().getxattr(os.fsencode(path), name.encode(), buf, 1024, 0, XATTR_NOFOLLOW)
    return None if n < 0 else buf.raw[:n]


def rmx(path: str, name: str) -> None:
    if sys.platform != "darwin":
        try:
            os.removexattr(path, name, follow_symlinks=False)
        except OSError:
            pass
        return
    _lib().removexattr(os.fsencode(path), name.encode(), XATTR_NOFOLLOW)


def is_placeholder(path: str) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == 0 and getx(path, XATTR) is not None


def make_placeholder(path: str, size: int, mtime: str) -> None:
    with open(path, "wb"):
        pass
    setx(path, XATTR, f"{size}\t{mtime}".encode())
    try:
        setx(path, TAG_XATTR, GRAY_TAG)
    except OSError:
        pass
    t = float(mtime)
    os.utime(path, (t, t), follow_symlinks=False)


def unmark(path: str) -> None:
    rmx(path, XATTR)
    rmx(path, TAG_XATTR)


# ---------------------------------------------------------------- config

def config_path() -> str:
    return os.environ.get("ASESYNC_CONFIG") or os.path.expanduser("~/.config/asesync/config")


def load_config() -> dict:
    path = config_path()
    if not os.path.exists(path):
        raise AseError(f"no config at {path}: run tools/asesync/install.sh, or see docs/asesync.md")
    cfg, seen = dict(DEFAULTS), set()
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = re.sub(r"(^|\s)#.*$", "", line).strip()
            if not line:
                continue
            if "=" not in line:
                raise AseError(f"{path}:{n}: expected key=value")
            k, v = (s.strip() for s in line.split("=", 1))
            if k not in DEFAULTS:
                raise AseError(f"{path}:{n}: unknown setting '{k}' (known: {', '.join(DEFAULTS)})")
            cfg[k] = v
            seen.add(k)
    missing = [k for k in DEFAULTS if k not in seen]
    if missing:
        print(f"asesync: {path} lacks {', '.join(missing)} (defaults used): run tools/asesync/install.sh "
              "to add them", file=sys.stderr)
    if not cfg["local_root"]:
        raise AseError(f"{path}: local_root is not set")
    cfg["local_root"] = os.path.realpath(os.path.expanduser(cfg["local_root"]))
    cfg["remote_root"] = cfg["remote_root"].rstrip("/") or "/"
    pipeline_check(cfg)
    return cfg


# Settings asesync repeats from the ASE pipeline whose mirror it keeps: (asesync value, pipeline key).
PIPELINE_KEYS = (("subjects folder (remote_root/subjects_dir)", "paths.allSubjDir"),
                 ("ase_subdir", "session.aseSubjDir"),
                 ("fits_subdir", "session.fitsSubdir"))


_pipeline_checked = False               # once per command


def pipeline_repo(local_root: str) -> str | None:
    """The ASE pipeline repository holding the mirror: the nearest folder above local_root with
    lib/aseConfig.py and config/schema.json; None when the mirror is not inside one."""
    d = os.path.dirname(local_root)
    while d and d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "lib", "aseConfig.py")) and \
                os.path.isfile(os.path.join(d, "config", "schema.json")):
            return d
        d = os.path.dirname(d)
    return None


def pipeline_check(cfg: dict) -> list[str]:
    """When the mirror sits in an ASE pipeline repository, compare the settings asesync repeats with the
    pipeline's (its own lib/aseConfig.py: schema, study file or $ASE_CONFIG): warn, once, on stderr,
    with the values to set. asesync never reads them; ASESYNC_NO_PIPELINE_CHECK=1 turns this off.
    Returns the warnings."""
    global _pipeline_checked
    if os.environ.get("ASESYNC_NO_PIPELINE_CHECK") or _pipeline_checked:
        return []
    _pipeline_checked = True
    repo = pipeline_repo(cfg["local_root"])
    if repo is None:
        return []
    try:
        r = subprocess.run([sys.executable, os.path.join(repo, "lib", "aseConfig.py"), "resolve"],
                           capture_output=True, text=True, timeout=30)
        pc = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        pc = None
    if pc is None:
        return []                                  # the pipeline's own commands report its setting errors
    sub = cfg["subjects_dir"].strip("/")
    ours = {"paths.allSubjDir": cfg["remote_root"].rstrip("/") + ("/" + sub if sub else ""),
            "session.aseSubjDir": cfg["ase_subdir"].strip("/"),
            "session.fitsSubdir": cfg["fits_subdir"].strip("/")}
    out = []
    for label, key in PIPELINE_KEYS:
        sec, k = key.split(".")
        theirs = str((pc.get(sec) or {}).get(k) or "").rstrip("/")
        if theirs and ours[key] != theirs:
            out.append(f"  {label}: {ours[key]}  but the pipeline's {key} is {theirs}")
    if out:
        print(f"asesync: {config_path()} differs from the ASE pipeline settings in {repo}:\n" + "\n".join(out) +
              "\n  (set asesync's values to match; ASESYNC_NO_PIPELINE_CHECK=1 silences this)", file=sys.stderr)
    return out


def config_line(k: str, v: str, note: str) -> str:
    return f"{k}={v}".ljust(54) + f" # {note}\n"


def update_config(path: str, local_root: str) -> list[str]:
    """Write the config with every setting, or add the settings an existing one lacks: a commented-out
    line (# key=...) is replaced in place, the rest are appended under their section. Values already
    set are kept. Returns the keys added."""
    defaults = dict(DEFAULTS, local_root=local_root)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        out = ["# asesync settings (docs/asesync.md). Lines are key=value; # starts a comment.\n",
               "# Every setting is listed; tools/asesync/install.sh adds any a newer version brings.\n"]
        for title, items in SETTINGS:
            out.append(f"\n# {title}\n")
            out += [config_line(k, defaults[k], note) for k, _, note in items]
        with open(path, "w") as f:
            f.writelines(out)
        return list(DEFAULTS)
    with open(path) as f:
        lines = f.readlines()
    seen = set()
    for line in lines:
        m = re.match(r"\s*([A-Za-z_]\w*)\s*=", line)
        if m:
            seen.add(m.group(1))
    added = []
    for title, items in SETTINGS:
        appended = []
        for k, _, note in items:
            if k in seen:
                continue
            new = config_line(k, defaults[k], note)
            idx = next((i for i, l in enumerate(lines) if re.match(rf"\s*#\s*{k}\s*=", l)), None)
            if idx is None:
                appended.append(new)
            else:
                lines[idx] = new
            added.append(k)
        if appended:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines += [f"\n# {title}\n"] + appended
    if added:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.writelines(lines)
        os.replace(tmp, path)
    return added


def find_rsync(cfg: dict) -> str:
    if cfg["rsync"]:
        cands = [os.path.expanduser(cfg["rsync"])]
    else:
        dirs = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.homebrew/bin")]
        dirs += os.environ.get("PATH", "").split(os.pathsep)
        cands = [os.path.join(d, "rsync") for d in dict.fromkeys(dirs) if d]
    for c in cands:
        if c and os.path.exists(c):
            out = subprocess.run([c, "--version"], capture_output=True, text=True).stdout
            m = re.search(r"rsync\s+version\s+v?(\d+)", out)
            if m and int(m.group(1)) >= 3:
                return c
    raise AseError("rsync 3.x not found (the macOS rsync lacks --info=progress2): brew install rsync")


# ---------------------------------------------------------------- the mirror

class Mirror:
    def __init__(self, cfg: dict, dry: bool = False):
        self.cfg = cfg
        self.root = cfg["local_root"]
        self.meta = os.path.join(self.root, ".asesync")
        self.rroot = cfg["remote_root"]
        self.dry = dry
        self.lockf = None
        self.resolved: dict = {}
        self.index: dict[str, tuple] = {}   # rel -> (type, size, mtime, link)
        self.state: dict[str, tuple] = {}   # rel -> (size, mtime)
        self.include = cfg["include"].split()
        self.subjdir = cfg["subjects_dir"].strip("/")
        self.types = {t.lower().lstrip(".") for t in cfg["auto_pull_types"].split()}
        self.max_bytes = float(cfg["auto_pull_max_mb"]) * 1e6

    # ---- setup, lock, files
    def check_ignored(self) -> None:
        """Safety rule 4: a local_root inside a git work tree must be git-ignored."""
        head = self.root
        while not os.path.isdir(head):
            head = os.path.dirname(head)
        r = subprocess.run(["git", "-C", head, "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return
        top = os.path.realpath(r.stdout.strip())
        rel = os.path.relpath(self.root, top)
        if rel.startswith(".."):
            return
        r = subprocess.run(["git", "-C", top, "check-ignore", "-q", "--", rel + "/"],
                           capture_output=True)
        if r.returncode != 0:
            raise AseError(f"local_root {self.root} is inside the git repo {top} but not git-ignored: "
                           f"add '/{rel}/' to {top}/.gitignore so mirrored data can never be committed")

    def open(self, lock: bool = True) -> "Mirror":
        self.check_ignored()
        if lock and not self.dry:
            os.makedirs(self.meta, exist_ok=True)
            self.lockf = open(os.path.join(self.meta, "lock"), "a+")
            try:
                fcntl.flock(self.lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.lockf.seek(0)
                who = self.lockf.read().strip()
                raise AseError(f"another asesync command is running ({who or 'see .asesync/lock'})")
            self.lockf.seek(0)
            self.lockf.truncate()
            self.lockf.write(f"pid {os.getpid()}: {' '.join(sys.argv[1:])}\n")
            self.lockf.flush()
        self.load()
        return self

    def path(self, rel: str) -> str:
        return os.path.join(self.root, rel) if rel else self.root

    def load(self) -> None:
        p = os.path.join(self.meta, "index.tsv")
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="surrogateescape") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    t, s, m, r, l = line.rstrip("\n").split("\t")
                    self.index[unesc(r)] = (t, int(s), m, unesc(l))
        p = os.path.join(self.meta, "state.tsv")
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="surrogateescape") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    r, s, m = line.rstrip("\n").split("\t")
                    self.state[unesc(r)] = (int(s), m)

    def _write(self, name: str, header: str, rows) -> None:
        p = os.path.join(self.meta, name)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(header + "\n")
            for row in rows:
                f.write("\t".join(row) + "\n")
        os.replace(tmp, p)

    def save(self) -> None:
        if self.dry:
            return
        os.makedirs(self.meta, exist_ok=True)
        self._write("index.tsv", INDEX_HEADER,
                    ((t, str(s), m, esc(r), esc(l)) for r, (t, s, m, l) in sorted(self.index.items())))
        self._write("state.tsv", STATE_HEADER,
                    ((esc(r), str(s), m) for r, (s, m) in sorted(self.state.items())))

    def log(self, msg: str) -> None:
        if self.dry:
            return
        with open(os.path.join(self.meta, "log"), "a") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")

    # ---- path translation
    def remote_to_rel(self, p: str) -> str | None:
        for pre in [self.rroot] + self.cfg["remote_aliases"].split():
            pre = pre.rstrip("/")
            if p == pre:
                return ""
            if p.startswith(pre + "/"):
                rest = p[len(pre) + 1:].strip("/")
                return os.path.normpath(rest) if rest else ""
        return None

    def arg_to_rel(self, arg: str) -> str:
        """Mirror path (absolute or relative to the current folder), cluster path, or a path
        relative to the mirror root -> path relative to the mirror root (globs kept)."""
        r = self.remote_to_rel(arg)
        if r is not None:
            return self.check_included(r, arg)
        a = os.path.normpath(arg if os.path.isabs(arg) else os.path.join(os.getcwd(), arg))
        head, rest = a, []
        while not os.path.lexists(head) and head != os.path.dirname(head):
            head, tail = os.path.split(head)
            rest.insert(0, tail)
        real = os.path.join(os.path.realpath(head), *rest)
        if real == self.root:
            return ""
        if real.startswith(self.root + "/"):
            return self.check_included(real[len(self.root) + 1:], arg)
        if os.path.isabs(arg):
            raise AseError(f"{arg} is neither in the mirror ({self.root}) nor under {self.rroot}")
        rel = os.path.normpath(arg)
        if rel.startswith(".."):
            raise AseError(f"{arg} is outside the mirror")
        if rel == ".":
            return ""
        if self.include and self.subjdir and rel.split("/")[0] not in self.include:
            rel = f"{self.subjdir}/{rel}"       # bch046/... means <subjects_dir>/bch046/...
        return self.check_included(rel, arg)

    def check_included(self, rel: str, arg: str) -> str:
        if rel and self.include and rel.split("/")[0] not in self.include:
            raise AseError(f"{arg} is not in a mirrored folder (include = {' '.join(self.include)})")
        return rel

    def starts_for(self, rel: str) -> list[str]:
        """Listing start points for a mirror path: the included folders for the whole mirror."""
        return list(self.include) if rel == "" and self.include else [rel]

    def link_target_rel(self, rel: str, target: str) -> str | None:
        """Mirror-relative path a cluster symlink points to, or None if outside the remote root."""
        if os.path.isabs(target):
            return self.remote_to_rel(target)
        t = os.path.normpath(os.path.join(os.path.dirname(rel), target))
        return None if t.startswith("..") else ("" if t == "." else t)

    def local_link(self, rel: str, target: str) -> str:
        """The target to give the local symlink: relative, if it stays inside the mirror."""
        if os.path.isabs(target):
            t = self.remote_to_rel(target)
            if t is not None:
                return os.path.relpath(self.path(t), os.path.dirname(self.path(rel)))
        return target

    # ---- listing the cluster
    def list_remote(self, rels: list[str]) -> tuple[dict, dict]:
        """One ssh call lists every start point. Returns (entries rel -> tuple, status per start:
        'ok', 'missing' or 'error' (listing incomplete: removals are skipped))."""
        starts = []
        for r in dict.fromkeys(rels):
            starts.append(self.rroot + ("/" + r if r else ""))
        fmt = r"%y\0%s\0%T@\0%p\0%l\0"
        # A start whose parent folder runs through a link (ase/S/fsrecon/mri/x) is listed at its
        # real location (o2co2_ase/fsrecon/S/mri/x), if that is under the remote root.
        rq = shlex.quote(self.rroot)
        script = ("for p in " + " ".join(shlex.quote(s) for s in starts) + "; do "
                  "if [ -e \"$p\" ] || [ -L \"$p\" ]; then "
                  "q=\"$(readlink -f \"$(dirname \"$p\")\")/$(basename \"$p\")\"; "
                  "case \"$q\" in " + rq + "|" + rq + "/*) ;; *) q=\"$p\" ;; esac; "
                  "printf 'S\\000%s\\000%s\\000' \"$p\" \"$q\"; "
                  + shlex.quote(self.cfg["remote_find"]) + " \"$q\" -printf '" + fmt + "' || printf 'E\\000'; "
                  "else printf 'M\\000%s\\000' \"$p\"; fi; done")
        ssh = shlex.split(self.cfg["ssh_cmd"])
        if os.path.basename(ssh[0]) == "ssh":
            ssh = ssh + ["-C"]
        cmd = ssh + [self.cfg["host"], "/bin/sh -c " + shlex.quote(script)]
        t0 = time.time()
        r = subprocess.run(cmd, capture_output=True)
        toks = r.stdout.split(b"\0")
        if r.returncode == 255 or (not r.stdout and r.returncode != 0):
            raise AseError(f"could not list the cluster ({' '.join(cmd[:len(ssh) + 1])}): "
                           + os.fsdecode(r.stderr).strip()[-500:])
        entries: dict[str, tuple] = {}
        status: dict[str, str] = {}
        self.resolved = {}     # start as given -> where it was listed
        cur = None
        i = 0
        while i < len(toks) - 1:
            t = os.fsdecode(toks[i])
            if t == "S":
                given = self.remote_to_rel(os.fsdecode(toks[i + 1]))
                cur = self.remote_to_rel(os.fsdecode(toks[i + 2]))
                self.resolved[given] = cur
                status[cur] = "ok"
                i += 3
            elif t == "M":
                cur = self.remote_to_rel(os.fsdecode(toks[i + 1]))
                status[cur] = "missing"
                i += 2
            elif t == "E":
                status[cur] = "error"
                i += 1
            else:
                size, mt, p, link = (os.fsdecode(x) for x in toks[i + 1:i + 5])
                i += 5
                rel = self.remote_to_rel(p)
                if rel and t in ("f", "d", "l"):
                    entries[rel] = (t, int(size) if t == "f" else 0, mt, link if t == "l" else "")
        for s in starts:
            rel = self.remote_to_rel(s)
            if rel not in self.resolved:
                status.setdefault(rel, "error")
        if any(status.get(t) == "missing" for t in [""] + self.include):
            raise AseError(f"{self.rroot} or an included folder does not exist on {self.cfg['host']} "
                           "(is the file system mounted?): nothing changed")
        self.list_seconds = time.time() - t0
        self.list_errors = os.fsdecode(r.stderr).strip()
        return entries, status

    # ---- keeping the mirror in step with a listing
    def _clear_ours(self, rel: str, old: tuple | None) -> bool:
        """Remove the local object at rel if it is one asesync made and can recreate:
        a placeholder, a symlink with the target we gave it, or an empty folder."""
        L = self.path(rel)
        if not os.path.lexists(L):
            return True
        if is_placeholder(L) and rel not in self.state:
            if not self.dry:
                os.unlink(L)
            return True
        if os.path.islink(L):
            if old and old[0] == "l" and os.readlink(L) == self.local_link(rel, old[3]):
                if not self.dry:
                    os.unlink(L)
                return True
            return False
        if os.path.isdir(L) and old and old[0] == "d":
            names = [n for n in os.listdir(L) if n != ".DS_Store"]
            if not names:
                if not self.dry:
                    shutil.rmtree(L)
                return True
        return False

    def reconcile(self, entries: dict, status: dict, summary: dict) -> None:
        for prefix in sorted(status, key=len):
            st = status[prefix]
            new = {r: e for r, e in entries.items() if under(r, prefix)}
            old_keys = [r for r in self.index if under(r, prefix)]
            for rel in sorted(new):
                self._apply(rel, new[rel], self.index.get(rel), summary)
                self.index[rel] = new[rel]
            gone = [r for r in old_keys if r not in new]
            if st == "error" and gone:
                summary["kept_unlisted"] += len(gone)
                continue
            for rel in sorted(gone, reverse=True):
                self._remove(rel, self.index[rel], summary)
                del self.index[rel]

    def _apply(self, rel: str, e: tuple, old: tuple | None, s: dict) -> None:
        L = self.path(rel)
        typ = e[0]
        dry = self.dry
        try:
            if typ == "d":
                if os.path.isdir(L) and not os.path.islink(L):
                    return
                if os.path.lexists(L) and not self._clear_ours(rel, old):
                    s["conflicts"].append(rel)
                    return
                if not dry:
                    os.makedirs(L, exist_ok=True)
                s["dirs_added"] += 1
            elif typ == "l":
                want = self.local_link(rel, e[3])
                if os.path.islink(L) and os.readlink(L) == want:
                    return
                if os.path.lexists(L) and not self._clear_ours(rel, old):
                    s["conflicts"].append(rel)
                    return
                if not dry:
                    os.makedirs(os.path.dirname(L), exist_ok=True)
                    os.symlink(want, L)
                s["links_added"] += 1
            else:
                size, mt = e[1], e[2]
                if rel in self.state:
                    if not os.path.lexists(L):          # downloaded copy deleted by hand
                        del self.state[rel]
                        if not dry:
                            os.makedirs(os.path.dirname(L), exist_ok=True)
                            make_placeholder(L, size, mt)
                        s["placeholders_added"] += 1
                    return
                if not os.path.lexists(L):
                    if not dry:
                        os.makedirs(os.path.dirname(L), exist_ok=True)
                        make_placeholder(L, size, mt)
                    s["placeholders_added"] += 1
                    return
                if is_placeholder(L):
                    if getx(L, XATTR) != f"{size}\t{mt}".encode():
                        if not dry:
                            make_placeholder(L, size, mt)
                        s["placeholders_updated"] += 1
                    return
                if os.path.isfile(L) and not os.path.islink(L):
                    st = os.lstat(L)
                    if st.st_size == size and int(st.st_mtime) == isec(mt):
                        self.state[rel] = (size, mt)    # same size and time: adopt it
                        s["adopted"] += 1
                    else:
                        s["conflicts"].append(rel)
                    return
                if self._clear_ours(rel, old):
                    if not dry:
                        make_placeholder(L, size, mt)
                    s["placeholders_added"] += 1
                else:
                    s["conflicts"].append(rel)
        except OSError as ex:
            s["conflicts"].append(f"{rel} ({ex.strerror})")

    def _remove(self, rel: str, old: tuple, s: dict) -> None:
        L = self.path(rel)
        if old[0] == "f" and rel in self.state:
            s["orphaned"].append(rel)
            return
        if old[0] == "f" and not is_placeholder(L):
            return
        if old[0] == "d" and not (os.path.isdir(L) and not os.path.islink(L)):
            return
        if self._clear_ours(rel, old):
            s[{"f": "placeholders_removed", "l": "links_removed", "d": "dirs_removed"}[old[0]]] += 1

    # ---- classification
    def matches(self, rel: str) -> bool:
        """The downloaded copy matches the cluster's current listing."""
        e, s = self.index.get(rel), self.state.get(rel)
        return bool(e and s and e[0] == "f" and e[1] == s[0] and isec(e[2]) == isec(s[1]))

    def same_as_index(self, rel: str) -> bool:
        """The local file has the cluster's size and time (index entry)."""
        e = self.index[rel]
        st = os.lstat(self.path(rel))
        return e[0] == "f" and st.st_size == e[1] and int(st.st_mtime) == isec(e[2])

    def edited(self, rel: str) -> bool:
        """A downloaded file whose size or time differs from the record: changed locally. A
        placeholder there is not an edit: the download was lost (Dropbox put the placeholder back)."""
        s = self.state[rel]
        try:
            st = os.lstat(self.path(rel))
        except FileNotFoundError:
            return False
        if is_placeholder(self.path(rel)):
            return False
        return st.st_size != s[0] or int(st.st_mtime) != isec(s[1])

    def wants_auto(self, rel: str) -> bool:
        e = self.index[rel]
        ext = rel.rsplit(".", 1)[-1].lower() if "." in os.path.basename(rel) else ""
        return e[0] == "f" and ext in self.types and e[1] <= self.max_bytes

    def files_under(self, rel: str) -> list[str]:
        return [r for r, e in self.index.items() if e[0] == "f" and under(r, rel)]

    # ---- downloading
    def speed(self) -> tuple[float, bool]:
        p = os.path.join(self.meta, "speed")
        rows = []
        if os.path.exists(p):
            with open(p) as f:
                for line in f:
                    try:
                        _, b, sec = line.split("\t")
                        rows.append((float(b), float(sec)))
                    except ValueError:
                        pass
        rows = rows[-5:]
        if not rows:
            return DEFAULT_SPEED, False
        return sum(b for b, _ in rows) / max(1e-3, sum(sec for _, sec in rows)), True

    def tmp_dir(self) -> str:
        """rsync's temp folder: outside the mirror, so a sync client (Dropbox) never sees a file
        until it is moved into place whole; on the mirror's disk, so that move is a rename.
        Dropbox uploaded temp files in .asesync/tmp and undid the rename, deleting the download."""
        if sys.platform == "darwin":
            base = os.path.expanduser("~/Library/Caches/asesync")
        else:
            base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                                "asesync")
        base = os.environ.get("ASESYNC_TMP") or base
        tag = hashlib.sha1(os.path.realpath(self.root).encode()).hexdigest()[:12]
        try:
            os.makedirs(base, exist_ok=True)
            if os.stat(base).st_dev == os.stat(self.root).st_dev:
                return os.path.join(base, tag, "tmp")
        except OSError:
            pass
        return os.path.join(self.meta, "tmp")    # other disk: a copy would not be atomic

    def pull(self, rels: list[str], force: bool = False, quiet: bool = False) -> dict:
        """Download files (relative paths of index files) with rsync."""
        res = {"current": 0, "adopted": 0, "edited": [], "conflicts": [], "done": [], "failed": [],
               "interrupted": False}
        todo = []
        for rel in dict.fromkeys(rels):
            L = self.path(rel)
            if rel in self.state and os.path.lexists(L):
                if self.edited(rel):
                    (todo if force else res["edited"]).append(rel)
                elif self.matches(rel) and not is_placeholder(L):
                    res["current"] += 1
                else:
                    todo.append(rel)
            elif not os.path.lexists(L) or is_placeholder(L):
                todo.append(rel)
            elif os.path.isfile(L) and not os.path.islink(L) and self.same_as_index(rel):
                unmark(L)                       # same size and time as the cluster (as sync does):
                self.state[rel] = self.index[rel][1:3]   # adopt it, e.g. a download not recorded
                res["adopted"] += 1             # because the pull was killed
            elif os.path.isfile(L) and not os.path.islink(L) and force:
                todo.append(rel)
            else:
                res["conflicts"].append(rel)
        total = sum(self.index[r][1] for r in todo)
        bps, measured = self.speed()
        say = (lambda *a: None) if quiet else print
        if not todo:
            return res
        msg = (f"{len(todo)} file{'s' if len(todo) != 1 else ''}, {human(total)}, "
               f"about {human_time(total / bps)} at {human(bps)}/s")
        say(msg + ("" if measured else " (default speed: no pull measured yet)"))
        if self.dry:
            return res
        free = shutil.disk_usage(self.root).free
        if total > free - 200e6:
            raise AseError(f"not enough disk space: {human(total)} needed, {human(free)} free")

        shutil.rmtree(os.path.join(self.meta, "tmp"), ignore_errors=True)   # older versions' temp
        tmp = self.tmp_dir()
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for rel in todo:
            os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        cmd = [find_rsync(self.cfg), "-t", "-s", "--from0", "--files-from=-", "--temp-dir=" + tmp,
               "-e", self.cfg["ssh_cmd"], "--rsync-path=" + self.cfg["remote_rsync"]]
        if not quiet:
            cmd += ["--info=progress2", "--human-readable"]
        if force:
            cmd += ["--ignore-times"]
        cmd += shlex.split(self.cfg["rsync_extra"])
        cmd += [f"{self.cfg['host']}:{self.rroot}/", self.root + "/"]
        t0 = time.time()
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL if quiet else None)
        try:
            proc.stdin.write(b"".join(os.fsencode(r) + b"\0" for r in todo))
            proc.stdin.close()
            rc = proc.wait()
        except KeyboardInterrupt:
            res["interrupted"] = True
            try:
                proc.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
            rc = proc.wait()
        elapsed = time.time() - t0
        got = 0
        for rel in todo:       # rule 5: record only files that arrived whole
            e = self.index[rel]
            L = self.path(rel)
            try:
                st = os.lstat(L)
            except FileNotFoundError:
                res["failed"].append(rel)
                make_placeholder(L, e[1], e[2])
                continue
            if os.path.isfile(L) and not os.path.islink(L) and st.st_size == e[1] \
                    and int(st.st_mtime) == isec(e[2]):
                unmark(L)
                self.state[rel] = (e[1], e[2])
                res["done"].append(rel)
                got += e[1]
            else:
                res["failed"].append(rel)
        shutil.rmtree(tmp, ignore_errors=True)
        if got >= 20e6 and elapsed >= 2:
            with open(os.path.join(self.meta, "speed"), "a") as f:
                f.write(f"{int(time.time())}\t{got}\t{elapsed:.1f}\n")
        res["rc"] = rc
        res["bytes"] = got
        res["seconds"] = elapsed
        return res


# ---------------------------------------------------------------- commands

def new_summary() -> dict:
    return {"dirs_added": 0, "links_added": 0, "placeholders_added": 0, "placeholders_updated": 0,
            "placeholders_removed": 0, "links_removed": 0, "dirs_removed": 0, "adopted": 0,
            "kept_unlisted": 0, "conflicts": [], "orphaned": []}


def show_list(title: str, items: list[str], limit: int = 20, hint: str = "") -> None:
    if not items:
        return
    print(f"{title} ({len(items)}):")
    for r in items[:limit]:
        print(f"  {r}")
    if len(items) > limit:
        print(f"  ... and {len(items) - limit} more{hint}")


def report_pull(m: Mirror, res: dict) -> None:
    if res["current"]:
        print(f"{res['current']} already current")
    if res["adopted"]:
        print(f"{res['adopted']} existing files adopted as downloaded (same size and time as the cluster)")
    show_list("Changed locally, not overwritten (use --force to replace)", res["edited"])
    show_list("Local files asesync did not make, not overwritten (use --force to replace)", res["conflicts"])
    if res.get("rc") is None:
        return
    print(f"Downloaded {len(res['done'])} file{'s' if len(res['done']) != 1 else ''}, "
          f"{human(res['bytes'])} in {human_time(res['seconds'])}")
    if res["interrupted"]:
        print("Interrupted: completed files are recorded; run the same command again to resume.")
    elif res["failed"]:
        show_list(f"Not downloaded (rsync exit {res['rc']})", res["failed"])


def cmd_sync(m: Mirror, a) -> int:
    prefix = m.arg_to_rel(a.subtree) if a.subtree else ""
    starts = m.starts_for(prefix)
    entries, status = m.list_remote(starts)
    s = new_summary()
    print(f"Listed {len(entries)} entries under {m.rroot}/{{{','.join(starts)}}} in {m.list_seconds:.1f} s"
          if len(starts) > 1 else
          f"Listed {len(entries)} entries under {m.rroot + ('/' + prefix if prefix else '')} "
          f"in {m.list_seconds:.1f} s")
    if status.get(prefix) == "missing":
        print(f"{prefix} does not exist on the cluster")
    m.reconcile(entries, status, s)
    if "error" in status.values():
        print("Warning: the listing reported errors, so nothing was removed:\n  "
              + m.list_errors.replace("\n", "\n  ")[:2000])
        if a.prune or a.exact:
            print("Not pruning: the listing is incomplete")
    elif a.prune or a.exact:
        if not prune(m, prefix, a):
            m.save()
            return 1
        if not m.dry:                                   # what prune removed is no longer reported
            s["orphaned"] = [r for r in s["orphaned"] if r in m.state]
            if a.exact:
                s["conflicts"] = []
    stale = [r for r in m.files_under(prefix) if r in m.state and not m.matches(r)]
    auto = []
    for r in m.files_under(prefix):
        if not m.wants_auto(r):
            continue
        L = m.path(r)
        if r in m.state:
            if not m.matches(r) and not m.edited(r):
                auto.append(r)
        elif (is_placeholder(L) or (m.dry and not os.path.lexists(L))):
            auto.append(r)
    verb = "would be " if m.dry else ""
    parts = [f"{s['placeholders_added']} placeholders {verb}added",
             f"{s['placeholders_updated']} {verb}updated", f"{s['placeholders_removed']} {verb}removed"]
    if s["dirs_added"] or s["dirs_removed"]:
        parts.append(f"folders +{s['dirs_added']} -{s['dirs_removed']}")
    if s["links_added"] or s["links_removed"]:
        parts.append(f"links +{s['links_added']} -{s['links_removed']}")
    if s["adopted"]:
        parts.append(f"{s['adopted']} existing files adopted as downloaded")
    print(", ".join(parts))
    if stale:
        print(f"{len(stale)} downloaded files are stale (asestatus --stale)")
    show_list("Newly orphaned (gone from the cluster; local copy kept)", s["orphaned"])
    show_list("Conflicts: local files not made by asesync where the cluster has an entry; left alone",
              s["conflicts"])
    if s["kept_unlisted"]:
        print(f"{s['kept_unlisted']} entries not seen in the incomplete listing were kept")
    res = None
    if auto:
        print(f"Auto-pull: ", end="")
        res = m.pull(auto)
        report_pull(m, res)
    elif not m.dry:
        print("Auto-pull: nothing to download")
    m.save()
    m.log(f"sync {prefix or '.'}: {len(entries)} listed, " + ", ".join(parts)
          + (f", auto-pulled {len(res['done'])}" if res and res.get("rc") is not None else ""))
    return 130 if res and res["interrupted"] else 0


def local_size(path: str) -> int:
    try:
        return os.lstat(path).st_size
    except OSError:
        return 0


def remove_local(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def prune(m: Mirror, prefix: str, a) -> bool:
    """asesync --prune: delete downloaded files that are gone from the cluster (orphans), keeping
    those changed locally unless --force. --exact: make the mirror match the cluster listing
    exactly: also delete every local-only file and folder, and turn files changed locally (and
    local files at cluster paths) back into placeholders. Asks first unless --yes; returns False
    if not confirmed."""
    exact = a.exact
    orphans = sorted(r for r in m.state if under(r, prefix) and (r not in m.index or m.index[r][0] != "f"))
    keep = [] if (exact or a.force) else [r for r in orphans if os.path.lexists(m.path(r)) and m.edited(r)]
    orphans = [r for r in orphans if r not in keep]
    local, edited, conflicts = [], [], []
    if exact:
        for r, e in m.index.items():
            if not under(r, prefix):
                continue
            L = m.path(r)
            if not os.path.lexists(L):
                continue
            if e[0] == "f":
                if r in m.state:
                    if m.edited(r):
                        edited.append(r)
                elif not is_placeholder(L):
                    conflicts.append(r)
            elif e[0] == "l":
                if not (os.path.islink(L) and os.readlink(L) == m.local_link(r, e[3])):
                    conflicts.append(r)
            elif os.path.islink(L) or not os.path.isdir(L):
                conflicts.append(r)
        start = m.path(prefix)
        if os.path.isdir(start) and not os.path.islink(start):
            for d, dirs, names in os.walk(start):
                if d == m.root:
                    dirs[:] = [x for x in dirs if x != ".asesync"]
                for n in names + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
                    rel = os.path.relpath(os.path.join(d, n), m.root)
                    if n != ".DS_Store" and rel not in m.index and rel not in m.state:
                        local.append(rel)
        edited.sort(); conflicts.sort(); local.sort()
    n = len(orphans) + len(local) + len(edited) + len(conflicts)
    if n == 0:
        print("Prune: nothing to remove" + (" (kept: " + str(len(keep)) + " orphaned files changed locally; "
                                            "--force removes them)" if keep else ""))
        return True
    size = sum(local_size(m.path(r)) for r in orphans + local + edited + conflicts)
    print(f"Prune: {n} files, {human(size)}")
    show_list("Delete: downloaded, but gone from the cluster", orphans)
    show_list("Delete: local only (not on the cluster)", local)
    show_list("Replace with placeholders: changed locally since download", edited)
    show_list("Replace with placeholders: local files at cluster paths", conflicts)
    show_list("Kept: orphaned but changed locally (--force removes them)", keep)
    if exact and (local or edited or conflicts):
        print("WARNING: --exact deletes files you made or changed in the mirror. They cannot be recovered "
              "from the cluster.")
    if m.dry:
        print("Dry run: nothing removed")
        return True
    if not a.yes:
        if not sys.stdin.isatty():
            raise AseError("prune needs confirmation: run it in a terminal, or add --yes")
        if input(f"Remove {n} files ({human(size)})? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing removed")
            return False
    parents = set()
    for r in orphans + local:
        remove_local(m.path(r))
        m.state.pop(r, None)
        parents.add(os.path.dirname(r))
    for r in edited + conflicts:
        e = m.index[r]
        remove_local(m.path(r))
        m.state.pop(r, None)
        if e[0] == "f":
            make_placeholder(m.path(r), e[1], e[2])
        else:
            m._apply(r, e, None, new_summary())
    # folders that are not on the cluster and are now empty (--exact: every such folder)
    dirs = set()
    if exact and os.path.isdir(m.path(prefix)):
        for d, sub, _ in os.walk(m.path(prefix)):
            if d == m.root:
                sub[:] = [x for x in sub if x != ".asesync"]
            dirs.add(os.path.relpath(d, m.root))
    for p in parents:
        while p and p != ".":
            dirs.add(p)
            p = os.path.dirname(p)
    removed_dirs = 0
    for d in sorted(dirs, key=lambda x: -x.count("/")):
        L = m.path(d)
        if d in ("", ".") or d in m.index or not os.path.isdir(L) or os.path.islink(L):
            continue
        if all(x == ".DS_Store" for x in os.listdir(L)):
            shutil.rmtree(L)
            removed_dirs += 1
    print(f"Removed {len(orphans) + len(local)} files, replaced {len(edited) + len(conflicts)} with placeholders"
          + (f", removed {removed_dirs} empty folders" if removed_dirs else ""))
    m.log(f"prune{' --exact' if exact else ''} {prefix or '.'}: deleted {len(orphans)} orphaned, "
          f"{len(local)} local-only; replaced {len(edited) + len(conflicts)}")
    return True


def resolve_paths(m: Mirror, args: list[str]) -> tuple[list[str], list[str]]:
    """Refresh the index for the given paths or globs, then expand them to files."""
    rels = [m.arg_to_rel(x) for x in args]
    starts = []
    for r in rels:
        starts += m.starts_for(literal_prefix(r) if has_glob(r) else r)
    entries, status = m.list_remote(starts)
    m.reconcile(entries, status, new_summary())
    pats = []
    for rel in rels:
        lp = literal_prefix(rel) if has_glob(rel) else rel
        if m.resolved.get(lp, lp) != lp:
            rel = m.resolved[lp] + rel[len(lp):]
        pats.append(rel)
    for _ in range(3):                 # link targets not listed yet: list them, then expand again
        files, missing, unlisted = [], [], set()
        for arg, rel in zip(args, pats):
            hits = [r for r in m.index if glob_regex(rel).match(r)] if has_glob(rel) else \
                ([rel] if rel in m.index or rel == "" else [])
            got = []
            for h in hits:
                got += expand_entry(m, h, unlisted)
            if got:
                files += got
            else:
                missing.append(arg)
        if not unlisted:
            break
        entries, status = m.list_remote(sorted(unlisted))
        m.reconcile(entries, status, new_summary())
    return files, missing


def expand_entry(m: Mirror, rel: str, unlisted: set, depth: int = 0) -> list[str]:
    """Files of a mirror entry: a file, every file in a folder (following the links in it),
    or what a link points to. Link targets missing from the index are added to unlisted."""
    e = m.index.get(rel, ("d", 0, "0", ""))
    if e[0] == "f":
        return [rel]
    if depth > 8:
        return []
    if e[0] == "d":
        out = m.files_under(rel)
        for r, x in list(m.index.items()):
            if x[0] == "l" and under(r, rel):
                t = m.link_target_rel(r, x[3])
                if t is not None and not under(t, rel):
                    out += expand_entry(m, r, unlisted, depth + 1)
        return out
    t = m.link_target_rel(rel, e[3])
    if t is None or (m.include and t.split("/")[0] not in m.include):
        return []
    if t not in m.index:
        unlisted.add(t)
        return []
    return expand_entry(m, t, unlisted, depth + 1)


def subjects(m: Mirror) -> list[str]:
    """Subject folders (mirror-relative) that have an <ase_subdir> folder in the index."""
    tail = "/" + m.cfg["ase_subdir"]
    base = m.subjdir + "/" if m.subjdir else ""
    return sorted(r[:-len(tail)] for r, e in m.index.items()
                  if e[0] == "d" and r.endswith(tail) and r.startswith(base)
                  and r[len(base):].count("/") == 1)


def subject_rel(m: Mirror, arg: str) -> str:
    rel = m.arg_to_rel(arg.rstrip("/"))
    base = m.subjdir + "/" if m.subjdir else ""
    if not rel.startswith(base) or rel == base.rstrip("/"):
        raise AseError(f"{arg}: subjects are folders in {m.subjdir or 'the mirror root'}")
    return base + rel[len(base):].split("/")[0]


def session_subdirs():
    """The session subfolders the pipeline settings name (lib/aseConfig.py session_dirs), or [] without them."""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
        import aseConfig
        return aseConfig.session_dirs(aseConfig.load())
    except Exception:
        return []


def fits_dir(m: Mirror, subj: str) -> str:
    return f"{subj}/{m.cfg['ase_subdir']}/{m.cfg['fits_subdir']}"


def runs(m: Mirror, subj: str) -> list[tuple]:
    """(timestamp, tag or None, rel, finished) for every fit run folder of a subject."""
    fd = fits_dir(m, subj)
    out = []
    for r, e in m.index.items():
        if e[0] != "d" or os.path.dirname(r) != fd:
            continue
        mt = RUN_RE.match(os.path.basename(r))
        if not mt:
            continue
        done = any(os.path.dirname(x) == r and x.endswith("_manifest.json") for x in m.files_under(r))
        out.append((mt.group(1), mt.group(2), r, done))
    return sorted(out)


def latest_run(m: Mirror, subj: str, tag: str | None, notes: list[str]) -> str | None:
    cand = [x for x in runs(m, subj) if x[1] == tag]
    for ts, tg, r, done in reversed(cand):
        if done:
            return r
        notes.append(f"skipped {r}: no _manifest.json yet (run still in progress?)")
    return None


def run_maps(m: Mirror, run: str, maps: list[str], notes: list[str]) -> list[str]:
    """Files of the requested maps of a run, found through its _manifest.json."""
    man = [x for x in m.files_under(run) if os.path.dirname(x) == run and x.endswith("_manifest.json")]
    if not man:
        notes.append(f"{run}: no manifest")
        return []
    if not m.matches(man[0]):
        m.pull([man[0]], quiet=True)
    try:
        with open(m.path(man[0])) as f:
            paths = json.load(f).get("paths") or {}
    except (OSError, ValueError) as ex:
        notes.append(f"{man[0]}: could not be read ({ex})")
        return []
    out = []
    for name in maps:
        hits = []
        p = paths.get(name)
        if isinstance(p, str) and p:
            rel = m.remote_to_rel(p)
            if rel is None or rel not in m.index:
                rel = f"{run}/{os.path.basename(p)}"
            if rel in m.index:
                hits = [rel]
        if not hits:
            hits = [x for x in m.files_under(run)
                    if re.search(r"_" + re.escape(name) + r"\.nii(\.gz)?$", x)]
        if hits:
            out += hits
        else:
            keys = ", ".join(sorted(k for k, v in paths.items() if isinstance(v, str)))
            notes.append(f"{run}: no map '{name}' (manifest has: {keys})")
    return out


def shortcut_files(m: Mirror, a) -> tuple[list[str], list[str]] | None:
    """Phase-2 shortcuts; None if the arguments are plain paths."""
    pos = a.paths
    maps = [x for x in (a.maps or "").replace(",", " ").split() if x]
    notes: list[str] = []
    if a.sweep:
        if pos:
            raise AseError("--sweep takes no other paths")
        subs = subjects(m)
        if not subs:
            raise AseError("no subjects in the index: run asesync first")
        entries, status = m.list_remote([fits_dir(m, s) for s in subs])
        m.reconcile(entries, status, new_summary())
        pre = f"sw-{a.sweep}-"
        files = []
        for s in subs:
            conds = sorted({x[1] for x in runs(m, s) if x[1] and x[1].startswith(pre)})
            for c in conds:
                r = latest_run(m, s, c, notes)
                if r:
                    files += run_maps(m, r, maps, notes) if maps else m.files_under(r)
        if not files and not notes:
            notes.append(f"no runs tagged {pre}<condition>")
        return files, notes
    if a.all:
        if not pos or pos[0] != "latest" or len(pos) > 2:
            raise AseError("usage: asepull --all latest [tag] [--maps A,B]")
        tag = pos[1] if len(pos) > 1 else None
        subs = subjects(m)
        if not subs:
            raise AseError("no subjects in the index: run asesync first")
        entries, status = m.list_remote([fits_dir(m, s) for s in subs])
        m.reconcile(entries, status, new_summary())
        files = []
        for s in subs:
            r = latest_run(m, s, tag, notes)
            if r:
                files += run_maps(m, r, maps, notes) if maps else m.files_under(r)
        return files, notes
    if len(pos) >= 2 and pos[1] in ("latest", "preproc"):
        subj = subject_rel(m, pos[0])
        if pos[1] == "preproc":
            if len(pos) > 2:
                raise AseError("usage: asepull <subject> preproc")
            # each name at the session top level or in one of the session subfolders the pipeline settings
            # name (raw/, preproc/, anat/ ...; docs/outputs.md, Session layout): the first that exists
            sess = f"{subj}/{m.cfg['ase_subdir']}"
            dirs = [""] + session_subdirs()
            names = m.cfg["preproc_set"].split()
            cands = dict((n, [f"{sess}/{d + '/' if d else ''}{n}" for d in dirs]) for n in names)
            entries, status = m.list_remote([c for n in names for c in cands[n]])
            m.reconcile(entries, status, new_summary())
            files = []
            for n in names:
                hit = [c for c in cands[n] if c in m.index and m.index[c][0] == "f"]
                if hit:
                    files.append(hit[0])
                else:
                    notes.append(f"not on the cluster: {sess}/{n}")
            return files, notes
        if len(pos) > 3:
            raise AseError("usage: asepull <subject> latest [tag] [--maps A,B]")
        tag = pos[2] if len(pos) > 2 else None
        entries, status = m.list_remote([fits_dir(m, subj)])
        m.reconcile(entries, status, new_summary())
        r = latest_run(m, subj, tag, notes)
        if not r:
            tags = sorted({x[1] for x in runs(m, subj) if x[1] and x[3]})
            notes.append(f"{subj}: no finished run " + (f"tagged {tag}" if tag else "without a tag")
                         + (f"; tags: {', '.join(tags)}" if tags else ""))
            return [], notes
        print(f"Run: {r}")
        return (run_maps(m, r, maps, notes) if maps else m.files_under(r)), notes
    if maps:
        raise AseError("--maps goes with 'latest', --all or --sweep")
    return None


def cmd_pull(m: Mirror, a) -> int:
    sc = shortcut_files(m, a)
    if sc is None:
        if not a.paths:
            raise AseError("nothing to pull: give paths, globs or a shortcut (see asepull --help)")
        files, missing = resolve_paths(m, a.paths)
        notes = [f"not found on the cluster: {x}" for x in missing]
    else:
        files, notes = sc
    for n in notes:
        print(n)
    res = m.pull(files, force=a.force)
    report_pull(m, res)
    m.save()
    if res.get("rc") is not None:
        m.log(f"pull {' '.join(sys.argv[2:])}: {len(res['done'])} files, {human(res['bytes'])}"
              + (" (interrupted)" if res["interrupted"] else ""))
    if res["interrupted"]:
        return 130
    return 1 if (res["failed"] or (not files and notes)) else 0


def cmd_status(m: Mirror, a) -> int:
    prefix = m.arg_to_rel(a.path) if a.path else ""
    cats = {k: [] for k in ("placeholder", "downloaded", "stale", "orphaned", "edited",
                            "conflict", "missing", "local")}
    size = {k: 0 for k in cats}
    for r, e in m.index.items():
        if e[0] != "f" or not under(r, prefix):
            continue
        L = m.path(r)
        if r in m.state:
            k = "downloaded" if m.matches(r) else "stale"
            if not os.path.lexists(L):
                k = "missing"
            elif m.edited(r):
                cats["edited"].append(r)
        elif is_placeholder(L):
            k = "placeholder"
        elif os.path.lexists(L):
            k = "conflict"
        else:
            k = "missing"
        cats[k].append(r)
        size[k] += e[1]
    for r in m.state:
        if under(r, prefix) and (r not in m.index or m.index[r][0] != "f"):
            cats["orphaned"].append(r)
            size["orphaned"] += m.state[r][0]
            if os.path.lexists(m.path(r)) and m.edited(r):
                cats["edited"].append(r)
    start = m.path(prefix)
    if os.path.isdir(start):
        for d, dirs, names in os.walk(start):
            dirs[:] = [x for x in dirs if not (d == m.root and x == ".asesync")]
            for n in names:
                rel = os.path.relpath(os.path.join(d, n), m.root)
                if n != ".DS_Store" and rel not in m.index and rel not in m.state:
                    cats["local"].append(rel)
    ip = os.path.join(m.meta, "index.tsv")
    when = f"{datetime.fromtimestamp(os.path.getmtime(ip)):%Y-%m-%d %H:%M}" if os.path.exists(ip) else "never"
    print(f"Mirror {m.root}{'/' + prefix if prefix else ''}  (cluster listed: {when})")
    labels = [("placeholder", "placeholders", " on the cluster"), ("downloaded", "downloaded", ""),
              ("stale", "stale", ""), ("orphaned", "orphaned", ""), ("edited", "changed locally", ""),
              ("conflict", "conflicts", ""), ("missing", "missing locally", ""),
              ("local", "local only", "")]
    for k, lab, extra in labels:
        if cats[k] or k in ("placeholder", "downloaded", "stale", "orphaned"):
            sz = f"{human(size[k]):>10}{extra}" if k not in ("local", "edited", "conflict") else ""
            print(f"  {lab:<16}{len(cats[k]):>8}  {sz}")
    if a.list:
        for r in sorted(cats[a.list]):
            print(r)
        return 0
    lim = 10 ** 9 if a.stale else 20
    show_list("Stale (cluster copy changed since download; asepull refreshes)", sorted(cats["stale"]),
              lim, ": asestatus --stale")
    show_list("Orphaned (gone from the cluster; this is the only copy)", sorted(cats["orphaned"]), 20,
              ": asestatus --list orphaned")
    show_list("Changed locally since download", sorted(cats["edited"]), 20, ": asestatus --list edited")
    show_list("Conflicts (local files at cluster paths, not made by asesync)", sorted(cats["conflict"]), 20,
              ": asestatus --list conflict")
    if cats["missing"]:
        print(f"{len(cats['missing'])} indexed files have no local file: asesync recreates them")
    return 0


def cmd_free(m: Mirror, a) -> int:
    targets = []
    for x in a.paths:
        rel = m.arg_to_rel(x)
        rx = glob_regex(rel) if has_glob(rel) else None
        targets += [r for r in m.state if (rx.match(r) if rx else under(r, rel))]
    targets = sorted(set(targets))
    if not targets:
        print("No downloaded files there")
        return 0
    edited = [r for r in targets if os.path.lexists(m.path(r)) and m.edited(r)]
    orphan = [r for r in targets if r not in m.index or m.index[r][0] != "f"]
    ok = [r for r in targets if r not in edited and r not in orphan]
    total = sum(m.state[r][0] for r in ok)
    for r in ok:
        e = m.index[r]
        if not m.dry:
            L = m.path(r)
            if os.path.lexists(L):
                os.unlink(L)
            make_placeholder(L, e[1], e[2])
            del m.state[r]
    print(f"{'Would free' if m.dry else 'Freed'} {len(ok)} files, {human(total)}")
    show_list("Refused: changed since download", edited)
    show_list("Refused: gone from the cluster, so this is the only copy", orphan)
    m.save()
    m.log(f"free {' '.join(a.paths)}: {len(ok)} files, {human(total)}")
    return 1 if (edited or orphan) else 0


# ---------------------------------------------------------------- speedtest

MIB = 1024 * 1024          # rsync's --bwlimit=<n>m is MiB/s


def set_config_value(path: str, key: str, value: str) -> None:
    """Set one setting in the config file, keeping its line's comment (appended if absent)."""
    with open(path) as f:
        lines = f.readlines()
    for i, line in enumerate(lines):
        m = re.match(rf"(\s*{key}\s*=)([^#\n]*?)(\s*#.*)?$", line.rstrip("\n"))
        if m:
            note = (m.group(3) or "").strip()
            lines[i] = (f"{key}={value}".ljust(54) + f" {note}\n") if note else f"{key}={value}\n"
            break
    else:
        lines.append(f"{key}={value}\n")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.writelines(lines)
    os.replace(tmp, path)


def with_bwlimit(extra: str, rate: float | None) -> str:
    """rsync_extra with its --bwlimit replaced by rate (MiB/s), or removed (None)."""
    opts = [o for o in shlex.split(extra) if not o.startswith("--bwlimit")]
    if rate:
        opts.append(f"--bwlimit={rate:g}m")
    return " ".join(shlex.quote(o) for o in opts)


def speed_step(cfg: dict, rate: float, seconds: float) -> dict:
    """Pull zeros from the cluster over ssh for `seconds`, paced to `rate` MiB/s (reading slower than
    the sender makes TCP slow it down, as rsync --bwlimit does). The ssh login is not timed. Returns
    the rate reached over the whole step and over its last third, where a throttle shows."""
    import select
    target = rate * MIB
    ssh = shlex.split(cfg["ssh_cmd"])
    if os.path.basename(ssh[0]) == "ssh":
        ssh = ssh + ["-o", "Compression=no", "-o", "BatchMode=yes"]
    n = int(target * seconds * 1.5) + MIB
    p = subprocess.Popen(ssh + [cfg["host"], f"head -c {n} /dev/zero"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, bufsize=0)
    fd = p.stdout.fileno()
    try:
        r, _, _ = select.select([fd], [], [], 60)
        first = os.read(fd, 65536) if r else b""
        if not first:
            raise AseError(f"no data from {cfg['host']} within 60 s (ssh login or network)")
        t0, got, marks = time.time(), len(first), []
        tail_from, tail_got = t0 + seconds * 2 / 3, None
        while True:
            now = time.time()
            if now >= t0 + seconds:
                break
            if tail_got is None and now >= tail_from:
                tail_got = (now, got)
            ahead = got - target * (now - t0)
            if ahead > 0:
                time.sleep(min(ahead / target, 0.05))
                continue
            r, _, _ = select.select([fd], [], [], 0.5)
            if r:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                got += len(chunk)
        end = time.time()
    finally:
        p.kill()
        p.wait()
    if tail_got is None:
        tail_got = (t0, 0)
    tail = (got - tail_got[1]) / max(end - tail_got[0], 1e-3) / MIB
    return {"rate": rate, "overall": got / max(end - t0, 1e-3) / MIB, "tail": tail, "mb": got / MIB}


def verdict(step: dict) -> str:
    """ok: the rate was held; throttled: it collapsed (< 30% of the target at the end);
    limited: steady below the target, so the connection itself is the limit."""
    if step["tail"] >= 0.8 * step["rate"]:
        return "ok"
    return "throttled" if step["tail"] < 0.3 * step["rate"] else "limited"


def cmd_speedtest(m: Mirror, a) -> int:
    cfg = m.cfg
    rates = sorted(float(x) for x in a.rates.split())
    print(f"Speed test to {cfg['host']}: {a.seconds:g} s at each rate ({', '.join(f'{r:g}' for r in rates)} MiB/s), "
          "stopping at the first that is throttled or limited.")

    def run(rate: float) -> dict:
        st = speed_step(cfg, rate, a.seconds)
        st["verdict"] = verdict(st)
        print(f"  {rate:5g} MiB/s: {st['overall']:6.2f} MiB/s overall, {st['tail']:6.2f} at the end "
              f"({st['mb']:.0f} MiB)  {st['verdict']}", flush=True)
        return st

    def cool() -> None:
        print(f"  throttled: waiting {a.cooldown:g} s for the throttle to release", flush=True)
        time.sleep(a.cooldown)

    best, last = None, None
    for r in rates:
        last = run(r)
        if last["verdict"] != "ok":
            break
        best = r
    if last["verdict"] == "throttled" and best is not None:
        mid = round((best + last["rate"]) / 2, 1)
        if best < mid < last["rate"]:
            cool()
            st = run(mid)
            if st["verdict"] == "ok":
                best = mid
            elif st["verdict"] == "throttled":
                last = st

    if last["verdict"] == "ok":
        cap, why = None, f"every rate up to {rates[-1]:g} MiB/s held: no cap needed"
    elif best is None:
        print(f"Inconclusive: even {rates[0]:g} MiB/s was not held ({last['tail']:.2f} MiB/s at the end, "
              f"{last['verdict']}); config left as is. Try lower --rates, e.g. '0.25 0.5', or another time.")
        if last["verdict"] == "throttled":
            cool()
        return 1
    else:
        what = "throttled" if last["verdict"] == "throttled" else f"not held (reached {last['tail']:.2f})"
        cap, why = best, f"{best:g} MiB/s held, {last['rate']:g} MiB/s {what}: cap at {best:g} MiB/s"
    new = with_bwlimit(cfg["rsync_extra"], cap)
    print(f"Result: {why}. rsync_extra={new}")
    if a.write:
        if new != cfg["rsync_extra"]:
            set_config_value(config_path(), "rsync_extra", new)
            print(f"Written to {config_path()}")
        else:
            print("The config already has this value.")
    else:
        print("Run with --write to put it in the config.")
    if last["verdict"] == "throttled":
        cool()
    return 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="asesync", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", prog="asesync", help="list the cluster, update placeholders, auto-pull",
                       description="List the cluster (or a subtree), add and remove placeholders, and "
                                   "download files matching auto_pull_types under auto_pull_max_mb "
                                   "that are missing or stale.")
    s.add_argument("subtree", nargs="?", help="mirror path, cluster path, or path relative to the mirror root")
    s.add_argument("--dry-run", action="store_true", help="show what would change; change nothing")
    s.add_argument("--prune", action="store_true",
                   help="also delete downloaded files that are gone from the cluster (asks first)")
    s.add_argument("--exact", action="store_true",
                   help="make the mirror match the cluster exactly: --prune, and also delete local-only "
                        "files and turn locally changed files back into placeholders (asks first)")
    s.add_argument("--yes", action="store_true", help="with --prune / --exact: do not ask")
    s.add_argument("--force", action="store_true", help="with --prune: also delete orphans changed locally")
    s = sub.add_parser("pull", prog="asepull", help="download files or folders",
                       description="Download files, folders or globs (quote globs, or use the zsh "
                                   "noglob alias). Shortcuts: <subject> latest [tag] [--maps A,B]; "
                                   "--all latest [tag] [--maps A,B]; --sweep <name> [--maps A,B]; "
                                   "<subject> preproc. 'latest' without a tag means the newest "
                                   "untagged run; runs without a _manifest.json are skipped.",
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("paths", nargs="*")
    s.add_argument("--maps", help="comma-separated map names from the run's _manifest.json, e.g. OEF,R2P")
    s.add_argument("--all", action="store_true", help="every subject (with: latest [tag])")
    s.add_argument("--sweep", metavar="NAME", help="the newest run of every condition sw-NAME-* of every subject")
    s.add_argument("--force", action="store_true", help="also replace files changed locally since download")
    s.add_argument("--dry-run", action="store_true", help="show the file count and size only")
    s = sub.add_parser("status", prog="asestatus", help="what is downloaded, stale or orphaned")
    s.add_argument("path", nargs="?")
    s.add_argument("--stale", action="store_true", help="list every stale file")
    s.add_argument("--list", choices=["placeholder", "downloaded", "stale", "orphaned", "edited",
                                      "conflict", "missing", "local"], help="list every file of one kind")
    s = sub.add_parser("free", prog="asefree", help="turn downloaded files back into placeholders")
    s.add_argument("paths", nargs="+")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("speedtest", prog="asesync speedtest",
                       help="find the highest transfer rate the network allows unthrottled",
                       description="Pull test data (zeros, nothing is written) from the cluster at rising "
                                   "rates. Some networks throttle a fast transfer to a crawl after a burst; "
                                   "a cap just under the throttle (rsync_extra=--bwlimit=...) keeps pulls "
                                   "steady. Run it on each new network; --write sets the result.")
    s.add_argument("--rates", default="0.5 1 2 4 8 16 32", help="MiB/s to try, rising (default: '0.5 1 2 4 8 16 32')")
    s.add_argument("--seconds", type=float, default=30, help="seconds at each rate (default 30)")
    s.add_argument("--cooldown", type=float, default=150,
                   help="seconds to wait after a throttle before going on (default 150)")
    s.add_argument("--write", action="store_true", help="set rsync_extra's --bwlimit in the config")
    s = sub.add_parser("config", help="write the config, or add the settings it lacks (install.sh runs this)")
    s.add_argument("--local-root", required=True, help="mirror location written for a new config")
    a = p.parse_args(argv)
    if a.cmd == "config":
        path = config_path()
        existed = os.path.exists(path)
        added = update_config(path, os.path.expanduser(a.local_root))
        if not existed:
            print(f"Wrote {path} (every setting, defaults)")
        elif added:
            print(f"Added to {path}: {', '.join(added)} (defaults; change them there)")
        else:
            print(f"Config has every setting, left as is: {path}")
        return 0
    try:
        cfg = load_config()
        m = Mirror(cfg, dry=getattr(a, "dry_run", False))
        m.open(lock=a.cmd != "status")
        return {"sync": cmd_sync, "pull": cmd_pull, "status": cmd_status, "free": cmd_free,
                "speedtest": cmd_speedtest}[a.cmd](m, a)
    except AseError as ex:
        print(f"asesync: {ex}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
