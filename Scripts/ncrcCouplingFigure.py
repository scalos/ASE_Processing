"""NCRC coupling with bER (ncrc.bER_z: Fisher z of BOLD against bER = dO2/dCO2; ncrc.RERt in runs
before 2026-12-15) against sex and OEF, per subject and per region, from a group run with the regional
source ncrc (group_ROI_long.csv, group_ROI_Stats.csv). Writes a figure and two tables beside it.

Whole brain: the regions with a voxel-median OEF and a coupling value in every subject; a subject's
whole-brain coupling and OEF are means over those regions (OEF: voxel median; also the ROI fit over the
regions every subject has with it).

Figure, color and marker shape by sex:
  1. each subject's whole-brain coupling by sex;
  2. each subject's whole-brain OEF against whole-brain coupling;
  3. OEF (ROI fit) against coupling in one region, adjusted to the mean age and to men (the region's
     model value ~ age + sex + bER_z from the group run; the line is its bER_z slope).

Tables (<out stem>_subjects.csv, <out stem>_regions.csv):
  subjects: subject, age, sex, whole-brain bER_z, OEF (voxel median) and OEF (ROI fit);
  regions, OEF (ROI fit) per region: the group run's model (value ~ age + sex + bER_z: slope, p, q), and the
  split model value ~ age + sex + whole-brain bER_z + (region's bER_z - whole-brain bER_z) (each slope and p),
  the SDs of the two coupling parts and their correlation. Fitted here by OLS, not by the pipeline.
Pooled (<out stem>_pooled.csv), OEF (ROI fit) and OEF_med, every region and subject in one model:
  value ~ region + age + sex + whole-brain bER_z + relative bER_z, relative = the region's bER_z minus the
  subject's whole-brain bER_z, centred within the subject (so its slope compares a subject's own regions);
  mixed models with a subject random intercept, then also a random slope of relative bER_z; and a summary
  test, one slope per subject (region-centred values), t-test and Wilcoxon across subjects.
Tests: OLS with age (centred) and sex as covariates.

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

COL = "ncrc_bER_z"                                     # coupling with bER (Fisher z), regional covariate
MARK = {1: ("o", "men"), 2: ("s", "women")}                           # sex codes 1 male, 2 female
COLORS = {1: (0.16, 0.42, 0.70), 2: (0.85, 0.45, 0.10)}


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
    for sx, (m, _) in MARK.items():
        p = d[d.sex == sx]
        ax.scatter(p[x], p[y], marker=m, s=40, color=COLORS[sx], edgecolor="k", lw=0.5, zorder=3)


def whole_brain(L):
    """(per-subject table, regions used): means over the regions every subject has, voxel-median OEF."""
    m = L[L.stat == "OEF_med"]
    n = m.subject.nunique()
    common = m.groupby("roi").subject.nunique()
    common = common[common == n].index
    W = (m[m.roi.isin(common)].groupby("subject")
         .agg(age=("age", "first"), sex=("sex", "first"), ber_z=(COL, "mean"), oef_med=("value", "mean"))
         .reset_index())
    f = L[L.stat == "OEF"]
    cf = f.groupby("roi").subject.nunique()
    cf = cf[cf == f.subject.nunique()].index
    W = W.merge(f[f.roi.isin(cf)].groupby("subject").value.mean().rename("oef_fit").reset_index(), on="subject")
    return W, common


def split_regions(L, S, W):
    """Per region (OEF, ROI fit): the run's bER_z term and the split model."""
    wb = W.set_index("subject").ber_z
    rows = []
    for roi, d in L[L.stat == "OEF"].groupby("roi"):
        if len(d) < 6 or roi not in S.index:
            continue
        a = (d.age - d.age.mean()).values
        w = (d.sex == 2).astype(float).values
        g = d.subject.map(wb).values
        rel = d[COL].values - g
        b, _, p = ols(d.value.values, [a, w, g - g.mean(), rel - rel.mean()])
        st = S.loc[roi]
        rows.append(dict(roi=roi, n=len(d), ber_z_slope=st["OEF_%s_beta" % COL], ber_z_p=st["OEF_%s_p" % COL],
                         ber_z_q=st["OEF_%s_q" % COL], wholebrain_slope=b[2], wholebrain_p=p[2],
                         regional_slope=b[3], regional_p=p[3], sd_wholebrain=np.std(g, ddof=1),
                         sd_regional=np.std(rel, ddof=1), r_region_wholebrain=np.corrcoef(d[COL], g)[0, 1]))
    return pd.DataFrame(rows)


