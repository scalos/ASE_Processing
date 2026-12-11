"""The 1D plot, drawn with matplotlib on any Axes (the FSLeyes view, or a file for tests and export).

Fit-run panel (aseSorted): log signal against tau; short / long / excluded frames coloured as the MATLAB
viewer, one marker shape per echo; the fit curves; the 1.5x t_crit line and its buffer window; the
current frame; a readout of the parameter values and fit RMS. Any other 4D file whose sidecar names
a frame axis gets a plain panel (value against that axis, excluded frames marked).
3D (two echoes or more): the fit as surfaces over tau and TE (draw_fit_panel_3d).
"""
import csv

import matplotlib.patheffects as patheffects
import numpy as np

from .fitrun import fit_curves

SHORT = (0.0667, 0.4431, 0.7451)
LONG = (0.5216, 0.0863, 0.8196)
EXCL = (0.8667, 0.3294, 0.0)
CURRENT = (0.2314, 0.6667, 0.1961)
MARKERS = ["o", "s", "^", "D", "v", "p"]
LINES = ["-", "--", ":", "-.", "-", "--"]           # fit curves, one style per echo
FIT_COLOR = "k"
FIT_HALO = [patheffects.withStroke(linewidth=3.8, foreground="white")]
FIT_ZORDER = 2                                      # 2: behind the points (3); 4: in front
POINT_ALPHA = 0.6                                   # translucent: the fit lines show through


class PlotOptions(object):
    def __init__(self, excluded=True, fits=True, tcrit=True, legend=True):
        self.excluded = excluded
        self.fits = fits
        self.tcrit = tcrit
        self.legend = legend


class Panel(object):
    """What one panel shows: kept for picking (frame of a clicked point) and CSV export."""

    def __init__(self, label, xlabel, ylabel):
        self.label = label
        self.xlabel = xlabel
        self.ylabel = ylabel
        self.points = []      # dicts: frame, x, y, group, used
        self.curves = []      # (name, t, y)
        self.pickers = {}     # artist -> frame indices
        self.readout = ""


def fit_panel_data(run, signal, BL, BS):
    """Points of one fit-run panel: (frames, tau, log signal, group) with group short / long / excluded."""
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.log(signal)
    y[~np.isfinite(y)] = np.nan
    isS = run.short & run.use
    isL = run.long & run.use
    group = np.where(isS, "short", np.where(isL, "long", "excluded"))
    return np.arange(len(run.taus)), run.taus, y, group


def readout_text(r, normErr=True, roi=False):
    def f(v, fmt):
        return fmt % v if v is not None and np.isfinite(v) else "-"
    err = r.get("imErr", np.nan)
    errs = f(err * 100 if normErr else err, "%.2f %%" if normErr else "%.1f")
    lines = [
        "R2   %s 1/s     RMS long  %s" % (f(r.get("R2"), "%6.1f"), f(r.get("RMS_L"), "%.4f")),
        "R2'  %s 1/s     RMS short %s" % (f(r.get("R2P"), "%6.1f"), f(r.get("RMS_S"), "%.4f")),
        "vCBV %s %%       %s %s" % (f(r.get("vCBV", np.nan) * 100, "%6.1f"), "nVox     " if roi else "imErr    ",
                                    f(r.get("nVox"), "%.0f") if roi else errs),
        "OEF  %s %%" % f(r.get("OEF", np.nan) * 100, "%6.1f"),
    ]
    if not roi and r.get("qualityMask") is not None and np.isfinite(r.get("qualityMask", np.nan)):
        lines.append("quality mask: %s" % ("kept" if r["qualityMask"] > 0 else "excluded"))
    return "\n".join(lines)


