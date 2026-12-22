#!/usr/bin/env python3
"""Tests for the unit lock of bin/aseSweep.sh (one runner per unit), without MATLAB or a cluster.

The real aseSweep.sh runs one planned unit (--sweepDir, --only) with a stub aseFit.sh (it makes a
completed run per subject and copies the lock's owner file) and a fake compiled build. A lock left
by another host is judged by its SLURM job through a fake squeue (FAKE_SQ: RUNNING, gone, invalid,
down); without a job, only a process on this host can be checked.
Run: python3 tests/test_aseSweepLock.py
"""
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
import json

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SWEEP = os.path.join(REPO, "bin", "aseSweep.sh")
BASH = shutil.which("bash") or "/bin/bash"

STUB_FIT = r"""#!/bin/bash
# stub aseFit.sh: a completed run (config_resolved.json) per subject of --dataList, tagged --tag
root=""; list=""; tag=""
while [[ $# -gt 0 ]]; do
	case $1 in
		--allSubjDir) root=$2; shift 2 ;;
		--dataList) list=$2; shift 2 ;;
		--tag) tag=$2; shift 2 ;;
		*) shift ;;
	esac
done
cp "$root/sweeps/sw/units/c1.lock/owner" "$root/owner_seen" 2>/dev/null
n=0
while IFS= read -r s; do
	[[ -z $s ]] && continue
	n=$((n + 1))
	d="$root/${s%%_ses-*}/ses-${s#*_ses-}/ase/fits/20261203_000000_$tag"     # sub-X_ses-Y -> sub-X/ses-Y
	mkdir -p "$d"
	echo '{}' > "$d/config_resolved.json"
	echo "Current Subject: $s ($n/1)"
done < "$root/$list"
"""

FAKE_SQUEUE = r"""#!/bin/bash
# fake squeue -h -j <job> -o %T
case ${FAKE_SQ:-gone} in
	RUNNING) echo RUNNING ;;
	gone) ;;
	invalid) echo "slurm_load_jobs error: Invalid job id specified" >&2; exit 1 ;;
	down) echo "slurm_load_jobs error: Unable to contact slurm controller (connect failure)" >&2; exit 1 ;;
esac
"""



def install_config(tmp):
    """The settings files the copied scripts load (lib/hemoConfigLib.sh, hemoConfig.py, the schema) and
    a study file whose subjects folder is the test's ase/."""
    shutil.copy(os.path.join(REPO, "lib", "hemoConfigLib.sh"), os.path.join(tmp, "repo", "lib"))
    shutil.copy(os.path.join(REPO, "lib", "hemoConfig.py"), os.path.join(tmp, "repo", "lib"))
    os.makedirs(os.path.join(tmp, "repo", "config"), exist_ok=True)
    shutil.copy(os.path.join(REPO, "config", "schema.json"), os.path.join(tmp, "repo", "config"))
    with open(os.path.join(tmp, "repo", "config", "study.json"), "w") as f:
        f.write('{"paths": {"allSubjDir": "%s", "bidsRoot": "."}}\n' % os.path.join(tmp, "ase"))