def pooled(L, W):
    """The pooled model's rows, per OEF summary and test."""
    import statsmodels.formula.api as smf
    wb = W.set_index("subject").ber_z
    rows = []
    for stat in ("OEF", "OEF_med"):
        d = L[L.stat == stat].copy()
        d["wb_c"] = d.subject.map(wb) - wb.mean()
        rel = d[COL] - d.subject.map(wb)
        d["rel_w"] = rel - rel.groupby(d.subject).transform("mean")
        d["age_c"] = d.age - d.age.mean()
        d["female"] = (d.sex == 2).astype(float)
        base = dict(stat=stat, n_obs=len(d), n_subjects=d.subject.nunique(), n_regions=d.roi.nunique())
        for re, lab in ((None, "mixed, subject intercept"), ("~rel_w", "mixed, subject intercept + slope")):
            m = smf.mixedlm("value ~ C(roi) + age_c + female + wb_c + rel_w", d, groups=d.subject,
                            re_formula=re).fit(reml=True)
            for term, name in (("rel_w", "relative bER_z"), ("wb_c", "whole-brain bER_z")):
                rows.append(dict(base, test=lab, term=name, slope=m.params[term], se=m.bse[term],
                                 p=m.pvalues[term], n_positive=np.nan))
        v = d.value - d.groupby("roi").value.transform("mean")
        c = d.rel_w - d.groupby("roi").rel_w.transform("mean")
        v, c = v.to_numpy(), c.to_numpy()
        sl = np.array([np.polyfit(c[i], v[i], 1)[0] for i in d.groupby("subject").indices.values()])
        for lab, p in (("per-subject slopes, t-test", stats.ttest_1samp(sl, 0).pvalue),
                       ("per-subject slopes, Wilcoxon", stats.wilcoxon(sl).pvalue)):
            rows.append(dict(base, test=lab, term="relative bER_z", slope=np.mean(sl) if "t-test" in lab
                             else np.median(sl), se=np.std(sl, ddof=1) / np.sqrt(len(sl)), p=p,
                             n_positive=int((sl > 0).sum())))
    return pd.DataFrame(rows)


