"""FSLeyes runscript of tests/test_gui.py, group part (env ASE_G = group run, ASE_RUN = a fit run folder or "",
ASE_SUBJ_FILTER = the fit run's filter text (default "lh put"), ASE_OUT = result JSON; screenshots beside it): the Group statistics preset, the regions panel (filter, select,
cursor, outline, click), then a fit run's regions driving the ASE plot. Ends with os._exit (see gui_runscript)."""
import json, os, traceback, wx
import numpy as np
from fsleyes_hemo import loader
from fsleyes_hemo.regionpanel import ASERegionsPanel
from fsleyes_hemo.view import ASEPlotView
G = os.environ["ASE_G"]; RUN = os.environ.get("ASE_RUN") or ""; OUT = os.environ["ASE_OUT"]
res = {}
loader.open_group(frame, overlayList, displayCtx, G, "Group statistics")


def panel():
    ortho = [p for p in frame.viewPanels if not isinstance(p, ASEPlotView)][0]
    return ortho, ortho.getPanel(ASERegionsPanel)


def outlines():
    return [displayCtx.getDisplay(o).name for o in overlayList if displayCtx.getDisplay(o).name.startswith("Region")]


def step1():
    try:
        res["overlays"] = [o.name for o in overlayList]
        res["visible"] = [o.name for o in overlayList if displayCtx.getDisplay(o).enabled]
        t = [o for o in overlayList if o.name == "painted_OEF_age_t"]
        if t:
            ci = displayCtx.getOpts(t[0]).clipImage
            res["clip"] = ci.name if ci is not None else None
            res["clip_nan"] = int(np.isnan(ci[:]).sum()) if ci is not None else None
            res["clipRange"] = list(displayCtx.getOpts(t[0]).clippingRange)
        reg = [o for o in overlayList if o.name == "painted_regions"]
        if reg:
            res["regions_type"] = displayCtx.getDisplay(reg[0]).overlayType
            res["regions_lut"] = displayCtx.getOpts(reg[0]).lut.name
        ortho, p = panel()
        res["panel"] = p is not None
        loader.open_panels(frame, ["ASE plot"]); wx.Yield()        # the plot follows the panel (group mode)
        displayCtx.selectOverlay(t[0] if t else overlayList[-1]); wx.Yield()
        res["label"] = p._ASERegionsPanel__label.GetLabel()
        lc = p._ASERegionsPanel__list
        res["n_all"] = lc.GetItemCount()
        res["first"] = lc.GetItemText(0)
        p._ASERegionsPanel__filter.SetValue("caud ant cing"); wx.Yield()
        res["n_filtered"] = lc.GetItemCount()
        i = lc.GetItemData(0)
        p.select(i, move=True); wx.Yield()
        res["sel"] = p.source.names[i]
        res["outline"] = outlines()
        res["selected_after"] = displayCtx.getSelectedOverlay().name
        ijk = np.round(np.linalg.solve(p.source.affine, np.r_[np.asarray(displayCtx.worldLocation, float), 1])[:3])
        k = p.source.region_at(tuple(int(x) for x in ijk))
        res["cursor_region"] = p.source.names[k] if k is not None else None
        res["details"] = p._ASERegionsPanel__html.ToText()[:900]
        frame.SetSize((1500, 950)); wx.Yield()
        wx.CallLater(800, step2)
    except Exception:
        res["err1"] = traceback.format_exc(); finish()


def plotview():
    return [x for x in frame.viewPanels if isinstance(x, ASEPlotView)][0]


