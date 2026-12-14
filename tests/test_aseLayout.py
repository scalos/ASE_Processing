#!/usr/bin/env python3
"""Tests for lib/aseLayout.py migrate (old flat session -> the session subfolders), on a made-up session.
Run: python3 tests/test_aseLayout.py
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TOOL = os.path.join(REPO, "lib", "aseLayout.py")
PROV = os.path.join(REPO, "lib", "aseProvenance.py")
sys.path.insert(0, os.path.join(REPO, "tests"))
from test_aseSidecars import write_nifti  # noqa: E402


class TestMigrate(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aselayout_test_"))
        self.s = os.path.join(self.tmp, "ase", "subj1", "session_ase")
        os.makedirs(self.s)
        hdr = {"echos": [{"echo": 1, "series": "022", "EchoTime_ms": 60, "nFrames": 5, "MaxDTE_ms": 10,
                          "StepDTE_ms": 5, "dTE_ms": [0, 5, 10, 0, 0], "ZMoment": [0, 0, 0, 0, 0.1],
                          "file": "ase_e1_proc.nii.gz"}]}
        self.put("ase_hdr.json", json.dumps(hdr))
        write_nifti(os.path.join(self.s, "ase_022.nii"), (2, 2, 2, 5))
        write_nifti(os.path.join(self.s, "ase_e1_proc.nii.gz"), (2, 2, 2, 5))
        write_nifti(os.path.join(self.s, "ase_base.nii.gz"), (2, 2, 2))
        write_nifti(os.path.join(self.s, "anat_fs_bstem.nii.gz"), (4, 4, 4))
        write_nifti(os.path.join(self.s, "anat_fs_bstem_ase.nii.gz"), (4, 4, 4))
        write_nifti(os.path.join(self.s, "anat_fs_wmgmbs_ase.nii.gz"), (4, 4, 4))
        self.put("ase_base_al_inv_mat.aff12.1D", "1 0 0 0 0 1 0 0 0 0 1 0\n")
        self.put("ase_base_settings.txt", "frame=0 raw=ase_022.nii\n")
        self.put("ase_frame_use.1D", "1\n1\n0\n1\n1\n")
        raw_md5 = self.md5("ase_022.nii")
        self.put("ase_motion_decision.json", json.dumps({"decision": "none", "brainMask": "ase_brain_mask.nii.gz",
                                                         "sigA": "anchors=0;raw=%s;base=x" % raw_md5}))
        self.put("ase_brain_mask.nii.gz", "m")
        self.put("mystery.txt", "left alone")
        os.makedirs(os.path.join(self.s, "anat"))
        self.put("anat/anat_fs_T1.nii.gz", "already there")       # new name exists: the old one stays
        self.put("anat_fs_T1.nii.gz", "old")
        # records: a stage 8 output with relative inputs, the raw series with an output md5
        self.prov("write", "anat_fs_bstem_ase.nii.gz", "--madeBy", "stage 8", "--input", "anat_fs_bstem.nii.gz",
                  "--input", "ase_base_al_inv_mat.aff12.1D")
        self.prov("write", "ase_022.nii", "--madeBy", "stage 1")
        self.prov("write", "ase_e1_proc.nii.gz", "--madeBy", "stage 7", "--input", "ase_022.nii")
        # a fit run naming session files by absolute path (manifest and record)
        self.run_dir = os.path.join(self.s, "fits", "20261201_000000")
        os.makedirs(self.run_dir)
        man = {"inputs": {"aseFiles": [os.path.join(self.s, "ase_e1_proc.nii.gz")],
                          "segFiles": [os.path.join(self.s, "anat_fs_bstem_ase.nii.gz")]}, "note": "keep me"}
        self.put("fits/20261201_000000/ase_fit_results_manifest.json", json.dumps(man))
        write_nifti(os.path.join(self.run_dir, "ase_fit_results_OEF.nii.gz"), (2, 2, 2))
        os.chdir(self.s)
        subprocess.run([sys.executable, PROV, "write", os.path.join(self.run_dir, "ase_fit_results_OEF.nii.gz"),
                        "--madeBy", "ASE_fitting", "--input", os.path.join(self.s, "ase_e1_proc.nii.gz"),
                        "--input", os.path.join(self.s, "ase_022.nii")], check=True, capture_output=True)
        self.study = os.path.join(self.tmp, "study.json")
        with open(self.study, "w") as f:
            json.dump({"paths": {"allSubjDir": os.path.join(self.tmp, "ase")}}, f)

    def tearDown(self):
        os.chdir(HERE)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, text):
        p = os.path.join(self.s, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.s, rel)) as f:
            return f.read()

    def md5(self, rel):
        import hashlib
        with open(os.path.join(self.s, rel), "rb") as f:
            return hashlib.md5(f.read()).hexdigest()

    def prov(self, *args):
        subprocess.run([sys.executable, PROV] + list(args), cwd=self.s, check=True, capture_output=True)

    def rec(self, rel):
        d, b = os.path.split(os.path.join(self.s, rel))
        stem = b[:-7] if b.endswith(".nii.gz") else os.path.splitext(b)[0]
        with open(os.path.join(d, "provenance", stem + ".json")) as f:
            return json.load(f)

    def migrate(self, *args):
        r = subprocess.run([sys.executable, TOOL, "migrate", os.path.join(self.tmp, "ase"), "--config", self.study]
                           + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_dry_run_changes_nothing(self):
        before = sorted(os.listdir(self.s))
        out = self.migrate()
        self.assertIn("ase_022.nii -> raw/ase_022.nii.gz (gzip)", out)
        self.assertIn("ase_base.nii.gz -> preproc/ase_base.nii.gz", out)        # not taken by ase_%SERIES%
        self.assertIn("anat_fs_wmgmbs_ase.nii.gz -> anat_ase/anat_fs_wmgmbs_ase.nii.gz", out)
        self.assertIn("left: anat_fs_T1.nii.gz (anat/anat_fs_T1.nii.gz exists)", out)
        self.assertIn("dry run", out)
        self.assertEqual(sorted(os.listdir(self.s)), before)

    def test_apply(self):
        old_raw = self.md5("ase_022.nii")
        self.migrate("--apply")
        s = self.s
        # moved, gzipped (same bytes inside), conflicts left, unknown files left
        with gzip.open(os.path.join(s, "raw", "ase_022.nii.gz"), "rb") as f:
            import hashlib
            self.assertEqual(hashlib.md5(f.read()).hexdigest(), old_raw)
        self.assertFalse(os.path.exists(os.path.join(s, "ase_022.nii")))
        for rel in ("preproc/ase_e1_proc.nii.gz", "preproc/ase_base.nii.gz", "anat/anat_fs_bstem.nii.gz",
                    "anat_ase/anat_fs_bstem_ase.nii.gz", "preproc/ase_base_al_inv_mat.aff12.1D",
                    "preproc/ase_base_settings.txt", "preproc/ase_frame_use.1D", "preproc/ase_motion_decision.json"):
            self.assertTrue(os.path.isfile(os.path.join(s, rel)), rel)
        self.assertEqual(self.read("anat_fs_T1.nii.gz"), "old")
        self.assertEqual(self.read("anat/anat_fs_T1.nii.gz"), "already there")
        self.assertEqual(self.read("mystery.txt"), "left alone")
        # stamps, decision and header follow (names and the raw MD5)
        self.assertEqual(self.read("preproc/ase_base_settings.txt"), "frame=0 raw=raw/ase_022.nii.gz\n")
        dec = json.loads(self.read("preproc/ase_motion_decision.json"))
        self.assertEqual(dec["brainMask"], "preproc/ase_brain_mask.nii.gz")
        self.assertIn("raw=%s;" % self.md5("raw/ase_022.nii.gz"), dec["sigA"])
        self.assertEqual(json.loads(self.read("ase_hdr.json"))["echos"][0]["file"], "preproc/ase_e1_proc.nii.gz")
        # records moved, every path absolute, MD5s of the gzipped file updated
        r = self.rec("anat_ase/anat_fs_bstem_ase.nii.gz")
        self.assertEqual([i["file"] for i in r["inputs"]],
                         [os.path.join(s, "anat", "anat_fs_bstem.nii.gz"), os.path.join(s, "preproc", "ase_base_al_inv_mat.aff12.1D")])
        self.assertEqual(self.rec("raw/ase_022.nii.gz")["file"], os.path.join(s, "raw", "ase_022.nii.gz"))
        self.assertEqual(self.rec("preproc/ase_e1_proc.nii.gz")["inputs"][0]["file"], os.path.join(s, "raw", "ase_022.nii.gz"))
        self.assertEqual(os.listdir(os.path.join(s, "provenance")), ["anat_fs_T1.json"])   # only the file left
        chk = subprocess.run([sys.executable, PROV, "check", os.path.join(s, "anat_ase", "anat_fs_bstem_ase.nii.gz"),
                              os.path.join(s, "preproc", "ase_e1_proc.nii.gz"),
                              os.path.join(self.run_dir, "ase_fit_results_OEF.nii.gz")], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
        # the fit run follows (absolute paths stay absolute), flat inside
        man = json.loads(self.read("fits/20261201_000000/ase_fit_results_manifest.json"))
        self.assertEqual(man["inputs"]["aseFiles"], [os.path.join(s, "preproc", "ase_e1_proc.nii.gz")])
        self.assertEqual(man["inputs"]["segFiles"], [os.path.join(s, "anat_ase", "anat_fs_bstem_ase.nii.gz")])
        self.assertEqual(man["note"], "keep me")
        # the session manifest records the migration and the layout
        sm = json.loads(self.read("manifest.json"))
        mig = sm["layout"]["migrations"][0]
        self.assertEqual(mig["moved"]["ase_022.nii"], "raw/ase_022.nii.gz")
        self.assertEqual(mig["gzipped"], ["ase_022.nii"])
        self.assertEqual(mig["leftInPlace"], {"anat_fs_T1.nii.gz": "anat/anat_fs_T1.nii.gz"})
        self.assertIn("anat_ase", sm["layout"]["folders"])
        # a second run has nothing to do, and keeps the record of the first
        out = self.migrate("--apply")                    # only the conflict is listed again
        self.assertIn("0 to move, 1 left", out)
        self.assertIn("0 file(s) moved", out)
        self.assertEqual(len(json.loads(self.read("manifest.json"))["layout"]["migrations"]), 1)

    def test_drop_qc_volumes(self):
        for v in ("anchors_mc", "anchors_std_mc"):
            write_nifti(os.path.join(self.s, "motion_qc", v + ".nii.gz"), (2, 2, 2))
        self.migrate("--apply", "--dropQCVolumes")
        self.assertFalse(os.path.exists(os.path.join(self.s, "motion_qc", "anchors_mc.nii.gz")))
        self.assertTrue(os.path.exists(os.path.join(self.s, "motion_qc", "anchors_std_mc.nii.gz")))

    def test_refuses_mirror(self):
        os.makedirs(os.path.join(self.tmp, ".asesync"))
        r = subprocess.run([sys.executable, TOOL, "migrate", os.path.join(self.tmp, "ase"), "--config", self.study,
                            "--apply"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("mirror", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.s, "ase_022.nii")))


if __name__ == "__main__":
    unittest.main()
