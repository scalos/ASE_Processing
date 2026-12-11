"""SNR by site: box and whisker of each subject's median voxel SNR, brain and clean deep WM.

SNR is the fit's repetition SNR (estimateRepNoise: S0 / sigma, sigma from the difference between the
two repetitions), the lower of the two echoes per voxel (snrMin, as quality bit 3 uses it). Each point
is one subject's median over the tissue, from calibrateQuality's distributions.csv. Subjects: the
calibration and validation subjects (the 18 healthy subjects of the group statistics); age and sex from
the group run's group_subjects.csv. Mann-Whitney U test between the sites.

  $FSLDIR/bin/python Scripts/snrSiteFigure.py <calibration dir> <group_subjects.csv> <out.png> [dB|noDB]
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

SITES = [("bch", (0.16, 0.42, 0.70)), ("mdh", (0.78, 0.22, 0.12))]   # as groupAgeFigure
MARK = {1: "o", 2: "s"}                                                # sex codes 1 male, 2 female
TISSUES = [("brain", "Brain"), ("cleanDeepWM", "Clean deep WM")]


def main(cal_dir, subj_csv, out, run="dB"):
    d = pd.read_csv(os.path.join(cal_dir, "distributions.csv"))
    d = d[(d.stat == "snrMin") & d.run.str.endswith("-" + run) & d.role.isin(["calib", "valid"])]
    S = pd.read_csv(subj_csv)[["subject", "sex", "age"]]
    d = d.merge(S, on="subject", how="left")
    d["site"] = d.subject.str[:3]

    fig, axs = plt.subplots(1, 2, figsize=(8.6, 4.6), sharey=True)
    rng = np.random.default_rng(0)
    rows = []
    for ax, (t, tl) in zip(axs, TISSUES):
        x = d[d.tissue == t]
        data = [x[x.site == s].p50.values for s, _ in SITES]
        bp = ax.boxplot(data, positions=[0, 1], widths=0.5, whis=(0, 100), patch_artist=True,
                        medianprops=dict(color="k", lw=2), showcaps=True)
        for b, (_, c) in zip(bp["boxes"], SITES):
            b.set(facecolor=(*c, 0.15), edgecolor=c, lw=1.2)
        for i, (s, c) in enumerate(SITES):
            xs = x[x.site == s]
            for sx, m in MARK.items():
                p = xs[xs.sex == sx]
                ax.scatter(i + rng.uniform(-0.12, 0.12, len(p)), p.p50, marker=m, s=34, color=c,
                           edgecolor="k", lw=0.5, zorder=3)
        pval = mannwhitneyu(data[0], data[1]).pvalue
        med = [np.median(v) for v in data]
        ax.set_title(f"{tl}\nmedian {med[0]:.0f} vs {med[1]:.0f}, Mann-Whitney p = {pval:.2f}", fontsize=10)
        ax.set_xticks([0, 1], [f"{s}\n(n = {len(v)}, age {x[x.site == s].age.min():.0f}-{x[x.site == s].age.max():.0f})"
                               for (s, _), v in zip(SITES, data)])
        ax.grid(axis="y", color="0.9")
        ax.set_axisbelow(True)
        rows.append((t, *med, pval))
    axs[0].set_ylabel("Median voxel SNR per subject (S0 / repetition noise,\nlower of the two echoes)")
    axs[0].set_ylim(0, None)
    h = [plt.Line2D([], [], ls="", marker=m, color="0.5", mec="k", mew=0.5, label=l)
         for m, l in [("o", "men"), ("s", "women")]]
    axs[1].legend(handles=h, loc="lower right", frameon=False, fontsize=9)
    fig.suptitle(f"SNR by site, 18 healthy subjects (stage 3 {run} fits; whiskers: full range)", fontsize=11, x=0.02, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=170)
    for r in rows:
        print("%s: bch %.1f, mdh %.1f, p = %.3f" % r)


if __name__ == "__main__":
    main(*sys.argv[1:])
