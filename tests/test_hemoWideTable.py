"""Tests of lib/hemoWideTable.py (group.wideTable). Run: python3 -m unittest tests.test_hemoWideTable"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hemoWideTable as W  # noqa: E402


class WideTableTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="widetable_test_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_empty(self):
        self.assertEqual(W.resolve({}, self.d), {"columns": [], "regionFlags": [], "recode": [], "rename": [],
                                                 "labelCode": [], "dropRegions": {"patterns": [], "file": ""},
                                                 "order": []})

    def test_label_code_and_drop(self):
        a, b = os.path.join(self.d, "a.txt"), os.path.join(self.d, "b.csv")
        with open(a, "w") as f:
            f.write("# a LUT\n10\tLeft-Thalamus-Proper\n16  Brain-Stem  119 159 176 0\n")
        with open(b, "w") as f:
            f.write("code,name\n174,Pons\n16,Brain-Stem\n")
        with open(os.path.join(self.d, "drop.txt"), "w") as f:
            f.write("16 Brain-Stem   # sub-parcellated\n")
        r = W.resolve({"labelCode": "code", "dropRegions": "drop.txt"}, self.d, [a, b])
        self.assertEqual(r["labelCode"], [{"name": "code", "luts": [a, b],
                                           "regions": ["Left-Thalamus-Proper", "Brain-Stem", "Pons"],
                                           "codes": [10, 16, 174]}])
        self.assertEqual(r["dropRegions"], {"patterns": ["Brain-Stem"], "file": os.path.join(self.d, "drop.txt")})
        self.assertEqual(W.resolve({"dropRegions": ["Brain-Stem"]}, self.d)["dropRegions"]["patterns"], ["Brain-Stem"])
        with open(b, "a") as f:
            f.write("17,Pons\n")
        for spec, luts in (({"labelCode": "code"}, [a, b]), ({"labelCode": "code"}, []),
                           ({"labelCode": "code"}, [os.path.join(self.d, "none.txt")]),
                           ({"labelCode": "code", "columns": {"Code": "nVox"}}, [a]), ({"labelCode": 3}, [a]),
                           ({"dropRegions": "none.txt"}, []), ({"dropRegions": [""]}, [])):
            with self.assertRaises(W.WideTableError, msg=str(spec)):
                W.resolve(spec, self.d, luts)

    def lut(self):
        p = os.path.join(self.d, "lut.txt")
        with open(p, "w") as f:
            f.write("16 Brain-Stem\n174 Pons\n1025 ctx-lh-precuneus\n2025 ctx-rh-precuneus\n")
        return p

    def test_resolve(self):
        with open(os.path.join(self.d, "apriori.txt"), "w") as f:
            f.write("# regions of interest\n174   Pons\n\n1025\tctx-lh-precuneus   # left\n")
        r = W.resolve({"columns": {"nVox": "nVox_kept", "totalVox": "nVox", "ncrcVox": "ncrc.nVox"},
                       "regionFlags": {"aPriori": "apriori.txt", "deep": ["Left-Thalamus"]},
                       "recode": {"sex": {"1": "M", "2": "F"}}, "rename": {"roi": "region"}}, self.d, [self.lut()])
        self.assertEqual(r["columns"], [{"name": "nVox", "source": "", "column": "nVox_kept"},
                                        {"name": "totalVox", "source": "", "column": "nVox"},
                                        {"name": "ncrcVox", "source": "ncrc", "column": "nVox"}])
        self.assertEqual(r["regionFlags"][0]["patterns"], ["Pons", "ctx-lh-precuneus"])
        self.assertEqual(r["regionFlags"][0]["file"], os.path.join(self.d, "apriori.txt"))
        self.assertEqual(r["regionFlags"][1], {"name": "deep", "patterns": ["Left-Thalamus"], "file": ""})
        self.assertEqual(r["rename"], [{"from": "roi", "to": "region"}])
        self.assertEqual(r["recode"], [{"column": "sex", "pairs": [{"from": "1", "to": "M"}, {"from": "2", "to": "F"}]}])

    def test_region_file_checked(self):
        lut = self.lut()
        for text, msg in (("Pons\n", "give <code> <name>"), ("174 Pons extra\n", "give <code> <name>"),
                          ("Pons 174\n", "give <code> <name>"), ("175 Pons\n", "Pons is 174 in the LUT, not 175"),
                          ("174 Pons\n9 Nowhere\n", "line 2: Nowhere is not in the LUT"), ("# only comments\n", "no regions")):
            with open(os.path.join(self.d, "r.txt"), "w") as f:
                f.write(text)
            with self.assertRaisesRegex(W.WideTableError, msg):
                W.resolve({"regionFlags": {"a": "r.txt"}}, self.d, [lut])
        with open(os.path.join(self.d, "r.txt"), "w") as f:
            f.write("174 Pons\n")
        with self.assertRaisesRegex(W.WideTableError, "segLUTs is empty"):
            W.resolve({"regionFlags": {"a": "r.txt"}}, self.d, [])
        self.assertEqual(W.resolve({"regionFlags": {"a": ["ctx-*"]}}, self.d)["regionFlags"][0]["patterns"], ["ctx-*"])

    def test_codes_in_lists(self):
        lut = self.lut()
        r = W.resolve({"dropRegions": [16, "174", "ctx-*"], "regionFlags": {"a": [1025]}}, self.d, [lut])
        self.assertEqual(r["dropRegions"]["patterns"], ["Brain-Stem", "Pons", "ctx-*"])
        self.assertEqual(r["regionFlags"][0]["patterns"], ["ctx-lh-precuneus"])
        for spec, luts in (({"dropRegions": [99]}, [lut]), ({"dropRegions": [16]}, []), ({"dropRegions": [True]}, [lut])):
            with self.assertRaises(W.WideTableError, msg=str(spec)):
                W.resolve(spec, self.d, luts)

    def test_order(self):
        r = W.resolve({"order": ["subject", "*", "aPriori"]}, self.d)
        self.assertEqual(r["order"], ["subject", "*", "aPriori"])
        self.assertEqual(W.resolve({}, self.d)["order"], [])
        for bad in ("subject", ["a b"], ["x", "X"], [1]):
            with self.assertRaises(W.WideTableError):
                W.resolve({"order": bad}, self.d)

    def test_errors(self):
        for spec in ({"fitColumns": {}}, {"columns": {"1bad": "nVox"}}, {"columns": {"a": ""}},
                     {"columns": {"a": "nc_rc.nVox"}}, {"columns": {"a": "nVox"}, "regionFlags": {"A": ["Pons"]}},
                     {"regionFlags": {"a": "missing.txt"}}, {"regionFlags": {"a": []}}, {"recode": {"sex": {}}}, {"rename": {"roi": "1x"}},
                     {"rename": {"roi": "region", "Roi": "Region"}}):
            with self.assertRaises(W.WideTableError, msg=str(spec)):
                W.resolve(spec, self.d)


if __name__ == "__main__":
    unittest.main()
