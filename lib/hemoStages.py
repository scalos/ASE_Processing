#!/usr/bin/env python3
"""hemoStages.py: the pipeline's stages, as hemoSubmit.sh submits them (docs/slurm.md), and whether a session
is ready for one (its prerequisite stage current). Python 3.6+, standard library only.

  hemoStages.py list                                   the stages: name, the stage it needs, what it does
  hemoStages.py shell STAGE                            the stage's entry as shell assignments (hemoSubmit.sh)
  hemoStages.py units STAGE [--sessions a,b] [--subset FILE]
                                                       the stage's units, one per line: source IDs for unpack and
                                                       convert, session IDs (sub-<s>_ses-<t>) otherwise. --sessions
                                                       takes either form (unpack: source IDs); default: every
                                                       session (unpack: every raw session; convert: every DICOM
                                                       session; the others: the BIDS dataset's, or FILE's)
  hemoStages.py check STAGE --units FILE [--aseSubjDir D]
                                                       per unit "<unit><TAB>ready" or "<unit><TAB><why not>";
                                                       exit 0 when all are ready, 1 when some are not
Common options: --config FILE, --set K=V.

A stage's prerequisite is the stage before it; a session is ready when that stage's outputs for it are there
and current (provenance records, lib/hemoProvenance.py):
  unpack          none (its session folder must be raw: files, and no series folders yet)
  convert         none (its DICOM folder must exist and hold series folders: unpack first)
  recon           convert: as anat; and no recon (nor attempt) yet in anatomy.fsRecon, a T1 of recon.t1
  anat            recon: converted (its conversion record), and its recon there (anatomy.fsRecon, with mri/)
  ase.preprocess  anat: every output of the anatomy stage current (hemoAnat.py check)
  ase.fit         ase.preprocess: the header and one processed file per echo there; the ASE-grid segmentations
                  and quality masks the fit uses there and current (as aseFit.sh requires); processed files
                  not stale
  ase.sweep       not checked here (the spec names the subjects; aseSweep.sh checks them)
"""
import argparse
import collections
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402
import hemoProvenance as prov  # noqa: E402
import hemoSessions  # noqa: E402


class StageError(Exception):
    pass


# name: script (bin/), how a task names its unit, whether the script writes a status file (--failFile),
# MATLAB (none / set: --set matlabCompiled=... / flags: --matlabCompiled ...), the slurm section of its
# resources, the prerequisite stage, the final job's extra step, and the unit kind.
STAGES = collections.OrderedDict([
    ("unpack", dict(script="hemoUnpack.sh", args="run", unitOpt="--sessions", failFile=0,
                    matlab="none", resources="unpack", prereq="", finish="", units="raw",
                    doc="raw DICOM sessions (unsorted files) into one folder per series (dcmunpack), one session per task")),
    ("convert", dict(script="hemoConvert.sh", args="run --noTables", unitOpt="--sessions", failFile=0,
                     matlab="none", resources="convert", prereq="", finish="tables", units="source",
                     doc="DICOM to BIDS, one DICOM session per task; the final job writes the dataset files and tables")),
    ("recon", dict(script="hemoRecon.sh", args="run", unitOpt="--sessions", failFile=0, matlab="none",
                   resources="recon", prereq="convert", finish="", units="session", select="recon",
                   doc="FreeSurfer recon-all and brainstem substructures on the session's T1, one session per task")),
    ("anat", dict(script="hemoAnat.sh", args="run", unitOpt="--sessions", failFile=0, matlab="none",
                  resources="anat", prereq="recon", finish="", units="session",
                  doc="the anatomy stage (FreeSurfer anatomy in T1 space), one session per task")),
    ("asl", dict(script="hemoAsl.sh", args="run", unitOpt="--sessions", failFile=0, matlab="none",
                 resources="asl", prereq="anat", finish="", units="session", has="perf/*_asl.nii.gz",
                 doc="ASL to CBF maps (oxford_asl), one session per task; sessions with an ASL run")),
    ("ase.preprocess", dict(script="asePreProcess.sh", args="", unitOpt="--singleSubjID", failFile=1, matlab="set",
                            resources="asePreprocess", prereq="anat", finish="cohort", units="session",
                            doc="ASE preprocessing, one session per task; the final job makes the cohort motion figure")),
    ("ase.fit", dict(script="aseFit.sh", args="", unitOpt="--singleSubjID", failFile=1, matlab="flags",
                     resources="aseFit", prereq="ase.preprocess", finish="", units="session",
                     doc="ASE fits, one session per task")),
    ("validate", dict(script="hemoConvert.sh", args="validate", unitOpt="", failFile=0, matlab="none",
                      resources="validate", prereq="", finish="", units="dataset",
                      doc="the BIDS validator on the whole dataset, one task; its report goes to the logs folder")),
    ("ase.sweep", dict(script="aseSweep.sh", args="", unitOpt="", failFile=0, matlab="flags",
                       resources="aseSweep", prereq="", finish="collect", units="sweep",
                       doc="a calibration sweep (--spec), one condition per task")),
])


