#!/usr/bin/env python3
"""hemoSources.py: regional sources, per-subject volumes from outside the ASE pipeline cut into regions
(hemoRegionStats.sh runs it; docs/regional-sources.md).

  hemoSources.py prepare --source <name> [--subjects a,b] [--overwrite] [--dryRun] --jobs <file> [config options]
      For each subject: find its volumes and labels (the source's patterns in regional.sources), link
      them into <allSubjDir>/sub-<s>/ses-<t>/<name>/inputs/ (AFNI datasets are converted to NIfTI there),
      and add a job for the region table to <file> (JSON, for hemoMatlab regionStats). A subject whose
      table is current (its record matches its inputs and the source's settings) is skipped unless --overwrite.
      Normalized measures (the source's "normalized", by a reference of regional.references) are made
      in MATLAB as volumes in <name>/maps/, and are columns of the table like the others.
  hemoSources.py record --jobs <file> [config options]
      After MATLAB: the provenance record of each table it wrote, and each session's manifest.json.
  hemoSources.py list [config options]
      The sources and their measures.

Config options: --config <study file>, --set key=value (repeatable), as lib/hemoConfig.py.
A session holds inputs/ (links, converted labels), tables/<name>_ROI_Stats.csv (one row per LUT region:
nVox, then <measure> and <measure>_med for each measure), tables/provenance/, maps/ (normalized volumes, each
with its record) and manifest.json. Every path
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
import hemoConfig      # noqa: E402
import hemoProvenance  # noqa: E402
import hemoSessions  # noqa: E402

SOURCE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")          # no "_": <source>_<measure> stays readable
MEASURE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
AFNI = re.compile(r"\+(orig|tlrc|acpc)(\.HEAD|\.BRIK(\.gz)?)?$")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


NORM_OPS = ("divide", "subtract", "zscore")
NORM_STATS = ("mean", "median")


class SourceError(Exception):
    pass


# ------------------------------------------------------------------ definitions
def sources(cfg):
    return cfg.get("regional", {}).get("sources") or {}


def references(cfg):
    """regional.references, checked: {name: [region name patterns]} (fnmatch-style: * and ?)."""
    refs = cfg.get("regional", {}).get("references") or {}
    if not isinstance(refs, dict):
        raise SourceError("regional.references must be an object {name: [region name patterns]}")
    out = {}
    for k, v in refs.items():
        pats = [v] if isinstance(v, str) else v
        if not isinstance(pats, list) or not pats or not all(isinstance(p, str) and p for p in pats):
            raise SourceError("regional.references.%s: a region name pattern or a list of them" % k)
        out[k] = pats
    return out


def normalized_def(cfg, name, d, measures):
    """The source's normalized measures, checked: {name: {"measure", "by", "regions", "op", "stat"}}."""
    n = d.get("normalized") or {}
    if not isinstance(n, dict):
        raise SourceError("regional.sources.%s.normalized: an object {name: {measure, by, op, stat}}" % name)
    refs = references(cfg) if n else {}
    out = {}
    for k, r in n.items():
        where = "regional.sources.%s.normalized.%s" % (name, k)
        if not MEASURE_NAME.match(k):
            raise SourceError("%s: letters, digits and _, starting with a letter" % where)
        if k in measures:
            raise SourceError("%s: the name of a measure of the source" % where)
        if not isinstance(r, dict):
            raise SourceError("%s: an object {measure, by, op, stat}" % where)
        unknown = set(r) - {"measure", "by", "op", "stat"}
        if unknown:
            raise SourceError("%s: unknown key(s) %s (measure, by, op, stat)" % (where, ", ".join(sorted(unknown))))
        if r.get("measure") not in measures:
            raise SourceError("%s.measure: one of the source's measures (%s)" % (where, ", ".join(measures)))
        if r.get("by") not in refs:
            raise SourceError("%s.by: one of regional.references (%s)" % (where, ", ".join(refs) or "none defined"))
        op = r.get("op", "divide")
        stat = r.get("stat", "median")
        if op not in NORM_OPS:
            raise SourceError("%s.op: %s" % (where, ", ".join(NORM_OPS)))
        if stat not in NORM_STATS:
            raise SourceError("%s.stat: %s" % (where, ", ".join(NORM_STATS)))
        out[k] = {"measure": r["measure"], "by": r["by"], "regions": refs[r["by"]], "op": op, "stat": stat}
    return out


