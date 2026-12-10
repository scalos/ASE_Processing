"""FSLeyes runscript of tests/test_gui.py, group part (env ASE_G = group run, ASE_RUN = a fit run folder or "",
ASE_SUBJ_FILTER = the fit run's filter text (default "lh put"), ASE_OUT = result JSON; screenshots beside it): the Group statistics preset, the regions panel (filter, select,
cursor, outline, click), then a fit run's regions driving the ASE plot. Ends with os._exit (see gui_runscript)."""
import json, os, traceback, wx
import numpy as np
from fsleyes_ase import loader
from fsleyes_ase.regionpanel import ASERegionsPanel
from fsleyes_ase.view import ASEPlotView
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


def step2():
    try:
        ortho, p = panel()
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
        # Load preset dialog: group folder -> group presets, no run list; session -> run list only when needed
        from fsleyes_ase.tools import PresetDialog
        from fsleyes_ase import session as _s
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