def stage(name):
    if name not in STAGES:
        raise StageError("no stage %r (stages: %s)" % (name, ", ".join(STAGES)))
    return STAGES[name]


def q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


# ------------------------------------------------------------------ units
def _convert(cfg):
    import hemoConvert
    return hemoConvert, hemoConvert.Settings(cfg)


def units(cfg, name, given=(), subset=None):
    st = stage(name)
    if st["units"] == "sweep":
        raise StageError("%s: its units come from the sweep's plan (--spec)" % name)
    if st["units"] == "dataset":                      # one task for the whole dataset
        if given or subset:
            raise StageError("%s checks the whole BIDS dataset: it takes no --sessions" % name)
        return ["dataset"]
    if st["units"] == "raw":
        import hemoUnpack
        try:
            U = hemoUnpack.Settings(cfg)
            U.require()
            out = hemoUnpack.raw_sessions(U, list(given))
        except hemoUnpack.UnpackError as e:
            raise StageError(str(e))
        if not out:
            raise StageError("no raw sessions in %s (raw: files, and no series folders in %s)"
                             % (U.rawDir, U.dicomDir))
        return out
    if st["units"] == "source":
        H, S = _convert(cfg)
        if "{id}" not in (S.dicomDir or ""):
            raise StageError("convert.dicomDir must be set and hold {id} (e.g. .../raw_data/{id}/dcm)")
        allIds = H.session_ids(S)
        if not given:
            if not allIds:
                raise StageError("no DICOM sessions (convert.dicomDir %s, or convert.sessions)" % S.dicomDir)
            return allIds
        out, bad = [], []
        for g in given:
            m = hemoSessions.ID_RE.match(g)
            if m:                                       # a session ID: its source ID
                hit = [s for s in allIds if S.split_id(s) == (m.group(1), m.group(2))]
                if len(hit) != 1:
                    bad.append("%s: %s" % (g, "no DICOM session for it" if not hit else
                                           "several DICOM sessions (%s)" % ", ".join(hit)))
                    continue
                out.append(hit[0])
            elif not S.split_id(g):
                bad.append("%s: neither sub-<s>_ses-<t> nor a source ID (convert.idPattern)" % g)
            elif not os.path.isdir(S.dicomDir.replace("{id}", g)):
                bad.append("%s: no DICOM folder %s" % (g, S.dicomDir.replace("{id}", g)))
            elif not H.series_folders(S.dicomDir.replace("{id}", g)):
                bad.append("%s: no series folders in %s (raw files? submit unpack first)" % (g, S.dicomDir.replace("{id}", g)))
            else:
                out.append(g)
        if bad:
            raise StageError("%d of %d session(s) not found; nothing submitted:\n  %s" % (len(bad), len(given), "\n  ".join(bad)))
        return out
    have = hemoSessions.session_ids(cfg)
    if not given:
        out = hemoSessions.session_ids(cfg, subset) if subset else have
        if st.get("has"):                               # only the sessions with that stage's raw data
            out = [s for s in out if _has(cfg, s, st["has"])]
        if st.get("select") == "recon":                 # only the sessions with a T1 and no recon yet
            import hemoRecon
            out = hemoRecon.todo(hemoRecon.Settings(cfg), out)
            if not out:
                raise StageError("no sessions to recon (each has a recon or an attempt in anatomy.fsRecon, "
                                 "or no T1 of recon.t1)")
        if not out:
            raise StageError("no sessions in the BIDS dataset%s" % (" (" + subset + ")" if subset else ""))
        return out
    out, bad = [], []
    for g in given:
        sid = g
        if not hemoSessions.ID_RE.match(g):
            try:
                H, S = _convert(cfg)
                ids = S.split_id(g)
            except Exception:                           # noqa: BLE001 (no conversion settings: not a source ID)
                ids = None
            if not ids:
                bad.append("%s: not a session ID (sub-<subject>_ses-<session>) or source ID" % g)
                continue
            sid = hemoSessions.session_id(*ids)
        if sid not in have:
            bad.append("%s: not a session of the BIDS dataset" % g)
        else:
            out.append(sid)
    if bad:
        raise StageError("%d of %d session(s) not found; nothing submitted:\n  %s" % (len(bad), len(given), "\n  ".join(bad)))
    return out


