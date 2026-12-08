"""Finding the session folder and its fit runs, on any folder laid out like session_ase (the cluster,
a local session, or the asesync mirror)."""
import glob
import os

from . import sidecar


def is_session_dir(d):
    return os.path.isfile(os.path.join(d, "ase_hdr.json")) or os.path.isfile(os.path.join(d, "manifest.json")) \
        and (sidecar.read_json(os.path.join(d, "manifest.json")) or {}).get("kind") == "session"


def session_root(path):
    """The session folder containing path (a file or folder), or None."""
    d = os.path.abspath(path if os.path.isdir(path) else os.path.dirname(path))
    while True:
        if is_session_dir(d):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def find_session(path):
    """A session folder from a session folder, a subject folder (containing session_ase), or a file inside."""
    p = os.path.abspath(path)
    if os.path.isdir(p) and not is_session_dir(p) and is_session_dir(os.path.join(p, "session_ase")):
        return os.path.join(p, "session_ase")
    return session_root(p)


def fit_runs(session):
    """Fit run folders of a session, oldest first (names start with the run timestamp)."""
    runs = [d for d in glob.glob(os.path.join(session, "fits", "*")) if os.path.isdir(d)]
    return sorted(runs, key=lambda d: os.path.basename(d))


def fit_manifest(run):
    m = sorted(glob.glob(os.path.join(run, "*_manifest.json")))
    return m[0] if m else None


def latest_run(session, tag=None):
    """Newest fit run with a manifest (optionally whose name ends with _<tag>)."""
    for r in reversed(fit_runs(session)):
        if tag and not os.path.basename(r).endswith("_" + tag):
            continue
        if fit_manifest(r):
            return r
    return None


def fit_run_of(path):
    """The fit run folder an image belongs to, from its sidecar's manifest, or None."""
    mp = sidecar.manifest_path(path)
    if mp and sidecar.is_fit_manifest(sidecar.read_json(mp)):
        return os.path.dirname(mp)
    d = os.path.dirname(os.path.abspath(path))
    if os.path.basename(os.path.dirname(d)) == "fits" and fit_manifest(d):
        return d
    return None
