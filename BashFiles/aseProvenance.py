#!/usr/bin/env python3
"""aseProvenance.py: what each derived session file was made from, and whether it is still current.

  aseProvenance.py write <file> --madeBy <step> [--input <file>]... [--setting key=value]... [--code <version>]
  aseProvenance.py check <file>... [--quiet]          exit 0 if every file is current
  aseProvenance.py report <allSubjDir or session folder> [--suffix _ase] [--aseSubjDir session_ase]

The record of <dir>/<name>.nii.gz is <dir>/provenance/<name>.json: the step that made it, when, the
code version, its settings, and every input with its MD5 (paths relative to <dir> when inside it).
A file is
  current   its record matches: the file and every input are unchanged since it was made, and every
            input that has a record of its own is current too (checked down the chain);
  stale     an input changed or is gone, or the file itself changed after it was made;
  unknown   it has no record (made before records were kept, or by hand);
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
    rp = record_path(f)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    tmp = rp + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(rec, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, rp)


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
        if os.path.isfile(record_path(p)):                     # an input with a record: down the chain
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


def main():
    p = argparse.ArgumentParser(prog="aseProvenance.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd")
    w = sub.add_parser("write", help="record what a file was made from")
    w.add_argument("file")
    w.add_argument("--madeBy", required=True)
    w.add_argument("--input", action="append")
    w.add_argument("--setting", action="append")
    w.add_argument("--code")
    c = sub.add_parser("check", help="current / stale / unknown / missing, per file (exit 1 unless all current)")
    c.add_argument("files", nargs="+")
    c.add_argument("--quiet", action="store_true", help="print only the files that are not current")
    r = sub.add_parser("report", help="every *<suffix> file of a session or of every session under allSubjDir")
    r.add_argument("root")
    r.add_argument("--suffix", default="_ase")
    r.add_argument("--aseSubjDir", default="session_ase")
    r.add_argument("--all", action="store_true", help="also list the current files")
    a = p.parse_args()
    if a.cmd == "write":
        write(a)
        return 0
    if a.cmd == "check":
        return check(a)
    if a.cmd == "report":
        return report(a)
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
