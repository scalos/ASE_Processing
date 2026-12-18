#!/usr/bin/env python3
"""Tests for the settings loader (lib/hemoConfig.py) and its bash wrapper (lib/hemoConfigLib.sh).
Run: python3 -m unittest Tests.test_hemoConfig"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import hemoConfig as C  # noqa: E402

BASH = shutil.which("bash")


class TestLoader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aseconfig_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def study(self, d):
        p = os.path.join(self.tmp, "study.json")
        with open(p, "w") as f:
            json.dump(d, f)
        return p

    def test_schema_defaults_and_study(self):
        c = C.load(self.study({"paths": {"allSubjDir": "/data/ase"}, "ase": {"preproc": {"motionQC": True}}}))
        self.assertEqual(c["paths"]["allSubjDir"], "/data/ase")
        self.assertTrue(c["ase"]["preproc"]["motionQC"])
        self.assertEqual(c["ase"]["files"]["aseSubjDir"], "ase")                 # schema default
        self.assertEqual(c["ase"]["fit"]["quality"]["snr_min"], 10)              # nested default
        self.assertEqual(c["paths"]["logDir"], "/data/ase/logs")                 # relative to allSubjDir
        c = C.load(self.study({"paths": {"allSubjDir": "/data/ase"}, "convert": {"seedList": "../dl"}}))
        self.assertEqual(c["convert"]["seedList"], "/data/ase/../dl")            # any section's base key
        self.assertEqual(c["_resolved"]["study"], os.path.join(self.tmp, "study.json"))

    def test_every_schema_key_has_type_and_doc(self):
        S = C.schema()
        for sec, sd in S["sections"].items():
            for key, spec in sd["keys"].items():
                specs = spec["keys"].items() if spec["type"] == "object" and "keys" in spec else [(key, spec)]
                for k, sp in specs:
                    self.assertIn(sp["type"], ("string", "path", "pathlist", "int", "number", "bool", "list")
                                  + (("object",) if "keys" not in spec else ()), k)   # a map: object, no keys
                    self.assertTrue(sp.get("doc"), k)
                    self.assertTrue("default" in sp or sp.get("required"), k)
                    if "default" in sp and sp["default"] is not None:
                        C._check(k, sp, sp["default"])                          # defaults fit their own type

    def test_map_setting(self):
        # regional.sources: named entries, merged by name; --set adds or replaces one entry
        c = C.load(self.study({"paths": {"allSubjDir": "/d"},
                               "regional": {"sources": {"a": {"measures": {"x": "p"}, "labels": ["l"]}}}}),
                   ["regional.sources.b={\"measures\": {\"y\": \"q\"}, \"labels\": \"m\"}"])
        self.assertEqual(sorted(c["regional"]["sources"]), ["a", "b"])
        self.assertEqual(c["regional"]["sources"]["b"]["measures"], {"y": "q"})
        self.assertEqual(C.load(self.study({"paths": {"allSubjDir": "/d"}}))["regional"]["sources"], {})
        with self.assertRaises(C.ConfigError):
            C.load(self.study({"paths": {"allSubjDir": "/d"}, "regional": {"sources": ["a"]}}))

    def test_shell_sections_have_unique_names(self):
        S = C.schema()
        seen = set()
        for sec in C.SHELL_SECTIONS:
            for key in S["sections"][sec]["keys"]:
                self.assertNotIn(key, seen, key)
                seen.add(key)

    def test_errors(self):
        base = {"paths": {"allSubjDir": "/d"}}
        for bad, msg in ((dict(base, ase={"preproc": {"motionThreshHig": 1}}), "unknown key ase.preproc.motionThreshHig"),
                         (dict(base, pipeline={}), "unknown section"),
                         (dict(base, ase={"nosuch": {}}), "unknown section 'ase.nosuch'"),
                         (dict(base, fit={}), "unknown section 'fit' (did you mean ase.fit?)"),
                         (dict(base, ase={"preproc": {"motionMode": "foo"}}), "must be one of"),
                         (dict(base, ase={"preproc": {"registerDof": "12"}}), "must be int"),
                         (dict(base, ase={"fit": {"quality": {"snr_mn": 3}}}), "unknown key ase.fit.quality.snr_mn"),
                         ({"paths": {}}, "paths.allSubjDir is required")):
            with self.assertRaises(C.ConfigError) as e:
                C.load(self.study(bad))
            self.assertIn(msg, str(e.exception))

    def test_sets(self):
        p = self.study({"paths": {"allSubjDir": "/d"}})
        c = C.load(p, ["motionQC=true", "ase.preproc.registerDof=9", "ase.fit.quality.snr_min=5", "baseFrame=3",
                       'ase.fit.quality={"csf_max":0.3}', "covariates=[\"age\",\"sex\"]",
                       "anatomy.xventName=anat/x.nii.gz"])
        self.assertTrue(c["ase"]["preproc"]["motionQC"])
        self.assertEqual(c["ase"]["preproc"]["registerDof"], 9)
        self.assertEqual(c["ase"]["fit"]["quality"]["snr_min"], 5)
        self.assertEqual(c["ase"]["fit"]["quality"]["csf_max"], 0.3)
        self.assertEqual(c["ase"]["fit"]["quality"]["useSNR"], True)              # rest of the block kept
        self.assertEqual(c["ase"]["preproc"]["baseFrame"], "3")                   # text key stays text
        self.assertEqual(c["group"]["covariates"], ["age", "sex"])
        self.assertEqual(c["anatomy"]["xventName"], "anat/x.nii.gz")
        for bad in ("nosuch=1", "fit.Hct=0.4", "ase.Hct=0.4", "ase.fit.nosuch=1"):
            with self.assertRaises(C.ConfigError, msg=bad):
                C.load(p, [bad])

    def test_session_files_and_dirs(self):
        c = C.load(self.study({"paths": {"allSubjDir": "/d"}}))
        f = C.session_files(c)
        self.assertEqual(f["segNames_grid"][0], "anat_ase/anat_fs_aparc_aseg_ase.nii.gz")
        self.assertEqual(C.session_dirs(c), ["raw", "preproc", "motion_qc", "anat", "anat_ase"])
        self.assertEqual(c["_sessionFiles"]["rawNii"], ["raw/ase_%SERIES%.nii.gz"])
        c = C.load(self.study({"paths": {"allSubjDir": "/d"}, "ase": {"files": {"aseGridDir": ""}}}))
        self.assertEqual(C.grid_name(c, "anat/x.nii.gz"), "anat/x_ase.nii.gz")
        self.assertIn("sessionDirs=('raw' 'preproc'", C.shell(c))

    def test_auto_names(self):
        c = C.load(self.study({"paths": {"allSubjDir": "/d"}}))
        a = c["anatomy"]
        self.assertEqual(a["segNames"], "anat/anat_fs_aparc_aseg.nii.gz,anat/anat_fs_wmparc.nii.gz,anat/anat_fs_bstem.nii.gz")
        self.assertEqual(a["regBaseName"], "anat/anat_fs_brain.nii.gz")
        self.assertEqual(a["qualityMaskNames"], "anat/anat_fs_xvent_mask.nii.gz")
        self.assertEqual(a["brainMaskSource"], "anat/anat_fs_brainmask.nii.gz")
        with self.assertRaises(C.ConfigError):                                  # the AFNI route is gone
            C.load(self.study({"paths": {"allSubjDir": "/d"}, "anatomy": {"anatSource": "afni"}}))
        c = C.load(self.study({"paths": {"allSubjDir": "/d"}, "anatomy": {"segNames": ""}}))
        self.assertEqual(c["anatomy"]["segNames"], "")                            # explicit: no ROI stats

    def test_merged_file_reloads_unchanged(self):
        c = C.load(self.study({"paths": {"allSubjDir": "/d", "segLUTs": "a.txt,/x/b.txt"}}))
        self.assertEqual(c["paths"]["segLUTs"], "/d/a.txt,/x/b.txt")
        merged = os.path.join(self.tmp, "merged.json")
        with open(merged, "w") as f:
            json.dump(c, f)
        c2 = C.load(merged)                            # a merged file is a valid study file
        for sec in C.SHELL_SECTIONS + ("ase.fit", "slurm"):
            self.assertEqual(C.section(c, sec), C.section(c2, sec), sec)

    def test_cli_get_and_errors(self):
        p = self.study({"paths": {"allSubjDir": "/d"}})
        r = subprocess.run([sys.executable, os.path.join(REPO, "lib", "hemoConfig.py"), "get",
                            "ase.fit.physBd_R2", "--config", p], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "0,Inf")
        r = subprocess.run([sys.executable, os.path.join(REPO, "lib", "hemoConfig.py"), "get",
                            "paths.x", "--config", p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("Config error", r.stderr)


@unittest.skipIf(BASH is None, "no bash")
class TestBashWrapper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aseconfig_sh_")
        self.study = os.path.join(self.tmp, "study.json")
        with open(self.study, "w") as f:
            json.dump({"paths": {"allSubjDir": "/d"}, "ase": {"files": {"outPref": "it's"}}}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, body):
        script = 'set -u\nsource "%s/lib/hemoConfigLib.sh"\n%s\n' % (REPO, body)
        return subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                              env=dict(os.environ, HEMO_CONFIG=self.study))

    def test_load_flags_and_quoting(self):
        r = self.sh('ase_config_load "allSubjDir outPath:groupStatsDir" --allSubjDir /e --outPath /g --other x '
                    '--set motionQC=true\n'
                    'echo "$allSubjDir|$groupStatsDir|$logDir|$motionQC|$outPref|${stats[*]}|$slurm_asePreprocess_cpus|$configStudy"\n'
                    'echo "${configArgs[*]}"')
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "/e|/g|/e/logs|true|it's|OEF R2P vCBV|4|" + self.study)
        self.assertEqual(out[1], "--set allSubjDir=/e --set groupStatsDir=/g --set motionQC=true")

    def test_config_error_exits(self):
        r = self.sh('ase_config_load "" --set motionMode=foo\necho reached')
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("reached", r.stdout)
        self.assertIn("must be one of", r.stderr)


if __name__ == "__main__":
    unittest.main()
