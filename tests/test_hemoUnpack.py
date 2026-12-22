"""Tests of lib/hemoUnpack.py with a stand-in FreeSurfer (SetUpFreeSurfer.sh and dcmunpack; no DICOMs needed).

The stand-in dcmunpack takes the files named s<series>_*.dcm as DICOMs (other files: not DICOM) and writes the
index (series in column 2, file in column 11), series-info.dat and dcm/<NNN>/ as the real one (7.4.1) does.
It fails when LD_LIBRARY_PATH reaches it (the environment must be clean).
Run: python3 -m unittest tests.test_hemoUnpack"""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import hemoConfig  # noqa: E402
import hemoConvert  # noqa: E402
import hemoStages  # noqa: E402
import hemoUnpack as U  # noqa: E402

SETUP = 'export PATH="$FREESURFER_HOME/bin:$PATH"\nexport FSFAST_HOME="$FREESURFER_HOME/fsfast"\n'
FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import os, re, shutil, sys
    if os.environ.get("LD_LIBRARY_PATH"):
        print("mri_probedicom: version `CXXABI_1.3.8' not found"); sys.exit(1)
    if not os.environ.get("FSFAST_HOME", "").startswith(os.environ["FREESURFER_HOME"]):
        print("FSFAST_HOME not from SetUpFreeSurfer.sh"); sys.exit(1)
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    src, targ = opt("-src"), opt("-targ")
    runs = [(int(a[i + 1]), a[i + 2]) for i, x in enumerate(a) if x == "-run"]
    if targ and not runs:
        print("ERROR: need input runs"); sys.exit(1)
    if not targ:                                                     # scan
        rows = []
        for dp, _, fs in os.walk(src):
            for f in sorted(fs):
                m = re.match(r"s([0-9]+)_", f)
                if m and f.endswith(".dcm"):
                    rows.append((int(m.group(1)), os.path.join(dp, f)))
        with open(opt("-index-out"), "w") as o:
            for s, f in rows:
                o.write("subj %d 20261218 1200 30 3000 90 2 COL 200 %s\\n" % (s, f))
        with open(opt("-scanonly"), "w") as o:
            for s in sorted({s for s, _ in rows}):
                o.write("subj %d desc_%d 30 3000 90 2 COL 200 x\\n" % (s, s))
        print("Found %d unique series" % len({s for s, _ in rows})); sys.exit(0)
    idx = {}
    for line in open(opt("-index-in")):
        t = line.split(); idx.setdefault(int(t[1]), []).append(t[10])
    drop = os.environ.get("FAKE_DROP")
    for s, sub in runs:
        out = os.path.join(targ, sub, "%03d" % s)
        os.makedirs(os.path.join(out, "log"))
        for f in idx[s][1:] if drop == str(s) else idx[s]:
            shutil.copy(f, out)
    print("dcmunpack done")
