"""ASEPlotView: the 1D plot, docked in the FSLeyes window (View menu: "ASE plot").

It follows the FSLeyes cursor and volume slider:
  - the selected overlay decides what is plotted: a file of a fit run plots that run's aseSorted (log
    signal against tau, regimes, fit curves, t_crit window, parameter readout); any other 4D file whose
    sidecar names a frame axis plots its value per volume; anything else keeps the last plot;
  - Stack: one panel per loaded file plotted the same way and sharing the frame axis unit (e.g. tau in
    ms across fit runs), on a shared x-axis;
  - clicking a point moves the volume slider of the plotted file to that frame;
  - Voxel / ROI: ROI mode plots the region under the cursor (the fit's membership and ROI table);
  - Group: each subject's value of a region in a group statistics run against the chosen model term
    (groupplot.py): the group run loaded, else the one the regions panel compares a subject with; the region
    and summary/term follow the Hemo regions panel; the subject last plotted (or clicked) is highlighted;
    3D: the model as a surface over the term's column and a second model column (groupplot.draw3d), its
    rotation kept through redraws until Home.
"""
import logging
import os
import threading

import numpy as np
import wx

import matplotlib
matplotlib.use("WXAgg")
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg, NavigationToolbar2WxAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

import fsleyes.views.viewpanel as viewpanel  # noqa: E402

from . import fitrun, groupplot, placeholders, plotting, quality, regions, session, sidecar  # noqa: E402

MODE_VOXEL, MODE_ROI, MODE_GROUP = 0, 1, 2

log = logging.getLogger(__name__)


class Source(object):
    """Something the view can plot: a fit run (kind 'fit') or a 4D overlay with a frame axis ('series')."""

    def __init__(self, kind, key, label, unit, run=None, overlay=None, frames=None):
        self.kind = kind
        self.key = key
        self.label = label
        self.unit = unit
        self.run = run
        self.overlay = overlay
        self.frames = frames


class _PlotToolbar(NavigationToolbar2WxAgg):
    """matplotlib's toolbar with Home, Back, Forward, Pan and Zoom only (figures are saved with the view's own
    button). The view keeps a zoom across redraws (cursor moves): onView(None) after Home, onView() after any
    change of the view limits."""
    toolitems = [t for t in NavigationToolbar2WxAgg.toolitems
                 if t[0] in ("Home", "Back", "Forward", None, "Pan", "Zoom")]

    ICON = 16                      # the toolbar's tool size (wx's default; matplotlib keeps it)

    def __init__(self, canvas, onView):
        self.__onView = onView
        NavigationToolbar2WxAgg.__init__(self, canvas)

    @staticmethod
    def _icon(name):
        """matplotlib's icon at the tools' own size. matplotlib (3.10) makes it at the platform's toolbar
        size hint (32 on macOS) while the tools stay 16: the icons were shown cropped to their centre (Pan a
        plain +, Zoom part of the lens)."""
        from matplotlib import cbook
        path = cbook._get_data_path("images", name)
        if path.suffix != ".svg":
            return NavigationToolbar2WxAgg._icon(name)
        svg = path.read_bytes()
        try:
            dark = wx.SystemSettings.GetAppearance().IsDark()
        except AttributeError:                     # wxPython < 4.1
            dark = False
        if dark:
            svg = svg.replace(b"fill:black;", b"fill:white;")
        return wx.BitmapBundle.FromSVG(svg, wx.Size(_PlotToolbar.ICON, _PlotToolbar.ICON))

    def home(self, *args):
        self.__onView(None)

    def back(self, *args):
        NavigationToolbar2WxAgg.back(self, *args)
        self.__onView()

    def forward(self, *args):
        NavigationToolbar2WxAgg.forward(self, *args)
        self.__onView()

    def release_zoom(self, event):
        NavigationToolbar2WxAgg.release_zoom(self, event)
        self.__onView()

    def release_pan(self, event):
        NavigationToolbar2WxAgg.release_pan(self, event)
        self.__onView()