def draw_fit_panel(ax, run, signal, BL, BS, readout, current=None, opts=None, title="", roi=False,
                   empty_text="No valid points"):
    opts = opts or PlotOptions()
    p = Panel(title, "tau (dTE + TE_e - TE_1) [ms]", "log(S)")
    frames, x, y, group = fit_panel_data(run, signal, BL, BS)
    for i in frames:
        p.points.append({"frame": int(i), "x": float(x[i]), "y": float(y[i]), "group": str(group[i]),
                         "echo": int(run.echo[i]), "used": bool(run.use[i])})
    used = np.isfinite(y) & (group != "excluded")
    if not np.any(used):
        ax.text(0.5, 0.5, empty_text, transform=ax.transAxes, ha="center", va="center", fontsize=14 if "\n" not in empty_text else 11)
        ax.set_title(title, fontsize=9)
        p.readout = readout_text(readout, run.normErr, roi)
        return p
    for e in range(1, run.nEchos + 1):
        mk = MARKERS[(e - 1) % len(MARKERS)]
        ls = LINES[(e - 1) % len(LINES)]
        inE = run.echo == e
        sfx = " (echo %d)" % e if run.nEchos > 1 else ""
        for g, col, lab in (("short", SHORT, "short regime"), ("long", LONG, "long regime")):
            m = inE & (group == g) & np.isfinite(y)
            if np.any(m):
                art = ax.scatter(x[m], y[m], s=22, color=col, marker=mk, label=lab + sfx, picker=5, zorder=3,
                                 alpha=POINT_ALPHA)
                p.pickers[art] = frames[m]
        m = inE & (group == "excluded") & np.isfinite(y)
        if opts.excluded and np.any(m):
            art = ax.scatter(x[m], y[m], s=26, color=EXCL, marker="x", linewidths=1.5, label="excluded" + sfx,
                             picker=5, zorder=3, alpha=POINT_ALPHA)
            p.pickers[art] = frames[m]
        if opts.fits:
            TEe = run.TEs[np.argmax(inE)] / 1000.0
            yL, yS = fit_curves(BL, BS, run.nEchos, TEe)
            shown = False                          # both regimes' fits look alike: one legend entry per echo
            for fn, g, lab in ((yL, "long", "long fit"), (yS, "short", "short fit")):
                m = inE & (group == g)
                if fn is not None and np.any(m):
                    t = np.linspace(np.nanmin(x[m]), np.nanmax(x[m]), 100)
                    yy = fn(t)
                    ax.plot(t, yy, ls, color=FIT_COLOR, lw=1.8, zorder=FIT_ZORDER, path_effects=FIT_HALO,
                            label="_nolegend_" if shown else "fit" + sfx)
                    shown = True
                    p.curves.append((lab + sfx, t, yy))
    yv = y[used]
    lo, hi = np.nanmin(yv), np.nanmax(yv)
    pad = max(hi - lo, 1e-6) * 0.1
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xlim(np.nanmin(x), np.nanmax(x))
    band = run.regime_band() if opts.tcrit else None
    if band is not None:
        lo, hi, source = band
        if source == "tauRegimeEdges":             # edges set directly: t_crit played no part
            ax.axvspan(lo, hi, color=(1, 0, 0), alpha=0.12, zorder=1,
                       label="between regimes (short <= %g, long >= %g ms; tauRegimeEdges)" % (lo, hi))
        else:
            ax.axvspan(lo, hi, color=(1, 0, 0), alpha=0.12, zorder=1,
                       label="buffer window (%g-%g ms)" % (lo, hi))
            if np.isfinite(run.t_crit):
                ax.axvline(run.t_crit, color="k", lw=1, label="1.5x t_crit (%.1f ms)" % run.t_crit, zorder=1)
    if current is not None and 0 <= current < len(x) and np.isfinite(x[current]):
        ax.axvline(x[current], color=CURRENT, lw=1.2,
                   label="frame %d (echo %d, %.1f ms)" % (current, run.echo[current], x[current]), zorder=1)
        if np.isfinite(y[current]):                # the current frame's own point, in the line's green
            ax.scatter([x[current]], [y[current]], s=70, color=CURRENT, edgecolors="k", linewidths=1.0,
                       marker=MARKERS[(int(run.echo[current]) - 1) % len(MARKERS)], zorder=5, label="_nolegend_")
    ax.set_xlabel(p.xlabel)
    ax.set_ylabel(p.ylabel)
    ax.set_title(title, fontsize=9)
    if opts.legend:
        ax.legend(fontsize=7, loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False)
    p.readout = readout_text(readout, run.normErr, roi)
    return p


