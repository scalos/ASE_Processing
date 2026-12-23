"""Tests for the wx-free modules of fsleyes_hemo, on a synthetic session with a known fit.
Run: python3 -m pytest fsleyes_hemo/tests   (needs numpy, nibabel, matplotlib)
"""
import csv
import gzip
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
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib"))

from fsleyes_hemo import fitrun, plotting, presets, session, sidecar, placeholders  # noqa: E402

SHAPE = (4, 3, 2)
# 2 echoes (TE 60 / 90 ms); per echo: tau 0, 5, 10 (short), 30, 40 (long); frame 4 of echo 2 excluded
TAUS_E1 = [0, 5, 10, 30, 40]
TE = [60.0, 90.0]
R2, R2P, C, K = 12.0, 5.0, 7.0, -900.0       # 1/s, 1/s, ln C, short curvature (1/s^2)
VCBV = 0.03


def model(tau_ms, te_ms):
    """ln S consistent with fitCurves: long a - R2*TE - R2'*|tau| with a = C + vCBV,
    short b + k*tau^2 - R2*TE with b = C."""
    t = abs(tau_ms) / 1000.0
    if abs(tau_ms) > 20:
        return C + VCBV - R2 * te_ms / 1000.0 - R2P * t
    return C + K * t ** 2 - R2 * te_ms / 1000.0


def make_session(root, int16=True):
    s = os.path.join(root, "subj", "session_ase")
    run = os.path.join(s, "fits", "20260102_000000_a")
    os.makedirs(run)
    with open(os.path.join(s, "ase_hdr.json"), "w") as f:
        json.dump({"echos": []}, f)
    taus, tes, echo, src = [], [], [], []
    for e in (1, 2):
        for i, t in enumerate(TAUS_E1):
            taus.append(t + TE[e - 1] - TE[0])
            tes.append(TE[e - 1])
            echo.append(e)
            src.append(i + 1)
    n = len(taus)
    lnS = np.array([model(t, te) for t, te in zip(taus, tes)])
    S = np.exp(lnS)
    data = np.tile(S, SHAPE + (1,)).astype(float)
    data[3, 2, 1, :] *= 2.0                       # one voxel with twice the signal
    data[0, 0, 0, 2] = np.nan                     # a z-shim exclusion
    aff = np.diag([2.0, 2.0, 3.0, 1.0])
    aff[:3, 3] = [-10, 20, 5]
    pref = os.path.join(run, "ase_fit_results")
    if int16:
        slope = np.nanmax(data) / 32000
        q = np.where(np.isfinite(data), np.round(data / slope), 0).astype(np.int16)
        img = nib.Nifti1Image(q, aff)
        img.header.set_slope_inter(slope, 0)
    else:
        img = nib.Nifti1Image(data.astype(np.float32), aff)
    nib.save(img, pref + "_aseSorted.nii.gz")
    BL = np.array([C + VCBV, R2, R2P], np.float32)
    BS = np.array([C, K], np.float32)
    nib.save(nib.Nifti1Image(np.tile(BL, SHAPE + (1,)), aff), pref + "_CoeffsLong.nii.gz")
    nib.save(nib.Nifti1Image(np.tile(BS, SHAPE + (1,)), aff), pref + "_CoeffsShort.nii.gz")
    for k, v in (("R2", R2), ("R2P", R2P), ("vCBV", VCBV), ("OEF", 0.3)):
        nib.save(nib.Nifti1Image(np.full(SHAPE, v, np.float32), aff), pref + "_" + k + ".nii")   # old: .nii
    # ROI: region 1 = voxels (0,0,0) frac 1 weight 1 and (3,2,1) frac 0.5 weight 0.5; region 2 = (3,2,1) weight 0
    rows = [(1, 1 + 0 + 0 * 4 + 0 * 12, 1.0, 1.0), (1, 1 + 3 + 2 * 4 + 1 * 12, 0.5, 0.5),
            (2, 1 + 3 + 2 * 4 + 1 * 12, 0.25, 0.0)]
    with gzip.open(pref + "_roiMembership.csv.gz", "wt") as f:
        w = csv.writer(f)
        w.writerow(["region", "voxel", "frac", "weight"])
        w.writerows(rows)
    with open(pref + "_ROI_Stats.csv", "w") as f:
        f.write("Row,OEF,R2P,vCBV,R2,B_L_1,B_L_2,B_L_3,RMS_L,nFrames_L,B_S_1,B_S_2,RMS_S,nFrames_S,nVox\n")
        f.write("GM,0.3,5,0.03,12,%g,12,5,0.01,4,%g,%g,0.02,6,1.5\n" % (C + VCBV, C, K))
        f.write("WM,0.2,4,0.02,11,7,11,4,0.01,4,7,-800,0.02,6,0.25\n")
    use = [True] * n
    use[5 + 3] = False
    man = {"runTimestamp": "20260102_000000", "taus_full": taus, "TEs_full": tes, "frameEcho": echo,
           "frameSrc": src, "usePts_full": use, "shortInds_good": [1, 2, 3, 6, 7, 8],
           "longInds_good": [4, 5, 9, 10], "t_crit": 20.0, "fitOpts": {"tCrit_buffer": [3, 12], "normErr": True},
           "roiNames": ["GM", "WM"],
           "paths": {"aseSorted": pref + "_aseSorted.nii.gz", "CoeffsLong": pref + "_CoeffsLong.nii.gz",
                     "CoeffsShort": pref + "_CoeffsShort.nii.gz", "R2": pref + "_R2", "R2P": pref + "_R2P",
                     "vCBV": pref + "_vCBV", "OEF": pref + "_OEF", "roiMembership": pref + "_roiMembership.csv.gz",
                     "ROI_Stats": pref + "_ROI_Stats.csv"}}
    with open(pref + "_manifest.json", "w") as f:
        json.dump(man, f)
    return s, run, pref, data, aff


