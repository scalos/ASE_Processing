#!/usr/bin/env python3
"""Tests for the sidecar commands of lib/aseProvenance.py (aseSidecars.py): annotate, session,
fitrun, backfill, storage, and the "provenance": "unknown" records they write.
Run: python3 tests/test_aseSidecars.py
"""
import gzip
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(REPO, "lib", "aseProvenance.py")
sys.path.insert(0, os.path.join(REPO, "lib"))
import aseSidecars  # noqa: E402


def nifti_bytes(shape, datatype=16, bitpix=32):
    """A minimal NIfTI-1 single file (header + zero data)."""
    dim = [len(shape)] + list(shape) + [1] * (7 - len(shape))
    h = bytearray(348)
    struct.pack_into("<i", h, 0, 348)
    struct.pack_into("<8h", h, 40, *dim)
    struct.pack_into("<h", h, 70, datatype)
    struct.pack_into("<h", h, 72, bitpix)
    struct.pack_into("<8f", h, 76, *([1.0] * 8))
    struct.pack_into("<f", h, 108, 352.0)
    struct.pack_into("<f", h, 112, 1.0)
    h[344:348] = b"n+1\0"
    n = 1
    for s in shape:
        n *= s
    return bytes(h) + b"\0" * 4 + b"\0" * (n * bitpix // 8)


def write_nifti(path, shape):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = nifti_bytes(shape)
    if path.endswith(".gz"):
        with gzip.open(path, "wb") as f:
            f.write(data)
    else:
        with open(path, "wb") as f:
            f.write(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesidecar_test_"))
        self.s = os.path.join(self.tmp, "subj", "session_ase")
        os.makedirs(self.s)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *args, rc=0):
        r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, cwd=self.s)
        if rc is not None:
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def rec(self, rel):
        d, b = os.path.split(os.path.join(self.s, rel))
        with open(os.path.join(d, "provenance", aseSidecars.stem(b) + ".json")) as f:
            return json.load(f)

    def put(self, rel, data=b"x"):
        p = os.path.join(self.s, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p


class TestRecords(Base):
    def test_annotate_makes_unknown_record(self):
        write_nifti(os.path.join(self.s, "a.nii.gz"), (2, 2, 2))
        self.run_tool("annotate", "a.nii.gz", "--description", "a test file", "--display", '{"cmap": "hot"}')
        r = self.rec("a.nii.gz")
        self.assertEqual(r["provenance"], "unknown")
        self.assertEqual(r["description"], "a test file")
        self.assertEqual(r["display"], {"cmap": "hot"})
        out = self.run_tool("check", "a.nii.gz", rc=1)
        self.assertTrue(out.stdout.startswith("unknown"))

    def test_unknown_input_does_not_make_output_stale(self):
        self.put("in.nii.gz", b"in")
        self.run_tool("annotate", "in.nii.gz", "--description", "input")     # unknown record
        self.put("out.nii.gz", b"out")
        self.run_tool("write", "out.nii.gz", "--madeBy", "stage 8", "--input", "in.nii.gz")
        self.assertTrue(self.run_tool("check", "out.nii.gz").stdout.startswith("current"))

    def test_write_keeps_description_and_takes_frames(self):
        self.put("f.nii.gz", b"1")
        self.run_tool("annotate", "f.nii.gz", "--description", "kept")
        tsv = self.put("frames.tsv", b"dTE_ms\trep\texcluded\n0\t1\tfalse\n10\t1\ttrue\n")
        self.run_tool("write", "f.nii.gz", "--madeBy", "s", "--frames", tsv)
        r = self.rec("f.nii.gz")
        self.assertEqual(r["description"], "kept")
        self.assertNotIn("provenance", r)
        self.assertEqual(r["frames"], {"fields": ["dTE_ms", "rep", "excluded"], "rows": [[0, 1, False], [10, 1, True]]})
        self.assertTrue(self.run_tool("check", "f.nii.gz").stdout.startswith("current"))


class TestSession(Base):
    def make_session(self):
        hdr = {"MagneticFieldStrength": 3, "B0_T": 2.89, "ImagingFrequency": 123.2,
               "echos": [{"echo": 1, "series": "022", "EchoTime_ms": 60, "nFrames": 5, "MaxDTE_ms": 10,
                          "StepDTE_ms": 5, "dTE_ms": [0, 5, 10, 0, 0], "ZMoment": [0, 0, 0, 0, 0.1]}]}
        # 3 sweep points (0 5 10 ms), 1 repetition, 2 trailing z-shim frames
        self.put("ase_hdr.json", json.dumps(hdr).encode())
        self.put("preproc/ase_frame_use.1D", b"1\n1\n0\n1\n1\n")
        write_nifti(os.path.join(self.s, "preproc", "ase_e1_proc.nii.gz"), (2, 2, 2, 5))
        write_nifti(os.path.join(self.s, "raw", "ase_022.nii.gz"), (2, 2, 2, 5))
        write_nifti(os.path.join(self.s, "anat_ase", "anat_fs_aparc_aseg_ase.nii.gz"), (4, 4, 4))
        write_nifti(os.path.join(self.s, "motion_qc", "anchors_raw.nii.gz"), (2, 2, 2, 3))
        write_nifti(os.path.join(self.s, "mystery.nii.gz"), (2, 2, 2))
        self.put("preproc/ase_motion_decision.json", json.dumps({"decision": "none", "anchorFrames": [0, 3],
                                                         "settings": {"threshLow": 0.3}}).encode())
        self.put("preproc/ase_base_settings.txt", b"baseFrame=0\n")

    def test_session(self):
        self.make_session()
        self.put("out.nii.gz", b"o")      # a file with a real record keeps it
        self.run_tool("write", "out.nii.gz", "--madeBy", "stage 9")
        self.run_tool("session", self.s)
        r = self.rec("preproc/ase_e1_proc.nii.gz")
        self.assertEqual(r["description"], "motion-corrected echo 1, acquisition order")
        self.assertEqual(r["provenance"], "unknown")
        self.assertEqual(r["manifest"], os.path.join(self.s, "manifest.json"))
        self.assertEqual(r["frames"]["fields"], ["dTE_ms", "rep", "block", "zMoment", "excluded"])
        self.assertEqual([row[4] for row in r["frames"]["rows"]], [False, False, True, False, False])
        self.assertEqual([row[2] for row in r["frames"]["rows"]], ["sweep"] * 3 + ["zshim"] * 2)
        self.assertEqual(self.rec("raw/ase_022.nii.gz")["description"][:24], "converted echo series 02")
        self.assertEqual(len(self.rec("raw/ase_022.nii.gz")["frames"]["rows"]), 5)
        seg = self.rec("anat_ase/anat_fs_aparc_aseg_ase.nii.gz")
        self.assertEqual(seg["display"]["overlayType"], "label")
        self.assertNotIn("frames", seg)
        self.assertNotIn("description", self.rec("mystery.nii.gz"))
        out = self.rec("out.nii.gz")
        self.assertEqual(out["madeBy"], "stage 9")
        self.assertNotIn("provenance", out)
        man = json.load(open(os.path.join(self.s, "manifest.json")))
        self.assertEqual(man["kind"], "session")
        self.assertEqual(man["motion"]["decision"], "none")
        self.assertIn(os.path.join(self.s, "preproc", "ase_base_settings.txt"), man["settings"])
        self.assertIn("preproc", man["layout"]["folders"])
        self.assertEqual(man["layout"]["names"]["frameUseName"], ["preproc/ase_frame_use.1D"])
        self.assertIn("stage 9", man["stages"])
        names = [f["file"] for f in man["files"]]
        self.assertIn(os.path.join(self.s, "preproc", "ase_e1_proc.nii.gz"), names)
        self.assertIn(os.path.join(self.s, "raw", "ase_022.nii.gz"), names)
        self.assertNotIn(os.path.join(self.s, "motion_qc", "anchors_raw.nii.gz"), names)
        qc = json.load(open(os.path.join(self.s, "motion_qc", "manifest.json")))
        self.assertEqual(qc["anchorFrames"], [0, 3])
        self.assertEqual([f["file"] for f in qc["files"]], [os.path.join(self.s, "motion_qc", "anchors_raw.nii.gz")])
        self.assertEqual(self.rec("motion_qc/anchors_raw.nii.gz")["manifest"], os.path.join(self.s, "motion_qc", "manifest.json"))

    def test_frames_left_out_when_volume_count_differs(self):
        self.make_session()
        write_nifti(os.path.join(self.s, "ase_e1_proc.nii.gz"), (2, 2, 2, 4))
        r = self.run_tool("session", self.s)
        self.assertNotIn("frames", self.rec("ase_e1_proc.nii.gz"))
        self.assertIn("frame table 5 rows", r.stderr)


class TestFitRun(Base):
    def make_run(self, compressed=True):
        run = os.path.join(self.s, "fits", "20260101_000000_t")
        os.makedirs(run)
        self.put("ase_hdr.json", b"{}")
        self.put("ase_e1_proc.nii.gz", b"e1")
        ext = ".nii.gz" if compressed else ".nii"
        pref = os.path.join(run, "ase_fit_results")
        write_nifti(pref + "_OEF" + ext, (2, 2, 2))
        write_nifti(pref + "_Gz_e2" + ext, (2, 2, 2))
        write_nifti(pref + "_CoeffsLong" + ext, (2, 2, 2, 3))
        write_nifti(pref + "_aseSorted.nii.gz", (2, 2, 2, 4))
        paths = {"OEF": pref + "_OEF" + (ext if compressed else ""),        # old runs: no extension
                 "Gz_e2": pref + "_Gz_e2" + (ext if compressed else ""),
                 "CoeffsLong": pref + "_CoeffsLong" + (ext if compressed else ""),
                 "aseSorted": pref + "_aseSorted.nii.gz",
                 "ROI_Stats": pref + "_ROI_Stats.csv"}
        man = {"runTimestamp": "20260101_000000", "hdr_File": os.path.join(self.s, "ase_hdr.json"),
               "sorted_ASE_Files": os.path.join(self.s, "ase_e1_proc.nii.gz"),     # one file: a scalar
               "taus_full": [0, 5, 20, 30], "TEs_full": [60, 60, 60, 60], "frameEcho": [1, 1, 1, 1],
               "frameSrc": [1, 2, 3, 4], "usePts_full": [True, True, False, True],
               "shortInds_good": [1, 2], "longInds_good": [3, 4], "t_crit": 10,
               "fitOpts": {"frameUseFile": "", "segFiles": []},
               "aseSorted": {"encoding": "int16", "slope": 0.5, "noValue": 0},
               "paths": paths}
        with open(pref + "_manifest.json", "w") as f:
            json.dump(man, f)
        return run, pref

    def test_fitrun_records(self):
        run, pref = self.make_run()
        self.run_tool("fitrun", run, "--code", "abc")
        r = json.load(open(os.path.join(run, "provenance", "ase_fit_results_aseSorted.json")))
        self.assertEqual(r["madeBy"], "ASE_fitting")
        self.assertEqual(r["code"], "abc")
        self.assertEqual(r["manifest"], os.path.join(run, "ase_fit_results_manifest.json"))
        self.assertEqual(r["encoding"]["encoding"], "int16")
        self.assertEqual(r["frames"]["axis"], {"field": "tau_ms", "unit": "ms"})
        self.assertEqual([x[4] for x in r["frames"]["rows"]], ["short", "short", "long", "long"])
        self.assertEqual([x[5] for x in r["frames"]["rows"]], [True, True, False, True])
        self.assertEqual([x[3] for x in r["frames"]["rows"]], [0, 1, 2, 3])
        self.assertEqual(len(r["inputs"]), 2)
        c = json.load(open(os.path.join(run, "provenance", "ase_fit_results_CoeffsLong.json")))
        self.assertEqual(len(c["frames"]["rows"]), 3)
        g = json.load(open(os.path.join(run, "provenance", "ase_fit_results_Gz_e2.json")))
        self.assertIn("echo 2", g["description"])
        self.assertFalse(os.path.exists(os.path.join(run, "provenance", "ase_fit_results_ROI_Stats.json")))
        out = self.run_tool("check", pref + "_OEF.nii.gz")
        self.assertTrue(out.stdout.startswith("current"))
        self.put("ase_e1_proc.nii.gz", b"changed")
        out = self.run_tool("check", pref + "_OEF.nii.gz", rc=1)
        self.assertTrue(out.stdout.startswith("stale"))

    def test_fitrun_refreshes_session_fit_runs(self):
        """A fit run's sidecars bring the session manifest's fitRuns up to date (it is written at preprocessing);
        the rest of the manifest is kept."""
        with open(os.path.join(self.s, "manifest.json"), "w") as f:
            json.dump({"kind": "session", "session": "s1", "fitRuns": [], "files": ["kept"]}, f)
        run, _ = self.make_run()
        self.run_tool("fitrun", run)
        m = json.load(open(os.path.join(self.s, "manifest.json")))
        self.assertEqual(m["fitRuns"], [run])
        self.assertEqual(m["files"], ["kept"])

    def test_old_run_without_extensions(self):
        run, pref = self.make_run(compressed=False)
        self.run_tool("fitrun", run, "--unknown")
        r = json.load(open(os.path.join(run, "provenance", "ase_fit_results_OEF.json")))
        self.assertEqual(r["provenance"], "unknown")
        self.assertIn("oxygen extraction", r["description"])

    def test_backfill_keeps_real_records(self):
        run, pref = self.make_run()
        self.put("ase_hdr.json", json.dumps({"echos": []}).encode())
        self.run_tool("fitrun", run)                                   # real records (inputs: hdr changed now)
        self.run_tool("backfill", os.path.dirname(os.path.dirname(self.s)))
        r = json.load(open(os.path.join(run, "provenance", "ase_fit_results_OEF.json")))
        self.assertNotIn("provenance", r)
        self.assertTrue(os.path.isfile(os.path.join(self.s, "manifest.json")))
        self.assertIn(os.path.join(self.s, "fits", "20260101_000000_t"),
                      json.load(open(os.path.join(self.s, "manifest.json")))["fitRuns"])


class TestCompress(TestFitRun):
    def test_compress_old_run(self):
        run, pref = self.make_run(compressed=False)
        self.run_tool("fitrun", run)                                  # real records for the .nii files
        before = json.load(open(os.path.join(run, "provenance", "ase_fit_results_OEF.json")))
        raw = open(pref + "_OEF.nii", "rb").read()
        # a downstream record with the OEF map as an input
        self.run_tool("write", self.put("group/oef_mean.txt", b"m"), "--madeBy", "test", "--input",
                      pref + "_OEF.nii")
        dry = self.run_tool("compress", self.s, "--dryRun")
        self.assertIn("would compress 3 file(s)", dry.stdout)
        self.assertTrue(os.path.exists(pref + "_OEF.nii"))
        out = self.run_tool("compress", self.s)
        self.assertIn("compressed 3 file(s)", out.stdout)
        self.assertFalse(os.path.exists(pref + "_OEF.nii"))
        with gzip.open(pref + "_OEF.nii.gz", "rb") as fh:
            self.assertEqual(fh.read(), raw)
        man = json.load(open(pref + "_manifest.json"))
        self.assertEqual(man["paths"]["OEF"], pref + "_OEF.nii.gz")
        self.assertEqual(man["paths"]["aseSorted"], pref + "_aseSorted.nii.gz")
        self.assertEqual(man["paths"]["ROI_Stats"], pref + "_ROI_Stats.csv")
        after = json.load(open(os.path.join(run, "provenance", "ase_fit_results_OEF.json")))
        self.assertEqual(os.path.basename(after["file"]), "ase_fit_results_OEF.nii.gz")
        self.assertTrue(os.path.isabs(after["file"]))
        self.assertNotEqual(after["output"]["md5"], before["output"]["md5"])
        self.assertTrue(self.run_tool("check", pref + "_OEF.nii.gz").stdout.startswith("current"))
        self.assertTrue(self.run_tool("check", os.path.join(self.s, "group", "oef_mean.txt"))
                        .stdout.startswith("current"))
        again = self.run_tool("compress", self.s)
        self.assertIn("compressed 0 file(s)", again.stdout)

    def test_placeholders_skipped(self):
        run, pref = self.make_run(compressed=False)
        open(pref + "_OEF.nii", "wb").close()                        # 0-byte placeholder
        out = self.run_tool("compress", run)
        self.assertIn("compressed 2 file(s)", out.stdout)
        self.assertTrue(os.path.exists(pref + "_OEF.nii"))



class TestStorage(Base):
    def test_classes(self):
        self.put("ase_022.nii", b"r" * 100)
        self.put("ase_e1_proc.nii.gz", b"p" * 50)
        self.put("anat_fs_aparc_aseg_ase.nii.gz", b"s" * 7)
        self.put("fits/r/ase_fit_results_OEF.nii.gz", b"f" * 10)
        self.put("fits/r/ase_fit_results_aseSorted.nii.gz", b"a" * 20)
        self.put("sweeps/sw/ase_e1_proc_sw-sw-corr.nii.gz", b"w" * 30)
        sz = aseSidecars.storage_session(self.s)
        self.assertEqual((sz["raw"], sz["processed"], sz["segmentations"], sz["fit maps"], sz["aseSorted"],
                          sz["sweep image sets"]), (100, 50, 7, 10, 20, 30))
        csv = os.path.join(self.tmp, "s.csv")
        out = self.run_tool("storage", os.path.dirname(os.path.dirname(self.s)), "--csv", csv)
        self.assertIn("subj/session_ase", out.stdout)
        with open(csv) as f:
            self.assertTrue(f.read().startswith("session,raw"))


class TestNiftiShape(Base):
    def test_shape(self):
        write_nifti(os.path.join(self.s, "a.nii"), (3, 4, 5, 6))
        write_nifti(os.path.join(self.s, "b.nii.gz"), (3, 4, 5))
        self.assertEqual(aseSidecars.nifti_shape(os.path.join(self.s, "a.nii")), (3, 4, 5, 6))
        self.assertEqual(aseSidecars.n_volumes(os.path.join(self.s, "b.nii.gz")), 1)
        self.assertIsNone(aseSidecars.nifti_shape(self.put("c.nii", b"short")))


if __name__ == "__main__":
    unittest.main()
