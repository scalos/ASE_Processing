#!/usr/bin/env python3
"""hemoProvenance.py: what each derived session file was made from, and whether it is still current.

  hemoProvenance.py write <file> --madeBy <step> [--input <file>]... [--setting key=value]... [--code <version>]
                         [--description <text>] [--manifest <file>] [--frames <tsv>] [--display <json>]
  hemoProvenance.py annotate <file> [--description ...] [--manifest ...] [--frames <tsv>] [--display <json>]
  hemoProvenance.py check <file>... [--quiet]          exit 0 if every file is current
  hemoProvenance.py report <allSubjDir or session folder> [--suffix _ase] [--aseSubjDir session_ase]
  hemoProvenance.py session <session folder>           sidecars of every NIfTI there + directory manifests
  hemoProvenance.py fitrun <fit run folder> [--code <version>]   sidecars of a fit run's files
  hemoProvenance.py backfill <allSubjDir or session folder>      session + every fit run, for old data
  hemoProvenance.py storage <allSubjDir or session folder> [--csv <file>]   sizes by file class

The sidecar fields (description, manifest, frames, display) and the commands session, fitrun,
backfill and storage are in aseSidecars.py; docs/outputs.md (Sidecars) and docs/fsleyes.md.

The record of <dir>/<name>.nii.gz is <dir>/provenance/<name>.json: the step that made it, when, the
code version, its settings, and every input with its MD5. Every path a record holds (the file itself, its
inputs, its manifest) is absolute, as on the machine that wrote it: a reader elsewhere (an asesync mirror,
a copy) maps the machine's part of the path to its own (Mirror.local below). Records written before
2026-12-14 can hold paths relative to <dir>; they are still read.
Inside a BIDS dataset (a dataset_description.json above the file) paths are BIDS URIs instead:
"bids::<path>" for the record's own dataset, "bids:<name>:<path>" for a dataset its DatasetLinks names
(a relative location is taken from the dataset's root). They read the same on the cluster, in a mirror and
in a copy; a path outside every linked dataset stays absolute.
A file is
  current   its record matches: the file and every input are unchanged since it was made, and every
            input that has a record of its own is current too (checked down the chain);
  stale     an input changed or is gone, or the file itself changed after it was made;
  unknown   it has no record (made before records were kept, or by hand), or its record was written
            afterwards to describe the file ("provenance": "unknown"; backfill, session);
  missing   the file does not exist.
In an asesync mirror (a folder with .asesync/ above the file; docs/asesync.md) records name cluster paths:
they are read under the mirror root. A file there that is not downloaded (a placeholder), or whose
download is older than the cluster copy, cannot be checked by MD5, so a file is also
  probably stale  such an input changed on the cluster after the file was made (the cluster modification
            time from the last asesync listing), and nothing is known to be stale;
  unverified  only such inputs (or the file itself) could not be checked; the rest is current.
On the cluster nothing changes. docs/outputs.md (Provenance). Python 3.6 or later, standard library only.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import sys
import time

RECORD_DIR = "provenance"
MIRROR_META = ".asesync"                          # asesync's folder at a mirror's root
DEFAULT_REMOTE_ROOT = "/autofs/space/guasha_004/users/crbc/yen"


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


def absolute(path, base=None):
    """path as records hold it: absolute and normalised (a relative path is taken from base, else from the
    current folder). Records never hold relative paths."""
    if not os.path.isabs(path) and base:
        path = os.path.join(base, path)
    return os.path.normpath(os.path.abspath(path))


SIDECAR_KEYS = ("description", "manifest", "frames", "display", "encoding")
BIDS_DESCRIPTION = "dataset_description.json"


# ---------------------------------------------------------------- BIDS URIs

def bids_dataset(path):
    """The root of the BIDS dataset holding path (the nearest folder above it with a dataset_description.json),
    or None. Links are not resolved: a file reached through a link belongs to the dataset of the link."""
    d = os.path.dirname(os.path.normpath(os.path.abspath(path)))
    while True:
        if os.path.isfile(os.path.join(d, BIDS_DESCRIPTION)):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def dataset_links(root):
    """{name: absolute folder} of the dataset itself ("") and of its DatasetLinks with a local location."""
    out = {"": root}
    try:
        with open(os.path.join(root, BIDS_DESCRIPTION)) as fh:
            links = json.load(fh).get("DatasetLinks") or {}
    except (OSError, ValueError):
        links = {}
    for name, loc in links.items():
        if isinstance(loc, str) and "://" not in loc:
            out[name] = os.path.normpath(os.path.join(root, os.path.expanduser(loc)))
        elif isinstance(loc, str) and loc.startswith("file://"):
            out[name] = os.path.normpath(loc[len("file://"):])
    return out


def bids_ref(path, record_of):
    """path as the record of record_of holds it: a BIDS URI when record_of is in a BIDS dataset and path lies in
    it or in a dataset it links (the deepest one), else absolute."""
    p = os.path.normpath(os.path.abspath(path))
    root = bids_dataset(record_of)
    if not root:
        return p
    best = None
    for name, loc in dataset_links(root).items():
        if p == loc or p.startswith(loc + os.sep):
            if best is None or len(loc) > len(best[1]):
                best = (name, loc)
    if best is None:
        return p
    return "bids:%s:%s" % (best[0], os.path.relpath(p, best[1]))


def conversion_check(path):
    """For a file of a raw BIDS dataset written by hemoConvert (listed with its MD5 in
    sourcedata/sub-<s>/ses-<t>/convert.json): None if it is as converted (or not listed), else why not."""
    root = bids_dataset(path)
    if not root:
        return None
    rel = os.path.relpath(os.path.normpath(os.path.abspath(path)), root)
    parts = rel.split(os.sep)
    if len(parts) < 3 or not parts[0].startswith("sub-") or not parts[1].startswith("ses-"):
        return None
    rec = os.path.join(root, "sourcedata", parts[0], parts[1], "convert.json")
    try:
        with open(rec) as fh:
            files = {f["file"]: f["md5"] for f in json.load(fh).get("files", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if rel not in files:
        return None
    return None if md5(path) == files[rel] else "changed since its conversion (sourcedata convert.json)"


def resolve_ref(ref, record_of):
    """The local path of a record's path (BIDS URI or absolute), or None for a dataset name it cannot find."""
    if not ref.startswith("bids:"):
        return ref
    _, name, rel = ref.split(":", 2)
    root = bids_dataset(record_of)
    loc = dataset_links(root).get(name) if root else None
    return os.path.join(loc, rel) if loc else None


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
        sys.exit("hemoProvenance: empty frames table: %s" % path)
    fields = lines[0].split("\t")
    rows = []
    for l in lines[1:]:
        cells = l.split("\t")
        if len(cells) != len(fields):
            sys.exit("hemoProvenance: %s: a row has %d cells, the header %d" % (path, len(cells), len(fields)))
        rows.append([_value(c) for c in cells])
    return {"fields": fields, "rows": rows}


