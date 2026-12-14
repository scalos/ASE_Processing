"""Finding the session folder and its fit runs, on any folder laid out like session_ase (the cluster,
a local session, or the asesync mirror)."""
import glob
import re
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


RUN_NAME = re.compile(r"^(\d{8})_(\d{6})(?:_(.+))?$")       # <yyyymmdd>_<hhmmss>[_<tag>]


def run_tag(run):
    """The tag of a fit run folder (its name after the timestamp), or the whole name without one."""
    name = os.path.basename(os.path.normpath(run))
    m = RUN_NAME.match(name)
    return (m.group(3) or name) if m else name


def run_info(run):
    """{name, path, date, tag} of a fit run folder, for the run lists."""
    name = os.path.basename(os.path.normpath(run))
    m = RUN_NAME.match(name)
    date = ("%s-%s-%s %s:%s" % (m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:], m.group(2)[:2], m.group(2)[2:4])
            if m else "")
    return {"name": name, "path": run, "date": date, "tag": run_tag(run)}


def find_run(session, spec):
    """The fit run of a session that spec names: a folder path, a folder name, or a tag (the name after
    the timestamp). Raises ValueError, listing the runs, when it names none or several."""
    if os.path.isdir(spec) and fit_manifest(spec):
        return os.path.abspath(spec)
    runs = [r for r in fit_runs(session) if fit_manifest(r)]
    hit = [r for r in runs if os.path.basename(r) == spec] or [r for r in runs if run_tag(r) == spec]
    if len(hit) == 1:
        return hit[0]
    names = "\n  ".join(os.path.basename(r) for r in runs) or "(none)"
    if hit:
        raise ValueError("%d fit runs are tagged %s; give the folder name:\n  %s"
                         % (len(hit), spec, "\n  ".join(os.path.basename(r) for r in hit)))
    raise ValueError("no fit run %s in %s; its runs:\n  %s" % (spec, session, names))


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
    for c in (d, os.path.dirname(d)):               # the run folder, or one of its group folders (maps/ ...)
        if os.path.basename(os.path.dirname(c)) == "fits" and fit_manifest(c):
            return c
    return None
