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
    """A session folder from a session folder, a subject folder (holding one session folder: settings
    paths.aseSubjDir, recognized by its record, not its name), or a file inside."""
    p = os.path.abspath(path)
    if os.path.isdir(p) and not is_session_dir(p):
        kids = [os.path.join(p, d) for d in sorted(os.listdir(p)) if not d.startswith(".")]
        kids = [d for d in kids if os.path.isdir(d) and is_session_dir(d)]
        if len(kids) == 1:
            return kids[0]
    return session_root(p)


def subject_of(session):
    """The subject a session folder belongs to, as group tables name subjects: its manifest's "session",
    else the name of the folder holding it."""
    m = sidecar.read_json(os.path.join(session, "manifest.json")) or {}
    if m.get("kind") == "session" and isinstance(m.get("session"), str) and m["session"]:
        return m["session"]
    ses = os.path.dirname(os.path.abspath(session))           # .../sub-<s>/ses-<t>/<folder>: sub-<s>_ses-<t>
    sub = os.path.dirname(ses)
    if os.path.basename(ses).startswith("ses-") and os.path.basename(sub).startswith("sub-"):
        return "%s_%s" % (os.path.basename(sub), os.path.basename(ses))
    return os.path.basename(ses)


def fits_dir(session):
    """The session's fit runs folder: where its manifest's fitRuns are (the settings' ase.files.fitsSubdir when
    it was written), else "fits" (sessions without a manifest, or no fit run yet)."""
    m = sidecar.read_json(os.path.join(session, "manifest.json")) or {}
    runs = m.get("fitRuns") if m.get("kind") == "session" else None
    for r in runs or []:
        if isinstance(r, str) and r:
            parent = os.path.dirname(r.replace("\\", "/").rstrip("/"))
            name = os.path.basename(os.path.normpath(session))
            parts = parent.split("/")
            if name in parts:                              # the part after the session folder (fits)
                rel = parts[len(parts) - parts[::-1].index(name):]
                if rel:
                    return os.path.join(session, *rel)
    return os.path.join(session, "fits")


def fit_runs(session):
    """Fit run folders of a session, oldest first (names start with the run timestamp): the folders of its
    fits folder (fits_dir) that hold a fit manifest. The session manifest's fitRuns lists the runs made before
    it was written (at preprocessing), so newer runs are found in the folder."""
    d = fits_dir(session)
    runs = [r for r in glob.glob(os.path.join(d, "*")) if os.path.isdir(r) and fit_manifest(r)]
    return sorted(runs, key=lambda r: os.path.basename(r))


_IS_FIT = {}                                          # manifest path -> (mtime, size, is a fit record)


def _is_fit_record(m):
    try:
        st = os.stat(m)
    except OSError:
        return False
    hit = _IS_FIT.get(m)
    if hit is None or hit[:2] != (st.st_mtime, st.st_size):
        hit = (st.st_mtime, st.st_size, sidecar.is_fit_manifest(sidecar.read_json(m)))
        _IS_FIT[m] = hit
    return hit[2]


def fit_manifest(run):
    """The fit manifest of a run folder (<outputPrefix>_manifest.json, its fit record), or None."""
    for m in sorted(glob.glob(os.path.join(run, "*_manifest.json"))):
        if _is_fit_record(m):
            return m
    return None


def is_fit_run(d):
    return os.path.isdir(d) and fit_manifest(d) is not None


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
        if fit_manifest(c):
            return c
    return None
