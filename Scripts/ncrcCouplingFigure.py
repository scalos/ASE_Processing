"""NCRC coupling (RERt) against sex and OEF, per subject and in one region, from a group run with the regional
source ncrc (group_ROI_long.csv).

Panel 1: each subject's whole-brain coupling (mean RERt over the regions every subject has) by sex.
Panel 2: each subject's whole-brain OEF (voxel median, mean over the same regions) against whole-brain RERt.
Panel 3: OEF (ROI fit) against RERt in one region, adjusted to the mean age and to men (the region's model
value ~ age + sex + RERt; the line is its RERt slope).
Tests: OLS with age (centred) and sex as covariates, on the 18 subjects.

  $FSLDIR/bin/python Scripts/ncrcCouplingFigure.py <group run> <out.png> [region]
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

SITES = [("bch", (0.16, 0.42, 0.70)), ("mdh", (0.78, 0.22, 0.12))]   # as groupAgeFigure
MARK = {1: "o", 2: "s"}                                                # sex codes 1 male, 2 female


def ols(y, cols):
    """(beta, t, p) of each column of y ~ 1 + cols."""
    X = np.column_stack([np.ones(len(y))] + cols)
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    e = y - X @ b
    dof = len(y) - X.shape[1]
    se = np.sqrt(np.diag(e @ e / dof * np.linalg.inv(X.T @ X)))
    t = b / se
    return b[1:], t[1:], 2 * stats.t.sf(np.abs(t[1:]), dof)


def dots(ax, d, x, y):
    for s, c in SITES:
        for sx, m in MARK.items():
            p = d[(d.site == s) & (d.sex == sx)]
            ax.scatter(p[x], p[y], marker=m, s=38, color=c, edgecolor="k", lw=0.5, zorder=3)


def main(group, out, region="ctx-rh-precuneus"):
    L = pd.read_csv(os.path.join(group, "tables", "group_ROI_long.csv"))
    S = pd.read_csv(os.path.join(group, "tables", "group_ROI_Stats.csv")).set_index("Row")
    L = L[np.isfinite(L.value) & np.isfinite(L.ncrc_RERt)]

    # whole brain: the regions with a voxel-median OEF and a coupling value in every subject
    m = L[L.stat == "OEF_med"]
    n = m.subject.nunique()
    common = m.groupby("roi").subject.nunique()
    common = common[common == n].index
    W = (m[m.roi.isin(common)].groupby("subject")
         .agg(oef=("value", "mean"), rert=("ncrc_RERt", "mean"), age=("age", "first"), sex=("sex", "first"))
         .reset_index())
    W["site"] = W.subject.str[:3]
    a = (W.age - W.age.mean()).values
    w = (W.sex == 2).astype(float).values

    fig, axs = plt.subplots(1, 3, figsize=(13, 4.4))
    ax = axs[0]
    rng = np.random.default_rng(0)
    data = [W[W.sex == sx].rert.values for sx in (1, 2)]
    bp = ax.boxplot(data, positions=[0, 1], widths=0.5, whis=(0, 100), patch_artist=True,
                    medianprops=dict(color="k", lw=2))
    for b in bp["boxes"]:
        b.set(facecolor=(0.5, 0.5, 0.5, 0.12), edgecolor="0.4")
    for i, sx in enumerate((1, 2)):
        for s, c in SITES:
            p = W[(W.sex == sx) & (W.site == s)]
            ax.scatter(i + rng.uniform(-0.12, 0.12, len(p)), p.rert, marker=MARK[sx], s=38, color=c,
                       edgecolor="k", lw=0.5, zorder=3)
    b, t, p = ols(W.rert.values, [a, w])
    ax.set_xticks([0, 1], ["men (n = %d)" % len(data[0]), "women (n = %d)" % len(data[1])])
    ax.set_ylabel("Whole-brain coupling (mean RERt, Fisher z)")
    ax.set_title("Coupling by sex: women %+.3f\n(age-adjusted, p = %.2f)" % (b[1], p[1]), fontsize=10)

    ax = axs[1]
    dots(ax, W, "rert", "oef")
    b, t, p = ols(W.oef.values, [a, w, (W.rert - W.rert.mean()).values])
    r, pr = stats.pearsonr(W.rert, W.oef)
    xs = np.linspace(W.rert.min(), W.rert.max(), 2)
    ax.plot(xs, W.oef.mean() + b[2] * (xs - W.rert.mean()), color="k", lw=1.5)
    ax.set_xlabel("Whole-brain coupling (mean RERt)")
    ax.set_ylabel("Whole-brain OEF (voxel median, mean over regions)")
    ax.set_title("OEF against coupling, per subject: r = %.2f\n(slope %.2f per unit z, age + sex adjusted p = %.2f)"
                 % (r, b[2], p[2]), fontsize=10)

    ax = axs[2]
    R = L[(L.stat == "OEF") & (L.roi == region)].copy()
    R["site"] = R.subject.str[:3]
    st = S.loc[region]
    ba, bs, br = st["OEF_age_beta"], st["OEF_sex_2_beta"], st["OEF_ncrc_RERt_beta"]
    R["adj"] = R.value - ba * (R.age - R.age.mean()) - bs * (R.sex == 2)
    dots(ax, R, "ncrc_RERt", "adj")
    xs = np.linspace(R.ncrc_RERt.min(), R.ncrc_RERt.max(), 2)
    ax.plot(xs, R.adj.mean() + br * (xs - R.ncrc_RERt.mean()), color="k", lw=1.5)
    ax.set_xlabel("%s coupling (RERt)" % region)
    ax.set_ylabel("OEF (ROI fit), adjusted to mean age, men")
    ax.set_title("%s (n = %d): slope %.2f per unit z\np = %.4f, q = %.3f (FDR over %d regions)"
                 % (region, len(R), br, st["OEF_ncrc_RERt_p"], st["OEF_ncrc_RERt_q"],
                    int(S["OEF_ncrc_RERt_p"].notna().sum())), fontsize=10)

    for ax in axs:
        ax.grid(color="0.92")
        ax.set_axisbelow(True)
    h = [plt.Line2D([], [], ls="", marker=mk, color=c, mec="k", mew=0.5, label="%s, %s" % (s, sl))
         for s, c in SITES for mk, sl in [("o", "men"), ("s", "women")]]
    axs[2].legend(handles=h, loc="lower right", frameon=False, fontsize=8)
    fig.suptitle("NCRC coupling (RERt), %d healthy subjects; whole brain: %d regions every subject has"
                 % (n, len(common)), fontsize=11, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=170)
    print("whole brain: %d subjects, %d regions" % (n, len(common)))


if __name__ == "__main__":
    main(*sys.argv[1:])
