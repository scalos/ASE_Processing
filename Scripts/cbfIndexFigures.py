"""Figures for the 12/16 check-in: why OEF x CBF cannot be used with the current ASL maps.
Inputs: Scripts/cbfIndexData.py's tables (docs/figures/cbf/cbf_index_{subjects,regions}.csv).

  $FSLDIR/bin/python Scripts/cbfIndexFigures.py docs/figures/cbf/cbf_index docs/figures/cbf [<ase folder>]
With the ase folder (mirror/ase), also cbf_index_age_pasl.png: every PASL subject's cortical OEF read from its
own qualityNew fit (the subjects outside the group run too).
"""
import sys, os, itertools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cbfLobes import LOBES, LC, lobe_of
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy import stats
PRE, OUT = sys.argv[1:3]
ASE = sys.argv[3] if len(sys.argv) > 3 else None
S = pd.read_csv(PRE + "_subjects.csv"); R = pd.read_csv(PRE + "_regions.csv")
C = {"PASL": "#2166ac", "pCASL": "#d95f02"}; MK = {"PASL": "o", "pCASL": "s"}
plt.rcParams.update({"font.size": 10, "axes.titlesize": 10, "axes.grid": True, "grid.alpha": .3})
cv = lambda x: np.std(x, ddof=1) / np.mean(x)

# 1. The index is CBF (7 PASL subjects of the cohort)
P = S[(S.seq == "PASL") & S.inCohort].copy(); P["idx"] = P.OEF_ctx * P.gm
Rc = R[(R.seq == "PASL") & R.inCohort & (R.kind == "ctx")].copy(); Rc["idx"] = Rc.OEF * Rc.cbf
g = Rc.groupby("region")
reg = {k: g[k].apply(cv).median() for k in ("OEF", "cbf", "idx")}
fig, ax = plt.subplots(1, 3, figsize=(13, 4.1), constrained_layout=True)
x = np.arange(3); w = .38
a = ax[0]
a.bar(x - w/2, [cv(P.OEF_ctx)*100, cv(P.gm)*100, cv(P.idx)*100], w, color="#555", label="Whole cortex")
a.bar(x + w/2, [reg["OEF"]*100, reg["cbf"]*100, reg["idx"]*100], w, color="#bbb", label="Per region (median of 68)")
for i, v in enumerate([cv(P.OEF_ctx), cv(P.gm), cv(P.idx)]): a.text(i - w/2, v*100 + .6, "%.0f%%" % (v*100), ha="center", fontsize=9)
for i, k in enumerate(("OEF", "cbf", "idx")): a.text(i + w/2, reg[k]*100 + .6, "%.0f%%" % (reg[k]*100), ha="center", fontsize=9)
a.set_xticks(x, ["OEF", "CBF", "OEF × CBF"]); a.set_ylabel("Between-subject CV (%)"); a.set_ylim(0, 40)
a.legend(loc="upper left", frameon=False, fontsize=9); a.grid(axis="x", visible=False)
a.set_title("Spread between subjects: CBF is 4–7× more variable than OEF")
for a, col, lab in ((ax[1], "gm", "Cortical GM CBF (ml/100 g/min)"), (ax[2], "OEF_ctx", "Cortical OEF (ROI fit, median of regions)")):
    a.scatter(P[col], P.idx, s=46, c=C["PASL"], edgecolor="k", lw=.5, zorder=3)
    r, p = stats.pearsonr(P[col], P.idx)
    b = np.polyfit(P[col], P.idx, 1); xx = np.linspace(P[col].min(), P[col].max(), 10); a.plot(xx, np.polyval(b, xx), c="#888", lw=1)
    a.set_xlabel(lab); a.set_ylabel("OEF × CBF (cortex)")
    a.set_title("Index against %s: r = %.2f" % ("CBF" if col == "gm" else "OEF", r))
    for _, q in P.iterrows():
        off = (-14, -10) if q.age == 23 else (4, 3)                 # 23 and 53 sit close together
        a.annotate(str(q.age), (q[col], q.idx), xytext=off, textcoords="offset points", fontsize=8, color="#444")
fig.suptitle("OEF × CBF is CBF: 98% of the index's spread between subjects is CBF's (7 PASL subjects of the 18; numbers next to points: age)", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "cbf_index_is_cbf.png"), dpi=200); plt.close(fig)

