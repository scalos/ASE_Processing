#!/usr/bin/env python3
"""aseLayout.py: move sessions written in the old flat layout into the session subfolders the settings name
(raw/, preproc/, anat/, anat_ase/, motion_qc/; docs/outputs.md, "Session layout").

  aseLayout.py migrate <allSubjDir | session folder> [--apply] [--dropQCVolumes] [--config f] [--set k=v]

Without --apply it only prints what it would do. With --apply, per session:
  - each file the settings name (session.* "file" settings in config/schema.json) found at the top level under
    its old name (the name without its folder) moves to its new name; a converted series written as .nii
    becomes .nii.gz (gzip, checked by decompressing). Settings stamps (<file>_settings.txt) follow their file;
    other ASE-grid files (*<segSuffix>.nii.gz, e.g. Scripts/makeRegionSeg.m's) go to aseGridDir.
  - never overwrites: a file whose new name exists already is left where it is, and reported.
  - provenance records move with their files; every record and fit-run manifest under the session that names
    a moved file is rewritten to the new name (MD5s that matched an uncompressed file become the .nii.gz's).
    Fit runs stay where they are (fits/<run>/, flat inside).
  - the session manifest records the migration (layout.migrations: when, the old -> new names, what was left);
    then the session sidecars and manifests are rewritten (lib/aseSidecars.py session).
  --dropQCVolumes also removes the 4D motion QC images (motion_qc/anchors_raw|mc, repdiff_raw|mc) when
  ase.preproc.motionQCVolumes is false; their summaries stay.
Refuses to write into a local mirror of the cluster (asesync): run it on the cluster.

Python 3.6 or later, standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aseConfig  # noqa: E402
import aseProvenance as prov  # noqa: E402
import aseSidecars  # noqa: E402

QC_VOLUMES = ("anchors_raw", "anchors_mc", "repdiff_raw", "repdiff_mc")


def _pattern(name):
    """Regex for a session file name's base name, %SERIES% / %ECHO% as groups."""
    rx = re.escape(os.path.basename(name))
    rx = rx.replace(re.escape("%SERIES%"), r"(?P<series>[^/_]+)").replace(re.escape("%ECHO%"), r"(?P<echo>\d+)")
    return rx


def _fill(name, m):
    out = name
    if "series" in m.groupdict():
        out = out.replace("%SERIES%", m.group("series"))
    if "echo" in m.groupdict():
        out = out.replace("%ECHO%", m.group("echo"))
    return out


def plan(session, cfg, drop_qc=False):
    """(moves [(old rel, new rel, gzip?)], conflicts [(old, new)], drops [rel]) for one session."""
    top = sorted(f for f in os.listdir(session) if os.path.isfile(os.path.join(session, f))
                 or os.path.islink(os.path.join(session, f)))
    targets = {}                                        # old top-level name -> (new rel, gzip?)
    names = [n for ns in aseConfig.session_files(cfg).values() for n in ns
             if os.path.dirname(n) and not os.path.isabs(n)]    # the rest stays at the top level
    # exact names first, then %ECHO% patterns, then %SERIES% ones (ase_%SERIES% must not take ase_base)
    names.sort(key=lambda n: ("%SERIES%" in n, "%ECHO%" in n))
    for n in names:
        alts = [(_pattern(n), False)]
        if n.endswith(".nii.gz"):                       # older sessions: the series uncompressed
            alts.append((_pattern(n[:-3]), True))
        for f in top:
            if f in targets:
                continue
            for rx, gz in alts:
                m = re.fullmatch(rx, f)
                if m:
                    targets[f] = (_fill(n, m), gz)
                    break
    # settings stamps follow their file: <stem>_settings.txt (stem without .nii[.gz] or .aff12.1D)
    stems = {}
    for old, (new, gz) in targets.items():
        for ext in (".nii.gz", ".nii", ".aff12.1D"):
            if old.endswith(ext):
                stems[old[:-len(ext)]] = os.path.dirname(new)
    for f in top:
        if f.endswith("_settings.txt") and f not in targets and f[:-len("_settings.txt")] in stems:
            targets[f] = (os.path.join(stems[f[:-len("_settings.txt")]], f), False)
    # other ASE-grid files (not named by the settings)
    s = cfg["ase"]["files"]
    if s["aseGridDir"] and s["segSuffix"]:
        for f in top:
            if f not in targets and f.endswith(s["segSuffix"] + ".nii.gz"):
                targets[f] = (os.path.join(s["aseGridDir"], f), False)
    moves, conflicts = [], []
    for old in sorted(targets):
        new, gz = targets[old]
        if os.path.lexists(os.path.join(session, new)):
            conflicts.append((old, new))
        else:
            moves.append((old, new, gz))
    drops = []
    if drop_qc and not cfg["ase"]["preproc"]["motionQCVolumes"]:
        qc = s["motionQCDir"]
        for v in QC_VOLUMES:
            drops += [os.path.relpath(f, session) for f in glob.glob(os.path.join(session, qc, v + ".nii*"))]
    return moves, conflicts, drops


