#!/usr/bin/env python3
"""aseProvenance.py: what each derived session file was made from, and whether it is still current.

  aseProvenance.py write <file> --madeBy <step> [--input <file>]... [--setting key=value]... [--code <version>]
                         [--description <text>] [--manifest <file>] [--frames <tsv>] [--display <json>]
  aseProvenance.py annotate <file> [--description ...] [--manifest ...] [--frames <tsv>] [--display <json>]
  aseProvenance.py check <file>... [--quiet]          exit 0 if every file is current
  aseProvenance.py report <allSubjDir or session folder> [--suffix _ase] [--aseSubjDir session_ase]
  aseProvenance.py session <session folder>           sidecars of every NIfTI there + directory manifests
  aseProvenance.py fitrun <fit run folder> [--code <version>]   sidecars of a fit run's files
  aseProvenance.py backfill <allSubjDir or session folder>      session + every fit run, for old data
  aseProvenance.py storage <allSubjDir or session folder> [--csv <file>]   sizes by file class

The sidecar fields (description, manifest, frames, display) and the commands session, fitrun,
backfill and storage are in aseSidecars.py; docs/outputs.md (Sidecars) and docs/fsleyes.md.

The record of <dir>/<name>.nii.gz is <dir>/provenance/<name>.json: the step that made it, when, the
code version, its settings, and every input with its MD5 (paths relative to <dir> when inside it).
A file is
  current   its record matches: the file and every input are unchanged since it was made, and every
            input that has a record of its own is current too (checked down the chain);
  stale     an input changed or is gone, or the file itself changed after it was made;
  unknown   it has no record (made before records were kept, or by hand), or its record was written
            afterwards to describe the file ("provenance": "unknown"; backfill, session);
  missing   the file does not exist.
docs/outputs.md (Provenance). Python 3.6 or later, standard library only.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import sys

RECORD_DIR = "provenance"


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stem(path):
    b = os.path.basename(path)
    for ext in (".nii.gz", ".nii", ".gz"):
        if b.endswith(ext):
            return b[:-len(ext)]
    return os.path.splitext(b)[0]


def record_path(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), RECORD_DIR, stem(path) + ".json")


def rel_or_abs(path, base):
    a = os.path.abspath(path)
    r = os.path.relpath(a, base)
    return a if r.startswith("..") else r


SIDECAR_KEYS = ("description", "manifest", "frames", "display", "encoding")


def load_record(path):
    """The record of path (dict), or None if it has none or it cannot be read."""
    rp = record_path(path)
    try:
        with open(rp) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def save_record(path, rec):
    rp = record_path(path)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    tmp = rp + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(rec, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, rp)


def is_unknown_record(rec):
    return isinstance(rec, dict) and rec.get("provenance") == "unknown"


def _value(v):
    """A TSV cell as int, float, bool or string."""
    if v in ("true", "false"):
        return v == "true"
    for t in (int, float):
        try:
            return t(v)
        except ValueError:
            pass
    return v


def read_frames_tsv(path):
    """A frames table {"fields": [...], "rows": [[...], ...]} from a TSV with a header line ('#' lines skipped)."""
    with open(path) as fh:
        lines = [l.rstrip("\n") for l in fh if l.strip() and not l.startswith("#")]
    if not lines:
        sys.exit("aseProvenance: empty frames table: %s" % path)
    fields = lines[0].split("\t")
    rows = []
    for l in lines[1:]:
        cells = l.split("\t")
        if len(cells) != len(fields):
            sys.exit("aseProvenance: %s: a row has %d cells, the header %d" % (path, len(cells), len(fields)))
        rows.append([_value(c) for c in cells])
    return {"fields": fields, "rows": rows}


def sidecar_fields(args):
    """The sidecar fields given on the command line (only those given)."""
    out = {}
    if getattr(args, "description", None) is not None:
        out["description"] = args.description
    if getattr(args, "manifest", None) is not None:
        out["manifest"] = args.manifest
    if getattr(args, "frames", None):
        out["frames"] = read_frames_tsv(args.frames)
    if getattr(args, "display", None):
        try:
            out["display"] = json.loads(args.display)
        except ValueError as e:
            sys.exit("aseProvenance: --display is not JSON (%s): %s" % (e, args.display))
    return out


def annotate(path, fields, create=True):
    """Add sidecar fields to the record of path; without a record, make one marked "provenance": "unknown"
    (create=True). Provenance fields of an existing record are left as they are."""
    rec = load_record(path)
    if rec is None:
        if not create:
            return None
        rec = {"file": os.path.basename(path), "provenance": "unknown", "madeBy": "unknown",
               "made": None, "code": "unknown", "settings": {}, "inputs": []}
    for k, v in fields.items():
        if v is None:
            rec.pop(k, None)
        else:
            rec[k] = v
    save_record(path, rec)
    return rec


def write(args):
    f = os.path.abspath(args.file)
    if not os.path.isfile(f):
        sys.exit("aseProvenance write: no such file: %s" % args.file)
    base = os.path.dirname(f)
    inputs = []
    for i in args.input or []:
        if not os.path.isfile(i):
            sys.exit("aseProvenance write: input not found: %s" % i)
        inputs.append({"file": rel_or_abs(i, base), "md5": md5(i)})
    settings = {}
    for s in args.setting or []:
        k, _, v = s.partition("=")
        settings[k] = v
    rec = {"file": os.path.basename(f), "madeBy": args.madeBy,
           "made": datetime.datetime.now().replace(microsecond=0).isoformat(),
           "code": args.code or "unknown", "settings": settings, "inputs": inputs,
           "output": {"md5": md5(f)}}
    old = load_record(f) or {}
    for k in SIDECAR_KEYS:                 # a remade file keeps its description unless a new one is given
        if k in old:
            rec[k] = old[k]
    rec.update(sidecar_fields(args))
    save_record(f, rec)


def status(path, seen=None):
    """(state, reasons): state current / stale / unknown / missing."""
    seen = set() if seen is None else seen
    f = os.path.abspath(path)
    if f in seen:
        return "current", []
    seen.add(f)
    if not os.path.isfile(f):
        return "missing", ["%s does not exist" % os.path.basename(f)]
    rp = record_path(f)
    if not os.path.isfile(rp):
        return "unknown", ["no provenance record (%s)" % os.path.relpath(rp, os.path.dirname(f))]
    try:
        with open(rp) as fh:
            rec = json.load(fh)
    except (OSError, ValueError) as e:
        return "unknown", ["unreadable provenance record: %s" % e]
    if is_unknown_record(rec):
        return "unknown", ["no provenance record (only a description, written %s)" % (rec.get("described") or "later")]
    reasons = []
    if rec.get("output", {}).get("md5") != md5(f):
        reasons.append("the file changed after it was made (%s)" % rec.get("made", "?"))
    base = os.path.dirname(f)
    for inp in rec.get("inputs", []):
        p = inp["file"] if os.path.isabs(inp["file"]) else os.path.join(base, inp["file"])
        if not os.path.isfile(p):
            reasons.append("input %s is gone" % inp["file"])
            continue
        if md5(p) != inp.get("md5"):
            reasons.append("input %s changed since %s" % (inp["file"], rec.get("made", "?")))
            continue
        if os.path.isfile(record_path(p)) and not is_unknown_record(load_record(p)):   # down the chain
            st, why = status(p, seen)
            if st != "current":
                reasons.append("input %s is %s: %s" % (inp["file"], st, "; ".join(why)))
    return ("stale" if reasons else "current"), reasons


def check(args):
    bad = 0
    for p in args.files:
        st, why = status(p)
        if st != "current":
            bad += 1
        if not args.quiet or st != "current":
            print("%-8s %s%s" % (st, p, (": " + "; ".join(why)) if why else ""))
    return 1 if bad else 0


def report(args):
    root = os.path.abspath(args.root)
    sessions = [root] if glob.glob(os.path.join(root, "*%s.nii*" % args.suffix)) else \
        sorted(glob.glob(os.path.join(root, "*", args.aseSubjDir)))
    if not sessions:
        sys.exit("aseProvenance report: no session folders with *%s files under %s" % (args.suffix, root))
    counts = {}
    for s in sessions:
        for f in sorted(glob.glob(os.path.join(s, "*%s.nii*" % args.suffix))):
            st, why = status(f)
            counts[st] = counts.get(st, 0) + 1
            if st != "current" or args.all:
                print("%-8s %s%s" % (st, os.path.relpath(f, root), (": " + "; ".join(why)) if why else ""))
    print("%d session(s): %s" % (len(sessions), ", ".join("%d %s" % (n, k) for k, n in sorted(counts.items()))))
    return 0 if set(counts) <= {"current"} else 1


def add_sidecar_args(p):
    p.add_argument("--description", help="one line shown above everything else in the viewer")
    p.add_argument("--manifest", help="the directory manifest this file belongs to (relative to the file)")
    p.add_argument("--frames", help="TSV, one header line of field names and one row per volume")
    p.add_argument("--display", help='JSON, e.g. {"cmap": "hot", "displayRange": [0, 15]}')


def main():
    p = argparse.ArgumentParser(prog="aseProvenance.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd")
    w = sub.add_parser("write", help="record what a file was made from")
    w.add_argument("file")
    w.add_argument("--madeBy", required=True)
    w.add_argument("--input", action="append")
    w.add_argument("--setting", action="append")
    w.add_argument("--code")
    add_sidecar_args(w)
    an = sub.add_parser("annotate", help="add a description, manifest, frames table or display settings")
    an.add_argument("file")
    add_sidecar_args(an)
    c = sub.add_parser("check", help="current / stale / unknown / missing, per file (exit 1 unless all current)")
    c.add_argument("files", nargs="+")
    c.add_argument("--quiet", action="store_true", help="print only the files that are not current")
    r = sub.add_parser("report", help="every *<suffix> file of a session or of every session under allSubjDir")
    r.add_argument("root")
    r.add_argument("--suffix", default="_ase")
    r.add_argument("--aseSubjDir", default="session_ase")
    r.add_argument("--all", action="store_true", help="also list the current files")
    import aseSidecars                                  # next to this file
    aseSidecars.add_commands(sub)
    a = p.parse_args()
    if a.cmd == "write":
        write(a)
        return 0
    if a.cmd == "annotate":
        if not os.path.isfile(a.file):
            sys.exit("aseProvenance annotate: no such file: %s" % a.file)
        annotate(os.path.abspath(a.file), sidecar_fields(a))
        return 0
    if hasattr(a, "func"):
        return a.func(a)
    if a.cmd == "check":
        return check(a)
    if a.cmd == "report":
        return report(a)
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