class TestQuality(unittest.TestCase):
    """quality.py: bit names, rules, the bits at a voxel, counts, the per-bit masks."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_q_")
        self.s, self.run, self.pref, self.data, self.aff = make_session(self.tmp)
        fl = np.zeros(SHAPE, np.int16)
        fl[0, 0, 0] = (1 << 2) | (1 << 4)               # vcbvZ and csf
        fl[1, 0, 0] = 1 << 4                            # csf
        fl[3, 2, 1] = 1 << 2                            # vcbvZ, outside the brain mask below
        nib.save(nib.Nifti1Image(fl, self.aff), self.pref + "_qualityFlags.nii.gz")
        nib.save(nib.Nifti1Image(np.where(np.arange(24).reshape(SHAPE) == 0, 13.5, 1.0).astype(np.float32), self.aff),
                 self.pref + "_vCBV_z.nii.gz")
        bm = np.ones(SHAPE, np.uint8)
        bm[3, 2, 1] = 0
        nib.save(nib.Nifti1Image(bm, self.aff), os.path.join(self.s, "ase_brain_mask.nii.gz"))
        mf = self.pref + "_manifest.json"
        with open(mf) as fh:
            man = json.load(fh)
        man["paths"]["qualityFlags"] = self.pref + "_qualityFlags.nii.gz"
        man["paths"]["vCBV_z"] = self.pref + "_vCBV_z.nii.gz"
        man["fitOpts"]["quality"] = {"enabled": True, "useVcbvZ": True, "vcbvZ_max": 10.75, "useCSF": True,
                                     "csf_max": 0.2, "vein_mode": "relative", "vein_relK": 4.53}
        man["aseSorted"] = {"encoding": "int16", "maskFile": "/cluster/x/subj/session_ase/ase_brain_mask.nii.gz"}
        self.man = man
        self.mf = mf
        self.save()

    def save(self):
        with open(self.mf, "w") as fh:
            json.dump(self.man, fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_bits_from_settings(self):
        from fsleyes_hemo import quality
        Q = quality.Quality(self.mf)
        self.assertEqual(Q.bits, [(2, "vcbvZ"), (4, "csf")])
        self.assertEqual(Q.label(2), "b2 vcbvZ: |vCBV_z| > 10.75")

    def test_bits_from_manifest(self):
        from fsleyes_hemo import quality
        self.man["qualityBits"] = [{"bit": 4, "name": "csf", "enabled": True}, {"bit": 5, "name": "vein", "enabled": False}]
        self.man["qualityInfo"] = {"veinThreshold": 0.136}
        self.save()
        Q = quality.Quality(self.mf)
        self.assertEqual(Q.bits, [(4, "csf")])
        self.assertIn("= 0.136", Q.rule(5))

    def test_at_voxel(self):
        from fsleyes_hemo import quality
        Q = quality.Quality(self.mf)
        rows = {b: (val, on) for b, _, val, on in Q.at((0, 0, 0))}
        self.assertEqual(rows[2], ("vCBV_z 13.5", True))
        self.assertTrue(rows[4][1])
        self.assertFalse(any(on for _, _, _, on in Q.at((2, 1, 0))))

    def test_counts_and_masks(self):
        from fsleyes_hemo import quality
        Q, imgs = quality.bit_images(self.mf)
        self.assertEqual(Q.counts(), (23, {2: 1, 4: 2}, 2))            # (3, 2, 1) is outside the mask
        self.assertEqual(Q.inside_source, "brain mask")
        self.assertEqual([b for _, _, b, _ in imgs], [None, 2, 4])
        self.assertEqual(int(imgs[0][1].sum()), 2)
        self.assertTrue(imgs[1][0].startswith("b2 vcbvZ: |vCBV_z| > 10.75 (4.3%)"))


class TestFitRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        self.s, self.run, self.pref, self.data, self.aff = make_session(self.tmp)
        self.fr = fitrun.FitRun(self.pref + "_manifest.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_frames(self):
        fr = self.fr
        self.assertEqual(fr.nEchos, 2)
        self.assertEqual(list(fr.short.nonzero()[0]), [0, 1, 2, 5, 6, 7])
        self.assertFalse(fr.use[8])
        self.assertEqual(fr.tcrit_buffer, (3.0, 12.0))

    def test_signal_int16(self):
        sig = self.fr.signal((1, 1, 1))
        np.testing.assert_allclose(sig, self.data[1, 1, 1], rtol=2e-4)
        sig0 = self.fr.signal((0, 0, 0))
        self.assertTrue(np.isnan(sig0[2]))
        self.assertTrue(np.all(np.isnan(self.fr.signal((9, 0, 0)))))

    def test_signal_float(self):
        shutil.rmtree(self.tmp)
        self.s, self.run, self.pref, self.data, self.aff = make_session(self.tmp, int16=False)
        fr = fitrun.FitRun(self.pref + "_manifest.json")
        np.testing.assert_allclose(fr.signal((3, 2, 1)), self.data[3, 2, 1], rtol=1e-6)

    def test_world_to_voxel(self):
        xyz = self.aff @ np.array([3, 2, 1, 1.0])
        self.assertEqual(self.fr.world_to_voxel(xyz[:3]), (3, 2, 1))
        self.assertIsNone(self.fr.world_to_voxel([1000, 0, 0]))

    def test_fit_curves_match_model(self):
        BL, BS = self.fr.coeffs((1, 1, 1))
        for e in (1, 2):
            yL, yS = fitrun.fit_curves(BL, BS, 2, TE[e - 1] / 1000.0)
            for t in TAUS_E1:
                tau = t + TE[e - 1] - TE[0]
                f = yL if abs(tau) > 20 else yS
                self.assertAlmostEqual(float(f(tau)), model(tau, TE[e - 1]), places=4)
        # one echo: long = a - R2'*|tau|
        yL, yS = fitrun.fit_curves(np.array([5.0, 2.0]), np.array([4.0]), 1, 0.06)
        self.assertAlmostEqual(float(yL(500)), 5.0 - 1.0)
        self.assertAlmostEqual(float(yS(10)), 4.0)

    def test_maps_without_extension(self):
        self.assertAlmostEqual(self.fr.value("R2P", (0, 0, 0)), R2P)
        r = self.fr.readout((0, 0, 0))
        self.assertAlmostEqual(r["vCBV"], VCBV, places=6)
        self.assertTrue(np.isnan(r["imErr"]))

    def test_placeholders_read_as_missing(self):
        """Maps not downloaded read as missing (no error, not cached); needed_files lists them for download."""
        from unittest import mock
        r2 = self.fr.file("R2")
        with mock.patch.object(placeholders, "is_placeholder", side_effect=lambda x: x == r2):
            self.assertIsNone(self.fr.volume("R2"))
            self.assertTrue(np.isnan(self.fr.readout((0, 0, 0))["R2"]))
            self.assertEqual(self.fr.needed_files("plot"), [r2])
            self.assertEqual(self.fr.needed_files("regions"), [])
        self.assertIsNotNone(self.fr.volume("R2"))                         # read once downloaded

    def test_mask_path(self):
        """The brain mask where the manifest records it, relocated into this session folder: preproc/ since
        2026-12-14, the session's top before (as recorded); not found by its name elsewhere."""
        mf = self.pref + "_manifest.json"
        os.makedirs(os.path.join(self.s, "preproc"), exist_ok=True)
        top = os.path.join(self.s, "ase_brain_mask.nii.gz")
        new = os.path.join(self.s, "preproc", "ase_brain_mask.nii.gz")
        for f in (top, new):
            open(f, "wb").close()
        for rec, want in (("/cluster/x/subj/session_ase/preproc/ase_brain_mask.nii.gz", new),
                          ("/cluster/x/subj/session_ase/ase_brain_mask.nii.gz", top)):
            man = json.load(open(mf))
            man["aseSorted"] = {"maskFile": rec}
            json.dump(man, open(mf, "w"))
            self.assertEqual(fitrun.FitRun(mf).mask_path(), want)
        os.remove(new)
        man["aseSorted"] = {"maskFile": "/cluster/x/subj/session_ase/preproc/ase_brain_mask.nii.gz"}
        json.dump(man, open(mf, "w"))
        self.assertIsNone(fitrun.FitRun(mf).mask_path())                  # not taken from the top by name

    def test_rois_unreadable_membership(self):
        """A membership file that is empty (or a placeholder the pull could not fetch) means no regions, not an
        error at every click; a placeholder is pulled once."""
        from unittest import mock
        f = self.fr.file("roiMembership") or sidecar.resolve_file(self.fr.paths["roiMembership"], self.fr.dir)
        open(f, "wb").close()
        self.assertEqual(self.fr.regions_at((3, 2, 1)), [])
        fr = fitrun.FitRun(self.pref + "_manifest.json")
        with mock.patch.object(placeholders, "is_placeholder", side_effect=lambda x: x == f), \
                mock.patch.object(placeholders, "pull") as pull:
            self.assertEqual(fr.regions_at((3, 2, 1)), [])
            self.assertEqual(fr.regions_at((3, 2, 1)), [])
            self.assertEqual(pull.call_count, 1)

    def test_rois(self):
        regs = self.fr.regions_at((3, 2, 1))
        self.assertEqual([(r[1], r[2]) for r in regs], [("GM", 0.5), ("WM", 0.25)])
        sig = self.fr.roi_signal(0)
        d = self.data
        ref = (1.0 * np.nan_to_num(d[0, 0, 0]) + 0.5 * d[3, 2, 1]) / (1.0 * np.isfinite(d[0, 0, 0]) + 0.5)
        np.testing.assert_allclose(sig, ref, rtol=2e-4)
        self.assertTrue(np.all(np.isnan(self.fr.roi_signal(1))))          # only member has weight 0
        BL, BS = self.fr.roi_coeffs(0)
        np.testing.assert_allclose(BL, [C + VCBV, 12, 5])
        self.assertEqual(self.fr.roi_readout(1)["nVox"], 0.25)

    def test_no_sorted(self):
        os.remove(self.pref + "_aseSorted.nii.gz")
        fr = fitrun.FitRun(self.pref + "_manifest.json")
        self.assertFalse(fr.has_sorted())
        with self.assertRaises(fitrun.NoSortedData):
            fr.signal((0, 0, 0))

    def test_sorted_placeholder(self):
        """A not-downloaded aseSorted is reported with its size and never read (it would fail: empty file)."""
        from fsleyes_hemo import placeholders
        f = self.pref + "_aseSorted.nii.gz"
        open(f, "wb").close()
        try:
            os.setxattr(f, placeholders.XATTR, b"32398074\t1796758711.7")       # Linux
        except AttributeError:                                                  # macOS: no os.setxattr
            import subprocess
            if subprocess.run(["xattr", "-w", placeholders.XATTR, "32398074\t1796758711.7", f]).returncode:
                self.skipTest("no user extended attributes on this file system")
        except OSError:
            self.skipTest("no user extended attributes on this file system")
        fr = fitrun.FitRun(self.pref + "_manifest.json")
        self.assertTrue(fr.has_sorted())
        self.assertEqual(fr.sorted_placeholder(), 32398074)

    def test_failed_load_remembered(self):
        """A failed load is remembered while the file is unchanged, and forgotten once it changes."""
        f = self.pref + "_aseSorted.nii.gz"
        good = open(f, "rb").read()
        open(f, "wb").close()                       # an unreadable (empty) aseSorted
        fr = fitrun.FitRun(self.pref + "_manifest.json")
        self.assertIsNone(fr.sorted_placeholder())
        self.assertIsNone(fr.load_error())
        with self.assertRaises(Exception):
            fr.load()
        self.assertIn("Empty", fr.load_error() or "")
        self.assertFalse(fr.loaded)
        with open(f, "wb") as h:                    # downloaded: the error no longer applies
            h.write(good)
        self.assertIsNone(fr.load_error())
        fr.load()
        self.assertTrue(fr.loaded)


