"""Hemo regions: a control panel (Settings -> Ortho view) listing every region of the selected file's group
statistics run or fit run, with a filter, sortable columns and the selected region's details.

Group run: summary and term choices; columns n, beta (per decade for age), t, p, q; p < 0.05 colored by
sign, q < 0.05 bold; details: every summary side by side. Fit run: columns nVox, % kept, OEF; details:
ROI fit and voxel median, and the share of the region each quality bit flags (and flags alone).
Choosing a region outlines it (one reused overlay; Keep pins it), puts the cursor on its voxel nearest its
centre and, for a fit run, shows the region in the ASE plot. A click in the image selects the region there.
Show (when both a fit run and a group run are available): which of them the panel lists. Until it is
chosen the panel follows the selected overlay; once chosen it stays. A source whose images are not the
ones displayed (a group run's template while a subject is shown, or the reverse) is listed with its
details, but gets no outline or cursor moves: the two grids are not registered to each other.
"""
import html
import logging
import os

import numpy as np
import wx

import fsleyes.controls.controlpanel as ctrlpanel
import fsleyes.views.canvaspanel as canvaspanel

from . import fitrun, regions, session

log = logging.getLogger(__name__)

POS, NEG = wx.Colour(190, 30, 30), wx.Colour(30, 70, 200)
OUTLINE_COLOR = (0.1, 0.95, 0.3)


def _esc(x):
    return html.escape("%s" % (x,))


