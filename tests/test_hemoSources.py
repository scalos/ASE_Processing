#!/usr/bin/env python3
"""Tests for regional sources (lib/hemoSources.py): definitions, finding each subject's files, links, the
up-to-date check and the records. MATLAB (regionTable) is replaced by writing the table here.
Run: python3 -m unittest tests.test_hemoSources"""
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
import hemoConfig  # noqa: E402
import hemoProvenance  # noqa: E402
import hemoSources as S  # noqa: E402


def touch(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


class TestSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asesources_test_")
        self.root = os.path.join(self.tmp, "bids", "derivatives", "hemostat")      # allSubjDir
        ext = os.path.join(self.tmp, "ext")                  # data outside allSubjDir
        for subj, run in (("s1", "012"), ("s2", "014")):
            touch(os.path.join(ext, "%s_rest_%s_RERt.nii.gz" % (subj, run)), subj.encode())
            touch(os.path.join(self.root, "sub-" + subj, "ses-1", "labels", "aparc.nii.gz"), b"L" + subj.encode())
            os.makedirs(os.path.join(self.tmp, "bids", "sub-" + subj, "ses-1"))     # the BIDS sessions
        touch(os.path.join(ext, "s1_rest_012_HR.nii.gz"))     # s2 has no HR
        touch(os.path.join(self.root, "lut.txt"), b"10\tLeft-Thalamus\n")
        self.study = os.path.join(self.tmp, "study.json")
        with open(self.study, "w") as f:
            json.dump({"paths": {"allSubjDir": self.root, "bidsRoot": "../..", "segLUTs": "lut.txt"},
                       "regional": {"sources": {"ncrc": {
                           "doc": "test", "labels": ["sub-{subject}/ses-{session}/labels/aparc.nii.gz"],
                           "measures": {"RERt": "../../../ext/{subject}_rest_*_RERt.nii.gz",
                                        "HR": ["../../../ext/{subject}_rest_*_ekg.nii.gz", "../../../ext/{subject}_rest_*_HR.nii.gz"]}}}}}, f)
        self.cfg = hemoConfig.load(self.study)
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
        return hemoConfig.load(self.study, ["regional.sources.ncrc=" + json.dumps(d)])

    def run_matlab_stand_in(self):
        with open(self.jobs) as f:
            J = json.load(f)
        time.sleep(0.01)
        for j in J["jobs"]:
            touch(j["table"], ("Row,nVox,%s\n" % ",".join(j["measureNames"])).encode())
        return J

    def test_definition_checks(self):
        d = S.source_def(self.cfg, "ncrc")
        self.assertEqual(d["measures"]["RERt"], ["../../../ext/{subject}_rest_*_RERt.nii.gz"])
        self.assertEqual(d["luts"], [os.path.join(self.root, "lut.txt")])        # paths.segLUTs by default
        with self.assertRaises(S.SourceError):
            S.source_def(self.cfg, "nope")
        bad = hemoConfig.load(self.study, ['regional.sources.x_y={"measures": {"a": "p"}, "labels": "l"}'])
        with self.assertRaises(S.SourceError):
            S.source_def(bad, "x_y")                                              # "_" not allowed in a source name
        bad = hemoConfig.load(self.study, ['regional.sources.z={"measures": {"a": "p"}}'])
        with self.assertRaises(S.SourceError):
            S.source_def(bad, "z")                                                # labels required
        for name in ("ase", "Anat", "perf", "provenance"):                     # a session's folder name
            bad = hemoConfig.load(self.study, ['regional.sources.%s={"measures": {"a": "p"}, "labels": "l"}' % name])
            with self.assertRaisesRegex(S.SourceError, "folder of that name"):
                S.source_def(bad, name)
        mine = hemoConfig.load(self.study, ['ase.files.aseSubjDir=asedir', 'regional.sources.asedir={"measures": {"a": "p"}, "labels": "l"}'])
        with self.assertRaisesRegex(S.SourceError, "folder of that name"):
            S.source_def(mine, "asedir")                                          # the study's ASE folder

    def test_find(self):
        f, w = S.find("../../../ext/{subject}_rest_*_RERt.nii.gz", "sub-s2_ses-1", self.root)
        self.assertEqual(f, os.path.join(self.tmp, "ext", "s2_rest_014_RERt.nii.gz"))
        touch(os.path.join(self.tmp, "ext", "s2_rest_099_RERt.nii.gz"))
        f, w = S.find("../../../ext/{subject}_rest_*_RERt.nii.gz", "sub-s2_ses-1", self.root)
        self.assertIsNone(f)
        self.assertIn("2 files match", w)
        f, _ = S.find_any(["../../../ext/{subject}_x.nii.gz", "../../../ext/{subject}_rest_*_HR.nii.gz"], "sub-s1_ses-1", self.root)
        self.assertTrue(f.endswith("s1_rest_012_HR.nii.gz"))

    def test_prepare_links_and_record(self):
        self.assertEqual(S.prepare(self.cfg, self.args()), 0)
        J = self.run_matlab_stand_in()
        self.assertEqual([j["subject"] for j in J["jobs"]], ["sub-s1_ses-1", "sub-s2_ses-1"])        # every session of the BIDS dataset
        s1, s2 = J["jobs"]
        self.assertEqual(s1["measureNames"], ["RERt", "HR"])
        self.assertEqual(s2["measureNames"], ["RERt"])                            # s2 goes ahead without HR
        sess = os.path.join(self.root, "sub-s1", "ses-1", "ncrc")
        link = os.path.join(sess, "inputs", "RERt.nii.gz")
        self.assertTrue(os.path.islink(link))
        self.assertFalse(os.path.isabs(os.readlink(link)))                        # relative: works in a copy
        self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(self.tmp, "ext", "s1_rest_012_RERt.nii.gz")))
        self.assertTrue(os.path.islink(os.path.join(sess, "inputs", "aparc.nii.gz")))
        self.assertEqual(S.record(self.cfg, SimpleNamespace(jobs=self.jobs)), 0)
        table = os.path.join(sess, "tables", "ncrc_ROI_Stats.csv")
        self.assertEqual(hemoProvenance.status(table)[0], "current")
        rec = hemoProvenance.load_record(table)
        self.assertTrue(all(os.path.isabs(i["file"]) for i in rec["inputs"]))
        with open(os.path.join(sess, "manifest.json")) as f:
            m = json.load(f)
        self.assertEqual(m["measures"]["RERt"]["from"], os.path.join(self.tmp, "ext", "s1_rest_012_RERt.nii.gz"))
        self.assertTrue(os.path.isabs(m["table"]))
        self.assertNotIn("background", m)                                         # none in the settings
        # a background added later reaches the manifests of up-to-date subjects without redoing them
        touch(os.path.join(self.tmp, "templates", "brain.nii"))
        withbg = self.with_source(background="../../../templates/brain.nii")
        S.prepare(withbg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])
        with open(os.path.join(sess, "manifest.json")) as f:
            self.assertEqual(json.load(f)["background"], os.path.join(self.tmp, "templates", "brain.nii"))
        bad = self.with_source(background="../../../templates/none.nii")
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
            self.assertEqual([j["subject"] for j in json.load(f)["jobs"]], ["sub-s1_ses-1"])
        S.prepare(self.cfg, self.args(overwrite=True, subjects="sub-s2_ses-1"))
        with open(self.jobs) as f:
            self.assertEqual([j["subject"] for j in json.load(f)["jobs"]], ["sub-s2_ses-1"])
        # a measure renamed in the settings: the tables are redone (inputs unchanged), the old link removed
        renamed = self.with_source(measures={"bER_z": "../../../ext/{subject}_rest_*_RERt.nii.gz",
                                             "HR": ["../../../ext/{subject}_rest_*_HR.nii.gz"]})
        S.prepare(self.cfg, self.args(overwrite=True))
        self.run_matlab_stand_in()
        S.record(self.cfg, SimpleNamespace(jobs=self.jobs))
        S.prepare(self.cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])                            # both current
        S.prepare(renamed, self.args())
        with open(self.jobs) as f:
            J = json.load(f)["jobs"]
        self.assertEqual(sorted(j["subject"] for j in J), ["sub-s1_ses-1", "sub-s2_ses-1"])
        self.assertEqual(J[0]["measureNames"][0], "bER_z")
        self.assertFalse(os.path.lexists(os.path.join(sess, "inputs", "RERt.nii.gz")))
        self.assertTrue(os.path.islink(os.path.join(sess, "inputs", "bER_z.nii.gz")))

    def with_norm(self, rule=None, refs=None, **kw):
        """The settings with references and a normalized measure rHR of HR (kw: other source keys)."""
        d = json.loads(json.dumps(self.cfg["regional"]["sources"]["ncrc"]))
        d["normalized"] = {"rRERt": rule or {"measure": "RERt", "by": "gm"}}
        d.update(kw)
        refs = refs if refs is not None else {"gm": ["ctx-*"]}
        return hemoConfig.load(self.study, ["regional.sources.ncrc=" + json.dumps(d),
                                           "regional.references=" + json.dumps(refs)])

    def run_matlab_norm_stand_in(self):
        """MATLAB's part with normalized measures: the table, each volume and the reference values."""
        J = self.run_matlab_stand_in()
        for j in J["jobs"]:
            info = []
            for r in j["normalized"]:
                touch(r["file"], b"norm")
                info.append({"name": r["name"], "measure": r["measure"], "center": 2.5, "spread": 1.0,
                             "nVox": 100, "nRegions": 2})
            if info:
                with open(j["normInfo"], "w") as f:
                    json.dump(info[0] if len(info) == 1 else info, f)        # MATLAB: one struct is an object
        return J

    def test_normalized_definitions(self):
        d = S.source_def(self.with_norm(missing=0), "ncrc")
        self.assertEqual(d["missing"], [0.0])
        self.assertEqual(d["normalized"]["rRERt"], {"measure": "RERt", "by": "gm", "regions": ["ctx-*"],
                                                    "op": "divide", "stat": "median"})        # the defaults
        for rule, refs in (({"measure": "nope", "by": "gm"}, None),            # not a measure
                           ({"measure": "RERt", "by": "wm"}, None),            # not a reference
                           ({"measure": "RERt", "by": "gm", "op": "ratio"}, None),
                           ({"measure": "RERt", "by": "gm", "stat": "mode"}, None),
                           ({"measure": "RERt", "by": "gm", "extra": 1}, None),
                           ({"measure": "RERt", "by": "gm"}, {"gm": []})):     # an empty reference
            with self.assertRaises(S.SourceError):
                S.source_def(self.with_norm(rule, refs), "ncrc")
        with self.assertRaises(S.SourceError):
            S.source_def(self.with_norm(missing="0"), "ncrc")
        bad = self.with_norm()
        bad["regional"]["sources"]["ncrc"]["normalized"] = {"HR": {"measure": "RERt", "by": "gm"}}
        with self.assertRaises(S.SourceError):
            S.source_def(bad, "ncrc")                                          # the name of a measure

    def test_normalized_prepare_and_record(self):
        cfg = self.with_norm(missing=[0, -1])
        S.prepare(cfg, self.args())
        J = self.run_matlab_norm_stand_in()
        s1 = J["jobs"][0]
        sess = os.path.join(self.root, "sub-s1", "ses-1", "ncrc")
        vol = os.path.join(sess, "maps", "rRERt.nii.gz")
        self.assertEqual(s1["missing"], [0.0, -1.0])
        self.assertEqual([(r["name"], r["file"], r["regions"]) for r in s1["normalized"]], [("rRERt", vol, ["ctx-*"])])
        self.assertEqual(S.record(cfg, SimpleNamespace(jobs=self.jobs)), 0)
        rec = hemoProvenance.load_record(vol)
        self.assertEqual(rec["settings"]["reference"]["center"], 2.5)
        self.assertEqual(rec["inputs"][0]["file"], os.path.join(sess, "inputs", "RERt.nii.gz"))
        self.assertEqual(hemoProvenance.status(vol)[0], "current")
        with open(os.path.join(sess, "manifest.json")) as f:
            m = json.load(f)
        self.assertEqual(m["measures"]["rRERt"]["file"], vol)
        self.assertEqual(m["measures"]["rRERt"]["normalized"]["by"], "gm")
        self.assertEqual(m["missing"], [0.0, -1.0])
        table = os.path.join(sess, "tables", "ncrc_ROI_Stats.csv")
        self.assertEqual(hemoProvenance.load_record(table)["settings"]["normalized"]["rRERt"]["stat"], "median")
        # current: skipped; a rule changed, the reference's regions changed, or a volume gone: done again
        S.prepare(cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual(json.load(f)["jobs"], [])
        for changed in (self.with_norm({"measure": "RERt", "by": "gm", "stat": "mean"}, missing=[0, -1]),
                        self.with_norm(refs={"gm": ["ctx-lh-*"]}, missing=[0, -1]),
                        self.with_norm(missing=0)):
            S.prepare(changed, self.args())
            with open(self.jobs) as f:
                self.assertEqual(len(json.load(f)["jobs"]), 2)
        os.remove(vol)
        S.prepare(cfg, self.args())
        with open(self.jobs) as f:
            self.assertEqual([j["subject"] for j in json.load(f)["jobs"]], ["sub-s1_ses-1"])
        # the normalized measure dropped from the settings: its volume and record go
        S.prepare(cfg, self.args())
        self.run_matlab_norm_stand_in()
        S.record(cfg, SimpleNamespace(jobs=self.jobs))
        self.assertTrue(os.path.isfile(vol))
        S.prepare(self.cfg, self.args())
        self.assertFalse(os.path.exists(vol))
        self.assertFalse(os.path.exists(hemoProvenance.record_path(vol)))

    def test_normalized_record_needs_matlab_output(self):
        cfg = self.with_norm()
        S.prepare(cfg, self.args())
        self.run_matlab_stand_in()                                   # tables, but no volume or reference values
        self.assertEqual(S.record(cfg, SimpleNamespace(jobs=self.jobs)), 1)

    def test_missing_labels_and_dry_run(self):
        os.remove(os.path.join(self.root, "sub-s2", "ses-1", "labels", "aparc.nii.gz"))
        S.prepare(self.cfg, self.args(dryRun=True))
        with open(self.jobs) as f:
            J = json.load(f)
        self.assertEqual([j["subject"] for j in J["jobs"]], ["sub-s1_ses-1"])              # s2 lacks its labels
        self.assertFalse(os.path.exists(os.path.join(self.root, "sub-s1", "ses-1", "ncrc")))   # dry run: nothing made

    def test_record_reports_unwritten_tables(self):
        S.prepare(self.cfg, self.args())
        self.assertEqual(S.record(self.cfg, SimpleNamespace(jobs=self.jobs)), 1)  # MATLAB wrote nothing

    def test_afni_background_is_converted(self):
        calls = []
        def fake_convert(src, dest):                       # 3dAFNItoNIFTI's part: the NIfTI copy
            calls.append((src, dest))
            touch(dest, b"nifti")
        touch(os.path.join(self.root, "sub-s1", "ses-1", "anat", "brain_al+orig.HEAD"))
        touch(os.path.join(self.root, "sub-s1", "ses-1", "anat", "brain_al+orig.BRIK"))
        cfg = self.with_source(background="sub-{subject}/ses-{session}/anat/brain_al+orig.HEAD")
        real, S.convert = S.convert, fake_convert
        try:
            S.prepare(cfg, self.args(subjects="sub-s1_ses-1"))
            self.run_matlab_stand_in()
            S.record(cfg, SimpleNamespace(jobs=self.jobs))
            sess = os.path.join(self.root, "sub-s1", "ses-1", "ncrc")
            want = os.path.join(sess, "inputs", "brain_al.nii.gz")
            with open(os.path.join(sess, "manifest.json")) as f:
                self.assertEqual(json.load(f)["background"], want)
            self.assertEqual(calls[-1][1], want)
            # an up-to-date subject gets it too, without its table being redone
            os.remove(os.path.join(sess, "manifest.json"))
            touch(os.path.join(sess, "manifest.json"), json.dumps({"kind": "regional source"}).encode())
            S.prepare(cfg, self.args(subjects="sub-s1_ses-1"))
            with open(self.jobs) as f:
                self.assertEqual(json.load(f)["jobs"], [])
            with open(os.path.join(sess, "manifest.json")) as f:
                self.assertEqual(json.load(f)["background"], want)
        finally:
            S.convert = real

    def test_afni_names(self):
        self.assertTrue(S.is_afni("/x/anat_fs_aparc_aseg_al_al+tlrc.HEAD"))
        self.assertFalse(S.is_afni("/x/a.nii.gz"))
        self.assertEqual(S.nifti_name("/x/anat_fs_aparc_aseg_al_al+tlrc.HEAD"), "anat_fs_aparc_aseg_al_al.nii.gz")
        self.assertEqual(S.nifti_name("/x/aparc.nii"), "aparc.nii")


if __name__ == "__main__":
    unittest.main()