class ASEPlotView(viewpanel.ViewPanel):

    @staticmethod
    def title():
        return "ASE plot"

    @staticmethod
    def defaultLocation():
        return wx.BOTTOM, 0.35

    @staticmethod
    def controlOrder():
        return []

    def __init__(self, parent, overlayList, displayCtx, frame):
        viewpanel.ViewPanel.__init__(self, parent, overlayList, displayCtx, frame)
        self.__runs = {}            # manifest path -> FitRun
        self.__primary = None       # Source last plotted
        self.__panels = []          # plotting.Panel per axes
        self.__axes = []
        self.__sources = []
        self.__volOpts = []         # opts we listen to for 'volume'
        self.__regionIdx = None
        self.__wantRegion = None    # (manifest, region, voxel) asked for by the regions panel
        self.__loading = set()
        self.__groups = {}          # group run folder -> GroupRun
        self.__gRegion = None       # group mode: region (raw name)
        self.__subject = None       # group mode: the highlighted subject
        self.__gPanel = None
        self.__ax3d = None          # 3D: the axes drawn last (its view angle is kept)
        self.__angle = None         # (elev, azim, roll) of the 3D view; None: matplotlib's default
        self.__wantOther = None     # 3D: the second axis column chosen
        self.__name = "ASEPlotView_{}".format(id(self))

        main = wx.Panel(self)
        bar = main
        self.__pairs = {}          # control -> the sizer holding it with its label (shown and hidden together)
        self.__mode = wx.Choice(bar, choices=["Voxel", "ROI", "Group"], size=(90, -1))   # macOS: too narrow
        self.__mode.SetSelection(0)
        self.__mode.SetToolTip("What the plot shows.\n"
                               "Voxel: the fit at the voxel under the cursor.\n"
                               "ROI: the fit of the region under the cursor (click in the image to choose it; "
                               "the Region list holds every region at that voxel).\n"
                               "Group: each subject's value in a region of a group statistics run.")
        self.__region = wx.Choice(bar, choices=[], size=(220, -1))
        self.__region.Enable(False)
        self.__region.SetToolTip("ROI: the regions containing the cursor's voxel (largest share first). Group: "
                                 "every region of the group run")
        self.__cbEx = wx.CheckBox(bar, label="Excluded")
        self.__cbEx.SetToolTip("Show the frames excluded from the fit (motion, z-shim)")
        self.__cbFit = wx.CheckBox(bar, label="Fits")
        self.__cbFit.SetToolTip("Show the fitted curves")
        self.__cbT = wx.CheckBox(bar, label="t_crit")
        self.__cbT.SetToolTip("Show the t_crit window between the short and long regimes")
        self.__cbLeg = wx.CheckBox(bar, label="Legend")
        self.__cbStack = wx.CheckBox(bar, label="Stack")
        self.__cbStack.SetToolTip("One panel per loaded fit run (or 4D file with the same frame axis), "
                                  "sharing the x-axis")
        for cb in (self.__cbEx, self.__cbFit, self.__cbT, self.__cbLeg):
            cb.SetValue(True)
        self.__btnSave = wx.Button(bar, label="Save ▾")
        self.__btnSave.SetToolTip("Save the figure (PNG, SVG, PDF) or the plotted values (CSV)")
        self.__btnRoi = wx.Button(bar, label="Show region")
        self.__btnRoi.SetToolTip("Add the chosen region to the view as a mask overlay")
        self.__btnRoi.Enable(False)
        self.__gStat = wx.Choice(bar, choices=[], size=(110, -1))
        self.__gStat.SetToolTip("The measure plotted (a summary of the group run: OEF, OEF_med, a regional "
                                "source's measure ...)")
        self.__gTerm = wx.Choice(bar, choices=[], size=(90, -1))
        self.__gTerm.SetToolTip("The model term on the x-axis (its beta, p and q in the readout)")
        self.__gColor = wx.Choice(bar, choices=[], size=(110, -1))
        self.__gColor.SetToolTip("Color the subjects by a column of the group run (group.colorBy sets the "
                                  "default)")
        self.__gMarker = wx.Choice(bar, choices=[], size=(110, -1))
        self.__gMarker.SetToolTip("Marker shape of the subjects by a column of the group run (group.markerBy "
                                  "sets the default)")
        self.__gAdj = wx.CheckBox(bar, label="Adjusted")
        self.__gAdj.SetValue(True)
        self.__gAdj.SetToolTip("Categorical term: values adjusted to the mean of the model's continuous terms "
                               "(age); off: raw values")
        self.__g3d = wx.CheckBox(bar, label="3D")
        self.__g3d.SetToolTip("Voxel / ROI: the fit as surfaces over tau and TE (two echoes or more). Group: the "
                              "model as a surface over the term's column and a second model column. Drag to rotate")
        self.__gOther = wx.Choice(bar, choices=[], size=(90, -1))
        self.__gOther.SetToolTip("3D: the second horizontal axis (another column of the model)")
        self.__gRun = wx.Button(bar, label="Group run...")
        self.__gRun.SetToolTip("The group statistics run the plot (and the regions panel's comparison) uses")

        self.__fig = Figure(figsize=(6, 3), dpi=100)
        self.__canvas = FigureCanvasWxAgg(main, -1, self.__fig)
        self.__zoom = None                         # [(xlim, ylim)] per panel while zoomed; None: autoscale
        self.__toolbar = _PlotToolbar(self.__canvas, self.__onView)
        self.__toolbar.Realize()

        # two rows, each wrapping in a narrow window: what is plotted; how it is drawn, saving, zoom
        flag = wx.ALIGN_CENTER_VERTICAL | wx.ALL
        row1 = wx.WrapSizer(wx.HORIZONTAL)
        for lab, w in (("Plot", self.__mode), ("Region", self.__region), (None, self.__btnRoi),
                       ("Measure", self.__gStat), ("against", self.__gTerm), ("Color by", self.__gColor),
                       ("Marker by", self.__gMarker), (None, self.__gRun)):
            row1.Add(self.__labelled(bar, lab, w), flag=flag, border=2)
        row2 = wx.WrapSizer(wx.HORIZONTAL)
        row2.Add(wx.StaticText(bar, label="Show"), flag=flag, border=2)
        for w in (self.__cbEx, self.__cbFit, self.__cbT, self.__cbLeg, self.__cbStack, self.__gAdj, self.__g3d):
            row2.Add(w, flag=flag, border=2)
        row2.Add(self.__labelled(bar, "second axis", self.__gOther), flag=flag, border=2)
        row2.Add(self.__btnSave, flag=flag | wx.LEFT, border=10)
        zoom = wx.BoxSizer(wx.HORIZONTAL)                  # label and buttons wrap together
        zoom.Add(wx.StaticText(bar, label="Zoom"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 3)
        zoom.Add(self.__toolbar, 0, wx.ALIGN_CENTER_VERTICAL)
        row2.Add(zoom, flag=flag | wx.LEFT, border=10)

        self.__status = wx.StaticText(main, label="")
        self.__btnDl = wx.Button(main, label="Download...")
        self.__btnDl.SetToolTip("Download the fitted data (aseSorted) the plot needs from the cluster (asepull)")
        self.__btnDl.Hide()
        self.__dlFiles = []
        st = wx.BoxSizer(wx.HORIZONTAL)
        st.Add(self.__status, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        st.Add(self.__btnDl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 4)
        self.__readout = wx.StaticText(main, label="")
        mono = wx.Font(wx.FontInfo(9).Family(wx.FONTFAMILY_TELETYPE))
        self.__readout.SetFont(mono)
        mid = wx.BoxSizer(wx.HORIZONTAL)
        mid.Add(self.__canvas, 1, wx.EXPAND)
        mid.Add(self.__readout, 0, wx.ALL, 6)
        ms = wx.BoxSizer(wx.VERTICAL)
        ms.Add(row1, 0, wx.EXPAND)
        ms.Add(row2, 0, wx.EXPAND)
        ms.Add(st, 0, wx.EXPAND)
        ms.Add(mid, 1, wx.EXPAND)
        main.SetSizer(ms)
        self.centrePanel = main

        self.__bar = bar
        self.__mode.Bind(wx.EVT_CHOICE, lambda e: self.__onMode())
        self.__gStat.Bind(wx.EVT_CHOICE, lambda e: self.__onGroupChoice(stat=True))
        self.__gTerm.Bind(wx.EVT_CHOICE, lambda e: self.__onGroupChoice())
        self.__gAdj.Bind(wx.EVT_CHECKBOX, lambda e: self.__redraw())
        self.__gColor.Bind(wx.EVT_CHOICE, lambda e: self.__onColor())
        self.__gMarker.Bind(wx.EVT_CHOICE, lambda e: self.__onMarker())
        self.__g3d.Bind(wx.EVT_CHECKBOX, lambda e: self.__on3d())
        self.__gOther.Bind(wx.EVT_CHOICE, lambda e: self.__onOther())
        self.__gRun.Bind(wx.EVT_BUTTON, self.__onGroupRun)
        self.__region.Bind(wx.EVT_CHOICE, self.__onRegion)
        for cb in (self.__cbEx, self.__cbFit, self.__cbT, self.__cbLeg, self.__cbStack):
            cb.Bind(wx.EVT_CHECKBOX, lambda e: self.__redraw())
        self.__btnSave.Bind(wx.EVT_BUTTON, self.__onSaveMenu)
        self.__btnDl.Bind(wx.EVT_BUTTON, self.__onDownload)
        self.__btnRoi.Bind(wx.EVT_BUTTON, self.__onShowRegion)
        self.__canvas.mpl_connect("pick_event", self.__onPick)

        displayCtx.addListener("location", self.__name, self.__onLocation)
        displayCtx.addListener("selectedOverlay", self.__name, self.__onSelected)
        overlayList.addListener("overlays", self.__name, self.__onOverlays)
        self.__showControls()
        self.__onOverlays()

    def __labelled(self, parent, label, w):
        """w with a label on its left (None: w alone), in one sizer, so both show and hide together."""
        if label is None:
            return w
        s = wx.BoxSizer(wx.HORIZONTAL)
        s.Add(wx.StaticText(parent, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 3)
        s.Add(w, 0, wx.ALIGN_CENTER_VERTICAL)
        self.__pairs[w] = s
        return s

    def __showW(self, w, show):
        """Show or hide a control, with its label."""
        s = self.__pairs.get(w)
        if s is not None:
            s.ShowItems(show)
        else:
            w.Show(show)

    def __onSaveMenu(self, ev):
        menu = wx.Menu()
        fig = menu.Append(wx.ID_ANY, "Figure (PNG, SVG, PDF)...")
        csv = menu.Append(wx.ID_ANY, "Plotted values (CSV)...")
        self.Bind(wx.EVT_MENU, self.__onSaveFigure, fig)
        self.Bind(wx.EVT_MENU, self.__onSaveCsv, csv)
        b = self.__btnSave
        b.PopupMenu(menu, (0, b.GetSize().height))
        menu.Destroy()

    def __setDownload(self, files):
        """Offer the Download button for these placeholders (aseSorted the plot needs), or hide it."""
        files = [f for f in dict.fromkeys(files) if f and placeholders.is_placeholder(f)]
        self.__dlFiles = files
        if files:
            total = sum(placeholders.placeholder_info(f)[0] for f in files)
            n = sum(1 for f in files if "aseSorted" in os.path.basename(f))
            what = ("aseSorted" if n == 1 else "%d aseSorted files" % n) if n else "plot files"
            if n and len(files) > n:
                what += " and %d plot file(s)" % (len(files) - n)
            self.__btnDl.SetLabel("Download %s (%s)..." % (what, placeholders.human(total)))
        if self.__btnDl.IsShown() != bool(files):
            self.__btnDl.Show(bool(files))

    def __onDownload(self, ev):
        from .panels import offer_download
        runs = sorted(set(os.path.basename(session.fit_run_of(f) or os.path.dirname(f)) for f in self.__dlFiles))
        offer_download(self, self.__dlFiles,
                       "The plot of fit run %s needs these files: the data as fitted (aseSorted: every frame of "
                       "every voxel, read once into memory), the fit coefficients and maps for the curves and "
                       "readout, and the region membership for ROI mode." % ", ".join(runs),
                       lambda: wx.CallAfter(self.__redraw))

    def destroy(self):
        self.displayCtx.removeListener("location", self.__name)
        self.displayCtx.removeListener("selectedOverlay", self.__name)
        self.overlayList.removeListener("overlays", self.__name)
        self.__unlistenVolumes()
        viewpanel.ViewPanel.destroy(self)

    def getActions(self):
        return []

    # ------------------------------------------------------------ listeners
    def __unlistenVolumes(self):
        for o in self.__volOpts:
            try:
                o.removeListener("volume", self.__name)
            except Exception:                     # noqa: BLE001 (opts may be destroyed)
                pass
        self.__volOpts = []

    def __onOverlays(self, *a):
        self.__unlistenVolumes()
        for ovl in self.overlayList:
            try:
                opts = self.displayCtx.getOpts(ovl)
            except Exception:                     # noqa: BLE001
                continue
            if hasattr(opts, "volume"):
                opts.addListener("volume", self.__name, self.__onVolume, overwrite=True)
                self.__volOpts.append(opts)
        self.__onSelected()

    def __onSelected(self, *a):
        src = self.__sourceFor(self.displayCtx.getSelectedOverlay())
        if src is None and (self.__primary is None or not self.__isLoaded(self.__primary)):
            src = self.__loadedFit()                # e.g. the anatomy selected: the fit run loaded with it
        if src is not None:
            self.__primary = src
            if src.kind == "fit":
                subj = _subject_of(src.run.manifest_file)
                if subj:
                    self.__subject = subj          # highlighted in group mode
        self.__redraw()

    def __onLocation(self, *a):
        self.__redraw()

    def __onVolume(self, *a):
        self.__redraw()

    def __onRegion(self, ev):
        if self.__mode.GetSelection() == MODE_GROUP:
            g = self.__groupRun()
            i = self.__region.GetSelection()
            if g is not None and 0 <= i < len(g.names):
                self.__gRegion = g.names[i]
                self.__notifyPanel()
            self.__redraw()
            return
        i = self.__region.GetSelection()
        data = self.__regionData[i] if 0 <= i < len(self.__regionData) else None
        self.__regionIdx = data[0] if data else None
        self.__redraw(keepRegions=True)

    # ------------------------------------------------------------ sources
    def __run(self, manifest):
        if manifest not in self.__runs:
            self.__runs[manifest] = fitrun.FitRun(manifest)
        return self.__runs[manifest]

    def __sourceFor(self, ovl):
        reg = quality.overlay_run(ovl) if ovl is not None else None
        if reg:                                    # a quality bit mask made in memory: its fit run
            r = self.__run(reg[0])
            return Source("fit", reg[0], r.name, "ms", run=r)
        path = getattr(ovl, "dataSource", None) if ovl is not None else None
        if not path:
            return None
        run_dir = session.fit_run_of(path)
        if run_dir:
            man = session.fit_manifest(run_dir)
            if man:
                r = self.__run(man)
                return Source("fit", man, r.name, "ms", run=r)
        sc = sidecar.load(path)
        fr = sidecar.frames(sc)
        if fr is not None and fr.axis_field and getattr(ovl, "ndim", 3) > 3:
            return Source("series", path, ovl.name, fr.axis_unit, overlay=ovl, frames=fr)
        return None

    def __loadedFit(self):
        """The fit run of a loaded overlay (top of the overlay list first), or None."""
        for ovl in reversed(list(self.overlayList)):
            try:
                s = self.__sourceFor(ovl)
            except Exception:                      # noqa: BLE001
                continue
            if s is not None and s.kind == "fit":
                return s
        return None

    def __isLoaded(self, src):
        """Whether a file of the source is still loaded (its run's, or the overlay itself)."""
        if src.kind == "series":
            return src.overlay in self.overlayList
        d = os.path.realpath(src.run.dir) + os.sep
        return any(os.path.realpath(getattr(o, "dataSource", "") or "").startswith(d) for o in self.overlayList)

    def __currentSources(self):
        if self.__primary is None:
            return []
        if not self.__cbStack.GetValue():
            return [self.__primary]
        out, keys = [], set()
        for ovl in reversed(list(self.overlayList)):           # top of the overlay list first
            s = self.__sourceFor(ovl)
            if s is None or s.key in keys or s.unit != self.__primary.unit:
                continue
            if s.kind == "fit" and not s.run.has_sorted():
                continue
            keys.add(s.key)
            out.append(s)
        if self.__primary.key not in keys:
            out.insert(0, self.__primary)
        return out

    def __overlayFor(self, path):
        want = os.path.realpath(path)              # FSLeyes resolves links (macOS: /var -> /private/var)
        for ovl in self.overlayList:
            src = getattr(ovl, "dataSource", "") or ""
            if src and os.path.realpath(src) == want:
                return ovl
        return None

    def __voxel(self, src):
        """Voxel of the cursor on the source's grid, and the overlay holding its frames (or None)."""
        if src.kind == "series":
            opts = self.displayCtx.getOpts(src.overlay)
            return opts.getVoxel(), src.overlay
        ovl = self.__overlayFor(src.run.sorted_file) if src.run.sorted_file else None
        if ovl is not None:
            return self.displayCtx.getOpts(ovl).getVoxel(), ovl
        return src.run.world_to_voxel(self.displayCtx.worldLocation), None

    def __frame(self, ovl):
        if ovl is None:
            return None
        opts = self.displayCtx.getOpts(ovl)
        return getattr(opts, "volume", None)

    # ------------------------------------------------------------ drawing
    def __startLoad(self, run):
        if run.manifest_file in self.__loading:
            return
        self.__loading.add(run.manifest_file)

        def work():
            err = None
            try:
                run.load()
            except Exception as e:                 # noqa: BLE001: shown in the status line
                err = e
            wx.CallAfter(self.__loaded, run, err)
        threading.Thread(target=work, daemon=True).start()

    def __loaded(self, run, err):
        self.__loading.discard(run.manifest_file)
        if self.destroyed:
            return
        if err is not None:
            self.__status.SetLabel(str(err))
        self.__redraw()

    def __redraw(self, keepRegions=False):
        if self.destroyed:
            return
        if self.__mode.GetSelection() == MODE_GROUP:
            self.__drawGroup()
            return
        sources = self.__currentSources()
        self.__keepAngle()
        self.__fig.clear()
        self.__panels, self.__axes, self.__sources = [], [], []
        msgs, readouts, need = [], [], []
        roiMode = self.__mode.GetSelection() == 1
        if not sources:
            msgs.append("Load or select a file of a fit run, or a 4D file whose sidecar names its frame axis.")
        drawable = []
        for s in sources:
            if s.kind == "fit":
                if not s.run.has_sorted():
                    msgs.append("%s has no aseSorted (fitted before 2026-12-08, or without the fitOutputs group 'sorted'): no 1D plot."
                                % s.run.name)
                    continue
                if not s.run.loaded:
                    name = os.path.basename(s.run.sorted_file)
                    size = s.run.sorted_placeholder()
                    err = s.run.load_error()
                    if size is not None:               # reading the 0-byte placeholder would fail
                        msgs.append("%s: the fitted data (aseSorted, %s) is not downloaded yet." % (
                            s.run.name, placeholders.human(size)))
                        need += [s.run.sorted_file] + s.run.needed_files("plot", "regions")
                    elif err:                          # failed before and unchanged since: no retry loop
                        msgs.append("cannot read %s (%s)" % (name, err))
                    else:
                        msgs.append("Loading %s ..." % name)
                        self.__startLoad(s.run)
                    continue
            if s.kind == "fit":
                more = s.run.needed_files("plot", "regions")
                if more:                               # drawn without fit curves / readout until downloaded
                    msgs.append("%s: %d file(s) the plot reads are not downloaded yet (fit curves, readout)."
                                % (s.run.name, len(more)))
                    need += more
            drawable.append(s)
        use3d = False
        if self.__g3d.GetValue() and drawable:
            s0 = next((d for d in drawable if self.__primary is not None and d.key == self.__primary.key),
                      drawable[0])                 # the selected file's run
            if s0.kind == "fit" and plotting.can_draw_3d(s0.run):
                use3d = True
                if len(drawable) > 1:
                    msgs.append("3D shows one run: %s (Stack is for 2D)." % s0.label)
                drawable = [s0]
            else:
                msgs.append("3D needs a fit run with two echoes or more: 2D shown.")
        n = max(len(drawable), 1)
        ax0 = None
        for i, s in enumerate(drawable):
            if use3d:
                ax = self.__new3d()
            else:
                ax = self.__fig.add_subplot(n, 1, i + 1, sharex=ax0)
                ax0 = ax0 or ax
            try:
                p, ro = self.__drawSource(ax, s, roiMode, i == 0, keepRegions, msgs, threeD=use3d)
            except Exception as e:                 # noqa: BLE001: one bad file must not break the view
                log.exception("plot failed")
                (ax.text2D if use3d else ax.text)(0.5, 0.5, "cannot plot: %s" % e, transform=ax.transAxes,
                                                  ha="center")
                p, ro = None, ""
            if p is not None:
                self.__panels.append(p)
                if not use3d:                      # 3D: rotation, not the zoom kept across redraws
                    self.__axes.append(ax)
                self.__sources.append(s)
            if ro:
                readouts.append(("%s\n" % s.label if len(drawable) > 1 else "") + ro)
        self.__status.SetLabel("  ".join(msgs))
        self.__setDownload(need)
        self.__readout.SetLabel("\n\n".join(readouts))
        if self.__zoom is not None and len(self.__zoom) == len(self.__axes):
            for ax, (xl, yl) in zip(self.__axes, self.__zoom):
                ax.set_xlim(xl)
                ax.set_ylim(yl)
        self.__toolbar.update()                    # new axes: the toolbar's view history starts again
        if not use3d:
            try:
                self.__fig.tight_layout()           # fits the legend outside the axes (matplotlib >= 3.x)
            except Exception:                      # noqa: BLE001 (tight_layout can fail on tiny panels)
                pass
        self.__canvas.draw_idle()
        self.centrePanel.Layout()

    def __keepAngle(self):
        """Before a redraw: remember the 3D axes' rotation, to apply it to the next 3D axes."""
        if self.__ax3d is not None:
            a = self.__ax3d
            self.__angle = (a.elev, a.azim, getattr(a, "roll", 0))
            self.__ax3d = None

    def __new3d(self):
        """A 3D axes, placed by hand (tight_layout does not handle 3D), at the kept rotation if any."""
        ax = self.__fig.add_axes([0.0, 0.0, 0.7 if self.__cbLeg.GetValue() else 1.0, 0.94], projection="3d")
        if self.__angle is not None:
            e, az, r = self.__angle
            try:
                ax.view_init(elev=e, azim=az, roll=r)
            except TypeError:                      # matplotlib < 3.6: no roll
                ax.view_init(elev=e, azim=az)
        self.__ax3d = ax
        return ax

    def __drawSource(self, ax, s, roiMode, first, keepRegions, msgs, threeD=False):
        opts = plotting.PlotOptions(self.__cbEx.GetValue(), self.__cbFit.GetValue(), self.__cbT.GetValue(),
                                    self.__cbLeg.GetValue())
        vox, ovl = self.__voxel(s)
        cur = self.__frame(ovl)
        if s.kind == "series":
            if vox is None:
                ax.text(0.5, 0.5, "cursor outside %s" % s.label, transform=ax.transAxes, ha="center")
                return None, ""
            y = np.asarray(s.overlay[tuple(vox) + (slice(None),)], float).ravel()
            x = s.frames.column(s.frames.axis_field)
            ex = s.frames.column("excluded")
            if ex is None and s.frames.column("used") is not None:
                ex = [not u for u in s.frames.column("used")]
            p = plotting.draw_series_panel(ax, x, y, ex, cur, title="%s  voxel %s" % (s.label, tuple(vox)),
                                           xlabel="%s [%s]" % (s.frames.axis_field, s.unit), opts=opts)
            return p, ""
        run = s.run
        if vox is None:
            ax.text(0.5, 0.5, "cursor outside the grid of %s" % run.name, transform=ax.transAxes, ha="center")
            return None, ""
        if roiMode and first:
            self.__updateRegions(run, vox, keepRegions)
        if roiMode:
            if not run.has_rois():
                msgs.append("%s has no ROI membership (fitted before 2026-12-08 or without stats)." % run.name)
                return None, ""
            if self.__regionIdx is None:
                ax.text(0.5, 0.5, "no region at voxel %s" % (tuple(vox),), transform=ax.transAxes, ha="center")
                return None, ""
            names, _ = run.roi_table()
            r = self.__regionIdx
            sig = run.roi_signal(r)
            BL, BS = run.roi_coeffs(r)
            ro = run.roi_readout(r)
            title = "%s  ROI %s" % (run.name, names[r] if r < len(names) else r + 1)
        else:
            sig = run.signal(vox)
            BL, BS = run.coeffs(vox)
            ro = run.readout(vox)
            title = "%s  voxel %s" % (run.name, tuple(vox))
        if cur is not None and 0 <= cur < len(sig):
            ro["Signal"] = sig[cur]
        empty = "No valid points"
        if not roiMode and run.mask_file and not np.any(np.isfinite(sig)):
            empty = "No data saved at this voxel:\noutside the brain mask (%s)" % os.path.basename(run.mask_file)
        draw = plotting.draw_fit_panel_3d if threeD else plotting.draw_fit_panel
        p = draw(ax, run, sig, BL, BS, ro, current=cur, opts=opts, title=title, roi=roiMode, empty_text=empty)
        sigtxt = ""
        if cur is not None and 0 <= cur < len(sig):
            sigtxt = "Signal %.1f (frame %d)\n" % (sig[cur], cur) if np.isfinite(sig[cur]) else ""
        return p, sigtxt + p.readout

    def showRegion(self, manifest_file, region, voxel):
        """ROI mode on a region of a fit run (the regions panel): applied when the cursor is at voxel, a member
        of the region the panel moves the cursor to (and at the next redraw if it is there already)."""
        if self.__mode.GetSelection() == MODE_VOXEL:     # Group mode stays: it follows the region by name
            self.__mode.SetSelection(MODE_ROI)
            self.__showControls()
        self.__wantRegion = (os.path.abspath(manifest_file), int(region), tuple(int(x) for x in voxel))
        wx.CallAfter(self.__redraw)

    def __updateRegions(self, run, vox, keep):
        if keep:
            return
        regs = run.regions_at(vox) if run.has_rois() else []
        self.__regionData = regs
        prev = self.__regionIdx
        w = self.__wantRegion
        if w and w[0] == run.manifest_file and w[2] == tuple(int(x) for x in vox):
            prev = w[1]
            self.__wantRegion = None
        self.__region.SetItems(["%s (%.0f%%)" % (n, 100 * f) for _, n, f in regs])
        self.__region.Enable(bool(regs))
        self.__btnRoi.Enable(bool(regs))
        idx = [r for r, _, _ in regs]
        if prev in idx:
            self.__region.SetSelection(idx.index(prev))
        elif regs:
            self.__region.SetSelection(0)
            self.__regionIdx = idx[0]
        else:
            self.__regionIdx = None

    __regionData = []

    # ------------------------------------------------------------ interaction
    def __onView(self, keep=True):
        """The toolbar changed the view (keep the limits through later redraws) or went Home (autoscale)."""
        if keep:
            self.__zoom = [(ax.get_xlim(), ax.get_ylim()) for ax in self.__axes]
        else:
            self.__zoom = None
            self.__angle = None                    # 3D: back to the standard view
            self.__ax3d = None
            self.__redraw(keepRegions=True)

    def __onPick(self, ev):
        if self.__toolbar.mode:                    # zoom or pan active: a click belongs to the toolbar
            return
        if self.__mode.GetSelection() == MODE_GROUP:
            gp = self.__gPanel
            i = groupplot.pick(gp, ev.artist, getattr(ev, "ind", [])) if gp is not None else None
            if i is not None:
                pts = gp.points
                self.__subject = str(pts["subject"][i])
                self.__status.SetLabel("%s: %s %s" % (self.__subject, self.__gStat.GetStringSelection(),
                                                       groupplot._fmt(pts["value"][i])) +
                                       "".join(", %s %s" % (c, groupplot._fmt(pts[c][i]))
                                               for c in pts if c not in ("subject", "value", "roi", "stat",
                                                                         groupplot.SUBSET)))
                wx.CallAfter(self.__redraw)
            return
        for p, s in zip(self.__panels, self.__sources):
            fr = plotting.frame_of_pick(p, ev.artist, getattr(ev, "ind", []))
            if fr is None:
                continue
            ovl = s.overlay if s.kind == "series" else (
                self.__overlayFor(s.run.sorted_file) if s.run.sorted_file else None)
            if ovl is None:
                self.__status.SetLabel("frame %d: load %s to follow it in the view" % (
                    fr, os.path.basename(s.run.sorted_file or "")))
                return
            opts = self.displayCtx.getOpts(ovl)
            opts.volume = fr
            return

    def __onSaveFigure(self, ev):
        with wx.FileDialog(self, "Save figure", wildcard="PNG (*.png)|*.png|SVG (*.svg)|*.svg|PDF (*.pdf)|*.pdf",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        self.__fig.savefig(path, dpi=200, bbox_inches="tight")

    def __onSaveCsv(self, ev):
        if self.__mode.GetSelection() == MODE_GROUP:
            if self.__gPanel is None or self.__gPanel.points is None:
                return
            with wx.FileDialog(self, "Save subjects' values", wildcard="CSV (*.csv)|*.csv",
                               style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                path = dlg.GetPath()
            groupplot.export_csv(path, self.__gPanel, self.__gRegion, self.__gStat.GetStringSelection())
            return
        if not self.__panels:
            return
        with wx.FileDialog(self, "Save points and curves", wildcard="CSV (*.csv)|*.csv",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        plotting.export_csv(path, self.__panels)

    def __onShowRegion(self, ev):
        """Add the selected region as a mask overlay (its member voxels; weight 0 members shown at half)."""
        src = self.__primary
        if src is None or src.kind != "fit" or self.__regionIdx is None:
            return
        import fsl.data.image as fslimage
        run = src.run
        vox, frac, w = run.roi_voxels(self.__regionIdx)
        img = np.zeros(run.shape, np.float32)
        img[vox[:, 0], vox[:, 1], vox[:, 2]] = np.where(w > 0, 1.0, 0.5)
        names, _ = run.roi_table()
        name = "ROI %s" % (names[self.__regionIdx] if self.__regionIdx < len(names) else self.__regionIdx + 1)
        ovl = fslimage.Image(img, xform=run.affine, name=name)
        self.overlayList.append(ovl)
        disp = self.displayCtx.getDisplay(ovl)
        disp.overlayType = "volume"
        opts = self.displayCtx.getOpts(ovl)
        opts.cmap = "red"
        opts.displayRange = (0, 1)
        opts.clippingRange = (0.25, 1.1)
        disp.alpha = 60

    # ------------------------------------------------------------ group mode
    def __onMode(self):
        self.__angle = None                        # another kind of plot: the standard 3D view
        self.__ax3d = None
        self.__showControls()
        self.__redraw()

    def __showControls(self):
        group = self.__mode.GetSelection() == MODE_GROUP
        for w in (self.__btnRoi, self.__cbEx, self.__cbFit, self.__cbT, self.__cbStack):
            self.__showW(w, not group)
        self.__showW(self.__region, self.__mode.GetSelection() != MODE_VOXEL)
        for w in (self.__gStat, self.__gTerm, self.__gColor, self.__gMarker, self.__gRun):
            self.__showW(w, group)
        self.__g3d.Show(True)
        self.__showW(self.__gOther, group and self.__g3d.GetValue())
        self.__gAdj.Show(group and self.__adjApplies())
        if not group:
            self.__region.SetItems([])
            self.__region.Enable(False)
        self.__bar.Layout()
        self.centrePanel.Layout()

    def __groupRun(self):
        """The group statistics run of group mode: the session's group run (regions.compare_group: the last
        one opened, or chosen with a Group run... button), else that of a loaded overlay."""
        g = regions.compare_group()
        if not g:
            for o in [self.displayCtx.getSelectedOverlay()] + list(self.overlayList):
                p = getattr(o, "dataSource", None) if o is not None else None
                g = regions.find_group_dir(p) if p else None
                if g:
                    break
        if not g:
            return None
        if g not in self.__groups:
            try:
                self.__groups[g] = regions.GroupRun(g)
            except Exception as e:                   # noqa: BLE001
                log.warning("group run %s: %s", g, e)
                return None
        return self.__groups[g]

    def groupRun(self):
        return self.__groupRun()

    def setGroupSelection(self, region=None, stat=None, term=None, switch=False):
        """From the regions panel: region (raw name), summary and term; switch: change to group mode."""
        if region is not None:
            self.__gRegion = region
        if stat is not None:
            self.__wantStat = stat
        if term is not None:
            self.__wantTerm = term
        if switch and self.__mode.GetSelection() != MODE_GROUP:
            self.__mode.SetSelection(MODE_GROUP)
            self.__showControls()
        if self.__mode.GetSelection() == MODE_GROUP:
            wx.CallAfter(self.__redraw)

    __wantStat = None
    __wantTerm = None
    __syncing = False

    def __adjApplies(self):
        """Adjusted means something: 2D, a categorical term; 3D, a continuous second axis (slid to its mean)."""
        if self.__g3d.GetValue():
            g = self.__groupRun() if self.__mode.GetSelection() == MODE_GROUP else None
            o = self.__gOther.GetStringSelection()
            k = groupplot.term_kind(o, g.covariates()) if (g is not None and o) else None
            return bool(k and k[0] == "continuous")
        return self.__termIsCategorical()

    def __on3d(self):
        self.__angle = None                        # each time 3D is turned on: the standard view
        self.__ax3d = None
        self.__showControls()
        self.__redraw()

    ONE_COLOR = "(one color)"
    ONE_MARKER = "(one marker)"
    __wantColor = None                            # the user's color column; None: the run's group.colorBy
    __wantMarker = None                           # the user's marker column; None: the run's group.markerBy

    def __onColor(self):
        c = self.__gColor.GetStringSelection()
        self.__wantColor = "" if c == self.ONE_COLOR else c
        self.__redraw()

    def __onMarker(self):
        c = self.__gMarker.GetStringSelection()
        self.__wantMarker = "" if c == self.ONE_MARKER else c
        self.__redraw()

    def __groupStyle(self, g):
        """The plot style: the run's settings, the color and marker columns as chosen here (the lists kept
        in step)."""
        st = g.plot_style()
        cols = g.plot_columns()
        for key, want, ctl, none in (("colorBy", self.__wantColor, self.__gColor, self.ONE_COLOR),
                                     ("markerBy", self.__wantMarker, self.__gMarker, self.ONE_MARKER)):
            if want is not None and (want in cols or want == ""):
                st[key] = want
            items = [none] + cols
            if list(ctl.GetItems()) != items:
                ctl.SetItems(items)
            ctl.SetSelection(items.index(st[key]) if st[key] in items else 0)
        return st

    def __onOther(self):
        self.__wantOther = self.__gOther.GetStringSelection() or None
        self.__redraw()

    def __termIsCategorical(self):
        g = self.__groupRun() if self.__mode.GetSelection() == MODE_GROUP else None
        t = self.__gTerm.GetStringSelection().split(" ")[0]
        k = groupplot.term_kind(t, g.covariates()) if (g is not None and t) else None
        return bool(k and k[0] == "categorical")

    def __onGroupRun(self, ev):
        start = regions.compare_group() or ""
        with wx.DirDialog(self, "Group statistics run (group_stats/<run>)", defaultPath=start) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        self.setGroupRun(path)

    def setGroupRun(self, path):
        """Use this group statistics run (also for the regions panel's comparison)."""
        if not regions.find_group_dir(path):
            wx.MessageBox("No group statistics run (group_manifest.json; runs since 2026-12-14) in %s." % path, "ASE plot")
            return False
        from .regionpanel import ASERegionsPanel
        for vp in self.frame.viewPanels:
            p = vp.getPanel(ASERegionsPanel) if hasattr(vp, "getPanel") else None
            if p is not None:
                p.setCompare(path)
        regions.set_compare_group(path)
        self.__redraw()
        return True

    def __onGroupChoice(self, stat=False):
        if stat:
            self.__wantStat = self.__gStat.GetStringSelection()
            self.__wantTerm = self.__gTerm.GetStringSelection().split(" ")[0] or None
        else:
            self.__wantTerm = self.__gTerm.GetStringSelection().split(" ")[0] or None
        self.__notifyPanel()
        self.__redraw()

    def __notifyPanel(self):
        """Keep the regions panel in step (its summary, term and region) when it shows the same group run."""
        if self.__syncing:
            return
        from .regionpanel import ASERegionsPanel
        g = self.__groupRun()
        for vp in self.frame.viewPanels:
            p = vp.getPanel(ASERegionsPanel) if hasattr(vp, "getPanel") else None
            if p is not None and g is not None:
                p.followPlot(g.dir, self.__gRegion, self.__wantStat, self.__wantTerm)

    def __drawGroup(self):
        self.__keepAngle()                         # keep the user's rotation through redraws
        self.__fig.clear()
        self.__panels, self.__axes, self.__sources = [], [], []
        self.__gPanel = None
        g = self.__groupRun()
        ax = self.__fig.add_subplot(1, 1, 1)
        msg = ""
        if g is None:
            ax.text(0.5, 0.5, "No group statistics run: open one (Load preset), or choose one in the Hemo regions\n"
                    "panel (Group run...) to see where a subject sits in the group.", transform=ax.transAxes,
                    ha="center", va="center")
            ax.set_axis_off()
            self.__finishGroup("", "")
            return
        stats = g.summaries()
        if list(self.__gStat.GetItems()) != stats:
            self.__gStat.SetItems(stats)
        st = self.__wantStat if self.__wantStat in stats else (self.__gStat.GetStringSelection() or
                                                                (stats[0] if stats else ""))
        if st in stats:
            self.__gStat.SetSelection(stats.index(st))
        terms = g.terms(st) if st else []
        labels = [t + (" (per decade)" if g.per_decade(t) else "") for t in terms]
        if list(self.__gTerm.GetItems()) != labels:
            self.__gTerm.SetItems(labels)
        tm = self.__wantTerm if self.__wantTerm in terms else (terms[0] if terms else None)
        if tm in terms:
            self.__gTerm.SetSelection(terms.index(tm))
        # region list: every region of the group run
        nice = list(g.nice)
        if list(self.__region.GetItems()) != nice:
            self.__region.SetItems(nice)
        self.__region.Enable(True)
        if self.__gRegion not in g.names:
            ax.text(0.5, 0.5, "Choose a region (here, in the Hemo regions panel, or click in the image).",
                    transform=ax.transAxes, ha="center", va="center")
            ax.set_axis_off()
            self.__finishGroup("Group run %s" % g.name, "")
            return
        i = g.names.index(self.__gRegion)
        self.__region.SetSelection(i)
        try:
            pts = g.points(self.__gRegion, st)
            row = {}
            for lab, key in (("n", st + "_n"), ("adjusted mean", st + "_adjMean")):
                row[lab] = g.col(key)[i]
            for t in terms:
                f = 10.0 if g.per_decade(t) else 1.0
                row["%s: beta%s" % (t, " /decade" if g.per_decade(t) else "")] = g.col("%s_%s_beta" % (st, t))[i] * f
                row["%s: p" % t] = g.col("%s_%s_p" % (st, t))[i]
                row["%s: q" % t] = g.col("%s_%s_q" % (st, t))[i]
            if pts is None:
                msg = "%s has no %s (per-subject values): rerun hemoGroupStats.sh" % (g.name, regions.GROUP_LONG)
            others = groupplot.other_axes(tm, terms, g.covariates()) if tm else []
            if list(self.__gOther.GetItems()) != others:
                self.__gOther.SetItems(others)
            if others:
                self.__gOther.SetSelection(others.index(self.__wantOther) if self.__wantOther in others else 0)
            if self.__g3d.GetValue() and pts is not None and others:
                self.__fig.delaxes(ax)
                ax = self.__new3d()
                self.__gPanel = groupplot.draw3d(ax, pts, g.nice[i], st, tm, self.__gOther.GetStringSelection(),
                                                 terms, g.covariates(), row, highlight=self.__subject,
                                                 legend=self.__cbLeg.GetValue(), adjust=self.__gAdj.GetValue(),
                                                 style=self.__groupStyle(g))
            else:
                if self.__g3d.GetValue() and not others:
                    msg = msg or "3D needs a second column in the model of %s: showing 2D" % st
                self.__gPanel = groupplot.draw(ax, pts, g.nice[i], st, tm, terms, g.covariates(), row,
                                               highlight=self.__subject, legend=self.__cbLeg.GetValue(),
                                               adjust=self.__gAdj.GetValue(), style=self.__groupStyle(g))
        except Exception as e:                     # noqa: BLE001
            log.exception("group plot failed")
            ax.text(0.5, 0.5, "cannot plot: %s" % e, transform=ax.transAxes, ha="center")
        self.__gAdj.Show(self.__adjApplies())
        self.__showW(self.__gOther, self.__g3d.GetValue())
        self.__bar.Layout()
        self.__finishGroup(msg or "Group run %s" % g.name, self.__gPanel.readout if self.__gPanel else "")

    def __finishGroup(self, status, readout):
        self.__status.SetLabel(status)
        self.__setDownload([])
        self.__readout.SetLabel(readout)
        self.__toolbar.update()
        if self.__ax3d is None:
            try:
                self.__fig.tight_layout()
            except Exception:                      # noqa: BLE001
                pass
        self.__canvas.draw_idle()
        self.centrePanel.Layout()


def _subject_of(path):
    """Subject name of a fit run file, as group tables name subjects (session.subject_of)."""
    s = session.session_root(path)
    return session.subject_of(s) if s else None