def sidecar_fields(args, base=None):
    """The sidecar fields given on the command line (only those given); a manifest path relative to base
    (the file's folder) is made absolute."""
    out = {}
    if getattr(args, "description", None) is not None:
        out["description"] = args.description
    if getattr(args, "manifest", None) is not None:
        out["manifest"] = absolute(args.manifest, base) if args.manifest else args.manifest
    if getattr(args, "frames", None):
        out["frames"] = read_frames_tsv(args.frames)
    if getattr(args, "display", None):
        try:
            out["display"] = json.loads(args.display)
        except ValueError as e:
            sys.exit("hemoProvenance: --display is not JSON (%s): %s" % (e, args.display))
    return out


def annotate(path, fields, create=True):
    """Add sidecar fields to the record of path; without a record, make one marked "provenance": "unknown"
    (create=True). Provenance fields of an existing record are left as they are."""
    rec = load_record(path)
    if rec is None:
        if not create:
            return None
        rec = {"file": absolute(path), "provenance": "unknown", "madeBy": "unknown",
               "made": None, "code": "unknown", "settings": {}, "inputs": []}
    rec["file"] = bids_ref(path, path)    # records from before 2026-12-14 held the bare name
    for k, v in fields.items():
        if v is None:
            rec.pop(k, None)
        else:
            rec[k] = v
    save_record(path, rec)
    return rec