# 2. Contrast and missing cortical values (all 13 with ASL): GM against WM per subject, log-log, with lines of constant GM/WM
from matplotlib.lines import Line2D
fig, ax = plt.subplots(1, 2, figsize=(13, 5.6), layout="constrained", gridspec_kw={"width_ratios": [1.35, 1]})
a = ax[0]
xs = np.array([3, 80])
for r in (1, 1.5, 2, 3):
    a.plot(xs, xs * r, c="#bbb", lw=.8, zorder=1)
OFF = {("bch044_250809",): (-14, 6), ("bch046_250816",): (6, -3), ("mdh209_260425",): (6, 4), ("mdh186_240824",): (6, -10)}
for q in ("PASL", "pCASL"):
    d = S[S.seq == q]
    a.scatter(d.wm, d.gm, s=48, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3)
    a.scatter(d.wm[~d.inCohort], d.gm[~d.inCohort], s=150, facecolor="none", edgecolor="#999", lw=.8, zorder=2)
    for _, p in d.iterrows():
        lab = "%d%s" % (p.age, " (AD)" if p.subject.startswith("mdh199") else "")
        a.annotate(lab, (p.wm, p.gm), xytext=OFF.get((p.subject,), (6, -3)), textcoords="offset points", fontsize=8.5, color="#333")
    y, o = d[d.age <= 30], d[d.age >= 60]
    gm = lambda v: np.exp(np.log(v).mean())                            # geometric means: the log axes' centre
    a.annotate("", xy=(gm(o.wm), gm(o.gm)), xytext=(gm(y.wm), gm(y.gm)), zorder=1.5,
               arrowprops=dict(arrowstyle="-|>,head_width=.5,head_length=1", color=C[q], lw=3, alpha=.3, shrinkA=0, shrinkB=0))
a.set_xscale("log"); a.set_yscale("log"); a.set_xlim(3.5, 75); a.set_ylim(7, 85)
a.set_xticks([5, 10, 20, 40, 60], ["5", "10", "20", "40", "60"]); a.set_yticks([10, 20, 40, 60, 80], ["10", "20", "40", "60", "80"])
a.minorticks_off(); a.grid(alpha=.25)
fig.canvas.draw()
for r, x in ((3, 4.6), (2, 5.6), (1.5, 6.6), (1, 9.0)):              # line labels low left, clear of the points
    p0, p1 = a.transData.transform([(x, x * r), (x * 2, x * 2 * r)])
    a.text(x, x * r * 1.06, "GM/WM = %g" % r, color="#888", fontsize=8.5, rotation=np.degrees(np.arctan2(p1[1] - p0[1], p1[0] - p0[0])),
           rotation_mode="anchor", ha="left", va="bottom")
a.set_xlabel("Cerebral WM CBF (map units, log scale)"); a.set_ylabel("Cortical GM CBF (map units, log scale)")
a.set_title("GM against WM per subject; diagonals: constant GM/WM (a moderate drop with age is expected)\nArrows: young (30 or younger) to old (60 or older), mean per sequence", fontsize=9.5)
a = ax[1]
for q in ("PASL", "pCASL"):
    d = S[S.seq == q]
    a.scatter(d.age, d.ctxCover * 100, s=60, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3)
    a.scatter(d.age[~d.inCohort], d.ctxCover[~d.inCohort] * 100, s=150, facecolor="none", edgecolor="#999", lw=.8, zorder=2)
d = S[S.seq == "PASL"]; r, p = stats.pearsonr(d.age, d.ctxCover)
a.set_xlabel("Age (years)"); a.set_ylabel("Cortical voxels with a CBF value above 0 (%)"); a.grid(alpha=.25); a.set_xlim(12, 88)
a.set_title("More cortical voxels without PASL signal (0 or below) with age\nPASL against age: r = %.2f, p = %.3f" % (r, p), fontsize=9.5)
hs = [Line2D([], [], ls="", marker=MK[q], ms=8, mfc=C[q], mec="k", mew=.5, label="%s (n = %d)" % (q, (S.seq == q).sum())) for q in ("PASL", "pCASL")]
hs.append(Line2D([], [], ls="", marker="o", ms=11, mfc="none", mec="#999", mew=.8, label="not in the 18 analysed subjects"))
fig.legend(handles=hs, loc="outside lower center", ncol=3, frameon=False, fontsize=10)
fig.suptitle("PASL's gray-to-white contrast is low at every age. With age the ratio falls in both: in pCASL as GM falls, in PASL as WM rises.\nRight: PASL loses signal in more cortical voxels with age (numbers: age)", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "cbf_age_by_sequence.png"), dpi=200); plt.close(fig)