''')


class UnpackTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hemounpack_test_")
        fs = os.path.join(self.d, "fs")
        os.makedirs(os.path.join(fs, "bin"))
        with open(os.path.join(fs, "SetUpFreeSurfer.sh"), "w") as f:
            f.write(SETUP)
        with open(os.path.join(fs, "build-stamp.txt"), "w") as f:
            f.write("freesurfer-test-7.4.1\n")
        p = os.path.join(fs, "bin", "dcmunpack")
        with open(p, "w") as f:
            f.write(FAKE)
        os.chmod(p, 0o755)
        self.raw = os.path.join(self.d, "raw_data")
        os.makedirs(os.path.join(self.d, "deriv"))
        with open(os.path.join(self.d, "none.json"), "w") as f:
            f.write("{}")
        # sa01: raw (flat files, one not DICOM); sa02: raw with an empty dcm/; sa03: unpacked; sa04: no files
        self.files("sa01_250101", {"s1_a.dcm": 1, "s1_b.dcm": 1, "s7_a.dcm": 1, "notes.txt": 1})
        self.files("sa02_250202", {"s3_a.dcm": 1})
        os.makedirs(os.path.join(self.raw, "sa02_250202", "dcm"))
        self.files("sa03_250303", {"s1_a.dcm": 1})
        os.makedirs(os.path.join(self.raw, "sa03_250303", "dcm", "001"))
        os.makedirs(os.path.join(self.raw, "sa04_250404", "sub"))
        self.old = os.environ.get("LD_LIBRARY_PATH")
        os.environ["LD_LIBRARY_PATH"] = "/matlab/7.14/bin/glnxa64"          # as the login shell has it

    def tearDown(self):
        if self.old is None:
            os.environ.pop("LD_LIBRARY_PATH", None)
        else:
            os.environ["LD_LIBRARY_PATH"] = self.old
        os.environ.pop("FAKE_DROP", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def files(self, sid, names):
        d = os.path.join(self.raw, sid)
        os.makedirs(d, exist_ok=True)
        for n in names:
            with open(os.path.join(d, n), "w") as f:
                f.write(n)

    def cfg(self):
        sets = ["paths.allSubjDir=%s" % os.path.join(self.d, "deriv"), "unpack.rawDir=../raw_data/{id}",
                "convert.dicomDir=../raw_data/{id}/dcm", "freesurfer.home=%s" % os.path.join(self.d, "fs")]
        return hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=sets)

    def test_states_and_listing(self):
        S = U.Settings(self.cfg())
        self.assertEqual(U.session_ids(S), ["sa01_250101", "sa02_250202", "sa03_250303", "sa04_250404"])
        self.assertEqual(U.state(S, "sa01_250101"), "raw")
        self.assertEqual(U.state(S, "sa02_250202"), "raw")                       # an empty dcm/ is raw
        self.assertEqual(U.state(S, "sa03_250303"), "unpacked")
        self.assertTrue(U.state(S, "sa04_250404").startswith("no files"))
        self.assertEqual(U.raw_sessions(S), ["sa01_250101", "sa02_250202"])
        with self.assertRaises(U.UnpackError) as e:
            U.raw_sessions(S, ["sa01_250101", "sa03_250303"])
        self.assertIn("sa03_250303: unpacked", str(e.exception))
        self.assertEqual(hemoStages.units(self.cfg(), "unpack"), ["sa01_250101", "sa02_250202"])
        # convert lists only sessions with series folders
        H = hemoConvert.Settings(self.cfg())
        self.assertEqual(hemoConvert.session_ids(H), ["sa03_250303"])

    def test_unpack(self):
        S = U.Settings(self.cfg())
        S.require()
        rec = U.unpack_session(S, "sa01_250101", log=lambda *a: None)
        dcm = os.path.join(self.raw, "sa01_250101", "dcm")
        self.assertEqual(sorted(os.listdir(dcm)), ["001", "007"])
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(dcm, "001")) if f != "log"), ["s1_a.dcm", "s1_b.dcm"])
        self.assertEqual([(r["folder"], r["files"], r["description"]) for r in rec["series"]],
                         [("001", 2, "desc_1"), ("007", 1, "desc_7")])
        self.assertEqual(rec["filesLeftOut"], ["notes.txt"])
        self.assertEqual(rec["freesurfer"]["version"], "freesurfer-test-7.4.1")
        keep = dcm + ".unpack"
        self.assertTrue(os.path.isfile(os.path.join(keep, "unpack.json")))
        self.assertTrue(os.path.isfile(os.path.join(keep, "scan", "index.dat")))
        self.assertFalse(os.path.exists(os.path.join(keep, U.MARK)))
        self.assertFalse(os.path.exists(S.temp("sa01_250101")))
        self.assertEqual(U.state(S, "sa01_250101"), "unpacked")
        # the empty dcm/ of sa02 is replaced
        U.unpack_session(S, "sa02_250202", log=lambda *a: None)
        self.assertEqual(os.listdir(os.path.join(self.raw, "sa02_250202", "dcm")), ["003"])

    def test_failed_copy_leaves_raw_and_retries(self):
        S = U.Settings(self.cfg())
        os.environ["FAKE_DROP"] = "1"                                          # series 1 loses a file
        with self.assertRaises(U.UnpackError) as e:
            U.unpack_session(S, "sa01_250101", log=lambda *a: None)
        self.assertIn("series 1: 1 file(s) copied, 2 in the index", str(e.exception))
        self.assertEqual(U.state(S, "sa01_250101"), "raw")
        self.assertFalse(os.path.exists(os.path.join(self.raw, "sa01_250101", "dcm")))
        self.assertTrue(os.path.isfile(os.path.join(S.temp("sa01_250101"), U.MARK)))
        del os.environ["FAKE_DROP"]
        lines = []
        U.unpack_session(S, "sa01_250101", log=lines.append)                 # the earlier attempt is removed
        self.assertTrue(any("removing an earlier attempt" in l for l in lines))
        self.assertEqual(U.state(S, "sa01_250101"), "unpacked")

    def test_foreign_temp_folder_is_left_alone(self):
        S = U.Settings(self.cfg())
        os.makedirs(S.temp("sa01_250101"))
        with self.assertRaises(U.UnpackError) as e:
            U.unpack_session(S, "sa01_250101", log=lambda *a: None)
        self.assertIn("not made by hemoUnpack.py", str(e.exception))

    def test_cli(self):
        sets = []
        for k in ("paths.allSubjDir=%s" % os.path.join(self.d, "deriv"), "unpack.rawDir=../raw_data/{id}",
                  "convert.dicomDir=../raw_data/{id}/dcm", "freesurfer.home=%s" % os.path.join(self.d, "fs")):
            sets += ["--set", k]
        cfg = ["--config", os.path.join(self.d, "none.json")] + sets
        self.assertEqual(U.main(["run", "--sessions", "sa03_250303"] + cfg), 2)    # not raw: nothing done
        self.assertEqual(U.main(["run"] + cfg), 0)                                # every raw session
        self.assertEqual(U.raw_sessions(U.Settings(self.cfg())), [])
        bad = cfg[:-2] + ["--set", "freesurfer.home=%s" % self.d]
        self.assertEqual(U.main(["run"] + bad), 2)                                # no SetUpFreeSurfer.sh


if __name__ == "__main__":
    unittest.main()
