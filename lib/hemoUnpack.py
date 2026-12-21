#!/usr/bin/env python3
"""hemoUnpack.py: a raw DICOM session (one folder of unsorted files, as the scanner exports them) sorted into
one folder per series by FreeSurfer's dcmunpack, the layout the conversion reads (docs/unpack.md).
Python 3.6+, standard library only.

  hemoUnpack.py list [--sessions a,b]          every session folder in unpack.rawDir: raw (to unpack) or unpacked
  hemoUnpack.py run  --sessions a[,b]          unpack these raw sessions (default: every raw session)
Common options: --config FILE, --set section.key=value (repeatable), as every pipeline script.

A session folder (unpack.rawDir with {id}) is raw when it holds files and its series folder (convert.dicomDir)
is missing or empty. Unpacking it, in a clean FreeSurfer environment (freesurfer.home; LD_LIBRARY_PATH and the
login shell's FreeSurfer variables cleared):
  1. dcmunpack -src <session> -index-out index.dat -scanonly series-info.dat
         reads every file's header (about 1 s a file, the slow part); no -targ, so no series need naming
  2. dcmunpack -src <session> -targ <temp> -index-in index.dat -copy-only -run <N> dcm nii series_<N> ...
         every series the scan found, copied into <temp>/dcm/<NNN>/ (seconds: the index is reused)
  3. each series folder must hold as many files as the index lists for it; then <temp>/dcm becomes
     convert.dicomDir, and <temp> (dcmunpack's logs, the scan, unpack.json: the record) becomes
     convert.dicomDir + ".unpack". A failure leaves the session raw, as it was.
The temporary folder is beside the session folder (.<id>.unpacking), out of dcmunpack's reach (it searches the
whole session folder), and removed when a later attempt starts.
"""
import argparse
import collections
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402

MARK = ".hemoUnpack"                                   # in a temporary folder this script made
CLEARED = ["LD_LIBRARY_PATH", "FSFAST_HOME", "MNI_DIR", "SUBJECTS_DIR", "FSF_OUTPUT_FORMAT", "FREESURFER_HOME",
           "PERL5LIB", "MINC_BIN_DIR", "MINC_LIB_DIR", "MNI_DATAPATH", "MNI_PERL5LIB",
           "LOCAL_DIR", "FUNCTIONALS_DIR"]


class UnpackError(Exception):
    pass


class Settings(object):
    def __init__(self, cfg):
        self.allSubjDir = cfg["paths"]["allSubjDir"]
        self.rawDir = self._abs(cfg["unpack"]["rawDir"])
        self.dicomDir = self._abs(cfg["convert"]["dicomDir"])
        self.fsHome = cfg["freesurfer"]["home"]
        self.idPattern = re.compile(cfg["convert"]["idPattern"])

    def _abs(self, d):
        return os.path.normpath(os.path.join(self.allSubjDir, d)) if d and not os.path.isabs(d) else d

    def require(self):
        for name, v in (("unpack.rawDir", self.rawDir), ("convert.dicomDir", self.dicomDir)):
            if not v or "{id}" not in v:
                raise UnpackError("%s must be set and hold {id}" % name)
        if not self.fsHome:
            raise UnpackError("freesurfer.home is not set (the FreeSurfer whose dcmunpack sorts the files)")
        if not os.path.isfile(os.path.join(self.fsHome, "SetUpFreeSurfer.sh")):
            raise UnpackError("no SetUpFreeSurfer.sh in freesurfer.home %s" % self.fsHome)

    def raw(self, sid):
        return self.rawDir.replace("{id}", sid)

    def dcm(self, sid):
        return self.dicomDir.replace("{id}", sid)

    def temp(self, sid):
        r = self.raw(sid).rstrip("/")
        return os.path.join(os.path.dirname(r), "." + os.path.basename(r) + ".unpacking")


def visible(names):
    return [n for n in names if not n.startswith(".")]


def state(S, sid):
    """'raw', 'unpacked' or why the folder is neither (no files, ...)."""
    raw = S.raw(sid)
    if not os.path.isdir(raw):
        return "no folder %s" % raw
    dcm = S.dcm(sid)
    if os.path.isdir(dcm) and visible(os.listdir(dcm)):
        return "unpacked"
    names = visible(os.listdir(raw))
    if not any(os.path.isfile(os.path.join(raw, n)) for n in names):
        return "no files in %s" % raw
    return "raw"