# 2b. The same against age on linear axes: GM, WM and GM/WM, a fitted line per sequence
S["ratio"] = S.gm / S.wm
fig, ax = plt.subplots(1, 3, figsize=(15, 4.6), layout="constrained")
for a, col, lab in ((ax[0], "gm", "Cortical GM CBF (map units)"), (ax[1], "wm", "Cerebral WM CBF (map units)"),
                    (ax[2], "ratio", "GM/WM (unit-free)")):
    txt = []
    for q in ("PASL", "pCASL"):
        d = S[S.seq == q]
        a.scatter(d.age, d[col], s=55, c=C[q], marker=MK[q], edgecolor="k", lw=.5, zorder=3, label="%s (n = %d)" % (q, len(d)))
        a.scatter(d.age[~d.inCohort], d[col][~d.inCohort], s=150, facecolor="none", edgecolor="#999", lw=.8, zorder=2)
        for _, p in d.iterrows():
            a.annotate("%d" % p.age, (p.age, p[col]), xytext=(5, -3), textcoords="offset points", fontsize=8, color="#333")
        b = stats.linregress(d.age, d[col]); xs = np.array([d.age.min(), d.age.max()])
        a.plot(xs, b.intercept + b.slope * xs, c=C[q], lw=1.5, alpha=.7)
        txt.append("%s: slope %.3g/yr, r = %.2f, p = %.3f" % (q, b.slope, b.rvalue, b.pvalue))
    a.set_xlabel("Age (years)"); a.set_ylabel(lab); a.set_ylim(bottom=0); a.grid(alpha=.25)
    a.set_title("\n".join(txt), fontsize=9)
ax[2].axhline(1, c="#bbb", lw=.8)
ax[0].legend(loc="lower left", fontsize=8.5)
fig.suptitle("GM, WM and GM/WM against age, linear axes (each sequence in its own units)", fontsize=10.5)
fig.savefig(os.path.join(OUT, "cbf_age_linear.png"), dpi=200); plt.close(fig)

# 3. Regional pattern in the young: pCASL subjects agree, PASL subjects do not, and the two disagree
Y = R[(R.age <= 30) & (R.kind == "ctx")]
Pv = Y.pivot_table(index="region", columns="subject", values="rel"); seq = Y.groupby("subject").seq.first()
pc = [s for s in Pv if seq[s] == "pCASL"]; pa = [s for s in Pv if seq[s] == "PASL"]
fig, ax = plt.subplots(1, 2, figsize=(13, 5.6), layout="constrained", gridspec_kw={"width_ratios": [1.15, 1]})
a = ax[0]; mpc, mpa = Pv[pc].mean(1), Pv[pa].mean(1)
lim = (0, max(mpc.max(), mpa.max()) * 1.08)
a.plot(lim, lim, c="#888", lw=1, ls="--"); a.scatter(mpc, mpa, s=30, c="#333", zorder=3)
lobe = {r: lobe_of(r) for r in Pv.index}
for k in LOBES:
    ix = [r for r in Pv.index if lobe[r] == k]
    a.scatter(mpc[ix], mpa[ix], s=34, c=LC[k], edgecolor="k", lw=.4, zorder=3, label=k)
a.set_xlim(lim); a.set_ylim(lim); a.set_aspect("equal")
a.set_xlabel("pCASL, young (n = %d): region CBF / cortical median" % len(pc)); a.set_ylabel("PASL, young (n = %d): region CBF / cortical median" % len(pa))
a.set_title("68 cortical regions, relative CBF (r = %.2f); dashed: agreement" % stats.pearsonr(mpc, mpa)[0])
a.legend(loc="upper center", bbox_to_anchor=(.5, -.11), ncol=3, frameon=False, fontsize=9.5)        # under the first panel only
a = ax[1]
pairs = {"pCASL – pCASL": [stats.pearsonr(Pv[x], Pv[y])[0] for x, y in itertools.combinations(pc, 2)],
         "PASL – PASL": [stats.pearsonr(Pv[x], Pv[y])[0] for x, y in itertools.combinations(pa, 2)],
         "pCASL – PASL": [stats.pearsonr(Pv[x], Pv[y])[0] for x in pc for y in pa]}
