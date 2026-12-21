#!/usr/bin/env python3
"""hemoRecon.py: FreeSurfer's recon-all on a converted session's T1, and the brainstem substructures
(segmentBS.sh), into the recon folder the anatomy stage reads (anatomy.fsRecon; docs/recon.md).
Python 3.6+, standard library only.

  hemoRecon.py list [--sessions a,b]         every session of the BIDS dataset: its T1 and its recon's state
  hemoRecon.py run  --sessions a[,b]         recon these sessions (default: every session with a T1 and no recon)
Common options: --config FILE, --set section.key=value (repeatable), as every pipeline script.

Per session (sub-<s>_ses-<t>), in a clean FreeSurfer environment (freesurfer.home; as hemoUnpack.py):
  1. the T1: the first of recon.t1 present, sub-<s>_ses-<t>_<name>.nii.gz in the session's anat/
  2. recon-all -sd <dir> -s <name>.inprogress -i <T1> -all -openmp <n> -itkthreads <n>
         n: the task's cores (SLURM_CPUS_PER_TASK; 1 outside SLURM)
  3. segmentBS.sh <name>.inprogress <dir>          (the brainstem substructures; recon.brainstem)
  4. <name>.inprogress becomes <name> (anatomy.fsRecon), with scripts/hemo-recon.json: the record
A recon folder that exists (finished, or a failed attempt's .inprogress) is never touched: remove it by hand to
redo the session. So a half-made recon never sits where the anatomy stage looks.
"""
import argparse
import collections
import datetime
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402
import hemoSessions  # noqa: E402
from hemoUnpack import fs_env, fs_version  # noqa: E402

WORK = ".inprogress"
RECORD = os.path.join("scripts", "hemo-recon.json")


class ReconError(Exception):
    pass


class Settings(object):
    def __init__(self, cfg):
        self.cfg = cfg
        p = cfg["paths"]
        self.allSubjDir = p["allSubjDir"]
        self.bidsRoot = os.path.normpath(p["bidsRoot"]) if p["bidsRoot"] else ""
        self.fsRecon = cfg["anatomy"]["fsRecon"]
        self.fsHome = cfg["freesurfer"]["home"]
        self.t1 = list(cfg["recon"]["t1"] or [])
        self.brainstem = bool(cfg["recon"]["brainstem"])

    def require(self):
        if not self.bidsRoot:
            raise ReconError("paths.bidsRoot is not set (the BIDS dataset)")
        if "{subject}" not in self.fsRecon or "{session}" not in self.fsRecon:
            raise ReconError("anatomy.fsRecon must be set and hold {subject} and {session}")
        if not self.t1:
            raise ReconError("recon.t1 is empty: no T1 to recon")
        if not self.fsHome or not os.path.isfile(os.path.join(self.fsHome, "SetUpFreeSurfer.sh")):
            raise ReconError("freesurfer.home %r has no SetUpFreeSurfer.sh" % self.fsHome)

    def recon(self, sub, ses):
        d = self.fsRecon.replace("{subject}", sub).replace("{session}", ses)
        return os.path.normpath(d if os.path.isabs(d) else os.path.join(self.allSubjDir, d))

    def t1_file(self, sub, ses):
        """(path, name) of the first recon.t1 present, or (None, None)."""
        anat = os.path.join(self.bidsRoot, "sub-" + sub, "ses-" + ses, "anat")
        for name in self.t1:
            f = os.path.join(anat, "sub-%s_ses-%s_%s.nii.gz" % (sub, ses, name))
            if os.path.isfile(f):
                return f, name
        return None, None


def why_not(S, sid):
    """Why a session cannot be reconned now, or ""."""
    sub, ses = hemoSessions.split_id(sid)
    r = S.recon(sub, ses)
    if os.path.lexists(r):
        return "has a recon at %s (remove it by hand to redo)" % r
    if os.path.lexists(r + WORK):
        return "a failed or running attempt at %s%s (remove it by hand to redo)" % (r, WORK)
    if not S.t1_file(sub, ses)[0]:
        return "no T1 (recon.t1: %s) in its anat/" % ", ".join(S.t1)
    return ""


