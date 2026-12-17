"""Tests of lib/aseWideTable.py (group.wideTable). Run: python3 -m unittest tests.test_aseWideTable"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import aseWideTable as W  # noqa: E402


class WideTableTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="widetable_test_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_empty(self):
        self.assertEqual(W.resolve({}, self.d), {"columns": [], "regionFlags": [], "recode": [], "rename": []})

    def test_resolve(self):
        with open(os.path.join(self.d, "apriori.txt"), "w") as f:
            f.write("# regions of interest\nPons\n\nctx-*-precuneus   # both hemispheres\n")
        r = W.resolve({"columns": {"nVox": "nVox_kept", "totalVox": "nVox", "ncrcVox": "ncrc.nVox"},
                       "regionFlags": {"aPriori": "apriori.txt", "deep": ["Left-Thalamus"]},
                       "recode": {"sex": {"1": "M", "2": "F"}}, "rename": {"roi": "region"}}, self.d)
        self.assertEqual(r["columns"], [{"name": "nVox", "source": "", "column": "nVox_kept"},
                                        {"name": "totalVox", "source": "", "column": "nVox"},
                                        {"name": "ncrcVox", "source": "ncrc", "column": "nVox"}])
        self.assertEqual(r["regionFlags"][0]["patterns"], ["Pons", "ctx-*-precuneus"])
        self.assertEqual(r["regionFlags"][0]["file"], os.path.join(self.d, "apriori.txt"))
        self.assertEqual(r["regionFlags"][1], {"name": "deep", "patterns": ["Left-Thalamus"], "file": ""})
        self.assertEqual(r["rename"], [{"from": "roi", "to": "region"}])
        self.assertEqual(r["recode"], [{"column": "sex", "pairs": [{"from": "1", "to": "M"}, {"from": "2", "to": "F"}]}])

    def test_errors(self):
        for spec in ({"fitColumns": {}}, {"columns": {"1bad": "nVox"}}, {"columns": {"a": ""}},
                     {"columns": {"a": "nc_rc.nVox"}}, {"columns": {"a": "nVox"}, "regionFlags": {"A": ["Pons"]}},
                     {"regionFlags": {"a": "missing.txt"}}, {"regionFlags": {"a": []}}, {"recode": {"sex": {}}}, {"rename": {"roi": "1x"}},
                     {"rename": {"roi": "region", "Roi": "Region"}}):
            with self.assertRaises(W.WideTableError, msg=str(spec)):
                W.resolve(spec, self.d)


if __name__ == "__main__":
    unittest.main()
