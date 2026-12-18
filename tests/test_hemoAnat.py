#!/usr/bin/env python3
"""Tests for lib/hemoAnat.py (the anatomy stage) on a small synthetic recon.
Needs nibabel, numpy and AFNI (3dcalc, 3dUnifize): skipped without them. Run with a python that has
nibabel, e.g. ~/fsl/bin/python -m unittest tests.test_hemoAnat
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import hemoConfig  # noqa: E402
import hemoProvenance as prov  # noqa: E402
try:
    import nibabel as nib
    import numpy as np
except ImportError:
    nib = None
import hemoAnat as A  # noqa: E402

HAVE = nib is not None and shutil.which("3dcalc") and shutil.which("3dUnifize")


@unittest.skipUnless(HAVE, "needs nibabel, numpy and AFNI")
class TestAnat(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="hemoanat_test_"))
        self.bids = os.path.join(self.d, "hemoProc")
        anat = os.path.join(self.bids, "sub-s1", "ses-1", "anat")
        mri = os.path.join(self.d, "recons", "s1_1", "mri")
        os.makedirs(anat)
        os.makedirs(os.path.join(mri, "orig"))
        with open(os.path.join(self.bids, "dataset_description.json"), "w") as f:
            json.dump({"Name": "raw", "BIDSVersion": "1.10.0"}, f)
        rng = np.random.default_rng(0)
        aff = np.diag([1.0, 1.0, 1.0, 1.0])
        self.t1 = rng.integers(1, 200, (12, 12, 12)).astype("uint8")
        aseg = np.zeros((12, 12, 12), "int32")
        aseg[2:10, 2:10, 2:10] = 2
        aseg[5:7, 5:7, 5:7] = 4                                   # a "ventricle" (excluded label)
        for name, data in (("T1.mgz", self.t1), ("aseg.mgz", aseg), ("aparc+aseg.mgz", aseg),
                           ("orig/001.mgz", self.t1)):
            nib.save(nib.MGHImage(data, aff), os.path.join(mri, name))
        nib.save(nib.Nifti1Image(self.t1, aff), os.path.join(anat, "sub-s1_ses-1_T1w.nii.gz"))
        nib.save(nib.Nifti1Image(self.t1[::-1].copy(), aff), os.path.join(anat, "sub-s1_ses-1_acq-x_T1w.nii.gz"))
        cfg = os.path.join(self.d, "study.json")
        with open(cfg, "w") as f:
            json.dump({"paths": {"allSubjDir": os.path.join(self.bids, "derivatives", "hemostat"), "bidsRoot": "../.."},
                       "anatomy": {"fsRecon": "../../../recons/{subject}_{session}",
                                   "derivedVolumes": {"T1.mgz": "desc-fs_T1w", "aseg.mgz": "desc-aseg_dseg",
                                                      "aparc+aseg.mgz": "desc-aparcaseg_dseg",
                                                      "wmparc.mgz": "desc-wmparc_dseg", "brainmask.mgz": "",
                                                      "brainstemSsLabels.v13.FSvoxelSpace.mgz": ""},
                                   "xventExcludeLabels": "4"}}, f)
        self.S = A.Settings(hemoConfig.load(config=cfg))
        self.log = []

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_stage(self, **kw):
        A.write_dataset_descriptions(self.S)
        return A.run_session(self.S, "s1", "1", log=self.log.append, **kw)

    def test_outputs_records_and_trace(self):
        rec = self.run_stage()
        link = os.path.join(self.bids, "derivatives", "freesurfer", "sub-s1_ses-1")
        self.assertEqual(os.readlink(link), "../../../recons/s1_1")                     # relative
        out = lambda n: self.S.out("s1", "1", n)                                        # noqa: E731
        self.assertTrue(np.array_equal(np.asanyarray(nib.load(out("desc-fs_T1w")).dataobj), self.t1))
        mask = np.asanyarray(nib.load(out("desc-tissue_mask")).dataobj)
        self.assertEqual(int(mask.sum()), 8 ** 3 - 2 ** 3)                              # ventricle out
        self.assertTrue(os.path.isfile(out("desc-regtarget_T1w")))
        self.assertIn("traced: sub-s1_ses-1_T1w.nii.gz is identical voxels", rec["rawT1"]["status"])
        self.assertEqual(rec["rawT1"]["rawT1"], "bids:raw:sub-s1/ses-1/anat/sub-s1_ses-1_T1w.nii.gz")
        self.assertEqual(rec["warnings"], ["wmparc.mgz not in the recon: desc-wmparc_dseg not made"])
        r = prov.load_record(out("desc-fs_T1w"))
        self.assertEqual([i["file"] for i in r["inputs"]],
                         ["bids:freesurfer:sub-s1_ses-1/mri/T1.mgz",
                          "bids:raw:sub-s1/ses-1/anat/sub-s1_ses-1_T1w.nii.gz"])
        with open(out("desc-regtarget_T1w")[:-7] + ".json") as f:
            self.assertEqual(len(json.load(f)["Sources"]), 2)
        desc = json.load(open(os.path.join(self.S.derivRoot, "dataset_description.json")))
        self.assertEqual(desc["DatasetLinks"], {"raw": "../..", "freesurfer": "../freesurfer"})
        self.assertEqual(A.cmd_check(self.S, [("s1", "1")], log=self.log.append), 0)

    def test_current_skipped_stale_redone(self):
        self.run_stage()
        self.assertIsNone(self.run_stage())                                             # all current
        aseg = os.path.join(self.d, "recons", "s1_1", "mri", "aseg.mgz")
        nib.save(nib.MGHImage(np.ones((12, 12, 12), "int32"), np.eye(4)), aseg)
        self.assertEqual(A.cmd_check(self.S, [("s1", "1")], log=self.log.append), 1)
        self.assertIsNotNone(self.run_stage())
        self.assertEqual(A.cmd_check(self.S, [("s1", "1")], log=self.log.append), 0)

    def test_overwrite_keeps_same_images(self):
        # --overwrite remakes every output; one holding the same image is kept as it was (AFNI's history
        # stamp differs between runs), so what was made from it stays current
        self.run_stage()
        outs = [self.S.out("s1", "1", n) for n in ("desc-fs_T1w", "desc-regtarget_T1w", "desc-tissue_mask")]
        before = [prov.md5(o) for o in outs]
        import time
        time.sleep(1.1)                                       # a new AFNI history stamp
        self.log.clear()
        self.run_stage(overwrite=True)
        self.assertEqual([prov.md5(o) for o in outs], before)
        self.assertTrue(any("desc-regtarget_T1w.nii.gz unchanged (same image): kept" in l for l in self.log))
        self.assertEqual(A.cmd_check(self.S, [("s1", "1")], log=self.log.append), 0)

    def test_same_image(self):
        d = self.d
        data = np.arange(24, dtype="float32").reshape(2, 3, 4)
        def save(name, x=data, aff=np.eye(4), ext=None, descrip=b""):
            img = nib.Nifti1Image(x, aff)
            img.header["descrip"] = descrip
            if ext:
                img.header.extensions.append(nib.nifti1.Nifti1Extension(4, ext))
            p = os.path.join(d, name)
            nib.save(img, p)
            return p
        a = save("a.nii.gz")
        self.assertTrue(A.same_image(a, save("b.nii.gz", ext=b"<HISTORY 2026-12-18>", descrip=b"x")))
        y = data.copy(); y[0, 0, 0] += 1e-6
        self.assertFalse(A.same_image(a, save("c.nii.gz", x=y)))                       # one voxel
        self.assertFalse(A.same_image(a, save("d.nii.gz", x=data.astype("float64"))))  # data type
        aff = np.eye(4); aff[0, 3] = 0.5
        self.assertFalse(A.same_image(a, save("e.nii.gz", aff=aff)))                   # grid
        n = data.copy(); n[1, 1, 1] = np.nan
        self.assertTrue(A.same_image(save("f.nii.gz", x=n), save("g.nii.gz", x=n)))    # NaN equals NaN

    def test_untraced(self):
        for f in os.listdir(os.path.join(self.bids, "sub-s1", "ses-1", "anat")):
            os.remove(os.path.join(self.bids, "sub-s1", "ses-1", "anat", f))
        rec = self.run_stage()
        self.assertEqual(rec["rawT1"]["status"], "not traced: no raw T1 in the dataset for this session")
        self.assertEqual(rec["warnings"][:1], ["wmparc.mgz not in the recon: desc-wmparc_dseg not made"])

    def test_unmatched_warns(self):
        os.remove(os.path.join(self.bids, "sub-s1", "ses-1", "anat", "sub-s1_ses-1_T1w.nii.gz"))
        rec = self.run_stage()
        self.assertTrue(rec["rawT1"]["status"].startswith("NOT MATCHED"))
        self.assertTrue(any(w.startswith("raw T1: NOT MATCHED") for w in rec["warnings"]))

    def test_missing_recon(self):
        shutil.rmtree(os.path.join(self.d, "recons"))
        with self.assertRaises(A.AnatError):
            self.run_stage()

    def test_sessions(self):
        self.assertEqual(A.sessions(self.S, []), [("s1", "1")])
        self.assertEqual(A.sessions(self.S, ["sub-s1_ses-1"]), [("s1", "1")])
        with self.assertRaises(A.AnatError):
            A.sessions(self.S, ["sub-s2_ses-1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
