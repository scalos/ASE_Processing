"""The pipeline's ASL stage (hemostat, oxford_asl, both sequences calibrated) against the collaborators' maps used
on 12/16 (Scripts/cbfIndexData.py), with the same measures: 0 is no data, region values are medians, relative CBF
= region median over the median of all cortical GM voxels pooled, GM = cortical labels, WM = labels 2 and 41.

  $FSLDIR/bin/python Scripts/aslPipelineCompare.py <mirror> <old prefix> <out folder>

<mirror>: holds hemoProc/ and ase/ (GM_WM_long.txt); <old prefix>: docs/figures/cbf/cbf_index (its _subjects.csv and
_regions.csv). New maps: hemoProc/derivatives/hemostat/sub-*/ses-*/perf/*_space-T1w_cbf.nii.gz, cut by the
session's anat-stage aparc+aseg on the same grid (checked). Writes <out>/asl_pipeline_{subjects,regions}.csv and
the figures asl_old_vs_new.png, asl_age_by_sequence.png, asl_regional_pattern.png, asl_contrast_maps.png.
"""
import glob, itertools, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cbfLobes import LOBES, LC, lobe_of
import numpy as np, nibabel as nib, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from scipy import stats

MIRROR, OLD, OUT = sys.argv[1:4]
H = os.path.join(MIRROR, "hemoProc", "derivatives", "hemostat")
lut = dict((int(l.split()[0]), l.split()[1]) for l in open(os.path.join(MIRROR, "ase", "GM_WM_long.txt")) if l.strip())
So = pd.read_csv(OLD + "_subjects.csv").set_index("subject"); Ro = pd.read_csv(OLD + "_regions.csv")
C = {"PASL": "#2166ac", "pCASL": "#d95f02"}; MK = {"PASL": "o", "pCASL": "s"}
plt.rcParams.update({"font.size": 10, "axes.titlesize": 10, "axes.grid": True, "grid.alpha": .3})


def load(p):
    return np.asanyarray(nib.load(p).dataobj).astype(float).squeeze()


# ---- tables ----
rows, subs, vols = [], [], {}
for f in sorted(glob.glob(os.path.join(H, "sub-*", "ses-*", "perf", "*_space-T1w_cbf.nii.gz"))):
    ses = f.split(os.sep)[-3]; sub = f.split(os.sep)[-4]
    s = sub[4:] + "_" + ses[4:]                                       # bch046_250816, the old tables' ID
    seq = "pCASL" if "acq-pcasl" in f else "PASL"
    lab = glob.glob(os.path.join(H, sub, ses, "anat", "*_desc-aparcaseg_dseg.nii.gz"))[0]
    assert np.allclose(nib.load(f).affine, nib.load(lab).affine), s
    Cm = load(f); Cm[Cm == 0] = np.nan; L = load(lab).astype(int)
    ctx = ((L > 1000) & (L < 1036)) | ((L > 2000) & (L < 2036)); wmm = np.isin(L, [2, 41])
    gm, wm = np.nanmedian(Cm[ctx]), np.nanmedian(Cm[wmm])
    att = glob.glob(f.replace("_cbf.nii.gz", "_att.nii.gz"))
    A = load(att[0]) if att else None
    for c, name in lut.items():
        if c >= 3000: continue
        m = L == c
        if m.sum() < 50: continue
        x = Cm[m]
        rows.append(dict(subject=s, seq=seq, region=name, code=c, kind="ctx" if 1000 < c < 3000 else "deep",
                         cbf=np.nanmedian(x), rel=np.nanmedian(x) / gm, cover=np.isfinite(x).mean()))
    o = So.loc[s]
    subs.append(dict(subject=s, seq=seq, age=o.age, sex=o.sex, inCohort=o.inCohort, gm=gm, wm=wm, gm_wm=gm / wm,
                     ctxCover=(Cm[ctx] > 0).mean(), deep=np.nanmedian(Cm[np.isin(L, [10, 49, 11, 50, 12, 51, 13, 52])]),
                     att_gm=np.nanmedian(np.where(A > 0, A, np.nan)[ctx]) if A is not None else np.nan,
                     att_wm=np.nanmedian(np.where(A > 0, A, np.nan)[wmm]) if A is not None else np.nan,
                     old_gm=o.gm, old_wm=o.wm, old_gm_wm=o.gm_wm, old_ctxCover=o.ctxCover))
    vols[s] = (f, lab)
