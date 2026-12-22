"""Tests of lib/hemoRecon.py with a stand-in FreeSurfer (SetUpFreeSurfer.sh, recon-all, segmentBS.sh).

The stand-ins write the files the stage checks for, record their arguments in calls.txt, and fail when
LD_LIBRARY_PATH reaches them (the environment must be clean) or when FAKE_FAIL names them.
Run: python3 -m unittest tests.test_hemoRecon"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import hemoConfig  # noqa: E402
import hemoRecon as R  # noqa: E402
import hemoStages  # noqa: E402

SETUP = 'export PATH="$FREESURFER_HOME/bin:$PATH"\n'
RECON_ALL = r'''#!/bin/bash
[[ -n ${LD_LIBRARY_PATH:-} ]] && { echo "CXXABI_1.3.8 not found"; exit 1; }
echo "recon-all $* SUBJECTS_DIR=$SUBJECTS_DIR" >> "$FREESURFER_HOME/calls.txt"
[[ ${FAKE_FAIL:-} == recon-all ]] && { echo "ERROR: recon-all exited with ERRORS"; exit 1; }
while [[ $# -gt 0 ]]; do case $1 in -sd) sd=$2; shift 2 ;; -s) s=$2; shift 2 ;; *) shift ;; esac; done
mkdir -p "$sd/$s/mri" "$sd/$s/scripts"
for f in T1 aseg aparc+aseg; do echo x > "$sd/$s/mri/$f.mgz"; done
'''
SEGMENT_BS = r'''#!/bin/bash
echo "segmentBS.sh $*" >> "$FREESURFER_HOME/calls.txt"
[[ ${FAKE_FAIL:-} == segmentBS.sh ]] && exit 1
echo x > "$2/$1/mri/brainstemSsLabels.v13.FSvoxelSpace.mgz"
'''


class ReconTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hemorecon_test_")
        self.fs = os.path.join(self.d, "fs")
        os.makedirs(os.path.join(self.fs, "bin"))
        for name, text in (("SetUpFreeSurfer.sh", SETUP), ("build-stamp.txt", "freesurfer-test-7.4.1\n"),
                           ("bin/recon-all", RECON_ALL), ("bin/segmentBS.sh", SEGMENT_BS)):
            with open(os.path.join(self.fs, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(self.fs, name), 0o755)
        self.bids = os.path.join(self.d, "bids")
        # sa01: rmsnorm and rms (rmsnorm used); sa02: rms only; sa03: no T1; sa04: has a recon
        self.t1("sa01", "1", ["acq-memprage_rec-rmsnorm_T1w", "acq-memprage_rec-rms_T1w"])
        self.t1("sa02", "1", ["acq-memprage_rec-rms_T1w"])
        self.t1("sa03", "1", [])
        self.t1("sa04", "1", ["acq-memprage_rec-rms_T1w"])
        os.makedirs(os.path.join(self.d, "fsrecon", "sa04_1", "mri"))
        os.makedirs(os.path.join(self.bids, "derivatives", "hemostat"))
        with open(os.path.join(self.d, "none.json"), "w") as f:
            f.write("{}")
        self.old = os.environ.get("LD_LIBRARY_PATH")
        os.environ["LD_LIBRARY_PATH"] = "/matlab/7.14/bin/glnxa64"
        os.environ["SLURM_CPUS_PER_TASK"] = "4"

    def tearDown(self):
        if self.old is None:
            os.environ.pop("LD_LIBRARY_PATH", None)
        else:
            os.environ["LD_LIBRARY_PATH"] = self.old
        for k in ("SLURM_CPUS_PER_TASK", "FAKE_FAIL"):
            os.environ.pop(k, None)
        shutil.rmtree(self.d, ignore_errors=True)

    def t1(self, sub, ses, names):
        anat = os.path.join(self.bids, "sub-" + sub, "ses-" + ses, "anat")
        os.makedirs(anat)
        for n in names:
            with open(os.path.join(anat, "sub-%s_ses-%s_%s.nii.gz" % (sub, ses, n)), "w") as f:
                f.write(n)
        src = os.path.join(self.bids, "sourcedata", "sub-" + sub, "ses-" + ses)
        os.makedirs(src)
        with open(os.path.join(src, "convert.json"), "w") as f:
            f.write("{}")

    def sets(self):
        return ["paths.allSubjDir=%s" % os.path.join(self.bids, "derivatives", "hemostat"), "paths.bidsRoot=../..",
                "anatomy.fsRecon=%s/fsrecon/{subject}_{session}" % self.d, "freesurfer.home=%s" % self.fs,
                'recon.t1=["acq-memprage_rec-rmsnorm_T1w", "acq-memprage_rec-rms_T1w"]']

    def cfg(self):
        return hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=self.sets())

    def calls(self):
        with open(os.path.join(self.fs, "calls.txt")) as f:
            return f.read().splitlines()

    def test_selection(self):
        S = R.Settings(self.cfg())
        self.assertEqual(S.t1_file("sa01", "1")[1], "acq-memprage_rec-rmsnorm_T1w")     # the first present
        self.assertEqual(S.t1_file("sa02", "1")[1], "acq-memprage_rec-rms_T1w")
        self.assertIn("no T1", R.why_not(S, "sub-sa03_ses-1"))
        self.assertIn("has a recon at", R.why_not(S, "sub-sa04_ses-1"))
        self.assertEqual(hemoStages.units(self.cfg(), "recon"), ["sub-sa01_ses-1", "sub-sa02_ses-1"])
        res = dict(hemoStages.check(self.cfg(), "recon", ["sub-sa01_ses-1", "sub-sa04_ses-1"]))
        self.assertEqual(res["sub-sa01_ses-1"], "")
        self.assertIn("remove it by hand to redo", res["sub-sa04_ses-1"])
        # anat needs the recon
        res = dict(hemoStages.check(self.cfg(), "anat", ["sub-sa01_ses-1", "sub-sa04_ses-1"]))
        self.assertIn("submit recon first", res["sub-sa01_ses-1"])
        self.assertEqual(res["sub-sa04_ses-1"], "")

    def test_recon(self):
        S = R.Settings(self.cfg())
        S.require()
        rec = R.recon_session(S, "sub-sa01_ses-1", log=lambda *a: None)
        final = os.path.join(self.d, "fsrecon", "sa01_1")
        self.assertTrue(os.path.isfile(os.path.join(final, "mri", "brainstemSsLabels.v13.FSvoxelSpace.mgz")))
        self.assertFalse(os.path.exists(final + R.WORK))
        c = self.calls()
        self.assertTrue(c[0].startswith("recon-all -sd %s/fsrecon -s sa01_1.inprogress -i " % self.d))
        self.assertIn("rec-rmsnorm_T1w.nii.gz -all -openmp 4 -itkthreads 4 SUBJECTS_DIR=%s/fsrecon" % self.d, c[0])
        self.assertEqual(c[1], "segmentBS.sh sa01_1.inprogress %s/fsrecon" % self.d)
        on_disk = json.load(open(os.path.join(final, "scripts", "hemo-recon.json")))
        self.assertEqual(on_disk["t1"]["name"], "acq-memprage_rec-rmsnorm_T1w")
        self.assertEqual(on_disk["threads"], 4)
        self.assertEqual(on_disk["freesurfer"]["version"], "freesurfer-test-7.4.1")
        self.assertEqual(rec["recon"], final)
        self.assertTrue(os.path.isfile(os.path.join(final, "scripts", "hemo-recon.log")))
        self.assertIn("has a recon", R.why_not(S, "sub-sa01_ses-1"))                   # never redone
        with self.assertRaises(R.ReconError):
            R.recon_session(S, "sub-sa01_ses-1", log=lambda *a: None)

    def test_failure_stays_out_of_the_way(self):
        S = R.Settings(self.cfg())
        os.environ["FAKE_FAIL"] = "segmentBS.sh"
        with self.assertRaises(R.ReconError) as e:
            R.recon_session(S, "sub-sa02_ses-1", log=lambda *a: None)
        self.assertIn("segmentBS.sh exited with 1", str(e.exception))
        final = os.path.join(self.d, "fsrecon", "sa02_1")
        self.assertFalse(os.path.exists(final))                                       # anat never sees it
        self.assertTrue(os.path.isdir(final + R.WORK))
        self.assertIn("failed or running attempt", R.why_not(S, "sub-sa02_ses-1"))
        res = dict(hemoStages.check(self.cfg(), "anat", ["sub-sa02_ses-1"]))
        self.assertIn("not finished", res["sub-sa02_ses-1"])
        self.assertEqual(hemoStages.units(self.cfg(), "recon"), ["sub-sa01_ses-1"])

    def test_cli(self):
        args = ["--config", os.path.join(self.d, "none.json")]
        for s in self.sets():
            args += ["--set", s]
        self.assertEqual(R.main(["run"] + args), 0)                                     # sa01 and sa02
        self.assertTrue(os.path.isdir(os.path.join(self.d, "fsrecon", "sa02_1", "mri")))
        self.assertEqual(R.main(["run", "--sessions", "sub-sa04_ses-1"] + args), 1)    # has a recon: refused


if __name__ == "__main__":
    unittest.main()
