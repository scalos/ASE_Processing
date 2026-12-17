"""Gray-white contrast on the CBF maps themselves: one axial slice per subject, relative CBF (cortical GM median = 1).

The ASL consensus (Alsop 2015) treats gray-white contrast as a visual quality check; this puts the subjects at the
two ends of the PASL range next to a young pCASL subject, on one color scale.

Usage: $FSLDIR/bin/python Scripts/cbfContrastMaps.py <mirror> <cbf_index_subjects.csv> <out.png>
Reads <mirror>/ase/<subj>/session_asl/{maps/rCBF_<seq>.nii.gz, inputs/anat_fs_brain_al.nii.gz,
inputs/anat_fs_aparc_aseg_al.nii.gz} (pull them first); writes only <out.png>.
"""
import os, sys
import numpy as np, pandas as pd, nibabel as nb, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MIRROR, SUBJ_CSV, OUT = sys.argv[1:4]
PANELS = [("bch039_250726", "pCASL"), ("bch045_250823", "PASL"), ("mdh205_250807", "PASL"), ("mdh202_250803", "PASL")]
HALF = 92                                                      # half-width of the square crop (mm)
WM = (2, 41)                                                   # FreeSurfer cerebral white matter
S = pd.read_csv(SUBJ_CSV).set_index("subject")


def load(path):
    return np.asarray(nb.as_closest_canonical(nb.load(path)).dataobj, dtype=np.float32)   # RAS: [x, y, z]


fig, ax = plt.subplots(1, len(PANELS), figsize=(13, 4.6), layout="constrained")
for a, (subj, seq) in zip(ax, PANELS):
    d = os.path.join(MIRROR, "ase", subj, "session_asl")
    r = load(os.path.join(d, "maps", "rCBF_%s.nii.gz" % seq.lower()))
    t1 = load(os.path.join(d, "inputs", "anat_fs_brain_al.nii.gz"))
    seg = load(os.path.join(d, "inputs", "anat_fs_aparc_aseg_al.nii.gz")).astype(int)
    wm = np.isin(seg, WM)
    z = int(np.argmax(wm.sum(axis=(0, 1))))                    # slice with the most cerebral WM (centrum semiovale)
    sl = lambda v: np.rot90(v[:, :, z])                        # neurological view: anterior up, left on the left
    brain = sl(t1) > 0
    rows, cols = np.where(brain)
    cr, cc = (rows.min() + rows.max()) // 2, (cols.min() + cols.max()) // 2   # same-size square on the brain center
    crop = (slice(cr - HALF, cr + HALF), slice(cc - HALF, cc + HALF))
    a.imshow(sl(t1)[crop], cmap="gray", interpolation="nearest")
    m = np.where(brain & np.isfinite(sl(r)), sl(r), np.nan)[crop]
    im = a.imshow(m, cmap="inferno", vmin=0, vmax=1.6, interpolation="nearest")
    a.contour(sl(wm.astype(float))[crop], levels=[.5], colors="#4fc3f7", linewidths=.6)
    p = S.loc[subj]
    a.set_title("%s, age %d\nGM/WM = %.2f" % (seq, p.age, p.gm_wm), fontsize=10.5)
    a.set_xticks([]); a.set_yticks([])
cb = fig.colorbar(im, ax=ax, shrink=.8, pad=.01)
cb.set_label("CBF relative to the subject's cortical GM median")
fig.suptitle("Relative CBF on each subject's slice with the most white matter. Blue line: FreeSurfer white-matter boundary; grey: no ASL value (0: outside the field of view, or no signal)", x=.01, ha="left", fontsize=11)
fig.savefig(OUT, dpi=200)
print("written", OUT)
