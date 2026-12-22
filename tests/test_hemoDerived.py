#!/usr/bin/env python3
"""Tests for derived measures (lib/hemoDerived.py): the expression grammar, name checks and the definitions
handed to MATLAB (hemoGroupROIStats evaluates them; tests/test_groupROIStats.m).
Run: python3 -m unittest tests.test_hemoDerived"""
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import hemoConfig  # noqa: E402
import hemoDerived as D  # noqa: E402


def rpn(code, env):
    """Evaluate the postfix code as MATLAB does, for checking the order."""
    st = []
    for t in code:
        if t.startswith("$"):
            st.append(env[int(t[1:]) - 1])
        elif t == "neg":
            st.append(-st.pop())
        elif t in "+-*/^":
            b, a = st.pop(), st.pop()
            st.append({"+": a + b, "-": a - b, "*": a * b, "/": a / b, "^": a ** b}[t])
        else:
            st.append(float(t))
    assert len(st) == 1
    return st[0]


class TestExpressions(unittest.TestCase):
    def val(self, expr, **env):
        pf = D.postfix(expr)
        names = []
        code = []
        for kind, tok in pf:
            if kind == "name":
                if tok not in names:
                    names.append(tok)
                code.append("$%d" % (names.index(tok) + 1))
            else:
                code.append(tok)
        return rpn(code, [env[n.replace(".", "_")] for n in names])

    def test_precedence(self):
        self.assertAlmostEqual(self.val("fit.a + fit.b * 2", fit_a=1, fit_b=3), 7)
        self.assertAlmostEqual(self.val("(fit.a + fit.b) * 2", fit_a=1, fit_b=3), 8)
        self.assertAlmostEqual(self.val("fit.a - fit.b - 1", fit_a=10, fit_b=3), 6)        # left to right
        self.assertAlmostEqual(self.val("fit.a / fit.b / 2", fit_a=12, fit_b=3), 2)
        self.assertAlmostEqual(self.val("2 ^ fit.a ^ 2", fit_a=3), 512)                     # right to left
        self.assertAlmostEqual(self.val("-fit.a ^ 2", fit_a=3), -9)                         # -(a^2)
        self.assertAlmostEqual(self.val("fit.a * -2", fit_a=3), -6)
        self.assertAlmostEqual(self.val("+fit.a - -fit.a", fit_a=3), 6)
        self.assertAlmostEqual(self.val("1.5e2 * .5 + fit.a", fit_a=1), 76)

    def test_malformed(self):
        for bad in ("fit.a *", "* fit.a", "(fit.a", "fit.a)", "fit.a fit.b", "fit.a (2)", "()", "",
                    "OEF * 2", "fit.a ; 2", "fit.a % 2", "2 3"):
            with self.assertRaises(D.DerivedError, msg=bad):
                D.postfix(bad)


class TestDefinitions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asederived_test_")
        self.study = os.path.join(self.tmp, "study.json")
        src = {"doc": "CBF test", "measures": {"CBF": "{subj}/cbf.nii"}, "labels": "{subj}/lab.nii",
               "normalized": {"rCBF": {"measure": "CBF", "by": "ctx"}}}
        with open(self.study, "w") as f:
            json.dump({"paths": {"allSubjDir": self.tmp, "segLUTs": "lut.txt"}, "regional": {"sources": {"asl": src}, "references": {"ctx": ["ctx-*"]}}}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def defs(self, derived):
        return D.definitions(hemoConfig.load(self.study, ["group.derived=" + json.dumps(derived)]))

    def test_resolved(self):
        d = self.defs({"OMI": {"expr": "fit.OEF * asl.CBF_med * cov.Hb", "doc": "index"},
                       "R": "asl.rCBF / fit.OEF_med"})
        self.assertEqual(d["OMI"]["postfix"], ["$1", "$2", "*", "$3", "*"])
        self.assertEqual([i["kind"] for i in d["OMI"]["inputs"]], ["fit", "source", "cov"])
        self.assertEqual(d["OMI"]["inputs"][1]["source"], "asl")
        self.assertEqual(d["OMI"]["inputs"][1]["column"], "CBF_med")
        self.assertIn("median", d["OMI"]["inputs"][1]["meaning"])
        self.assertEqual(d["OMI"]["inputs"][1]["sourceDoc"], "CBF test")
        self.assertIn("ROI fit", d["OMI"]["inputs"][0]["meaning"])
        self.assertEqual(d["R"]["doc"], "")                            # a bare string is the expression
        self.assertIn("divided", d["R"]["inputs"][0]["meaning"])       # normalized measure described
        self.assertEqual(d["R"]["inputs"][1]["column"], "OEF_med")
        self.assertEqual(self.defs({}), {})

    def test_repeated_input_once(self):
        d = self.defs({"Q": "fit.OEF * fit.OEF + fit.R2P"})
        self.assertEqual([i["name"] for i in d["Q"]["inputs"]], ["fit.OEF", "fit.R2P"])
        self.assertEqual(d["Q"]["postfix"], ["$1", "$1", "*", "$2", "+"])

    def test_rejected(self):
        for bad in ({"X": "OEF * asl.CBF"},                 # bare name
                    {"X": "fit.OEFF"},                      # not a fit column
                    {"X": "asl.CBF_mean"},                  # not a source column
                    {"X": "ncrc.bER_z"},                    # no such source
                    {"X": "2 * 3"},                         # no measure
                    {"X": "cov.age * 2"},                   # no regional measure
                    {"X": {"expr": "fit.OEF", "unit": "%"}},  # unknown key
                    {"X": {"doc": "no expr"}},
                    {"OEF": "fit.OEF"},                     # a fit column's name
                    {"asl_CBF": "fit.OEF"},                 # a source measure's results name
                    {"cov": "fit.OEF"},
                    {"1x": "fit.OEF"}):
            with self.assertRaises(D.DerivedError, msg=json.dumps(bad)):
                self.defs(bad)

    def test_resolve_writes_only_requested(self):
        cfg = hemoConfig.load(self.study, ['group.derived={"A": "fit.OEF", "B": "fit.R2P"}'])
        out = os.path.join(self.tmp, "d.json")
        D.resolve(cfg, ["OEF", "B"], out)
        with open(out) as f:
            self.assertEqual(list(json.load(f)), ["B"])

    def test_fit_columns_documented(self):
        # the code-owned list and docs/outputs.md's ROI table name the same main columns
        with open(os.path.join(REPO, "docs", "outputs.md")) as f:
            doc = f.read()
        for c in ("OEF", "R2P", "vCBV", "R2", "OEF_med", "nVox", "nVox_kept", "fracExcluded"):
            self.assertIn(c, D.FIT_COLUMNS)
            self.assertIn("`%s`" % c, doc)


if __name__ == "__main__":
    unittest.main()
