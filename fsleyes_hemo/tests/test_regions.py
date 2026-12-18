"""Tests for regions.py (names, search, group runs, a subject's per-bit shares) and the group preset and
launcher, on synthetic files. Run: python -m unittest tests.test_regions (FSL's Python)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np
import nibabel as nib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from fsleyes_hemo import fitrun, presets, regions, session  # noqa: E402
import test_core  # noqa: E402

GSHAPE = (6, 5, 4)
GAFF = np.diag([-1.0, -1.0, 1.0, 1.0])


def make_flat_group(root, painted=True, background=None):
    """A group run as written before 2026-12-14 (flat): 3 regions (A painted at x 0-1, B at x 3-4, C dropped), summaries OEF and OEF_med,
    terms age and sex_2."""
    g = os.path.join(root, "group_stats", "20260101_000000_x")
    os.makedirs(g)
    cols = ["OEF_n", "OEF_mean", "OEF_sd", "OEF_adjMean"]
    for st in ("OEF", "OEF_med"):
        if st != "OEF":
            cols += [st + "_n", st + "_mean", st + "_sd", st + "_adjMean"]
        for t in ("age", "sex_2"):
            cols += ["%s_%s_%s" % (st, t, x) for x in ("beta", "se", "t", "p", "q")]
    rows = {"ctx-lh-caudalanteriorcingulate": 0.001, "Left-Putamen": 0.2, "Left-Hippocampus": 0.03}
    with open(os.path.join(g, "group_ROI_Stats.csv"), "w") as f:
        f.write("Row," + ",".join(cols) + "\n")
        for k, (name, p) in enumerate(rows.items()):
            vals = []
            for c in cols:
                if c.endswith("_n"):
                    vals.append("18")
                elif c.endswith("_age_beta"):
                    vals.append("%g" % (-0.001 * (k + 1)))
                elif c.endswith("_p"):
                    vals.append("%g" % p)
                elif c.endswith("_q"):
                    vals.append("%g" % min(1, 3 * p))
                else:
                    vals.append("%g" % (0.25 + k))
            f.write(name + "," + ",".join(vals) + "\n")
    # each subject's values (group_ROI_long.csv): 8 subjects, OEF falling with age; covariates age and sex, a
    # plot column (group, not in the model) and inSubset (group.subsetLine age<60: 5 subjects)
    subj = [("bch001_1", 20, 2), ("bch002_1", 30, 1), ("bch003_1", 40, 2), ("bch004_1", 50, 1),
            ("bch005_1", 25, 2), ("mdh001_1", 70, 1), ("mdh002_1", 75, 2), ("mdh003_1", 80, 1)]
    with open(os.path.join(g, "group_ROI_long.csv"), "w") as f:
        f.write("subject,roi,stat,value,nVox,age,sex,group,inSubset\n")
        for name in rows:
            for st in ("OEF", "OEF_med"):
                for k, (s, age, sex) in enumerate(subj):
                    v = 0.32 - 0.001 * age + 0.004 * (sex == 2) + 0.002 * ((k * 7) % 5 - 2)
                    f.write("%s,%s,%s,%g,%d,%d,%d,%s,%d\n" % (s, name, st, v, 100 + k, age, sex,
                                                             "ctrl" if k % 3 else "mdt", age < 60))
    if painted:
        R = np.zeros(GSHAPE, np.int32)
        R[0:2] = 1002
        R[3:5] = 12
        nib.save(nib.Nifti1Image(R, GAFF), os.path.join(g, "painted_regions.nii.gz"))
        with open(os.path.join(g, "painted_regions.lut"), "w") as f:
            f.write("12 0.1 0.2 0.3 Left-Putamen\n1002 0.4 0.5 0.6 ctx-lh-caudalanteriorcingulate\n")
        for c in ("OEF_age_t", "OEF_age_p", "OEF_adjMean"):
            nib.save(nib.Nifti1Image(np.zeros(GSHAPE, np.float32), GAFF), os.path.join(g, "painted_%s.nii.gz" % c))
        man = {"kind": "painted ROI table", "regions": "painted_regions.nii.gz", "regionLut": "painted_regions.lut",
               "background": background or "", "dropped": "Left-Hippocampus",
               "maps": {c: "painted_%s.nii.gz" % c for c in ("OEF_age_t", "OEF_age_p", "OEF_adjMean")}}
        with open(os.path.join(g, "painted_manifest.json"), "w") as f:
            json.dump(man, f)
    return g


class TestNames(unittest.TestCase):
    def test_pretty(self):
        for raw, nice in (("ctx-lh-caudalanteriorcingulate", "L caudal anterior cingulate"),
                          ("wm-rh-superiorfrontal", "R WM superior frontal"),
                          ("Left-Putamen", "L putamen"), ("Left-Thalamus-Proper", "L thalamus"),
                          ("CC_Mid_Posterior", "CC mid posterior"), ("ctx-rh-bankssts", "R banks of STS"),
                          ("ctx-lh-parsopercularis", "L pars opercularis"), ("Right-VentralDC", "R ventral DC")):
            self.assertEqual(regions.pretty(raw), nice)

    def test_matches(self):
        self.assertTrue(regions.matches("caud ant cing", "ctx-rh-caudalanteriorcingulate"))
        self.assertTrue(regions.matches("lh put", "Left-Putamen"))
        self.assertTrue(regions.matches("ctx-lh", "ctx-lh-precuneus"))
        self.assertTrue(regions.matches("", "anything"))
        self.assertFalse(regions.matches("rh put", "Left-Putamen"))
        self.assertFalse(regions.matches("wm", "ctx-lh-precuneus"))

    def test_nearest_to_centre(self):
        # a C-shaped region: the centre itself is outside it, the voxel returned is a member
        ijk = np.array([[0, 0, 0], [0, 1, 0], [0, 2, 0], [1, 0, 0], [1, 2, 0]])
        c = regions.nearest_to_centre(ijk)
        self.assertIn(list(c), ijk.tolist())
        self.assertIsNone(regions.nearest_to_centre(np.zeros((0, 3))))


def to_new_layout(g):
    """A flat group run (make_group) rearranged as hemoGroupStats.sh writes since 2026-12-14: tables/,
    painted/ (its manifest's paths absolute) and group_manifest.json."""
    t, p = os.path.join(g, "tables"), os.path.join(g, "painted")
    os.makedirs(t)
    for f in ("group_ROI_Stats.csv", "group_ROI_long.csv"):
        shutil.move(os.path.join(g, f), os.path.join(t, f))
    mf = os.path.join(g, "painted_manifest.json")
    if os.path.isfile(mf):
        os.makedirs(p)
        for f in os.listdir(g):
            if f.startswith("painted_"):
                shutil.move(os.path.join(g, f), os.path.join(p, f))
        mf = os.path.join(p, "painted_manifest.json")
        with open(mf) as fh:
            man = json.load(fh)
        for k in ("regions", "regionLut"):
            man[k] = os.path.join(p, man[k])
        man["maps"] = {c: os.path.join(p, f) for c, f in man["maps"].items()}
        with open(mf, "w") as fh:
            json.dump(man, fh)
    with open(os.path.join(g, "group_manifest.json"), "w") as fh:
        json.dump({"kind": "group", "painted": mf if os.path.isfile(mf) else None,
                   "settings": {"covariates": ["age", "sex"], "categorical": ["sex"]},
                   "plot": {"colorBy": "group", "markerBy": "sex", "subsetLine": "age<60"},
                   "tables": {"stats": os.path.join(t, "group_ROI_Stats.csv"), "long": os.path.join(t, "group_ROI_long.csv"),
                              "subjects": os.path.join(t, "group_subjects.csv")}}, fh)
    return g


def make_group(root, painted=True, background=None):
    """A group run as hemoGroupStats.sh writes it (tables/, painted/, group_manifest.json); see make_flat_group."""
    return to_new_layout(make_flat_group(root, painted, background))


class TestGroupRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        self.g = make_group(self.tmp)
        self.G = regions.GroupRun(self.g)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_find_group_dir(self):
        self.assertEqual(regions.find_group_dir(os.path.join(self.g, "painted", "painted_OEF_age_t.nii.gz")), self.g)
        self.assertEqual(regions.find_group_dir(self.g), self.g)
        self.assertIsNone(regions.find_group_dir(self.tmp))

    def test_summaries_terms_rows(self):
        self.assertEqual(self.G.summaries(), ["OEF", "OEF_med"])
        self.assertEqual(self.G.terms("OEF"), ["age", "sex_2"])         # not med_age (another summary's)
        self.assertEqual(self.G.terms("OEF_med"), ["age", "sex_2"])
        r = self.G.rows("OEF", "age")
        self.assertEqual(r[0]["nice"], "L caudal anterior cingulate")
        self.assertAlmostEqual(r[0]["beta"], -0.01)                     # per decade
        self.assertAlmostEqual(self.G.rows("OEF", "sex_2")[1]["beta"], 1.25)
        stats, lines = self.G.details(0)
        labels = [l for l, _ in lines]
        self.assertIn("age: beta per decade", labels)
        self.assertIn("sex_2: q", labels)

    def test_regions_and_cursor(self):
        self.assertTrue(self.G.has_regions())
        ijk, w = self.G.region_voxels(0)
        self.assertEqual(len(ijk), 2 * 5 * 4)
        self.assertEqual(self.G.region_at((4, 0, 0)), 1)
        self.assertIsNone(self.G.region_at((2, 0, 0)))
        self.assertFalse(self.G.painted(2))                              # dropped from the template
        self.assertEqual(self.G.dropped(), ["Left-Hippocampus"])
        self.assertEqual(len(self.G.region_voxels(2)[0]), 0)

    def test_new_layout(self):
        # tables/ and painted/ (manifest paths absolute) read like a flat run
        g = make_group(os.path.join(self.tmp, "n"))
        self.assertEqual(regions.find_group_dir(g), g)
        self.assertEqual(regions.find_group_dir(os.path.join(g, "painted", "painted_OEF_age_t.nii.gz")), g)
        self.assertEqual(regions.find_group_dir(os.path.join(g, "tables")), g)
        G = regions.GroupRun(g)
        self.assertEqual(G.summaries(), ["OEF", "OEF_med"])
        self.assertTrue(G.has_regions())
        self.assertEqual(G.region_at((4, 0, 0)), 1)
        self.assertEqual(G.map_file("OEF_age_t"), os.path.join(g, "painted", "painted_OEF_age_t.nii.gz"))
        self.assertEqual(G.map_file("OEF_adjMean"), os.path.join(g, "painted", "painted_OEF_adjMean.nii.gz"))
        self.assertIsNone(G.map_file("nope"))                             # a column the painting does not name
        # copied elsewhere: the recorded (absolute) paths still lead to the run's own files
        g2 = os.path.join(self.tmp, "copy", os.path.basename(g))
        shutil.copytree(g, g2)
        shutil.rmtree(g)
        G2 = regions.GroupRun(g2)
        self.assertEqual(G2.table_file, os.path.join(g2, "tables", "group_ROI_Stats.csv"))
        self.assertEqual(G2.map_file("OEF_age_t"), os.path.join(g2, "painted", "painted_OEF_age_t.nii.gz"))
        self.assertTrue(G2.has_regions())

    def test_regional_covariate(self):
        """A regional covariate (settings.regionalCovariates ncrc.RERt) is the long table's ncrc_RERt column, a
        value per subject and region: a continuous model term the plot can be drawn against."""
        import csv
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from fsleyes_hemo import groupplot as gpl
        lf = os.path.join(self.g, "tables", "group_ROI_long.csv")
        with open(lf, newline="") as fh:
            rows = list(csv.DictReader(fh))
        with open(lf, "w", newline="") as fh:
            w = csv.DictWriter(fh, list(rows[0]) + ["ncrc_RERt"])
            w.writeheader()
            for k, r in enumerate(rows):
                r["ncrc_RERt"] = "%g" % (0.05 + 0.01 * (k % 7) + (0.02 if r["roi"] == "Left-Putamen" else 0))
                w.writerow(r)
        mf = os.path.join(self.g, "group_manifest.json")
        with open(mf) as fh:
            man = json.load(fh)
        man["settings"]["regionalCovariates"] = ["ncrc.RERt"]
        with open(mf, "w") as fh:
            json.dump(man, fh)
        g = regions.GroupRun(self.g)
        self.assertEqual(g.covariates(), ["age", "sex", "ncrc_RERt"])
        pts = g.points("Left-Putamen", "OEF")
        self.assertTrue(np.all(pts["ncrc_RERt"] >= 0.07))                 # that region's own values
        terms = ["age", "sex_2", "ncrc_RERt"]
        self.assertEqual(gpl.term_kind("ncrc_RERt", g.covariates()), ("continuous", "ncrc_RERt"))
        self.assertIn("ncrc_RERt", gpl.fit(pts, terms, g.covariates()))
        fig, ax = plt.subplots()
        gpl.draw(ax, pts, "L putamen", "OEF", "ncrc_RERt", terms, g.covariates())
        self.assertIn("ncrc_RERt", ax.get_title())
        plt.close(fig)

    def test_flat_run_not_read(self):
        # group runs before 2026-12-14 (flat, no group_manifest.json) are not read: run them again
        g = make_flat_group(os.path.join(self.tmp, "f"))
        self.assertIsNone(regions.find_group_dir(g))
        with self.assertRaises(ValueError):
            regions.GroupRun(g)

    def test_unpainted(self):
        g2 = make_group(os.path.join(self.tmp, "b"), painted=False)
        G = regions.GroupRun(g2)
        self.assertFalse(G.has_regions())
        self.assertEqual(G.manifest, {})
        self.assertEqual(len(G.rows("OEF", "age")), 3)

    def test_background_in_mirror(self):
        # recorded with the cluster's path; found under the mirror (folder with .asesync) by its tail
        m = os.path.join(self.tmp, "m")
        os.makedirs(os.path.join(m, ".asesync"))
        os.makedirs(os.path.join(m, "templates"))
        bg = os.path.join(m, "templates", "MDH_brain_al.nii")
        open(bg, "w").close()
        g = make_group(os.path.join(m, "ase"), background="/autofs/space/x/yen/templates/MDH_brain_al.nii")
        self.assertEqual(regions.GroupRun(g).background(), bg)
        self.assertIsNone(regions.resolve_recorded("/autofs/nothing/here.nii", g))


class TestSubjectRegions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        self.s, self.run, self.pref, _, self.aff = test_core.make_session(self.tmp)
        # quality flags: (0,0,0) bits 0 and 2; (3,2,1) bit 2 only
        fl = np.zeros(test_core.SHAPE, np.float32)
        fl[0, 0, 0] = 1 + 4
        fl[3, 2, 1] = 4
        nib.save(nib.Nifti1Image(fl, self.aff), self.pref + "_qualityFlags.nii.gz")
        with open(self.pref + "_manifest.json") as fh:
            m = json.load(fh)
        m["paths"]["qualityFlags"] = self.pref + "_qualityFlags.nii.gz"
        m["qualityBits"] = [{"bit": 0, "name": "implausible", "enabled": True},
                            {"bit": 2, "name": "vcbvZ", "enabled": True},
                            {"bit": 4, "name": "csf", "enabled": True}]
        with open(self.pref + "_manifest.json", "w") as fh:
            json.dump(m, fh)
        os.remove(self.pref + "_aseSorted.nii.gz")                       # not needed for regions
        self.R = regions.SubjectRegions(fitrun.FitRun(self.pref + "_manifest.json"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rows_and_grid_without_sorted(self):
        rows = self.R.rows()
        self.assertEqual([r["name"] for r in rows], ["GM", "WM"])
        self.assertEqual(self.R.shape, test_core.SHAPE)
        np.testing.assert_allclose(self.R.affine, self.aff)
        self.assertEqual(self.R.region_at((3, 2, 1)), 0)                 # GM (50%) before WM (25%)

    def test_bit_shares(self):
        # GM: (0,0,0) frac 1 with bits 0+2, (3,2,1) frac 0.5 with bit 2 only
        sh = {lab: (f, o) for _, lab, f, o in self.R.bit_shares(0)}
        self.assertAlmostEqual(sh["b0 implausible"][0], 1 / 1.5)
        self.assertAlmostEqual(sh["b0 implausible"][1], 0.0)             # never alone
        self.assertAlmostEqual(sh["b2 vcbvZ"][0], 1.0)
        self.assertAlmostEqual(sh["b2 vcbvZ"][1], 0.5 / 1.5)
        self.assertIn("b4 (CSF)", sh)                                    # display label
        self.assertAlmostEqual(sh["excluded (any bit)"][0], 1.0)


class TestGroupPresetAndLaunch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        bg = os.path.join(self.tmp, "brain.nii.gz")
        nib.save(nib.Nifti1Image(np.zeros(GSHAPE, np.float32), GAFF), bg)
        self.bg = bg
        self.g = make_group(self.tmp, background=bg)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_group_preset(self):
        from fsleyes_hemo import loader
        p = presets.get("Group statistics")
        self.assertEqual(p["kind"], "group")
        entries, missing = presets.resolve(p, self.g, tokens=loader.group_tokens(regions.GroupRun(self.g)))
        names = [os.path.basename(e.path) for e in entries]
        self.assertEqual(names[0], "brain.nii.gz")                       # background first: display space
        self.assertEqual(names[1], "painted_regions.nii.gz")
        self.assertEqual(entries[1].display["lutFile"], os.path.join(self.g, "painted", "painted_regions.lut"))
        t = entries[names.index("painted_OEF_age_t.nii.gz")]
        self.assertEqual(t.display["clipImage"], os.path.join(self.g, "painted", "painted_OEF_age_p.nii.gz"))
        self.assertNotIn("visible", t.display)                           # OEF age t: shown
        self.assertEqual(missing, [])

    def test_group_preset_new_layout(self):
        from fsleyes_hemo import loader
        g = make_group(os.path.join(self.tmp, "n"), background=self.bg)
        p = presets.get("Group statistics")
        entries, missing = presets.resolve(p, g, tokens=loader.group_tokens(regions.GroupRun(g)))
        names = [os.path.basename(e.path) for e in entries]
        self.assertEqual(names[:2], ["brain.nii.gz", "painted_regions.nii.gz"])
        self.assertEqual(entries[1].display["lutFile"], os.path.join(g, "painted", "painted_regions.lut"))
        t = entries[names.index("painted_OEF_age_t.nii.gz")]
        self.assertEqual(t.path, os.path.join(g, "painted", "painted_OEF_age_t.nii.gz"))
        self.assertEqual(t.display["clipImage"], os.path.join(g, "painted", "painted_OEF_age_p.nii.gz"))
        self.assertEqual(missing, [])

    def test_launch_group(self):
        from fsleyes_hemo import launch
        for target in (self.g, os.path.join(self.g, "painted", "painted_OEF_age_t.nii.gz")):
            cmd, script = launch.build_command(target, fsleyes="/bin/true")
            try:
                txt = open(script).read()
                self.assertIn('"group": "%s"' % self.g, txt)
                self.assertIn('"preset": "Group statistics"', txt)
                compile(txt, script, "exec")
            finally:
                os.unlink(script)
        with self.assertRaises(ValueError):
            launch.build_command(self.g, preset="Fit review", fsleyes="/bin/true")

    def test_regional_covariate_preset(self):
        """Regional covariate: {regionalCovariate} from the run's settings names the painted maps; the plot
        and panel start on OEF against it (groupView)."""
        from fsleyes_hemo import loader
        gm = os.path.join(self.g, "group_manifest.json")
        m = json.load(open(gm))
        m.setdefault("settings", {})["regionalCovariates"] = ["src1.RERt"]
        json.dump(m, open(gm, "w"))
        t = loader.group_tokens(regions.GroupRun(self.g))
        self.assertEqual(t["regionalCovariate"], "src1_RERt")
        p = presets.get("Regional covariate")
        self.assertEqual(p["groupView"], {"stat": "OEF", "term": "{regionalCovariate}"})
        _, missing = presets.resolve(p, self.g, tokens=t)
        self.assertEqual(missing, [])                                   # every map optional

    def test_placeholder_lut_fetched_or_skipped(self):
        """A lookup table the preset names in a display setting is downloaded with the maps (--download), and
        reported, not loaded, when it is a placeholder."""
        from unittest import mock
        from fsleyes_hemo import loader, placeholders
        lut = os.path.join(self.g, "painted", "painted_regions.lut")
        open(lut, "w").close()
        ph = {lut: (6942, 1.0)}
        with mock.patch.object(placeholders, "placeholder_info", side_effect=lambda f: ph.get(f)), \
                mock.patch.object(placeholders, "pull") as pull:
            pull.return_value = mock.Mock(stdout="")
            entries, _ = presets.resolve(presets.get("Group statistics"), self.g,
                                         tokens=loader.group_tokens(regions.GroupRun(self.g)))
            loader._fetch_or_skip(entries, True, "x")
            self.assertEqual(pull.call_args[0][0], [lut])
            pull.reset_mock()
            loader._fetch_or_skip(entries, False, "x")
            pull.assert_not_called()

    def test_group_points_and_plot(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from fsleyes_hemo import groupplot as gpl
        g = regions.GroupRun(self.g)
        self.assertEqual(g.covariates(), ["age", "sex"])
        pts = g.points("Left-Putamen", "OEF")
        self.assertEqual(len(pts["value"]), 8)
        self.assertEqual(gpl.term_kind("age", ["age", "sex"]), ("continuous", "age"))
        self.assertEqual(gpl.term_kind("sex_2", ["age", "sex"]), ("categorical", "sex", "2"))
        b = gpl.fit(pts, ["age", "sex_2"], g.covariates())
        X = np.column_stack([np.ones(8), pts["age"], pts["sex"] == 2])          # the same least squares
        ref = np.linalg.lstsq(X, pts["value"], rcond=None)[0]
        np.testing.assert_allclose([b["(intercept)"], b["age"], b["sex_2"]], ref)
        self.assertEqual(g.plot_columns(), ["age", "sex", "group"])          # not inSubset
        st = g.plot_style()
        self.assertEqual(st, {"colorBy": "group", "markerBy": "sex", "subset": "age<60"})
        for term in ("age", "sex_2"):
            fig, ax = plt.subplots()
            gp = gpl.draw(ax, pts, "L putamen", "OEF", term, ["age", "sex_2"], g.covariates(),
                          {"n": 8}, highlight="bch003_1")
            self.assertIn("bch003_1", gp.readout)
            self.assertIn("model" if term == "age" else "adjusted mean", gp.lines)
            a, idx = gp.artists[0]
            self.assertEqual(gpl.pick(gp, a, [0]), int(idx[0]))
            plt.close(fig)
        fig, ax = plt.subplots()
        gp = gpl.draw(ax, pts, "L putamen", "OEF", "age", ["age", "sex_2"], g.covariates())
        self.assertNotIn("model_subset", gp.lines)                             # no style: no subset line
        self.assertEqual(len(gp.artists), 1)                                   # one color, one marker
        plt.close(fig)
        fig, ax = plt.subplots()
        gp = gpl.draw(ax, pts, "L putamen", "OEF", "age", ["age", "sex_2"], g.covariates(), style=st)
        self.assertIn("model_subset", gp.lines)                                # the 5 subjects aged < 60
        self.assertEqual(len(gp.artists), 4)                                   # group 2 levels x sex 2 levels
        labels = sorted(a.get_label() for a, _ in gp.artists)
        self.assertEqual(labels[0], "group ctrl, sex 1")
        self.assertEqual(sum(len(i) for _, i in gp.artists), 8)
        sub = {c: np.asarray(v)[np.asarray(pts["age"]) < 60] for c, v in pts.items()}
        b1 = gpl.fit(sub, ["age", "sex_2"], g.covariates())                     # the line is that model
        xs, ys = gp.lines["model_subset"]
        np.testing.assert_allclose(ys, gpl.predict(b1, sub, ["age", "sex_2"], g.covariates(), {"age": xs}))
        f = os.path.join(self.tmp, "pts.csv")
        gpl.export_csv(f, gp, "Left-Putamen", "OEF")
        with open(f) as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), 1 + 8 + 50 + 50)
        plt.close(fig)

    def test_categorical_levels(self):
        """Any categorical term: level means of the age-adjusted values are the model's estimates; raw values
        give the raw means; text levels and three levels work."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from fsleyes_hemo import groupplot as gpl
        g = regions.GroupRun(self.g)
        pts = g.points("Left-Putamen", "OEF")
        terms, cov = ["age", "sex_2"], g.covariates()
        fig, ax = plt.subplots()
        gp = gpl.draw(ax, pts, "L putamen", "OEF", "sex_2", terms, cov)
        b = gpl.fit(pts, terms, cov)
        for j, lev in enumerate(("1", "2")):
            est = gpl.predict(b, pts, terms, cov, gpl.level_at("sex", lev, terms, cov))[0]
            self.assertAlmostEqual(gp.lines["adjusted mean"][1][j], est)
            self.assertLess(gp.lines["adjusted mean_ci_low"][1][j], est)
        self.assertIn("(adjusted to mean age)", ax.get_ylabel())
        fig2, ax2 = plt.subplots()
        gp = gpl.draw(ax2, pts, "L putamen", "OEF", "sex_2", terms, cov, adjust=False)
        self.assertAlmostEqual(gp.lines["raw mean"][1][0], float(np.mean(pts["value"][pts["sex"] == 1])))
        self.assertIn("(raw)", ax2.get_ylabel())
        # a text column with three levels: group = a / b / c (terms group_b, group_c)
        n = len(pts["value"])
        p3 = dict(pts)
        p3["group"] = np.array(["a", "b", "c"] * 3, dtype=object)[:n]
        cov3, terms3 = cov + ["group"], ["age", "group_b", "group_c"]
        self.assertEqual(gpl.levels_of(p3["group"]), ["a", "b", "c"])
        fig3, ax3 = plt.subplots()
        gp = gpl.draw(ax3, p3, "L putamen", "OEF", "group_b", terms3, cov3)
        b3 = gpl.fit(p3, terms3, cov3)
        for j, lev in enumerate(("a", "b", "c")):
            est = gpl.predict(b3, p3, terms3, cov3, gpl.level_at("group", lev, terms3, cov3))[0]
            self.assertAlmostEqual(gp.lines["adjusted mean"][1][j], est)
        self.assertEqual([t.get_text() for t in ax3.get_xticklabels()], ["group a", "group b", "group c"])
        for f in (fig, fig2, fig3):
            plt.close(f)

    def test_group_3d(self):
        """3D: the surface is the model (least squares); stems are residuals; the points slid to the mean of
        a continuous axis are the 2D adjusted values; any columns, either order, three text levels."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from fsleyes_hemo import groupplot as gpl
        g = regions.GroupRun(self.g)
        pts = g.points("Left-Putamen", "OEF")
        terms, cov = ["age", "sex_2"], g.covariates()
        self.assertEqual(gpl.model_columns(terms, cov), ["age", "sex"])
        self.assertEqual(gpl.other_axes("sex_2", terms, cov), ["age"])
        self.assertEqual(gpl.other_axes("age", terms, cov), ["sex"])
        self.assertEqual(gpl.other_axes("age", ["age"], cov), [])
        b = gpl.fit(pts, terms, cov)
        fig = plt.figure()
        ax = fig.add_subplot(projection="3d")
        gp = gpl.draw3d(ax, pts, "L putamen", "OEF", "sex_2", "age", terms, cov, {"n": 8}, highlight="bch003_1")
        X, Y, Z = gp.lines["model surface"]                   # x = sex level (0: men, 1: women), y = age
        np.testing.assert_allclose(Z, b["(intercept)"] + b["age"] * Y + b["sex_2"] * (X == 1))
        names = [n for n, _ in gp.coords]
        self.assertEqual(names, ["x_plotted", "y_plotted", "z_plotted", "z_slid_to_mean_age"])
        z = dict(gp.coords)["z_plotted"]
        np.testing.assert_allclose(z, pts["value"])                    # no off-axis terms: the values
        fig2, ax2 = plt.subplots()                                     # slid = the 2D adjusted values
        gp2 = gpl.draw(ax2, pts, "L putamen", "OEF", "sex_2", terms, cov)
        np.testing.assert_allclose(dict(gp.coords)["z_slid_to_mean_age"], gp2.y)
        self.assertIn("bch003_1", gp.readout)
        a, idx = gp.artists[0]
        self.assertEqual(gpl.pick(gp, a, [0]), int(idx[0]))
        f = os.path.join(self.tmp, "pts3d.csv")
        gpl.export_csv(f, gp, "Left-Putamen", "OEF")
        with open(f) as fh:
            rows = fh.read().strip().splitlines()
        self.assertTrue(rows[0].endswith("z_plotted,z_slid_to_mean_age"))
        self.assertEqual(len(rows), 1 + 8 + 2 * 20)                    # subjects, then the 2 x 20 grid
        # the other order (age on x, sex on y): no sliding along a categorical axis
        fig3 = plt.figure()
        ax3 = fig3.add_subplot(projection="3d")
        gp3 = gpl.draw3d(ax3, pts, "L putamen", "OEF", "age", "sex", terms, cov)
        self.assertEqual([n for n, _ in gp3.coords], ["x_plotted", "y_plotted", "z_plotted"])
        # three text levels plus an off-axis term: points moved to its mean, stems stay residuals
        n = len(pts["value"])
        p3 = dict(pts)
        p3["group"] = np.array(["a", "b", "c"] * 3, dtype=object)[:n]
        cov3, terms3 = cov + ["group"], ["age", "sex_2", "group_b", "group_c"]
        fig4 = plt.figure()
        ax4 = fig4.add_subplot(projection="3d")
        gp4 = gpl.draw3d(ax4, p3, "L putamen", "OEF", "group_b", "age", terms3, cov3, adjust=False)
        b4 = gpl.fit(p3, terms3, cov3)
        s2 = (p3["sex"] == 2).astype(float)
        np.testing.assert_allclose(dict(gp4.coords)["z_plotted"], p3["value"] - b4["sex_2"] * (s2 - s2.mean()))
        X4, Y4, Z4 = gp4.lines["model surface"]
        self.assertEqual(sorted(set(X4)), [0.0, 1.0, 2.0])
        self.assertIn("(adjusted to mean sex_2)", ax4.get_zlabel())
        fig5 = plt.figure()                                            # no second column: a message
        ax5 = fig5.add_subplot(projection="3d")
        gp5 = gpl.draw3d(ax5, pts, "L putamen", "OEF", "age", None, ["age"], cov)
        self.assertEqual(gp5.artists, [])
        for fg in (fig, fig2, fig3, fig4, fig5):
            plt.close(fg)

    def test_compare_by_name(self):
        g = regions.GroupRun(self.g)
        i = g.index_of("ctx-lh-caudalanteriorcingulate")
        self.assertEqual(i, g.names.index("ctx-lh-caudalanteriorcingulate"))
        self.assertIsNone(g.index_of("nope"))
        stats, lines = g.brief(i)
        labs = [l for l, _ in lines]
        self.assertIn("adjusted mean", labs)
        self.assertIn("age: beta per decade", labs)
        self.assertIn("age: p", labs)
        self.assertFalse([l for l in labs if l in ("mean", "SD") or l.endswith(": t") or ": SE" in l])
        regions.set_compare_group(os.path.join(self.g, "tables", "group_ROI_Stats.csv"))
        self.assertEqual(regions.compare_group(), self.g)
        regions.set_compare_group(None)
        self.assertIsNone(regions.compare_group())
        from fsleyes_hemo import tools
        self.assertEqual(tools.folder_kind(self.g), ("group", self.g))
        self.assertEqual(tools.folder_kind(os.path.dirname(self.g)), (None, None))

    def test_group_preset_refused_for_session(self):
        from fsleyes_hemo import launch
        s, _, _, _, _ = test_core.make_session(os.path.join(self.tmp, "s"))
        with self.assertRaises(ValueError):
            launch.build_command(s, preset="Group statistics", fsleyes="/bin/true")


if __name__ == "__main__":
    unittest.main()
