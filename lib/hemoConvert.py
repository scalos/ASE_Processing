#!/usr/bin/env python3
"""hemoConvert.py: DICOM series to a BIDS dataset (docs/bids-convert.md). Python 3.6+, standard library only.

  hemoConvert.py list     [--sessions a,b]                 each series, the rule it matches and its BIDS name
  hemoConvert.py run      [--sessions a,b] [--overwrite] [--noTables]
                                                           convert, then write the dataset files and tables
                                                           (--noTables: the sessions only)
  hemoConvert.py tables                                    the dataset files, and participants.tsv and
                                                           sessions.tsv from the covariate table
  hemoConvert.py validate                                  the BIDS validator on the dataset (Deno; submit it: hemoSubmit.sh validate)
Common options: --config FILE, --set section.key=value (repeatable), as every pipeline script.

A session is one folder of DICOM series (convert.dicomDir with {id}); its ID (e.g. bch046_250816) is split by
convert.idPattern into subject and session. Every series folder (a folder named by digits) is listed with
dcm2niix (sidecar only), each output is matched against convert.rules, and the series with a match are
converted. The dataset (paths.bidsRoot) then holds, per session:
  sub-<s>/ses-<t>/<datatype>/sub-<s>_ses-<t>[_<entity>-<v>...]_<suffix>.nii.gz (+ .json, _aslcontext.tsv, ...)
  sub-<s>/ses-<t>/sub-<s>_ses-<t>_scans.tsv              every file with its source series
  sourcedata/sub-<s>/ses-<t>/dicom -> the DICOM folder    (not checked by BIDS validators)
  sourcedata/sub-<s>/ses-<t>/convert.json                 the record: settings, every series and what became
                                                          of it, outputs with MD5, warnings, unconfirmed values
A session with a record is skipped unless --overwrite (which first removes the files its record lists).
"""
import argparse
import collections
import csv
import datetime
import glob
import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hemoConfig  # noqa: E402
import hemoSessions  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIDS_VERSION = "1.10.0"
# BIDS entity order in file names (after sub and ses)
ENTITY_ORDER = ["task", "acq", "ce", "rec", "dir", "run", "mod", "echo", "flip", "inv", "mt", "part", "chunk"]
BIDS_DATATYPES = {"anat", "func", "dwi", "fmap", "perf", "beh", "eeg", "meg", "ieeg", "pet", "micr", "nirs",
                  "motion", "mrs"}
ASL_REQUIRED = ["ArterialSpinLabelingType", "PostLabelingDelay", "BackgroundSuppression", "M0Type",
                "TotalAcquiredPairs", "RepetitionTimePreparation"]
ASL_REQUIRED_BY_TYPE = {"PCASL": ["LabelingDuration"], "CASL": ["LabelingDuration"], "PASL": ["BolusCutOffFlag"]}
ASL_TYPES = {"label", "control", "m0scan", "noRF", "deltam", "cbf"}


class ConvertError(Exception):
    pass


# ------------------------------------------------------------------ small helpers
def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def code_version():
    try:
        r = subprocess.run(["git", "-C", REPO, "describe", "--always", "--dirty"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True)
        return r.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


UMASK = os.umask(0)
os.umask(UMASK)


def write_json(path, obj):
    """Written whole or not at all, through a temporary file of its own (tasks running at once may write the
    same dataset file)."""
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f, indent=2)
            f.write("\n")
        os.chmod(tmp, 0o666 & ~UMASK)                  # as open() would have made it (mkstemp: 0600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def read_json(path):
    with open(path) as f:
        return json.load(f, object_pairs_hook=collections.OrderedDict)


def nifti_volumes(path):
    """Number of volumes (dim[4], 1 for 3D) from a NIfTI-1 header, .nii or .nii.gz."""
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as f:
        hdr = f.read(348)
    for end in ("<", ">"):
        if struct.unpack(end + "i", hdr[:4])[0] == 348:
            dim = struct.unpack(end + "8h", hdr[40:56])
            return dim[4] if dim[0] >= 4 else 1
    raise ConvertError("not a NIfTI-1 header: %s" % path)


def label(text):
    """A BIDS label: letters and digits only."""
    return re.sub(r"[^A-Za-z0-9]", "", str(text))


