"""Tests of lib/hemoConvert.py on synthetic sessions, with a stand-in for dcm2niix (no DICOMs needed).

Each series folder holds spec.json: [{"stem": ..., "sidecar": {...}, "nvol": n}]; the stand-in writes the sidecars
(and, when converting, a NIfTI-1 header with that many volumes).
Run: python3 -m unittest tests.test_hemoConvert"""
import glob
import gzip
import json
import os
import shutil
import struct
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import hemoConfig  # noqa: E402
import hemoSessions  # noqa: E402
import hemoConvert as H  # noqa: E402

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import gzip, json, os, struct, sys
    a = sys.argv[1:]
    if a == ["-v"]:
        print("fake dcm2niix v1.0.test"); sys.exit(0)
    b = a[a.index("-b") + 1]; out = a[a.index("-o") + 1]; folder = a[-1]
    spec = os.path.join(folder, "spec.json")
    if not os.path.isfile(spec):
        print("no DICOMs"); sys.exit(2)
    for o in json.load(open(spec)):
        json.dump(o["sidecar"], open(os.path.join(out, o["stem"] + ".json"), "w"))
        if b == "y":
            dim = [4, 2, 2, 1, o.get("nvol", 1), 1, 1, 1]
            hdr = struct.pack("<i", 348) + b"\\0" * 36 + struct.pack("<8h", *dim) + b"\\0" * (348 - 56)
            with gzip.open(os.path.join(out, o["stem"] + ".nii.gz"), "wb") as f:
                f.write(hdr + b"\\0" * 4)
