"""Group mode of the ASE plot: each subject's value of one region and summary, from a group statistics run
(group_ROI_long.csv), against the model term chosen in the regions panel.

  - a continuous term (age): value against it; the group model's line (all of its terms, refitted here on
    the same points, so it matches the table; categorical terms at the sample's mix) and, dashed, the same
    model fitted on one site's subjects only (bch: all young, so age is not confounded with site);
  - a categorical term (any covariate with levels: sex_2, group_mdt, ...; numbers or text, two or more
    levels): one column per level of its column, with a box (median, quartiles), and each level's mean with
    its 95% confidence interval. Values are adjusted to the mean of the model's continuous terms (the
    level means are then the model's estimates), or raw (adjust=False).
Points: colour = site (the subject name's letters: mdh, bch), filled circle = sex 2 (women), open square =
sex 1 (men); the highlighted subject larger, with its name. Kept free of wx so it can be tested.
"""
import re

import numpy as np

SITE_COLOURS = {"mdh": "#d95f02", "bch": "#1b9e77"}
OTHER_COLOUR = "#7570b3"
SITE_ONLY = "bch"              # the dashed line: the model fitted on this site's subjects alone


def site_of(subject):
    m = re.match(r"^([A-Za-z]+)", str(subject))
    return m.group(1).lower() if m else ""


def term_kind(term, covariates):
    """("continuous", column) or ("categorical", column, level) for a model term, or None."""
    if term in covariates:
        return ("continuous", term)
    for c in covariates:
        if term.startswith(c + "_"):
            return ("categorical", c, term[len(c) + 1:])
    return None


def norm_level(v):
    """A level as text: numbers as %g (2.0 -> "2"), text stripped; "" for missing."""
    try:
        f = float(v)
        return "" if not np.isfinite(f) else "%g" % f
    except (TypeError, ValueError):
        return str(v).strip()


def levels_of(values):
    """Distinct levels of a column (numbers in numeric order, else alphabetical), missing left out."""
    lv = sorted(set(norm_level(v) for v in values) - {""})
    try:
        return sorted(lv, key=float)
    except ValueError:
        return lv


def at_level(values, level):
    """1.0 where a column equals a level, else 0.0."""
    want = norm_level(level)
    return np.array([1.0 if norm_level(v) == want else 0.0 for v in values])


def design(pts, terms, covariates):
    """Model matrix [1, terms...] for the points (continuous terms as they are, categorical ones as 0/1),
    and the names of its columns. Columns without variation are left out."""
    n = len(pts["value"])
    cols, names = [np.ones(n)], ["(intercept)"]
    for t in terms:
        k = term_kind(t, covariates)
        if k is None:
            continue
        if k[0] == "continuous":
            x = np.asarray(pts[k[1]], float)
        else:
            x = at_level(pts[k[1]], k[2])
        if np.nanstd(x) > 0:
            cols.append(x)
            names.append(t)
    return np.column_stack(cols), names


def fit(pts, terms, covariates):
    """{term: beta} (and "(intercept)") of value ~ 1 + terms by least squares, or None (too few points)."""
    X, names = design(pts, terms, covariates)
    y = np.asarray(pts["value"], float)
    if len(y) < X.shape[1] + 1:
        return None
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    return dict(zip(names, b))


def predict(beta, pts, terms, covariates, at):
    """Model value for each row of `at` ({term: values}); terms missing from `at` are set to the points'
    mean (categorical: the share at that level)."""
    n = len(next(iter(at.values())))
    y = np.full(n, beta.get("(intercept)", 0.0))
    for t in terms:
        if t not in beta:
            continue
        if t in at:
            x = np.asarray(at[t], float)
        else:
            k = term_kind(t, covariates)
            x = np.full(n, np.mean(np.asarray(pts[k[1]], float)) if k[0] == "continuous"
                        else np.mean(at_level(pts[k[1]], k[2])))
        y = y + beta[t] * x
    return y


class GroupPanel(object):
    """What was drawn (for the readout, picking and Save CSV)."""

    def __init__(self):
        self.points = None        # dict of arrays
        self.artists = []         # (artist, indices into points)
        self.readout = ""
        self.lines = {}           # name -> (x, y)
        self.x = None
        self.y = None


def level_at(col, level, terms, covariates):
    """{term: 0/1} for every term of a categorical column, for one of its levels (the reference level: all 0)."""
    out = {}
    for t in terms:
        k = term_kind(t, covariates)
        if k is not None and k[0] == "categorical" and k[1] == col:
            out[t] = np.array([1.0 if norm_level(k[2]) == norm_level(level) else 0.0])
    return out


def t975(df):
    """Two-sided 95% t quantile."""
    try:
        from scipy.stats import t
        return float(t.ppf(0.975, df))
    except Exception:                                    # noqa: BLE001 (no scipy: a close approximation)
        return 1.96 + 2.4 / max(df, 1) + 1.6 / max(df, 1) ** 2


