"""Files of a session, a fit run or a group run, as their records name them (no searching on disk).

A preset names a file by a record key:
  session:<setting>      a session file by its settings name (session manifest, layout.names: baseName,
                         aseProcName, segNames_grid, ...); "echo": k fills %ECHO%, "select": text keeps the
                         names that contain it (segNames_grid with "aparc_aseg")
  motion_qc:<glob>       a motion QC file by name (the motion_qc manifest's files)
  fit:<key glob>         a file of the chosen fit run by its manifest key (OEF, SNR_e*, aseSorted)
  painted:<column glob>  a painted map of a group run by its column (painted_manifest.json maps)
  source:<source glob>.<measure glob>   a regional source's volume of the session's subject (hemoRegionStats:
                         the source's manifest.json, kind "regional source", in a folder beside the session);
                         <source glob>.labels: its label volumes ("select": text keeps the names containing it);
                         <source glob>.background: the anatomy its volumes belong on (regional.sources.<s>.background)
A key the records do not hold resolves to nothing: the preset reports it missing.

Recorded paths are absolute on the machine that wrote them (the cluster); here they are found by name in the
folder of the record that lists them (a fit run and its group folders, the painting's folder), which also
covers the asesync mirror and a copied run. Session settings names are relative to the session folder.
"""
import fnmatch
import json
import os

from . import sidecar

KINDS = ("session", "motion_qc", "fit", "painted", "source")


def _json(f):
    try:
        with open(f) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _exists(f):
    return bool(f) and (os.path.isfile(f) or os.path.islink(f))


def split_key(key):
    """("fit", "OEF") from "fit:OEF"; (None, key) when it names no record kind."""
    k, sep, rest = (key or "").partition(":")
    return (k, rest) if sep and k in KINDS else (None, key)


# ------------------------------------------------------------------ session
def session_manifest(session):
    m = _json(os.path.join(session, "manifest.json"))
    return m if isinstance(m, dict) and m.get("kind") == "session" else None


def session_names(session):
    """{setting: [names relative to the session]} from the session manifest (empty without one)."""
    names = ((session_manifest(session) or {}).get("layout") or {}).get("names") or {}
    return {k: ([v] if isinstance(v, str) else list(v)) for k, v in names.items()}


def session_files(session, setting, echo=None, select=None):
    """Files of a session setting that exist here, in the order the settings list them."""
    out = []
    for n in session_names(session).get(setting, []):
        if select and select not in os.path.basename(n):
            continue
        if "%ECHO%" in n:
            if echo is None:
                continue                        # a per-echo name needs the echo
            n = n.replace("%ECHO%", str(echo))
        if "%" in n:                            # other placeholders (%SERIES%): not a single file
            continue
        f = os.path.join(session, n)
        if _exists(f):
            out.append(f)
    return out


def motion_qc_dir(session):
    """The session's motion QC folder: the one of its folders whose manifest is of kind motion_qc."""
    for d in ((session_manifest(session) or {}).get("layout") or {}).get("folders") or []:
        m = _json(os.path.join(session, d, "manifest.json"))
        if isinstance(m, dict) and m.get("kind") == "motion_qc":
            return os.path.join(session, d)
    return None


def motion_qc_files(session, pattern):
    d = motion_qc_dir(session)
    if not d:
        return []
    names = [os.path.basename(e.get("file", "")) for e in (_json(os.path.join(d, "manifest.json")) or {}).get("files", [])
             if isinstance(e, dict)]
    return [os.path.join(d, n) for n in sorted(names) if fnmatch.fnmatchcase(n, pattern) and _exists(os.path.join(d, n))]


# ------------------------------------------------------------------ fit run
def fit_paths(run):
    """{key: recorded path} of a fit run's manifest (strings only)."""
    from . import session as sess
    mf = sess.fit_manifest(run) if run else None
    paths = ((_json(mf) or {}).get("paths") or {}) if mf else {}
    return {k: v for k, v in paths.items() if isinstance(v, str) and v}


def fit_file(run, key):
    """A fit run's file by its manifest key, as a path here, or None."""
    p = fit_paths(run).get(key)
    if not p:
        return None
    return sidecar.resolve_nifti(p, run) or sidecar.resolve_file(p, run)


def fit_files(run, pattern):
    """Files of the run whose manifest keys match pattern, in key order."""
    out = []
    for k in sorted(fit_paths(run)):
        if fnmatch.fnmatchcase(k, pattern):
            f = fit_file(run, k)
            if f:
                out.append(f)
    return out


def fit_key_of(run, path):
    """The manifest key of a file of the run, or None."""
    a = os.path.abspath(path)
    for k in fit_paths(run):
        if fit_file(run, k) == a:
            return k
    return None


