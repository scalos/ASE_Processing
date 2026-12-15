#!/usr/bin/env python3
"""aseSources.py: regional sources, per-subject volumes from outside the ASE pipeline cut into regions
(aseRegionStats.sh runs it; docs/regional-sources.md).

  aseSources.py prepare --source <name> [--subjects a,b] [--overwrite] [--dryRun] --jobs <file> [config options]
      For each subject: find its volumes and labels (the source's patterns in regional.sources), link
      them into <allSubjDir>/<subj>/session_<name>/inputs/ (AFNI datasets are converted to NIfTI there),
      and add a job for the region table to <file> (JSON, for aseMatlab regionStats). A subject whose
      table is current (its record matches its inputs) is skipped unless --overwrite.
  aseSources.py record --jobs <file> [config options]
      After MATLAB: the provenance record of each table it wrote, and each session's manifest.json.
  aseSources.py list [config options]
      The sources and their measures.

Config options: --config <study file>, --set key=value (repeatable), as lib/aseConfig.py.
A session holds inputs/ (links, converted labels), tables/<name>_ROI_Stats.csv (one row per LUT region:
nVox, then <measure> and <measure>_med for each measure), tables/provenance/, and manifest.json. Every path
in records and the manifest is absolute. Python 3.6 or later, standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aseConfig      # noqa: E402
import aseProvenance  # noqa: E402

SOURCE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")          # no "_": <source>_<measure> stays readable
MEASURE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
AFNI = re.compile(r"\+(orig|tlrc|acpc)(\.HEAD|\.BRIK(\.gz)?)?$")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SourceError(Exception):
    pass


# ------------------------------------------------------------------ definitions
def sources(cfg):
    return cfg.get("regional", {}).get("sources") or {}


def source_def(cfg, name):
    """The source's definition, checked: {"doc", "measures": {name: [patterns]}, "labels": [patterns], "luts": [paths],
    "background": pattern or ""}."""
    all_ = sources(cfg)
    if name not in all_:
        raise SourceError("no regional source %r (regional.sources: %s)" % (name, ", ".join(all_) or "none"))
    if not SOURCE_NAME.match(name):
        raise SourceError("source name %r: letters and digits only, starting with a letter" % name)
    d = all_[name]
    if not isinstance(d, dict):
        raise SourceError("regional.sources.%s must be an object" % name)
    unknown = set(d) - {"doc", "measures", "labels", "luts", "background"}
    if unknown:
        raise SourceError("regional.sources.%s: unknown key(s) %s (doc, measures, labels, luts, background)" % (name, ", ".join(sorted(unknown))))
    bg = d.get("background") or ""
    if not isinstance(bg, str):
        raise SourceError("regional.sources.%s.background: a path pattern" % name)
    m = d.get("measures")
    if not isinstance(m, dict) or not m:
        raise SourceError("regional.sources.%s.measures: give at least one {name: pattern}" % name)
    measures = {}
    for k, v in m.items():
        if not MEASURE_NAME.match(k):
            raise SourceError("regional.sources.%s: measure name %r: letters, digits and _, starting with a letter" % (name, k))
        pats = [v] if isinstance(v, str) else v
        if not isinstance(pats, list) or not pats or not all(isinstance(p, str) and p for p in pats):
            raise SourceError("regional.sources.%s.measures.%s: a pattern or a list of patterns" % (name, k))
        measures[k] = pats
    labels = d.get("labels")
    labels = [labels] if isinstance(labels, str) else labels
    if not isinstance(labels, list) or not labels or not all(isinstance(p, str) and p for p in labels):
        raise SourceError("regional.sources.%s.labels: give the label volume pattern(s) (each source brings its own)" % name)
    root = cfg["paths"]["allSubjDir"]
    luts = d.get("luts") or cfg["paths"]["segLUTs"]
    luts = [p.strip() for p in (luts.split(",") if isinstance(luts, str) else luts) if p.strip()]
    luts = [p if os.path.isabs(p) else os.path.join(root, p) for p in luts]
    if not luts:
        raise SourceError("regional.sources.%s: no LUT (set its luts, or paths.segLUTs)" % name)
    return {"doc": d.get("doc", ""), "measures": measures, "labels": labels, "luts": luts, "background": bg}


def set_background(manifest, background):
    """Write the background into an existing source manifest (a subject whose table is up to date), so a
    background added to the settings reaches it without redoing the table. No manifest: nothing."""
    try:
        with open(manifest) as fh:
            m = json.load(fh)
    except (OSError, ValueError):
        return
    if m.get("background") == background:
        return
    if background:
        m["background"] = background
    else:
        m.pop("background", None)
    tmp = manifest + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(m, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, manifest)


def find(pattern, subj, root):
    """The one file a pattern matches for a subject: (path, None) or (None, reason)."""
    p = pattern.replace("{subj}", subj)
    if not os.path.isabs(p):
        p = os.path.join(root, p)
    p = os.path.normpath(p)
    hits = sorted(glob.glob(p))
    if len(hits) == 1:
        return hits[0], None
    return None, ("no file matches %s" % p) if not hits else \
        ("%d files match %s: %s" % (len(hits), p, ", ".join(os.path.basename(h) for h in hits)))


def find_any(patterns, subj, root):
    """The first of several patterns that matches one file."""
    why = []
    for pat in patterns:
        f, w = find(pat, subj, root)
        if f:
            return f, None
        why.append(w)
    return None, "; ".join(why)


def subjects_of(cfg, given):
    if given:
        return [s.strip() for s in given.split(",") if s.strip()]
    dl = cfg["paths"]["dataList"]
    dl = dl if os.path.isabs(dl) else os.path.join(cfg["paths"]["allSubjDir"], dl)
    out = []
    with open(dl) as fh:
        for line in fh:
            w = line.split()
            if w and not w[0].startswith("#"):
                out.append(w[0])
    return out


def session_dir(root, subj, name):
    return os.path.join(root, subj, "session_" + name)


def table_path(sess, name):
    return os.path.join(sess, "tables", name + "_ROI_Stats.csv")


# ------------------------------------------------------------------ inputs
def is_afni(path):
    return bool(AFNI.search(path))


def afni_parts(path):
    """HEAD and BRIK (or BRIK.gz) of an AFNI dataset."""
    base = AFNI.sub(lambda m: "+" + m.group(1), path)
    brik = [base + ".BRIK", base + ".BRIK.gz"]
    return [base + ".HEAD"] + [b for b in brik if os.path.exists(b)][:1]


def nifti_name(path):
    """inputs/ name of a label volume: its own stem, as NIfTI."""
    b = os.path.basename(path)
    b = AFNI.sub("", b)
    return aseProvenance.stem(b) + (".nii" if b.endswith(".nii") else ".nii.gz")


def link(target, dest):
    """dest -> target, relative (so the link also resolves in a mirror or copy of allSubjDir)."""
    rel = os.path.relpath(target, os.path.dirname(dest))
    if os.path.islink(dest) and os.readlink(dest) == rel:
        return
    if os.path.lexists(dest):
        os.remove(dest)
    os.symlink(rel, dest)


def convert(src, dest):
    """An AFNI dataset as NIfTI (3dAFNItoNIFTI), with its record; redone when its record is not current."""
    if os.path.isfile(dest) and aseProvenance.status(dest)[0] == "current":
        return
    if not shutil.which("3dAFNItoNIFTI"):
        raise SourceError("%s is an AFNI dataset: converting it needs AFNI (3dAFNItoNIFTI) on the PATH" % src)
    head = afni_parts(src)[0]
    tmp = dest + ".tmp.nii.gz" if dest.endswith(".gz") else dest + ".tmp.nii"
    r = subprocess.run(["3dAFNItoNIFTI", "-prefix", tmp, head], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    if r.returncode != 0 or not os.path.isfile(tmp):
        raise SourceError("3dAFNItoNIFTI failed for %s:\n%s" % (head, r.stdout.strip()))
    os.replace(tmp, dest)
    write_record(dest, "3dAFNItoNIFTI", afni_parts(src), {}, "the AFNI dataset %s as NIfTI" % os.path.basename(head))


def code_version():
    try:
        r = subprocess.run(["git", "-C", REPO, "describe", "--always", "--dirty"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True)
        return r.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def write_record(path, made_by, inputs, settings, description=None, manifest=None):
    rec = {"file": aseProvenance.absolute(path), "madeBy": made_by,
           "made": datetime.datetime.now().replace(microsecond=0).isoformat(), "code": code_version(),
           "settings": settings,
           "inputs": [{"file": aseProvenance.absolute(i), "md5": aseProvenance.md5(i)} for i in inputs],
           "output": {"md5": aseProvenance.md5(path)}}
    if description:
        rec["description"] = description
    if manifest:
        rec["manifest"] = aseProvenance.absolute(manifest)
    aseProvenance.save_record(path, rec)


# ------------------------------------------------------------------ commands
def recorded_measures(table):
    """The measure names a table was made with (its record's settings), or None."""
    rec = aseProvenance.load_record(table) if os.path.isfile(table) else None
    m = ((rec or {}).get("settings") or {}).get("measures")
    return [x for x in str(m).split(",") if x] if m is not None else None


def prepare(cfg, a):
    name = a.source
    d = source_def(cfg, name)
    root = cfg["paths"]["allSubjDir"]
    for lut in d["luts"]:
        if not os.path.isfile(lut):
            raise SourceError("LUT not found: %s" % lut)
    jobs, skipped, failed, notes = [], [], [], []
    for subj in subjects_of(cfg, a.subjects):
        if not os.path.isdir(os.path.join(root, subj)):
            failed.append((subj, "no subject folder in %s" % root))
            continue
        why, files, lacking = [], {}, []
        for m, pats in d["measures"].items():
            f, w = find_any(pats, subj, root)
            if f:
                files[m] = f
            else:
                lacking.append("%s (%s)" % (m, w))
        if not files:
            why.append("no measure found: " + "; ".join(lacking))
        labels = []
        for pat in d["labels"]:
            f, w = find(pat, subj, root)
            if f:
                labels.append(f)
            else:
                why.append("labels: %s" % w)
        bg = ""
        if d["background"]:
            bg, w = find(d["background"], subj, root)
            if not bg:
                why.append("background: %s" % w)
        if why:
            failed.append((subj, "; ".join(why)))
            continue
        if lacking:
            notes.append((subj, "; ".join(lacking)))
        sess = session_dir(root, subj, name)
        table = table_path(sess, name)
        old = recorded_measures(table)
        if (os.path.isfile(table) and not a.overwrite and old == list(files)
                and aseProvenance.status(table)[0] == "current"):
            skipped.append(subj)
            if not a.dryRun:
                set_background(os.path.join(sess, "manifest.json"), aseProvenance.absolute(bg) if bg else "")
            continue
        if a.dryRun:
            jobs.append({"subject": subj, "table": table, "measures": files, "labels": labels, "background": bg})
            continue
        inp = os.path.join(sess, "inputs")
        os.makedirs(inp, exist_ok=True)
        for m in set(old or []) - set(files):            # a measure renamed or dropped: its old link goes
            for ext in (".nii.gz", ".nii"):
                f = os.path.join(inp, m + ext)
                if os.path.islink(f) or os.path.isfile(f):
                    os.remove(f)
        os.makedirs(os.path.dirname(table), exist_ok=True)
        try:
            vol = {}
            for m, f in files.items():
                if is_afni(f):
                    dest = os.path.join(inp, m + ".nii.gz")
                    convert(f, dest)
                else:
                    dest = os.path.join(inp, m + (".nii" if f.endswith(".nii") else ".nii.gz"))
                    link(f, dest)
                vol[m] = dest
            lab = []
            for f in labels:
                dest = os.path.join(inp, nifti_name(f))
                if is_afni(f):
                    convert(f, dest)
                else:
                    link(f, dest)
                lab.append(dest)
        except SourceError as e:
            failed.append((subj, str(e)))
            continue
        jobs.append({"subject": subj, "session": sess, "table": table, "source": name,
                     "measureNames": list(vol), "measureFiles": [vol[m] for m in vol],
                     "targets": [files[m] for m in vol], "labelFiles": lab, "labelTargets": labels,
                     "luts": d["luts"], "background": bg})
    with open(a.jobs, "w") as fh:
        json.dump({"source": name, "doc": d["doc"], "started": datetime.datetime.now().timestamp(),
                   "jobs": jobs}, fh, indent=1)
    print("Source %s: %d subject(s) to do, %d up to date, %d without inputs" % (name, len(jobs), len(skipped), len(failed)))
    for j in jobs:
        print("  %s %s" % ("would do" if a.dryRun else "do", j["subject"]))
        if a.dryRun:
            for m, f in j["measures"].items():
                print("      %-10s %s" % (m, f))
            for f in j["labels"]:
                print("      %-10s %s" % ("labels", f))
            if j["background"]:
                print("      %-10s %s" % ("background", j["background"]))
    if skipped:
        print("  up to date (--overwrite to redo): %s" % ", ".join(skipped))
    for s, w in failed:
        print("  skipped %s: %s" % (s, w))
    for s, w in notes:
        print("  note %s: without %s (that measure is missing from its table)" % (s, w))
    return 0


def record(cfg, a):
    with open(a.jobs) as fh:
        J = json.load(fh)
    ok, bad = [], []
    for j in J["jobs"]:
        t = j["table"]
        if not os.path.isfile(t) or os.path.getmtime(t) < J["started"]:
            bad.append(j["subject"])
            continue
        man = os.path.join(j["session"], "manifest.json")
        write_record(t, "aseRegionStats", j["measureFiles"] + j["labelFiles"] + j["luts"],
                     {"source": j["source"], "measures": ",".join(j["measureNames"])},
                     "regional values of source %s (mean and median per region)" % j["source"], man)
        m = {"kind": "regional source", "source": j["source"], "doc": J.get("doc", ""), "subject": j["subject"],
             "created": datetime.datetime.now().replace(microsecond=0).isoformat(),
             "measures": {n: {"file": aseProvenance.absolute(f), "from": aseProvenance.absolute(s)}
                          for n, f, s in zip(j["measureNames"], j["measureFiles"], j["targets"])},
             "labels": [{"file": aseProvenance.absolute(f), "from": aseProvenance.absolute(s)}
                        for f, s in zip(j["labelFiles"], j["labelTargets"])],
             "luts": [aseProvenance.absolute(p) for p in j["luts"]],
             "table": aseProvenance.absolute(t)}
        if j.get("background"):
            m["background"] = aseProvenance.absolute(j["background"])
        tmp = man + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(m, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, man)
        ok.append(j["subject"])
    print("Region tables: %d written%s" % (len(ok), "" if not bad else "; failed: " + ", ".join(bad)))
    return 1 if bad else 0


def list_(cfg, a):
    all_ = sources(cfg)
    if not all_:
        print("No regional sources (regional.sources).")
    for name in all_:
        d = source_def(cfg, name)
        print("%s: %s" % (name, d["doc"]))
        for m, pats in d["measures"].items():
            print("  %s.%s  %s" % (name, m, " | ".join(pats)))
        print("  labels  %s" % ", ".join(d["labels"]))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="aseSources.py", description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["prepare", "record", "list"])
    ap.add_argument("--source")
    ap.add_argument("--subjects", default="")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--dryRun", action="store_true")
    ap.add_argument("--jobs")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = aseConfig.load(a.config, a.sets)
        if a.command == "prepare":
            if not a.source or not a.jobs:
                ap.error("prepare needs --source and --jobs")
            return prepare(cfg, a)
        if a.command == "record":
            if not a.jobs:
                ap.error("record needs --jobs")
            return record(cfg, a)
        return list_(cfg, a)
    except (SourceError, aseConfig.ConfigError, OSError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