def make_record(f, madeBy, inputs=(), settings=None, code=None, stage=None, extra=None):
    """Writes the record of file f (made by madeBy from inputs, a list of paths) and returns it. stage: the
    pipeline stage ("anat", ...); extra: more fields. Paths are BIDS URIs inside a BIDS dataset (bids_ref)."""
    f = os.path.abspath(f)
    if not os.path.isfile(f):
        raise ValueError("no such file: %s" % f)
    ins = []
    for i in inputs:
        if not os.path.isfile(i):
            raise ValueError("input not found: %s" % i)
        ins.append({"file": bids_ref(i, f), "md5": md5(i)})
    rec = {"file": bids_ref(f, f), "madeBy": madeBy}
    if stage:
        rec["stage"] = stage
    rec.update({"made": datetime.datetime.now().replace(microsecond=0).isoformat(),
                "code": code or "unknown", "settings": dict(settings or {}), "inputs": ins,
                "output": {"md5": md5(f)}})
    old = load_record(f) or {}
    for k in SIDECAR_KEYS:                 # a remade file keeps its description unless a new one is given
        if k in old:
            rec[k] = old[k]
    rec.update(extra or {})
    save_record(f, rec)
    return rec


def write(args):
    f = os.path.abspath(args.file)
    if not os.path.isfile(f):
        sys.exit("hemoProvenance write: no such file: %s" % args.file)
    for i in args.input or []:
        if not os.path.isfile(i):
            sys.exit("hemoProvenance write: input not found: %s" % i)
    settings = {}
    for s in args.setting or []:
        k, _, v = s.partition("=")
        settings[k] = v
    make_record(f, args.madeBy, args.input or [], settings, args.code,
                extra=sidecar_fields(args, os.path.dirname(f)))


# ---------------------------------------------------------------- asesync mirror

def _remote_roots():
    """The cluster root(s) records name: asesync's remote_root and remote_aliases (its config), or the default."""
    roots = []
    cfg = os.environ.get("ASESYNC_CONFIG") or os.path.expanduser("~/.config/asesync/config")
    try:
        with open(cfg) as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = (x.strip() for x in line.split("=", 1))
                    if k in ("remote_root", "remote_aliases"):
                        roots += v.split()
    except OSError:
        pass
    roots = [r.rstrip("/") for r in roots if r.rstrip("/")] or [DEFAULT_REMOTE_ROOT]
    return sorted(set(roots), key=len, reverse=True)


def _read_listing(path):
    """asesync index.tsv / state.tsv: {relative path: (size, mtime)} as written (strings)."""
    out = {}
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                c = line.rstrip("\n").split("\t")
                if len(c) >= 5 and c[0] in ("f", "d", "l"):          # index: type, size, mtime, path, link
                    if c[0] == "f":
                        out[c[3]] = (c[1], c[2])
                elif len(c) >= 3:                                    # state: path, size, mtime
                    out[c[0]] = (c[1], c[2])
    except OSError:
        pass
    return out


class Mirror(object):
    """An asesync mirror: cluster paths map to <root>/<path under the cluster root>; index.tsv is the last
    cluster listing, state.tsv the downloaded files (with the cluster size and time they had then)."""

    def __init__(self, root):
        self.root = root
        self.remotes = _remote_roots()
        self.index = _read_listing(os.path.join(root, MIRROR_META, "index.tsv"))
        self.state = _read_listing(os.path.join(root, MIRROR_META, "state.tsv"))

    def local(self, path):
        for r in self.remotes:
            if path == r or path.startswith(r + "/"):
                return os.path.join(self.root, path[len(r):].lstrip("/"))
        return path

    def unverifiable(self, path):
        """(why, cluster mtime) if path's MD5 cannot be checked here, else None."""
        rel = os.path.relpath(os.path.realpath(path), self.root)
        if rel.startswith("..") or rel not in self.index:
            return None
        mt = float(self.index[rel][1])
        if rel not in self.state:
            return "not downloaded", mt
        if self.state[rel] != self.index[rel]:
            return "downloaded copy older than the cluster's (asepull refreshes it)", mt
        return None


_MIRRORS = {}


def find_mirror(path):
    """The Mirror holding path (a folder with .asesync/ above it), or None (the cluster, or no mirror)."""
    d = os.path.dirname(os.path.realpath(path))
    while True:
        if d in _MIRRORS:
            return _MIRRORS[d]
        if os.path.isdir(os.path.join(d, MIRROR_META)):
            _MIRRORS[d] = Mirror(d)
            return _MIRRORS[d]
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _made_time(rec):
    try:
        return time.mktime(datetime.datetime.strptime(str(rec.get("made"))[:19], "%Y-%m-%dT%H:%M:%S").timetuple())
    except (TypeError, ValueError):
        return None


def _short(name):
    if name.startswith("bids:"):
        return os.path.basename(name.split(":", 2)[2])
    return os.path.basename(name) if os.path.isabs(name) else name