class TestUnitLock(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesweep_lock_"))
        self.root = os.path.join(self.tmp, "ase")
        bf = os.path.join(self.tmp, "repo", "bin")
        os.makedirs(bf)
        os.makedirs(os.path.join(self.tmp, "repo", "lib"))
        shutil.copy(SWEEP, bf)
        install_config(self.tmp)
        self.write("repo/bin/aseFit.sh", STUB_FIT)
        self.write("bin/run_hemoMatlab.sh", "#!/bin/bash\nexit 0\n", mode=0o755)
        os.makedirs(os.path.join(self.tmp, "runtime"))
        self.write("squeue", FAKE_SQUEUE, mode=0o755)
        os.makedirs(os.path.join(self.root, "sub-subjA", "ses-1", "ase", "fits"))
        self.sweep = os.path.join(self.root, "sweeps", "sw")
        os.makedirs(os.path.join(self.sweep, "units"))
        os.makedirs(os.path.join(self.sweep, "logs"))
        self.write("ase/sweeps/sw/plan.tsv", "condition\ttag\tnSubjects\tfitOverrides\nc1\tsw-sw-c1\t1\t{}\n")
        self.write("ase/sweeps/sw/sweep.env", "name=sw\nexpectedSecPerSubject=60\nunits=c1\nmotion=0\n")
        self.write("ase/sweeps/sw/units/c1.subjects", "sub-subjA_ses-1\n")
        self.write("ase/sweeps/sw/units/c1.args", "--tag\nsw-sw-c1\n")
        self.lock = os.path.join(self.sweep, "units", "c1.lock")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("SLURM_")}
        self.env["SQUEUE"] = os.path.join(self.tmp, "squeue")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text, mode=None):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        if mode:
            os.chmod(p, mode)

    def read(self, p):
        with open(p) as f:
            return f.read()

    def held_by(self, host, pid, job=""):
        os.makedirs(self.lock)
        with open(os.path.join(self.lock, "owner"), "w") as f:
            f.write(f"host={host}\npid={pid}\njob={job}\n")

    def run_unit(self, **env):
        e = dict(self.env, **env)
        return subprocess.run([BASH, os.path.join(self.tmp, "repo", "bin", "aseSweep.sh"),
                               "--sweepDir", self.sweep, "--only", "c1",
                               "--matlabCompiled", os.path.join(self.tmp, "bin"),
                               "--matlabRuntime", os.path.join(self.tmp, "runtime")],
                              capture_output=True, text=True, env=e)

    def fitted(self):
        return os.path.exists(os.path.join(self.root, "sub-subjA", "ses-1", "ase", "fits",
                                           "20261203_000000_sw-sw-c1", "config_resolved.json"))

    def test_free_unit_records_its_slurm_job(self):
        r = self.run_unit(SLURM_ARRAY_JOB_ID="55", SLURM_ARRAY_TASK_ID="3", SLURM_JOB_ID="58")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.fitted())
        self.assertIn("job=55_3", self.read(os.path.join(self.root, "owner_seen")))
        self.assertFalse(os.path.exists(self.lock))                       # released at the end

    def test_job_gone_from_queue_lock_taken_over(self):
        self.held_by("node-elsewhere", 4242, "77_1")
        r = self.run_unit(FAKE_SQ="gone")
        self.assertIn("stale lock removed (process 4242 on node-elsewhere, SLURM job 77_1)", r.stdout)
        self.assertTrue(self.fitted())

    def test_job_purged_lock_taken_over(self):
        self.held_by("node-elsewhere", 4242, "77_1")
        r = self.run_unit(FAKE_SQ="invalid")
        self.assertIn("stale lock removed", r.stdout)
        self.assertTrue(self.fitted())

    def test_job_still_running_unit_skipped(self):
        self.held_by("node-elsewhere", 4242, "77_1")
        r = self.run_unit(FAKE_SQ="RUNNING")
        self.assertIn("already running (host node-elsewhere, process 4242, SLURM job 77_1); skipped", r.stdout)
        self.assertFalse(self.fitted())
        self.assertTrue(os.path.exists(self.lock))

    def test_controller_unreachable_unit_skipped(self):
        self.held_by("node-elsewhere", 4242, "77_1")
        r = self.run_unit(FAKE_SQ="down")
        self.assertIn("cannot be checked from here; skipped. If it is not running, remove", r.stdout)
        self.assertFalse(self.fitted())
        self.assertTrue(os.path.exists(self.lock))

    def test_other_host_without_job_unit_skipped(self):
        self.held_by("node-elsewhere", 4242)
        r = self.run_unit(SQUEUE="squeue_that_does_not_exist")
        self.assertIn("cannot be checked from here", r.stdout)
        self.assertFalse(self.fitted())

    def test_this_host_process_ended_lock_taken_over(self):
        p = subprocess.Popen(["true"]); p.wait()                           # a process ID no longer in use
        self.held_by(socket.gethostname(), p.pid)
        r = self.run_unit(SQUEUE="squeue_that_does_not_exist")
        self.assertIn("stale lock removed", r.stdout)
        self.assertTrue(self.fitted())

    def test_status_shows_stopped_for_ended_job(self):
        self.write("ase/sweeps/sw/units/c1.status",
                   "state=running\nstart=1764750000\nhost=node-elsewhere\npid=4242\njob=77_1\ntodo=1\n")
        def status(sq):
            e = dict(self.env, FAKE_SQ=sq)
            return subprocess.run([BASH, os.path.join(self.tmp, "repo", "bin", "aseSweep.sh"),
                                   "--status", self.sweep], capture_output=True, text=True, env=e).stdout
        self.assertRegex(status("gone"), r"c1\s+stopped")
        self.assertRegex(status("RUNNING"), r"c1\s+running")


