"""Quality-mask flag rates per criterion, for the fixed calibration regions and for every ROI.

Writes one JSON for the meeting page's "add a region" table (docs/meetings/index.html):

  fixed: the calibration figure's regions (clean deep WM, brain, inferior third, susceptibility and
         superior cortex), from calibrateQuality's flagRates.csv: sets "calibrated" and
         "calibrated+imErrS0", one run tag, median over the validation subjects.
  rois:  every ROI of the cohort fits (fit tag), from each subject's qualityFlags, imErrS0 map and
         roiMembership: occupancy-weighted share of the ROI's voxels flagged by each bit, as the fit's
         fracExcl_b* columns, median over the same validation subjects. Bit 10 (imErr / S0) is off in
         the fits, so it is applied here at the calibrated threshold.

Run with any Python that has numpy, pandas and nibabel (FSL's does):
  $FSLDIR/bin/python Scripts/roiFlagRates.py <calibration dir> <data root> <fit tag> <out.json>
"""
import glob
import json
import os
import sys

import nibabel as nib
import numpy as np
import pandas as pd

BITS = [(0, "implausible"), (1, "quadSign"), (2, "vcbvZ"), (3, "lowSNR"), (4, "csf"), (5, "vein"),
        (6, "zshimEdge"), (7, "zshimEcho"), (8, "zshimFrac")]
FIXED = ["cleanDeepWM", "brain", "inferior", "suscCortex", "superiorCortex"]


def fit_file(run_dir, name):
    """A fit run's file (ase_fit_results_<name>): in its group folders (runs since 2026-12-14) or flat."""
    for g in ("", "maps", "model", "quality", "zshim", "tables"):
        f = os.path.join(run_dir, g, "ase_fit_results_" + name)
        if os.path.isfile(f):
            return f
    raise FileNotFoundError(f"no ase_fit_results_{name} in {run_dir}")


def main(cal_dir, root, tag, out, run="dB"):
    subj = pd.read_csv(os.path.join(cal_dir, "subjects.csv"))
    valid = sorted(subj.loc[subj.role == "valid", "subject"].unique())
    th = pd.read_csv(os.path.join(cal_dir, "thresholds.csv"))
    th = th[th.run.str.endswith("-" + run) & (th.criterion == "imErrS0") & (th.pct == 99)]
    thr = float(round(th.pooled.iloc[0], 3))                   # 0.061, as imErrS0_max in decisions.md

    F = pd.read_csv(os.path.join(cal_dir, "flagRates.csv"))
    F = F[F.run.str.endswith("-" + run) & (F.role == "valid") & F.tissue.isin(FIXED)]
    def fixed(set_, crit):
        g = F[(F.set == set_) & (F.criterion == crit)].groupby("tissue").fracFlagged.median()
        return [round(100 * g.get(t, np.nan), 1) for t in FIXED]
    rows = {name: fixed("calibrated", name) for _, name in BITS}
    rows["imErrS0"] = fixed("calibrated+imErrS0", "imErrS0")
    rows["combined"] = fixed("calibrated", "combined")
    rows["combinedImErrS0"] = fixed("calibrated+imErrS0", "combined")

    per = []                                                   # one table per subject: ROI x row
    for s in valid:
        fits = sorted(glob.glob(os.path.join(root, s, "session_ase", "fits", "*_" + tag)))
        assert fits, f"no {tag} fit for {s}"
        q = np.asarray(nib.load(fit_file(fits[-1], "qualityFlags.nii.gz")).dataobj).astype(np.int64).ravel(order="F")
        e = np.asarray(nib.load(fit_file(fits[-1], "imErrS0.nii.gz")).dataobj, dtype=float).ravel(order="F")
        names = pd.read_csv(fit_file(fits[-1], "ROI_Stats.csv")).Row.tolist()
        M = pd.read_csv(fit_file(fits[-1], "roiMembership.csv.gz"))
        v = M.voxel.values - 1                                 # MATLAB linear index, column-major
        cols = {name: ((q[v] >> b) & 1) > 0 for b, name in BITS}
        cols["imErrS0"] = e[v] > thr
        cols["combined"] = (q[v] & 0x1FF) > 0                  # the enabled bits 0-8
        cols["combinedImErrS0"] = cols["combined"] | cols["imErrS0"]
        W = pd.DataFrame({k: x * M.frac.values for k, x in cols.items()})
        W["frac"], W["region"] = M.frac.values, M.region.values
        g = W.groupby("region").sum()
        t = g[list(cols)].div(g.frac, axis=0)
        t.index = [names[i - 1] for i in t.index]
        per.append(t)
    keys = list(per[0].columns)
    med = pd.concat(per).groupby(level=0).median()             # median over subjects with the ROI
    n = pd.concat(per).groupby(level=0).size()
    order = per[0].index.tolist()
    rois = {r: {"n": int(n[r]), "v": [round(100 * med.loc[r, k], 1) for k in keys]} for r in order}

    json.dump({"source": {"calibration": cal_dir.split("ase/")[-1], "fitTag": tag, "run": run,
                          "subjects": valid, "imErrS0_max": thr},
               "rows": keys, "fixedRegions": FIXED, "fixed": rows, "rois": rois},
              open(out, "w"), separators=(",", ":"))
    print(f"{len(rois)} ROIs, {len(valid)} validation subjects -> {out}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