def step2():
    try:
        ortho, p = panel()
        v = plotview()
        res["gplot_mode"] = v._ASEPlotView__mode.GetSelection()
        res["gplot_region"] = v._ASEPlotView__region.GetStringSelection()
        res["gplot_stat"] = v._ASEPlotView__gStat.GetStringSelection()
        res["gplot_term"] = v._ASEPlotView__gTerm.GetStringSelection()
        res["gplot_readout"] = v._ASEPlotView__readout.GetLabel()
        res["gplot_points"] = len(v._ASEPlotView__gPanel.points["value"]) if v._ASEPlotView__gPanel else None
        res["gplot_run_btn"] = v._ASEPlotView__gRun.IsShown()
        res["gplot_adj_age"] = v._ASEPlotView__gAdj.IsShown()
        labels = lambda: sorted(set(a.get_label() for a, _ in v._ASEPlotView__gPanel.artists))
        mk = v._ASEPlotView__gMarker
        res["gplot_marker_default"] = (mk.IsShown(), mk.GetStringSelection(), labels())
        mk.SetSelection(mk.GetItems().index("(one marker)")); v._ASEPlotView__onMarker(); wx.Yield()
        res["gplot_marker_none"] = labels()
        mk.SetSelection(mk.GetItems().index("sex")); v._ASEPlotView__onMarker(); wx.Yield()
        v._ASEPlotView__gTerm.SetSelection(1); v._ASEPlotView__onGroupChoice(); wx.Yield()   # sex_2
        res["gplot_adj_sex"] = v._ASEPlotView__gAdj.IsShown()
        res["gplot_sex_lines"] = sorted(v._ASEPlotView__gPanel.lines)
        # 3D: sex_2 against age, the surface; a rotation is kept through a redraw; Home: the standard view
        res["g3d_other_hidden"] = not v._ASEPlotView__gOther.IsShown()
        v._ASEPlotView__g3d.SetValue(True); v._ASEPlotView__on3d(); wx.Yield()
        ax3 = v._ASEPlotView__ax3d
        res["g3d_axes"] = getattr(ax3, "name", None)
        res["g3d_other"] = (v._ASEPlotView__gOther.IsShown(), list(v._ASEPlotView__gOther.GetItems()),
                            v._ASEPlotView__gOther.GetStringSelection())
        res["g3d_adj"] = v._ASEPlotView__gAdj.IsShown()                  # other axis age: slid points
        res["g3d_coords"] = [n for n, _ in v._ASEPlotView__gPanel.coords]
        res["g3d_default"] = [ax3.elev, ax3.azim]
        ax3.view_init(elev=12, azim=40)
        v._ASEPlotView__redraw(); wx.Yield()
        a = v._ASEPlotView__ax3d
        res["g3d_kept"] = [a.elev, a.azim, a is not ax3]
        shot(frame, "group_3d.png")
        # a narrow window: the toolbar wraps onto another line instead of running off the edge
        size0 = frame.GetSize()
        frame.SetSize((700, size0[1])); frame.Layout(); wx.Yield()
        tb, cp = v._ASEPlotView__toolbar, v.centrePanel
        cp.Layout(); wx.Yield()
        r = tb.GetRect()
        res["narrow_toolbar"] = [r.x >= 0, r.x + r.width <= cp.GetClientSize()[0], r.y > 0]
        shot(frame, "group_narrow.png")
        frame.SetSize(size0); frame.Layout(); wx.Yield()
        v._ASEPlotView__toolbar.home(); wx.Yield()
        res["g3d_home"] = [v._ASEPlotView__ax3d.elev, v._ASEPlotView__ax3d.azim]
        v._ASEPlotView__g3d.SetValue(False); v._ASEPlotView__on3d(); wx.Yield()
        res["g3d_off"] = (v._ASEPlotView__ax3d is None, v._ASEPlotView__gOther.IsShown(),
                          v._ASEPlotView__gAdj.IsShown())
        res["gplot_set_run"] = v.setGroupRun(G)
        v._ASEPlotView__gTerm.SetSelection(0); v._ASEPlotView__onGroupChoice(); wx.Yield()
        # the plot's region choice moves the panel's selection too
        names = list(v._ASEPlotView__region.GetItems())
        want = [n for n in names if n != res["gplot_region"]][0]
        v._ASEPlotView__region.SetSelection(names.index(want)); v._ASEPlotView__onRegion(None); wx.Yield()
        res["gplot_to_panel"] = (want, p.source.nice[p._ASERegionsPanel__sel])
        shot(frame, "group.png")
        # a click elsewhere: the region there becomes the selection (the outline moves; still one outline)
        src = p.source
        j = [k for k in range(len(src.names)) if src.painted(k) and k != p._ASERegionsPanel__sel][-1]
        ijk, _ = src.region_voxels(j)
        displayCtx.worldLocation.xyz = (src.affine @ np.r_[ijk[0], 1.0])[:3]; wx.Yield()
        res["click_sel"] = src.names[p._ASERegionsPanel__sel]
        res["click_target"] = src.names[j]
        res["outline2"] = outlines()
        p._ASERegionsPanel__onKeep(None)
        lc = p._ASERegionsPanel__list
        p.select(lc.GetItemData(0), move=True); wx.Yield()
        res["outline3"] = outlines()
        wx.Yield()
        t = [o for o in overlayList if o.name == "painted_OEF_age_t"]
        if t:
            res["clipRange_after"] = list(displayCtx.getOpts(t[0]).clippingRange)
        if RUN:
            v = plotview()
            res["gplot_mode_end"] = v._ASEPlotView__mode.GetSelection()
            v._ASEPlotView__mode.SetSelection(0); v._ASEPlotView__onMode(); wx.Yield()   # user: back to Voxel
            import glob
            f = sorted(glob.glob(os.path.join(RUN, "*_OEF.nii*")))[0]
            loader.load_files(overlayList, displayCtx, [f])
            loader.open_panels(frame, ["ASE plot"])
            wx.Yield()
            displayCtx.selectOverlay(overlayList[-1]); wx.Yield()
            wx.CallLater(800, step3)
            return
    except Exception:
        res["err2"] = traceback.format_exc()
    finish()