# ------------------------------------------------------------------ records and manifests
def _session_rel(p, session):
    """p (absolute) relative to the session folder, or None when outside it."""
    for base in {session, os.path.realpath(session)}:
        r = os.path.relpath(os.path.normpath(p), base)
        if not r.startswith(".."):
            return r
    r = os.path.relpath(os.path.realpath(p), os.path.realpath(session))
    return None if r.startswith("..") else r


def _rewrite_records(session, moved, record_moves):
    """Rewrite every provenance record under session (at its old place; record_moves: old record -> new
    record path) so file names and inputs follow moved {old rel: (new rel, old md5, new md5)}."""
    n = 0
    for dp, dn, fn in os.walk(session):
        if os.path.basename(dp) != prov.RECORD_DIR:
            continue
        old_owner = os.path.dirname(dp)
        for f in fn:
            if not f.endswith(".json"):
                continue
            rp = os.path.join(dp, f)
            rec = aseSidecars._read_json(rp)
            if not isinstance(rec, dict):
                continue
            new_rp = record_moves.get(rp, rp)
            new_owner = os.path.dirname(os.path.dirname(new_rp))
            changed = new_rp != rp
            me = _session_rel(os.path.join(old_owner, rec.get("file") or ""), session)
            if me in moved:
                new, old_md5, new_md5 = moved[me]
                rec["file"] = os.path.join(session, new)
                out = rec.get("output")
                if old_md5 and isinstance(out, dict) and out.get("md5") == old_md5:
                    out["md5"] = new_md5
                changed = True
            elif rec.get("file") and not os.path.isabs(rec["file"]):
                rec["file"] = prov.absolute(rec["file"], os.path.dirname(os.path.dirname(new_rp)))
                changed = True
            man = rec.get("manifest")
            if man and not os.path.isabs(man):              # records hold absolute paths only
                rec["manifest"] = prov.absolute(man, old_owner)
                changed = True
            for inp in rec.get("inputs") or []:
                if not isinstance(inp, dict) or not inp.get("file"):
                    continue
                was_abs = os.path.isabs(inp["file"])
                p = inp["file"] if was_abs else os.path.join(old_owner, inp["file"])
                r = _session_rel(p, session)
                if r in moved:
                    new, old_md5, new_md5 = moved[r]
                    newp = os.path.join(session, new)
                    if was_abs:                     # an absolute path keeps its root (e.g. the cluster's)
                        newp = os.path.join(os.path.normpath(p)[:-len(r)], new)
                    inp["file"] = newp
                    if old_md5 and inp.get("md5") == old_md5:
                        inp["md5"] = new_md5
                    changed = True
                elif not was_abs:                   # records hold absolute paths only
                    inp["file"] = prov.absolute(p)
                    changed = True
            if changed:
                os.makedirs(os.path.dirname(new_rp), exist_ok=True)
                tmp = new_rp + ".tmp"
                with open(tmp, "w") as fh:
                    json.dump(rec, fh, indent=2)
                    fh.write("\n")
                os.replace(tmp, new_rp)
                if new_rp != rp:
                    os.remove(rp)
                n += 1
    return n


