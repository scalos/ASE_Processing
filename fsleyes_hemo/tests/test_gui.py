"""GUI smoke test: FSLeyes (headless, under xvfb-run) loads the Fit review preset of a synthetic session,
opens the ASE plot and panels, moves the cursor, switches to ROI mode, shows a region. Runs only when
FSLeyes is importable and xvfb-run (or a display) is available; screenshots go to $ASE_GUI_OUT if set."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import nibabel as nib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_core  # noqa: E402

try:
    import fsleyes  # noqa: F401
    HAVE_FSLEYES = True
except Exception:                                      # noqa: BLE001
    HAVE_FSLEYES = False


@unittest.skipUnless(HAVE_FSLEYES and (shutil.which("xvfb-run") or os.environ.get("DISPLAY")),
                     "needs FSLeyes and xvfb-run or a display")
class TestGUI(unittest.TestCase):
    def test_fit_review(self):
        tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_gui_")
        try:
            s, run, pref, data, aff = test_core.make_session(tmp)
            os.makedirs(os.path.join(s, "preproc"))                     # where the settings put it (backfill records it)
            nib.save(nib.Nifti1Image(np.random.rand(*test_core.SHAPE).astype(np.float32), aff),
                     os.path.join(s, "preproc", "ase_base.nii.gz"))
            here = os.path.dirname(os.path.abspath(__file__))
            repo = os.path.dirname(os.path.dirname(here))
            subprocess.run([sys.executable, os.path.join(repo, "lib", "hemoProvenance.py"), "backfill", s],
                           check=True, stdout=subprocess.DEVNULL)
            out = os.path.join(os.environ.get("ASE_GUI_OUT") or tmp, "res.json")
            fsl = os.path.join(os.path.dirname(sys.executable), "fsleyes")
            cmd = [fsl if os.path.isfile(fsl) else "fsleyes", "--showAllPlugins", "-r",
                   os.path.join(here, "gui_runscript.py")]
            if not os.environ.get("DISPLAY"):
                cmd = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + cmd
            env = dict(os.environ, ASE_S=s, ASE_OUT=out)
            subprocess.run(cmd, env=env, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            r = json.load(open(out))
            for k in ("err1", "err2", "err3", "err4"):
                self.assertNotIn(k, r, r.get(k))
            self.assertEqual(r["views"], ["OrthoPanel", "ASEPlotView"])
            self.assertNotIn("log_errors", r, r.get("log_errors"))           # also after reloading the preset
            self.assertEqual(r["drawn_bottom_first"][0], "ase_base")         # "under", without remove/insert
            self.assertEqual(r["after_reload"], len(r["overlays"]))         # Load preset replaces, no duplicates
            self.assertIn("OEF [a]", r["display_names"])                     # fit maps carry their run's tag
            self.assertIn("ase_base", r["display_names"])
            self.assertFalse(r["dialog_ok_enabled_before"])                  # no run preselected, OK disabled
            self.assertIsNone(r["dialog_selected_before"])
            self.assertTrue(r["dialog_ok_enabled_after"])
            self.assertEqual(r["after_dialog"], len(r["overlays"]))         # the chosen run loaded
            self.assertIn("ASERegionsPanel", r["controls"])                 # Fit review opens the regions panel
            self.assertNotIn("ASEInfoPanel", r["controls"])
            self.assertNotIn("ASEManifestPanel", r["controls"])
            import re
            self.assertEqual(re.findall(r"-?\d+", r["vox"])[:3], ["3", "2", "1"])   # list or tuple by version
            self.assertTrue(r["readout"].startswith("Signal"))
            self.assertEqual(r["zoom_kept"], [5.0, 25.0])                    # zoom kept on a cursor move
            self.assertNotEqual(r["zoom_home"], [5.0, 25.0])                 # Home: autoscale again
            self.assertTrue(r["v3d_shown"])                                    # 3D offered in Voxel mode
            self.assertEqual(r["v3d_axes"], ["3d"])
            self.assertEqual((r["v3d_panels"], r["v3d_curves"]), (1, 4))       # picking and CSV keep working
            self.assertEqual(r["v3d_kept"], [15, 20])                          # rotation kept as the cursor moves
            self.assertEqual(r["v3d_stack"], ["3d"])                           # Stack: still the one run in 3D
            self.assertEqual(r["v3d_off"], ["rectilinear"])
            self.assertEqual(r["roi3d"][0], ["3d"])
            self.assertIn("ROI", r["roi3d"][1][0])
            self.assertEqual(r["roi_regions"], ["GM (50%)", "WM (25%)"])
            self.assertEqual(r["roi_anat_regions"], ["GM (50%)", "WM (25%)"])     # anatomy selected: same run
            self.assertEqual(r["bar_labels"], ["Plot", "Region", "Show", "Zoom"])     # ROI mode's labelled controls
            self.assertTrue(r["download_hidden"])                                    # aseSorted is downloaded
            self.assertIn("ROI GM", r["after_region"])
            self.assertIn("Volume 4 of 10", r["info_text"])
            self.assertEqual(os.path.realpath(r["files_session"]), os.path.realpath(s))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(HAVE_FSLEYES and (shutil.which("xvfb-run") or os.environ.get("DISPLAY")),
                     "needs FSLeyes and xvfb-run or a display")
class TestGUIGroup(unittest.TestCase):
    def test_group_and_regions(self):
        import test_regions
        tmp = tempfile.mkdtemp(prefix="fsleyes_hemo_gui_")
        try:
            bg = os.path.join(tmp, "brain.nii.gz")
            nib.save(nib.Nifti1Image(np.random.rand(*test_regions.GSHAPE).astype(np.float32), test_regions.GAFF), bg)
            g = test_regions.make_group(tmp, background=bg)
            pv = np.full(test_regions.GSHAPE, 0.01, np.float32)
            pv[0, 0, 0] = np.nan                                         # outside the painted regions
            nib.save(nib.Nifti1Image(pv, test_regions.GAFF), os.path.join(g, "painted", "painted_OEF_age_p.nii.gz"))
            s, run, pref, data, aff = test_core.make_session(os.path.join(tmp, "s"))
            here = os.path.dirname(os.path.abspath(__file__))
            out = os.path.join(os.environ.get("ASE_GUI_OUT") or tmp, "res_group.json")
            fsl = os.path.join(os.path.dirname(sys.executable), "fsleyes")
            cmd = [fsl if os.path.isfile(fsl) else "fsleyes", "--showAllPlugins", "-r",
                   os.path.join(here, "gui_group_runscript.py")]
            if not os.environ.get("DISPLAY"):
                cmd = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + cmd
            env = dict(os.environ, ASE_G=g, ASE_RUN=run, ASE_OUT=out, ASE_SUBJ_FILTER="GM")
            subprocess.run(cmd, env=env, timeout=150, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(out) as fh:
                r = json.load(fh)
            for k in ("err1", "err2", "err3", "err4"):
                self.assertNotIn(k, r, r.get(k))
            self.assertEqual(r["visible"], ["brain", "painted_OEF_age_t"])
            self.assertEqual(r["clip"], "painted_OEF_age_p")
            self.assertEqual(r["clipRange"], [0.0, 0.05])
            self.assertEqual(r["clip_nan"], 0)                             # NaN would pass the clipping
            self.assertEqual(r["clipRange_after"], [0.0, 0.05])            # kept when outlines are added
            self.assertEqual(r["regions_type"], "label")
            self.assertEqual(r["regions_lut"], "painted_regions.lut")
            self.assertEqual(r["n_all"], 3)
            self.assertEqual(r["first"], "L caudal anterior cingulate")      # sorted by p
            self.assertEqual(r["n_filtered"], 1)
            self.assertEqual(r["cursor_region"], "ctx-lh-caudalanteriorcingulate")
            self.assertEqual(r["outline"], ["Region: L caudal anterior cingulate"])
            self.assertEqual(r["selected_after"], "painted_OEF_age_t")       # the outline does not take it
            self.assertEqual(r["click_sel"], r["click_target"])
            self.assertEqual(len(r["outline2"]), 1)                          # one outline, moved
            self.assertEqual(len(r["outline3"]), 2)                          # after Keep: a second one
            self.assertTrue(r["subj_label"].startswith("Fit run"))
            self.assertEqual(r["subj_rows"], ["GM"])
            self.assertEqual(r["plot_mode"], 1)
            self.assertEqual(r["plot_region"], "GM (100%)")
            self.assertIn("age: beta per decade", r["details"])
            self.assertEqual(r["gplot_mode"], 2)                              # choosing a group region: Group
            self.assertEqual(r["gplot_region"], "L caudal anterior cingulate")
            self.assertEqual((r["gplot_stat"], r["gplot_term"]), ("OEF", "age (per decade)"))
            self.assertEqual(r["gplot_points"], 8)
            self.assertTrue(r["gplot_run_btn"])
            self.assertFalse(r["gplot_adj_age"])                               # Adjusted: categorical terms only
            self.assertEqual(r["gplot_marker_default"], [True, "sex", ["group ctrl, sex 1", "group ctrl, sex 2",
                                                                    "group mdt, sex 1", "group mdt, sex 2"]])
            self.assertEqual(r["gplot_marker_none"], ["group ctrl", "group mdt"])   # Marker by: one marker
            self.assertTrue(r["gplot_adj_sex"])
            self.assertIn("adjusted mean", r["gplot_sex_lines"])
            self.assertTrue(r["g3d_other_hidden"])                             # 3D off: no second axis choice
            self.assertEqual(r["g3d_axes"], "3d")
            self.assertEqual(r["g3d_other"], [True, ["age"], "age"])
            self.assertTrue(r["g3d_adj"])
            self.assertEqual(r["g3d_coords"], ["x_plotted", "y_plotted", "z_plotted", "z_slid_to_mean_age"])
            self.assertEqual(r["g3d_default"], [30, -60])                      # matplotlib's standard view
            self.assertEqual(r["g3d_kept"], [12, 40, True])                    # new axes, same rotation
            self.assertEqual(r["g3d_home"], [30, -60])
            self.assertEqual(r["narrow_toolbar"], [True, True, True])          # wrapped below, inside the panel
            self.assertEqual(r["g3d_off"], [True, False, True])                # 2D sex_2: Adjusted again
            self.assertTrue(r["gplot_set_run"])
            self.assertIn("age: p", r["gplot_readout"])
            self.assertEqual(r["gplot_to_panel"][0], r["gplot_to_panel"][1])   # plot -> panel in step
            self.assertTrue(r["subj_compare"].endswith(os.path.basename(g)))   # the group run opened earlier
            self.assertTrue(r["subj_compare_shown"])
            self.assertTrue(r["show_shown"])                                   # fit run and group run: Show offered
            self.assertEqual(r["show_before"], "Subject")
            self.assertEqual(r["show_group"][0], "group")
            self.assertNotIn("not displayed", r["show_group"][1])              # both loaded: each on its own images
            self.assertEqual(r["show_group"][2], 3)                            # the group run's regions
            self.assertEqual(r["show_kept"], "group")                          # the choice stays
            self.assertEqual(r["show_group_hidden"][0], "group")               # its files removed: still listed
            self.assertIn("not displayed", r["show_group_hidden"][1])
            self.assertTrue(r["show_group_hidden"][2])
            self.assertEqual(r["show_group_select"], [0, True, True])          # no outline, no cursor; details
            self.assertEqual(r["show_fit"][0], "subject")
            self.assertNotIn("not displayed", r["show_fit"][1])
            self.assertIn("region not in the group table", r["subj_details"])   # GM is not a group region
            self.assertEqual(r["dlg_group"], {"kind": "group", "presets": ["Group statistics", "Regional covariate"], "runs_shown": False,
                                              "ok": True})
            self.assertEqual(r["dlg_session_presets"][0], "Layout")
            self.assertNotIn("Group statistics", r["dlg_session_presets"])
            self.assertIn("Regional sources", r["dlg_session_presets"])
            self.assertNotIn("Regional covariate", r["dlg_session_presets"])
            self.assertEqual(r["dlg_layout"], {"runs_shown": False, "ok": True})
            self.assertEqual(r["dlg_fit"], {"runs_shown": True, "ok": False})     # run list only when needed
            self.assertTrue(r["dlg_fit_ok_after"])
            self.assertEqual(r["dlg_fit_run"], run)
            self.assertEqual(r["dlg_sources"], {"runs_shown": False, "ok": False, "sources_shown": True,
                                                "listed": [["src1", "RERt, HR"]]})    # nothing preselected
            self.assertEqual(r["dlg_sources_after"], [True, "src1", None])
            self.assertFalse(r["dlg_fit_sources_shown"])                          # source list only when needed
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