cols = [C["pCASL"], C["PASL"], "#777"]
for i, (k, v) in enumerate(pairs.items()):
    a.scatter(np.full(len(v), i) + np.linspace(-.12, .12, len(v)), v, s=46, c=cols[i], edgecolor="k", lw=.5, zorder=3)
    a.hlines(np.mean(v), i - .25, i + .25, color="k", lw=1.5); a.text(i + .28, np.mean(v), "%.2f" % np.mean(v), va="center", fontsize=9)
a.set_xticks(range(3), list(pairs)); a.set_ylim(-.2, 1); a.set_xlim(-.5, 2.7); a.axhline(0, c="#888", lw=.8)
a.set_ylabel("Correlation of two subjects' regional profiles (r)"); a.grid(axis="x", visible=False)
a.set_title("Young subjects (30 or younger), pair by pair")
fig.suptitle("The regional pattern: pCASL is reproducible between young subjects, PASL is not, and the two sequences disagree", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "cbf_regional_pattern.png"), dpi=200); plt.close(fig)

# 4. PASL: cortical OEF, CBF and OEF x CBF against age, every PASL subject (cortical OEF from each subject's own fit:
#    the median of its cortical regions' ROI-fit OEF, as in the group run's values)
if ASE:
    import glob
    def ctx_oef(s):
        run = sorted(glob.glob(os.path.join(ASE, s, "session_ase", "fits", "*_qualityNew")))[-1]
        t = pd.read_csv(os.path.join(run, "tables", "ase_fit_results_ROI_Stats.csv"), index_col=0)
        return t.loc[[r for r in t.index if str(r).startswith("ctx-")], "OEF"].median()
    P = S[S.seq == "PASL"].copy(); P["oef"] = P.subject.map(ctx_oef); P["idx"] = P.oef * P.gm
    ck = P[P.inCohort]; assert np.allclose(ck.oef, ck.OEF_ctx), "cortical OEF differs from the group run's"
    fig, ax = plt.subplots(1, 3, figsize=(15, 4.6), layout="constrained")
    for a, col, lab in ((ax[0], "oef", "Cortical GM OEF (ROI fit, qualityNew)"), (ax[1], "gm", "Cortical GM CBF, PASL (ml/100 g/min)"),
                        (ax[2], "idx", "OEF × cortical GM CBF, PASL (ml/100 g/min)")):
        a.scatter(P.age, P[col], s=60, c=C["PASL"], edgecolor="k", lw=.5, zorder=3)
        o = P[~P.inCohort]
        a.scatter(o.age, o[col], s=170, facecolor="none", edgecolor="#999", lw=.9, zorder=2)
        for _, p in P.iterrows():
            a.annotate("%d" % p.age, (p.age, p[col]), xytext=(6, -3), textcoords="offset points", fontsize=8, color="#333")
        t = []
        for nm, d, ls in (("all %d" % len(P), P, "-"), ("cohort %d" % len(ck), P[P.inCohort], "--")):
            b = stats.linregress(d.age, d[col]); xs = np.array([d.age.min(), d.age.max()])
            a.plot(xs, b.intercept + b.slope * xs, c=C["PASL"], lw=1.4, alpha=.7, ls=ls)
            t.append("%s: %.2g%%/yr of the mean, r = %.2f, p = %.2f, CV %.0f%%" % (nm, 100 * b.slope / d[col].mean(), b.rvalue, b.pvalue, 100 * cv(d[col])))
        a.set_title("\n".join(t), fontsize=9); a.set_xlabel("Age (years)"); a.set_ylabel(lab)
        a.set_ylim(bottom=0); a.set_xlim(15, 80); a.grid(alpha=.25)
    fig.suptitle("PASL: cortical OEF, CBF and OEF × CBF against age. Solid line: all subjects; dashed: those in the 18-subject cohort; grey rings: not in it", fontsize=10.5)
    fig.savefig(os.path.join(OUT, "cbf_index_age_pasl.png"), dpi=200); plt.close(fig)
print("written")
