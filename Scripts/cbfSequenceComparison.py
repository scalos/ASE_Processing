"""Whole-brain CBF per subject, pCASL against PASL (docs/cbf-sequence-comparison.md).

Each subject's CBF map in the collaborators' anatomy space (o2co2_ase/analyzed/<subj>/session_{pcasl,pasl}/
*_CBF_al.nii.gz), cut by its own aparc+aseg in the same space (session_afni_nortc/anat_fs_aparc_aseg_al+orig):
cortical GM (labels 1000-2999), deep GM, cerebral WM (2, 41, corpus callosum). Writes a table and a figure:

  $FSLDIR/bin/python Scripts/cbfSequenceComparison.py <mirror or cluster root holding o2co2_ase> <out.csv> <out.png>

Needs the maps and labels downloaded (asepull); AFNI .HEAD/.BRIK are read with nibabel.
"""
import glob, os, re, sys
import numpy as np, nibabel as nib, pandas as pd

M = sys.argv[1]                       # the folder holding o2co2_ase (mirror/ or the cluster root)
OUT, FIG = sys.argv[2], sys.argv[3]
A = os.path.join(M, "o2co2_ase", "analyzed")
cov = {}
for line in open(os.path.join(M, "o2co2_ase", "cov_table_ase")):
    w = line.split()
    if w and not w[0].startswith("#") and w[0] != "subject" and len(w) >= 3:
        cov[w[0]] = dict(sex=w[1], age=w[2])
    elif w and w[0].startswith("#") and len(w) >= 3:
        cov[w[0][1:]] = dict(sex=w[1], age=w[2], commented=True)

def afni_label(subj):
    h = os.path.join(A, subj, "session_afni_nortc", "anat_fs_aparc_aseg_al+orig.HEAD")
    img = nib.load(h)
    return np.asanyarray(img.dataobj).squeeze().astype(int), img

def history(img):
    ext = img.header.extensions
    if not ext:
        return []
    t = ext[0].get_content()
    t = t.decode(errors="ignore") if isinstance(t, bytes) else str(t)
    m = re.search(r'name="HISTORY_NOTE"[^>]*>(.*?)</', t, re.S)
    if not m:
        return []
    h = m.group(1).replace('" "', "").replace("\\n", "\n").replace("&apos;", "'")
    return [re.sub(r".*\{AFNI[^}]*\} ", "", l) for l in h.split("\n") if "{AFNI" in l]

ctxGM = lambda L: ((L >= 1000) & (L < 3000))
deepGM = lambda L: np.isin(L, [10, 11, 12, 13, 17, 18, 26, 49, 50, 51, 52, 53, 54, 58])
WM = lambda L: np.isin(L, [2, 41, 251, 252, 253, 254, 255])

rows = []
for f in sorted(glob.glob(os.path.join(A, "*", "session_p*asl", "*_CBF_al.nii.gz"))):
    subj = f.split(os.sep)[-3]
    seq = "pCASL" if "pcasl" in os.path.basename(f) else "PASL"
    img = nib.load(f)
    C = np.asanyarray(img.dataobj).astype(float).squeeze()
    L, limg = afni_label(subj)
    same = C.shape == L.shape and np.allclose(img.affine, limg.affine, atol=0.5)
    gm, dg, wm = ctxGM(L), deepGM(L), WM(L)
    brain = L > 0
    g = C[gm]
    r = dict(subject=subj, seq=seq, age=cov.get(subj, {}).get("age"), sex=cov.get(subj, {}).get("sex"),
             in_cohort=subj in cov and not cov[subj].get("commented"), grid_match=same,
             gm_mean=g.mean(), gm_median=np.median(g), deep_gm_mean=C[dg].mean(), wm_mean=C[wm].mean(),
             wm_median=np.median(C[wm]), brain_mean=C[brain].mean(),
             gm_wm=g.mean() / C[wm].mean(), gm_cv=g.std() / g.mean(),
             gm_p05=np.percentile(g, 5), gm_p95=np.percentile(g, 95),
             frac_brain_ge150=(C[brain] >= 149.999).mean(), frac_brain_le0=(C[brain] <= 1e-4).mean(),
             max=C.max(), last_step=(history(img)[-1][:200] if history(img) else ""))
    rows.append(r)
    print(subj, seq, "grid ok" if same else "GRID MISMATCH", "GM %.1f WM %.1f" % (r["gm_mean"], r["wm_mean"]), flush=True)
T = pd.DataFrame(rows)
T.to_csv(OUT, index=False, float_format="%.5g")
pd.set_option("display.width", 250)
print(T.drop(columns=["last_step"]).to_string(index=False, float_format="%.3g"))
print()
for seq, d in T.groupby("seq"):
    print("%-5s n=%d  GM mean %.1f (between-subject CV %.2f)  WM %.1f  GM/WM %.2f (SD %.2f)  GM spatial CV %.2f  >=150: %.3f"
          % (seq, len(d), d.gm_mean.mean(), d.gm_mean.std() / d.gm_mean.mean(), d.wm_mean.mean(), d.gm_wm.mean(),
             d.gm_wm.std(), d.gm_cv.mean(), d.frac_brain_ge150.mean()))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
STYLE = {"pCASL": dict(color=(0.85, 0.45, 0.10), marker="s"), "PASL": dict(color=(0.16, 0.42, 0.70), marker="o")}
T["age"] = T.age.astype(float)
fig, axs = plt.subplots(1, 3, figsize=(13, 4.2))
for ax, (col, lab) in zip(axs, (("gm_mean", "Cortical GM CBF (map units)"), ("wm_mean", "Cerebral WM CBF (map units)"),
                                 ("gm_wm", "GM / WM ratio (unit-free)"))):
    for seq, d in T.groupby("seq"):
        ax.scatter(d.age, d[col], s=46, edgecolor="k", lw=0.5, label="%s (n = %d)" % (seq, len(d)), zorder=3, **STYLE[seq])
    ax.set_xlabel("Age (years)")
    ax.set_ylabel(lab)
    ax.grid(color="0.92")
    ax.set_axisbelow(True)
axs[0].legend(frameon=False, loc="upper right")
axs[0].set_title("PASL: ml/100 g/min (clipped 0-150); pCASL: oxford_asl perfusion", fontsize=9)
axs[2].set_title("Not a scale difference: the GM/WM contrast differs", fontsize=9)
fig.suptitle("Whole-brain CBF by ASL sequence, %d subjects (no subject has both)" % len(T), x=0.01, ha="left", fontsize=11)
fig.tight_layout()
fig.savefig(FIG, dpi=160)