# folder names a session uses or BIDS reserves for its own data: never a source's name (lower case)
BIDS_DATATYPES = ("anat", "func", "dwi", "fmap", "perf", "beh", "eeg", "meg", "ieeg", "pet", "micr", "nirs", "motion",
                  "mrs")


def reserved_folders(cfg):
    """Lower-case names a source may not take: the BIDS datatype folders, the pipeline's modality folders
    (ase.files.aseSubjDir) and the folders a session has for provenance."""
    names = set(BIDS_DATATYPES) | {"provenance", "logs"}
    ase = (cfg.get("ase", {}).get("files", {}) or {}).get("aseSubjDir") or ""
    if ase:
        names.add(ase.strip("/").split("/")[0].lower())
    return names


def source_def(cfg, name):
    """The source's definition, checked: {"doc", "measures": {name: [patterns]}, "labels": [patterns], "luts": [paths],
    "background": pattern or "", "missing": [values], "normalized": {name: rule} (normalized_def)}."""
    all_ = sources(cfg)
    if name not in all_:
        raise SourceError("no regional source %r (regional.sources: %s)" % (name, ", ".join(all_) or "none"))
    if not SOURCE_NAME.match(name):
        raise SourceError("source name %r: letters and digits only, starting with a letter" % name)
    taken = reserved_folders(cfg)
    if name.lower() in taken:
        raise SourceError("source name %r: a session already has (or will have) a folder of that name (%s); a "
                          "source's folder is <session>/<name>/, so choose another name" % (name, ", ".join(sorted(taken))))
    d = all_[name]
    if not isinstance(d, dict):
        raise SourceError("regional.sources.%s must be an object" % name)
    keys = ("doc", "measures", "labels", "luts", "background", "missing", "normalized")
    unknown = set(d) - set(keys)
    if unknown:
        raise SourceError("regional.sources.%s: unknown key(s) %s (%s)" % (name, ", ".join(sorted(unknown)), ", ".join(keys)))
    miss = d.get("missing", [])
    miss = [miss] if isinstance(miss, (int, float)) and not isinstance(miss, bool) else miss
    if not isinstance(miss, list) or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in miss):
        raise SourceError("regional.sources.%s.missing: a number or a list of numbers (values that mean no data)" % name)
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
    return {"doc": d.get("doc", ""), "measures": measures, "labels": labels, "luts": luts, "background": bg,
            "missing": [float(x) for x in miss], "normalized": normalized_def(cfg, name, d, measures)}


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
    """The one file a pattern matches for a session: (path, None) or (None, reason). Tokens: {subj} the
    session ID (sub-<s>_ses-<t>), {subject} and {session} its labels (bch046, 250816)."""
    p = pattern.replace("{subj}", subj)
    if "{subject}" in p or "{session}" in p:
        sub, ses = hemoSessions.split_id(subj)
        p = p.replace("{subject}", sub).replace("{session}", ses)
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
    if dl and not os.path.isabs(dl):
        dl = os.path.join(cfg["paths"]["allSubjDir"], dl)
    return hemoSessions.session_ids(cfg, dl)


def session_root(root, subj):
    sub, ses = hemoSessions.split_id(subj)
    return os.path.join(root, "sub-" + sub, "ses-" + ses)


def session_dir(root, subj, name):
    return os.path.join(session_root(root, subj), name)


def table_path(sess, name):
    return os.path.join(sess, "tables", name + "_ROI_Stats.csv")


def norm_path(sess, measure):
    return os.path.join(sess, "maps", measure + ".nii.gz")


def table_settings(name, measures, missing, normalized):
    """The settings a table is made with (its record; the up-to-date check compares them). Sources without
    missing values or normalized measures keep the original two keys, so their tables stay current."""
    s = {"source": name, "measures": ",".join(measures)}
    if missing:
        s["missing"] = missing
    if normalized:
        s["normalized"] = normalized
    return s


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
    return hemoProvenance.stem(b) + (".nii" if b.endswith(".nii") else ".nii.gz")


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
    if os.path.isfile(dest) and hemoProvenance.status(dest)[0] == "current":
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