def step3():
    try:
        ortho, p = panel()
        res["subj_label"] = p._ASERegionsPanel__label.GetLabel()
        p._ASERegionsPanel__filter.SetValue(os.environ.get("ASE_SUBJ_FILTER", "lh put")); wx.Yield()
        lc = p._ASERegionsPanel__list
        res["subj_rows"] = [lc.GetItemText(k) for k in range(lc.GetItemCount())]
        p.select(lc.GetItemData(0), move=True); wx.Yield()
        wx.CallLater(2500, step4)
        return
    except Exception:
        res["err3"] = traceback.format_exc()
    finish()


def step4():
    try:
        ortho, p = panel()
        v = [x for x in frame.viewPanels if isinstance(x, ASEPlotView)][0]
        res["plot_mode"] = v._ASEPlotView__mode.GetSelection()
        res["plot_region"] = v._ASEPlotView__region.GetStringSelection()
        res["plot_status"] = v._ASEPlotView__status.GetLabel()
        res["subj_details"] = p._ASERegionsPanel__html.ToText()[:3000]
        res["subj_compare"] = p._ASERegionsPanel__cmpLabel.GetLabel()
        res["subj_compare_shown"] = p._ASERegionsPanel__cmpBtn.IsShown()
        shot(frame, "subject.png")
        # Show: a subject's fit run and the group run both loaded: either can be listed, the choice stays while
        # a subject map is selected; with the group's files removed it is still listed (details) but gets no
        # outline or cursor move (its grid is not displayed); back to the fit run
        sh = p._ASERegionsPanel__show
        lc = p._ASERegionsPanel__list
        res["show_shown"] = sh.IsShown()
        res["show_before"] = sh.GetStringSelection()
        sh.SetSelection(1); p._ASERegionsPanel__onShow(None); wx.Yield()
        p._ASERegionsPanel__filter.SetValue(""); wx.Yield()
        res["show_group"] = (p.source.kind, p._ASERegionsPanel__label.GetLabel(), lc.GetItemCount())
        subj_map = [o for o in overlayList if RUN in str(getattr(o, "dataSource", ""))][0]
        displayCtx.selectOverlay(subj_map); wx.Yield()
        res["show_kept"] = p.source.kind                         # selecting a subject map: still the group run
        from fsleyes_hemo import regions as _r
        for o in [o for o in overlayList if _r.find_group_dir(getattr(o, "dataSource", None) or "")
                  or displayCtx.getDisplay(o).name.startswith("Region")]:
            overlayList.remove(o)
        wx.Yield()
        p._ASERegionsPanel__src = None; p._ASERegionsPanel__onSelected(); wx.Yield()
        n_ovl = len(overlayList)
        loc0 = list(displayCtx.worldLocation)
        p._ASERegionsPanel__filter.SetValue(""); wx.Yield()
        res["show_group_hidden"] = (p.source.kind, p._ASERegionsPanel__label.GetLabel(), sh.IsShown())
        p.select(lc.GetItemData(0), move=True); wx.Yield()
        res["show_group_select"] = (len(overlayList) - n_ovl, list(displayCtx.worldLocation) == loc0,
                                    "beta" in p._ASERegionsPanel__html.ToText())
        sh.SetSelection(0); p._ASERegionsPanel__onShow(None); wx.Yield()
        res["show_fit"] = (p.source.kind, p._ASERegionsPanel__label.GetLabel())
        # Load preset dialog: group folder -> group presets, no run list; session -> run list only when needed
        from fsleyes_hemo.tools import PresetDialog
        from fsleyes_hemo import session as _s
        d = PresetDialog(frame, G)
        names = lambda: [d.choice.GetString(k) for k in range(d.choice.GetCount())]
        res["dlg_group"] = dict(kind=d.kind, presets=names(), runs_shown=d.runs.IsShown(), ok=d.ok.IsEnabled())
        d.setFolder(_s.session_root(RUN)); wx.Yield()
        res["dlg_session_presets"] = names()
        def pick(n):
            d.choice.SetSelection(names().index(n)); d._PresetDialog__onChoice(); wx.Yield()
            return dict(runs_shown=d.runs.IsShown(), ok=d.ok.IsEnabled())
        res["dlg_layout"] = pick("Layout")
        res["dlg_fit"] = pick("Fit review")
        d.runs.select_run(RUN); wx.Yield()
        res["dlg_fit_ok_after"] = d.ok.IsEnabled()
        res["dlg_fit_run"] = d.runDir
        # a regional source beside the session (its record is enough for the list): Regional sources asks
        sdir = os.path.join(os.path.dirname(_s.session_root(RUN)), "session_src1")
        os.makedirs(sdir, exist_ok=True)
        with open(os.path.join(sdir, "manifest.json"), "w") as fh:
            json.dump({"kind": "regional source", "source": "src1", "measures": {"RERt": {}, "HR": {}},
                       "created": "2026-12-15T10:00:00"}, fh)
        d.setFolder(_s.session_root(RUN)); wx.Yield()
        r = pick("Regional sources")
        r["sources_shown"] = d.sources.IsShown()
        r["listed"] = [(d.sources.GetItemText(k, 0), d.sources.GetItemText(k, 1)) for k in range(d.sources.GetItemCount())]
        res["dlg_sources"] = r
        d.sources.select_source("src1"); wx.Yield()
        res["dlg_sources_after"] = (d.ok.IsEnabled(), d.sourceName, d.runDir)
        res["dlg_fit_sources_shown"] = pick("Fit review") and d.sources.IsShown()
        d.Destroy()
    except Exception:
        res["err4"] = traceback.format_exc()
    finish()


def shot(w, name):
    sz = w.GetClientSize(); dc = wx.ClientDC(w); bmp = wx.Bitmap(sz.width, sz.height)
    m = wx.MemoryDC(bmp); m.Blit(0, 0, sz.width, sz.height, dc, 0, 0); m.SelectObject(wx.NullBitmap)
    bmp.SaveFile(os.path.join(os.path.dirname(OUT), name), wx.BITMAP_TYPE_PNG)


def finish():
    json.dump(res, open(OUT, "w"), indent=1, default=str)
    wx.CallLater(300, lambda: frame.Close(askUnsaved=False)); wx.CallLater(800, lambda: os._exit(0))


wx.CallLater(2500, step1)
