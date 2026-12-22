"""asesync mirror placeholders (docs/asesync.md).

A placeholder is a 0-byte file at the cluster file's path with the extended attribute
user.asesync = "<size>\\t<mtime>" (the cluster size and modification time). Dropbox syncs the mirror to other
computers without the attribute, so there a placeholder arrives as a plain 0-byte file: such a file is still a
placeholder when the mirror's cluster listing (<mirror>/.asesync/index.tsv) has it with a size above zero (as
asesync and asepull decide, docs/asesync.md). A 0-byte file the listing does not have, or lists as empty, is
just an empty file, never offered for download.
"""
import ctypes
import ctypes.util
import os
import re
import shutil
import subprocess
import sys
import threading

XATTR = "user.asesync"
_lib = None
_index = {}                    # mirror root -> (index.tsv mtime, {relative path: (size, mtime)})
_index_lock = threading.Lock()


def _libc():
    global _lib
    if _lib is None:
        _lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        _lib.getxattr.restype = ctypes.c_ssize_t
    return _lib


def getxattr(path, name=XATTR):
    """The attribute's value (bytes) or None."""
    try:
        if hasattr(os, "getxattr"):                        # Linux
            return os.getxattr(path, name, follow_symlinks=False)
        buf = ctypes.create_string_buffer(1024)            # macOS: getxattr(path, name, buf, size, pos, opts)
        lib = _libc()
        lib.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                                 ctypes.c_uint32, ctypes.c_int]
        n = lib.getxattr(os.fsencode(path), name.encode(), buf, 1024, 0, 0x0001)   # XATTR_NOFOLLOW
        return buf.raw[:n] if n >= 0 else None
    except (OSError, AttributeError):
        return None


def link_target(path):
    """The file a link points to (following a chain of links, each relative to its own folder); path itself
    when it is not a link. Only the file's own links are followed, not those of its folders (Dropbox's)."""
    seen = 0
    while os.path.islink(path) and seen < 20:
        path = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
        seen += 1
    return path


def mirror_root(path):
    """The asesync mirror holding path (the nearest folder above it with .asesync/index.tsv), or None."""
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(d, ".asesync", "index.tsv")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def listed(path):
    """(size, mtime) of path's file in its mirror's cluster listing, or None (not in a mirror, not listed)."""
    root = mirror_root(path)
    if not root:
        return None
    f = os.path.join(root, ".asesync", "index.tsv")
    try:
        mt = os.path.getmtime(f)
    except OSError:
        return None
    with _index_lock:
        have = _index.get(root)
        if not have or have[0] != mt:                     # read once, again only when asesync rewrites it
            files = {}
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("f\t"):
                        parts = line.rstrip("\n").split("\t")
                        if len(parts) >= 4:
                            try:
                                files[parts[3]] = (int(float(parts[1])), float(parts[2]))
                            except ValueError:
                                pass
            have = _index[root] = (mt, files)
    return have[1].get(os.path.relpath(os.path.abspath(path), root))


def placeholder_info(path):
    """(remote size in bytes, remote mtime) if path is an asesync placeholder, else None. A link is judged by
    its target (links under ase/ point into o2co2_ase/, downloaded there). A placeholder is a 0-byte file with
    the attribute, or, without it (synced here by Dropbox), one the mirror's cluster listing has as not empty."""
    path = link_target(path)
    try:
        if not os.path.isfile(path) or os.path.getsize(path) != 0:
            return None
    except OSError:
        return None
    v = getxattr(path)
    if not v:
        hit = listed(path)
        return hit if hit and hit[0] > 0 else None
    try:
        size, mtime = v.decode().split("\t")[:2]
        return int(float(size)), float(mtime)
    except ValueError:
        return None


def is_placeholder(path):
    return placeholder_info(path) is not None


def is_empty_nifti(path):
    """A 0-byte file that is not a placeholder: reported as empty, not offered for download."""
    try:
        return os.path.getsize(path) == 0 and not is_placeholder(path)
    except OSError:
        return False


def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or u == "TB":
            return ("%.0f %s" if u == "B" else "%.1f %s") % (n, u)
        n /= 1000.0


def pull_command(paths):
    """The command that downloads paths (links: their targets): asepull if installed, else the repo's asesync.py
    pull."""
    paths = [link_target(p) for p in paths]
    exe = shutil.which("asepull") or os.path.expanduser("~/.local/bin/asepull")
    if os.path.isfile(exe) and os.access(exe, os.X_OK):
        return [exe] + list(paths)
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    script = os.path.join(here, "tools", "asesync", "asesync.py")
    return [sys.executable, script, "pull"] + list(paths)


def pull(paths, wait=True, capture=True):
    """Download placeholders (asepull). Returns the finished CompletedProcess, or the Popen when wait=False.
    capture=False: asepull writes to this process's terminal (its rsync progress shows there)."""
    cmd = pull_command(paths)
    out = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True) if capture else {}
    if wait:
        return subprocess.run(cmd, **out)
    return subprocess.Popen(cmd, **out)


_UNITS = {"": 1, "B": 1, "K": 1e3, "KB": 1e3, "M": 1e6, "MB": 1e6, "G": 1e9, "GB": 1e9, "T": 1e12, "TB": 1e12}
_PROGRESS = re.compile(r"^\s*([\d.,]+)\s*([KMGT]?B?)\s+(\d+)%\s+([\d.,]+)\s*([KMGT]?B?)/s\s+(\d+:\d\d:\d\d)")


def _bytes(num, unit):
    return float(num.replace(",", "")) * _UNITS.get(unit.upper(), 1)


def parse_progress(line):
    """rsync --info=progress2 --human-readable line (asepull's progress) -> {done, pct, rate, eta} (bytes,
    percent, bytes/s, 'h:mm:ss'), or None for any other line. rsync's -h counts in powers of 1000."""
    m = _PROGRESS.match(line)
    if not m:
        return None
    return {"done": _bytes(m.group(1), m.group(2)), "pct": int(m.group(3)),
            "rate": _bytes(m.group(4), m.group(5)), "eta": m.group(6)}


def progress_text(p, total):
    """'12.3 MB of 32.4 MB (38%)\\n4.5 MB/s, about 0:00:05 left' for a parse_progress result."""
    return "%s of %s (%d%%)\n%s/s, about %s left" % (human(p["done"]), human(total), p["pct"], human(p["rate"]),
                                                       p["eta"])


def pull_streaming(paths, on_line, started=None):
    """Download placeholders with asepull, calling on_line(text) for each line of its output (rsync's
    progress updates, separated by carriage returns, come as lines too). started(proc) gets the process
    (to interrupt it: proc.send_signal(signal.SIGINT)). Returns (exit code, the output's last lines)."""
    proc = subprocess.Popen(pull_command(paths), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if started:
        started(proc)
    tail, buf = [], b""
    while True:
        chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(1)
        if not chunk:
            break
        buf += chunk
        parts = re.split(rb"[\r\n]", buf)
        buf = parts.pop()                              # an unfinished line waits for the rest
        for p in parts:
            s = p.decode("utf-8", "replace")
            if s.strip():
                on_line(s)
                if parse_progress(s) is None:
                    tail = (tail + [s])[-20:]
    if buf.strip():
        s = buf.decode("utf-8", "replace")
        on_line(s)
        tail = (tail + [s])[-20:]
    proc.stdout.close()
    return proc.wait(), "\n".join(tail)
