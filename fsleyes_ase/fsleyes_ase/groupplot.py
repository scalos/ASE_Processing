"""Group mode of the ASE plot: each subject's value of one region and summary, from a group statistics run
(group_ROI_long.csv), against the model term chosen in the regions panel.

  - a continuous term (age): value against it; the group model's line (all of its terms, refitted here on
    the same points, so it matches the table; categorical terms at the sample's mix) and, dashed, the same
    model fitted on a subset (style "subset": the subjects with inSubset = 1, group.subsetLine; off by default);
  - a categorical term (any covariate with levels: sex_2, group_mdt, ...; numbers or text, two or more
    levels): one column per level of its column, with a box (median, quartiles), and each level's mean with
    its 95% confidence interval. Values are adjusted to the mean of the model's continuous terms (the
    level means are then the model's estimates), or raw (adjust=False).
  - 3D (draw3d): the model as a surface over two of its columns, each subject with a stem to it (its
    residual); optionally slid along the surface to the mean of the second axis (the 2D Adjusted view).
Points: colour by one column and marker shape by another (style "colourBy", "markerBy": columns of
group_ROI_long.csv; group.colourBy and group.markerBy record the run's choice), one per level in sorted
order; nothing is read from subject names. The highlighted subject larger, with its name. Kept free of wx
so it can be tested.
"""
import numpy as np

COLOURS = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d", "#666666"]
ONE_COLOUR = "#1b9e77"
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
SUBSET = "inSubset"            # long-table column: 1 = the subject is in group.subsetLine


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
        self.coords = None        # [(name, values)] per plotted coordinate (3D); None: x, y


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
         adjust=True, style=None):
    """Draw the group plot on ax; returns a GroupPanel. stats_row: the group table's values for the readout
    ({label: value}); highlight: a subject to mark; adjust: a categorical term's values adjusted to the mean
    of the continuous terms (else raw); style: {"colourBy", "markerBy": columns, "subset": the subset line's
    label, its subjects marked by the inSubset column}."""
    style = style or {}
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
    _scatter(gp, pts, style, lambda sel, **kw: ax.scatter(x[sel], y[sel], **kw))
    # model lines
    if beta is not None:
        if k[0] == "continuous":
            xs = np.linspace(np.nanmin(x), np.nanmax(x), 50)
            ys = predict(beta, pts, terms, covariates, {term: xs})
            ax.plot(xs, ys, "-", color="k", lw=1.6, label="model (all subjects)", zorder=2)
            gp.lines["model"] = (xs, ys)
            one = _in_subset(pts) if style.get("subset") else None
            if one is not None and one.sum() >= 4:
                sub = {c: np.asarray(v)[one] for c, v in pts.items()}
                b1 = fit(sub, terms, covariates)
                if b1 is not None and term in b1:
                    xs1 = np.linspace(np.nanmin(x[one]), np.nanmax(x[one]), 50)
                    ys1 = predict(b1, sub, terms, covariates, {term: xs1})
                    ax.plot(xs1, ys1, "--", color="#555555", lw=1.4,
                            label="model, %s (n=%d)" % (style["subset"], one.sum()), zorder=2)
                    gp.lines["model_subset"] = (xs1, ys1)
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
    gp.readout = _readout(pts, stats_row, highlight, terms, covariates, beta)
    return gp


def _levels_by(pts, col):
    """(level per point as text, sorted levels) of a column; one level "" without the column."""
    n = len(pts["value"])
    if not col or col not in pts:
        return np.array([""] * n, dtype=object), [""]
    lv = np.array([norm_level(v) for v in pts[col]], dtype=object)
    return lv, levels_of(pts[col])


def _in_subset(pts):
    """Points in the subset line's subjects (inSubset = 1), or None without the column."""
    if SUBSET not in pts:
        return None
    v = np.asarray(pts[SUBSET], float)
    return np.isfinite(v) & (v == 1)