class TestEstimates(unittest.TestCase):
    """aseSweep.sh --status: per-unit measured times, pooled rate, units at the same time, first guess."""
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesweep_est_"))
        self.root = os.path.join(self.tmp, "ase")
        os.makedirs(os.path.join(self.root, "sweeps"))
        self.write("squeue", "#!/bin/bash\necho RUNNING\n", 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("SLURM_")}
        self.env["SQUEUE"] = os.path.join(self.tmp, "squeue")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text, mode=None):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        if mode:
            os.chmod(p, mode)

    def sweep(self, name, units, expected=60):
        """units: (cond, status text or None, number of its 10 subjects with a completed run)"""
        subj = [f"s{i}" for i in range(10)]
        plan = "condition\ttag\tnSubjects\tfitOverrides\n"
        for cond, status, nDone in units:
            tag = f"sw-{name}-{cond}"
            plan += f"{cond}\t{tag}\t10\t{{}}\n"
            self.write(f"ase/sweeps/{name}/units/{cond}.subjects", "".join(f"sub-{s}_ses-1\n" for s in subj))
            if status:
                self.write(f"ase/sweeps/{name}/units/{cond}.status", status)
            for s in subj[:nDone]:
                self.write(f"ase/sub-{s}/ses-1/ase/fits/20261203_000000_{tag}/config_resolved.json", "{}")
        self.write(f"ase/sweeps/{name}/plan.tsv", plan)
        self.write(f"ase/sweeps/{name}/sweep.env", f"name={name}\nexpectedSecPerSubject={expected}\nunits=x\nmotion=0\n")
        return os.path.join(self.root, "sweeps", name)

    def status(self, d):
        r = subprocess.run([BASH, SWEEP, "--status", d], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_running_units_measured_and_parallel(self):
        import time
        t = int(time.time())
        d = self.sweep("est", [
            ("u1", f"state=running\nstart={t - 600}\nhost=nodeX\npid=1\njob=77_1\ntodo=10\n", 4),   # 4 fitted in 10 min
            ("u2", f"state=done\nstart={t - 2000}\nend={t - 1000}\nseconds=1000\ntodo=10\nfitted=10\nfailed=0\nsecPerSubject=100\n", 10),
            ("u3", None, 0)])
        out = self.status(d)
        self.assertRegex(out, r"u1\s+running\s+4/10\s+.*\s2m30s\n")              # its own rate: 600 s / 4
        self.assertRegex(out, r"u2\s+done\s+10/10\s+.*\s1m40s\n")
        self.assertIn("Running units: the last ends about", out)
        # pooled (600 + 1000) / (4 + 10) = 114 s
        self.assertIn("Not started: 1 unit(s), 10 subject fit(s); about 19m00s each once running (1m54s per subject, measured)", out)

    def test_first_guess_from_earlier_sweeps(self):
        d = self.sweep("new", [("u1", None, 0)], expected=60)
        self.assertIn("at 1m00s per subject (spec's guess)", self.status(d))
        self.write("ase/sweeps/old/manifest.tsv",
                   "condition\ttag\tstate\tnSubjects\tnDone\tstart\tend\tseconds\tfitted\tfailed\tsecPerSubject\tfitOverrides\n"
                   "a\tt\tdone\t10\t10\t\t\t700\t10\t0\t70\t{}\nb\tt\tdone\t10\t10\t\t\t770\t10\t0\t77\t{}\n"
                   "c\tt\tdone\t10\t10\t\t\t900\t10\t0\t90\t{}\n")
        self.assertIn("at 1m17s per subject (median of earlier sweeps)", self.status(d))

    def test_one_runner_adds_up(self):
        import time
        t = int(time.time())
        d = self.sweep("seq", [("u1", f"state=running\nstart={t - 300}\nhost=elsewhere\npid=1\njob=\ntodo=10\n", 5),
                               ("u2", None, 0)])
        out = self.status(d)                                                  # one runner, no SLURM job
        self.assertIn("Subject fits left: 15; at 1m00s per subject (measured): about 15m00s", out)


FAKE_BUILD = r"""#!/bin/bash
# fake compiled build: sweepMotionDecide writes a "correct" decision row per subject of its list; an anchor
# window other than 8 ms (the fake sessions' own) gets its own window and transforms file, as the real one
entry=$2; args=$3
[[ $entry == sweepMotionDecide ]] || exit 0
python3 - "$args" <<'PY'
import json, sys
a = json.load(open(sys.argv[1]))
subs = [l.strip() for l in open(a["subjects"]) if l.strip()]
M = dict(l.strip().split("=", 1) for l in open(a["motionFile"]) if "=" in l)
W = M.get("motionAnchorMaxDTE", "8")
win, mat = ("-", "mat.1D") if float(W) == 8 else (W, a["outDir"] + "/ase_e1_mc_mat_w" + W + ".aff12.1D")
with open(a["resultFile"], "w") as f:
    f.write("subject\tok\tdecision\tapplied\tnExcluded\trepDropped\tnEchos\traw\tmatFile\tbaseFile\tmessage\twindow\n")
    for s in subs:
        f.write(f"{s}\t1\tcorrect\twsinc5\t0\t-\t2\tase_e1.nii,ase_e2.nii\t{mat}\tbase.nii\t-\t{win}\n")
PY
"""

FAKE_AFNI = r"""#!/bin/bash
# fake 3dAllineate / 3dTcat / 3dvolreg: makes the -prefix (3dvolreg: -dfile, -1Dmatrix_save) files, logs the call
p=""; while [[ $# -gt 0 ]]; do
	case $1 in -prefix) p=$2 ;; -dfile|-1Dmatrix_save) echo "0 0 0" > "$2" ;; esac; shift
done
[[ $p == NULL ]] && p=/dev/null
touch "$p" && echo "$(basename "$0") $(basename "$(dirname "$(dirname "$PWD")")")/$(basename "$(dirname "$PWD")")/$(basename "$PWD") $p" >> "$FAKE_AFNI_LOG"
"""


class TestPrepSets(unittest.TestCase):
    """aseSweep.sh --prepSets <subject>: a subject's image sets and links for every unit, built once."""
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesweep_sets_"))
        self.root = os.path.join(self.tmp, "ase")
        bf = os.path.join(self.tmp, "repo", "bin")
        os.makedirs(bf)
        os.makedirs(os.path.join(self.tmp, "repo", "lib"))
        shutil.copy(SWEEP, bf)
        install_config(self.tmp)
        self.write("repo/bin/aseFit.sh", STUB_FIT.replace("c1.lock", "u1.lock"))
        self.write("bin/run_hemoMatlab.sh", FAKE_BUILD, 0o755)
        os.makedirs(os.path.join(self.tmp, "runtime"))
        for t in ("3dAllineate", "3dTcat", "3dvolreg"):
            self.write(f"afni/{t}", FAKE_AFNI, 0o755)
        self.sweep = os.path.join(self.root, "sweeps", "p")
        plan = "condition\ttag\tnSubjects\tfitOverrides\n"
        for u in ("u1", "u2"):
            plan += f"{u}\tsw-p-{u}\t2\t{{}}\n"
            self.write(f"ase/sweeps/p/units/{u}.subjects", "sub-sA_ses-1\nsub-sB_ses-1\n")
            self.write(f"ase/sweeps/p/units/{u}.motion", "motionThreshLow=0\n")
            self.write(f"ase/sweeps/p/units/{u}.args", f"--tag\nsw-p-{u}\n")
        self.write("ase/sweeps/p/plan.tsv", plan)
        self.write("ase/sweeps/p/sweep.env", "name=p\nexpectedSecPerSubject=60\nunits=u1,u2\nmotion=1\n")
        os.makedirs(os.path.join(self.sweep, "logs"))
        for sub in ("sA", "sB"):
            os.makedirs(os.path.join(self.root, "sub-" + sub, "ses-1", "ase", "fits"))
        self.afniLog = os.path.join(self.tmp, "afni.log")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("SLURM_")}
        self.env.update(PATH=os.path.join(self.tmp, "afni") + os.pathsep + os.environ["PATH"],
                        FAKE_AFNI_LOG=self.afniLog, SQUEUE="squeue_that_does_not_exist")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text, mode=None):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        if mode:
            os.chmod(p, mode)

    def run_sweep(self, *args):
        r = subprocess.run([BASH, os.path.join(self.tmp, "repo", "bin", "aseSweep.sh"), "--sweepDir", self.sweep,
                            "--matlabCompiled", os.path.join(self.tmp, "bin"),
                            "--matlabRuntime", os.path.join(self.tmp, "runtime"), *args],
                           capture_output=True, text=True, env=self.env)
        return r

    def builds(self):
        return open(self.afniLog).read().splitlines() if os.path.exists(self.afniLog) else []

    def link(self, sub, unit, e=1):
        return os.path.join(self.root, "sub-" + sub, "ses-1", "ase", "sweeps", "p", f"ase_e{e}_proc_sw-p-{unit}.nii.gz")

    def test_sets_of_one_subject_then_units_only_fit(self):
        r = self.run_sweep("--prepSets", "sub-sA_ses-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b = self.builds()
        self.assertEqual(len(b), 2, b)                                         # corrected set, 2 echoes, once
        self.assertTrue(all("3dAllineate sub-sA/ses-1/ase" in x for x in b), b)
        for u in ("u1", "u2"):                                                  # linked for both units
            self.assertTrue(os.path.lexists(self.link("sA", u)) and os.path.exists(self.link("sA", u)))
        self.assertFalse(os.path.lexists(self.link("sB", "u1")))
        self.assertIn("sets sub-sA_ses-1: 2 unit(s) ready, 0 failed", r.stdout)
        # the unit then builds only what is missing (sB), and fits both subjects
        r = self.run_sweep("--only", "u1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b = self.builds()
        self.assertEqual(len(b), 4, b)
        self.assertTrue(all("sub-sB/ses-1/ase" in x for x in b[2:]), b)
        for sub in ("sA", "sB"):
            self.assertTrue(os.path.exists(os.path.join(self.root, "sub-" + sub, "ses-1", "ase", "fits",
                                                        "20261203_000000_sw-p-u1", "config_resolved.json")))
        # again: u1 is fitted for sA (skipped), u2 still needs it, its set exists: nothing built
        r = self.run_sweep("--prepSets", "sub-sA_ses-1")
        self.assertIn("sets sub-sA_ses-1: 1 unit(s) ready", r.stdout)
        self.assertEqual(len(self.builds()), 4)
        self.assertEqual([f for f in os.listdir(os.path.join(self.sweep, "units")) if f.startswith(".sets_")], [])

    def test_anchor_window_registered_once_and_corrected(self):
        # sessions as preprocessed with an 8 ms window; unit u2 asks for 4 ms
        for sub in ("sA", "sB"):
            sd = f"ase/sub-{sub}/ses-1/ase"
            self.write(f"{sd}/preproc/ase_motion_decision.json",
                       '{"motionMode": "anchors", "settings": {"anchorMaxDTE_ms": 8, "volregOpts": "-Fourier"}}')
            dte = list(range(0, 10)) * 2 + [9, 9]                            # 2 repetitions of dTE 0..9, 2 z-shim
            self.write(f"{sd}/ase_hdr.json", json.dumps({"echos": [{"echo": 1, "series": "022", "dTE_ms": dte,
                                                                   "MaxDTE_ms": 9, "StepDTE_ms": 1}]}))
        self.write("ase/sweeps/p/units/u1.motion", "motionThreshLow=0\nmotionAnchorMaxDTE=8\n")
        self.write("ase/sweeps/p/units/u2.motion", "motionThreshLow=0\nmotionAnchorMaxDTE=4\n")
        r = self.run_sweep("--prepSets", "sub-sA_ses-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b = self.builds()
        reg = [x for x in b if x.startswith("3dvolreg")]
        self.assertEqual(len(reg), 1, b)                                       # only the 4 ms window
        al = [x for x in b if x.startswith("3dAllineate")]
        self.assertEqual(len(al), 4, b)                                        # corr and corr-w4, 2 echoes each
        self.assertFalse([x for x in b if x.startswith("3dTcat")], b)          # neither is a raw copy
        self.assertTrue(any("corr-w4" in x for x in al), al)
        d = os.path.join(self.root, "sub-sA", "ses-1", "ase", "sweeps", "p")
        self.assertEqual(open(os.path.join(d, "ase_e1_mc_anchor_w4.frames")).read().strip(), "0,1,2,3,4,10,11,12,13,14")
        self.assertEqual(os.readlink(self.link("sA", "u2")), "ase_e1_proc_sw-p-corr-w4.nii.gz")
        self.assertEqual(os.readlink(self.link("sA", "u1")), "ase_e1_proc_sw-p-corr.nii.gz")
        self.assertIn("anchor window 4 ms: 10 anchor frames registered", r.stdout)
        r = self.run_sweep("--prepSets", "sub-sA_ses-1")                                 # again: nothing new
        self.assertEqual(len(self.builds()), len(b))

    def test_subject_not_in_the_sweep(self):
        r = self.run_sweep("--prepSets", "sub-zz_ses-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("sets sub-zz_ses-1: 0 unit(s) ready, 0 failed", r.stdout)
        self.assertEqual(self.builds(), [])

    def test_needs_a_planned_sweep(self):
        r = subprocess.run([BASH, SWEEP, "--prepSets", "sub-sA_ses-1", "--spec", "x.json"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--prepSets needs --sweepDir", r.stderr)


class TestPruneSets(TestUnitLock):
    """--collect deletes the per-window corrected sets once no unit has subjects left (--keepImages keeps)."""

    def setUp(self):
        TestUnitLock.setUp(self)
        d = os.path.join(self.root, "sub-subjA", "ses-1", "ase", "sweeps", "sw")
        os.makedirs(d)
        self.d = d
        for n in ("ase_e1_proc_sw-sw-corr-w60.nii.gz", "ase_e1_proc_sw-sw-corr.nii.gz",
                  "ase_e1_proc_sw-sw-raw.nii.gz", "ase_frame_use_sw-sw-c1.1D"):
            self.write(os.path.relpath(os.path.join(d, n), self.tmp), "x" * 2048)
        os.symlink("ase_e1_proc_sw-sw-corr-w60.nii.gz", os.path.join(d, "ase_e1_proc_sw-sw-c1.nii.gz"))
        os.symlink("ase_e1_proc_sw-sw-corr.nii.gz", os.path.join(d, "ase_e1_proc_sw-sw-c2.nii.gz"))

    def collect(self, *extra):
        return subprocess.run([BASH, os.path.join(self.tmp, "repo", "bin", "aseSweep.sh"),
                               "--status", self.sweep, "--collect",
                               "--matlabCompiled", os.path.join(self.tmp, "bin"),
                               "--matlabRuntime", os.path.join(self.tmp, "runtime")] + list(extra),
                              capture_output=True, text=True, env=self.env)

    def left(self):
        return sorted(os.listdir(self.d))

    def test_subjects_left_sets_kept(self):
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Per-window image sets kept: unit c1 has subjects left", r.stdout)
        self.assertIn("ase_e1_proc_sw-sw-corr-w60.nii.gz", self.left())

    def test_all_done_window_sets_deleted(self):
        self.assertEqual(self.run_unit().returncode, 0)
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Deleted 1 per-window image set file(s)", r.stdout)
        self.assertEqual(self.left(), ["ase_e1_proc_sw-sw-c2.nii.gz", "ase_e1_proc_sw-sw-corr.nii.gz",
                                       "ase_e1_proc_sw-sw-raw.nii.gz", "ase_frame_use_sw-sw-c1.1D"])

    def test_keep_images(self):
        self.assertEqual(self.run_unit().returncode, 0)
        r = self.collect("--keepImages")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ase_e1_proc_sw-sw-corr-w60.nii.gz", self.left())
        self.assertIn("ase_e1_proc_sw-sw-c1.nii.gz", self.left())

if __name__ == "__main__":
    unittest.main(verbosity=2)