# ------------------------------------------------------------------ group run
def painted_files(group, pattern):
    """Painted maps of a group run whose columns match pattern, sorted by column (as their file names
    sorted before)."""
    from . import regions
    g = regions.GroupRun(group)
    out = []
    for c in sorted((g.manifest.get("maps") or {}).keys()):
        if fnmatch.fnmatchcase(c, pattern):
            f = g.map_file(c)
            if f:
                out.append(f)
    return out


# ------------------------------------------------------------------ regional sources
def source_records(session):
    """{source name: (folder, manifest)} of the regional sources of the session's subject: the folders beside
    the session holding a manifest of kind "regional source" (hemoRegionStats.sh), found by their record."""
    subj = os.path.dirname(os.path.abspath(session))
    out = {}
    try:
        kids = sorted(os.listdir(subj))
    except OSError:
        return out
    for d in kids:
        f = os.path.join(subj, d, "manifest.json")
        m = _json(f) if os.path.isfile(f) else None
        if isinstance(m, dict) and m.get("kind") == "regional source" and m.get("source"):
            out[str(m["source"])] = (os.path.join(subj, d), m)
    return out


def _background(rec, folder):
    """A source's recorded background: as recorded if it is here, else looked up in the mirror the source
    folder is in (the recorded path's tail below the folder the subject folders are in)."""
    if not rec:
        return None
    if _exists(rec):
        return rec
    from . import regions
    return regions.resolve_recorded(rec, folder)


def source_files(session, spec, select=None):
    """Files of the subject's regional sources: spec "<source glob>.<measure glob>" (measures, in the order
    the manifest lists them), "<source glob>.labels" (label volumes) or "<source glob>.background" (its
    anatomy); each as its record names it, relocated into the source's folder (sidecar.relocate; the
    background, outside the subject, as the mirror holds it)."""
    src_pat, _, what = spec.partition(".")
    out = []
    for name, (d, m) in sorted(source_records(session).items()):
        if not fnmatch.fnmatchcase(name, src_pat or "*"):
            continue
        if what == "background":
            f = _background(m.get("background"), d)
            if f and f not in out:
                out.append(f)
            continue
        if what == "labels":
            recs = [x.get("file") for x in m.get("labels") or [] if isinstance(x, dict)]
        else:
            recs = [v.get("file") for k, v in (m.get("measures") or {}).items()
                    if isinstance(v, dict) and fnmatch.fnmatchcase(k, what or "*")]
        for r in recs:
            f = sidecar.relocate(r, d) if r else None
            if f and _exists(f) and (not select or select in os.path.basename(f)):
                out.append(f)
    return out


# ------------------------------------------------------------------ any
def resolve(item, folder, run=None):
    """The files a preset item's key names (folder: the session, or the group run for painted:)."""
    kind, rest = split_key(item.get("key", ""))
    if kind == "session":
        return session_files(folder, rest, item.get("echo"), item.get("select"))
    if kind == "motion_qc":
        return motion_qc_files(folder, rest)
    if kind == "fit":
        return fit_files(run, rest) if run else []
    if kind == "painted":
        return painted_files(folder, rest)
    if kind == "source":
        return source_files(folder, rest, item.get("select"))
    return []


def key_of(session, path):
    """A preset item naming path by its record ({"key": ..., "echo"/"select"}), or None when no record
    names it (a fit run file by its manifest key, a session file by its setting, a motion QC file by name)."""
    from . import session as sess
    a = os.path.abspath(path)
    run = sess.fit_run_of(a)
    if run:
        k = fit_key_of(run, a)
        return {"key": "fit:" + k} if k else None
    for setting, names in session_names(session).items():
        for n in names:
            if "%ECHO%" in n:
                d, b = os.path.split(n)
                pre, _, post = b.partition("%ECHO%")
                ab = os.path.basename(a)
                if (os.path.dirname(a) == os.path.join(session, d) and ab.startswith(pre) and ab.endswith(post)
                        and ab[len(pre):len(ab) - len(post)].isdigit()):
                    return {"key": "session:" + setting, "echo": int(ab[len(pre):len(ab) - len(post)])}
            elif "%" not in n and os.path.join(session, n) == a:
                it = {"key": "session:" + setting}
                if len(names) > 1:
                    it["select"] = os.path.basename(n).split(".")[0]
                return it
    d = motion_qc_dir(session)
    if d and os.path.dirname(a) == d and a in motion_qc_files(session, os.path.basename(a)):
        return {"key": "motion_qc:" + os.path.basename(a)}
    return None
