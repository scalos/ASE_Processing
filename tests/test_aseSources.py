#!/usr/bin/env python3
"""Tests for regional sources (lib/aseSources.py): definitions, finding each subject's files, links, the
up-to-date check and the records. MATLAB (regionTable) is replaced by writing the table here.
Run: python3 -m unittest tests.test_aseSources"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import aseConfig  # noqa: E402
import aseProvenance  # noqa: E402
import aseSources as S  # noqa: E402


def touch(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


class TestSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asesources_test_")
        self.root = os.path.join(self.tmp, "ase")
        ext = os.path.join(self.tmp, "ext")                  # data outside allSubjDir
        for subj, run in (("s1", "012"), ("s2", "014")):
            touch(os.path.join(ext, "%s_rest_%s_RERt.nii.gz" % (subj, run)), subj.encode())
            touch(os.path.join(self.root, subj, "labels", "aparc.nii.gz"), b"L" + subj.encode())
        touch(os.path.join(ext, "s1_rest_012_HR.nii.gz"))     # s2 has no HR
        touch(os.path.join(self.root, "lut.txt"), b"10\tLeft-Thalamus\n")
        with open(os.path.join(self.root, "datalist_ase"), "w") as f:
            f.write("#subjinit\ns1\ns2\n#s3\n")
        self.study = os.path.join(self.tmp, "study.json")
        with open(self.study, "w") as f:
            json.dump({"paths": {"allSubjDir": self.root, "segLUTs": "lut.txt"},
                       "regional": {"sources": {"ncrc": {
                           "doc": "test", "labels": ["{subj}/labels/aparc.nii.gz"],
                           "measures": {"RERt": "../ext/{subj}_rest_*_RERt.nii.gz",
                                        "HR": ["../ext/{subj}_rest_*_ekg.nii.gz", "../ext/{subj}_rest_*_HR.nii.gz"]}}}}}, f)
        self.cfg = aseConfig.load(self.study)
        self.jobs = os.path.join(self.tmp, "jobs.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def args(self, **kw):
        a = dict(source="ncrc", subjects="", overwrite=False, dryRun=False, jobs=self.jobs)
        a.update(kw)
        return SimpleNamespace(**a)

    def with_source(self, **kw):
        """The settings with the source's definition changed (kw: its keys)."""
        d = json.loads(json.dumps(self.cfg["regional"]["sources"]["ncrc"]))
        d.update(kw)
        return aseConfig.load(self.study, ["regional.sources.ncrc=" + json.dumps(d)])

    def run_matlab_stand_in(self):
        with open(self.jobs) as f:
            J = json.load(f)
        time.sleep(0.01)
        for j in J["jobs"]:
            touch(j["table"], ("Row,nVox,%s\n" % ",".join(j["measureNames"])).encode())
        return J

    def test_definition_checks(self):
        d = S.source_def(self.cfg, "ncrc")
        self.assertEqual(d["measures"]["RERt"], ["../ext/{subj}_rest_*_RERt.nii.gz"])
        self.assertEqual(d["luts"], [os.path.join(self.root, "lut.txt")])        # paths.segLUTs by default
        with self.assertRaises(S.SourceError):
            S.source_def(self.cfg, "nope")
        bad = aseConfig.load(self.study, ['regional.sources.x_y={"measures": {"a": "p"}, "labels": "l"}'])
        with self.assertRaises(S.SourceError):
            S.source_def(bad, "x_y")                                              # "_" not allowed in a source name
        bad = aseConfig.load(self.study, ['regional.sources.z={"measures": {"a": "p"}}'])
        with self.assertRaises(S.SourceError):
            S.source_def(bad, "z")                                                # labels required

    def test_find(self):
        f, w = S.find("../ext/{subj}_rest_*_RERt.nii.gz", "s2", self.root)
        self.assertEqual(f, os.path.join(self.tmp, "ext", "s2_rest_014_RERt.nii.gz"))
        touch(os.path.join(self.tmp, "ext", "s2_rest_099_RERt.nii.gz"))
        f, w = S.find("../ext/{subj}_rest_*_RERt.nii.gz", "s2", self.root)
        self.assertIsNone(f)
        self.assertIn("2 files match", w)
        f, _ = S.find_any(["../ext/{subj}_x.nii.gz", "../ext/{subj}_rest_*_HR.nii.gz"], "s1", self.root)
        self.assertTrue(f.endswith("s1_rest_012_HR.nii.gz"))

    def test_prepare_links_and_record(self):
        self.assertEqual(S.prepare(self.cfg, self.args()), 0)
        J = self.run_matlab_stand_in()
        self.assertEqual([j["subject"] for j in J["jobs"]], ["s1", "s2"])        # the data list, without #s3
        s1, s2 = J["jobs"]
        self.assertEqual(s1["measureNames"], ["RERt", "HR"])
        self.assertEqual(s2["measureNames"], ["RERt"])                            # s2 goes ahead without HR
        sess = os.path.join(self.root, "s1", "session_ncrc")
        link = os.path.join(sess, "inputs", "RERt.nii.gz")
        self.assertTrue(os.path.islink(link))
        self.assertFalse(os.path.isabs(os.readlink(link)))                        # relative: works in a copy
        self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(self.tmp, "ext", "s1_rest_012_RERt.nii.gz")))
        self.assertTrue(os.path.islink(os.path.join(sess, "inputs", "aparc.nii.gz")))
        self.assertEqual(S.record(self.cfg, SimpleNamespace(jobs=self.jobs)), 0)
        table = os.path.join(sess, "tables", "ncrc_ROI_Stats.csv")
        self.assertEqual(aseProvenance.status(table)[0], "current")
        rec = aseProvenance.load_record(table)
        self.assertTrue(all(os.path.isabs(i["file"]) for i in rec["inputs"]))
        with open(os.path.join(sess, "manifest.json")) as f:
            m = json.load(f)
        self.assertEqual(m["measures"]["RERt"]["from"], os.path.join(self.tmp, "ext", "s1_rest_012_RERt.nii.gz"))
        self.assertTrue(os.path.isabs(m["table"]))
        self.assertNotIn("background", m)                                         # none in the settings
        # a background added later reaches the manifests of up-to-date subjects without redoing them
        touch(os.path.join(self.tmp, "templates", "brain.nii"))
        withbg = self.with_source(background="../templates/brain.nii")
        S.prepare(withbg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])
        with open(os.path.join(sess, "manifest.json")) as f:
            self.assertEqual(json.load(f)["background"], os.path.join(self.tmp, "templates", "brain.nii"))
        bad = self.with_source(background="../templates/none.nii")
        S.prepare(bad, self.args(overwrite=True))
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])                            # a missing background: skipped
        # up to date: skipped; an input changed: done again; --overwrite: done again
        S.prepare(self.cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])
        touch(os.path.join(self.tmp, "ext", "s1_rest_012_RERt.nii.gz"), b"changed")
        S.prepare(self.cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual([j["subject"] for j in json.load(f)["jobs"]], ["s1"])
        S.prepare(self.cfg, self.args(overwrite=True, subjects="s2"))
        with open(self.jobs) as f:
            self.assertEqual([j["subject"] for j in json.load(f)["jobs"]], ["s2"])
        # a measure renamed in the settings: the tables are redone (inputs unchanged), the old link removed
        renamed = self.with_source(measures={"bER_z": "../ext/{subj}_rest_*_RERt.nii.gz",
                                             "HR": ["../ext/{subj}_rest_*_HR.nii.gz"]})
        S.prepare(self.cfg, self.args(overwrite=True))
        self.run_matlab_stand_in()
        S.record(self.cfg, SimpleNamespace(jobs=self.jobs))
        S.prepare(self.cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])                            # both current
        S.prepare(renamed, self.args())
        with open(self.jobs) as f:
            J = json.load(f)["jobs"]
        self.assertEqual(sorted(j["subject"] for j in J), ["s1", "s2"])
        self.assertEqual(J[0]["measureNames"][0], "bER_z")
        self.assertFalse(os.path.lexists(os.path.join(sess, "inputs", "RERt.nii.gz")))
        self.assertTrue(os.path.islink(os.path.join(sess, "inputs", "bER_z.nii.gz")))

    def test_missing_labels_and_dry_run(self):
        os.remove(os.path.join(self.root, "s2", "labels", "aparc.nii.gz"))
        S.prepare(self.cfg, self.args(dryRun=True))
        with open(self.jobs) as f:
            J = json.load(f)
        self.assertEqual([j["subject"] for j in J["jobs"]], ["s1"])              # s2 lacks its labels
        self.assertFalse(os.path.exists(os.path.join(self.root, "s1", "session_ncrc")))   # dry run: nothing made

    def test_record_reports_unwritten_tables(self):
        S.prepare(self.cfg, self.args())
        self.assertEqual(S.record(self.cfg, SimpleNamespace(jobs=self.jobs)), 1)  # MATLAB wrote nothing

    def test_afni_names(self):
        self.assertTrue(S.is_afni("/x/anat_fs_aparc_aseg_al_al+tlrc.HEAD"))
        self.assertFalse(S.is_afni("/x/a.nii.gz"))
        self.assertEqual(S.nifti_name("/x/anat_fs_aparc_aseg_al_al+tlrc.HEAD"), "anat_fs_aparc_aseg_al_al.nii.gz")
        self.assertEqual(S.nifti_name("/x/aparc.nii"), "aparc.nii")


if __name__ == "__main__":
    unittest.main()
