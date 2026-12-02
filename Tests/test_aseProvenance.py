#!/usr/bin/env python3
"""Tests for BashFiles/aseProvenance.py (provenance records of derived session files).
Run: python3 Tests/test_aseProvenance.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(REPO, "BashFiles", "aseProvenance.py")


class TestProvenance(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aseprov_test_"))
        self.s = os.path.join(self.tmp, "subj", "session_ase")
        os.makedirs(self.s)
        for name, data in (("anat_fs_aparc_aseg.nii.gz", b"seg"), ("ase_base_al_inv_mat.aff12.1D", b"m1")):
            self.put(name, data)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, name, data):
        with open(os.path.join(self.s, name), "wb") as f:
            f.write(data)

    def run_tool(self, *args, rc=0):
        r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, cwd=self.s)
        if rc is not None:
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def make_aseg_ase(self, data=b"seg_ase"):
        self.put("anat_fs_aparc_aseg_ase.nii.gz", data)
        self.run_tool("write", "anat_fs_aparc_aseg_ase.nii.gz", "--madeBy", "stage 8", "--input",
                      "anat_fs_aparc_aseg.nii.gz", "--input", "ase_base_al_inv_mat.aff12.1D",
                      "--setting", "interp=NN", "--code", "abc123")

    def make_wmgmbs(self):
        self.put("anat_fs_wmgmbs_ase.nii.gz", b"wmgmbs")
        self.run_tool("write", "anat_fs_wmgmbs_ase.nii.gz", "--madeBy", "makeRegionSeg",
                      "--input", "anat_fs_aparc_aseg_ase.nii.gz")

    def test_record(self):
        self.make_aseg_ase()
        rec = json.load(open(os.path.join(self.s, "provenance", "anat_fs_aparc_aseg_ase.json")))
        self.assertEqual(rec["madeBy"], "stage 8")
        self.assertEqual(rec["code"], "abc123")
        self.assertEqual(rec["settings"], {"interp": "NN"})
        self.assertEqual([i["file"] for i in rec["inputs"]], ["anat_fs_aparc_aseg.nii.gz", "ase_base_al_inv_mat.aff12.1D"])
        r = self.run_tool("check", "anat_fs_aparc_aseg_ase.nii.gz")
        self.assertTrue(r.stdout.startswith("current"))

    def test_changed_input_is_stale(self):
        self.make_aseg_ase()
        self.put("ase_base_al_inv_mat.aff12.1D", b"m2")             # a new registration
        r = self.run_tool("check", "anat_fs_aparc_aseg_ase.nii.gz", rc=1)
        self.assertIn("stale", r.stdout)
        self.assertIn("input ase_base_al_inv_mat.aff12.1D changed", r.stdout)

    def test_edited_file_is_stale(self):
        self.make_aseg_ase()
        self.put("anat_fs_aparc_aseg_ase.nii.gz", b"edited")
        r = self.run_tool("check", "anat_fs_aparc_aseg_ase.nii.gz", rc=1)
        self.assertIn("the file changed after it was made", r.stdout)

    def test_no_record_is_unknown(self):
        self.put("anat_fs_bstem_ase.nii.gz", b"x")
        r = self.run_tool("check", "anat_fs_bstem_ase.nii.gz", rc=1)
        self.assertTrue(r.stdout.startswith("unknown"))
        r = self.run_tool("check", "nope_ase.nii.gz", rc=1)
        self.assertTrue(r.stdout.startswith("missing"))

    def test_stale_down_the_chain(self):
        self.make_aseg_ase()
        self.make_wmgmbs()
        self.assertEqual(self.run_tool("check", "anat_fs_wmgmbs_ase.nii.gz").returncode, 0)
        self.put("ase_base_al_inv_mat.aff12.1D", b"m2")             # aparc_aseg_ase not redone yet
        r = self.run_tool("check", "anat_fs_wmgmbs_ase.nii.gz", rc=1)
        self.assertIn("input anat_fs_aparc_aseg_ase.nii.gz is stale", r.stdout)
        self.make_aseg_ase(b"seg_ase_v2")                          # stage 8 redone: new content
        r = self.run_tool("check", "anat_fs_wmgmbs_ase.nii.gz", rc=1)
        self.assertIn("input anat_fs_aparc_aseg_ase.nii.gz changed", r.stdout)
        self.make_wmgmbs()                                         # makeRegionSeg rerun
        self.assertEqual(self.run_tool("check", "anat_fs_wmgmbs_ase.nii.gz").returncode, 0)

    def test_missing_input(self):
        self.make_aseg_ase()
        os.remove(os.path.join(self.s, "anat_fs_aparc_aseg.nii.gz"))
        r = self.run_tool("check", "anat_fs_aparc_aseg_ase.nii.gz", rc=1)
        self.assertIn("input anat_fs_aparc_aseg.nii.gz is gone", r.stdout)

    def test_quiet_and_report(self):
        self.make_aseg_ase()
        self.put("anat_fs_bstem_ase.nii.gz", b"x")
        r = self.run_tool("check", "--quiet", "anat_fs_aparc_aseg_ase.nii.gz", "anat_fs_bstem_ase.nii.gz", rc=1)
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)      # only the one that is not current
        r = self.run_tool("report", self.tmp, rc=1)
        self.assertIn("unknown  subj/session_ase/anat_fs_bstem_ase.nii.gz", r.stdout)
        self.assertIn("1 session(s): 1 current, 1 unknown", r.stdout)
        r = self.run_tool("report", self.s, "--all", rc=1)
        self.assertIn("current  anat_fs_aparc_aseg_ase.nii.gz", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
