"""Tests for lib/hemoAsl.py (the ASL stage, docs/asl.md), without FSL or AFNI: the plan of a run from its BIDS files,
and a whole session with stub tools (fslmerge, topup, applytopup, 3dvolreg, oxford_asl, 3dAllineate, cat_matvec)
that only write images of the right shape. The real tools were checked on bch046 (PASL) and mdh199 (pCASL).
Needs nibabel and numpy. Run: python3 tests/test_hemoAsl.py
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import nibabel as nib  # noqa: E402
import numpy as np  # noqa: E402
import hemoAsl  # noqa: E402

STUB = r'''#!%(py)s
import os, sys, shutil, json
import nibabel as nib, numpy as np
name = os.path.basename(sys.argv[0]); a = sys.argv[1:]
with open(os.environ["STUB_CALLS"], "a") as f:
    f.write(name + " " + " ".join(a) + "\n")
def nii(p): return p if p.endswith(".nii.gz") else p + ".nii.gz"
def opt(k):
    for x in a:
        if x.startswith(k + "="): return x.split("=", 1)[1]
    return a[a.index(k) + 1] if k in a else None
def save(d, ref, out):
    r = nib.load(ref); nib.save(nib.Nifti1Image(d.astype(np.float32), r.affine), out)
if name == "fslmerge":
    imgs = [nib.load(nii(x)) for x in a[2:]]
    d = np.concatenate([np.asarray(i.dataobj).reshape(i.shape[:3] + (-1,)) for i in imgs], axis=3)
    save(d, nii(a[2]), nii(a[1]))
elif name == "topup":
    open(opt("--out") + "_fieldcoef.nii.gz", "w").close()
elif name == "applytopup":
    shutil.copyfile(nii(opt("--imain")), nii(opt("--out")))
elif name == "3dvolreg":
    shutil.copyfile(a[-1], opt("-prefix")); open(opt("-1Dfile"), "w").write("0 0 0 0 0 0\n")
elif name == "oxford_asl":
    o = opt("-o"); os.makedirs(o + "/native_space", exist_ok=True)
    m0 = nib.load(nii(opt("-c"))); d = np.full(m0.shape[:3], 50.0)
    if os.environ.get("STUB_OXASL_FAIL"): sys.exit("stub oxford_asl failed")
    save(d, nii(opt("-c")), o + "/native_space/perfusion_calib.nii.gz")
    save(np.ones(m0.shape[:3]), nii(opt("-c")), o + "/native_space/mask.nii.gz")
    if "," in (opt("--plds") or opt("--tis") or ""):
        save(np.full(m0.shape[:3], 1.2), nii(opt("-c")), o + "/native_space/arrival.nii.gz")
    open(o + "/logfile", "w").write(" ".join(a) + "\n")
elif name == "3dAllineate":
    ref = opt("-master") or opt("-base")
    src = opt("-source"); v = float(np.asarray(nib.load(src).dataobj).mean())
    save(np.full(nib.load(ref).shape[:3], v), ref, opt("-prefix"))
    if "-1Dmatrix_save" in a:
        open(opt("-1Dmatrix_save"), "w").write("1 0 0 0 0 1 0 0 0 0 1 0\n")
elif name == "cat_matvec":
    print("1 0 0 0 0 1 0 0 0 0 1 0")
'''
TOOLS = ("fslmerge", "topup", "applytopup", "3dvolreg", "oxford_asl", "3dAllineate", "cat_matvec")


def write_img(path, shape, value=100.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    nib.save(nib.Nifti1Image(np.full(shape, value, np.float32), np.diag([2.5, 2.5, 2.75, 1])), path)


def write_json(path, d):
    with open(path, "w") as f:
        json.dump(d, f)


def pcasl_context(blocks=((0.2, 2), (0.7, 2)), tail=("noRF", "m0scan", "m0scan")):
    types, plds = [], []
    for d, n in blocks:
        types += ["label", "control"] * n
        plds += [d] * (2 * n)
    types += list(tail)
    plds += [0.0] * len(tail)
    return types, plds


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hemoasl_test_")
        self.bids = os.path.join(self.tmp, "bids")
        self.deriv = os.path.join(self.bids, "derivatives", "hemostat")
        os.makedirs(self.deriv)
        write_json(os.path.join(self.bids, "dataset_description.json"), {"Name": "t", "BIDSVersion": "1.10.0"})
        write_json(os.path.join(self.deriv, "dataset_description.json"),
                   {"Name": "hemostat", "BIDSVersion": "1.10.0", "DatasetType": "derivative"})
        self.cfg = self.config()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **asl):
        a = {"fslDir": "", "runs": {"pasl": {"bolus": 0.6}}, "spatial": True, "cmethod": "voxel",
             "volregOpts": "-Fourier -twopass", "regCost": "lpa+", "regWarp": "affine_general",
             "regOpts": "-twopass", "topupConfig": "b02b0.cnf", "aseGrid": True}
        a.update(asl)
        return {"paths": {"bidsRoot": self.bids, "allSubjDir": self.deriv},
                "convert": {"idPattern": r"^(?P<subject>[a-z]+[0-9]+)_(?P<session>[0-9]+)$"},
                "anatomy": {"regTargetName": "desc-regtarget_T1w"},
                "ase": {"files": {"aseSubjDir": "ase", "baseName": "preproc/ase_base.nii.gz",
                                  "tformApplyName": "preproc/ase_base_al_inv_mat.aff12.1D"}},
                "asl": a}

    def add_run(self, sub="a01", ses="1", acq="pcasl", kind="PCASL", types=None, plds=None, extra=None,
                fmap=True, st=None):
        if types is None:
            types, plds = pcasl_context()
        d = os.path.join(self.bids, "sub-" + sub, "ses-" + ses, "perf")
        os.makedirs(d, exist_ok=True)
        stem = os.path.join(d, "sub-%s_ses-%s_acq-%s_asl" % (sub, ses, acq))
        write_img(stem + ".nii.gz", (6, 6, 4, len(types)))
        with open(stem + "_aslcontext.tsv", "w") as f:
            f.write("volume_type\n" + "".join(t + "\n" for t in types))
        side = {"ArterialSpinLabelingType": kind, "PostLabelingDelay": plds, "RepetitionTimePreparation": 3.58,
                "M0Type": "Included", "SliceTiming": st if st is not None else [0, 0.06, 0.12, 0.18],
                "PhaseEncodingDirection": "j", "TotalReadoutTime": 0.0484}
        if kind == "PCASL":
            side["LabelingDuration"] = 1.5
        if fmap:
            side["B0FieldSource"] = "pcasl"
            fd = os.path.join(self.bids, "sub-" + sub, "ses-" + ses, "fmap")
            for ped, dname in (("j-", "AP"), ("j", "PA")):
                fs = os.path.join(fd, "sub-%s_ses-%s_acq-pcasl_dir-%s_epi" % (sub, ses, dname))
                write_img(fs + ".nii.gz", (6, 6, 4, 1))
                write_json(fs + ".json", {"B0FieldIdentifier": "pcasl", "PhaseEncodingDirection": ped,
                                          "TotalReadoutTime": 0.0484})
        side.update(extra or {})
        write_json(stem + ".json", side)
        return stem + ".nii.gz"


class TestPlan(Base):
    def test_pcasl(self):
        types, plds = pcasl_context(blocks=((0.7, 2), (0.2, 3)))       # delays out of order: grouped, shortest first
        nii = self.add_run(types=types, plds=plds, st=[0, 0.06, 0.12, 0.18] * 2)
        P = hemoAsl.plan_run(hemoAsl.Settings(self.cfg), nii)
        self.assertEqual(P["delays"], [0.2, 0.7])
        self.assertEqual(P["repeats"], [3, 2])
        self.assertEqual(P["pairVolumes"], [4, 5, 6, 7, 8, 9, 0, 1, 2, 3])
        self.assertEqual(P["m0Volumes"], [11, 12])
        self.assertEqual(P["leftOut"], {"noRF": 1})
        o = P["oxfordAsl"]
        for x in ("--iaf=tc", "--ibf=tis", "--casl", "--fixbolus", "--bolus=1.5", "--plds=0.2,0.7", "--rpts=3,2",
                  "--slicedt=0.06", "--sliceband=4", "--tr=3.58", "--cmethod=voxel", "--spatial"):
            self.assertIn(x, o)
        self.assertEqual(P["fieldmap"]["directions"], ["j-", "j"])

    def test_pasl_m0_first_and_bolus_from_settings(self):
        types = ["m0scan"] + ["label", "control"] * 3
        nii = self.add_run(acq="pasl", kind="PASL", types=types, plds=1.8, fmap=False)
        P = hemoAsl.plan_run(hemoAsl.Settings(self.cfg), nii)
        self.assertEqual(P["m0Volumes"], [0])
        for x in ("--tis=1.8", "--bolus=0.6", "--rpts=3"):
            self.assertIn(x, P["oxfordAsl"])
        self.assertNotIn("--casl", P["oxfordAsl"])
        self.assertNotIn("--sliceband", " ".join(P["oxfordAsl"]))       # one band
        self.assertIsNone(P["fieldmap"])
        S = hemoAsl.Settings(self.config(runs={}))
        with self.assertRaisesRegex(hemoAsl.AslError, "no bolus duration.*asl.runs.pasl.bolus"):
            hemoAsl.plan_run(S, nii)

    def test_settings_override(self):
        nii = self.add_run()
        S = hemoAsl.Settings(self.config(runs={"pcasl": {"alpha": 0.8, "t1b": 1.6, "options": ["--artoff"]}},
                                         spatial=False))
        o = hemoAsl.plan_run(S, nii)["oxfordAsl"]
        for x in ("--alpha=0.8", "--t1b=1.6", "--artoff"):
            self.assertIn(x, o)
        self.assertNotIn("--spatial", o)

    def test_bad_runs(self):
        S = hemoAsl.Settings(self.cfg)
        cases = [
            (["label", "label", "control", "m0scan"], [1.0] * 4, "not followed by its control"),
            (["label", "control", "control", "label", "m0scan"], [1.0] * 5, "pairs change order"),
            (["label", "control", "m0scan"], [1.0, 2.0, 0], "a pair with two delays"),
            (["label", "control"], [1.0, 1.0], "no m0scan"),
            (["label", "control", "m0scan", "weird"], [1.0] * 4, "unknown volume_type"),
            (["label", "control", "m0scan"], [1.0, 1.0], "PostLabelingDelay has 2 values"),
        ]
        for i, (types, plds, msg) in enumerate(cases):
            nii = self.add_run(sub="b%02d" % i, types=types, plds=plds, fmap=False)
            with self.assertRaisesRegex(hemoAsl.AslError, msg):
                hemoAsl.plan_run(S, nii)

    def test_field_map_problems(self):
        S = hemoAsl.Settings(self.cfg)
        nii = self.add_run(fmap=False, extra={"B0FieldSource": "pcasl"})
        with self.assertRaisesRegex(hemoAsl.AslError, "no fmap.*B0FieldIdentifier"):
            hemoAsl.plan_run(S, nii)
        nii = self.add_run(sub="c01")
        os.remove(nii.replace("perf", "fmap").replace("_asl.nii.gz", "").replace("acq-pcasl", "acq-pcasl_dir-AP")
                  + "_epi.nii.gz")
        with self.assertRaisesRegex(hemoAsl.AslError, "one phase-encoding direction"):
            hemoAsl.plan_run(S, nii)

    def test_slice_timing(self):
        self.assertEqual(hemoAsl.slice_timing([0, 0.06, 0.12] * 3), (0.06, 3))
        self.assertEqual(hemoAsl.slice_timing([0, 0.04, 0.08, 0.12]), (0.04, 0))
        self.assertEqual(hemoAsl.slice_timing(None), (0.0, 0))
        with self.assertRaisesRegex(hemoAsl.AslError, "not ascending"):
            hemoAsl.slice_timing([0, 0.08, 0.04, 0.12])                  # interleaved
        with self.assertRaisesRegex(hemoAsl.AslError, "uneven"):
            hemoAsl.slice_timing([0, 0.01, 0.2, 0.21])

    def test_write_aff12(self):
        src = os.path.join(self.tmp, "m.aff12.1D")
        with open(src, "w") as f:
            f.write(" 1 0 0 5\n 0 1 0 6\n 0 0 1 7\n")
        hemoAsl.write_aff12(src, src + ".one")
        self.assertEqual(open(src + ".one").read().split(), "1 0 0 5 0 1 0 6 0 0 1 7".split())
        with open(src, "w") as f:
            f.write("1 2 3\n")
        with self.assertRaisesRegex(hemoAsl.AslError, "3 numbers"):
            hemoAsl.write_aff12(src, src + ".one")


class TestRun(Base):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for t in TOOLS:
            p = os.path.join(self.bin, t)
            with open(p, "w") as f:
                f.write(STUB % {"py": sys.executable})
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        self.calls = os.path.join(self.tmp, "calls.txt")
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + "/usr/bin:/bin", STUB_CALLS=self.calls)
        self.env.pop("FSLDIR", None)
        anat = os.path.join(self.deriv, "sub-a01", "ses-1", "anat")
        write_img(os.path.join(anat, "sub-a01_ses-1_desc-regtarget_T1w.nii.gz"), (8, 8, 8))

    def run_stage(self, *args, **env):
        cfg = os.path.join(self.tmp, "study.json")
        write_json(cfg, {k: v for k, v in self.config().items() if k in ("paths", "asl")} |
                   {"convert": {"idPattern": self.cfg["convert"]["idPattern"]}})
        r = subprocess.run([sys.executable, os.path.join(REPO, "lib", "hemoAsl.py")] + list(args) +
                           ["--config", cfg], capture_output=True, text=True, env=dict(self.env, **env))
        return r

    def perf(self, name=""):
        return os.path.join(self.deriv, "sub-a01", "ses-1", "perf", name)

    def test_session(self):
        self.add_run()
        r = self.run_stage("run", "--sessions", "sub-a01_ses-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        stem = "sub-a01_ses-1_acq-pcasl_"
        for k in ("cbf", "att", "m0scan", "desc-brain_mask", "space-T1w_cbf", "space-T1w_att"):
            self.assertTrue(os.path.isfile(self.perf(stem + k + ".nii.gz")), k)
        self.assertTrue(os.path.isfile(self.perf(stem + "from-asl_to-T1w_mode-image_xfm.aff12.1D")))
        self.assertTrue(os.path.isfile(self.perf(stem + "from-asl_to-T1w_mode-image_xfm.json")))
        self.assertFalse(os.path.exists(self.perf(stem + "space-ase_cbf.nii.gz")))     # no ASE registration yet
        self.assertIn("no ASE registration yet", r.stdout)
        self.assertTrue(os.path.isfile(self.perf(stem + "oxford_asl/logfile")))
        rec = json.load(open(self.perf("provenance/stage-asl.json")))
        self.assertEqual(rec["runs"][0]["plan"]["repeats"], [2, 2])
        calls = open(self.calls).read()
        self.assertIn("applytopup --imain=asl_raw --inindex=2", calls)         # the PA (j) volume, the run's own
        side = json.load(open(self.perf(stem + "cbf.json")))
        self.assertEqual(side["Units"], "ml/100g/min")
        self.assertIn("--casl", side["OxfordAslOptions"])
        # current: nothing redone
        n = len(open(self.calls).read().splitlines())
        r = self.run_stage("run", "--sessions", "a01_1")
        self.assertIn("current", r.stdout)
        self.assertEqual(len(open(self.calls).read().splitlines()), n)
        # the ASE registration appears: the session is not current until the ASE-grid maps are made
        ase = os.path.join(self.deriv, "sub-a01", "ses-1", "ase", "preproc")
        write_img(os.path.join(ase, "ase_base.nii.gz"), (5, 5, 3))
        open(os.path.join(ase, "ase_base_al_inv_mat.aff12.1D"), "w").write("1 0 0 0\n0 1 0 0\n0 0 1 0\n")
        r = self.run_stage("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ASE registration exists now", r.stdout)
        r = self.run_stage("run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(nib.load(self.perf(stem + "space-ase_cbf.nii.gz")).shape, (5, 5, 3))
        self.assertIn("cat_matvec -ONELINE ase_inv.aff12.1D xfm.aff12.1D", open(self.calls).read())
        r = self.run_stage("check")
        self.assertEqual(r.returncode, 0, r.stdout)
        # a changed raw file makes it stale
        write_img(os.path.join(self.bids, "sub-a01", "ses-1", "perf", "sub-a01_ses-1_acq-pcasl_asl.nii.gz"),
                  (6, 6, 4, 13), 7.0)
        r = self.run_stage("check")
        self.assertIn("stale", r.stdout)

    def test_failures(self):
        self.add_run()
        r = self.run_stage("run", STUB_OXASL_FAIL="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAILED: oxford_asl failed: stub oxford_asl failed", r.stdout)
        self.assertEqual([d for d in os.listdir(self.deriv) if d.startswith(".asl_")], [])   # scratch removed
        os.remove(os.path.join(self.deriv, "sub-a01", "ses-1", "anat", "sub-a01_ses-1_desc-regtarget_T1w.nii.gz"))
        r = self.run_stage("run")
        self.assertIn("no registration target", r.stdout)

    def test_missing_tools_and_no_asl(self):
        self.add_run()
        r = self.run_stage("run", PATH="/usr/bin:/bin")
        self.assertIn("not found: oxford_asl, topup", r.stdout)
        os.makedirs(os.path.join(self.bids, "sub-z09", "ses-1", "anat"))
        r = self.run_stage("run", "--sessions", "sub-z09_ses-1")
        self.assertEqual(r.returncode, 0)
        self.assertIn("no ASL run", r.stdout)
        r = self.run_stage("plan")
        self.assertIn("oxford_asl --iaf=tc", r.stdout)
        self.assertNotIn("z09", r.stdout)                                  # default: sessions with ASL only


if __name__ == "__main__":
    unittest.main(verbosity=2)