def _relink(x, run, session, moved):
    if isinstance(x, dict):
        return dict((k, _relink(v, run, session, moved)) for k, v in x.items())
    if isinstance(x, list):
        return [_relink(v, run, session, moved) for v in x]
    if not isinstance(x, str) or not x or "/" not in x and not x.endswith((".nii", ".gz", ".1D", ".json")):
        return x
    p = x if os.path.isabs(x) else os.path.join(run, x)
    r = _session_rel(p, session)
    if r in moved:
        new = moved[r][0]
        if os.path.isabs(x):
            return os.path.join(os.path.normpath(x)[:-len(r)], new)
        return os.path.join(session, new)
    return x


def _relink_fit_runs(session, cfg, moved):
    n = 0
    for run in sorted(glob.glob(os.path.join(session, cfg["ase"]["files"]["fitsSubdir"], "*"))):
        if not os.path.isdir(run):
            continue
        for m in glob.glob(os.path.join(run, "*_manifest.json")) + glob.glob(os.path.join(run, "config_resolved.json")):
            data = aseSidecars._read_json(m)
            if data is None:
                continue
            new = _relink(data, run, session, moved)
            if new != data:
                aseSidecars.write_manifest(m, new)
                n += 1
    return n


def _rewrite_texts(session, cfg, moved):
    """The session's own text records (settings stamps *_settings.txt, the header and motion decision JSON):
    old file names (whole tokens) become the new ones, and a gzipped file's old MD5 its new one, so the
    pipeline's change checks (which compare these) do not see a change. Returns the files rewritten."""
    names = sorted(((o, m[0]) for o, m in moved.items()), key=lambda x: -len(x[0]))
    md5s = dict((m[1], m[2]) for m in moved.values() if m[1])
    s = cfg["ase"]["files"]
    files = [os.path.join(session, s["hdrFileName"]), os.path.join(session, s["motionDecisionName"])]
    files += glob.glob(os.path.join(session, "*_settings.txt")) + glob.glob(os.path.join(session, "*", "*_settings.txt"))
    n = 0
    for f in sorted(set(files)):
        if not os.path.isfile(f) or os.path.islink(f):
            continue
        with open(f) as fh:
            t = fh.read()
        o = t
        for old, new in names:
            t = re.sub(r"(?<![\w./-])%s(?![\w.-])" % re.escape(old), new, t)
        for old, new in md5s.items():
            t = re.sub(r"\b%s\b" % old, new, t)
        if t != o:
            tmp = f + ".tmp"
            with open(tmp, "w") as fh:
                fh.write(t)
            st = os.stat(f)
            os.replace(tmp, f)
            os.utime(f, (st.st_atime, st.st_mtime))
            n += 1
    return n


def apply(session, cfg, moves, conflicts, drops, quiet=False):
    moved, record_moves = {}, {}
    for old, new, gz in moves:
        src, dst = os.path.join(session, old), os.path.join(session, new)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        old_rec = prov.record_path(src)
        if gz:
            tmpdst, old_md5, new_md5 = aseSidecars.gzip_verified(src)      # src.gz beside it, src removed
            os.replace(tmpdst, dst)
        else:
            old_md5 = new_md5 = None
            shutil.move(src, dst)
        moved[old] = (new, old_md5, new_md5)
        if os.path.isfile(old_rec):
            record_moves[old_rec] = prov.record_path(dst)
    for d in drops:
        os.remove(os.path.join(session, d))
        r = prov.record_path(os.path.join(session, d))
        if os.path.isfile(r):
            os.remove(r)
    ntxt = _rewrite_texts(session, cfg, moved)
    nrec = _rewrite_records(session, moved, record_moves)
    top_rec = os.path.join(session, prov.RECORD_DIR)
    if os.path.isdir(top_rec) and not os.listdir(top_rec):
        os.rmdir(top_rec)
    nman = _relink_fit_runs(session, cfg, moved)
    # the migration, in the session manifest (kept when the sidecars rewrite it)
    mp = os.path.join(session, "manifest.json")
    man = aseSidecars._read_json(mp) or {"kind": "session"}
    lay = man.setdefault("layout", {})
    lay.setdefault("migrations", []).append({
        "when": datetime.datetime.now().replace(microsecond=0).isoformat(), "by": "lib/aseLayout.py migrate",
        "moved": dict((o, m[0]) for o, m in moved.items()),
        "gzipped": [o for o, n, gz in moves if gz], "dropped": drops,
        "leftInPlace": dict(conflicts)})
    aseSidecars.write_manifest(mp, man)
    aseSidecars.use_settings(cfg)
    aseSidecars.do_session(session, quiet=True)
    if not quiet:
        print("  %d moved (%d gzipped), %d dropped; rewritten: %d stamp/header file(s), %d record(s), %d fit-run file(s)"
              % (len(moves), sum(1 for m in moves if m[2]), len(drops), ntxt, nrec, nman))