S = pd.DataFrame(subs); R = pd.DataFrame(rows)
R = R.merge(Ro[["subject", "region", "cbf", "rel"]].rename(columns={"cbf": "old_cbf", "rel": "old_rel"}),
            on=["subject", "region"], how="left")
R = R.merge(S[["subject", "age"]], on="subject")
S["profile_r"] = [stats.pearsonr(*R[(R.subject == s) & (R.kind == "ctx")][["rel", "old_rel"]].dropna().T.values)[0]
                  for s in S.subject]
S.to_csv(os.path.join(OUT, "asl_pipeline_subjects.csv"), index=False)
R.to_csv(os.path.join(OUT, "asl_pipeline_regions.csv"), index=False)
print(S.drop(columns=["sex"]).round(3).to_string())

# ---- 1. old against new, per subject ----
fig, ax = plt.subplots(1, 4, figsize=(17, 4.4), layout="constrained")
for a, k, lab in ((ax[0], "gm", "Cortical GM CBF"), (ax[1], "wm", "Cerebral WM CBF"), (ax[2], "gm_wm", "GM/WM"),
                  (ax[3], "ctxCover", "Cortical voxels with CBF > 0 (%)")):
    sc = 100 if k == "ctxCover" else 1
    for q in ("PASL", "pCASL"):
        d = S[S.seq == q]
        a.scatter(d["old_" + k] * sc, d[k] * sc, s=55, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3,
                  label="%s (n = %d)" % (q, len(d)))
        for _, p in d.iterrows():
            a.annotate("%d" % p.age, (p["old_" + k] * sc, p[k] * sc), xytext=(5, -3), textcoords="offset points", fontsize=8)
    lo = min(S["old_" + k].min(), S[k].min()) * sc; hi = max(S["old_" + k].max(), S[k].max()) * sc
    pad = (hi - lo) * .08; lim = (lo - pad, hi + pad)
    if k != "ctxCover": lim = (0, hi + pad)
    a.plot(lim, lim, c="#888", ls="--", lw=1); a.set_xlim(lim); a.set_ylim(lim)
    a.set_xlabel("Collaborators' maps (12/16)" + ("; pCASL uncalibrated" if k in ("gm", "wm") else ""))
    a.set_ylabel("Pipeline (oxford_asl, calibrated)"); a.set_title(lab)
ax[0].legend(loc="lower right", fontsize=8.5)
fig.suptitle("Pipeline ASL against the collaborators' maps, per subject (numbers: age; dashed: equal). CBF in ml/100 g/min, except the old pCASL maps (uncalibrated)",
             x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "asl_old_vs_new.png"), dpi=200); plt.close(fig)

# ---- 2. GM against WM, log-log, arrows from the old map to the new; and coverage against age ----
fig, ax = plt.subplots(1, 2, figsize=(13, 5.6), layout="constrained", gridspec_kw={"width_ratios": [1.35, 1]})
a = ax[0]; xs = np.array([3, 120])
for r in (1, 1.5, 2, 3):
    a.plot(xs, xs * r, c="#bbb", lw=.8, zorder=1)
for q in ("PASL", "pCASL"):
    d = S[S.seq == q]
    a.scatter(d.old_wm, d.old_gm, s=40, facecolor="none", edgecolor=C[q], marker=MK[q], lw=1, zorder=2)
    a.scatter(d.wm, d.gm, s=55, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3)
    for _, p in d.iterrows():
        a.annotate("", xy=(p.wm, p.gm), xytext=(p.old_wm, p.old_gm),
                   arrowprops=dict(arrowstyle="-|>", color=C[q], lw=.9, alpha=.5, shrinkA=3, shrinkB=4))
        a.annotate("%d%s" % (p.age, " (AD)" if p.subject.startswith("mdh199") else ""), (p.wm, p.gm),
                   xytext=(6, -3), textcoords="offset points", fontsize=8.5)
