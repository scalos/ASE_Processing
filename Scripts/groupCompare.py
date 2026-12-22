"""Two group-statistics runs compared region by region: e.g. main's run on the old ase/ tree against the same
run (same settings) from the hemostat pipeline on hemoProc.

  $FSLDIR/bin/python Scripts/groupCompare.py <run A> <run B> <out folder> [--labels main,hemostat]
      [--rename old=new,...]

--rename: stats of run A named differently in run B, as A's name=B's name (main's asl_CBF_pasl is hemostat's
aslcollab_CBF_pasl: the collaborators' maps became the source aslcollab). A's stats, and model terms named after
them (regional covariates), are renamed before the runs are paired; the report lists the renames.

<run A>, <run B>: group run folders (with tables/group_ROI_long.csv, group_ROI_Stats.csv, group_subjects.csv).
Subjects are matched by subject and session whatever the naming (bch046_250816 and sub-bch046_ses-250816 are the
same session). Values are compared on what both runs used: the long table (subject x region x stat, the values
that went into the models) and the model table (per region: adjusted mean, each term's beta, t and p).

Writes into <out folder>:
  groupcompare_report.txt     the summary below, in words
  groupcompare_values.csv     every pair of values (subject, region, stat, A, B, nVox A and B)
  groupcompare_subjects.csv   per subject and stat: pairs, median difference, median |standardized difference|
  groupcompare_regions.csv    per region and stat: the same
  groupcompare_terms.csv      per region, stat and model term: beta, t, p in A and B
  groupcompare_values.png     B against A per stat (every subject x region), with the identity line
  groupcompare_subjects.png   per subject and stat: median standardized difference (which sessions moved)
  groupcompare_terms.png      model t values, B against A, per stat and term

A standardized difference is (B - A) / SD, SD being the spread of A's values of that stat over all subjects and
regions: comparable across stats, and stable where values are near 0 (z-scored sources), unlike a ratio.
"""
import argparse
import os
import re
import sys

import numpy as np
import pandas as pd
import warnings
import matplotlib
matplotlib.use("Agg")
warnings.filterwarnings("ignore", "Mean of empty slice")       # medians of groups with no finite pairs: nan
import matplotlib.pyplot as plt  # noqa: E402

ID_RE = [re.compile(r"^sub-([A-Za-z0-9]+)_ses-([A-Za-z0-9]+)$"), re.compile(r"^([A-Za-z]+[0-9]+)_([0-9]+)$")]
TERM_RE = re.compile(r"^(?P<stat>.+?)_(?P<term>.+)_(?P<q>beta|se|t|p|q)$")
plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "axes.grid": True, "grid.alpha": .3})