def session_ids(S):
    """Every folder unpack.rawDir matches whose name fits convert.idPattern."""
    pre, post = S.rawDir.split("{id}", 1)
    base = os.path.dirname(pre) if not os.path.basename(pre) else None
    if base is None:
        raise UnpackError("unpack.rawDir: {id} must be a whole folder name (got %s)" % S.rawDir)
    if not os.path.isdir(base):
        raise UnpackError("unpack.rawDir: no folder %s" % base)
    out = []
    for n in sorted(visible(os.listdir(base))):
        if S.idPattern.match(n) and os.path.isdir(S.raw(n)):
            out.append(n)
    return out


def raw_sessions(S, given=()):
    """The sessions to unpack: the given ones (each must be raw), or every raw one."""
    if not given:
        return [s for s in session_ids(S) if state(S, s) == "raw"]
    bad = ["%s: %s" % (g, state(S, g)) for g in given if state(S, g) != "raw"]
    if bad:
        raise UnpackError("%d of %d session(s) not raw; nothing done:\n  %s\n(a session is raw when its folder "
                          "holds files and its series folder is missing or empty)" % (len(bad), len(given),
                                                                                      "\n  ".join(bad)))
    return list(given)


# ------------------------------------------------------------------ dcmunpack
def fs_env(S):
    env = {k: v for k, v in os.environ.items() if k not in CLEARED}
    env["FREESURFER_HOME"] = S.fsHome
    return env


def dcmunpack(S, args, log):
    """Runs dcmunpack in a clean FreeSurfer environment, its output appended to log; raises on failure."""
    script = 'source "$FREESURFER_HOME/SetUpFreeSurfer.sh" > /dev/null 2>&1 || exit 97; exec dcmunpack "$@"'
    with open(log, "a") as f:
        f.write("\n$ dcmunpack %s\n" % " ".join(args))
        f.flush()
        r = subprocess.run(["bash", "-c", script, "dcmunpack"] + args, env=fs_env(S), stdout=f,
                           stderr=subprocess.STDOUT)
    if r.returncode == 97:
        raise UnpackError("sourcing %s/SetUpFreeSurfer.sh failed" % S.fsHome)
    if r.returncode != 0:
        raise UnpackError("dcmunpack exited with %d (log: %s)" % (r.returncode, log))


def read_index(path):
    """{series number: [files]} from dcmunpack's index (column 2 the series, column 11 the file)."""
    out = collections.OrderedDict()
    with open(path) as f:
        for n, line in enumerate(f, 1):
            t = line.split()
            if not t:
                continue
            if len(t) < 11 or not t[1].isdigit():
                raise UnpackError("%s line %d: not the index dcmunpack writes (series number in column 2, "
                                  "file in column 11): %s" % (path, n, line.strip()[:200]))
            out.setdefault(int(t[1]), []).append(t[10])
    return collections.OrderedDict(sorted(out.items()))


def read_descriptions(path):
    """{series number: description} from dcmunpack's series-info.dat (column 2 the series, 3 the description)."""
    out = {}
    if os.path.isfile(path):
        with open(path) as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[1].isdigit():
                    out[int(t[1])] = t[2]
    return out


def all_files(root):
    out = []
    for dp, dns, fns in os.walk(root, followlinks=True):
        out += [os.path.join(dp, f) for f in fns]
    return out


def fs_version(S):
    for name in ("build-stamp.txt", "VERSION"):
        p = os.path.join(S.fsHome, name)
        if os.path.isfile(p):
            with open(p) as f:
                return f.read().strip()
    return ""