def sessions_under(root, aseSubjDir):
    root = os.path.abspath(root)
    if os.path.isfile(os.path.join(root, "ase_hdr.json")) or os.path.basename(root) == aseSubjDir:
        return [root]
    return sorted(d for d in glob.glob(os.path.join(root, "*", aseSubjDir)) if os.path.isdir(d))


def cmd_migrate(a):
    cfg = aseConfig.load(a.config, a.sets)
    sessions = sessions_under(a.root, cfg["ase"]["files"]["aseSubjDir"])
    if not sessions:
        sys.exit("aseLayout migrate: no session folders under %s" % a.root)
    if a.apply and prov.find_mirror(sessions[0]):
        sys.exit("aseLayout migrate: %s is in a local mirror of the cluster; run it on the cluster" % sessions[0])
    tot = [0, 0, 0, 0]
    for s in sessions:
        moves, conflicts, drops = plan(s, cfg, a.dropQCVolumes)
        if not (moves or conflicts or drops):
            continue
        print("%s: %d to move%s%s" % (os.path.relpath(s, os.path.dirname(os.path.dirname(s))), len(moves),
                                       ", %d left (new name exists)" % len(conflicts) if conflicts else "",
                                       ", %d QC volume(s) to drop" % len(drops) if drops else ""))
        if a.verbose or not a.apply:
            for old, new, gz in moves:
                print("    %s -> %s%s" % (old, new, " (gzip)" if gz else ""))
            for old, new in conflicts:
                print("    left: %s (%s exists)" % (old, new))
            for d in drops:
                print("    drop: %s" % d)
        if a.apply and (moves or drops):              # conflicts alone: nothing to do (no new record)
            apply(s, cfg, moves, conflicts, drops)
        tot = [tot[0] + 1, tot[1] + len(moves), tot[2] + len(conflicts), tot[3] + len(drops)]
    print("%s %d session(s): %d file(s) moved, %d left in place, %d QC volume(s) dropped%s"
          % ("Migrated" if a.apply else "Would migrate", tot[0], tot[1], tot[2], tot[3],
             "" if a.apply else " (dry run; --apply to do it)"))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="aseLayout.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command")
    m = sub.add_parser("migrate", help="move old flat sessions into the session subfolders")
    m.add_argument("root", help="allSubjDir, or one session folder")
    m.add_argument("--apply", action="store_true", help="do it (default: only list what would be done)")
    m.add_argument("--dropQCVolumes", action="store_true",
                   help="remove the 4D motion QC images (ase.preproc.motionQCVolumes false); their summaries stay")
    m.add_argument("--verbose", action="store_true", help="with --apply, list every file")
    m.add_argument("--config", default=None)
    m.add_argument("--set", action="append", default=[], dest="sets")
    m.set_defaults(func=cmd_migrate)
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 2
    try:
        return a.func(a)
    except aseConfig.ConfigError as e:
        sys.exit("aseLayout: %s" % e)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