# ------------------------------------------------------------------ readiness
def _has(cfg, sid, pattern):
    """The session's raw (BIDS) folder holds a file matching pattern."""
    sub, ses = hemoSessions.split_id(sid)
    return bool(glob.glob(os.path.join(hemoSessions.bids_root(cfg), "sub-" + sub, "ses-" + ses, pattern)))


def _first(why):
    return why[0] if why else ""


def ready_anat(cfg, sid):
    sub, ses = hemoSessions.split_id(sid)
    root = hemoSessions.bids_root(cfg)
    rec = os.path.join(root, "sourcedata", "sub-" + sub, "ses-" + ses, "convert.json")
    if not os.path.isfile(rec):
        return "not converted (no %s): submit convert first" % os.path.relpath(rec, root)
    return ""


def ready_recon(cfg, sid):
    """The session's recon is there (anatomy.fsRecon, with mri/): made by the recon stage or by hand."""
    import hemoRecon
    S = hemoRecon.Settings(cfg)
    sub, ses = hemoSessions.split_id(sid)
    r = S.recon(sub, ses)
    if os.path.isdir(os.path.join(r, "mri")):
        return ""
    if os.path.lexists(r + hemoRecon.WORK):
        return "its recon is not finished (%s%s): wait for it, or remove it by hand and submit recon" % (r, hemoRecon.WORK)
    return "no FreeSurfer recon at %s: submit recon first" % r


def ready_preprocess(cfg, sid):
    import hemoAnat
    S = hemoAnat.Settings(cfg)
    sub, ses = hemoSessions.split_id(sid)
    ok, rows = hemoAnat.outputs_state(S, sub, ses)
    if ok and rows:
        return ""
    if not rows:
        return "the anatomy stage has not run for it: submit anat first"
    bad = [(os.path.basename(p), st, why) for p, st, why in rows if st != "current"]
    p, st, why = bad[0]
    more = " (and %d more)" % (len(bad) - 1) if len(bad) > 1 else ""
    return "anatomy output %s is %s%s: %s; submit anat (with -- --overwrite if it says current)" % (
        p, st, more, _first(why))