''')

RULES = {
    "skip": {"match": {"SeriesDescription": "^setter$"}, "ignore": True},
    "t1": {"match": {"SeriesDescription": "^T1 RMS$", "ImageTypeText": "NORM"}, "datatype": "anat",
           "suffix": "T1w", "entities": {"rec": "norm"}},
    "ase": {"match": {"SeriesDescription": "^ase_(?P<necho>[0-9])e_(?P<part>mag|phase)_e(?P<echo>[0-9])$"},
            "datatype": "ase", "suffix": "ase", "entities": {"acq": "{necho}e", "echo": "{echo}", "part": "{part}"}},
    "pcasl": {"match": {"SeriesDescription": "^pcasl$"}, "datatype": "perf", "suffix": "asl",
              "entities": {"acq": "pcasl", "dir": "PA"},
              "sidecar": {"ArterialSpinLabelingType": "PCASL", "LabelingDuration": 1.5, "M0Type": "Included",
                          "BackgroundSuppression": False, "RepetitionTimePreparation": "{RepetitionTime}"},
              "aslcontext": {"repeat": ["label", "control"], "tail": ["noRF", "noRF", "m0scan", "m0scan"],
                             "pldBlocks": [[0.2, 2], [0.7, 3]]},
              "unconfirmed": ["LabelingDuration"], "minVolumes": 14},
}


def series(root, sid, folder, outputs):
    d = os.path.join(root, "raw", sid, "dcm", folder)
    os.makedirs(d)
    open(os.path.join(d, "MR.1"), "w").close()
    json.dump(outputs, open(os.path.join(d, "spec.json"), "w"))


def out(stem, desc, number, nvol=1, **extra):
    sc = {"SeriesDescription": desc, "SeriesNumber": number, "ImageType": ["ORIGINAL", "PRIMARY"],
          "RepetitionTime": 3.5}
    sc.update(extra)
    return {"stem": stem, "sidecar": sc, "nvol": nvol}


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hemoconvert_test_")
        fake = os.path.join(self.d, "dcm2niix")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        os.makedirs(os.path.join(self.d, "ase"))
        with open(os.path.join(self.d, "none.json"), "w") as f:
            f.write("{}")
        with open(os.path.join(self.d, "ase", "cov"), "w") as f:
            f.write("#subj sex age group\nsa01_250101 1 30 ctrl\n#sa02_250202 2 40 ctrl\nsa09_250909 1 50 x\n")
        # session sa01: T1 (two series, one NORM), ASE 2 echoes mag/phase twice (runs), pCASL short, setter, other
        series(self.d, "sa01_250101", "005", [out("5_setter", "setter", 5)])
        series(self.d, "sa01_250101", "010", [out("10_T1", "T1 RMS", 10, ImageTypeText=["M", "ND"])])
        series(self.d, "sa01_250101", "011", [out("11_T1", "T1 RMS", 11, ImageTypeText=["M", "ND", "NORM"])])
        for n, (e, p) in zip(range(22, 26), [(1, "mag"), (1, "phase"), (2, "mag"), (2, "phase")]):
            series(self.d, "sa01_250101", "%03d" % n, [out("%d_ase" % n, "ase_2e_%s_e%d" % (p, e), n, nvol=98)])
        series(self.d, "sa01_250101", "040", [out("40_ase", "ase_2e_mag_e1", 40, nvol=98)])
        series(self.d, "sa01_250101", "020", [out("20_ase", "ase_2e_mag_e1", 20, nvol=3),       # aborted run
                                              out("1020_ase", "ase_2e_mag_e1", 1020, nvol=1)])
        series(self.d, "sa01_250101", "030", [out("30_pcasl", "pcasl", 30, nvol=12)])
        series(self.d, "sa01_250101", "031", [out("31_bold", "bold_rest", 31)])
        os.makedirs(os.path.join(self.d, "raw", "sa01_250101", "dcm", "deleteme"))
        series(self.d, "sa01_250101", "050", [])
        os.remove(os.path.join(self.d, "raw", "sa01_250101", "dcm", "050", "spec.json"))   # unreadable
        series(self.d, "sa02_250202", "030", [out("30_pcasl", "pcasl", 30, nvol=14)])

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def settings(self, **conv):
        sets = ["paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids",
                "convert.covTable=cov", "convert.dicomDir=../raw/{id}/dcm",
                "convert.dcm2niix=%s" % os.path.join(self.d, "dcm2niix"),
                "convert.rules=%s" % json.dumps(RULES)]
        sets += ["convert.%s=%s" % (k, json.dumps(v)) for k, v in conv.items()]
        return H.Settings(hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=sets))

    def test_validate_report(self):
        """validate: Deno with LD_LIBRARY_PATH cleared, the pinned validator, the report in paths.logDir."""
        deno = os.path.join(self.d, "deno")
        with open(deno, "w") as f:
            f.write('#!/bin/bash\necho "args: $*"; echo "LD=[${LD_LIBRARY_PATH-unset}] NO_COLOR=$NO_COLOR"\n'
                    'case $MODE in\n'
                    '  issues) echo "    [WARNING] README_FILE_SMALL x"; echo "    [ERROR] NOT_INCLUDED y"; '
                    'echo "    [ERROR] FILENAME_MISMATCH z"; echo "  Summary:"; exit 16 ;;\n'
                    '  crash) echo "Fatal process out of memory"; exit 133 ;;\n'
                    '  *) echo "This dataset appears to be BIDS compatible."; echo "  Summary:"; exit 0 ;;\n'
                    'esac\n')
        os.chmod(deno, 0o755)
        os.makedirs(os.path.join(self.d, "bids"))
        S = H.Settings(hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=[
            "paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids", "validate.deno=%s" % deno]))
        logs = os.path.join(self.d, "ase", "logs")
        old = dict(os.environ)
        try:
            os.environ.update(LD_LIBRARY_PATH="/old/matlab/lib", MODE="issues")
            os.environ.pop("SLURM_JOB_ID", None)
            out = []
            self.assertEqual(H.cmd_validate(S, log=out.append), 0)            # finished, with issues: done
            reports = glob.glob(os.path.join(logs, "bids_validation_*.txt"))
            self.assertEqual(len(reports), 1)
            text = open(reports[0]).read()
            self.assertIn("args: run -ERWN jsr:@bids/validator@3.1.1 %s" % os.path.join(self.d, "bids"), text)
            self.assertIn("LD=[unset] NO_COLOR=1", text)
            self.assertIn("Result: 2 kinds of error, 1 kinds of warning", text)
            self.assertIn("[ERROR] NOT_INCLUDED y", text)
            self.assertIn("Report: %s" % reports[0], out[-1])
            os.environ["MODE"] = "crash"
            time.sleep(1.1)                                                   # a new report name
            out = []
            self.assertEqual(H.cmd_validate(S, log=out.append), 1)            # did not finish: failed
            self.assertIn("did not finish (exit 133); on a login node", out[-1])
            os.environ.update(MODE="clean", SLURM_JOB_ID="1")
            time.sleep(1.1)
            out = []
            self.assertEqual(H.cmd_validate(S, log=out.append), 0)
            self.assertIn("Result: valid: no errors", out[-1])
            self.assertEqual(len(glob.glob(os.path.join(logs, "bids_validation_*.txt"))), 3)
        finally:
            os.environ.clear()
            os.environ.update(old)
        S2 = H.Settings(hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=[
            "paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids",
            "validate.deno=%s" % os.path.join(self.d, "nodeno")]))
        with self.assertRaisesRegex(H.ConvertError, "Deno not found"):
            H.cmd_validate(S2)

    def run_all(self):
        S = self.settings()
        H.write_dataset_files(S, log=lambda *a: None)
        recs = {sid: H.convert_session(S, sid, log=lambda *a: None) for sid in H.session_ids(S)}
        H.write_tables(S, log=lambda *a: None)
        return S, recs

    def test_session_ids_and_split(self):
        S = self.settings()
        self.assertEqual(H.session_ids(S), ["sa01_250101", "sa02_250202"])
        self.assertEqual(S.split_id("sa01_250101"), ("sa01", "250101"))
        self.assertIsNone(S.split_id("nounderscore"))

    def test_names_runs_and_ignore(self):
        S, recs = self.run_all()
        ses = os.path.join(S.bidsRoot, "sub-sa01", "ses-250101")
        got = sorted(os.path.relpath(os.path.join(dp, f), ses) for dp, _, fs in os.walk(ses) for f in fs)
        self.assertIn("anat/sub-sa01_ses-250101_rec-norm_T1w.nii.gz", got)
        self.assertNotIn("anat/sub-sa01_ses-250101_T1w.nii.gz", got)          # series 10: no rule matches
        rec = recs["sa01_250101"]
        bids = {o.get("dcm2niix"): o.get("bids", "").split("/")[-1] for e in rec["series"] for o in e["outputs"]}
        self.assertEqual(bids["20_ase"], "sub-sa01_ses-250101_acq-2e_run-1_echo-1_part-mag_ase.nii.gz")
        self.assertEqual(bids["1020_ase"], "")                       # split-off part of folder 020: not converted
        self.assertEqual(bids["22_ase"], "sub-sa01_ses-250101_acq-2e_run-2_echo-1_part-mag_ase.nii.gz")
        self.assertEqual(bids["40_ase"], "sub-sa01_ses-250101_acq-2e_run-3_echo-1_part-mag_ase.nii.gz")
        self.assertTrue(any("series 020 split into 2 outputs" in w for w in rec["warnings"]))
        frag = [o for e in rec["series"] for o in e["outputs"] if o.get("dcm2niix") == "1020_ase"][0]
        self.assertEqual(frag["status"], "not converted")
        self.assertNotIn("sub-sa01_ses-250101_acq-2e_run-4_echo-1_part-mag_ase.nii.gz", " ".join(got))
        # echoes share their acquisition's run: echo 2 belongs to run 2 (series 22-25), not run-1
        self.assertIn("ase/sub-sa01_ses-250101_acq-2e_run-2_echo-2_part-phase_ase.nii.gz", got)
        status = {e["folder"]: [o["status"] for o in e["outputs"]] for e in recs["sa01_250101"]["series"]}
        self.assertEqual(status["005"], ["ignored"])
        self.assertEqual(status["031"], ["not converted"])                      # no rule
        self.assertEqual(status["050"], ["not converted"])                      # unreadable
        reasons = {n["folder"]: n["reason"] for n in rec["notConverted"]}
        self.assertEqual(reasons["031"], "no rule matches")
        self.assertTrue(reasons["050"].startswith("unreadable by dcm2niix"))
        self.assertTrue(reasons["020"].startswith("split-off part (series 1020)"))
        self.assertNotIn("deleteme", status)
        with open(os.path.join(S.bidsRoot, ".bidsignore")) as f:
            self.assertEqual(f.read().split(), ["**/ase/"])

    def test_asl(self):
        S, recs = self.run_all()
        perf = os.path.join(S.bidsRoot, "sub-sa01", "ses-250101", "perf")
        stem = os.path.join(perf, "sub-sa01_ses-250101_acq-pcasl_dir-PA_asl")
        with open(stem + "_aslcontext.tsv") as f:
            types = f.read().split()[1:]
        self.assertEqual(types, ["label", "control"] * 4 + ["noRF", "noRF", "m0scan", "m0scan"])
        sc = H.read_json(stem + ".json")
        self.assertEqual(sc["TotalAcquiredPairs"], 4)
        self.assertEqual(sc["PostLabelingDelay"], [0.2] * 4 + [0.7] * 4 + [0, 0, 0, 0])
        self.assertEqual(sc["RepetitionTimePreparation"], 3.5)
        self.assertEqual(sc["UnconfirmedFields"], ["LabelingDuration"])
        self.assertEqual(sc["SourceSeries"], "030")
        w = " ".join(recs["sa01_250101"]["warnings"])
        self.assertIn("fewer than minVolumes", w)
        self.assertIn("short run: 4 pairs of the 5", w)
        self.assertEqual(recs["sa02_250202"]["warnings"], [])                 # 14 volumes: 5 pairs, complete

    def test_asl_layout_mismatch(self):
        types, problem = H.asl_context({"head": ["m0scan"], "repeat": ["label", "control"]}, 6)
        self.assertIsNone(types)
        self.assertIn("do not fit", problem)

    def test_record_skip_and_overwrite(self):
        S, recs = self.run_all()
        rec = os.path.join(S.bidsRoot, "sourcedata", "sub-sa01", "ses-250101", "convert.json")
        self.assertTrue(os.path.isfile(rec))
        self.assertTrue(os.path.islink(os.path.join(os.path.dirname(rec), "dicom")))
        self.assertEqual(recs["sa01_250101"]["stage"], "convert")
        self.assertIsNone(H.convert_session(S, "sa01_250101", log=lambda *a: None))    # skipped
        RULES_NO_T1 = dict(RULES)
        del RULES_NO_T1["t1"]
        S2 = H.Settings(hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=[
            "paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids",
            "convert.dicomDir=../raw/{id}/dcm", "convert.dcm2niix=%s" % os.path.join(self.d, "dcm2niix"),
            "convert.rules=%s" % json.dumps(RULES_NO_T1)]))
        H.convert_session(S2, "sa01_250101", overwrite=True, log=lambda *a: None)
        self.assertFalse(os.path.exists(os.path.join(S.bidsRoot, "sub-sa01", "ses-250101", "anat",
                                                     "sub-sa01_ses-250101_rec-norm_T1w.nii.gz")))

    def test_stale_scratch_cleared(self):
        S, _ = self.run_all()
        self.assertEqual([d for d in os.listdir(S.bidsRoot) if d.startswith(".convert_")], [])   # its own: removed
        stale = os.path.join(S.bidsRoot, ".convert_sa01_250101_killed")
        other = os.path.join(S.bidsRoot, ".convert_sb02_250102_running")
        for d in (stale, other):
            os.makedirs(os.path.join(d, "convert"))
        lines = []
        H.convert_session(S, "sa01_250101", overwrite=True, log=lines.append)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.isdir(other))                                  # another session's: left alone
        self.assertTrue(any("removed a scratch folder" in l and "_killed" in l for l in lines))

    def test_tables(self):
        S, _ = self.run_all()
        with open(os.path.join(S.bidsRoot, "participants.tsv")) as f:
            rows = [l.split("\t") for l in f.read().splitlines()]
        self.assertEqual(rows[0], ["participant_id", "sex", "group", "exclude"])
        self.assertEqual([r[0] for r in rows[1:]], ["sub-sa01", "sub-sa02"])          # sa09: no data
        self.assertEqual([r[-1] for r in rows[1:]], ["n/a", "commented out in the covariate table"])
        with open(os.path.join(S.bidsRoot, "sub-sa02", "sub-sa02_sessions.tsv")) as f:
            self.assertEqual(f.read().splitlines(), ["session_id\tage\tase_run", "ses-250202\t40\tn/a"])
        # a reason written into participants.tsv is kept when the tables are written again
        p = os.path.join(S.bidsRoot, "participants.tsv")
        with open(p) as f:
            t = f.read().replace("sub-sa01\t1\tctrl\tn/a", "sub-sa01\t1\tctrl\tmotion")
        with open(p, "w") as f:
            f.write(t)
        H.write_tables(S, log=lambda *a: None)
        with open(p) as f:
            rows = [l.split("\t") for l in f.read().splitlines()]
        self.assertEqual([r[-1] for r in rows[1:]], ["motion", "commented out in the covariate table"])

    def test_run_choice_and_sessions(self):
        S, _ = self.run_all()
        with open(os.path.join(self.d, "ase", "dl"), "w") as f:
            f.write("#subj ase\nsa01_250101 ase_022\n#sa01_250101 ase_040\n")
        sets = ["paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids",
                "convert.covTable=cov", "convert.seedList=dl", "ase.acquisition.echo1Col=2"]
        cfg = hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=sets)
        S.cfg = cfg
        quiet = lambda *a: None                                                    # noqa: E731
        H.write_tables(S, log=quiet)
        st = os.path.join(S.bidsRoot, "sub-sa01", "sub-sa01_sessions.tsv")
        self.assertEqual(open(st).read().splitlines()[1], "ses-250101\t30\tacq-2e_run-2")   # seeded
        label, files, how = hemoSessions.ase_run(cfg, "sub-sa01_ses-250101")
        self.assertEqual(label, "acq-2e_run-2")
        self.assertEqual([os.path.basename(f) for f in files],
                         ["sub-sa01_ses-250101_acq-2e_run-2_echo-1_part-mag_ase.nii.gz",
                          "sub-sa01_ses-250101_acq-2e_run-2_echo-2_part-mag_ase.nii.gz"])
        self.assertIn("ase_run in sub-sa01/sub-sa01_sessions.tsv", how)
        # a hand edit is kept; disagreeing with the seed list is a conflict that stops the tables
        with open(st, "w") as f:
            f.write("session_id\tage\tase_run\nses-250101\t30\tacq-2e_run-3\n")
        lines = []
        with self.assertRaises(H.ConvertError):
            H.write_tables(S, log=lines.append)
        self.assertTrue(any(l.startswith("CONFLICT: sub-sa01 ses-250101: ase_run is acq-2e_run-3") for l in lines))
        self.assertTrue(open(st).read().endswith("acq-2e_run-3\n"))
        with self.assertRaises(hemoSessions.SessionError) as e:                # run-3 has echo 1 only
            hemoSessions.ase_run(cfg, "sub-sa01_ses-250101")
        self.assertIn("no echo 2", str(e.exception))
        # no choice and several runs: stop, never guess
        with open(st, "w") as f:
            f.write("session_id\tage\tase_run\nses-250101\t30\tn/a\n")
        with self.assertRaises(hemoSessions.SessionError) as e:
            hemoSessions.ase_run(cfg, "sub-sa01_ses-250101")
        self.assertIn("3 ASE runs (acq-2e_run-1, acq-2e_run-2, acq-2e_run-3) and no choice", str(e.exception))
        with self.assertRaises(hemoSessions.SessionError):
            hemoSessions.ase_run(cfg, "sub-sa02_ses-250202")                     # no ASE at all
        # sessions, folders, covariates
        self.assertEqual(hemoSessions.session_ids(cfg), ["sub-sa01_ses-250101", "sub-sa02_ses-250202"])
        self.assertEqual(hemoSessions.session_dir(cfg, "sub-sa01_ses-250101"),
                         os.path.join(self.d, "ase", "sub-sa01", "ses-250101", "ase"))
        with self.assertRaises(hemoSessions.SessionError):
            hemoSessions.split_id("sa01_250101")
        out = os.path.join(self.d, "cov.txt")
        src = hemoSessions.covariate_table(cfg, out)
        self.assertEqual(open(out).read().splitlines(),
                         ["#subject sex group age", "sub-sa01_ses-250101 1 ctrl 30", "#sub-sa02_ses-250202 2 ctrl 40"])
        self.assertEqual(len(src), 3)                    # participants.tsv and two sessions.tsv, with MD5s

    def test_below_min_volumes_skip(self):
        rules = json.loads(json.dumps(RULES))
        rules["ase"].update(minVolumes=10, belowMinVolumes="skip")
        S = self.settings(rules=rules)
        H.write_dataset_files(S, log=lambda *a: None)
        lines = []
        rec = H.convert_session(S, "sa01_250101", log=lines.append)
        bids = {o.get("dcm2niix"): o.get("bids", "").split("/")[-1] for e in rec["series"] for o in e["outputs"]}
        self.assertEqual(bids["20_ase"], "")                                     # 3 volumes: not converted
        self.assertEqual(bids["22_ase"], "sub-sa01_ses-250101_acq-2e_run-1_echo-1_part-mag_ase.nii.gz")
        self.assertEqual(bids["40_ase"], "sub-sa01_ses-250101_acq-2e_run-2_echo-1_part-mag_ase.nii.gz")
        reasons = [n["reason"] for n in rec["notConverted"] if n["folder"] == "020"]
        self.assertTrue(any(r.startswith("3 volumes, fewer than minVolumes 10") for r in reasons), reasons)
        self.assertTrue(any("020    NOT CONVERTED: 3 volumes" in l for l in lines), lines)
        self.assertFalse(any("020" in w for w in rec["warnings"]))               # not a warning: not converted
        self.assertTrue(any("warning (converted, check)" in l and "minVolumes 14" in l for l in lines))  # pCASL: warn
        with self.assertRaises(H.ConvertError):
            H.check_rule("x", dict(rules["ase"], belowMinVolumes="drop"))
        with self.assertRaises(H.ConvertError):
            H.check_rule("x", dict(RULES["ase"], belowMinVolumes="skip"))       # needs minVolumes

    def test_bad_rules(self):
        with self.assertRaises(H.ConvertError):
            H.check_rule("x", {"match": {"SeriesDescription": "("}, "datatype": "anat", "suffix": "T1w"})
        with self.assertRaises(H.ConvertError):
            H.check_rule("x", {"match": {"A": "b"}, "datatype": "anat", "suffix": "T1w", "entities": {"run": "1"}})
        with self.assertRaises(H.ConvertError):
            H.check_rule("x", {"match": {"A": "b"}, "datatype": "perf", "suffix": "asl",
                               "aslcontext": {"repeat": ["tag"]}})


AX = [1, 0, 0, 0, 1, 0]           # ImageOrientationPatientDICOM: slice normal along z
SAG = [0, 1, 0, 0, 0, -1]         # normal along x
COR = [1, 0, 0, 0, 0, -1]         # normal along y
HEADER_RULES = {
    "ase": {"match": {"PulseSequenceDetails": "ep2d_ase", "ImageType": "^ORIGINAL\\\\PRIMARY\\\\"},
            "datatype": "ase", "suffix": "ase", "entities": {"echo": "{hemo:EchoIndex}", "part": "{hemo:ImageComponent}"}},
}


def ase_out(n, comp, echo, orient, thick, name="ignored by the rules"):
    """An ASE series as dcm2niix lists it: echo 1 without EchoNumber (as dcm2niix writes it)."""
    sc = {"SeriesDescription": name, "SeriesNumber": n, "PulseSequenceDetails": "%CustomerSeq%\\ep2d_ase_x",
          "ImageType": ["ORIGINAL", "PRIMARY", comp, "NONE", "MAGNITUDE" if comp == "M" else "PHASE"],
          "ImageOrientationPatientDICOM": orient, "SliceThickness": thick, "EchoTime": 0.06 + 0.03 * (echo - 1)}
    if echo > 1:
        sc["EchoNumber"] = echo
    return {"stem": "%d_ase" % n, "sidecar": sc, "nvol": 98}


class HeaderRulesTest(unittest.TestCase):
    """Rules on header fields only: the computed fields, runs without acquisition labels, scans.tsv columns."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hemoconvert_hdr_")
        fake = os.path.join(self.d, "dcm2niix")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        os.makedirs(os.path.join(self.d, "ase"))
        with open(os.path.join(self.d, "none.json"), "w") as f:
            f.write("{}")
        with open(os.path.join(self.d, "ase", "cov"), "w") as f:
            f.write("#subj age\nsb01_250101 30\nsb02_250202 40\n")
        # sb01: an axial 4.8 mm and a sagittal 3 mm ASE, the second one with the same series names as the first
        n = 10
        for orient, thick in ((AX, 4.8), (SAG, 3)):
            for echo, comp in ((1, "M"), (1, "P"), (2, "M"), (2, "P")):
                series(self.d, "sb01_250101", "%03d" % n, [ase_out(n, comp, echo, orient, thick, "same_name")])
                n += 1
        # sb02: one ASE only
        for i, (echo, comp) in enumerate(((1, "M"), (1, "P"), (2, "M"), (2, "P"))):
            series(self.d, "sb02_250202", "%03d" % (20 + i), [ase_out(20 + i, comp, echo, AX, 4.8)])

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def settings(self, extra=()):
        sets = ["paths.allSubjDir=%s" % os.path.join(self.d, "ase"), "paths.bidsRoot=../bids",
                "convert.covTable=cov", "convert.dicomDir=../raw/{id}/dcm",
                "convert.dcm2niix=%s" % os.path.join(self.d, "dcm2niix"),
                "convert.rules=%s" % json.dumps(HEADER_RULES)] + list(extra)
        return H.Settings(hemoConfig.load(config=os.path.join(self.d, "none.json"), sets=sets))

    def test_derived_fields(self):
        d = H.derived_fields
        self.assertEqual(d({"ImageOrientationPatientDICOM": AX})["hemo:SliceOrientation"], "axial")
        self.assertEqual(d({"ImageOrientationPatientDICOM": SAG})["hemo:SliceOrientation"], "sagittal")
        self.assertEqual(d({"ImageOrientationPatientDICOM": COR})["hemo:SliceOrientation"], "coronal")
        # oblique: the closest axis wins (an axial slab tilted by 20 degrees)
        self.assertEqual(d({"ImageOrientationPatientDICOM": [1, 0, 0, 0, 0.94, -0.34]})["hemo:SliceOrientation"], "axial")
        self.assertNotIn("hemo:SliceOrientation", d({}))
        self.assertEqual(d({"ImageType": ["ORIGINAL", "PRIMARY", "M", "NONE"]})["hemo:ImageComponent"], "mag")
        self.assertEqual(d({"ImageType": ["ORIGINAL", "PRIMARY", "P", "NONE", "PHASE"]})["hemo:ImageComponent"], "phase")
        self.assertEqual(d({"ImageType": "ORIGINAL\\PRIMARY\\OTHER"}).get("hemo:ImageComponent"), None)
        # phase encoding in the head: real orientations (mdh211's pCASL field maps, its sagittal ASE)
        fm = [0.99955, 0.0238467, -0.0181715, -0.0226829, 0.997833, 0.061762]
        self.assertEqual(d({"ImageOrientationPatientDICOM": fm, "PhaseEncodingDirection": "j"})["hemo:PhaseEncodingAnatomical"], "PA")
        self.assertEqual(d({"ImageOrientationPatientDICOM": fm, "PhaseEncodingDirection": "j-"})["hemo:PhaseEncodingAnatomical"], "AP")
        sag = [-0.0167622, 0.971832, -0.235077, -0.0562197, -0.235654, -0.97021]
        self.assertEqual(d({"ImageOrientationPatientDICOM": sag, "PhaseEncodingDirection": "i"})["hemo:PhaseEncodingAnatomical"], "AP")
        self.assertEqual(d({"ImageOrientationPatientDICOM": AX, "PhaseEncodingDirection": "i"})["hemo:PhaseEncodingAnatomical"], "RL")
        self.assertNotIn("hemo:PhaseEncodingAnatomical", d({"ImageOrientationPatientDICOM": AX}))
        self.assertEqual(d({})["hemo:EchoIndex"], 1)
        self.assertEqual(d({"EchoNumber": 3})["hemo:EchoIndex"], 3)
        # a sidecar field of the same name wins over a computed one
        self.assertEqual(H.header_values({"hemo:EchoIndex": 7})["hemo:EchoIndex"], 7)

    def test_match_conditions(self):
        c = lambda cond, v: H.condition_holds(cond, v)[0]                        # noqa: E731
        it = ["ORIGINAL", "PRIMARY", "M", "NONE"]
        self.assertTrue(c(["ORIGINAL", "PRIMARY", "M"], it))                      # list: the values start so
        self.assertFalse(c(["ORIGINAL", "PRIMARY", "OTHER"], it))
        self.assertFalse(c(["PRIMARY"], it))
        self.assertTrue(c({"has": "MP"}, "SK\\SP\\MP"))                          # text joined by \ counts too
        self.assertFalse(c({"has": "MP"}, "SK\\SP\\MPX"))                        # whole values only
        self.assertTrue(c({"has": ["ND", "NORM"]}, ["ORIGINAL", "NORM", "ND"]))
        self.assertTrue(c({"is": ["GR", "IR"]}, "GR\\IR"))
        self.assertFalse(c({"is": "GR"}, "GR\\IR"))
        self.assertTrue(c({"is": 2}, 2))
        self.assertTrue(c("ep2d_ase", "%CustomerSeq%\\ep2d_ase_vtzRG"))         # text: a regular expression
        for bad in ([], {"is": 1, "has": 2}, {"like": "x"}, "(", 3):
            self.assertIsNotNone(H.check_condition(bad), bad)
        with self.assertRaises(H.ConvertError):
            H.check_rule("r", {"match": {"ImageType": {"like": "M"}}, "ignore": True})

    def test_runs_without_labels_and_scans_table(self):
        S = self.settings(["convert.scansColumns=%s" % json.dumps(["hemo:SliceOrientation", "SliceThickness", "hemo:EchoIndex",
                                                                   "hemo:ImageComponent", "NoSuchField"])])
        H.write_dataset_files(S, log=lambda *a: None)
        for sid in H.session_ids(S):
            H.convert_session(S, sid, log=lambda *a: None)
        quiet = lambda *a: None                                                    # noqa: E731
        H.write_tables(S, log=quiet)
        ses = os.path.join(S.bidsRoot, "sub-sb01", "ses-250101")
        got = sorted(os.listdir(os.path.join(ses, "ase")))
        self.assertIn("sub-sb01_ses-250101_run-1_echo-1_part-mag_ase.nii.gz", got)
        self.assertIn("sub-sb01_ses-250101_run-2_echo-2_part-phase_ase.nii.gz", got)
        self.assertEqual(len([g for g in got if g.endswith(".nii.gz")]), 8)
        with open(os.path.join(ses, "sub-sb01_ses-250101_scans.tsv")) as f:
            rows = [l.rstrip("\n").split("\t") for l in f]
        self.assertEqual(rows[0], ["filename", "source_series", "source_description", "hemo:SliceOrientation",
                                   "SliceThickness", "hemo:EchoIndex", "hemo:ImageComponent", "NoSuchField"])
        byname = {r[0]: r for r in rows[1:]}
        self.assertEqual(byname["ase/sub-sb01_ses-250101_run-1_echo-1_part-mag_ase.nii.gz"][3:],
                         ["axial", "4.8", "1", "mag", "n/a"])
        self.assertEqual(byname["ase/sub-sb01_ses-250101_run-2_echo-2_part-phase_ase.nii.gz"][3:],
                         ["sagittal", "3", "2", "phase", "n/a"])
        doc = json.load(open(os.path.join(ses, "sub-sb01_ses-250101_scans.json")))
        self.assertTrue(doc["hemo:SliceOrientation"]["Description"].startswith("Computed from the header"))
        self.assertIn("JSON sidecar", doc["SliceThickness"]["Description"])
        rec = json.load(open(os.path.join(S.bidsRoot, "sourcedata", "sub-sb01", "ses-250101", "convert.json")))
        self.assertIn("sub-sb01/ses-250101/sub-sb01_ses-250101_scans.json", [f["file"] for f in rec["files"]])
        # a session's only run: no run entity in the names, run-1 as its label
        self.assertIn("sub-sb02_ses-250202_echo-1_part-mag_ase.nii.gz",
                      os.listdir(os.path.join(S.bidsRoot, "sub-sb02", "ses-250202", "ase")))
        cfg = S.cfg
        label, files, how = hemoSessions.ase_run(cfg, "sub-sb02_ses-250202")
        self.assertEqual(label, "run-1")
        self.assertIn("the session's only ASE run", how)
        self.assertEqual(len(files), 2)
        with self.assertRaises(hemoSessions.SessionError) as e:
            hemoSessions.ase_run(cfg, "sub-sb01_ses-250101")
        self.assertIn("2 ASE runs (run-1, run-2) and no choice", str(e.exception))
        # a value naming a run the session no longer has (an old label after reconversion) is replaced, and said
        st = os.path.join(S.bidsRoot, "sub-sb02", "sub-sb02_sessions.tsv")
        with open(st, "w") as f:
            f.write("session_id\tage\tase_run\nses-250202\t40\tacq-2e\n")
        lines = []
        H.write_tables(S, log=lines.append)
        self.assertTrue(any("ase_run acq-2e is not one of the session's ASE runs (run-1" in l for l in lines))
        self.assertTrue(open(st).read().endswith("\tn/a\n"))
        self.assertEqual(hemoSessions.ase_run(cfg, "sub-sb02_ses-250202")[0], "run-1")


if __name__ == "__main__":
    unittest.main()
