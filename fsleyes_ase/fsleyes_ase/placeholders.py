"""asesync mirror placeholders (docs/asesync.md).

A placeholder is a 0-byte file at the cluster file's path with the extended attribute
user.asesync = "<size>\\t<mtime>" (the cluster size and modification time). Without the attribute
(another computer), a 0-byte NIfTI is just an empty file, never offered for download.
"""
import ctypes
import ctypes.util
import os
import shutil
import subprocess
import sys

XATTR = "user.asesync"
_lib = None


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


def placeholder_info(path):
    """(remote size in bytes, remote mtime) if path is an asesync placeholder, else None."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) != 0:
            return None
    except OSError:
        return None
    v = getxattr(path)
    if not v:
        return None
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
    """The command that downloads paths: asepull if installed, else the repo's asesync.py pull."""
    exe = shutil.which("asepull") or os.path.expanduser("~/.local/bin/asepull")
    if os.path.isfile(exe) and os.access(exe, os.X_OK):
        return [exe] + list(paths)
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    script = os.path.join(here, "BashFiles", "asesync", "asesync.py")
    return [sys.executable, script, "pull"] + list(paths)


def pull(paths, wait=True):
    """Download placeholders (asepull). Returns the finished CompletedProcess, or the Popen when wait=False."""
    cmd = pull_command(paths)
    if wait:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