a.set_xscale("log"); a.set_yscale("log"); a.set_xlim(3.5, 80); a.set_ylim(7, 135)
a.set_xticks([5, 10, 20, 40, 60], ["5", "10", "20", "40", "60"]); a.set_yticks([10, 20, 40, 60, 100], ["10", "20", "40", "60", "100"])
a.minorticks_off()
fig.canvas.draw()
for r, x in ((3, 4.6), (2, 5.6), (1.5, 6.6), (1, 9.0)):
    p0, p1 = a.transData.transform([(x, x * r), (x * 2, x * 2 * r)])
    a.text(x, x * r * 1.06, "GM/WM = %g" % r, color="#888", fontsize=8.5, rotation=np.degrees(np.arctan2(p1[1] - p0[1], p1[0] - p0[0])),
           rotation_mode="anchor", ha="left", va="bottom")
a.set_xlabel("Cerebral WM CBF (log scale)"); a.set_ylabel("Cortical GM CBF (log scale)")
a.set_title("GM against WM per subject; arrows: collaborators' map (open) to pipeline (filled)\nPipeline: both sequences in ml/100 g/min", fontsize=9.5)
a = ax[1]
for q in ("PASL", "pCASL"):
    d = S[S.seq == q]
    a.scatter(d.age, d.old_ctxCover * 100, s=40, facecolor="none", edgecolor=C[q], marker=MK[q], lw=1, zorder=2)
    a.scatter(d.age, d.ctxCover * 100, s=60, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3)
d = S[S.seq == "PASL"]
r1, p1 = stats.pearsonr(d.age, d.old_ctxCover); r2, p2 = stats.pearsonr(d.age, d.ctxCover)
a.set_xlabel("Age (years)"); a.set_ylabel("Cortical voxels with CBF above 0 (%)"); a.set_xlim(12, 88)
a.set_title("PASL against age: collaborators r = %.2f (p = %.3f)\npipeline r = %.2f (p = %.2f); the pipeline smooths (BASIL spatial prior)" % (r1, p1, r2, p2), fontsize=9.5)
hs = [Line2D([], [], ls="", marker=MK[q], ms=8, mfc=C[q], mec="k", mew=.5, label="%s, pipeline (n = %d)" % (q, (S.seq == q).sum())) for q in ("PASL", "pCASL")]
hs.append(Line2D([], [], ls="", marker="o", ms=8, mfc="none", mec="#555", label="collaborators' map"))
fig.legend(handles=hs, loc="outside lower center", ncol=3, frameon=False, fontsize=10)
fig.suptitle("Contrast and coverage, pipeline against the collaborators' maps (numbers: age)", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "asl_age_by_sequence.png"), dpi=200); plt.close(fig)

# ---- 3. regional pattern in the young (30 or younger), pipeline; pair correlations old and new ----
def pairs(col, Y):
    Pv = Y.pivot_table(index="region", columns="subject", values=col).dropna()
    seq = Y.groupby("subject").seq.first()
    pc = [s for s in Pv if seq[s] == "pCASL"]; pa = [s for s in Pv if seq[s] == "PASL"]
    rr = lambda x, y: stats.pearsonr(Pv[x], Pv[y])[0]
    return Pv, pc, pa, {"pCASL – pCASL": [rr(x, y) for x, y in itertools.combinations(pc, 2)],
                        "PASL – PASL": [rr(x, y) for x, y in itertools.combinations(pa, 2)],
                        "pCASL – PASL": [rr(x, y) for x in pc for y in pa]}
Y = R[(R.age <= 30) & (R.kind == "ctx")]
Pv, pc, pa, new = pairs("rel", Y)
_, _, _, old = pairs("old_rel", Y)
fig, ax = plt.subplots(1, 2, figsize=(13, 5.6), layout="constrained", gridspec_kw={"width_ratios": [1.15, 1]})
a = ax[0]; mpc, mpa = Pv[pc].mean(1), Pv[pa].mean(1)
lim = (0, max(mpc.max(), mpa.max()) * 1.08); a.plot(lim, lim, c="#888", lw=1, ls="--")
for k in LOBES:
    ix = [r for r in Pv.index if lobe_of(r) == k]
    a.scatter(mpc[ix], mpa[ix], s=34, c=LC[k], edgecolor="k", lw=.4, zorder=3, label=k)