def field_text(v):
    if isinstance(v, list):
        return "\\".join(field_text(x) for x in v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def fill(template, values):
    """Replaces {name} by values[name]; a template that is exactly one {name} keeps the value's type."""
    if not isinstance(template, str):
        return template
    m = re.fullmatch(r"\{([\w:]+)\}", template)
    if m:
        if m.group(1) not in values:
            raise ConvertError("no value for {%s}" % m.group(1))
        return values[m.group(1)]

    def rep(mm):
        if mm.group(1) not in values:
            raise ConvertError("no value for {%s}" % mm.group(1))
        return field_text(values[mm.group(1)])
    return re.sub(r"\{([\w:]+)\}", rep, template)


# ------------------------------------------------------------------ fields computed from the header
# Rules match, and name with, these as with any dcm2niix sidecar field. Their names start with hemo: (never a
# dcm2niix field name), so a rule shows which values were computed. Each is computed from header values
# only (never from series or protocol names) and is absent when its source field is.
DERIVED_DOC = collections.OrderedDict([
    ("hemo:SliceOrientation", "axial, sagittal or coronal: the scanner axis closest to the slice normal, from "
                         "ImageOrientationPatientDICOM (the cross product of its row and column directions)"),
    ("hemo:ImageComponent", "mag, phase, real or imag: from the ImageType values MAGNITUDE/M, PHASE/P, REAL/R, "
                       "IMAGINARY/I (the first one present)"),
    ("hemo:PhaseEncodingAnatomical", "AP, PA, LR, RL, SI or IS: the phase-encoding direction in the head (from where to "
                                "where), from PhaseEncodingDirection and ImageOrientationPatientDICOM"),
    ("hemo:EchoIndex", "the echo's number: EchoNumber, or 1 when the sidecar has none (dcm2niix leaves EchoNumber out "
                  "of a series' first echo)"),
])
COMPONENTS = [("MAGNITUDE", "mag"), ("M", "mag"), ("PHASE", "phase"), ("P", "phase"), ("REAL", "real"),
              ("R", "real"), ("IMAGINARY", "imag"), ("I", "imag")]


def derived_fields(sc):
    """The DERIVED_DOC fields of a dcm2niix sidecar, as far as its header values give them."""
    out = collections.OrderedDict()
    o = sc.get("ImageOrientationPatientDICOM")
    if isinstance(o, list) and len(o) == 6:
        r, c = [float(x) for x in o[:3]], [float(x) for x in o[3:]]
        n = [r[1] * c[2] - r[2] * c[1], r[2] * c[0] - r[0] * c[2], r[0] * c[1] - r[1] * c[0]]
        out["hemo:SliceOrientation"] = ("sagittal", "coronal", "axial")[max(range(3), key=lambda i: abs(n[i]))]
    pe = sc.get("PhaseEncodingDirection")
    if isinstance(o, list) and len(o) == 6 and pe in ("i", "i-", "j", "j-"):
        out["hemo:PhaseEncodingAnatomical"] = pe_anatomical(o, pe)
    it = sc.get("ImageType")
    if it:
        vals = [str(v).upper() for v in (it if isinstance(it, list) else str(it).split("\\"))]
        for token, comp in COMPONENTS:
            if token in vals:
                out["hemo:ImageComponent"] = comp
                break
    out["hemo:EchoIndex"] = int(sc["EchoNumber"]) if isinstance(sc.get("EchoNumber"), (int, float)) else 1
    return out


def pe_anatomical(orient, pe):
    """The phase-encoding direction in the head, e.g. "PA" (posterior to anterior), of a dcm2niix image.

    PhaseEncodingDirection names an axis of dcm2niix's NIfTI: i runs along the DICOM row direction (the first
    three values of ImageOrientationPatientDICOM), j against the DICOM column direction (the last three:
    dcm2niix flips the rows), "-" reverses it. DICOM's axes run to the patient's left, posterior and superior
    (LPS). Checked 2026-12-21 against the AP/PA of every pCASL and field-map series of the cohort and mdh210-212."""
    r, c = [float(x) for x in orient[:3]], [float(x) for x in orient[3:]]
    v = r if pe[0] == "i" else [-x for x in c]
    if pe.endswith("-"):
        v = [-x for x in v]
    k = max(range(3), key=lambda n: abs(v[n]))
    to = ("L", "P", "S")[k] if v[k] > 0 else ("R", "A", "I")[k]
    return {"L": "R", "R": "L", "P": "A", "A": "P", "S": "I", "I": "S"}[to] + to


def header_values(sc):
    """A sidecar's fields with the derived ones added (a sidecar field of the same name wins)."""
    v = dict(derived_fields(sc))
    v.update(sc)
    return v


# ------------------------------------------------------------------ settings and sessions
class Settings(object):
    def __init__(self, cfg):
        self.cfg = cfg
        p, c = cfg["paths"], cfg["convert"]
        self.allSubjDir = p["allSubjDir"]
        self.bidsRoot = os.path.normpath(p["bidsRoot"]) if p["bidsRoot"] else ""
        self.covTable = c["covTable"]
        d = c["dicomDir"]
        if d and not os.path.isabs(d):
            d = os.path.normpath(os.path.join(self.allSubjDir, d))
        self.dicomDir = d
        self.idPattern = re.compile(c["idPattern"])
        if not {"subject", "session"} <= set(self.idPattern.groupindex):
            raise ConvertError("convert.idPattern needs the named groups subject and session")
        self.sessions = [s for s in (c["sessions"] or []) if s]
        self.rules = c["rules"] or collections.OrderedDict()
        self.dcm2niix = c["dcm2niix"]
        self.dcm2niixArgs = shlex.split(c["dcm2niixArgs"] or "")
        self.sessionColumns = list(c["sessionColumns"] or [])
        self.scansColumns = list(c["scansColumns"] or [])
        self.datasetName = c["datasetName"]
        a = cfg["ase"]["acquisition"]
        self.commentScript = os.path.join(REPO, "lib", "scanners", a["commentScript"]) if a["commentScript"] else ""
        self.scannerCode = a["scannerCode"]
        for name, r in self.rules.items():
            check_rule(name, r)

    def require(self):
        if not self.bidsRoot:
            raise ConvertError("paths.bidsRoot is not set (the BIDS dataset to write)")
        if not self.dicomDir or "{id}" not in self.dicomDir:
            raise ConvertError("convert.dicomDir must be set and hold {id} (e.g. .../raw_data/{id}/dcm)")
        if not self.rules:
            raise ConvertError("convert.rules is empty: nothing would be converted")

    def split_id(self, sid):
        m = self.idPattern.match(sid)
        if not m:
            return None
        sub, ses = label(m.group("subject")), label(m.group("session"))
        return (sub, ses) if sub and ses else None


def check_rule(name, r):
    if not isinstance(r, dict):
        raise ConvertError("convert.rules.%s must be an object" % name)
    if not isinstance(r.get("match"), dict) or not r["match"]:
        raise ConvertError("convert.rules.%s: \"match\" must be a non-empty object" % name)
    for f, cond in r["match"].items():
        problem = check_condition(cond)
        if problem:
            raise ConvertError("convert.rules.%s.match.%s: %s" % (name, f, problem))
    if r.get("ignore"):
        return
    for k in ("datatype", "suffix"):
        if not r.get(k) or not isinstance(r[k], str):
            raise ConvertError("convert.rules.%s: \"%s\" is required" % (name, k))
    bad = [e for e in (r.get("entities") or {}) if e not in ENTITY_ORDER or e == "run"]
    if bad:
        raise ConvertError("convert.rules.%s: unknown entities %s (run is set by the converter)" % (name, bad))
    ac = r.get("aslcontext")
    if ac is not None:
        if not isinstance(ac, dict):
            raise ConvertError("convert.rules.%s.aslcontext must be an object" % name)
        for part in ("head", "repeat", "tail"):
            bad = [t for t in ac.get(part) or [] if t not in ASL_TYPES]
            if bad:
                raise ConvertError("convert.rules.%s.aslcontext.%s: unknown volume types %s (BIDS: %s)"
                                   % (name, part, bad, ", ".join(sorted(ASL_TYPES))))
        if not ac.get("repeat") and ac.get("pldBlocks"):
            raise ConvertError("convert.rules.%s.aslcontext: pldBlocks needs repeat" % name)
    if r.get("belowMinVolumes", "warn") not in ("warn", "skip"):
        raise ConvertError("convert.rules.%s.belowMinVolumes must be warn or skip" % name)
    if r.get("belowMinVolumes") == "skip" and not r.get("minVolumes"):
        raise ConvertError("convert.rules.%s: belowMinVolumes skip needs minVolumes" % name)


def session_ids(S, given=None):
    if given:
        return list(given)
    if S.sessions:
        return list(S.sessions)
    pre, post = S.dicomDir.split("{id}", 1)
    out = []
    for p in sorted(glob.glob(pre + "*" + post)):
        sid = p[len(pre):len(p) - len(post)] if post else p[len(pre):]
        if "/" not in sid and S.split_id(sid) and series_folders(p):   # an empty one: not unpacked yet
            out.append(sid)
    return out


def series_folders(dicomdir):
    """Series folders: the folders named by digits, in series order."""
    out = [d for d in os.listdir(dicomdir) if d.isdigit() and os.path.isdir(os.path.join(dicomdir, d))]
    return sorted(out, key=lambda d: (int(d), d))


# ------------------------------------------------------------------ dcm2niix
def run_dcm2niix(S, folder, outdir, sidecar_only):
    os.makedirs(outdir, exist_ok=True)
    args = [S.dcm2niix] + ([] if sidecar_only else S.dcm2niixArgs) + \
        ["-b", "o" if sidecar_only else "y", "-f", "%s_%d", "-o", outdir, folder]
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    except OSError as e:
        raise ConvertError("cannot run %s: %s" % (S.dcm2niix, e))
    if r.returncode != 0:
        raise ConvertError("dcm2niix failed for %s:\n%s" % (folder, r.stdout[-2000:]))
    return sorted(glob.glob(os.path.join(outdir, "*.json")))


def dcm2niix_version(S):
    try:
        r = subprocess.run([S.dcm2niix, "-v"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True)
        m = re.search(r"v\d[\w.]*", r.stdout)
        return m.group(0) if m else r.stdout.strip().splitlines()[0]
    except (OSError, IndexError):
        return "unknown"


# ------------------------------------------------------------------ matching and naming
# A rule's "match" maps a header field to a condition (docs/bids-convert.md, Rules):
#   "text"                a regular expression, searched in the field (named groups become {name} values)
#   ["A", "B", ...]       the field's values start with these (ImageType ["ORIGINAL", "PRIMARY", "M"])
#   {"is": v}             the field is exactly v (a value, or a list of values)
#   {"has": v}            one of the field's values is v; a list: each of them is among its values
# A field holding several values (dcm2niix writes a list; DICOM shows them joined by \) is compared value by value.
CONDITION_KEYS = ("is", "has")


def check_condition(cond):
    """What is wrong with a match condition, or None."""
    if isinstance(cond, str):
        try:
            re.compile(cond)
        except re.error as e:
            return "bad regular expression (%s)" % e
        return None
    if isinstance(cond, list):
        return None if cond and all(isinstance(v, (str, int, float)) for v in cond) else \
            "a list must hold values (the field's first values)"
    if isinstance(cond, dict):
        if len(cond) != 1 or list(cond)[0] not in CONDITION_KEYS:
            return "an object condition has exactly one of %s" % ", ".join(CONDITION_KEYS)
        return None
    return "a condition is a regular expression, a list of values, or {\"is\": ...} / {\"has\": ...}"


def field_values(v):
    """A field's values as texts: a list's elements; a text holding \\ split there; else the one value."""
    if isinstance(v, list):
        return [field_text(x) for x in v]
    if isinstance(v, str):
        return v.split("\\")
    return [field_text(v)]


def condition_holds(cond, v):
    """(holds, named groups) of one condition on a field's value."""
    if isinstance(cond, str):
        m = re.search(cond, field_text(v))
        return (True, {k: x for k, x in m.groupdict().items() if x is not None}) if m else (False, {})
    vals = field_values(v)
    if isinstance(cond, list):
        want = [field_text(c) for c in cond]
        return vals[:len(want)] == want, {}
    key, want = list(cond.items())[0]
    want = [field_text(w) for w in want] if isinstance(want, list) else [field_text(want)]
    if key == "is":
        return vals == want, {}
    return all(w in vals for w in want), {}                            # has


def match(S, sidecar):
    """(rule name, rule, groups) of the first rule whose every field matches, or (None, None, None)."""
    for name, r in S.rules.items():
        groups = {}
        for f, cond in r["match"].items():
            if f not in sidecar:
                break
            ok, g = condition_holds(cond, sidecar[f])
            if not ok:
                break
            groups.update(g)
        else:
            return name, r, groups
    return None, None, None


def entities(rule, values):
    out = collections.OrderedDict()
    for e in ENTITY_ORDER:
        if e in (rule.get("entities") or {}):
            v = label(fill(str(rule["entities"][e]), values))
            if v:
                out[e] = v
    return out


def bids_name(sub, ses, ents, suffix, run=None):
    parts = ["sub-" + sub, "ses-" + ses]
    for e in ENTITY_ORDER:
        if e == "run" and run is not None:
            parts.append("run-%d" % run)
        elif e in ents:
            parts.append("%s-%s" % (e, ents[e]))
    return "_".join(parts) + "_" + suffix


def number_runs(planned, sub, ses):
    """BIDS names: repeated acquisitions (same datatype, suffix and entities apart from echo and part) get
    run-1, run-2, ... The echoes and parts of one acquisition share its run: in source-folder order, an
    acquisition ends when an echo/part it already has comes again (so the echo 2 of the second run of a
    session whose first run was aborted after echo 1 is run-2, like its echo 1)."""
    groups = collections.OrderedDict()
    for p in planned:
        ents = tuple((k, v) for k, v in p["entities"].items() if k not in ("echo", "part"))
        groups.setdefault((p["datatype"], p["suffix"], ents), []).append(p)
    for key, ps in groups.items():
        # source folder first: dcm2niix renumbers a split-off part of a series (a partial last volume of an
        # aborted run becomes series 1022 of folder 022), which must not move it behind later series
        ps.sort(key=lambda p: (int(p["folder"]), p["series"] if isinstance(p["series"], int) else 10 ** 9,
                               p["stem"]))
        run, seen = 1, set()
        for p in ps:
            ep = (p["entities"].get("echo"), p["entities"].get("part"))
            if ep in seen:
                run, seen = run + 1, set()
            seen.add(ep)
            p["_run"] = run
        for p in ps:
            p["name"] = bids_name(sub, ses, p["entities"], p["suffix"], p.pop("_run") if run > 1 else None)
            p.pop("_run", None)
            p["rel"] = os.path.join("sub-" + sub, "ses-" + ses, p["datatype"], p["name"])
            p["entry"]["bids"] = p["rel"] + ".nii.gz"


def plan_session(S, sid, workdir):
    """Lists every series and matches its dcm2niix sidecars. Returns (series list, planned outputs)."""
    sub, ses = S.split_id(sid)
    dicomdir = S.dicomDir.replace("{id}", sid)
    if not os.path.isdir(dicomdir):
        raise ConvertError("%s: no DICOM folder %s" % (sid, dicomdir))
    series, planned = [], []
    for folder in series_folders(dicomdir):
        src = os.path.join(dicomdir, folder)
        nfiles = sum(1 for f in os.listdir(src) if os.path.isfile(os.path.join(src, f)))
        entry = collections.OrderedDict([("folder", folder), ("files", nfiles), ("outputs", [])])
        try:
            jsons = run_dcm2niix(S, src, os.path.join(workdir, "inventory", folder), sidecar_only=True)
        except ConvertError as e:
            entry["outputs"].append(collections.OrderedDict([
                ("status", "not converted"),
                ("reason", "unreadable by dcm2niix: " + str(e).splitlines()[0])]))
            series.append(entry)
            continue
        for j in jsons:
            sc = header_values(read_json(j))
            name, rule, groups = match(S, sc)
            o = collections.OrderedDict([
                ("dcm2niix", os.path.splitext(os.path.basename(j))[0]),
                ("SeriesNumber", sc.get("SeriesNumber")),
                ("SeriesDescription", sc.get("SeriesDescription")),
                ("ImageType", field_text(sc.get("ImageType", ""))),
                ("rule", name)])
            if name is None:
                o["status"], o["reason"] = "not converted", "no rule matches"
            elif rule.get("ignore"):
                o["status"] = "ignored"
            else:
                o["status"] = "to convert"
                values = dict(sc)
                values.update(groups)
                p = {"folder": folder, "src": src, "stem": o["dcm2niix"], "rule": name, "groups": groups,
                     "datatype": rule["datatype"], "suffix": rule["suffix"],
                     "entities": entities(rule, values), "series": sc.get("SeriesNumber"), "entry": o,
                     "header": sc}
                planned.append(p)
            entry["outputs"].append(o)
        if not jsons:
            entry["outputs"].append(collections.OrderedDict([("status", "no output from dcm2niix")]))
        series.append(entry)
    # a folder that dcm2niix splits into several outputs with the same name: an aborted run, whose partial last
    # volume dcm2niix writes as a renumbered series (folder 022 -> series 22 and 1022). The part with the
    # folder's own (lowest) series number is converted; the split-off part is listed, not converted.
    pieces = collections.OrderedDict()
    for p in planned:
        pieces.setdefault((p["folder"], p["datatype"], p["suffix"], tuple(p["entities"].items())), []).append(p)
    fragments = []
    for ps in pieces.values():
        if len(ps) < 2:
            continue
        ps.sort(key=lambda p: (p["series"] if isinstance(p["series"], int) else 10 ** 9, p["stem"]))
        for p in ps:
            p["entry"]["note"] = "series %s split into %d outputs by dcm2niix (an aborted run?)" % (p["folder"], len(ps))
        for p in ps[1:]:
            p["entry"]["status"] = "not converted"
            p["entry"]["reason"] = "split-off part (series %s) of series %s: dcm2niix's partial last volume of " \
                "an aborted run" % (p["series"], p["folder"])
            del p["entry"]["note"]
            fragments.append(p)
    planned = [p for p in planned if p not in fragments]
    number_runs(planned, sub, ses)
    return series, planned


# ------------------------------------------------------------------ ASL
def asl_context(spec, nvol):
    """Volume types for nvol volumes from head + repeat... + tail; (types, problem or None)."""
    head, rep, tail = list(spec.get("head") or []), list(spec.get("repeat") or []), list(spec.get("tail") or [])
    middle = nvol - len(head) - len(tail)
    if middle < 0 or (rep and middle % len(rep)) or (not rep and middle):
        return None, "%d volumes do not fit head %s + n x %s + tail %s" % (nvol, head, rep, tail)
    return head + rep * (middle // len(rep) if rep else 0) + tail, None


def pld_per_volume(types, blocks):
    """PostLabelingDelay per volume: label/control pairs take the blocks' delays in order; other volumes 0."""
    delays = []
    for d, n in blocks:
        delays += [d] * int(n)
    out, pair, seen = [], 0, set()
    problem = None
    for t in types:
        if t in ("label", "control"):
            if t in seen:                       # a new pair starts when a type repeats
                pair += 1
                seen = set()
            seen.add(t)
            if pair >= len(delays):
                problem = "more label/control pairs than pldBlocks gives (%d)" % len(delays)
                out.append(delays[-1] if delays else 0)
            else:
                out.append(delays[pair])
        else:
            out.append(0)
    npairs = pair + 1 if seen else pair
    if problem is None and npairs < len(delays):
        problem = "short run: %d pairs of the %d pldBlocks give" % (npairs, len(delays))
    return out, problem


# ------------------------------------------------------------------ conversion
def finish_output(S, p, rule, nii, sidecar, warnings, unconfirmed):
    """Adds the rule's sidecar fields and ASL files; returns the extra files to move {suffix: path}."""
    values = header_values(sidecar)
    values.update(p["groups"])
    for k, v in (rule.get("sidecar") or {}).items():
        try:
            sidecar[k] = fill(v, values)
        except ConvertError as e:
            warnings.append("%s: sidecar field %s left out (%s)" % (p["name"], k, e))
    unc = [f for f in rule.get("unconfirmed") or []]
    nvol = nifti_volumes(nii)
    if rule.get("minVolumes") and nvol < int(rule["minVolumes"]):
        warnings.append("%s: %d volumes, fewer than minVolumes %s (an incomplete run?; converted: "
                        "belowMinVolumes is warn)" % (p["name"], nvol, rule["minVolumes"]))
    extra = {}
    ac = rule.get("aslcontext")
    if ac is not None:
        types, problem = asl_context(ac, nvol)
        if problem:
            warnings.append("%s: aslcontext not written: %s" % (p["name"], problem))
        else:
            extra["_aslcontext.tsv"] = "volume_type\n" + "\n".join(types) + "\n"
            sidecar["TotalAcquiredPairs"] = min(types.count("label"), types.count("control"))
            if ac.get("pldBlocks"):
                pld, prob = pld_per_volume(types, ac["pldBlocks"])
                sidecar["PostLabelingDelay"] = pld
                if prob:
                    warnings.append("%s: %s" % (p["name"], prob))
    if p["suffix"] == "asl":
        req = ASL_REQUIRED + ASL_REQUIRED_BY_TYPE.get(sidecar.get("ArterialSpinLabelingType"), [])
        missing = [f for f in req if sidecar.get(f) is None]
        for f in missing:
            sidecar.pop(f, None)
        if missing:
            warnings.append("%s: required ASL fields missing: %s" % (p["name"], ", ".join(missing)))
        if "_aslcontext.tsv" not in extra:
            warnings.append("%s: no aslcontext (a BIDS requirement for asl)" % p["name"])
    if unc:
        sidecar["UnconfirmedFields"] = unc
        unconfirmed[p["rel"] + ".nii.gz"] = unc
    sidecar["SourceSeries"] = p["folder"]
    return extra


def scans_value(v):
    """A scans.tsv cell: lists joined with \\, missing values n/a, no tabs or line breaks."""
    if v is None or v == "":
        return "n/a"
    return re.sub(r"[\t\r\n]+", " ", field_text(v))


def scans_columns_doc(columns):
    """scans.json: what each column of scans.tsv holds."""
    doc = collections.OrderedDict([
        ("source_series", {"Description": "The DICOM series folder (series number) the file was converted from."}),
        ("source_description", {"Description": "The series' SeriesDescription (the protocol name on the console): "
                                               "for reference only; the converter's rules read header fields."})])
    for c in columns:
        doc[c] = {"Description": "Computed from the header (hemoConvert.py): " + DERIVED_DOC[c] if c in DERIVED_DOC
                  else "The %s field of the file's JSON sidecar (dcm2niix, or set by its convert rule); n/a: "
                       "not in the sidecar." % c}
    return doc


def run_comment_script(S, p, dest_stem, warnings):
    if not S.commentScript or not os.path.isfile(S.commentScript):
        warnings.append("%s: comment script not found (%s)" % (p["name"], S.commentScript))
        return None
    out = dest_stem + ".comments.txt"
    r = subprocess.run(["bash", S.commentScript, p["src"], "-", p["folder"], str(S.scannerCode), out],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode != 0 or not os.path.isfile(out):
        warnings.append("%s: comment script failed: %s" % (p["name"], r.stdout.strip()[-500:]))
        return None
    return out


def remove_recorded(S, record):
    for o in record.get("files", []):
        f = os.path.join(S.bidsRoot, o["file"])
        if os.path.isfile(f) or os.path.islink(f):
            os.remove(f)


def scratch_prefix(sid):
    """The scratch folders of a session's conversion: <bidsRoot>/.convert_<source ID>_<random>."""
    return ".convert_%s_" % sid


def clear_scratch(S, sid, log=print):
    """Removes scratch folders an earlier conversion of this session left (a killed run). Two conversions of
    one session at once would clash on its files anyway, so a folder of this session is never in use."""
    for d in sorted(glob.glob(os.path.join(S.bidsRoot, scratch_prefix(sid) + "*"))):
        if os.path.isdir(d) and not os.path.islink(d):
            shutil.rmtree(d, ignore_errors=True)
            log("[%s] removed a scratch folder an earlier conversion left: %s" % (sid, os.path.basename(d)))


def convert_session(S, sid, overwrite=False, log=print):
    sub, ses = S.split_id(sid)
    srcdir = os.path.join(S.bidsRoot, "sourcedata", "sub-" + sub, "ses-" + ses)
    rec_path = os.path.join(srcdir, "convert.json")
    if os.path.isfile(rec_path):
        if not overwrite:
            log("[%s] converted already (%s); --overwrite to redo" % (sid, rec_path))
            return None
        remove_recorded(S, read_json(rec_path))
    os.makedirs(S.bidsRoot, exist_ok=True)
    clear_scratch(S, sid, log)
    work = tempfile.mkdtemp(prefix=scratch_prefix(sid), dir=S.bidsRoot)
    warnings, unconfirmed, files = [], collections.OrderedDict(), []
    try:
        series, planned = plan_session(S, sid, work)
        log("[%s] sub-%s ses-%s: %d series" % (sid, sub, ses, len(series)))
        # 1. convert in the work folder; outputs that fail or are too short (belowMinVolumes skip) drop out
        #    before the runs are numbered, so they take no run number
        converted, kept = {}, []
        for p in planned:
            rule = S.rules[p["rule"]]
            if p["folder"] not in converted:
                run_dcm2niix(S, p["src"], os.path.join(work, "convert", p["folder"]), sidecar_only=False)
                converted[p["folder"]] = True
            cdir = os.path.join(work, "convert", p["folder"])
            nii = [f for f in (os.path.join(cdir, p["stem"] + e) for e in (".nii.gz", ".nii")) if os.path.isfile(f)]
            js = os.path.join(cdir, p["stem"] + ".json")
            if not nii or not os.path.isfile(js):
                p["entry"]["status"] = "not converted"
                p["entry"]["reason"] = "failed: dcm2niix gave no %s.nii(.gz) when converting (the sidecar-only " \
                    "run did)" % p["stem"]
                continue
            p["nii"], p["js"], p["cdir"] = nii[0], js, cdir
            nvol = nifti_volumes(nii[0])
            if rule.get("belowMinVolumes") == "skip" and nvol < int(rule["minVolumes"]):
                p["entry"]["status"] = "not converted"
                p["entry"]["reason"] = "%d volumes, fewer than minVolumes %s (an incomplete run; " \
                    "belowMinVolumes is skip)" % (nvol, rule["minVolumes"])
                continue
            kept.append(p)
        for p in planned:
            if p not in kept:
                p["entry"].pop("bids", None)
        number_runs(kept, sub, ses)
        planned = kept
        # 2. name, complete and move the kept outputs
        for p in planned:
            rule = S.rules[p["rule"]]
            nii, js, cdir = p["nii"], p["js"], p["cdir"]
            sidecar = read_json(js)
            extra = finish_output(S, p, rule, nii, sidecar, warnings, unconfirmed)
            p["final"] = header_values(sidecar)
            dest_dir = os.path.join(S.bidsRoot, os.path.dirname(p["rel"]))
            os.makedirs(dest_dir, exist_ok=True)
            dest_stem = os.path.join(S.bidsRoot, p["rel"])
            ext = ".nii.gz" if nii.endswith(".gz") else ".nii"
            moved = [(nii, dest_stem + ext)]
            for other in glob.glob(os.path.join(cdir, p["stem"] + ".*")):     # bval, bvec, ...
                e = other[len(os.path.join(cdir, p["stem"])):]
                if e not in (".nii.gz", ".nii", ".json"):
                    moved.append((other, dest_stem + e))
            for a, b in moved:
                shutil.move(a, b)
            write_json(dest_stem + ".json", sidecar)
            outs = [b for _, b in moved] + [dest_stem + ".json"]
            for suffix, text in extra.items():
                with open(dest_stem + suffix, "w") as f:
                    f.write(text)
                outs.append(dest_stem + suffix)
            if rule.get("commentScript"):
                c = run_comment_script(S, p, dest_stem, warnings)
                if c:
                    outs.append(c)
                    with open(c) as f:
                        ncom = sum(1 for l in f if l.strip())
                    nvol = nifti_volumes(dest_stem + ext)
                    if ncom != nvol:            # e.g. the kept part of a split series (aborted run)
                        warnings.append("%s: the image comments list %d frames, the image has %d"
                                        % (p["name"], ncom, nvol))
            for f in outs:
                files.append(collections.OrderedDict([("file", os.path.relpath(f, S.bidsRoot)), ("md5", md5(f))]))
            p["entry"]["status"] = "converted"
            log("  %s -> %s" % (p["folder"], p["rel"] + ext))
        # scans.tsv
        sesdir = os.path.join(S.bidsRoot, "sub-" + sub, "ses-" + ses)
        done = [p for p in planned if p["entry"].get("status") == "converted" and "bids" in p["entry"]]
        if done:
            scans = os.path.join(sesdir, "sub-%s_ses-%s_scans.tsv" % (sub, ses))
            cols = ["filename", "source_series", "source_description"] + S.scansColumns
            with open(scans, "w") as f:
                f.write("\t".join(cols) + "\n")
                for p in done:
                    vals = [os.path.relpath(os.path.join(S.bidsRoot, p["entry"]["bids"]), sesdir), p["folder"],
                            scans_value(p["entry"]["SeriesDescription"])]
                    vals += [scans_value(p["final"].get(c)) for c in S.scansColumns]
                    f.write("\t".join(vals) + "\n")
            sj = scans[:-len(".tsv")] + ".json"
            write_json(sj, scans_columns_doc(S.scansColumns))
            for x in (scans, sj):
                files.append(collections.OrderedDict([("file", os.path.relpath(x, S.bidsRoot)), ("md5", md5(x))]))
        # sourcedata: the DICOM folder and the record
        os.makedirs(srcdir, exist_ok=True)
        link = os.path.join(srcdir, "dicom")
        dicomdir = os.path.abspath(S.dicomDir.replace("{id}", sid))
        if os.path.islink(link):
            os.remove(link)
        if not os.path.exists(link):
            os.symlink(os.path.relpath(dicomdir, srcdir), link)       # relative: also resolves in a mirror
        for note in sorted({p["entry"]["note"] for p in planned if p["entry"].get("note")}):
            warnings.append(note)
        # what was not converted (apart from series a rule ignores on purpose), and why
        not_conv = []
        for e in series:
            for o in e["outputs"]:
                if o.get("status") == "not converted":
                    not_conv.append(collections.OrderedDict([
                        ("folder", e["folder"]), ("series", o.get("SeriesNumber")),
                        ("description", o.get("SeriesDescription")), ("reason", o.get("reason", ""))]))
        for n in not_conv:
            log("  %s    NOT CONVERTED: %s (%s)" % (n["folder"], n["reason"], n["description"] or "?"))
        for w in warnings:
            log("  warning (converted, check): " + w)
        nign = sum(1 for e in series for o in e["outputs"] if o.get("status") == "ignored")
        log("  %d converted, %d not converted, %d ignored by rule" % (len(planned), len(not_conv), nign))
        record = collections.OrderedDict([
            ("stage", "convert"), ("id", sid), ("subject", sub), ("session", ses),
            ("dicomDir", dicomdir), ("made", now()), ("code", code_version()),
            ("dcm2niix", dcm2niix_version(S)),
            ("settings", collections.OrderedDict([("dcm2niixArgs", S.dcm2niixArgs),
                                                  ("idPattern", S.idPattern.pattern),
                                                  ("rules", S.rules)])),
            ("series", series), ("files", files), ("notConverted", not_conv), ("warnings", warnings),
            ("unconfirmed", unconfirmed)])
        write_json(rec_path, record)
        return record
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ dataset files and tables
def write_dataset_files(S, log=print):
    root = S.bidsRoot
    os.makedirs(root, exist_ok=True)
    dd = os.path.join(root, "dataset_description.json")
    if not os.path.isfile(dd):
        write_json(dd, collections.OrderedDict([
            ("Name", S.datasetName or os.path.basename(os.path.normpath(root))),
            ("BIDSVersion", BIDS_VERSION), ("DatasetType", "raw")]))
        log("wrote " + dd)
    readme = os.path.join(root, "README")
    if not os.path.isfile(readme):
        with open(readme, "w") as f:
            f.write("Converted from DICOM by the pipeline's convert stage (docs/bids-convert.md). The record of each "
                    "session is sourcedata/sub-*/ses-*/convert.json.\n")
    own = sorted({r["datatype"] for r in S.rules.values() if not r.get("ignore") and r["datatype"] not in BIDS_DATATYPES})
    ign = os.path.join(root, ".bidsignore")
    lines = open(ign).read().splitlines() if os.path.isfile(ign) else []
    add = [l for l in ["**/%s/" % d for d in own] if l not in lines]
    if add:
        with open(ign, "w") as f:
            f.write("\n".join(lines + add) + "\n")


def read_cov_table(path):
    """(columns, rows): rows as (id, {column: value}, excluded); '#' rows are excluded, the header is line 1."""
    with open(path) as f:
        lines = [l.rstrip("\n") for l in f if l.strip()]
    if not lines:
        raise ConvertError("empty covariate table: %s" % path)
    cols = lines[0].lstrip("#").split()
    rows = []
    for l in lines[1:]:
        excluded = l.lstrip().startswith("#")
        vals = l.lstrip().lstrip("#").split()
        if not vals:
            continue
        vals += ["NA"] * (len(cols) - len(vals))
        rows.append((vals[0], collections.OrderedDict(zip(cols[1:], vals[1:])), excluded))
    return cols, rows


def tsv_value(v):
    return "n/a" if v in ("NA", "NaN", "nan", "") else v


def read_tsv(path):
    """(columns, rows as dicts) of a TSV file, or ([], []) when it does not exist."""
    if not os.path.isfile(path):
        return [], []
    with open(path) as f:
        lines = [l.rstrip("\n") for l in f if l.strip()]
    if not lines:
        return [], []
    cols = lines[0].split("\t")
    return cols, [collections.OrderedDict(zip(cols, l.split("\t"))) for l in lines[1:]]


EXCLUDE_DOC = ("Why the subject is left out of group statistics; n/a: included. Edit it here: the converter keeps "
               "what is written, and fills it only for a subject new to the table (from a row commented out with '#' "
               "in the covariate table).")


def cmd_validate(S, log=print):
    """The BIDS validator (validate.validator, run by Deno) on the dataset; its report into paths.logDir."""
    if not S.bidsRoot:
        raise ConvertError("paths.bidsRoot is not set")
    v = S.cfg["validate"]
    deno = os.path.expanduser(v["deno"] or "deno")
    if not (os.path.isfile(deno) and os.access(deno, os.X_OK)) and not shutil.which(deno):
        raise ConvertError("Deno not found (validate.deno: %s); docs/bids-convert.md, Validation, says how to "
                           "install it" % v["deno"])
    deno = shutil.which(deno) or deno
    logDir = S.cfg["paths"]["logDir"] or S.allSubjDir
    os.makedirs(logDir, exist_ok=True)
    report = os.path.join(logDir, "bids_validation_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
    env = dict(os.environ, NO_COLOR="1")
    env.pop("LD_LIBRARY_PATH", None)        # a login setup's old libraries (e.g. MATLAB's) break Deno and curl
    cmd = [deno, "run", "-ERWN", v["validator"], os.path.abspath(S.bidsRoot)]
    log("BIDS validation of %s (%s), report: %s" % (os.path.abspath(S.bidsRoot), v["validator"], report))
    t0 = time.time()
    p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    out = p.stdout or ""
    errors = len(re.findall(r"^\s*\[ERROR\]", out, re.M))
    warns = len(re.findall(r"^\s*\[WARNING\]", out, re.M))
    finished = p.returncode == 0 or "Summary:" in out
    if p.returncode == 0:
        verdict = "valid: no errors (%d kinds of warning)" % warns
    elif finished:
        verdict = "%d kinds of error, %d kinds of warning" % (errors, warns)
    else:
        verdict = "the validator did not finish (exit %d)" % p.returncode
        if not os.environ.get("SLURM_JOB_ID"):
            verdict += ("; on a login node Deno often cannot start (a cap on virtual memory): submit it, "
                        "bin/hemoSubmit.sh validate")
    with open(report, "w") as f:
        f.write("BIDS validation of %s\n" % os.path.abspath(S.bidsRoot))
        f.write("Validator: %s (%s)\nCommand: %s\n" % (v["validator"], deno, " ".join(cmd)))
        f.write("Run: %s, %.0f s, exit %d\nResult: %s\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
                                                         time.time() - t0, p.returncode, verdict))
        f.write(out)
    log(out.rstrip())
    log("Result: %s. Report: %s" % (verdict, report))
    return 0 if finished else 1


def write_tables(S, log=print):
    if not S.covTable or not os.path.isfile(S.covTable):
        log("no covariate table (%s): participants.tsv and sessions.tsv not written" % S.covTable)
        return
    cols, rows = read_cov_table(S.covTable)
    sescols = [c for c in cols[1:] if c in S.sessionColumns]
    partcols = [c for c in cols[1:] if c not in S.sessionColumns]
    ppath = os.path.join(S.bidsRoot, "participants.tsv")
    _, before = read_tsv(ppath)
    kept = dict((r["participant_id"], r["exclude"]) for r in before if "exclude" in r and "participant_id" in r)
    parts, sessions, excl = collections.OrderedDict(), collections.OrderedDict(), {}
    for sid, vals, commented in rows:
        ids = S.split_id(sid)
        if not ids:
            log("covariate table: %s does not fit convert.idPattern, left out" % sid)
            continue
        sub, ses = ids
        if not os.path.isdir(os.path.join(S.bidsRoot, "sub-" + sub, "ses-" + ses)):
            continue                                    # only sessions in the dataset
        pv = [tsv_value(vals.get(c, "NA")) for c in partcols]
        if sub in parts and parts[sub] != pv:
            log("covariate table: sub-%s has different subject values in two rows; the first is kept" % sub)
        parts.setdefault(sub, pv)
        if commented:
            excl.setdefault(sub, "commented out in the covariate table")
        sessions.setdefault(sub, []).append(["ses-" + ses] + [tsv_value(vals.get(c, "NA")) for c in sescols])
    src = os.path.abspath(S.covTable)
    with open(ppath, "w") as f:
        f.write("\t".join(["participant_id"] + partcols + ["exclude"]) + "\n")
        for sub, pv in parts.items():
            pid = "sub-" + sub
            ex = kept.get(pid, excl.get(sub, "n/a")) or "n/a"
            f.write("\t".join([pid] + pv + [ex]) + "\n")
            if ex != "n/a":
                log("sub-%s excluded: %s" % (sub, ex))
    desc = collections.OrderedDict((c, {"Description": "Column %s of the covariate table %s." % (c, src)})
                                   for c in partcols)
    desc["exclude"] = {"Description": EXCLUDE_DOC}
    write_json(os.path.join(S.bidsRoot, "participants.json"), desc)
    sdesc = collections.OrderedDict((c, {"Description": "Column %s of the covariate table %s." % (c, src)})
                                    for c in sescols)
    sdesc[hemoSessions.RUN_COLUMN] = {"Description": hemoSessions.RUN_DOC}
    seeds = hemoSessions.seed_from_list(S.cfg, S.split_id, log)
    conflicts, unchosen = [], []
    for sub, rws in sessions.items():
        d = os.path.join(S.bidsRoot, "sub-" + sub)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "sub-%s_sessions.tsv" % sub)
        _, old = hemoSessions.read_tsv(path)
        oldrun = dict((r.get("session_id"), r.get(hemoSessions.RUN_COLUMN, "")) for r in old)
        srows = [collections.OrderedDict(zip(["session_id"] + sescols, r)) for r in rws]
        for r in srows:
            r[hemoSessions.RUN_COLUMN] = oldrun.get(r["session_id"], "")
        conflicts += hemoSessions.apply_run_choice(S.bidsRoot, sub, srows, seeds, log)
        hemoSessions.write_tsv(path, ["session_id"] + sescols + [hemoSessions.RUN_COLUMN], srows)
        for r in srows:
            n = len(hemoSessions.ase_runs(S.bidsRoot, sub, r["session_id"][4:]))
            if r[hemoSessions.RUN_COLUMN] == "n/a" and n > 1:
                unchosen.append("sub-%s %s: %d ASE runs, no ase_run" % (sub, r["session_id"], n))
    write_json(os.path.join(S.bidsRoot, "sessions.json"), sdesc)
    for u in unchosen:
        log("ase_run not chosen (ASE processing stops for it until set): " + u)
    for c in conflicts:
        log("CONFLICT: " + c)
    present = {(s, t) for s, t in (S.split_id(r[0]) or (None, None) for r in rows)}
    for d in sorted(glob.glob(os.path.join(S.bidsRoot, "sub-*", "ses-*"))):
        sub, ses = os.path.basename(os.path.dirname(d))[4:], os.path.basename(d)[4:]
        if (sub, ses) not in present:
            log("covariate table: no row for sub-%s ses-%s" % (sub, ses))
    log("wrote participants.tsv (%d subjects) and sessions.tsv per subject" % len(parts))
    if conflicts:
        raise ConvertError("%d ase_run conflict(s) between sessions.tsv and convert.seedList: resolve them by hand"
                           % len(conflicts))


# ------------------------------------------------------------------ commands
def cmd_list(S, ids, log=print):
    for sid in ids:
        if not S.split_id(sid):
            log("[%s] does not fit convert.idPattern" % sid)
            continue
        work = tempfile.mkdtemp(prefix="hemoConvert_list_")
        try:
            series, planned = plan_session(S, sid, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        sub, ses = S.split_id(sid)
        log("[%s] sub-%s ses-%s" % (sid, sub, ses))
        for e in series:
            for o in e["outputs"]:
                what = o.get("bids") or o.get("status")
                rule = S.rules.get(o.get("rule")) or {}
                if o.get("reason"):
                    what += ": " + o["reason"]
                elif o.get("note"):
                    what += "   <- split"
                if o.get("bids") and rule.get("minVolumes") and e["files"] < int(rule["minVolumes"]):
                    # volumes are counted at conversion; one DICOM file per volume is the usual case
                    what += "   <- %d DICOM files, minVolumes %s: %s" % (
                        e["files"], rule["minVolumes"],
                        "probably not converted" if rule.get("belowMinVolumes") == "skip" else "a warning")
                log("  %-4s %-48s %-12s %s" % (e["folder"], str(o.get("SeriesDescription", ""))[:48],
                                               o.get("rule") or "-", what))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("command", choices=["list", "run", "tables", "validate"])
    ap.add_argument("--sessions", default="", help="source IDs, comma-separated [convert.sessions, else all]")
    ap.add_argument("--overwrite", action="store_true", help="redo converted sessions")
    ap.add_argument("--noTables", action="store_true",
                    help="run: the sessions only, not the dataset files and tables (hemoSubmit.sh's tasks; its "
                         "final job writes them with tables)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        S = Settings(hemoConfig.load(config=a.config, sets=a.sets))
        if a.command == "tables":
            if not S.bidsRoot:
                raise ConvertError("paths.bidsRoot is not set")
            os.makedirs(S.bidsRoot, exist_ok=True)
            write_dataset_files(S)
            write_tables(S)
            return 0
        if a.command == "validate":
            return cmd_validate(S)
        S.require()
        ids = session_ids(S, [s for s in a.sessions.split(",") if s])
        if not ids:
            raise ConvertError("no sessions (convert.sessions, --sessions, or folders matching %s)" % S.dicomDir)
        if a.command == "list":
            cmd_list(S, ids)
            return 0
        if not a.noTables:
            write_dataset_files(S)
        nfail = 0
        for sid in ids:
            if not S.split_id(sid):
                print("[%s] does not fit convert.idPattern; skipped" % sid)
                nfail += 1
                continue
            try:
                convert_session(S, sid, overwrite=a.overwrite)
            except ConvertError as e:
                print("[%s] failed: %s" % (sid, e))
                nfail += 1
        if not a.noTables:
            write_tables(S)
        print("Done: %d session(s), %d failed" % (len(ids), nfail))
        return 1 if nfail else 0
    except (ConvertError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
