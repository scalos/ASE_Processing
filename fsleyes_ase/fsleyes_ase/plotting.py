"""The 1D plot, drawn with matplotlib on any Axes (the FSLeyes view, or a file for tests and export).

Fit-run panel (aseSorted): log signal against tau; short / long / excluded frames coloured as the MATLAB
viewer, one marker shape per echo; the fit curves; the 1.5x t_crit line and its buffer window; the
current frame; a readout of the parameter values and fit RMS. Any other 4D file whose sidecar names
a frame axis gets a plain panel (value against that axis, excluded frames marked).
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
