"""Where the lobe groups of the CBF figures are: one subject's left pial surface, aparc regions colored by lobe.

Usage: $FSLDIR/bin/python Scripts/cbfLobeMap.py <fsrecon subject dir> <out.png>
Reads <dir>/surf/lh.pial (or lh.pial.T1) and <dir>/label/lh.aparc.annot; writes only <out.png>.
"""
import os, sys
import numpy as np, nibabel.freesurfer as fs, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch
from matplotlib.collections import PolyCollection
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cbfLobes import LOBES, LC, lobe_of

SUBJ, OUT = sys.argv[1:3]
surf = next(p for p in ("lh.pial", "lh.pial.T1") if os.path.getsize(os.path.join(SUBJ, "surf", p)) > 100)
v, f = fs.read_geometry(os.path.join(SUBJ, "surf", surf))
lab, _, names = fs.read_annot(os.path.join(SUBJ, "label", "lh.aparc.annot"))
names = [n.decode() for n in names]
vcol = np.array([to_rgb(LC[lobe_of(names[l])]) if l >= 0 and lobe_of(names[l]) else (.78, .78, .78) for l in lab])

tri = v[f]
fcol = vcol[f].mean(1)                                          # face color: mean of its vertices
nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
# (title, toward the viewer, screen right, screen up) in surface RAS: x right, y anterior, z superior
VIEWS = [("Lateral (outer face; front on the left)", (-1, 0, 0), (0, -1, 0), (0, 0, 1)),
         ("Medial (inner face; front on the right)", (1, 0, 0), (0, 1, 0), (0, 0, 1)),
         ("Ventral (from below; front at the top)", (0, 0, -1), (-1, 0, 0), (0, 1, 0))]
fig, axs = plt.subplots(1, 3, figsize=(13, 4.6), layout="constrained", gridspec_kw={"width_ratios": [1.25, 1.25, .75]})
for a, (title, eye, right, up) in zip(axs, VIEWS):
    eye, right, up = (np.array(t, float) for t in (eye, right, up))
    shade = .35 + .65 * np.clip(nrm @ eye, 0, 1)                # light from the viewer
    order = np.argsort((tri.mean(1) @ eye))                     # painter's order: far faces first
    xy = np.stack([tri @ right, tri @ up], -1)[order]
    col = np.clip(fcol * shade[:, None], 0, 1)[order]
    a.add_collection(PolyCollection(xy, facecolors=col, edgecolors=col, linewidths=.15, antialiased=False))
    a.set_xlim(xy[..., 0].min() - 2, xy[..., 0].max() + 2); a.set_ylim(xy[..., 1].min() - 2, xy[..., 1].max() + 2)
    a.set_aspect("equal"); a.set_axis_off(); a.set_title(title, fontsize=10)
hs = [Patch(fc=LC[k], ec="none", label=k) for k in LOBES] + [Patch(fc=(.78, .78, .78), label="not a cortical region (medial wall)")]
fig.legend(handles=hs, loc="outside lower center", ncol=4, frameon=False, fontsize=9.5)
fig.suptitle("The lobe groups of figure 3 on one subject's left hemisphere (FreeSurfer Desikan regions; both hemispheres are grouped the same way)",
             x=.01, ha="left", fontsize=11)
fig.savefig(OUT, dpi=170)
print("written", OUT)