class ASERegionsPanel(ctrlpanel.ControlPanel):

    @staticmethod
    def title():
        return "Hemo regions"

    @staticmethod
    def supportedViews():
        return [canvaspanel.CanvasPanel]

    @staticmethod
    def defaultLayout():
        return {"location": wx.RIGHT}

    def __init__(self, parent, overlayList, displayCtx, viewPanel):
        ctrlpanel.ControlPanel.__init__(self, parent, overlayList, displayCtx, viewPanel)
        import wx.html as wxhtml
        self.__label = wx.StaticText(self, label="")
        self.__showLabel = wx.StaticText(self, label="Show")
        self.__show = wx.Choice(self, choices=["Subject", "Group run"], size=(120, -1))
        self.__show.SetToolTip("List the regions of the fit run (this subject's values) or of the group run "
                               "(the group statistics)")
        self.__filter = wx.SearchCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.__filter.SetDescriptiveText("Filter regions (e.g. caud ant cing)")
        self.__filter.ShowCancelButton(True)
        self.__stat = wx.Choice(self, choices=[], size=(110, -1))
        self.__term = wx.Choice(self, choices=[], size=(140, -1))
        self.__list = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.__html = wxhtml.HtmlWindow(self, style=wxhtml.HW_SCROLLBAR_AUTO, size=(-1, 260))
        self.__list.SetMinSize((-1, 160))
        self.__html.SetMinSize((-1, 200))
        self.__keep = wx.Button(self, label="Keep outline")
        self.__copy = wx.Button(self, label="Copy details")
        self.__cmpLabel = wx.StaticText(self, label="")
        self.__cmpBtn = wx.Button(self, label="Group run...")
        self.__cmpBtn.SetToolTip("The group statistics run whose results (for the same region) the details "
                                 "show next to this subject's values")
        self.__count = wx.StaticText(self, label="")
        cs = wx.BoxSizer(wx.HORIZONTAL)
        cs.Add(self.__stat, 0, wx.ALL, 2)
        cs.Add(self.__term, 0, wx.ALL, 2)
        cs.Add(self.__count, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        bs = wx.BoxSizer(wx.HORIZONTAL)
        bs.Add(self.__keep, 0, wx.ALL, 2)
        bs.Add(self.__copy, 0, wx.ALL, 2)
        s = wx.BoxSizer(wx.VERTICAL)
        self.__showSizer = wx.BoxSizer(wx.HORIZONTAL)
        self.__showSizer.Add(self.__showLabel, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        self.__showSizer.Add(self.__show, 0, wx.ALL, 2)
        s.Add(self.__showSizer, 0)
        s.Add(self.__label, 0, wx.ALL, 3)
        s.Add(self.__filter, 0, wx.EXPAND | wx.ALL, 2)
        s.Add(cs, 0, wx.EXPAND)
        self.__cmpSizer = wx.BoxSizer(wx.HORIZONTAL)
        self.__cmpSizer.Add(self.__cmpLabel, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        self.__cmpSizer.Add(self.__cmpBtn, 0, wx.ALL, 2)
        s.Add(self.__cmpSizer, 0, wx.EXPAND)
        s.Add(self.__list, 1, wx.EXPAND)
        s.Add(self.__html, 1, wx.EXPAND)
        s.Add(bs, 0)
        self.SetSizer(s)
        self.SetMinSize((460, 480))

        self.__sources = {}            # folder -> GroupRun / SubjectRegions
        self.__src = None
        self.__want = None             # "subject" / "group" chosen in Show; None: follow the selected overlay
        self.__lastFit = None          # the fit run shown last (kept while a group map is selected)
        self.__rows = []               # rows shown, in list order
        self.__sortKey, self.__sortAsc = None, True
        self.__sel = None              # region index (row of the source's table)
        self.__outline = None          # the reused outline overlay
        self.__moving = False          # the panel is moving the cursor (ignore the location event)
        self.__syncing = False         # the panel is selecting a list row (ignore the selection event)

        self.__filter.Bind(wx.EVT_TEXT, lambda e: self.__populate())
        self.__filter.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, lambda e: self.__filter.SetValue(""))
        self.__stat.Bind(wx.EVT_CHOICE, self.__onStat)
        self.__term.Bind(wx.EVT_CHOICE, lambda e: (self.__populate(), self.__toPlot(None)))
        self.__list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.__onItem)
        self.__list.Bind(wx.EVT_LIST_COL_CLICK, self.__onCol)
        self.__keep.Bind(wx.EVT_BUTTON, self.__onKeep)
        self.__copy.Bind(wx.EVT_BUTTON, self.__onCopy)
        self.__cmpBtn.Bind(wx.EVT_BUTTON, self.__onCompare)
        self.__show.Bind(wx.EVT_CHOICE, self.__onShow)

        self.__name = "ASERegionsPanel_{}".format(id(self))
        displayCtx.addListener("selectedOverlay", self.__name, self.__onSelected)
        displayCtx.addListener("location", self.__name, self.__onLocation)
        overlayList.addListener("overlays", self.__name, self.__onOverlays)
        self.__onSelected()

    def destroy(self):
        self.displayCtx.removeListener("selectedOverlay", self.__name)
        self.displayCtx.removeListener("location", self.__name)
        self.overlayList.removeListener("overlays", self.__name)
        ctrlpanel.ControlPanel.destroy(self)

    # ------------------------------------------------------------ source
    def sourceFor(self, ovl):
        """GroupRun, SubjectRegions (a fit run) or SourceRegions (a subject's regional source) of an
        overlay's file, or None (then the panel keeps its source)."""
        path = getattr(ovl, "dataSource", None) if ovl is not None else None
        if not path:
            return None
        g = regions.find_group_dir(path)
        if g:
            if g not in self.__sources:
                self.__sources[g] = regions.GroupRun(g)
            return self.__sources[g]
        sd = regions.source_dir_of(path)
        if sd:
            if sd not in self.__sources:
                try:
                    self.__sources[sd] = regions.SourceRegions(sd)
                except (IOError, OSError, ValueError) as e:
                    log.warning("regional source %s: %s", sd, e)
                    self.__sources[sd] = None
            return self.__sources[sd]
        rd = session.fit_run_of(path)
        man = session.fit_manifest(rd) if rd else None
        if man:
            if rd not in self.__sources:
                run = fitrun.FitRun(man)
                self.__sources[rd] = regions.SubjectRegions(run) if run.has_rois() else None
            return self.__sources[rd]
        return None

    @property
    def source(self):
        return self.__src

    def candidates(self):
        """(subject source, group run source) the panel can show, each None if there is none. The subject
        source is a fit run or a regional source: that of the selected overlay, else the one shown last, else
        that of a loaded overlay; the session's group run
        (the last opened, or chosen with Group run..., as the ASE plot uses), else that of the selected or a
        loaded overlay."""
        sel = self.sourceFor(self.displayCtx.getSelectedOverlay())
        fit = sel if sel is not None and sel.kind != "group" else None
        if fit is None and self.__lastFit is not None and self.__inView(self.__lastFit, any_overlay=True):
            fit = self.__lastFit
        grp = self.compareGroup()
        if grp is None and sel is not None and sel.kind == "group":
            grp = sel
        if fit is None or grp is None:
            for o in reversed(list(self.overlayList)):
                try:
                    c = self.sourceFor(o)
                except Exception:                    # noqa: BLE001
                    continue
                if c is None:
                    continue
                if fit is None and c.kind != "group":
                    fit = c
                if grp is None and c.kind == "group":
                    grp = c
        return fit, grp

    def __inView(self, src, any_overlay=False):
        """Whether src's images are among the loaded overlays: a group run's own files, or a fit run's
        session (its anatomy and maps share the subject's space). any_overlay: the fit run's own files.
        Paths compared resolved (/var and /private/var; Dropbox's two folder names)."""
        if src is None:
            return False
        real = os.path.realpath
        if src.kind == "source":                     # its volumes and labels: the files in its folder
            d = real(src.dir) + os.sep
            return any(real(getattr(o, "dataSource", "") or "/").startswith(d)
                       or os.path.abspath(getattr(o, "dataSource", "") or "/").startswith(src.dir + os.sep)
                       for o in self.overlayList)
        if src.kind == "group":
            d = real(src.dir)
            for o in self.overlayList:
                p = getattr(o, "dataSource", None)
                g = regions.find_group_dir(p) if p else None
                if g and real(g) == d:
                    return True
            return False
        root = session.session_root(src.run.manifest_file)
        root = real(root) if root else None
        run_dir = real(src.run.dir) + os.sep
        for o in self.overlayList:
            p = getattr(o, "dataSource", None)
            if not p:
                continue
            if any_overlay:
                if real(p).startswith(run_dir):
                    return True
            else:
                r = session.session_root(p)
                if root and r and real(r) == root:
                    return True
        return False

    def __onShow(self, ev):
        self.__want = "group" if self.__show.GetSelection() == 1 else "subject"
        self.__onSelected(force=True)

    def __onSelected(self, *a, force=False):
        if self.destroyed:
            return
        try:
            fit, grp = self.candidates()
            sel = self.sourceFor(self.displayCtx.getSelectedOverlay())
        except Exception as e:                       # noqa: BLE001: a broken table must not break FSLeyes
            log.exception("regions")
            self.__label.SetLabel("Cannot read regions: %s" % e)
            return
        kind = self.__want or (sel.kind if sel is not None else (self.__src.kind if self.__src is not None
                                                                   else None))
        src = {"subject": fit, "source": fit, "group": grp}.get(kind) or fit or grp
        both = fit is not None and grp is not None
        self.__showSizer.ShowItems(both)
        if src is not None:
            self.__show.SetSelection(1 if src.kind == "group" else 0)
        if src is not None and src.kind != "group":
            self.__lastFit = src
        if src is None or (src is self.__src and not force):
            if self.__src is None:
                self.__label.SetLabel("Select a map of a fit run, a regional source or a painted group "
                                      "statistics run.")
            self.Layout()
            return
        if src is self.__src:                        # Show chose the source already shown
            self.Layout()
            return
        self.__src = src
        self.__sel = None
        self.__sortKey, self.__sortAsc = ("p", True) if src.kind == "group" else (None, True)
        if src.kind == "group":
            stats = src.summaries()
            self.__stat.SetItems(stats)
            if stats:
                self.__stat.SetSelection(0)
            self.__fillTerms()
            note = "" if src.manifest else "  (not painted: no outline or cursor moves)"
            if not note and not self.__inView(src):
                note = "  (not displayed: no outline or cursor moves)"
            self.__label.SetLabel("Group run %s%s" % (src.name, note))
        else:
            note = "" if self.__inView(src) else "  (not displayed: no outline or cursor moves)"
            what = "Regional source" if src.kind == "source" else "Fit run"
            self.__label.SetLabel("%s %s%s" % (what, src.name, note))
        self.__stat.Show(src.kind == "group")
        self.__term.Show(src.kind == "group")
        self.__cmpSizer.ShowItems(True)                 # the group run: compared with, or shown
        self.__showCompare()
        self.Layout()
        self.__populate()

    def __fillTerms(self):
        src = self.__src
        stat = self.__stat.GetStringSelection()
        terms = src.terms(stat) if stat else []
        self.__termKeys = terms
        self.__term.SetItems([t + (" (per decade)" if src.per_decade(t) else "") for t in terms])
        if terms:
            self.__term.SetSelection(0)

    __termKeys = []

    def __onOverlays(self, *a):
        if self.__outline is not None and self.__outline not in self.overlayList:
            self.__outline = None                   # removed by the user

    # ------------------------------------------------------------ list
    def columns(self):
        src = self.__src
        if src is None:
            return []
        if src.kind == "group":
            t = self.__termKey()
            return [("nice", "Region", 175), ("n", "n", 32),
                    ("beta", "beta/dec" if src.per_decade(t) else "beta", 68),
                    ("t", "t", 48), ("p", "p", 62), ("q", "q", 62)]
        if src.kind == "source":                     # each measure's regional mean
            return [("nice", "Region", 175), ("nVox", "nVox", 55)] + [(m, m, 62) for m in src.measures]
        return [("nice", "Region", 200), ("nVox", "nVox", 55), ("kept", "kept %", 58), ("OEF", "OEF", 58)]

    def __termKey(self):
        i = self.__term.GetSelection()
        return self.__termKeys[i] if 0 <= i < len(self.__termKeys) else ""

    def rows(self):
        """The rows the list shows now (filtered and sorted)."""
        src = self.__src
        if src is None:
            return []
        if src.kind == "group":
            rows = src.rows(self.__stat.GetStringSelection(), self.__termKey())
        else:
            rows = src.rows()
        q = self.__filter.GetValue()
        rows = [r for r in rows if regions.matches(q, r["name"], r["nice"])]
        k = self.__sortKey
        if k:
            def key(r):
                v = r[k]
                if isinstance(v, str):
                    return (0, v.lower())
                return (0, v) if np.isfinite(v) else (1, 0)
            fin = [r for r in rows if not (not isinstance(r[k], str) and not np.isfinite(r[k]))]
            nan = [r for r in rows if r not in fin]
            fin.sort(key=key, reverse=not self.__sortAsc)
            rows = fin + nan
        return rows

    def __onStat(self, ev):
        """Another summary: its terms (kept the same term when it has it)."""
        keep = self.__termKey()
        self.__fillTerms()
        if keep in self.__termKeys:
            self.__term.SetSelection(self.__termKeys.index(keep))
        self.__populate()
        self.__toPlot(None)

    def __populate(self):
        if self.destroyed:
            return
        lc = self.__list
        lc.DeleteAllItems()
        lc.DeleteAllColumns()
        cols = self.columns()
        for j, (_, lab, w) in enumerate(cols):
            lc.InsertColumn(j, lab + (" ^" if self.__sortKey == cols[j][0] and self.__sortAsc else
                                      " v" if self.__sortKey == cols[j][0] else ""), width=w)
        self.__rows = self.rows()
        src = self.__src
        bold = lc.GetFont().Bold()
        grey = wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
        nsig = 0
        for k, r in enumerate(self.__rows):
            lc.InsertItem(k, r["nice"])
            for j, (key, _, _) in enumerate(cols[1:], 1):
                v = r[key]
                if key == "kept" or (key == "nVox"):
                    txt = "-" if not np.isfinite(v) else ("%.0f" % v)
                elif key in ("n",):
                    txt = "-" if not np.isfinite(v) else "%d" % v
                else:
                    txt = regions.fmt(v, 3)
                lc.SetItem(k, j, txt)
            lc.SetItemData(k, r["i"])
            if src.kind == "group":
                if np.isfinite(r["p"]) and r["p"] < 0.05:
                    nsig += 1
                    lc.SetItemTextColour(k, POS if r["beta"] > 0 else NEG)
                    if np.isfinite(r["q"]) and r["q"] < 0.05:
                        lc.SetItemFont(k, bold)
                if src.manifest and src.has_regions() and not src.painted(r["i"]):
                    lc.SetItemTextColour(k, grey)
        if src is not None and src.kind == "group":
            self.__count.SetLabel("%d regions, %d at p < 0.05" % (len(self.__rows), nsig))
        else:
            self.__count.SetLabel("%d regions" % len(self.__rows))
        self.__selectRow(self.__sel)
        self.__details()

    def __onCol(self, ev):
        cols = self.columns()
        j = ev.GetColumn()
        if not 0 <= j < len(cols):
            return
        key = cols[j][0]
        self.__sortAsc = not self.__sortAsc if self.__sortKey == key else key in ("nice", "p", "q")
        self.__sortKey = key
        self.__populate()

    def __selectRow(self, i):
        """Select (and show) the list row of region i without acting on it."""
        if i is None:
            return
        for k, r in enumerate(self.__rows):
            if r["i"] == i:
                self.__syncing = True
                try:
                    self.__list.SetItemState(k, wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED,
                                             wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED)
                    self.__list.EnsureVisible(k)
                finally:
                    self.__syncing = False
                return

    def __onItem(self, ev):
        if self.__syncing:
            return
        i = self.__list.GetItemData(ev.GetIndex())
        self.select(i, move=True)

    # ------------------------------------------------------------ selecting a region
    def select(self, i, move=True):
        """Show region i: details, outline, and (move) the cursor on it and the ASE plot on it."""
        src = self.__src
        if src is None or i is None:
            return
        self.__sel = i
        self.__details()
        self.__toPlot(i)
        try:
            painted = src.kind != "group" or (src.manifest and src.has_regions() and src.painted(i))
            if not painted:
                return
            if not self.__inView(src):              # its grid is not the one displayed: no outline, no cursor
                if move and src.kind == "subject":
                    ijk, w = src.region_voxels(i)
                    if len(ijk):
                        self.__plotRegion(src, i, regions.nearest_to_centre(ijk, w))
                return
            ijk, w = src.region_voxels(i)
            if len(ijk) == 0:
                return
            self.__showOutline(src, ijk, src.nice[i])
            if move:
                c = regions.nearest_to_centre(ijk, w)
                if src.kind == "subject":
                    self.__plotRegion(src, i, c)
                xyz = (src.affine @ np.r_[np.asarray(c, float), 1.0])[:3]
                self.__moving = True
                try:
                    self.displayCtx.worldLocation = tuple(float(x) for x in xyz)
                finally:
                    self.__moving = False
        except Exception as e:                       # noqa: BLE001
            log.exception("region")
            self.__label.SetLabel("Cannot show region: %s" % e)

    def __onLocation(self, *a):
        if self.__moving or self.destroyed or self.__src is None:
            return
        src = self.__src
        try:
            if src.kind == "group" and not (src.manifest and src.has_regions()):
                return
            if not self.__inView(src):              # the cursor is on another grid
                return
            aff = src.affine
            if aff is None and src.kind == "group":
                src.region_voxels(0)                  # loads the region image (and its affine)
                aff = src.affine
            if aff is None and src.kind == "source":
                src._load()                           # its label volumes (downloaded if needed)
                aff = src.affine
            if aff is None:
                return
            ijk = np.round(np.linalg.solve(aff, np.r_[np.asarray(self.displayCtx.worldLocation, float), 1.0])[:3])
            shape = np.array(src.shape)
            if np.any(ijk < 0) or np.any(ijk >= shape):
                return
            i = src.region_at(tuple(int(x) for x in ijk))
        except Exception:                            # noqa: BLE001
            log.exception("region at cursor")
            return
        if i is None or i == self.__sel:
            return
        self.select(i, move=False)
        self.__selectRow(i)

    def __plots(self):
        from .view import ASEPlotView
        return [vp for vp in self.viewPanel.frame.viewPanels if isinstance(vp, ASEPlotView)]

    def __toPlot(self, i):
        """The ASE plot's group mode follows this panel: region (by name), and in a group run its summary and
        term (choosing a group region switches the plot to group mode)."""
        src = self.__src
        if src is None:
            return
        region = src.names[i] if i is not None else None
        stat = self.__stat.GetStringSelection() if src.kind == "group" else None
        term = self.__termKey() if src.kind == "group" else None
        for v in self.__plots():
            v.setGroupSelection(region, stat or None, term or None, switch=src.kind == "group" and i is not None)

    def followPlot(self, group_dir, region, stat, term):
        """The ASE plot's group mode changed region, summary or term: show the same here."""
        src = self.__src
        if src is None or self.__following:
            return
        self.__following = True
        try:
            if src.kind == "group" and os.path.abspath(src.dir) == os.path.abspath(group_dir):
                stats = list(self.__stat.GetItems())
                if stat in stats and stat != self.__stat.GetStringSelection():
                    self.__stat.SetSelection(stats.index(stat))
                    self.__fillTerms()
                if term in self.__termKeys and term != self.__termKey():
                    self.__term.SetSelection(self.__termKeys.index(term))
                self.__populate()
            if region in src.names:
                i = src.names.index(region)
                if i != self.__sel:
                    self.select(i, move=True)
                    self.__selectRow(i)
        finally:
            self.__following = False

    __following = False

    def __plotRegion(self, src, i, ijk):
        from .view import ASEPlotView
        for vp in self.viewPanel.frame.viewPanels:
            if isinstance(vp, ASEPlotView):
                vp.showRegion(src.run.manifest_file, i, ijk)

    def __showOutline(self, src, ijk, label):
        import fsl.data.image as fslimage
        data = np.zeros(tuple(src.shape), np.uint8)
        data[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = 1
        ov = self.__outline
        name = "Region: " + label
        if ov is not None and ov in self.overlayList and tuple(ov.shape[:3]) == tuple(src.shape) \
                and np.allclose(ov.voxToWorldMat, src.affine):
            ov[:] = data
            self.displayCtx.getDisplay(ov).name = name
            return
        sel = self.displayCtx.getSelectedOverlay()
        ov = fslimage.Image(data, xform=src.affine, name=name)
        self.overlayList.append(ov)
        disp = self.displayCtx.getDisplay(ov)
        disp.overlayType = "mask"
        opts = self.displayCtx.getOpts(ov)
        opts.colour = OUTLINE_COLOR
        opts.outline = True
        opts.outlineWidth = 2
        opts.threshold = (0.5, 1.5)
        self.__outline = ov
        if sel is not None and sel in self.overlayList:   # keep the user's selection (not the outline)
            self.displayCtx.selectOverlay(sel)

    def __onKeep(self, ev):
        """Pin the outline as its own overlay; the next region gets a new one."""
        if self.__outline is not None:
            d = self.displayCtx.getDisplay(self.__outline)
            d.name = d.name.replace("Region: ", "Region (kept): ")
            self.__outline = None

    # ------------------------------------------------------------ details
    # ------------------------------------------------------------ group results for a subject
    def compareGroup(self):
        """GroupRun whose results a subject's details show, or None."""
        g = regions.compare_group()
        if not g:
            return None
        if g not in self.__sources:
            try:
                self.__sources[g] = regions.GroupRun(g)
            except Exception as e:                   # noqa: BLE001
                log.warning("group run %s: %s", g, e)
                return None
        return self.__sources[g]

    def __showCompare(self):
        g = self.compareGroup()
        self.__cmpLabel.SetLabel("Group run: %s" % g.name if g else "Group run: none chosen")

    def setCompare(self, path):
        """Use this group run for the comparison (and the ASE plot's group mode): one per FSLeyes session."""
        regions.set_compare_group(path)
        self.__showCompare()
        self.Layout()
        if self.__src is not None and self.__src.kind == "group":
            self.__onSelected(force=True)            # showing the group run: show the newly chosen one
        else:
            self.__onSelected()                       # a group run may now be available: offer Show
        self.__details()
        for v in self.__plots():
            v.setGroupSelection()                   # redraws its group mode on the new run

    def __onCompare(self, ev):
        start = regions.compare_group() or ""
        with wx.DirDialog(self, "Group statistics run (group_stats/<run>)", defaultPath=start) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        if not regions.find_group_dir(path):
            wx.MessageBox("No group statistics run (group_manifest.json; runs since 2026-12-14) in %s." % path, "Hemo regions")
            return
        self.setCompare(path)

    def details_lines(self):
        """[(label, [cells])] and a title for the selected region (also what Copy copies)."""
        src, i = self.__src, self.__sel
        if src is None or i is None:
            return None, []
        title = "%s  (%s)" % (src.nice[i], src.names[i])
        if src.kind == "group":
            stats, lines = src.details(i)
            head = [("", [s.replace("_med", " median") for s in stats])]
            return title, head + [(lab, [regions.fmt(v) for v in vals]) for lab, vals in lines]
        if src.kind == "source":
            out = [("", ["mean", "median"])]
            for k, a, b in src.values(i):
                out.append((k, [regions.fmt(a), regions.fmt(b)]))
            out.append(("nVox", [regions.fmt(src.col("nVox")[i])]))
        else:
            out = [("", ["ROI fit", "voxel median"])]
            for k, a, b in src.values(i):
                out.append((k, [regions.fmt(a), regions.fmt(b)]))
            nv, kept = src.col("nVox")[i], src.col("nVox_kept")[i]
            out.append(("nVox / kept", [regions.fmt(nv), regions.fmt(kept)]))
            out.append(("", ["flags (%)", "only this bit (%)"]))
            for bit, lab, f, o in src.bit_shares(i):
                pc = lambda x: "-" if not np.isfinite(x) else "%.1f" % (100 * x)
                out.append((lab, [pc(f), pc(o)]))
        g = self.compareGroup()
        if g is not None:
            gi = g.index_of(src.names[i])
            if gi is None:
                out.append(("group %s" % g.name, ["region not in the group table"]))
            else:
                stats, lines = g.brief(gi)
                out.append(("group %s" % g.name, [st.replace("_med", " median") for st in stats]))
                out += [(lab, [regions.fmt(v) for v in vals]) for lab, vals in lines]
        return title, out

    def __details(self):
        title, lines = self.details_lines()
        if title is None:
            self.__html.SetPage("<p>Choose a region in the list, or click in the image.</p>")
            return
        src, i = self.__src, self.__sel
        note = ""
        if src.kind == "group" and src.manifest and src.has_regions() and not src.painted(i):
            note = "<p><font color='#cf222e'>Not painted on the template</font> (dropped: %s).</p>" % _esc(
                "overlaps another region, or the templates disagree")
        rows = []
        for lab, cells in lines:
            if not lab:
                rows.append("<tr><td></td>%s</tr>" % "".join("<td><b>%s</b></td>" % _esc(c) for c in cells))
                continue
            if lab.startswith("group "):                       # a subject's region: the group run's results
                rows.append("<tr><td colspan='7'><br><b>%s</b></td></tr>" % _esc("Group run " + lab[6:]))
                rows.append("<tr><td></td>%s</tr>" % "".join("<td><b>%s</b></td>" % _esc(c) for c in cells))
                continue
            tds = []
            for c in cells:
                txt = _esc(c)
                if lab.endswith(": p") or lab.endswith(": q"):
                    try:
                        if float(c) < 0.05:
                            txt = "<b>%s</b>" % txt
                    except ValueError:
                        pass
                tds.append("<td align='right'>%s</td>" % txt)
            rows.append("<tr><td>%s</td>%s</tr>" % (_esc(lab), "".join(tds)))
        page = "<p><b>%s</b></p>%s<table cellspacing='0' cellpadding='2'>%s</table>" % (
            _esc(title), note, "".join(rows))
        if src.kind == "subject":
            page += ("<p><font size='-1'>Shares weighted by how much of each voxel lies in the region, as the ROI "
                     "table. Flags: the bit is set (with any others); only: no other bit is.</font></p>")
        self.__html.SetPage(page)

    def __onCopy(self, ev):
        title, lines = self.details_lines()
        if title is None:
            return
        txt = title + "\n" + "\n".join("\t".join([lab] + list(cells)) for lab, cells in lines)
        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(txt))
            finally:
                wx.TheClipboard.Close()