a.set_xlim(lim); a.set_ylim(lim); a.set_aspect("equal")
a.set_xlabel("pCASL, young (n = %d): region CBF / cortical median" % len(pc)); a.set_ylabel("PASL, young (n = %d): region CBF / cortical median" % len(pa))
a.set_title("Pipeline: 68 cortical regions, relative CBF (r = %.2f); dashed: agreement" % stats.pearsonr(mpc, mpa)[0])
a.legend(loc="upper center", bbox_to_anchor=(.5, -.11), ncol=3, frameon=False, fontsize=9.5)
a = ax[1]; cols = [C["pCASL"], C["PASL"], "#777"]
for i, k in enumerate(new):
    for v, dx, filled in ((old[k], -.18, False), (new[k], .18, True)):
        xx = np.full(len(v), i + dx) + np.linspace(-.07, .07, len(v))
        a.scatter(xx, v, s=46, c=cols[i] if filled else "none", edgecolor=cols[i] if not filled else "k", lw=.8 if not filled else .5, zorder=3)
        a.hlines(np.mean(v), i + dx - .12, i + dx + .12, color="k", lw=1.5)
        a.text(i + dx, -.17, "%.2f" % np.mean(v), ha="center", fontsize=8.5)
a.set_xticks(range(3), list(new)); a.set_ylim(-.2, 1); a.set_xlim(-.5, 2.5); a.axhline(0, c="#888", lw=.8)
a.set_ylabel("Correlation of two subjects' regional profiles (r)"); a.grid(axis="x", visible=False)
a.set_title("Young subjects, pair by pair: open = collaborators' maps, filled = pipeline\n(same subjects; numbers: means)")
fig.suptitle("The regional pattern in young subjects with the pipeline's maps (pCASL %s; PASL %s)" % (", ".join(pc), ", ".join(pa)),
             x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "asl_regional_pattern.png"), dpi=200); plt.close(fig)
print("young pairs new", {k: np.round(v, 2).tolist() for k, v in new.items()})
print("young pairs old", {k: np.round(v, 2).tolist() for k, v in old.items()})
print("profile r (cross-seq, group means) new %.2f" % stats.pearsonr(mpc, mpa)[0])

# ---- 4. contrast maps: relative CBF on the slice with the most WM, pipeline ----
PANELS = ["bch039_250726", "bch048_251119", "mdh205_250807", "mdh202_250803"]
can = lambda p: np.asarray(nib.as_closest_canonical(nib.load(p)).dataobj, dtype=np.float32)
fig, ax = plt.subplots(1, len(PANELS), figsize=(13, 4.6), layout="constrained")
for a, s in zip(ax, PANELS):
    f, lab = vols[s]; p = S.set_index("subject").loc[s]
    t1 = glob.glob(os.path.join(os.path.dirname(lab), "*_desc-fsbrain_T1w.nii.gz"))
    cb = can(f); seg = can(lab).astype(int); wm = np.isin(seg, (2, 41))
    rel = np.where(cb > 0, cb / p.gm, np.nan)
    z = int(np.argmax(wm.sum(axis=(0, 1)))); sl = lambda v: np.rot90(v[:, :, z])
    brain = sl(seg) > 0; rr, cc = np.where(brain); cr, c0 = (rr.min() + rr.max()) // 2, (cc.min() + cc.max()) // 2
    crop = (slice(cr - 92, cr + 92), slice(c0 - 92, c0 + 92))
    if t1 and os.path.getsize(t1[0]) > 0: a.imshow(sl(can(t1[0]))[crop], cmap="gray", interpolation="nearest")
    im = a.imshow(np.where(brain, sl(rel), np.nan)[crop], cmap="inferno", vmin=0, vmax=1.6, interpolation="nearest")
    a.contour(sl(wm.astype(float))[crop], levels=[.5], colors="#4fc3f7", linewidths=.6)
    a.set_title("%s %s, age %d\nGM/WM = %.2f (was %.2f)" % (p.seq, s.split("_")[0], p.age, p.gm_wm, p.old_gm_wm), fontsize=10.5)
    a.set_xticks([]); a.set_yticks([])
cbar = fig.colorbar(im, ax=ax, shrink=.8, pad=.01); cbar.set_label("CBF relative to the subject's cortical GM median")
fig.suptitle("Pipeline maps: relative CBF on each subject's slice with the most white matter. Blue: FreeSurfer WM boundary", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "asl_contrast_maps.png"), dpi=200); plt.close(fig)
print("written")