def background_file(bg, sess):
    """The background as viewers get it: an AFNI dataset converted to NIfTI in the session's inputs/ (FSLeyes
    reads no AFNI), anything else as found. "" stays ""."""
    if not bg or not is_afni(bg):
        return bg
    inp = os.path.join(sess, "inputs")
    os.makedirs(inp, exist_ok=True)
    dest = os.path.join(inp, nifti_name(bg))
    convert(bg, dest)
    return dest


def code_version():
    try:
        r = subprocess.run(["git", "-C", REPO, "describe", "--always", "--dirty"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True)
        return r.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def write_record(path, made_by, inputs, settings, description=None, manifest=None):
    rec = {"file": hemoProvenance.absolute(path), "madeBy": made_by,
           "made": datetime.datetime.now().replace(microsecond=0).isoformat(), "code": code_version(),
           "settings": settings,
           "inputs": [{"file": hemoProvenance.absolute(i), "md5": hemoProvenance.md5(i)} for i in inputs],
           "output": {"md5": hemoProvenance.md5(path)}}
    if description:
        rec["description"] = description
    if manifest:
        rec["manifest"] = hemoProvenance.absolute(manifest)
    hemoProvenance.save_record(path, rec)


# ------------------------------------------------------------------ commands
def recorded_settings(table):
    """The settings a table was made with (its record), or None."""
    rec = hemoProvenance.load_record(table) if os.path.isfile(table) else None
    return (rec or {}).get("settings")


def recorded_measures(table):
    """The measure names a table was made with (its record's settings), or None."""
    m = (recorded_settings(table) or {}).get("measures")
    return [x for x in str(m).split(",") if x] if m is not None else None


def remove_volume(f):
    """A volume and its provenance record (a normalized measure dropped or renamed)."""
    for p in (f, hemoProvenance.record_path(f)):
        if os.path.islink(p) or os.path.isfile(p):
            os.remove(p)


def prepare(cfg, a):
    name = a.source
    d = source_def(cfg, name)
    root = cfg["paths"]["allSubjDir"]
    for lut in d["luts"]:
        if not os.path.isfile(lut):
            raise SourceError("LUT not found: %s" % lut)
    jobs, skipped, failed, notes = [], [], [], []
    for subj in subjects_of(cfg, a.subjects):
        if not os.path.isdir(session_root(root, subj)):
            failed.append((subj, "no session folder in %s" % root))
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
        norm = {k: r for k, r in d["normalized"].items() if r["measure"] in files}
        settings = table_settings(name, list(files), d["missing"], norm)
        if (os.path.isfile(table) and not a.overwrite and recorded_settings(table) == settings
                and hemoProvenance.status(table)[0] == "current"
                and all(os.path.isfile(norm_path(sess, k)) for k in norm)):
            if not a.dryRun:
                try:
                    bgf = background_file(bg, sess)
                except SourceError as e:
                    failed.append((subj, "background: %s" % e))
                    continue
                set_background(os.path.join(sess, "manifest.json"), hemoProvenance.absolute(bgf) if bgf else "")
            skipped.append(subj)
            continue
        if a.dryRun:
            jobs.append({"subject": subj, "table": table, "measures": files, "labels": labels, "background": bg,
                         "normalized": norm})
            continue
        inp = os.path.join(sess, "inputs")
        os.makedirs(inp, exist_ok=True)
        for m in set(old or []) - set(files):            # a measure renamed or dropped: its old link goes
            for ext in (".nii.gz", ".nii"):
                f = os.path.join(inp, m + ext)
                if os.path.islink(f) or os.path.isfile(f):
                    os.remove(f)
        maps = os.path.join(sess, "maps")
        if os.path.isdir(maps):                          # normalized volumes no longer in the settings go
            for f in os.listdir(maps):
                if f.endswith(".nii.gz") and f[:-7] not in norm:
                    remove_volume(os.path.join(maps, f))
        if norm:
            os.makedirs(maps, exist_ok=True)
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
            bg = background_file(bg, sess)
        except SourceError as e:
            failed.append((subj, str(e)))
            continue
        jobs.append({"subject": subj, "session": sess, "table": table, "source": name,
                     "measureNames": list(vol), "measureFiles": [vol[m] for m in vol],
                     "targets": [files[m] for m in vol], "labelFiles": lab, "labelTargets": labels,
                     "luts": d["luts"], "background": bg, "settings": settings, "missing": d["missing"],
                     "normalized": [dict(r, name=k, file=norm_path(sess, k)) for k, r in norm.items()],
                     "normInfo": "%s.%s.norm.json" % (a.jobs, subj)})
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
            for k, r in j["normalized"].items():
                print("      %-10s %s %s by the %s of %s (%s)" % (k, r["measure"], r["op"], r["stat"], r["by"],
                                                         ", ".join(r["regions"])))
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
        settings = j.get("settings") or {"source": j["source"], "measures": ",".join(j["measureNames"])}
        info = {}
        if j.get("normalized"):
            try:
                with open(j["normInfo"]) as fh:
                    x = json.load(fh)
                info = {r["name"]: r for r in (x if isinstance(x, list) else [x])}
            except (OSError, ValueError, KeyError, TypeError):
                info = {}
            if any(r["name"] not in info or not os.path.isfile(r["file"]) for r in j["normalized"]):
                bad.append(j["subject"])
                continue
        lab = j["labelFiles"] + j["luts"]
        write_record(t, "hemoRegionStats", j["measureFiles"] + lab, settings,
                     "regional values of source %s (mean and median per region)" % j["source"], man)
        src = dict(zip(j["measureNames"], j["measureFiles"]))
        norm = {}
        for r in j.get("normalized") or []:
            ref = info[r["name"]]
            rule = {"measure": r["measure"], "by": r["by"], "regions": r["regions"], "op": r["op"], "stat": r["stat"]}
            refv = {k: ref.get(k) for k in ("center", "spread", "nVox", "nRegions")}
            write_record(r["file"], "hemoRegionStats", [src[r["measure"]]] + lab,
                         dict(rule, missing=j.get("missing") or [], reference=refv),
                         "%s %s by the %s of %s over %s (%s voxels)" % (
                             r["measure"], {"divide": "divided", "subtract": "minus", "zscore": "z-scored"}[r["op"]],
                             r["stat"], r["by"], ", ".join(r["regions"]), refv["nVox"]), man)
            norm[r["name"]] = {"file": hemoProvenance.absolute(r["file"]), "from": hemoProvenance.absolute(src[r["measure"]]),
                               "normalized": dict(rule, reference=refv)}
        m = {"kind": "regional source", "source": j["source"], "doc": J.get("doc", ""), "subject": j["subject"],
             "created": datetime.datetime.now().replace(microsecond=0).isoformat(),
             "measures": {n: {"file": hemoProvenance.absolute(f), "from": hemoProvenance.absolute(s)}
                          for n, f, s in zip(j["measureNames"], j["measureFiles"], j["targets"])},
             "labels": [{"file": hemoProvenance.absolute(f), "from": hemoProvenance.absolute(s)}
                        for f, s in zip(j["labelFiles"], j["labelTargets"])],
             "luts": [hemoProvenance.absolute(p) for p in j["luts"]],
             "table": hemoProvenance.absolute(t)}
        m["measures"].update(norm)
        if j.get("missing"):
            m["missing"] = j["missing"]
        if j.get("background"):
            m["background"] = hemoProvenance.absolute(j["background"])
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
        for m, r in d["normalized"].items():
            print("  %s.%s  %s, %s by the %s of %s" % (name, m, r["measure"], r["op"], r["stat"], r["by"]))
        if d["missing"]:
            print("  missing  %s (no data)" % ", ".join("%g" % x for x in d["missing"]))
        print("  labels  %s" % ", ".join(d["labels"]))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="hemoSources.py", description=__doc__.split("\n")[0])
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
        cfg = hemoConfig.load(a.config, a.sets)
        if a.command == "prepare":
            if not a.source or not a.jobs:
                ap.error("prepare needs --source and --jobs")
            return prepare(cfg, a)
        if a.command == "record":
            if not a.jobs:
                ap.error("record needs --jobs")
            return record(cfg, a)
        return list_(cfg, a)
    except (SourceError, hemoConfig.ConfigError, OSError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
