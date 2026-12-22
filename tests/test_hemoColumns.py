"""Tests for lib/hemoColumns.py: the column dictionaries of a group run."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hemoColumns as C  # noqa: E402


class ColumnsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hemocols_")
        self.run = os.path.join(self.d, "run")
        os.makedirs(os.path.join(self.run, "tables"))
        self.bids = os.path.join(self.d, "bids")
        os.makedirs(self.bids)
        with open(os.path.join(self.bids, "participants.json"), "w") as f:
            json.dump({"sex": {"Description": "sex at birth", "Levels": {"1": "male", "2": "female"}}}, f)
        with open(os.path.join(self.bids, "sessions.json"), "w") as f:
            json.dump({"age": {"Description": "age at the session", "Units": "years"}}, f)
        cov = os.path.join(self.run, "covariates.txt")
        with open(cov, "w") as f:
            f.write("#subject sex age group\n")
        man = {
            "covTable": cov,
            "settings": {"stats": ["OEF", "ncrc.bER_z", "ratio"], "covariates": ["age", "sex"],
                         "categorical": ["sex"], "regionalCovariates": ["ncrc.bER_z"], "minVox": 10,
                         "tableName": "ase_fit_results_ROI_Stats.csv"},
            "derived": {"name": "ratio", "expr": "fit.OEF fit.R2P /", "doc": "OEF over R2'",
                        "inputs": [{"name": "fit.OEF", "meaning": "the ROI fit", "sourceDoc": ""}]},
            "wideTable": {"columns": {"name": "nVox", "source": "", "column": "nVox_kept"},
                          "regionFlags": {"name": "aPriori", "patterns": ["Left-*"], "file": "/x/aPriori.txt"},
                          "rename": {"from": "roi", "to": "region"},
                          "labelCode": {"name": "code", "luts": ["/x/lut.txt"], "regions": [], "codes": []},
                          "recode": {"column": "sex", "pairs": [{"from": "1", "to": "M"}, {"from": "2", "to": "F"}]}},
        }
        with open(os.path.join(self.run, "group_manifest.json"), "w") as f:
            json.dump(man, f)
        self.cfg = {"paths": {"bidsRoot": self.bids},
                    "regional": {"sources": {"ncrc": {"doc": "coupling maps", "measures": {"bER_z": "x", "HR_z": "y"}}}}}
        self.tables = {
            "group_ROI_wide": "subject,region,code,sex,age,group,OEF,OEF_med,ncrc_bER_z,ncrc_HR_z_nFinite,ratio,nVox,aPriori,mystery",
            "group_ROI_long": "subject,roi,stat,value,nVox,ncrc_bER_z,age,sex,group,inSubset",
            "group_ROI_Stats": "Row,OEF_n,OEF_adjMean,OEF_age_beta,OEF_sex_2_q,OEF_ncrc_bER_z_t,ratio_mean,ncrc_bER_z_age_p",
            "group_subjects": "subject,included,reason,runDir,ncrcTable,sex,age,group",
        }
        for n, h in self.tables.items():
            with open(os.path.join(self.run, "tables", n + ".csv"), "w") as f:
                f.write(h + "\n")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def read(self, n):
        with open(os.path.join(self.run, "tables", n + ".json")) as f:
            return json.load(f)

    def test_describe(self):
        C.describe(self.run, self.cfg)
        for n, h in self.tables.items():                      # every column, in the table's order
            self.assertEqual(list(self.read(n)), h.split(","))
        w = self.read("group_ROI_wide")
        self.assertIn("[renamed from roi]", w["region"]["Description"])
        self.assertEqual(w["sex"]["Levels"], {"M": "1 in the covariate table", "F": "2 in the covariate table"})
        self.assertIn("sex at birth", w["sex"]["Description"])                # from participants.json
        self.assertEqual(w["age"]["Units"], "years")                          # from sessions.json
        self.assertIn("column group of the covariate table", w["group"]["Description"])
        self.assertIn("median", w["OEF_med"]["Description"])
        self.assertIn("coupling maps", w["ncrc_bER_z"]["Origin"])
        self.assertEqual(w["ncrc_HR_z_nFinite"]["Units"], "voxels")
        self.assertIn("fit.OEF fit.R2P /", w["ratio"]["Description"])
        self.assertIn("nVox_kept", w["nVox"]["Description"])
        self.assertEqual(w["aPriori"]["Levels"]["1"], "in the list")
        self.assertIn("/x/lut.txt", w["code"]["Description"])
        self.assertEqual(w["mystery"], {"Description": ""})                   # unknown: empty, and noted
        L = self.read("group_ROI_long")
        self.assertIn("regional covariate", L["ncrc_bER_z"]["Description"])
        self.assertIn("minVox (10)", L["nVox"]["Description"])
        S = self.read("group_ROI_Stats")
        self.assertIn("centred", S["OEF_age_beta"]["Description"])
        self.assertIn("sex level 2", S["OEF_sex_2_q"]["Description"])
        self.assertIn("FDR", S["OEF_sex_2_q"]["Description"])
        self.assertIn("regional covariate ncrc_bER_z", S["OEF_ncrc_bER_z_t"]["Description"])
        self.assertTrue(S["ratio_mean"]["Description"].startswith("ratio:"))
        self.assertTrue(S["ncrc_bER_z_age_p"]["Description"].startswith("ncrc_bER_z: p value"))
        self.assertIn("ncrc", self.read("group_subjects")["ncrcTable"]["Description"])

    def test_given_covariate_table(self):
        # --covTable: no BIDS descriptions, the table's own columns
        with open(os.path.join(self.run, "group_manifest.json")) as f:
            man = json.load(f)
        other = os.path.join(self.d, "cov_table")
        with open(other, "w") as f:
            f.write("subject,sex,age,group\n")
        man["covTable"] = other
        with open(os.path.join(self.run, "group_manifest.json"), "w") as f:
            json.dump(man, f)
        C.describe(self.run, self.cfg)
        w = self.read("group_ROI_wide")
        self.assertNotIn("sex at birth", w["sex"]["Description"])
        self.assertEqual(w["age"]["Origin"], "covariate table " + other)


if __name__ == "__main__":
    unittest.main()
