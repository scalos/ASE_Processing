"""Figures for the 12/16 check-in: why OEF x CBF cannot be used with the current ASL maps.
Inputs: Scripts/cbfIndexData.py's tables (docs/figures/cbf/cbf_index_{subjects,regions}.csv).

  $FSLDIR/bin/python Scripts/cbfIndexFigures.py docs/figures/cbf/cbf_index docs/figures/cbf
"""
import sys, os, itertools
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy import stats
PRE, OUT = sys.argv[1:3]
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

# 2. PASL changes with age where pCASL does not (all 13 with ASL)
fig, ax = plt.subplots(1, 3, figsize=(13, 4.4), layout="constrained")
for a, col, lab, ttl in ((ax[0], "gm", "Cortical GM CBF (map units)", "Units differ: pCASL ≈ 1/3 of PASL"),
                         (ax[1], "gm_wm", "GM / WM CBF (unit-free)", "PASL contrast falls with age"),
                         (ax[2], "ctxCover", "Cortex inside the ASL slab (%)", "PASL covers less cortex in older subjects")):
    for sq in ("PASL", "pCASL"):
        d = S[S.seq == sq]; y = d[col] * (100 if col == "ctxCover" else 1)
        a.scatter(d.age, y, s=46, c=C[sq], marker=MK[sq], edgecolor="k", lw=.5, zorder=3, label="%s (n = %d)" % (sq, len(d)))
        a.scatter(d.age[~d.inCohort], y[~d.inCohort], s=110, facecolor="none", edgecolor="#999", lw=.8, zorder=2)
    a.set_xlabel("Age (years)"); a.set_ylabel(lab); a.set_xlim(12, 88)
    d = S[S.seq == "PASL"]; r, p = stats.pearsonr(d.age, d[col])
    a.set_title("%s\nPASL against age: r = %.2f, p = %.3f" % (ttl, r, p))
from matplotlib.lines import Line2D
hs = [Line2D([], [], ls="", marker=MK[q], ms=8, mfc=C[q], mec="k", mew=.5, label="%s (n = %d)" % (q, (S.seq == q).sum())) for q in ("PASL", "pCASL")]
hs.append(Line2D([], [], ls="", marker="o", ms=11, mfc="none", mec="#999", mew=.8, label="not in the 18 analysed subjects"))
fig.legend(handles=hs, loc="outside lower center", ncol=3, frameon=False, fontsize=10)
fig.suptitle("Whole-brain CBF by sequence, 13 subjects with ASL (none has both); 0 = no data, region values are medians", x=.01, ha="left", fontsize=11)
fig.savefig(os.path.join(OUT, "cbf_age_by_sequence.png"), dpi=200); plt.close(fig)

# 3. Regional pattern in the young: pCASL subjects agree, PASL subjects do not, and the two disagree
Y = R[(R.age <= 30) & (R.kind == "ctx")]
Pv = Y.pivot_table(index="region", columns="subject", values="rel"); seq = Y.groupby("subject").seq.first()
pc = [s for s in Pv if seq[s] == "pCASL"]; pa = [s for s in Pv if seq[s] == "PASL"]
fig, ax = plt.subplots(1, 2, figsize=(13, 5.2), constrained_layout=True, gridspec_kw={"width_ratios": [1.15, 1]})
a = ax[0]; mpc, mpa = Pv[pc].mean(1), Pv[pa].mean(1)
lim = (0, max(mpc.max(), mpa.max()) * 1.08)
a.plot(lim, lim, c="#888", lw=1, ls="--"); a.scatter(mpc, mpa, s=30, c="#333", zorder=3)
lr = np.log(mpa / mpc)
lab = list(lr.sort_values().index[:4]) + list(lr.sort_values().index[-5:])
above = sorted([k for k in lab if mpa[k] > mpc[k]], key=lambda k: -mpa[k])     # PASL high: labels top left
below = sorted([k for k in lab if mpa[k] <= mpc[k]], key=lambda k: mpc[k])     # PASL low: labels bottom right
for i, k in enumerate(above):
    a.annotate(k.replace("ctx-", ""), (mpc[k], mpa[k]), xytext=(.02, 1.53 - i * .075), textcoords="data", fontsize=8,
               va="center", arrowprops=dict(arrowstyle="-", color="#999", lw=.6, relpos=(1, .5)))
for i, k in enumerate(below):
    a.annotate(k.replace("ctx-", ""), (mpc[k], mpa[k]), xytext=(1.56, .12 + i * .075), textcoords="data", fontsize=8,
               va="center", ha="right", arrowprops=dict(arrowstyle="-", color="#999", lw=.6, relpos=(0, .5)))
a.set_xlim(lim); a.set_ylim(lim); a.set_aspect("equal")
a.set_xlabel("pCASL, young (n = %d): region CBF / cortical median" % len(pc)); a.set_ylabel("PASL, young (n = %d): region CBF / cortical median" % len(pa))
a.set_title("68 cortical regions, relative CBF (r = %.2f); dashed: agreement" % stats.pearsonr(mpc, mpa)[0])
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
print("written")
