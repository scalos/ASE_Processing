#!/usr/bin/env python3
"""Tests for the unit lock of BashFiles/aseSweep.sh (one runner per unit), without MATLAB or a cluster.

The real aseSweep.sh runs one planned unit (--sweepDir, --only) with a stub aseFit.sh (it makes a
completed run per subject and copies the lock's owner file) and a fake compiled build. A lock left
by another host is judged by its SLURM job through a fake squeue (FAKE_SQ: RUNNING, gone, invalid,
down); without a job, only a process on this host can be checked.
Run: python3 Tests/test_aseSweepLock.py
"""
import os
import shutil
import socket
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SWEEP = os.path.join(REPO, "BashFiles", "aseSweep.sh")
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
	mkdir -p "$root/$s/session_ase/fits/20261203_000000_$tag"
	echo '{}' > "$root/$s/session_ase/fits/20261203_000000_$tag/config_resolved.json"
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


class TestUnitLock(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesweep_lock_"))
        self.root = os.path.join(self.tmp, "ase")
        bf = os.path.join(self.tmp, "repo", "BashFiles")
        os.makedirs(bf)
        shutil.copy(SWEEP, bf)
        self.write("repo/BashFiles/aseFit.sh", STUB_FIT)
        self.write("bin/run_aseMatlab.sh", "#!/bin/bash\nexit 0\n", mode=0o755)
        os.makedirs(os.path.join(self.tmp, "runtime"))
        self.write("squeue", FAKE_SQUEUE, mode=0o755)
        os.makedirs(os.path.join(self.root, "subjA", "session_ase", "fits"))
        self.sweep = os.path.join(self.root, "sweeps", "sw")
        os.makedirs(os.path.join(self.sweep, "units"))
        os.makedirs(os.path.join(self.sweep, "logs"))
        self.write("ase/sweeps/sw/plan.tsv", "condition\ttag\tnSubjects\tfitOverrides\nc1\tsw-sw-c1\t1\t{}\n")
        self.write("ase/sweeps/sw/sweep.env", "name=sw\nexpectedSecPerSubject=60\nunits=c1\nmotion=0\n")
        self.write("ase/sweeps/sw/units/c1.subjects", "subjA\n")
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
        return subprocess.run([BASH, os.path.join(self.tmp, "repo", "BashFiles", "aseSweep.sh"),
                               "--sweepDir", self.sweep, "--only", "c1",
                               "--matlabCompiled", os.path.join(self.tmp, "bin"),
                               "--matlabRuntime", os.path.join(self.tmp, "runtime")],
                              capture_output=True, text=True, env=e)

    def fitted(self):
        return os.path.exists(os.path.join(self.root, "subjA", "session_ase", "fits",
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
            return subprocess.run([BASH, os.path.join(self.tmp, "repo", "BashFiles", "aseSweep.sh"),
                                   "--status", self.sweep], capture_output=True, text=True, env=e).stdout
        self.assertRegex(status("gone"), r"c1\s+stopped")
        self.assertRegex(status("RUNNING"), r"c1\s+running")


if __name__ == "__main__":
    unittest.main(verbosity=2)