def draw(ax, pts, region, stat, term, terms, covariates, stats_row=None, highlight=None, legend=True,
         adjust=True):
    """Draw the group plot on ax; returns a GroupPanel. stats_row: the group table's values for the readout
    ({label: value}); highlight: a subject to mark; adjust: a categorical term's values adjusted to the mean
    of the continuous terms (else raw)."""
    gp = GroupPanel()
    gp.points = pts
    ylab = stat.replace("_med", " (voxel median)") if stat.endswith("_med") else stat + " (ROI fit)"
    if pts is None or len(pts["value"]) == 0:
        ax.text(0.5, 0.5, "no subject values for %s, %s" % (region, stat), transform=ax.transAxes, ha="center")
        return gp
    k = term_kind(term, covariates)
    if k is None:
        ax.text(0.5, 0.5, "term %s: no matching column in group_ROI_long.csv" % term, transform=ax.transAxes,
                ha="center")
        return gp
    beta = fit(pts, terms, covariates)
    subj = np.asarray(pts["subject"], dtype=object)
    site = np.array([site_of(s) for s in subj])
    sex = np.array([float(norm_level(v)) if norm_level(v).replace(".", "", 1).isdigit() else np.nan
                    for v in pts["sex"]]) if "sex" in pts else np.full(len(subj), np.nan)
    y = np.asarray(pts["value"], float)
    if k[0] == "continuous":
        x = np.asarray(pts[k[1]], float)
        xlab = k[1]
    else:
        col = k[1]
        lv = [norm_level(v) for v in pts[col]]
        levels = levels_of(pts[col])
        rng = np.random.RandomState(0)                    # fixed jitter: the same picture every redraw
        x = np.array([levels.index(v) if v in levels else np.nan for v in lv], float) \
            + rng.uniform(-0.12, 0.12, len(lv))
        cont = [t for t in terms if t != term and (term_kind(t, covariates) or ("",))[0] == "continuous"]
        adjusted = bool(adjust and beta is not None and [t for t in cont if t in beta])
        if adjusted:                                      # to the mean of the continuous terms
            for t in cont:
                if t in beta:
                    v = np.asarray(pts[t], float)
                    y = y - beta[t] * (v - np.mean(v))
        xlab = col
        ax.set_xticks(range(len(levels)))
        ax.set_xticklabels([_level_label(col, v) for v in levels])
        ax.set_xlim(-0.6, len(levels) - 0.4)
        # behind the points: a box per level (median, quartiles)
        groups = [y[np.array(lv) == v] for v in levels]
        if all(len(g) for g in groups):
            ax.boxplot(groups, positions=range(len(levels)), widths=0.5, showfliers=False, patch_artist=True,
                       boxprops=dict(facecolor="#e6e6e6", edgecolor="#999999"),
                       medianprops=dict(color="#666666"), whiskerprops=dict(color="#999999"),
                       capprops=dict(color="#999999"), zorder=1)
            ax.set_xticks(range(len(levels)))
            ax.set_xticklabels([_level_label(col, v) for v in levels])
    gp.x, gp.y = x, y
    # points: colour by site, filled circle women (sex 2), open square men (sex 1)
    for s in sorted(set(site)):
        for sx, marker, filled in ((2.0, "o", True), (1.0, "s", False), (None, "^", True)):
            sel = (site == s) & ((sex == sx) if sx is not None else ~np.isin(sex, [1.0, 2.0]))
            if not sel.any():
                continue
            c = SITE_COLOURS.get(s, OTHER_COLOUR)
            lab = "%s, %s" % (s or "?", {2.0: "women", 1.0: "men"}.get(sx, "sex ?"))
            a = ax.scatter(x[sel], y[sel], s=36, marker=marker, facecolors=c if filled else "none",
                           edgecolors=c, linewidths=1.4, label=lab, picker=5, zorder=3)
            gp.artists.append((a, np.flatnonzero(sel)))
    # model lines
    if beta is not None:
        if k[0] == "continuous":
            xs = np.linspace(np.nanmin(x), np.nanmax(x), 50)
            ys = predict(beta, pts, terms, covariates, {term: xs})
            ax.plot(xs, ys, "-", color="k", lw=1.6, label="model (all subjects)", zorder=2)
            gp.lines["model"] = (xs, ys)
            one = site == SITE_ONLY
            if one.sum() >= 4:
                sub = {c: np.asarray(v)[one] for c, v in pts.items()}
                b1 = fit(sub, terms, covariates)
                if b1 is not None and term in b1:
                    xs1 = np.linspace(np.nanmin(x[one]), np.nanmax(x[one]), 50)
                    ys1 = predict(b1, sub, terms, covariates, {term: xs1})
                    ax.plot(xs1, ys1, "--", color=SITE_COLOURS.get(SITE_ONLY, "k"), lw=1.4,
                            label="model, %s only (n=%d)" % (SITE_ONLY, one.sum()), zorder=2)
                    gp.lines["model_" + SITE_ONLY] = (xs1, ys1)
    if k[0] == "categorical":
        # each level's mean (adjusted: the model's estimate) with its 95% confidence interval
        name = "%s mean" % ("adjusted" if adjusted else "raw")
        means, lo, hi = [], [], []
        for j, v in enumerate(levels):
            g = y[np.array(lv) == v]
            m = float(np.mean(g)) if len(g) else np.nan
            h = t975(len(g) - 1) * float(np.std(g, ddof=1)) / np.sqrt(len(g)) if len(g) > 1 else np.nan
            means.append(m)
            lo.append(m - h)
            hi.append(m + h)
            ax.plot([j - 0.3, j + 0.3], [m, m], "-", color="k", lw=2, zorder=2,
                    label=("%s %s ± 95%% CI" % ("age-adjusted" if adjusted and cont == ["age"] else
                                                ("adjusted" if adjusted else "raw"), "mean")) if j == 0 else None)
            if np.isfinite(h):
                ax.errorbar([j + 0.34], [m], yerr=[[h], [h]], fmt="none", ecolor="k", elinewidth=1.4, capsize=4,
                            zorder=2)
        gp.lines[name] = (np.arange(len(levels)), np.array(means))
        gp.lines[name + "_ci_low"] = (np.arange(len(levels)), np.array(lo))
        gp.lines[name + "_ci_high"] = (np.arange(len(levels)), np.array(hi))
    # highlighted subject
    if highlight is not None and highlight in set(subj):
        i = int(np.flatnonzero(subj == highlight)[0])
        ax.scatter([x[i]], [y[i]], s=150, marker="o", facecolors="none", edgecolors="k", linewidths=2, zorder=4)
        ax.annotate(highlight, (x[i], y[i]), xytext=(6, 6), textcoords="offset points", fontsize=8)
    if k[0] == "categorical":
        adj = (" (adjusted to mean %s)" % ", ".join(t for t in cont if t in beta)) if adjusted else " (raw)"
    else:
        adj = ""
    ax.set_xlabel(xlab)
    ax.set_ylabel(ylab + adj)
    ax.set_title("%s   %s vs %s   (n=%d)" % (region, stat, term, len(y)), fontsize=10)
    ax.grid(True, alpha=0.3)
    if legend:
        ax.legend(fontsize=7, loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False)
    # readout: the table's numbers for this region and summary
    lines = []
    for lab, v in (stats_row or {}).items():
        lines.append("%-22s %s" % (lab, _fmt(v)))
    if highlight is not None and highlight in set(subj):
        i = int(np.flatnonzero(subj == highlight)[0])
        lines += ["", highlight, "%-22s %s" % ("value", _fmt(pts["value"][i]))]
        for c in covariates:
            lines.append("%-22s %s" % (c, _fmt(pts[c][i])))
        if beta is not None:
            at = {}
            for t in terms:
                kk = term_kind(t, covariates)
                if kk is None or t not in beta:
                    continue
                v = pts[kk[1]][i]
                at[t] = np.array([float(v) if kk[0] == "continuous" else at_level([v], kk[2])[0]])
            pr = predict(beta, pts, terms, covariates, at)[0]
            lines.append("%-22s %s" % ("model prediction", _fmt(pr)))
    gp.readout = "\n".join(lines)
    return gp


LEVEL_NAMES = {"sex": {"1": "men (1)", "2": "women (2)"}}     # cov_table_ase codes


def _level_label(col, v):
    return LEVEL_NAMES.get(col, {}).get(norm_level(v), "%s %s" % (col, v) if norm_level(v) else "?")


def _fmt(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(v):
        return "-"
    if v != 0 and (abs(v) < 1e-3 or abs(v) >= 1e4):
        return "%.3g" % v
    return "%.4g" % v


def pick(gp, artist, ind):
    """Index into gp.points of a picked point, or None."""
    for a, idx in gp.artists:
        if a is artist and len(ind):
            return int(idx[ind[0]])
    return None


def export_csv(path, gp, region, stat):
    import csv
    pts = gp.points or {}
    cols = [c for c in pts if c != "value"]
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["region", "stat"] + cols + ["value", "x_plotted", "y_plotted"])
        for i in range(len(pts.get("value", []))):
            w.writerow([region, stat] + [pts[c][i] for c in cols] + [pts["value"][i], gp.x[i], gp.y[i]])
        for name, (xs, ys) in gp.lines.items():
            for a, b in zip(xs, ys):
                w.writerow([region, stat] + [name] + [""] * (len(cols) - 1) + ["", a, b])