def can_draw_3d(run):
    """3D needs two echoes or more: then the long-regime fit has two regressors (TE and tau)."""
    return run is not None and run.nEchos > 1 and len(set(np.round(run.TEs, 6))) > 1


def draw_fit_panel_3d(ax, run, signal, BL, BS, readout, current=None, opts=None, title="", roi=False,
                      empty_text="No valid points"):
    """The fit as surfaces over tau (x, ms) and the echo time TE (y, ms), log signal vertical; ax: a 3D
    axes. Long regime: the plane ln S = a - R2*TE - R2'*|tau| (its tilt along TE is R2, along tau R2');
    short regime: the sheet ln S = b + k*tau^2 - R2*TE (curved along tau, same tilt along TE). Each frame
    at its own tau and TE, with a stem to its regime's surface (its residual); excluded frames without.
    The long plane continues, faint, to tau = 0, where its gap above the short sheet is vCBV (a - b, the
    same at every TE). Returns a Panel, as draw_fit_panel (picking, CSV)."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    opts = opts or PlotOptions()
    p = Panel(title, "tau (dTE + TE_e - TE_1) [ms]", "log(S)")
    frames, x, y, group = fit_panel_data(run, signal, BL, BS)
    te = run.TEs.astype(float)
    for i in frames:
        p.points.append({"frame": int(i), "x": float(x[i]), "y": float(y[i]), "group": str(group[i]),
                         "echo": int(run.echo[i]), "used": bool(run.use[i])})
    used = np.isfinite(y) & (group != "excluded")
    if not np.any(used):
        ax.text2D(0.5, 0.5, empty_text, transform=ax.transAxes, ha="center", va="center", fontsize=11)
        ax.set_axis_off()
        p.readout = readout_text(readout, run.normErr, roi)
        return p
    tes = sorted(set(te[np.isfinite(te)]))
    TEg = np.array([tes[0], tes[-1]])
    handles = []
    fitted = np.full(len(x), np.nan)
    zv = y[used]
    zlo, zhi = float(np.nanmin(zv)), float(np.nanmax(zv))
    fits = opts.fits and BL is not None and len(BL) >= 3 and np.all(np.isfinite(BL[:3]))
    if fits:
        a, R2, R2P = BL[0], BL[1], BL[2]
        long_fn = lambda t, e: a - R2 * e / 1000.0 - R2P * np.abs(t) / 1000.0
        have_short = BS is not None and len(BS) > 0 and np.isfinite(BS[0])
        if have_short:
            b = BS[0]
            k = BS[1] if len(BS) > 1 and np.isfinite(BS[1]) else 0.0
            short_fn = lambda t, e: b + k * (t / 1000.0) ** 2 - R2 * e / 1000.0
            zhi = max(zhi, float(long_fn(0.0, TEg[0])))   # the vCBV gap at tau = 0 stays in view
    pad = max(zhi - zlo, 1e-6) * 0.1
    zlim = (zlo - pad, zhi + pad)
    # 3D axes do not clip: cut surfaces and lines where they leave the vertical range
    clip = lambda Z: np.where((Z >= zlim[0]) & (Z <= zlim[1]), Z, np.nan)
    if fits:
        for g, fn, col, lab in (("long", long_fn, LONG, "long-regime plane (tilt: R2 along TE, R2' along tau)"),
                                ("short", short_fn if have_short else None, SHORT,
                                 "short-regime sheet (curved along tau, R2 along TE)")):
            m = (group == g) & np.isfinite(x)
            if fn is None or not np.any(m):
                continue
            T = np.linspace(np.nanmin(x[m]), np.nanmax(x[m]), 30)
            GT, GE = np.meshgrid(T, TEg)
            GZ = fn(GT, GE)
            ax.plot_surface(GT, GE, clip(GZ), color=col, alpha=0.22, linewidth=0, shade=False, zorder=1)
            for j, e in enumerate(TEg):                   # the fit line of each echo (the 2D plot's curves)
                ax.plot(T, np.full(len(T), e), clip(GZ[j]), LINES[j % len(LINES)], color=FIT_COLOR, lw=1.4,
                        zorder=2)
            for j in range(run.nEchos):
                inE = (run.echo == j + 1)
                if np.any(inE):
                    e = te[np.argmax(inE)]
                    p.curves.append(("%s fit (echo %d)" % (g, j + 1), T, fn(T, e)))
            fitted[m] = fn(x[m], te[m])
            handles.append(Patch(facecolor=col, alpha=0.35, label=lab))
        if have_short:                                    # the long plane continued to tau = 0, and the gap
            lm = (group == "long") & np.isfinite(x)
            if np.any(lm):
                t0 = float(np.nanmin(np.abs(x[lm])))
                T = np.linspace(0.0, t0, 10)
                GT, GE = np.meshgrid(T, TEg)
                ax.plot_surface(GT, GE, clip(long_fn(GT, GE)), color=LONG, alpha=0.08, linewidth=0,
                                shade=False, zorder=1)
                e0 = TEg[0]
                ax.plot([0, 0], [e0, e0], [short_fn(0.0, e0), long_fn(0.0, e0)], "-", color=EXCL, lw=2.5,
                        zorder=4)
                handles.append(Line2D([], [], color=EXCL, lw=2.5,
                                      label="vCBV: gap between the surfaces at tau = 0 (%.1f %%)" % ((a - b) * 100)))
    # stems: each used frame to its regime's surface
    for i in np.flatnonzero(used & np.isfinite(fitted)):
        ax.plot([x[i], x[i]], [te[i], te[i]], [fitted[i], y[i]], "-", color="#999999", lw=0.7, zorder=2)
    if np.any(used & np.isfinite(fitted)):
        handles.append(Line2D([], [], color="#999999", lw=0.8, label="residual (to the surface)"))
    inZ = np.isfinite(y) & (y >= zlim[0]) & (y <= zlim[1])   # as the 2D axes cut points off at their limits
    for e in range(1, run.nEchos + 1):
        mk = MARKERS[(e - 1) % len(MARKERS)]
        inE = run.echo == e
        sfx = " (echo %d)" % e
        for g, col, lab in (("short", SHORT, "short regime"), ("long", LONG, "long regime")):
            m = inE & (group == g) & inZ
            if np.any(m):
                art = ax.scatter(x[m], te[m], y[m], s=22, color=col, marker=mk, label=lab + sfx, picker=5,
                                 depthshade=False, alpha=0.85, zorder=3)
                p.pickers[art] = frames[m]
        m = inE & (group == "excluded") & inZ
        if opts.excluded and np.any(m):
            art = ax.scatter(x[m], te[m], y[m], s=26, color=EXCL, marker="x", linewidths=1.5,
                             label="excluded" + sfx, picker=5, depthshade=False, zorder=3)
            p.pickers[art] = frames[m]
    zlo, zhi = zlim
    pad = 0.0
    band = run.regime_band() if opts.tcrit else None
    if band is not None:                                  # the band between the regimes: two faint walls
        lo, hi, source = band
        for t in (lo, hi):
            wall = [[(t, TEg[0], zlo - pad), (t, TEg[1], zlo - pad), (t, TEg[1], zhi + pad), (t, TEg[0], zhi + pad)]]
            ax.add_collection3d(Poly3DCollection(wall, facecolor=(1, 0, 0), alpha=0.07, edgecolor=(1, 0, 0, 0.3)))
        handles.append(Patch(facecolor=(1, 0, 0), alpha=0.2, label="between regimes (%.4g-%.4g ms%s)" % (
            lo, hi, "; tauRegimeEdges" if source == "tauRegimeEdges" else "")))
    if current is not None and 0 <= current < len(x) and np.isfinite(x[current]) and inZ[current]:
        ax.scatter([x[current]], [te[current]], [y[current]], s=80, color=CURRENT, edgecolors="k", linewidths=1.0,
                   marker=MARKERS[(int(run.echo[current]) - 1) % len(MARKERS)], depthshade=False, zorder=5)
        handles.append(Line2D([], [], color=CURRENT, marker="o", ls="", markeredgecolor="k",
                              label="frame %d (echo %d, %.1f ms)" % (current, run.echo[current], x[current])))
    ax.set_zlim(*zlim)
    ax.set_xlabel("tau [ms]")
    ax.set_ylabel("TE [ms]")
    ax.set_zlabel("log(S)")
    ax.set_yticks(tes)
    ax.set_yticklabels(["%g" % t for t in tes], fontsize=7)
    ax.set_title(title, fontsize=9)
    try:
        ax.set_box_aspect(None, zoom=0.85)
    except TypeError:                                     # matplotlib < 3.6
        pass
    if opts.legend:
        pts_h, _ = ax.get_legend_handles_labels()
        ax.legend(handles=pts_h + handles, fontsize=7, loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False)
    p.readout = readout_text(readout, run.normErr, roi)
    return p


def draw_series_panel(ax, x, y, excluded=None, current=None, title="", xlabel="frame", ylabel="value", opts=None):
    """A 4D file with a frame axis but no fit: its value per volume."""
    opts = opts or PlotOptions()
    p = Panel(title, xlabel, ylabel)
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ex = np.zeros(len(x), bool) if excluded is None else np.asarray(excluded, bool)
    idx = np.arange(len(x))
    for i in idx:
        p.points.append({"frame": int(i), "x": float(x[i]), "y": float(y[i]),
                         "group": "excluded" if ex[i] else "used", "used": not ex[i]})
    m = ~ex & np.isfinite(y)
    if np.any(m):
        p.pickers[ax.scatter(x[m], y[m], s=18, color=SHORT, picker=5, label="frames", zorder=3)] = idx[m]
    m = ex & np.isfinite(y)
    if opts.excluded and np.any(m):
        p.pickers[ax.scatter(x[m], y[m], s=22, color=EXCL, marker="x", picker=5, label="excluded", zorder=3)] = idx[m]
    if current is not None and 0 <= current < len(x):
        ax.axvline(x[current], color=CURRENT, lw=1.2, label="volume %d" % current)
        if np.isfinite(y[current]):
            ax.scatter([x[current]], [y[current]], s=60, color=CURRENT, edgecolors="k", linewidths=1.0,
                       zorder=5, label="_nolegend_")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=9)
    if opts.legend and (np.any(ex) or current is not None):
        ax.legend(fontsize=7, loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False)
    return p


def frame_of_pick(panel, artist, ind):
    """Frame index of a picked point (first of ind), or None."""
    fr = panel.pickers.get(artist)
    if fr is None or len(ind) == 0:
        return None
    return int(fr[int(ind[0])])


def export_csv(path, panels):
    """Points and curves of every panel: one row per point or curve sample."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["panel", "kind", "name", "frame", "x", "y", "group", "used"])
        for p in panels:
            for pt in p.points:
                w.writerow([p.label, "point", "", pt["frame"], pt["x"], pt["y"], pt["group"], int(pt["used"])])
            for name, t, yy in p.curves:
                for a, b in zip(t, yy):
                    w.writerow([p.label, "curve", name, "", float(a), float(b), "", ""])