def _scatter(gp, pts, style, scatter):
    """The subjects' points: one colour per level of style["colourBy"], one marker per level of
    style["markerBy"] (sorted levels; missing values last); scatter(sel, **kw) draws the selected points
    (2D or 3D) and returns the artist."""
    cb, mb = style.get("colourBy") or "", style.get("markerBy") or ""
    clv, cl = _levels_by(pts, cb)
    mlv, ml = _levels_by(pts, mb)
    cl = cl + [v for v in sorted(set(clv) - set(cl), key=str)]           # missing values ("") last
    ml = ml + [v for v in sorted(set(mlv) - set(ml), key=str)]
    for i, c in enumerate(cl):
        for j, m in enumerate(ml):
            sel = (clv == c) & (mlv == m)
            if not sel.any():
                continue
            colour = COLOURS[i % len(COLOURS)] if cb else ONE_COLOUR
            lab = ", ".join(_level_label(col, v) for col, v in ((cb, c), (mb, m)) if col) or "subjects"
            a = scatter(sel, s=36, marker=MARKERS[j % len(MARKERS)], facecolors=colour, edgecolors=colour,
                        linewidths=1.4, label=lab, picker=5, zorder=3)
            gp.artists.append((a, np.flatnonzero(sel)))


def _term_values(pts, t, covariates):
    """A term's column in the design: a continuous column as it is, a categorical level as 0/1."""
    k = term_kind(t, covariates)
    return np.asarray(pts[k[1]], float) if k[0] == "continuous" else at_level(pts[k[1]], k[2])


def _readout(pts, stats_row, highlight, terms, covariates, beta):
    """The table's numbers for the region and summary; the highlighted subject's values and prediction."""
    subj = np.asarray(pts["subject"], dtype=object)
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
    return "\n".join(lines)


# ---------------------------------------------------------------------------- 3D: the model's surface
def model_columns(terms, covariates):
    """The covariate columns the model's terms come from, in model order, each once (sex for sex_2)."""
    out = []
    for t in terms:
        k = term_kind(t, covariates)
        if k is not None and k[1] not in out:
            out.append(k[1])
    return out


def other_axes(term, terms, covariates):
    """Columns that can go on the second horizontal axis of the 3D plot: the model's other columns,
    continuous ones first."""
    k = term_kind(term, covariates)
    cols = [c for c in model_columns(terms, covariates) if k is None or c != k[1]]
    return [c for c in cols if c in covariates and term_kind(c, covariates)[0] == "continuous"] + \
        [c for c in cols if not (c in covariates and term_kind(c, covariates)[0] == "continuous")]


class _Axis(object):
    """One horizontal axis of the 3D plot: a model column, continuous (its values) or categorical (one
    position per level, 0, 1, ...)."""

    def __init__(self, col, pts, terms, covariates):
        self.col = col
        self.terms = [t for t in terms if (term_kind(t, covariates) or (None, None))[1] == col]
        self.continuous = col in covariates and term_kind(col, covariates)[0] == "continuous" and col in terms
        if self.continuous:
            self.pos = np.asarray(pts[col], float)
            self.levels = None
            self.grid = np.linspace(np.nanmin(self.pos), np.nanmax(self.pos), 20)
        else:
            self.levels = levels_of(pts[col])
            lv = [norm_level(v) for v in pts[col]]
            self.pos = np.array([self.levels.index(v) if v in self.levels else np.nan for v in lv], float)
            self.grid = np.arange(len(self.levels), dtype=float)
        self.mean = float(np.nanmean(self.pos))

    def at(self, positions, covariates):
        """{term: values} of this column's terms at axis positions (categorical: the level there)."""
        positions = np.asarray(positions, float)
        if self.continuous:
            return {self.col: positions}
        out = {}
        for t in self.terms:
            lev = norm_level(term_kind(t, covariates)[2])
            j = self.levels.index(lev) if lev in self.levels else -1
            out[t] = (np.round(positions) == j).astype(float)
        return out


