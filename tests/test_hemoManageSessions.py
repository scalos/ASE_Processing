#!/usr/bin/env python3
"""Tests for the sweep selection of bin/hemoManageSessions.sh, on a made-up subject tree.

Covers: --sweep selects a subject's whole sweeps/<sweep>/ folder (anchor-window files and corr-w<W>
image sets included), never a folder of another sweep whose name it begins; older files in the session
folder only by exact name; --keepRuns leaves the fit runs; the dry run removes nothing.
Run: python3 tests/test_hemoManageSessions.py
"""
import os
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "bin", "hemoManageSessions.sh")
BASH = shutil.which("bash") or "/bin/bash"

SUBJ = "sub-01/ses-1/ase"          # the session's ASE folder, under allSubjDir (a BIDS derivatives dataset)


class ManageSessionsTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.root = os.path.join(self.base, "derivatives", "hemostat")
        os.makedirs(os.path.join(self.base, "sub-01", "ses-1"))              # the raw BIDS session
        for name, conds in (("s2", ["noDB", "dB"]), ("s2-old", ["noDB"])):
            plan = "condition\ttag\tnSubjects\tfitOverrides\n"
            plan += "".join(f"{c}\tsw-{name}-{c}\t1\t{{}}\n" for c in conds)
            self.write(f"sweeps/{name}/plan.tsv", plan)
            self.write(f"sweeps/{name}/metrics/metrics.csv", "x\n")
            for c in conds:
                self.write(f"{SUBJ}/fits/20261204_000000_sw-{name}-{c}/ase_fit_results_OEF.nii", "x")
        sw = f"{SUBJ}/sweeps/s2/"
        for f in ("ase_e1_proc_sw-s2-corr-w17.nii.gz", "ase_e1_mc_anchor_w17.1D", "ase_e1_mc_anchor_w17.frames",
                  "ase_e1_mc_anchor_mat_w17.aff12.1D", "ase_e1_mc_mat_w17.aff12.1D",
                  "ase_frame_use_sw-s2-dB.1D", "ase_motion_decision_sw-s2-dB.json"):
            self.write(sw + f, "x" * 100)
        os.symlink("ase_e1_proc_sw-s2-corr-w17.nii.gz", self.path(sw + "ase_e1_proc_sw-s2-noDB.nii.gz"))
        self.write(f"{SUBJ}/sweeps/s2-old/ase_e1_mc_anchor_w17.1D", "x")
        # older layout, in the session folder itself
        self.write(f"{SUBJ}/ase_frame_use_sw-s2-noDB.1D", "x")
        self.write(f"{SUBJ}/ase_frame_use_sw-s2-noDB-extra.1D", "x")   # not a tag of s2
        self.write(f"{SUBJ}/ase_e1_proc.nii.gz", "x")                  # preprocessing output

    def tearDown(self):
        shutil.rmtree(self.base)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def write(self, rel, text):
        os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        with open(self.path(rel), "w") as f:
            f.write(text)

    def run_script(self, *args, ok=True):
        r = subprocess.run([BASH, SCRIPT, "--allSubjDir", self.root, *args], capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def exists(self, rel):
        return os.path.lexists(self.path(rel))

    def test_dry_run_lists_whole_folder_and_removes_nothing(self):
        out = self.run_script("--sweep", "s2", "--keepRuns").stdout
        for f in ("sweeps/s2/ase_e1_proc_sw-s2-corr-w17.nii.gz", "sweeps/s2/ase_e1_mc_anchor_w17.1D",
                  "sweeps/s2/ase_e1_mc_mat_w17.aff12.1D", "ase_frame_use_sw-s2-noDB.1D"):
            self.assertIn(f, out)
        self.assertNotIn("sweeps/s2-old/", out)
        self.assertNotIn("noDB-extra", out)
        self.assertIn("Would remove: 0 fit run(s)", out)
        self.assertTrue(self.exists(f"{SUBJ}/sweeps/s2/ase_e1_mc_anchor_w17.1D"))

    def test_keepRuns_delete(self):
        self.run_script("--sweep", "s2", "--keepRuns", "--delete")
        sa = f"{SUBJ}/"
        self.assertFalse(self.exists(sa + "sweeps/s2"))                       # emptied and removed
        self.assertFalse(self.exists(sa + "ase_frame_use_sw-s2-noDB.1D"))
        self.assertTrue(self.exists(sa + "ase_frame_use_sw-s2-noDB-extra.1D"))
        self.assertTrue(self.exists(sa + "ase_e1_proc.nii.gz"))
        self.assertTrue(self.exists(sa + "sweeps/s2-old/ase_e1_mc_anchor_w17.1D"))
        self.assertTrue(self.exists(sa + "fits/20261204_000000_sw-s2-dB"))
        self.assertTrue(self.exists("sweeps/s2/metrics/metrics.csv"))

    def test_sweep_without_keepRuns_removes_runs(self):
        self.run_script("--sweep", "s2", "--delete")
        fits = f"{SUBJ}/fits/"
        self.assertFalse(self.exists(fits + "20261204_000000_sw-s2-dB"))
        self.assertFalse(self.exists(fits + "20261204_000000_sw-s2-noDB"))
        self.assertTrue(self.exists(fits + "20261204_000000_sw-s2-old-noDB"))
        self.assertTrue(self.exists("sweeps/s2/plan.tsv"))

    def test_glob_selects_both_sweeps(self):
        self.run_script("--sweep", "s2*", "--keepRuns", "--delete")
        self.assertFalse(self.exists(f"{SUBJ}/sweeps"))
        self.assertTrue(self.exists(f"{SUBJ}/fits/20261204_000000_sw-s2-old-noDB"))

    def test_keepRuns_needs_sweep_and_no_run_filters(self):
        self.assertNotEqual(self.run_script("--keepRuns", ok=False).returncode, 0)
        self.assertNotEqual(self.run_script("--sweep", "s2", "--keepRuns", "--tag", "x", ok=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