def corr(x, y):
    """Pearson r over the pairs where both are finite (nan with fewer than 3)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    return np.corrcoef(x[ok], y[ok])[0, 1] if ok.sum() > 2 else np.nan


def session_key(s):
    for rx in ID_RE:
        m = rx.match(str(s))
        if m:
            return "%s_%s" % m.groups()
    return str(s)


def read_run(run):
    t = os.path.join(run, "tables")
    need = ["group_ROI_long.csv", "group_ROI_Stats.csv", "group_subjects.csv"]
    missing = [n for n in need if not os.path.isfile(os.path.join(t, n))]
    if missing:
        sys.exit("%s: missing %s" % (run, ", ".join(missing)))
    L = pd.read_csv(os.path.join(t, "group_ROI_long.csv"))
    if "roi" not in L.columns and "region" in L.columns:
        L = L.rename(columns={"region": "roi"})
    L["key"] = L["subject"].map(session_key)
    S = pd.read_csv(os.path.join(t, "group_ROI_Stats.csv")).rename(columns={"Row": "roi"})
    Sub = pd.read_csv(os.path.join(t, "group_subjects.csv"))
    Sub["key"] = Sub["subject"].map(session_key)
    return L, S, Sub


def rename_stats(L, S, pairs):
    """Run A's stat names changed to run B's: the long table's stat column, and the model table's columns
    <stat>_... and ..._<stat>_... (a regional covariate as a term)."""
    if not pairs:
        return L, S
    L = L.copy()
    L["stat"] = L["stat"].replace(pairs)
    cols = {}
    for c in S.columns:
        n = c
        for old, new in sorted(pairs.items(), key=lambda kv: len(kv[0]), reverse=True):
            if n == old or n.startswith(old + "_"):
                n = new + n[len(old):]
            n = n.replace("_" + old + "_", "_" + new + "_")
        cols[c] = n
    return L, S.rename(columns=cols)


def model_terms(S, stats):
    """Long form of the model table: roi, stat, term, beta, t, p (and the adjusted mean as term 'adjMean')."""
    rows = []
    for c in S.columns:
        if c == "roi":
            continue
        if c.endswith("_adjMean"):
            st = c[:-len("_adjMean")]
            if st in stats:
                rows += [(r, st, "adjMean", "beta", v) for r, v in zip(S["roi"], S[c])]
            continue
        if not TERM_RE.match(c):
            continue
        st = next((s for s in sorted(stats, key=len, reverse=True) if c.startswith(s + "_")), None)
        if st is None:
            continue
        rest = c[len(st) + 1:]
        term, q = rest.rsplit("_", 1)
        if q in ("beta", "t", "p"):
            rows += [(r, st, term, q, v) for r, v in zip(S["roi"], S[c])]
    T = pd.DataFrame(rows, columns=["roi", "stat", "term", "q", "value"])
    return T.pivot_table(index=["roi", "stat", "term"], columns="q", values="value", aggfunc="first").reset_index()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runA")
    ap.add_argument("runB")
    ap.add_argument("out")
    ap.add_argument("--labels", default="A,B")
    ap.add_argument("--rename", default="", help="old=new,...: run A's stat names as run B names them")
    a = ap.parse_args()
    pairs = {}
    for it in [x.strip() for x in a.rename.split(",") if x.strip()]:
        if it.count("=") != 1 or not all(it.split("=")):
            sys.exit("--rename: %r is not old=new" % it)
        old, new = it.split("=")
        pairs[old] = new
    la, lb = (a.labels.split(",") + ["A", "B"])[:2]
    os.makedirs(a.out, exist_ok=True)
    LA, SA, UA = read_run(a.runA)
    LB, SB, UB = read_run(a.runB)
    absent = sorted(set(pairs) - set(LA["stat"]))
    if absent:
        sys.exit("--rename: %s not among %s's stats (%s)" % (", ".join(absent), la, ", ".join(LA["stat"].drop_duplicates())))
    LA, SA = rename_stats(LA, SA, pairs)
    rep = ["Group runs compared", "  %s: %s" % (la, os.path.abspath(a.runA)), "  %s: %s" % (lb, os.path.abspath(a.runB))]
    rep += ["  renamed in %s: %s" % (la, ", ".join("%s -> %s" % kv for kv in pairs.items()))] if pairs else []
    rep.append("")

    # ---- subjects
    incA = set(UA.loc[UA["included"] == 1, "key"]); incB = set(UB.loc[UB["included"] == 1, "key"])
    both = sorted(incA & incB)
    rep.append("Subjects included: %s %d, %s %d, both %d" % (la, len(incA), lb, len(incB), len(both)))
    for name, only, U in ((la, incA - incB, UB), (lb, incB - incA, UA)):
        for k in sorted(only):
            other = U.loc[U["key"] == k, "reason"]
            why = ("; the other run: " + str(other.iloc[0])) if len(other) and str(other.iloc[0]) != "nan" else \
                  ("; not selected by the other run" if not len(other) else "")
            rep.append("  only in %s: %s%s" % (name, k, why))
    rep.append("")

    # ---- values
    statsA, statsB = set(LA["stat"]), set(LB["stat"])
    stats = [s for s in LA["stat"].drop_duplicates() if s in statsB]
    if statsA ^ statsB:
        rep.append("Stats in only one run (not compared): %s" % ", ".join(sorted(statsA ^ statsB)))
    cols = ["key", "roi", "stat", "value", "nVox"]
    V = LA[cols].merge(LB[cols], on=["key", "roi", "stat"], how="outer", suffixes=("_A", "_B"), indicator=True)
    V = V[V["stat"].isin(stats) & V["key"].isin(both)]
    onlyA = V[V["_merge"] == "left_only"]; onlyB = V[V["_merge"] == "right_only"]
    V = V[V["_merge"] == "both"].drop(columns="_merge")
    sd = LA[LA["key"].isin(both)].groupby("stat")["value"].std()
    V["diff"] = V["value_B"] - V["value_A"]
    V["zdiff"] = V["diff"] / V["stat"].map(sd)
    V.rename(columns={"key": "subject", "value_A": la, "value_B": lb, "nVox_A": "nVox_" + la,
                      "nVox_B": "nVox_" + lb}).to_csv(os.path.join(a.out, "groupcompare_values.csv"), index=False)
    if len(onlyA) or len(onlyB):
        rep.append("Subject x region x stat values in only one run (the same subjects): %s %d, %s %d"
                   % (la, len(onlyA), lb, len(onlyB)))
        for name, O in ((la, onlyA), (lb, onlyB)):
            if len(O):
                top = O.groupby("roi").size().sort_values(ascending=False).head(6)
                rep.append("  only in %s, most often: %s" % (name, ", ".join("%s (%d)" % kv for kv in top.items())))
    W = max([14] + [len(x) for x in stats])           # width of the stat column
    rep += ["", "Values (pairs over both runs' subjects and regions; diff = %s - %s; z = diff / SD of %s's values)"
            % (lb, la, la),
            "  %-*s %7s %7s %7s %7s %10s %10s %8s %8s %9s" % (W, "stat", "pairs", "equal", "1 nan", "r", "SD",
                                                          "med diff", "med |z|", "|z|>0.5", "nVox B/A")]
    for st in stats:
        d = V[V["stat"] == st]
        r = corr(d["value_A"], d["value_B"])
        nv = (d["nVox_B"] / d["nVox_A"]).replace([np.inf, -np.inf], np.nan).median()
        eq = (d["value_A"] == d["value_B"]) | (d["value_A"].isna() & d["value_B"].isna())
        onenan = d["value_A"].isna() ^ d["value_B"].isna()
        z = d["zdiff"].dropna()
        rep.append("  %-*s %7d %6.1f%% %7d %7.4f %10.4g %10.3g %8.3f %7.1f%% %9.3f" % (
            W, st, len(d), 100 * eq.mean(), onenan.sum(), r, sd[st], d["diff"].median(), z.abs().median(),
            100 * (z.abs() > 0.5).mean(), nv))
    rep.append("")

    # ---- per subject and per region
    def summary(by):
        g = V.groupby([by, "stat"])
        return pd.DataFrame({"pairs": g.size(), "medDiff": g["diff"].median(),
                             "medAbsZ": g["zdiff"].apply(lambda z: z.abs().median()),
                             "medZ": g["zdiff"].median()}).reset_index()
    PS, PR = summary("key").rename(columns={"key": "subject"}), summary("roi")
    PS.to_csv(os.path.join(a.out, "groupcompare_subjects.csv"), index=False)
    PR.to_csv(os.path.join(a.out, "groupcompare_regions.csv"), index=False)
    for title, P, col in (("Subjects", PS, "subject"), ("Regions", PR, "roi")):
        w = P.groupby(col)["medAbsZ"].max().sort_values(ascending=False)
        rep.append("%s that moved most (largest median |z| over their stats): %s" % (
            title, ", ".join("%s %.2f" % kv for kv in w.head(8).items())))
    rep.append("")

    # ---- model terms
    TA, TB = model_terms(SA, stats), model_terms(SB, stats)
    T = TA.merge(TB, on=["roi", "stat", "term"], suffixes=("_A", "_B"))
    T.to_csv(os.path.join(a.out, "groupcompare_terms.csv"), index=False)
    rep += ["Models (per region; r over regions; sig A / sig B: regions with p < .05 in %s / %s, uncorrected;"
            " changed: significant in one run only)" % (la, lb),
            "  %-*s %-12s %7s %8s %8s %6s %6s %6s %8s" % (W, "stat", "term", "regions", "r beta", "r t",
                                                        "sig A", "sig B", "both", "changed")]
    for (st, term), d in T.groupby(["stat", "term"], sort=False):
        rb = corr(d["beta_A"], d["beta_B"])
        if term == "adjMean":
            rep.append("  %-*s %-12s %7d %8.4f" % (W, st, term, len(d), rb))
            continue
        rt = corr(d["t_A"], d["t_B"])
        sa, sb = d["p_A"] < .05, d["p_B"] < .05
        rep.append("  %-*s %-12s %7d %8.4f %8.4f %6d %6d %6d %8d" % (W, st, term, len(d), rb, rt, sa.sum(), sb.sum(),
                                                                      (sa & sb).sum(), (sa ^ sb).sum()))
    rep.append("")
    open(os.path.join(a.out, "groupcompare_report.txt"), "w").write("\n".join(rep) + "\n")
    print("\n".join(rep))

    # ---- figures
    n = len(stats); nc = min(4, n); nr = int(np.ceil(n / nc))
    fig, ax = plt.subplots(nr, nc, figsize=(3.2 * nc, 3.1 * nr), squeeze=False)
    for i, st in enumerate(stats):
        x = ax[i // nc][i % nc]; d = V[V["stat"] == st]
        lo, hi = np.nanpercentile(np.r_[d["value_A"], d["value_B"]], [0.5, 99.5])
        x.scatter(d["value_A"], d["value_B"], s=3, alpha=.35, lw=0, color="#2166ac")
        x.plot([lo, hi], [lo, hi], color="#444", lw=.8)
        x.set_xlim(lo, hi); x.set_ylim(lo, hi); x.set_aspect("equal", adjustable="box")
        x.set_title("%s  (r %.3f, med |z| %.2f)" % (st, corr(d["value_A"], d["value_B"]), d["zdiff"].abs().median()))
        x.set_xlabel(la); x.set_ylabel(lb)
    for j in range(n, nr * nc):
        ax[j // nc][j % nc].axis("off")
    fig.tight_layout(); fig.savefig(os.path.join(a.out, "groupcompare_values.png"), dpi=200); plt.close(fig)

    subs = sorted(PS["subject"].unique())
    fig, ax = plt.subplots(1, 1, figsize=(max(6, .32 * len(subs) + 2), 3.6))
    w = .8 / max(1, n)
    for i, st in enumerate(stats):
        d = PS[PS["stat"] == st].set_index("subject").reindex(subs)
        ax.bar(np.arange(len(subs)) + (i - (n - 1) / 2) * w, d["medZ"], w, label=st)
    ax.axhline(0, color="#444", lw=.8)
    top = np.nanmax(np.abs(PS["medZ"])) if len(PS) else 0
    lim = max(0.1, 1.15 * top)                         # differences below 0.1 SD read as none
    ax.set_ylim(-lim, lim); ax.set_xlim(-.6, len(subs) - .4)
    ax.set_xticks(np.arange(len(subs))); ax.set_xticklabels(subs, rotation=60, ha="right")
    ax.set_ylabel("median z = (%s - %s) / SD" % (lb, la))
    ax.legend(ncol=min(n, 7), fontsize=7, loc="lower center", bbox_to_anchor=(0.5, 1.01), frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(a.out, "groupcompare_subjects.png"), dpi=200); plt.close(fig)

    pairs = [(st, tm) for (st, tm), _ in T[T["term"] != "adjMean"].groupby(["stat", "term"], sort=False)]
    if pairs:
        n2 = len(pairs); nc = min(4, n2); nr = int(np.ceil(n2 / nc))
        fig, ax = plt.subplots(nr, nc, figsize=(3.2 * nc, 3.1 * nr), squeeze=False)
        for i, (st, tm) in enumerate(pairs):
            x = ax[i // nc][i % nc]; d = T[(T["stat"] == st) & (T["term"] == tm)]
            m = np.nanmax(np.abs(np.r_[d["t_A"], d["t_B"]])) * 1.05
            sig = (d["p_A"] < .05) | (d["p_B"] < .05)
            x.scatter(d["t_A"][~sig], d["t_B"][~sig], s=6, color="#999", lw=0)
            x.scatter(d["t_A"][sig], d["t_B"][sig], s=8, color="#d95f02", lw=0)
            x.plot([-m, m], [-m, m], color="#444", lw=.8)
            for v in (-1.96, 1.96):
                x.axvline(v, color="#bbb", lw=.5, ls="--"); x.axhline(v, color="#bbb", lw=.5, ls="--")
            x.set_xlim(-m, m); x.set_ylim(-m, m); x.set_aspect("equal", adjustable="box")
            x.set_title("%s: %s (t)" % (st, tm)); x.set_xlabel(la); x.set_ylabel(lb)
        for j in range(n2, nr * nc):
            ax[j // nc][j % nc].axis("off")
        fig.tight_layout(); fig.savefig(os.path.join(a.out, "groupcompare_terms.png"), dpi=200); plt.close(fig)


if __name__ == "__main__":
    main()
