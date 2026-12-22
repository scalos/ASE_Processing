#!/usr/bin/env python3
"""Tests for lib/hemoProvenance.py (provenance records of derived session files).
Run: python3 tests/test_hemoProvenance.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(REPO, "lib", "hemoProvenance.py")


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
        self.assertEqual([i["file"] for i in rec["inputs"]],             # records hold absolute paths only
                         [os.path.join(self.s, "anat_fs_aparc_aseg.nii.gz"), os.path.join(self.s, "ase_base_al_inv_mat.aff12.1D")])
        self.assertEqual(rec["file"], os.path.join(self.s, "anat_fs_aparc_aseg_ase.nii.gz"))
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


class TestMirror(unittest.TestCase):
    """Records name cluster paths; in an asesync mirror they are read under the mirror root, and inputs that
    are not downloaded (or downloaded before the cluster copy changed) are not called stale."""
    REMOTE = "/cluster/root"

    def setUp(self):
        import hashlib
        self.md5 = lambda b: hashlib.md5(b).hexdigest()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aseprov_mirror_"))
        self.root = os.path.join(self.tmp, "mirror")
        self.s = os.path.join(self.root, "ase", "subj", "session_ase")
        os.makedirs(os.path.join(self.s, "fits", "run", "provenance"))
        os.makedirs(os.path.join(self.root, ".asesync"))
        self.cfg = os.path.join(self.tmp, "config")
        with open(self.cfg, "w") as f:
            f.write("remote_root=%s   # comment\nlocal_root=%s\n" % (self.REMOTE, self.root))
        self.index, self.state = {}, {}
        self.made = "2026-12-08T10:00:00"
        self.t_made = time.mktime(time.strptime(self.made, "%Y-%m-%dT%H:%M:%S"))
        self.out = os.path.join(self.s, "fits", "run", "map.nii.gz")
        with open(self.out, "wb") as f:
            f.write(b"map")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_input(self, name, data, downloaded=True, mtime_offset=-3600, outdated=False):
        """A session file: in the cluster listing; downloaded (its data) or a 0-byte placeholder."""
        rel = "ase/subj/session_ase/" + name
        mt = "%.4f" % (self.t_made + mtime_offset)
        self.index[rel] = (str(len(data)), mt)
        with open(os.path.join(self.root, rel), "wb") as f:
            f.write(data if downloaded else b"")
        if downloaded:
            self.state[rel] = (str(len(data)), "%.4f" % (float(mt) - 100) if outdated else mt)
        return {"file": self.REMOTE + "/" + rel, "md5": self.md5(data)}

    def check(self, inputs):
        with open(os.path.join(self.s, "fits", "run", "provenance", "map.json"), "w") as f:
            json.dump({"file": "map.nii.gz", "madeBy": "test", "made": self.made, "inputs": inputs,
                       "output": {"md5": self.md5(b"map")}}, f)
        with open(os.path.join(self.root, ".asesync", "index.tsv"), "w") as f:
            f.write("# asesync index v1: type\tsize\tmtime\tpath\tlink\n")
            for k, (sz, mt) in self.index.items():
                f.write("f\t%s\t%s\t%s\t\n" % (sz, mt, k))
        with open(os.path.join(self.root, ".asesync", "state.tsv"), "w") as f:
            f.write("# asesync state v1: path\tsize\tmtime\n")
            for k, (sz, mt) in self.state.items():
                f.write("%s\t%s\t%s\n" % (k, sz, mt))
        r = subprocess.run([sys.executable, TOOL, "check", self.out], capture_output=True, text=True,
                           env=dict(os.environ, ASESYNC_CONFIG=self.cfg))
        return r.stdout

    def test_downloaded_inputs_current(self):
        out = self.check([self.add_input("a.nii.gz", b"a"), self.add_input("b.1D", b"b")])
        self.assertTrue(out.startswith("current"), out)

    def test_changed_download_stale(self):
        i = self.add_input("a.nii.gz", b"a")
        i["md5"] = self.md5(b"other")
        out = self.check([i])
        self.assertTrue(out.startswith("stale"), out)
        self.assertIn("input a.nii.gz changed", out)

    def test_placeholder_unverified(self):
        out = self.check([self.add_input("a.nii.gz", b"a"), self.add_input("b.nii.gz", b"b", downloaded=False)])
        self.assertTrue(out.startswith("unverified"), out)
        self.assertIn("input b.nii.gz: not downloaded", out)

    def test_placeholder_changed_after_probably_stale(self):
        out = self.check([self.add_input("b.nii.gz", b"b", downloaded=False, mtime_offset=3600)])
        self.assertTrue(out.startswith("probably stale"), out)
        self.assertIn("changed on the cluster", out)

    def test_outdated_download_unverified(self):
        i = self.add_input("a.nii.gz", b"a", outdated=True)
        with open(os.path.join(self.s, "a.nii.gz"), "wb") as f:
            f.write(b"old copy")                       # differs from the record, but the cluster copy is newer
        out = self.check([i])
        self.assertTrue(out.startswith("unverified"), out)
        self.assertIn("older than the cluster", out)

    def test_stale_wins(self):
        i = self.add_input("a.nii.gz", b"a")
        i["md5"] = self.md5(b"other")
        out = self.check([i, self.add_input("b.nii.gz", b"b", downloaded=False, mtime_offset=3600)])
        self.assertTrue(out.startswith("stale"), out)
        self.assertIn("changed on the cluster", out)

    def test_no_mirror_unchanged(self):
        self.check([self.add_input("b.nii.gz", b"b", downloaded=False)])       # writes the record
        shutil.rmtree(os.path.join(self.root, ".asesync"))                       # not a mirror: as on the cluster
        r = subprocess.run([sys.executable, TOOL, "check", self.out], capture_output=True, text=True,
                           env=dict(os.environ, ASESYNC_CONFIG=self.cfg))
        self.assertTrue(r.stdout.startswith("stale"), r.stdout)
        self.assertIn("input b.nii.gz is gone", r.stdout)


class TestBidsURIs(unittest.TestCase):
    """Records inside a BIDS dataset name files by BIDS URI; the dataset can move and still check."""
    def setUp(self):
        sys.path.insert(0, os.path.join(REPO, "lib"))
        import hemoProvenance
        self.P = hemoProvenance
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="aseprov_bids_"))
        self.root = os.path.join(self.tmp, "hemoProc")
        self.recon = os.path.join(self.tmp, "fsrecon", "s1")          # outside the dataset, linked into it
        der = os.path.join(self.root, "derivatives")
        os.makedirs(os.path.join(self.recon, "mri"))
        os.makedirs(os.path.join(self.root, "sub-s1", "ses-1", "anat"))
        os.makedirs(os.path.join(der, "freesurfer"))
        os.makedirs(os.path.join(der, "hemostat", "sub-s1", "ses-1", "anat"))
        for d, desc in ((self.root, {"Name": "raw"}), (os.path.join(der, "freesurfer"), {"Name": "fs"}),
                        (os.path.join(der, "hemostat"), {"Name": "h", "DatasetLinks": {"raw": "../..",
                                                                                     "freesurfer": "../freesurfer"}})):
            with open(os.path.join(d, "dataset_description.json"), "w") as f:
                json.dump(desc, f)
        os.symlink(os.path.relpath(self.recon, os.path.join(der, "freesurfer")),
                   os.path.join(der, "freesurfer", "sub-s1_ses-1"))
        self.mgz = os.path.join(der, "freesurfer", "sub-s1_ses-1", "mri", "aseg.mgz")
        self.raw = os.path.join(self.root, "sub-s1", "ses-1", "anat", "sub-s1_ses-1_T1w.nii.gz")
        self.out = os.path.join(der, "hemostat", "sub-s1", "ses-1", "anat", "sub-s1_ses-1_desc-aseg_dseg.nii.gz")
        self.outside = os.path.join(self.tmp, "elsewhere.txt")
        for f, d in ((self.mgz, b"aseg"), (self.raw, b"t1"), (self.out, b"out"), (self.outside, b"x")):
            with open(f, "wb") as fh:
                fh.write(d)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_uris_written_and_checked(self):
        rec = self.P.make_record(self.out, "test", [self.mgz, self.raw, self.outside], stage="anat")
        self.assertEqual(rec["file"], "bids::sub-s1/ses-1/anat/sub-s1_ses-1_desc-aseg_dseg.nii.gz")
        self.assertEqual([i["file"] for i in rec["inputs"]],
                         ["bids:freesurfer:sub-s1_ses-1/mri/aseg.mgz",              # the link, not its target
                          "bids:raw:sub-s1/ses-1/anat/sub-s1_ses-1_T1w.nii.gz",
                          self.outside])                                            # outside: absolute
        self.assertEqual(rec["stage"], "anat")
        self.assertEqual(self.P.status(self.out)[0], "current")
        with open(self.mgz, "wb") as fh:
            fh.write(b"changed")
        st, why = self.P.status(self.out)
        self.assertEqual(st, "stale")
        self.assertIn("input aseg.mgz changed", why[0])

    def test_dataset_moved(self):
        self.P.make_record(self.out, "test", [self.mgz, self.raw])
        moved = os.path.join(self.tmp, "moved")
        os.makedirs(moved)
        shutil.move(self.root, moved)
        shutil.move(os.path.join(self.tmp, "fsrecon"), moved)            # the relative link follows
        out = os.path.join(moved, os.path.relpath(self.out, self.tmp))
        self.assertEqual(self.P.status(out)[0], "current")


if __name__ == "__main__":
    unittest.main(verbosity=2)