def todo(S, ids):
    """The sessions without a recon (nor an attempt) that have a T1."""
    return [s for s in ids if not why_not(S, s)]


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run_fs(S, cmd, log, env_extra=None):
    """A FreeSurfer command in a clean environment; its output appended to log; raises on failure."""
    env = fs_env(S)
    env.update(env_extra or {})
    script = 'source "$FREESURFER_HOME/SetUpFreeSurfer.sh" > /dev/null 2>&1 || exit 97; exec "$@"'
    with open(log, "a") as f:
        f.write("\n$ %s\n" % " ".join(cmd))
        f.flush()
        r = subprocess.run(["bash", "-c", script, "fs"] + cmd, env=env, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode == 97:
        raise ReconError("sourcing %s/SetUpFreeSurfer.sh failed" % S.fsHome)
    if r.returncode != 0:
        raise ReconError("%s exited with %d (log: %s)" % (cmd[0], r.returncode, log))


def threads():
    try:
        return max(1, int(os.environ.get("SLURM_CPUS_PER_TASK", "1")))
    except ValueError:
        return 1


def recon_session(S, sid, log=print):
    sub, ses = hemoSessions.split_id(sid)
    why = why_not(S, sid)
    if why:
        raise ReconError("%s: %s" % (sid, why))
    t1, t1name = S.t1_file(sub, ses)
    final = S.recon(sub, ses)
    sd, name = os.path.dirname(final), os.path.basename(final)
    work = name + WORK
    os.makedirs(sd, exist_ok=True)
    n = threads()
    lf = os.path.join(sd, work + ".log")                 # beside the attempt; moved into scripts/ at the end
    t0, started = time.time(), datetime.datetime.now().isoformat(timespec="seconds")
    steps = [["recon-all", "-sd", sd, "-s", work, "-i", t1, "-all", "-openmp", str(n), "-itkthreads", str(n)]]
    if S.brainstem:
        steps.append(["segmentBS.sh", work, sd])
    log("[%s] T1 %s (%s); %d thread(s); recon in %s" % (sid, os.path.basename(t1), t1name, n, os.path.join(sd, work)))
    for cmd in steps:
        log("[%s] %s (started %s)" % (sid, cmd[0], datetime.datetime.now().strftime("%H:%M")))
        run_fs(S, cmd, lf, {"SUBJECTS_DIR": sd})
    for need in ("mri/aparc+aseg.mgz", "mri/aseg.mgz", "mri/T1.mgz") + \
            (("mri/brainstemSsLabels.v13.FSvoxelSpace.mgz",) if S.brainstem else ()):
        if not os.path.isfile(os.path.join(sd, work, need)):
            raise ReconError("%s: %s missing after the run; the attempt stays at %s" % (sid, need, os.path.join(sd, work)))
    rec = collections.OrderedDict([
        ("session", sid), ("t1", collections.OrderedDict([("file", t1), ("name", t1name), ("md5", md5(t1))])),
        ("freesurfer", collections.OrderedDict([("home", S.fsHome), ("version", fs_version(S))])),
        ("threads", n), ("commands", [" ".join(c) for c in steps]),
        ("subjectsDir", sd), ("ranAs", work), ("recon", final),
        ("started", started), ("hours", round((time.time() - t0) / 3600, 2))])
    with open(os.path.join(sd, work, RECORD), "w") as f:
        json.dump(rec, f, indent=2)
        f.write("\n")
    os.rename(lf, os.path.join(sd, work, "scripts", "hemo-recon.log"))
    os.rename(os.path.join(sd, work), final)
    log("[%s] recon done in %.1f h: %s" % (sid, rec["hours"], final))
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
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
        S = Settings(cfg)
        given = [s for s in a.sessions.split(",") if s]
        if a.command == "list":
            for sid in given or hemoSessions.session_ids(cfg):
                sub, ses = hemoSessions.split_id(sid)
                print("%-28s %-34s %s" % (sid, S.t1_file(sub, ses)[1] or "-", why_not(S, sid) or "to recon"))
            return 0
        S.require()
        ids = given or todo(S, hemoSessions.session_ids(cfg))
        if not ids:
            print("No sessions to recon (each has a recon, an attempt, or no T1)")
            return 0
        nfail = 0
        for sid in ids:
            try:
                recon_session(S, sid)
            except (ReconError, OSError) as e:
                print("[%s] Error: recon failed: %s" % (sid, e))
                nfail += 1
        print("Done: %d session(s), %d failed" % (len(ids), nfail))
        return 1 if nfail else 0
    except (ReconError, hemoSessions.SessionError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