def ready_fit(cfg, sid, aseSubjDir=None):
    sdir = os.path.join(hemoSessions.session_dir(cfg, sid) if aseSubjDir is None else
                        os.path.join(os.path.dirname(hemoSessions.session_dir(cfg, sid)), aseSubjDir))
    if not os.path.isdir(sdir):
        return "no ASE session folder %s: submit ase.preprocess first" % sdir
    files = cfg["_sessionFiles"]
    hdr = os.path.join(sdir, files["hdrFileName"][0])
    if not os.path.isfile(hdr):
        return "no header %s: submit ase.preprocess first" % os.path.relpath(hdr, sdir)
    n = int(cfg["ase"]["acquisition"]["nEchos"])
    for e in range(1, n + 1):
        f = os.path.join(sdir, files["aseProcName"][0].replace("%ECHO%", str(e)))
        if not os.path.isfile(f):
            return "no processed echo %d (%s): submit ase.preprocess first" % (e, os.path.relpath(f, sdir))
        st, why = prov.status(f)
        if st in ("stale", "probably stale"):
            return "%s is %s: %s; submit ase.preprocess" % (os.path.relpath(f, sdir), st, _first(why))
    segs = [os.path.join(sdir, x) for x in files.get("segNames_grid", [])]
    if segs and not any(os.path.isfile(x) for x in segs):
        return "no ASE-grid segmentation (%s): submit ase.preprocess first" % ", ".join(os.path.relpath(x, sdir) for x in segs)
    for f in segs + [os.path.join(sdir, x) for x in files.get("qualityMaskNames_grid", [])]:
        if os.path.isfile(f):
            st, why = prov.status(f)
            if st != "current":
                return "%s is %s: %s; submit ase.preprocess" % (os.path.relpath(f, sdir), st, _first(why))
    return ""


def check(cfg, name, ids, aseSubjDir=None):
    """[(unit, why not ready or "")]."""
    st = stage(name)
    pre = st["prereq"]
    out = []
    for u in ids:
        if st.get("has") and not _has(cfg, u, st["has"]):
            out.append((u, "no %s in its BIDS folder: nothing for %s to do" % (st["has"], name)))
            continue
        if pre == "convert":
            why = ready_anat(cfg, u)
            if not why and st.get("select") == "recon":
                import hemoRecon
                why = hemoRecon.why_not(hemoRecon.Settings(cfg), u)
        elif pre == "recon":
            why = ready_anat(cfg, u) or ready_recon(cfg, u)
        elif pre == "anat":
            why = ready_preprocess(cfg, u)
        elif pre == "ase.preprocess":
            why = ready_fit(cfg, u, aseSubjDir)
        else:
            why = ""
        out.append((u, why))
    return out


# ------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["list", "shell", "units", "check"])
    ap.add_argument("stage", nargs="?")
    ap.add_argument("--sessions", default="")
    ap.add_argument("--subset", default="")
    ap.add_argument("--units", default="", dest="unitsFile")
    ap.add_argument("--aseSubjDir", default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        if a.command == "list":
            print("%-15s %-15s %s" % ("STAGE", "NEEDS", "WHAT IT DOES"))
            for n, st in STAGES.items():
                print("%-15s %-15s %s" % (n, st["prereq"] or "-", st["doc"]))
            return 0
        if not a.stage:
            raise StageError("%s needs a stage (%s)" % (a.command, ", ".join(STAGES)))
        st = stage(a.stage)
        if a.command == "shell":
            for k in ("script", "args", "unitOpt", "failFile", "matlab", "resources", "prereq", "finish", "units"):
                print("stage_%s=%s" % (k, q(st[k])))
            return 0
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
        if a.command == "units":
            for u in units(cfg, a.stage, [s for s in a.sessions.split(",") if s], a.subset or None):
                print(u)
            return 0
        with open(a.unitsFile) as f:
            ids = [l.strip() for l in f if l.strip()]
        res = check(cfg, a.stage, ids, a.aseSubjDir)
        for u, why in res:
            print("%s\t%s" % (u, why or "ready"))
        return 1 if any(why for _, why in res) else 0
    except (StageError, hemoSessions.SessionError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