def unpack_session(S, sid, log=print):
    raw, dcm, tmp = S.raw(sid), S.dcm(sid), S.temp(sid)
    st = state(S, sid)
    if st != "raw":
        raise UnpackError("%s: %s" % (sid, st))
    if os.path.lexists(tmp):                           # an earlier attempt's: only ever one this script made
        if not os.path.isfile(os.path.join(tmp, MARK)):
            raise UnpackError("%s exists and was not made by hemoUnpack.py: move it away" % tmp)
        log("[%s] removing an earlier attempt's %s" % (sid, tmp))
        shutil.rmtree(tmp)
    os.makedirs(os.path.join(tmp, "scan"))
    open(os.path.join(tmp, MARK), "w").close()
    lf = os.path.join(tmp, "unpack.log")
    t0, started = time.time(), datetime.datetime.now().isoformat(timespec="seconds")
    sub = os.path.basename(dcm.rstrip("/"))
    index, info = os.path.join(tmp, "scan", "index.dat"), os.path.join(tmp, "scan", "series-info.dat")

    log("[%s] scanning %s (dcmunpack reads every file's header: about 1 s a file)" % (sid, raw))
    scan = ["-src", raw, "-index-out", index, "-scanonly", info, "-log", os.path.join(tmp, "scan", "dcmunpack.log")]
    dcmunpack(S, scan, lf)
    series = read_index(index)
    if not series:
        raise UnpackError("%s: the scan found no DICOM files (log: %s)" % (sid, lf))
    found = all_files(raw)
    indexed = {os.path.realpath(f) for fs in series.values() for f in fs}
    left = sorted(os.path.relpath(f, raw) for f in found if os.path.realpath(f) not in indexed)
    log("[%s] %d series, %d DICOM files%s" % (sid, len(series), len(indexed),
                                              "; %d other file(s) left out" % len(left) if left else ""))

    runs = []
    for s in series:
        runs += ["-run", str(s), sub, "nii", "series_%d" % s]
    copy = ["-src", raw, "-targ", tmp, "-index-in", index, "-copy-only"] + runs
    dcmunpack(S, copy, lf)

    desc = read_descriptions(info)
    rows, bad = [], []
    for s, files in series.items():
        d = os.path.join(tmp, sub, "%03d" % s)
        have = [n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n))] if os.path.isdir(d) else []
        want = sorted(os.path.basename(f) for f in files)
        if sorted(have) != want:
            bad.append("series %d: %d file(s) copied, %d in the index" % (s, len(have), len(want)))
        rows.append(collections.OrderedDict([("series", s), ("folder", "%03d" % s),
                                             ("description", desc.get(s, "")), ("files", len(want))]))
    if bad:
        raise UnpackError("%s: the copy does not match the scan; the session is left raw (%s): %s"
                          % (sid, tmp, "; ".join(bad)))

    if os.path.isdir(dcm):                             # an empty series folder (checked by state())
        os.rmdir(dcm)
    shutil.move(os.path.join(tmp, sub), dcm)
    rec = collections.OrderedDict([
        ("id", sid), ("source", raw), ("dicomDir", dcm),
        ("freesurfer", collections.OrderedDict([("home", S.fsHome), ("version", fs_version(S))])),
        ("commands", ["dcmunpack " + " ".join(scan), "dcmunpack " + " ".join(copy)]),
        ("started", started), ("seconds", round(time.time() - t0)),
        ("series", rows), ("filesLeftOut", left),
        ("note", "filesLeftOut: files in the session folder that dcmunpack's scan did not take as DICOM")])
    with open(os.path.join(tmp, "unpack.json"), "w") as f:
        json.dump(rec, f, indent=2)
        f.write("\n")
    os.remove(os.path.join(tmp, MARK))
    keep = dcm.rstrip("/") + ".unpack"
    if os.path.lexists(keep):
        old = keep + "." + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        os.rename(keep, old)
        log("[%s] an earlier record moved to %s" % (sid, old))
    shutil.move(tmp, keep)
    log("[%s] unpacked: %d series into %s (%d min); record and logs in %s"
        % (sid, len(rows), dcm, round((time.time() - t0) / 60), keep))
    for r in rows:
        log("  %s  %5d file(s)  %s" % (r["folder"], r["files"], r["description"]))
    return rec


# ------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["list", "run"])
    ap.add_argument("--sessions", default="")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        S = Settings(hemoConfig.load(config=a.config, sets=a.sets))
        given = [s for s in a.sessions.split(",") if s]
        if a.command == "list":
            for sid in given or session_ids(S):
                print("%-24s %s" % (sid, state(S, sid)))
            return 0
        S.require()
        ids = raw_sessions(S, given)
        if not ids:
            print("No raw sessions in %s" % S.rawDir)
            return 0
        nfail = 0
        for sid in ids:
            try:
                unpack_session(S, sid)
            except (UnpackError, OSError) as e:
                print("[%s] Error: unpacking failed: %s" % (sid, e))
                nfail += 1
        print("Done: %d session(s), %d failed" % (len(ids), nfail))
        return 1 if nfail else 0
    except (UnpackError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