def _when(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


STATE_ORDER = ("current", "unverified", "probably stale", "stale")


def status(path, seen=None, mirror=None):
    """(state, reasons): state current / stale / probably stale / unverified / unknown / missing."""
    seen = set() if seen is None else seen
    f = os.path.abspath(path)
    if f in seen:
        return "current", []
    seen.add(f)
    if mirror is None:
        mirror = find_mirror(f) or False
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
    found = {"stale": [], "probably stale": [], "unverified": []}
    made = _made_time(rec)
    u = mirror.unverifiable(f) if mirror else None
    if u:
        found["unverified"].append("this file: %s" % u[0])
    elif rec.get("output", {}).get("md5") != md5(f):
        found["stale"].append("the file changed after it was made (%s)" % rec.get("made", "?"))
    base = os.path.dirname(f)
    for inp in rec.get("inputs", []):
        name = _short(inp["file"])
        if inp["file"].startswith("bids:"):
            p = resolve_ref(inp["file"], f)
            if p is None:
                found["stale"].append("input %s: its dataset is not linked from this one" % inp["file"])
                continue
        else:
            p = inp["file"] if os.path.isabs(inp["file"]) else os.path.join(base, inp["file"])
            if mirror:
                p = mirror.local(p)
        u = mirror.unverifiable(p) if mirror else None
        if u:
            why, mt = u
            if made is not None and mt > made + 1:
                found["probably stale"].append("input %s changed on the cluster (%s) after this was made (%s; %s)"
                                               % (name, _when(mt), rec.get("made", "?"), why))
            else:
                found["unverified"].append("input %s: %s" % (name, why))
        elif not os.path.isfile(p):
            found["stale"].append("input %s is gone" % name)
            continue
        elif md5(p) != inp.get("md5"):
            found["stale"].append("input %s changed since %s" % (name, rec.get("made", "?")))
            continue
        conv = conversion_check(p)                  # a raw BIDS file: as the conversion wrote it?
        if conv:
            found["stale"].append("input %s %s" % (name, conv))
            continue
        if os.path.isfile(record_path(p)) and not is_unknown_record(load_record(p)):   # down the chain
            st, why = status(p, seen, mirror)
            if u:                                  # already reported above, not again from its own check
                why = [w for w in why if not w.startswith("this file:")]
                if not why:
                    continue
            if st in found:
                found[st].append("input %s is %s: %s" % (name, st, "; ".join(why)))
    for st in ("stale", "probably stale", "unverified"):
        if found[st]:
            return st, found["stale"] + found["probably stale"] + found["unverified"]
    return "current", []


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
    def grid_files(s):          # the session's ASE-grid files: top level (old layout) or one subfolder down
        return sorted(glob.glob(os.path.join(s, "*%s.nii*" % args.suffix)) +
                      [f for f in glob.glob(os.path.join(s, "*", "*%s.nii*" % args.suffix))
                       if os.path.basename(os.path.dirname(f)) not in ("fits", "sweeps")])
    sessions = [root] if grid_files(root) else sorted(glob.glob(os.path.join(root, "*", args.aseSubjDir)))
    if not sessions:
        sys.exit("hemoProvenance report: no session folders with *%s files under %s" % (args.suffix, root))
    counts = {}
    for s in sessions:
        for f in grid_files(s):
            st, why = status(f)
            counts[st] = counts.get(st, 0) + 1
            if st != "current" or args.all:
                print("%-8s %s%s" % (st, os.path.relpath(f, root), (": " + "; ".join(why)) if why else ""))
    print("%d session(s): %s" % (len(sessions), ", ".join("%d %s" % (n, k) for k, n in sorted(counts.items()))))
    return 0 if set(counts) <= {"current"} else 1


def add_sidecar_args(p):
    p.add_argument("--description", help="one line shown above everything else in the viewer")
    p.add_argument("--manifest", help="the directory manifest this file belongs to (a relative path is taken from the file's folder; stored absolute)")
    p.add_argument("--frames", help="TSV, one header line of field names and one row per volume")
    p.add_argument("--display", help='JSON, e.g. {"cmap": "hot", "displayRange": [0, 15]}')


def main():
    p = argparse.ArgumentParser(prog="hemoProvenance.py", description=__doc__.split("\n\n")[0])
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
            sys.exit("hemoProvenance annotate: no such file: %s" % a.file)
        annotate(os.path.abspath(a.file), sidecar_fields(a, os.path.dirname(os.path.abspath(a.file))))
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
