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
        tmp = tempfile.mkdtemp(prefix="fsleyes_ase_gui_")
        try:
            s, run, pref, data, aff = test_core.make_session(tmp)
            nib.save(nib.Nifti1Image(np.random.rand(*test_core.SHAPE).astype(np.float32), aff),
                     os.path.join(s, "ase_base.nii.gz"))
            here = os.path.dirname(os.path.abspath(__file__))
            repo = os.path.dirname(os.path.dirname(here))
            subprocess.run([sys.executable, os.path.join(repo, "BashFiles", "aseProvenance.py"), "backfill", s],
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
            for k in ("err1", "err2", "err3"):
                self.assertNotIn(k, r, r.get(k))
            self.assertEqual(r["views"], ["OrthoPanel", "ASEPlotView"])
            self.assertIn("ASEInfoPanel", r["controls"])
            import re
            self.assertEqual(re.findall(r"-?\d+", r["vox"])[:3], ["3", "2", "1"])   # list or tuple by version
            self.assertTrue(r["readout"].startswith("Signal"))
            self.assertEqual(r["zoom_kept"], [5.0, 25.0])                    # zoom kept on a cursor move
            self.assertNotEqual(r["zoom_home"], [5.0, 25.0])                 # Home: autoscale again
            self.assertEqual(r["roi_regions"], ["GM (50%)", "WM (25%)"])
            self.assertIn("ROI GM", r["after_region"])
            self.assertIn("Volume 4 of 10", r["info_text"])
            self.assertEqual(os.path.realpath(r["files_session"]), os.path.realpath(s))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