def main(group, out, region="ctx-rh-precuneus"):
    L = pd.read_csv(os.path.join(group, "tables", "group_ROI_long.csv"))
    S = pd.read_csv(os.path.join(group, "tables", "group_ROI_Stats.csv")).set_index("Row")
    old = "ncrc_RERt"                          # runs before 2026-12-15 named the measure RERt
    if COL not in L.columns and old in L.columns:
        L = L.rename(columns={old: COL})
        S = S.rename(columns=lambda c: c.replace("_" + old + "_", "_" + COL + "_"))
    L = L[np.isfinite(L.value) & np.isfinite(L[COL])]
    W, common = whole_brain(L)
    R = split_regions(L, S, W)
    stem = os.path.splitext(out)[0]
    W.to_csv(stem + "_subjects.csv", index=False, float_format="%.6g")
    R.to_csv(stem + "_regions.csv", index=False, float_format="%.6g")
    P = pooled(L, W)
    P.to_csv(stem + "_pooled.csv", index=False, float_format="%.6g")

    a = (W.age - W.age.mean()).values
    w = (W.sex == 2).astype(float).values
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.4))

    ax = axs[0]
    rng = np.random.default_rng(0)
    data = [W[W.sex == sx].ber_z.values for sx in MARK]
    bp = ax.boxplot(data, positions=[0, 1], widths=0.5, whis=(0, 100), patch_artist=True,
                    medianprops=dict(color="k", lw=2))
    for b, sx in zip(bp["boxes"], MARK):
        b.set(facecolor=(*COLORS[sx], 0.15), edgecolor=COLORS[sx])
    for i, (sx, (m, _)) in enumerate(MARK.items()):
        p = W[W.sex == sx]
        ax.scatter(i + rng.uniform(-0.12, 0.12, len(p)), p.ber_z, marker=m, s=40, color=COLORS[sx],
                   edgecolor="k", lw=0.5, zorder=3)
    b, t, p = ols(W.ber_z.values, [a, w])
    ax.set_xticks([0, 1], ["%s (n = %d)" % (MARK[sx][1], len(v)) for sx, v in zip(MARK, data)])
    ax.set_ylabel("Whole-brain bER coupling (Fisher z)")
    ax.set_title("Coupling by sex: women %+.3f\n(age-adjusted, p = %.2f)" % (b[1], p[1]), fontsize=10)

    ax = axs[1]
    dots(ax, W, "ber_z", "oef_med")
    b, t, p = ols(W.oef_med.values, [a, w, (W.ber_z - W.ber_z.mean()).values])
    r, pr = stats.pearsonr(W.ber_z, W.oef_med)
    xs = np.linspace(W.ber_z.min(), W.ber_z.max(), 2)
    ax.plot(xs, W.oef_med.mean() + b[2] * (xs - W.ber_z.mean()), color="k", lw=1.5)
    ax.set_xlabel("Whole-brain bER coupling (Fisher z)")
    ax.set_ylabel("Whole-brain OEF (voxel median, mean over regions)")
    ax.set_title("OEF against coupling, per subject: r = %.2f (p = %.2f)\n(slope %.2f per unit z, age + sex "
                 "adjusted p = %.2f)" % (r, pr, b[2], p[2]), fontsize=10)

    ax = axs[2]
    D = L[(L.stat == "OEF") & (L.roi == region)].copy()
    st = S.loc[region]
    D["adj"] = D.value - st["OEF_age_beta"] * (D.age - D.age.mean()) - st["OEF_sex_2_beta"] * (D.sex == 2)
    dots(ax, D, COL, "adj")
    xs = np.linspace(D[COL].min(), D[COL].max(), 2)
    ax.plot(xs, D.adj.mean() + st["OEF_%s_beta" % COL] * (xs - D[COL].mean()), color="k", lw=1.5)
    ax.set_xlabel("%s bER coupling (Fisher z)" % region)
    ax.set_ylabel("OEF (ROI fit), adjusted to mean age, men")
    ax.set_title("%s (n = %d): slope %.2f per unit z\np = %.4f, q = %.3f (FDR over %d regions)"
                 % (region, len(D), st["OEF_%s_beta" % COL], st["OEF_%s_p" % COL], st["OEF_%s_q" % COL],
                    int(S["OEF_%s_p" % COL].notna().sum())), fontsize=10)

    for ax in axs:
        ax.grid(color="0.92")
        ax.set_axisbelow(True)
    h = [plt.Line2D([], [], ls="", marker=m, color=COLORS[sx], mec="k", mew=0.5, label=l) for sx, (m, l) in MARK.items()]
    axs[2].legend(handles=h, loc="lower right", frameon=False, fontsize=9)
    fig.suptitle("Coupling of BOLD with bER (Fisher z), %d healthy subjects; whole brain: %d regions every subject has"
                 % (len(W), len(common)), fontsize=11, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=170)
    print("whole brain: %d subjects, %d regions; tables %s_subjects.csv, %s_regions.csv"
          % (len(W), len(common), os.path.basename(stem), os.path.basename(stem)))
    print("split model, %d regions: regional part up in %d, p < 0.05 in %d; whole-brain part p < 0.05 in %d"
          % (len(R), (R.regional_slope > 0).sum(), (R.regional_p < 0.05).sum(), (R.wholebrain_p < 0.05).sum()))
    print(P[["stat", "test", "term", "slope", "p", "n_positive"]].to_string(index=False, float_format="%.4f"))


if __name__ == "__main__":
    main(*sys.argv[1:])