def draw3d(ax, pts, region, stat, term, other, terms, covariates, stats_row=None, highlight=None,
           legend=True, adjust=True, style=None):
    """The group model as a surface over two of its columns: the chosen term's column (x) and `other`
    (y), the summary vertical; each subject at its own values, with a stem to the surface (its residual).
    The surface is the model refitted on the same points (it matches the table); terms not on the axes are
    held at the sample's mean (categorical: its mix), and each point is moved by the same amount
    (value - beta * (its value - the mean)), so its stem stays its residual. A categorical axis has one
    position per level and the surface is flat between levels (with two levels: the plane of the 0/1
    model column). adjust (other continuous): also each point slid along the surface to the mean of
    `other`, as the 2D Adjusted view. ax: a 3D axes (projection="3d"). Returns a GroupPanel."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    gp = GroupPanel()
    gp.points = pts
    zlab = stat.replace("_med", " (voxel median)") if stat.endswith("_med") else stat + " (ROI fit)"
    k = term_kind(term, covariates)
    msg = None
    if pts is None or len(pts["value"]) == 0:
        msg = "no subject values for %s, %s" % (region, stat)
    elif k is None:
        msg = "term %s: no matching column in group_ROI_long.csv" % term
    elif other not in other_axes(term, terms, covariates):
        msg = "3D needs a second model column (the model of %s has only %s)" % (stat, k[1])
    beta = fit(pts, terms, covariates) if msg is None else None
    if msg is None and beta is None:
        msg = "too few subjects for the model"
    if msg is not None:
        ax.text2D(0.5, 0.5, msg, transform=ax.transAxes, ha="center")
        ax.set_axis_off()
        return gp
    style = style or {}
    subj = np.asarray(pts["subject"], dtype=object)
    ax_x = _Axis(k[1], pts, terms, covariates)
    ax_y = _Axis(other, pts, terms, covariates)
    x, yv = ax_x.pos.copy(), ax_y.pos.copy()
    if ax_x.levels is not None and ax_y.levels is not None:   # both categorical: spread the points a little
        rng = np.random.RandomState(0)
        x = x + rng.uniform(-0.08, 0.08, len(x))
        yv = yv + rng.uniform(-0.08, 0.08, len(yv))
    # the value, moved off the terms that are not on the axes (to their mean), as the surface holds them
    off = [t for t in terms if t in beta and t not in ax_x.terms + ax_y.terms]
    z = np.asarray(pts["value"], float).copy()
    for t in off:
        v = _term_values(pts, t, covariates)
        z = z - beta[t] * (v - np.mean(v))
    # each point's model value: the surface at its own column values
    at_pts = {}
    at_pts.update(ax_x.at(ax_x.pos, covariates))
    at_pts.update(ax_y.at(ax_y.pos, covariates))
    fitted = predict(beta, pts, terms, covariates, at_pts)
    # the surface
    GX, GY = np.meshgrid(ax_x.grid, ax_y.grid)
    at = {}
    at.update(ax_x.at(GX.ravel(), covariates))
    at.update(ax_y.at(GY.ravel(), covariates))
    GZ = predict(beta, pts, terms, covariates, at).reshape(GX.shape)
    ax.plot_surface(GX, GY, GZ, color="#888888", alpha=0.18, linewidth=0, shade=False, zorder=1)
    gp.lines["model surface"] = (GX.ravel(), GY.ravel(), GZ.ravel())
    # lines along the continuous axis at each level of a categorical axis (both continuous: a few)
    for i in range(GX.shape[0]) if ax_y.levels is not None else np.linspace(0, GX.shape[0] - 1, 5).astype(int):
        ax.plot(GX[i], GY[i], GZ[i], "-", color="k", lw=1.4 if ax_y.levels is not None else 0.6,
                alpha=0.9 if ax_y.levels is not None else 0.4, zorder=2)
    for j in range(GX.shape[1]) if ax_x.levels is not None else np.linspace(0, GX.shape[1] - 1, 5).astype(int):
        ax.plot(GX[:, j], GY[:, j], GZ[:, j], "-", color="k", lw=1.4 if ax_x.levels is not None else 0.6,
                alpha=0.9 if ax_x.levels is not None else 0.4, zorder=2)
    # residual stems, then the points
    for i in range(len(z)):
        ax.plot([x[i], x[i]], [yv[i], yv[i]], [fitted[i], z[i]], "-", color="#999999", lw=0.8, zorder=2)
    _scatter(gp, pts, style, lambda sel, **kw: ax.scatter(x[sel], yv[sel], z[sel], depthshade=False, **kw))
    gp.coords = [("x_plotted", x), ("y_plotted", yv), ("z_plotted", z)]
    extra = []
    # adjusted: slide each point along the surface to the mean of the other (continuous) axis
    slid = bool(adjust and ax_y.continuous and other in beta)
    if slid:
        m = ax_y.mean
        zs = z - beta[other] * (yv - m)
        for i in range(len(z)):
            ax.plot([x[i], x[i]], [yv[i], m], [z[i], zs[i]], ":", color="#555555", lw=0.8, zorder=2)
        ax.scatter(x, np.full(len(x), m), zs, s=22, marker="o", facecolors="#555555", edgecolors="none",
                   alpha=0.5, depthshade=False, zorder=3)
        xs = ax_x.grid
        aat = dict(ax_x.at(xs, covariates))
        aat.update(ax_y.at(np.full(len(xs), m), covariates))
        ax.plot(xs, np.full(len(xs), m), predict(beta, pts, terms, covariates, aat), "-", color="#d62728",
                lw=2, zorder=2)
        gp.coords.append(("z_slid_to_mean_%s" % other, zs))
        extra = [Line2D([], [], color="#555555", marker="o", ls=":", alpha=0.6,
                        label="slid along the surface to mean %s" % other),
                 Line2D([], [], color="#d62728", lw=2, label="model at mean %s" % other)]
    gp.x, gp.y = x, z
    # highlighted subject
    if highlight is not None and highlight in set(subj):
        i = int(np.flatnonzero(subj == highlight)[0])
        ax.scatter([x[i]], [yv[i]], [z[i]], s=150, marker="o", facecolors="none", edgecolors="k", linewidths=2,
                   depthshade=False, zorder=4)
        ax.text(x[i], yv[i], z[i], "  " + str(highlight), fontsize=8)
    for a, setter, ticks, labels in ((ax_x, ax.set_xlabel, ax.set_xticks, ax.set_xticklabels),
                                     (ax_y, ax.set_ylabel, ax.set_yticks, ax.set_yticklabels)):
        setter(a.col)
        if a.levels is not None:
            ticks(range(len(a.levels)))
            labels([_level_label(a.col, v) for v in a.levels], fontsize=7)
    ax.set_zlabel(zlab + ((" (adjusted to mean %s)" % ", ".join(off)) if off else ""))
    ax.set_title("%s   %s vs %s and %s   (n=%d)" % (region, stat, k[1], other, len(z)), fontsize=10)
    try:
        ax.set_box_aspect(None, zoom=0.85)                # room for the axis labels
    except TypeError:                                     # matplotlib < 3.6
        pass
    if legend:
        handles, _ = ax.get_legend_handles_labels()
        handles += [Patch(facecolor="#888888", alpha=0.3, label="model surface (all subjects)"),
                    Line2D([], [], color="#999999", lw=0.8, label="residual (to the surface)")] + extra
        ax.legend(handles=handles, fontsize=7, loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False)
    gp.readout = _readout(pts, stats_row, highlight, terms, covariates, beta)
    return gp


def _level_label(col, v):
    """A level as the column names it: "sex 2", "group ctrl"; "?" for a missing value."""
    return "%s %s" % (col, norm_level(v)) if norm_level(v) else "%s ?" % col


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
    """The subjects (their columns, value and plotted coordinates), then every drawn line (and the 3D
    surface's grid) as rows named by the line."""
    import csv
    pts = gp.points or {}
    cols = [c for c in pts if c != "value"]
    coords = gp.coords or [("x_plotted", gp.x), ("y_plotted", gp.y)]
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["region", "stat"] + cols + ["value"] + [n for n, _ in coords])
        for i in range(len(pts.get("value", []))):
            w.writerow([region, stat] + [pts[c][i] for c in cols] + [pts["value"][i]] + [v[i] for _, v in coords])
        for name, arrays in gp.lines.items():
            for row in zip(*arrays):
                w.writerow([region, stat] + [name] + [""] * (len(cols) - 1) + [""] + list(row) +
                           [""] * (len(coords) - len(row)))