class TestPlotting(unittest.TestCase):
    def setUp(self):
        import matplotlib
        matplotlib.use("Agg")
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        _, _, pref, _, _ = make_session(self.tmp)
        self.fr = fitrun.FitRun(pref + "_manifest.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_draw_and_export(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        ijk = (1, 1, 1)
        BL, BS = self.fr.coeffs(ijk)
        p = plotting.draw_fit_panel(ax, self.fr, self.fr.signal(ijk), BL, BS, self.fr.readout(ijk), current=3,
                                    title="voxel")
        self.assertEqual(len(p.points), 10)
        groups = [pt["group"] for pt in p.points]
        self.assertEqual(groups.count("excluded"), 1)
        self.assertEqual(len(p.curves), 4)                    # long + short, 2 echoes
        art = [a for a, fr in p.pickers.items() if 8 in fr][0]
        idx = list(p.pickers[art]).index(8)
        self.assertEqual(plotting.frame_of_pick(p, art, [idx]), 8)
        self.assertIn("R2'", p.readout)
        out = os.path.join(self.tmp, "o.csv")
        plotting.export_csv(out, [p])
        with open(out) as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0][:3], ["panel", "kind", "name"])
        self.assertEqual(sum(r[1] == "point" for r in rows), 10)
        fig.savefig(os.path.join(self.tmp, "o.svg"))
        plt.close(fig)

    def test_regime_band(self):
        import matplotlib.pyplot as plt
        self.assertEqual(self.fr.regime_band(), (17.0, 32.0, "t_crit"))       # t_crit 20 - 3 / + 12
        mf = self.fr.manifest_file
        with open(mf) as fh:
            man = json.load(fh)
        man["regimeEdges"] = [15, 30]
        man["regimeEdgesSource"] = "tauRegimeEdges"
        with open(mf, "w") as fh:
            json.dump(man, fh)
        fr = fitrun.FitRun(mf)
        self.assertEqual(fr.regime_band(), (15.0, 30.0, "tauRegimeEdges"))
        fig, ax = plt.subplots()
        ijk = (3, 2, 1)
        BL, BS = fr.coeffs(ijk)
        plotting.draw_fit_panel(ax, fr, fr.signal(ijk), BL, BS, {})
        labels = [h.get_label() for h in ax.get_legend().legend_handles]
        self.assertTrue(any("tauRegimeEdges" in l for l in labels), labels)
        self.assertFalse(any("t_crit" in l for l in labels), labels)          # t_crit not drawn: not used
        plt.close(fig)

    def test_current_point_marked(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        ijk = (3, 2, 1)
        BL, BS = self.fr.coeffs(ijk)
        plotting.draw_fit_panel(ax, self.fr, self.fr.signal(ijk), BL, BS, {}, current=3)
        top = [c for c in ax.collections if c.get_zorder() == 5]
        self.assertEqual(len(top), 1)
        self.assertEqual(tuple(top[0].get_facecolor()[0][:3]), plotting.CURRENT)
        self.assertEqual(top[0].get_offsets().shape, (1, 2))
        plt.close(fig)

    def test_no_points(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        p = plotting.draw_fit_panel(ax, self.fr, np.full(10, np.nan), None, None, {}, title="x")
        self.assertEqual(p.curves, [])
        plt.close(fig)

    def test_mask_file(self):
        self.assertIsNone(self.fr.mask_file)
        self.fr.man["aseSorted"] = {"encoding": "int16", "maskFile": "/x/ase_brain_mask.nii.gz"}
        self.assertEqual(self.fr.mask_file, "/x/ase_brain_mask.nii.gz")

    def test_no_points_text(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        plotting.draw_fit_panel(ax, self.fr, np.full(10, np.nan), None, None, {}, title="x",
                                empty_text="outside\nthe mask")
        self.assertIn("outside\nthe mask", [t.get_text() for t in ax.texts])
        plt.close(fig)

    def test_draw_3d(self):
        """3D: the surfaces are the fit (the noiseless frames lie on them, the echo lines equal the 2D curves),
        the gap at tau = 0 is vCBV, picking and the current frame work; one echo: no 3D."""
        import matplotlib.pyplot as plt
        self.assertTrue(plotting.can_draw_3d(self.fr))
        ijk = (1, 1, 1)
        BL, BS = self.fr.coeffs(ijk)
        sig = self.fr.signal(ijk)
        fig = plt.figure()
        ax = fig.add_subplot(projection="3d")
        p = plotting.draw_fit_panel_3d(ax, self.fr, sig, BL, BS, self.fr.readout(ijk), current=3, title="v")
        fig2, ax2 = plt.subplots()
        p2 = plotting.draw_fit_panel(ax2, self.fr, sig, BL, BS, self.fr.readout(ijk))
        self.assertEqual(sorted(n for n, _, _ in p.curves), sorted(n for n, _, _ in p2.curves))
        for n, t3, y3 in p.curves:                            # the 2D plot's model functions, on the 3D grid
            e = int(n.split("echo ")[1].rstrip(")"))
            yL, yS = fitrun.fit_curves(BL, BS, self.fr.nEchos, self.fr.TEs[self.fr.echo == e][0] / 1000.0)
            np.testing.assert_allclose((yL if n.startswith("long") else yS)(t3), y3, atol=1e-6)
        stems = [l for l in ax.lines if l.get_color() == "#999999"]
        used = [pt for pt in p.points if pt["group"] != "excluded" and np.isfinite(pt["y"])]
        self.assertEqual(len(stems), len(used))
        want = {}                                             # each stem: from the frame's regime surface to it
        for pt in used:
            i = pt["frame"]
            yL, yS = fitrun.fit_curves(BL, BS, self.fr.nEchos, self.fr.TEs[i] / 1000.0)
            want[(round(pt["x"], 6), round(float(self.fr.TEs[i]), 6))] = (
                float((yL if pt["group"] == "long" else yS)(pt["x"])), pt["y"])
        for l in stems:
            xs, ys, zs = l.get_data_3d()
            fz, yz = want[(round(float(xs[0]), 6), round(float(ys[0]), 6))]
            self.assertAlmostEqual(zs[0], fz, places=5)
            self.assertAlmostEqual(zs[1], yz, places=5)
        labels = [h.get_label() for h in ax.get_legend().legend_handles]
        self.assertTrue(any(l.startswith("vCBV") and "(%.1f %%)" % (VCBV * 100) in l for l in labels), labels)
        self.assertTrue(any(l.startswith("frame 3") for l in labels))
        art = [a for a, fr in p.pickers.items() if 8 in fr][0]
        self.assertEqual(plotting.frame_of_pick(p, art, [list(p.pickers[art]).index(8)]), 8)
        self.assertEqual(ax.get_ylabel(), "TE [ms]")
        fr1 = fitrun.FitRun(self.fr.manifest_file)            # one echo: 3D not offered
        fr1.nEchos = 1
        self.assertFalse(plotting.can_draw_3d(fr1))
        fig3 = plt.figure()                                   # no points: a message, no error
        ax3 = fig3.add_subplot(projection="3d")
        p3 = plotting.draw_fit_panel_3d(ax3, self.fr, np.full(10, np.nan), None, None, {}, empty_text="none")
        self.assertEqual(p3.curves, [])
        for f in (fig, fig2, fig3):
            plt.close(f)

    def test_series(self):
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots()
        p = plotting.draw_series_panel(ax, [0, 5, 10], [3, 2, 1], excluded=[False, True, False], current=1)
        self.assertEqual(sorted(len(v) for v in p.pickers.values()), [1, 2])
        plt.close(fig)


class TestUnmarkedPlaceholders(unittest.TestCase):
    """Placeholders synced by Dropbox lose their attribute: the mirror's cluster listing still says what they are."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fsleyes_hemo_mirror_")
        os.makedirs(os.path.join(self.root, ".asesync"))
        os.makedirs(os.path.join(self.root, "hemoProc", "perf"))
        self.f = lambda n: os.path.join(self.root, "hemoProc", "perf", n)
        for n in ("listed.nii.gz", "listed_empty.nii.gz", "unlisted.nii.gz"):
            open(self.f(n), "w").close()
        with open(self.f("downloaded.nii.gz"), "wb") as fh:
            fh.write(b"x" * 10)
        with open(os.path.join(self.root, ".asesync", "index.tsv"), "w") as fh:
            fh.write("# asesync index v1: type\tsize\tmtime\tpath\tlink\n"
                     "d\t0\t1.0\themoProc\t\n"
                     "f\t468052\t1797615529.7\themoProc/perf/listed.nii.gz\t\n"
                     "f\t0\t1797615529.7\themoProc/perf/listed_empty.nii.gz\t\n"
                     "f\t10\t1797615529.7\themoProc/perf/downloaded.nii.gz\t\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_listing_decides(self):
        P = placeholders
        self.assertEqual(P.mirror_root(self.f("listed.nii.gz")), self.root)
        self.assertEqual(P.placeholder_info(self.f("listed.nii.gz")), (468052, 1797615529.7))   # no attribute
        self.assertFalse(P.is_empty_nifti(self.f("listed.nii.gz")))
        self.assertIsNone(P.placeholder_info(self.f("listed_empty.nii.gz")))      # empty on the cluster too
        self.assertTrue(P.is_empty_nifti(self.f("listed_empty.nii.gz")))
        self.assertIsNone(P.placeholder_info(self.f("unlisted.nii.gz")))          # not in the listing: empty
        self.assertTrue(P.is_empty_nifti(self.f("unlisted.nii.gz")))
        self.assertIsNone(P.placeholder_info(self.f("downloaded.nii.gz")))        # has data

    def test_not_in_a_mirror(self):
        d = tempfile.mkdtemp(prefix="fsleyes_hemo_plain_")
        try:
            f = os.path.join(d, "a.nii.gz")
            open(f, "w").close()
            self.assertIsNone(placeholders.mirror_root(f))
            self.assertIsNone(placeholders.placeholder_info(f))
            self.assertTrue(placeholders.is_empty_nifti(f))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_listing_reread_when_changed(self):
        self.assertIsNone(placeholders.placeholder_info(self.f("unlisted.nii.gz")))
        idx = os.path.join(self.root, ".asesync", "index.tsv")
        with open(idx, "a") as fh:
            fh.write("f\t77\t1797615529.7\themoProc/perf/unlisted.nii.gz\t\n")
        os.utime(idx, (os.path.getmtime(idx) + 5,) * 2)
        self.assertEqual(placeholders.placeholder_info(self.f("unlisted.nii.gz"))[0], 77)


class TestSessionPresets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        self.s, self.run, self.pref, _, _ = make_session(self.tmp)
        os.makedirs(os.path.join(self.s, "fits", "20260101_000000_old"))     # older run without a manifest
        # the session's records: settings names (relative to the session) and a motion QC manifest
        for d in ("preproc", "anat_ase", "motion_qc"):
            os.makedirs(os.path.join(self.s, d))
        self.base = os.path.join(self.s, "preproc", "ase_base.nii.gz")
        img = nib.Nifti1Image(np.zeros(SHAPE, np.float32), np.eye(4))
        for f in (self.base, os.path.join(self.s, "preproc", "ase_e1_proc.nii.gz"),
                  os.path.join(self.s, "preproc", "ase_e2_proc.nii.gz"),
                  os.path.join(self.s, "anat_ase", "anat_fs_aparc_aseg_ase.nii.gz"),
                  os.path.join(self.s, "anat_ase", "anat_fs_wmparc_ase.nii.gz"),
                  os.path.join(self.s, "motion_qc", "anchors_std_mc.nii.gz"),
                  os.path.join(self.s, "motion_qc", "repdiff_rms_mc.nii.gz")):
            nib.save(img, f)
        names = {"baseName": ["preproc/ase_base.nii.gz"], "aseProcName": ["preproc/ase_e%ECHO%_proc.nii.gz"],
                 "segNames_grid": ["anat_ase/anat_fs_aparc_aseg_ase.nii.gz", "anat_ase/anat_fs_wmparc_ase.nii.gz"],
                 "brainMaskName": ["preproc/ase_brain_mask.nii.gz"]}            # not made: missing
        with open(os.path.join(self.s, "manifest.json"), "w") as f:
            json.dump({"kind": "session", "layout": {"folders": ["preproc", "anat_ase", "motion_qc"], "names": names}}, f)
        with open(os.path.join(self.s, "motion_qc", "manifest.json"), "w") as f:     # cluster paths
            json.dump({"kind": "motion_qc", "files": [{"file": "/cluster/x/session_ase/motion_qc/" + n} for n in
                                                      ("anchors_std_mc.nii.gz", "repdiff_rms_mc.nii.gz")]}, f)
        os.environ["ASE_FSLEYES_PRESETS"] = os.path.join(self.tmp, "userpresets")
        presets.USER_DIR = os.environ["ASE_FSLEYES_PRESETS"]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_session_root(self):
        self.assertEqual(session.session_root(self.pref + "_OEF.nii"), self.s)
        self.assertEqual(session.find_session(os.path.dirname(self.s)), self.s)
        self.assertEqual(session.latest_run(self.s), self.run)
        self.assertEqual(session.fit_run_of(self.pref + "_OEF.nii"), self.run)

    def test_builtin_fit_review(self):
        p = presets.get("Fit review")
        with self.assertRaises(presets.NeedsRun):                      # no default run: the user chooses
            presets.resolve(p, self.s)
        entries, missing = presets.resolve(p, self.s, self.run)
        names = [os.path.basename(e.path) for e in entries]
        self.assertEqual(names[0], "ase_fit_results_aseSorted.nii.gz")
        self.assertIn("ase_fit_results_OEF.nii", names)                   # manifest path without extension
        self.assertEqual(entries[-1].path, self.base)                    # session:baseName
        self.assertTrue(entries[-1].under)
        self.assertEqual(missing, [])

    def test_session_and_motion_keys(self):
        r = lambda it: [os.path.relpath(f, self.s) for f in presets.expand(it, self.s)]
        self.assertEqual(r({"key": "session:aseProcName", "echo": 2}), ["preproc/ase_e2_proc.nii.gz"])
        self.assertEqual(r({"key": "session:aseProcName"}), [])                     # per echo: needs the echo
        self.assertEqual(r({"key": "session:segNames_grid", "select": "aparc_aseg"}),
                         ["anat_ase/anat_fs_aparc_aseg_ase.nii.gz"])
        self.assertEqual(len(r({"key": "session:segNames_grid"})), 2)
        self.assertEqual(r({"key": "motion_qc:anchors_*"}), ["motion_qc/anchors_std_mc.nii.gz"])
        _, missing = presets.resolve(presets.get("Preprocessing QC"), self.s)
        self.assertEqual(missing, [])                                          # the rest are optional

    def test_records_only(self):
        # nothing is searched for: a file the records do not name is not found, a pattern matches only where
        # it says, and a session without a manifest has no session files
        open(os.path.join(self.s, "ase_base.nii.gz"), "w").close()
        self.assertEqual(presets.expand({"pattern": "ase_base.nii.gz"}, self.s), [os.path.join(self.s, "ase_base.nii.gz")])
        self.assertEqual(presets.expand({"pattern": "ase_e1_proc.nii.gz"}, self.s), [])         # not one level down
        self.assertEqual(presets.expand({"key": "session:nope"}, self.s), [])
        self.assertEqual(presets.expand({"key": "fit:nope"}, self.s, self.run), [])
        os.remove(os.path.join(self.s, "manifest.json"))
        _, missing = presets.resolve(presets.get("Motion QC"), self.s)
        self.assertEqual(missing, ["session:aseProcName"])

    def test_builtin_perfusion(self):
        # the ASL stage's ASE-grid maps, in perf/ beside the session's ASE folder; no fit run needed
        p = presets.get("Perfusion")
        self.assertFalse(presets.needs_run(p))
        _, missing = presets.resolve(p, self.s)
        self.assertEqual(missing, ["../perf/*_space-ase_cbf.nii.gz"])        # no ASL run: said so
        perf = os.path.join(os.path.dirname(self.s), "perf")
        os.makedirs(perf)
        names = ["sub-x_ses-1_acq-pasl_space-ase_cbf.nii.gz", "sub-x_ses-1_acq-pcasl_dir-PA_space-ase_cbf.nii.gz",
                 "sub-x_ses-1_acq-pcasl_dir-PA_space-ase_att.nii.gz", "sub-x_ses-1_acq-pasl_space-T1w_cbf.nii.gz"]
        for n in names:
            open(os.path.join(perf, n), "w").close()
        entries, missing = presets.resolve(p, self.s)
        self.assertEqual(missing, [])
        self.assertEqual([os.path.basename(e.path) for e in entries], names[:3] + ["ase_base.nii.gz"])   # not T1w
        self.assertEqual([e.display.get("visible", True) for e in entries[:3]], [True, False, False])  # first CBF shown
        self.assertTrue(entries[-1].under)

    def test_all_builtins_parse(self):
        ps = presets.list_presets()
        for n in ("Layout", "Fit review", "Quality", "Preprocessing QC", "Motion QC", "Z-shim", "Perfusion"):
            self.assertIn(n, ps)
        self.assertEqual(list(ps)[0], "Layout")                          # first in the Load preset list
        self.assertEqual([n for n in ("Layout", "Fit review", "Quality", "Preprocessing QC", "Motion QC", "Z-shim")
                          if presets.needs_run(ps[n])], ["Fit review", "Quality", "Z-shim"])
        self.assertTrue(presets.needs_run({"files": [{"key": "fit:OEF"}]}))
        self.assertFalse(presets.needs_run({"files": [{"pattern": "fits/x/a.nii"}, {"key": "session:baseName"}]}))

    def test_runs(self):
        name = os.path.basename(self.run)
        self.assertEqual(session.find_run(self.s, name), self.run)
        self.assertEqual(session.find_run(self.s, self.run), os.path.abspath(self.run))
        self.assertEqual(session.find_run(self.s, session.run_tag(self.run)), self.run)
        with self.assertRaises(ValueError):
            session.find_run(self.s, "nope")
        self.assertEqual(session.run_tag("/x/fits/20261210_123300_finalQuality"), "finalQuality")
        self.assertEqual(session.run_tag("/x/fits/20261210_123300"), "20261210_123300")
        info = session.run_info(self.run)
        self.assertEqual(info["tag"], session.run_tag(self.run))
        self.assertEqual(info["date"], "2026-01-02 00:00")
        from fsleyes_hemo import loader
        self.assertEqual(loader.fit_display_name(self.pref + "_OEF.nii"), "OEF [%s]" % session.run_tag(self.run))
        self.assertIsNone(loader.fit_display_name(os.path.join(self.s, "ase_base.nii.gz")))

    def test_save_and_load_user_preset(self):
        e1 = os.path.join(self.s, "preproc", "ase_e1_proc.nii.gz")
        other = os.path.join(self.s, "preproc", "mine.nii.gz")                     # no record names it
        open(other, "w").close()
        files = [self.pref + "_OEF.nii", self.base, e1, os.path.join(self.s, "anat_ase", "anat_fs_wmparc_ase.nii.gz"),
                 os.path.join(self.s, "motion_qc", "repdiff_rms_mc.nii.gz"), other]
        p = presets.from_loaded("My view", self.s, files, ["ASE plot"], {self.pref + "_OEF.nii": {"cmap": "hot"}})
        self.assertEqual(p["files"], [{"key": "fit:OEF", "display": {"cmap": "hot"}}, {"key": "session:baseName"},
                                      {"key": "session:aseProcName", "echo": 1},
                                      {"key": "session:segNames_grid", "select": "anat_fs_wmparc_ase"},
                                      {"key": "motion_qc:repdiff_rms_mc.nii.gz"},
                                      {"pattern": os.path.join("preproc", "mine.nii.gz")}])
        f = presets.save(p)
        self.assertTrue(f.endswith("my_view.json"))
        self.assertTrue(presets.needs_run(presets.get("My view")))
        entries, missing = presets.resolve(presets.get("My view"), self.s, self.run)
        self.assertEqual([e.path for e in entries], files)
        self.assertEqual(missing, [])

    def test_fit_key_in_group_folder(self):
        # a run's file in a group folder (maps/, since 2026-12-14) is saved by its key, not tied to the run
        os.makedirs(os.path.join(self.run, "maps"))
        os.rename(self.pref + "_OEF.nii", os.path.join(self.run, "maps", "ase_fit_results_OEF.nii"))
        mf = self.pref + "_manifest.json"
        man = json.load(open(mf))
        man["paths"]["OEF"] = "/cluster/yen/ase/subj/session_ase/fits/%s/maps/ase_fit_results_OEF.nii" % (
            os.path.basename(self.run))                     # as the fit records it: absolute, on the cluster
        json.dump(man, open(mf, "w"))
        p = presets.from_loaded("x", self.s, [os.path.join(self.run, "maps", "ase_fit_results_OEF.nii")], [])
        self.assertEqual(p["files"], [{"key": "fit:OEF"}])

    def test_fit_files_only_where_recorded(self):
        """A run's file is found where its manifest records it (relocated into the run folder here), never by
        its name elsewhere in the run."""
        from fsleyes_hemo import records
        os.makedirs(os.path.join(self.run, "maps"))
        os.rename(self.pref + "_OEF.nii", os.path.join(self.run, "maps", "ase_fit_results_OEF.nii"))
        self.assertIsNone(records.fit_file(self.run, "OEF"))         # the manifest still says the run's top

    def _source(self):
        """A regional source beside the session, as hemoRegionStats.sh writes it: links in inputs/ named by
        its manifest with the cluster's absolute paths."""
        subj = os.path.dirname(self.s)
        d = os.path.join(subj, "session_src1")
        os.makedirs(os.path.join(d, "inputs"))
        ext = os.path.join(self.tmp, "ext")
        os.makedirs(ext)
        img = nib.Nifti1Image(np.zeros((4, 4, 4), np.float32), np.eye(4))
        for n in ("subjA_rest_RERt.nii.gz", "subjA_rest_HR.nii.gz", "aparc.nii.gz", "wmparc.nii.gz", "template.nii"):
            nib.save(img, os.path.join(ext, n))
        for link, target in (("RERt.nii.gz", "subjA_rest_RERt.nii.gz"), ("HR.nii.gz", "subjA_rest_HR.nii.gz"),
                             ("aparc.nii.gz", "aparc.nii.gz"), ("wmparc.nii.gz", "wmparc.nii.gz")):
            os.symlink(os.path.relpath(os.path.join(ext, target), os.path.join(d, "inputs")),
                       os.path.join(d, "inputs", link))
        rec = "/cluster/yen/ase/subj/session_src1/inputs/"
        with open(os.path.join(d, "manifest.json"), "w") as fh:
            json.dump({"kind": "regional source", "source": "src1",
                       "measures": {"RERt": {"file": rec + "RERt.nii.gz"}, "HR": {"file": rec + "HR.nii.gz"},
                                    "gone": {"file": rec + "gone.nii.gz"}},
                       "labels": [{"file": rec + "aparc.nii.gz"}, {"file": rec + "wmparc.nii.gz"}],
                       "background": os.path.join(ext, "template.nii")}, fh)
        return d

    def test_source_keys(self):
        """source:<source>.<measure glob> and .labels: the subject's regional source files as its manifest
        names them (in its order), found beside the session by the record; names from the record."""
        from fsleyes_hemo import loader, records
        d = self._source()
        self.assertEqual(sorted(records.source_records(self.s)), ["src1"])
        inp = os.path.join(d, "inputs")
        self.assertEqual(records.source_files(self.s, "*.*"),
                         [os.path.join(inp, "RERt.nii.gz"), os.path.join(inp, "HR.nii.gz")])   # gone: not there
        self.assertEqual(records.source_files(self.s, "src1.labels", select="wm"),
                         [os.path.join(inp, "wmparc.nii.gz")])
        self.assertEqual(records.source_files(self.s, "other.*"), [])
        self.assertEqual(records.source_files(self.s, "*.background"),
                         [os.path.join(self.tmp, "ext", "template.nii")])
        p = presets.get("Regional sources")
        self.assertTrue(presets.needs_source(p))
        self.assertFalse(presets.needs_source(presets.get("Fit review")))
        self.assertEqual(presets.resolve(p, self.s)[0], [])                 # no source chosen: nothing
        e, missing = presets.resolve(p, self.s, tokens=loader.source_tokens("src1"))
        self.assertEqual(missing, [])
        self.assertEqual([(os.path.basename(x.path), x.display.get("visible")) for x in e],
                         [("template.nii", None), ("aparc.nii.gz", True), ("wmparc.nii.gz", False), ("RERt.nii.gz", True),
                          ("HR.nii.gz", False)])                          # displayFirst: the first shown
        self.assertEqual(loader.source_display_name(os.path.join(inp, "HR.nii.gz")), "HR [src1]")
        self.assertEqual(loader.source_display_name(os.path.join(inp, "aparc.nii.gz")), "aparc [src1 labels]")
        self.assertIsNone(loader.source_display_name(self.base))

    def test_source_regions(self):
        """A regional source's regions: from its label volumes and LUT as the manifest names them, values from
        its table; the first label volume with a region decides at a voxel; a region is its code in any."""
        from fsleyes_hemo import regions
        d = self._source()
        ext = os.path.join(self.tmp, "ext")
        a = np.zeros((4, 4, 4), np.int16)
        a[0, 0, 0] = 10                                   # thalamus (aparc only)
        a[1, 1, 1] = 2                                    # cerebral WM: not a region of the LUT
        w = np.zeros((4, 4, 4), np.int16)
        w[1, 1, 1] = w[2, 2, 2] = 5001                    # unsegmented WM (wmparc)
        w[0, 0, 0] = 10
        nib.save(nib.Nifti1Image(a, np.eye(4)), os.path.join(ext, "aparc.nii.gz"))
        nib.save(nib.Nifti1Image(w, np.eye(4)), os.path.join(ext, "wmparc.nii.gz"))
        lut = os.path.join(self.tmp, "lut.txt")
        with open(lut, "w") as fh:
            fh.write("10\tLeft-Thalamus-Proper\n5001\tLeft-UnsegmentedWhiteMatter\n")
        os.makedirs(os.path.join(d, "tables"))
        tab = os.path.join(d, "tables", "src1_ROI_Stats.csv")
        with open(tab, "w") as fh:
            fh.write("Row,nVox,RERt,RERt_med,HR,HR_med\nLeft-Thalamus-Proper,1,0.1,0.11,0.2,0.21\n"
                     "Left-UnsegmentedWhiteMatter,2,0.3,0.31,0.4,0.41\n")
        mf = os.path.join(d, "manifest.json")
        m = json.load(open(mf))
        m.update(luts=[lut], table="/cluster/yen/ase/subj/session_src1/tables/src1_ROI_Stats.csv")
        del m["measures"]["gone"]
        json.dump(m, open(mf, "w"))
        self.assertEqual(regions.source_dir_of(os.path.join(d, "inputs", "RERt.nii.gz")), d)
        self.assertIsNone(regions.source_dir_of(self.base))
        S = regions.SourceRegions(d)
        self.assertEqual((S.kind, S.name, S.measures), ("source", "src1 (%s)" % os.path.basename(os.path.dirname(d)),
                                                         ["RERt", "HR"]))
        self.assertEqual(S.region_at((0, 0, 0)), 0)
        self.assertEqual(S.regions_at((1, 1, 1)), [1])    # aparc's 2 is no region: wmparc decides
        self.assertIsNone(S.region_at((3, 3, 3)))
        self.assertEqual(len(S.region_voxels(1)[0]), int(S.col("nVox")[1]))
        self.assertEqual(S.values(1), [("RERt", 0.3, 0.31), ("HR", 0.4, 0.41)])
        self.assertEqual(S.rows()[0]["HR"], 0.2)

    def test_key_tokens(self):
        """A key may hold a {token} (group presets: {regionalCovariate}); one without a value matches nothing."""
        it = {"key": "source:{src}.RERt"}
        self._source()
        self.assertEqual(len(presets.expand(it, self.s, tokens={"src": "src1"})), 1)
        self.assertEqual(presets.expand(it, self.s, tokens={}), [])

    def test_missing_pattern(self):
        _, missing = presets.resolve({"files": [{"pattern": "nothing*.nii"}, {"pattern": "no2", "optional": True},
                                                {"key": "session:brainMaskName"}]}, self.s)
        self.assertEqual(missing, ["nothing*.nii", "session:brainMaskName"])


class TestSidecarAndPlaceholders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sidecar_frames(self):
        f = os.path.join(self.tmp, "a.nii.gz")
        open(f, "wb").close()
        os.makedirs(os.path.join(self.tmp, "provenance"))
        with open(os.path.join(self.tmp, "provenance", "a.json"), "w") as fh:
            json.dump({"description": "d", "manifest": "m.json",
                       "frames": {"fields": ["tau_ms", "used"], "rows": [[0, True], [5, False]],
                                  "axis": {"field": "tau_ms", "unit": "ms"}}}, fh)
        sc = sidecar.load(f)
        fr = sidecar.frames(sc)
        self.assertEqual(fr.axis_unit, "ms")
        self.assertEqual(fr.column("used"), [True, False])
        self.assertEqual(fr.row(1), {"tau_ms": 5, "used": False})
        self.assertIsNone(fr.row(2))
        self.assertEqual(sidecar.manifest_path(f), os.path.join(self.tmp, "m.json"))

    def test_absolute_manifest_found_in_mirror(self):
        # a sidecar written on the cluster names the cluster path; in a mirror it is found under the mirror root
        root = os.path.join(self.tmp, "mirror")
        sess = os.path.join(root, "ase", "s1", "session_ase")
        os.makedirs(os.path.join(root, ".asesync"))
        os.makedirs(os.path.join(sess, "preproc", "provenance"))
        f = os.path.join(sess, "preproc", "a.nii.gz")
        open(f, "wb").close()
        open(os.path.join(sess, "manifest.json"), "w").close()
        remote = "/no/such/cluster/yen/ase/s1/session_ase/manifest.json"
        with open(os.path.join(sess, "preproc", "provenance", "a.json"), "w") as fh:
            json.dump({"file": "/no/such/cluster/yen/ase/s1/session_ase/preproc/a.nii.gz", "manifest": remote}, fh)
        self.assertEqual(sidecar.manifest_path(f), os.path.join(sess, "manifest.json"))
        # a recorded path found neither here nor in the mirror is returned as recorded
        gone = "/no/such/cluster/elsewhere/other.json"
        with open(os.path.join(sess, "preproc", "provenance", "a.json"), "w") as fh:
            json.dump({"manifest": gone}, fh)
        self.assertEqual(sidecar.manifest_path(f), gone)

    def test_placeholder(self):
        f = os.path.join(self.tmp, "p.nii.gz")
        open(f, "wb").close()
        self.assertFalse(placeholders.is_placeholder(f))
        self.assertTrue(placeholders.is_empty_nifti(f))
        try:
            os.setxattr(f, placeholders.XATTR, b"123456\t1700000000")
        except (OSError, AttributeError):
            self.skipTest("no user extended attributes on this file system")
        self.assertEqual(placeholders.placeholder_info(f), (123456, 1700000000.0))
        self.assertFalse(placeholders.is_empty_nifti(f))
        self.assertEqual(placeholders.human(123456), "123.5 KB")

    def test_progress(self):
        """asepull's rsync progress lines (--info=progress2 --human-readable: powers of 1000)."""
        p = placeholders.parse_progress("           849KB 100%   1.14MB/s    0:00:00 (xfr#1, to-chk=0/7)")
        self.assertEqual((p["done"], p["pct"], p["rate"], p["eta"]), (849e3, 100, 1.14e6, "0:00:00"))
        p = placeholders.parse_progress("     12,345,678  38%    4.51MB/s    0:00:05")
        self.assertEqual((p["done"], p["pct"]), (12345678, 38))
        self.assertIsNone(placeholders.parse_progress("1 file, 849.2 kB, about 2 s at 494.9 kB/s"))
        self.assertIsNone(placeholders.parse_progress("* Authorized access only!"))
        self.assertEqual(placeholders.progress_text(placeholders.parse_progress("12.3M  38%  4.51MB/s  0:00:05"),
                                                    32.4e6), "12.3 MB of 32.4 MB (38%)\n4.5 MB/s, about 0:00:05 left")

    def test_pull_streaming(self):
        """Lines split at carriage returns and newlines, as they arrive; the exit code and the last other lines."""
        from unittest import mock
        script = ("import sys,time; w=sys.stdout.write; w('banner\\n'); sys.stdout.flush(); "
                  "w('\\r  1.00M  50%  2.00MB/s  0:00:01'); sys.stdout.flush(); "
                  "w('\\r  2.00M 100%  2.00MB/s  0:00:00\\n'); w('Downloaded 1 file\\n'); sys.exit(3)")
        lines = []
        with mock.patch.object(placeholders, "pull_command", return_value=[sys.executable, "-c", script]):
            rc, tail = placeholders.pull_streaming(["x"], lines.append)
        self.assertEqual(rc, 3)
        self.assertEqual([placeholders.parse_progress(x)["pct"] for x in lines if placeholders.parse_progress(x)],
                         [50, 100])
        self.assertEqual(tail, "banner\nDownloaded 1 file")

    def test_session_from_records(self):
        """Folder names come from the records: the fit runs folder from the session manifest's fitRuns (the
        setting ase.files.fitsSubdir), the subject from its "session", the session folder by its record."""
        from fsleyes_hemo import loader
        subj = os.path.join(self.tmp, "subjX")
        s = os.path.join(subj, "my_session")                          # paths.aseSubjDir need not be session_ase
        run = os.path.join(s, "fitruns", "20261214_000000_t")
        os.makedirs(os.path.join(run, "maps"))
        with open(os.path.join(s, "manifest.json"), "w") as fh:
            json.dump({"kind": "session", "session": "subj_X_001",
                       "fitRuns": ["/cluster/yen/ase/subjX/my_session/fitruns/20261201_000000_old"]}, fh)
        with open(os.path.join(run, "r_manifest.json"), "w") as fh:
            json.dump({"taus_full": [], "paths": {"OEF": "/cluster/yen/ase/subjX/my_session/fitruns/"
                                                         "20261214_000000_t/maps/r_OEF.nii.gz"}}, fh)
        oef = os.path.join(run, "maps", "r_OEF.nii.gz")
        open(oef, "wb").close()
        self.assertEqual(session.find_session(subj), s)
        self.assertEqual(session.fits_dir(s), os.path.join(s, "fitruns"))
        self.assertEqual(session.fit_runs(s), [run])                   # found although not in fitRuns (newer)
        self.assertEqual(session.fit_run_of(oef), run)
        self.assertEqual(session.subject_of(s), "subj_X_001")
        self.assertEqual(loader.fit_display_name(oef), "OEF [t]")      # a maps/ file: its run's tag

    def test_files_panel_lists_run_subfolders(self):
        """Fit runs laid out in group folders (maps/ model/ ..., since 2026-12-14) are listed with their files;
        provenance folders are not."""
        try:
            from fsleyes_hemo.panels import ASEFilesPanel
        except Exception as e:                          # noqa: BLE001
            self.skipTest("FSLeyes not importable: %s" % e)
        s = os.path.join(self.tmp, "subj", "session_ase")
        flat = os.path.join(s, "fits", "20261201_000000_old")
        new = os.path.join(s, "fits", "20261214_000000_new")
        for f in (os.path.join(s, "preproc", "ase_base.nii.gz"), os.path.join(flat, "r_OEF.nii.gz"),
                  os.path.join(new, "maps", "r_OEF.nii.gz"), os.path.join(new, "model", "r_aseSorted.nii.gz"),
                  os.path.join(new, "maps", "provenance", "x.nii.gz")):
            os.makedirs(os.path.dirname(f), exist_ok=True)
            open(f, "wb").close()
        for r in (flat, new):
            with open(os.path.join(r, "r_manifest.json"), "w") as fh:
                json.dump({"taus_full": [], "paths": {}}, fh)
        os.makedirs(os.path.join(s, "fits", "not_a_run"))              # no fit record: not listed
        open(os.path.join(s, "ase_hdr.json"), "w").close()
        g = dict(ASEFilesPanel.list_files(s))
        self.assertEqual(list(g), ["preproc", "fits/20261214_000000_new", "fits/20261201_000000_old"])
        self.assertEqual([os.path.relpath(f, new) for f in g["fits/20261214_000000_new"]],
                         ["maps/r_OEF.nii.gz", "model/r_aseSorted.nii.gz"])

    def test_pull_command(self):
        cmd = placeholders.pull_command(["x"])
        self.assertEqual(cmd[-1], "x")


class TestLaunch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_")
        self.s, self.run, self.pref, _, _ = make_session(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_command_for_subject_and_file(self):
        from fsleyes_hemo import launch
        cmd, script = launch.build_command(os.path.dirname(self.s), fsleyes="/bin/true")
        try:
            self.assertEqual(cmd[:2], ["/bin/true", "--showAllPlugins"])
            self.assertEqual(cmd[-2:], ["-r", script])
            txt = open(script).read()
            self.assertIn(self.s, txt)
            self.assertIn('"extra": []', txt)
            self.assertIn('"run": null', txt)
            self.assertIn('"preset": "Layout"', txt)                      # default: no volumes
            compile(txt, script, "exec")
        finally:
            os.unlink(script)
        cmd, script = launch.build_command(self.run, fsleyes="/bin/true")   # a fit run folder: Fit review
        try:
            self.assertIn('"preset": "Fit review"', open(script).read())
        finally:
            os.unlink(script)
        f = self.pref + "_R2.nii"
        cmd, script = launch.build_command(f, preset="Z-shim", fsleyes="/bin/true")
        try:
            txt = open(script).read()
            self.assertIn(f, txt)
            self.assertIn("Z-shim", txt)
            self.assertIn('"run": "%s"' % self.run, txt)
        finally:
            os.unlink(script)
        cmd, script = launch.build_command(self.s, preset="Fit review", fsleyes="/bin/true",
                                           run=session.run_tag(self.run))                 # --run <tag>
        try:
            self.assertIn('"run": "%s"' % self.run, open(script).read())
        finally:
            os.unlink(script)
        cmd, script = launch.build_command(self.s, preset="Fit review", fsleyes="/bin/true")  # asked in FSLeyes
        try:
            self.assertIn('"run": null', open(script).read())
        finally:
            os.unlink(script)
        with self.assertRaises(ValueError):
            launch.build_command(self.s, preset="Fit review", fsleyes="/bin/true", run="nope")
        # --source: checked against the subject's regional sources (their records)
        sd = os.path.join(os.path.dirname(self.s), "session_src1")
        os.makedirs(sd)
        with open(os.path.join(sd, "manifest.json"), "w") as fh:
            json.dump({"kind": "regional source", "source": "src1", "measures": {}}, fh)
        cmd, script = launch.build_command(self.s, preset="Regional sources", fsleyes="/bin/true", source="src1")
        try:
            self.assertIn('"source": "src1"', open(script).read())
        finally:
            os.unlink(script)
        with self.assertRaises(ValueError):
            launch.build_command(self.s, preset="Regional sources", fsleyes="/bin/true", source="nope")

    def test_errors(self):
        from fsleyes_hemo import launch
        with self.assertRaises(ValueError):
            launch.build_command(self.tmp, fsleyes="/bin/true")
        with self.assertRaises(KeyError):
            launch.build_command(self.s, preset="no such preset", fsleyes="/bin/true")


class TestAxesSwapped(unittest.TestCase):
    """The loader switches FSLeyes to world space for a reference image whose voxel axes are out of order."""

    def test_axis_order(self):
        from fsleyes_hemo import loader
        lia = np.array([[-1, 0, 0, 131], [0, 0, 1, -121], [0, -1, 0, 218], [0, 0, 0, 1]], float)
        self.assertTrue(loader.axes_swapped(lia))                       # FreeSurfer conformed grid
        self.assertFalse(loader.axes_swapped(np.diag([-2.0, 2, 3, 1])))  # flips only
        t = np.deg2rad(20)
        rot = np.array([[1, 0, 0, 0], [0, np.cos(t), -np.sin(t), 0], [0, np.sin(t), np.cos(t), 0], [0, 0, 0, 1]])
        self.assertFalse(loader.axes_swapped(rot @ np.diag([-2.0, 2, 3, 1])))  # oblique, axes in order


if __name__ == "__main__":
    unittest.main()
