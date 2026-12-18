"""FSLeyes runscript of tests/test_gui.py (env ASE_S = session, ASE_OUT = result JSON; screenshots beside it).
FSLeyes does not exit on Close under xvfb, so it ends with os._exit."""
import json, os, sys, traceback, wx
from fsleyes_hemo import loader
from fsleyes_hemo.view import ASEPlotView
from fsleyes_hemo import panels as P
S = os.environ["ASE_S"]; OUT = os.environ["ASE_OUT"]
res = {}
import logging
class _Errors(logging.Handler):            # FSLeyes logs display errors (e.g. a display built twice), not raises
    def emit(self, record): res.setdefault("log_errors", []).append(record.getMessage()[:300])
_h = _Errors(level=logging.ERROR); logging.getLogger().addHandler(_h); logging.getLogger("fsleyes").addHandler(_h)
from fsleyes_hemo import session as _sess, presets as _presets
RUN = _sess.fit_runs(S)[-1]
loader.open_session(frame, overlayList, displayCtx, S, "Fit review", run=RUN)
res["overlays"] = [o.name for o in overlayList]
def step1():
    try:
        v = [p for p in frame.viewPanels if isinstance(p, ASEPlotView)][0]
        res["views"] = [type(p).__name__ for p in frame.viewPanels]
        ortho = [p for p in frame.viewPanels if not isinstance(p, ASEPlotView)][0]
        res["controls"] = [type(c).__name__ for c in ortho.getPanels()]
        displayCtx.selectOverlay(overlayList[[o.name for o in overlayList].index("ase_fit_results_aseSorted")])
        ovl = displayCtx.getSelectedOverlay()
        displayCtx.worldLocation.xyz = ovl.voxToWorldMat.dot([3, 2, 1, 1])[:3]
        wx.CallLater(1500, step2, v)
    except Exception:
        res["err1"] = traceback.format_exc(); finish()
def step2(v):
    try:
        ax = v._ASEPlotView__fig.axes if hasattr(v, "_ASEPlotView__fig") else None
        res["axes"] = len(ax) if ax else None
        res["lines"] = sum(len(a.lines) for a in ax) if ax else None
        res["status"] = v._ASEPlotView__status.GetLabel()
        res["readout"] = v._ASEPlotView__readout.GetLabel()
        frame.SetSize((1400, 900))
        wx.Yield()
        shot(v, "voxel.png")
        a = v._ASEPlotView__axes[0]; a.set_xlim(5, 25); v._ASEPlotView__onView()        # as after a toolbar zoom
        ovl = displayCtx.getSelectedOverlay()
        displayCtx.worldLocation.xyz = ovl.voxToWorldMat.dot([2, 2, 1, 1])[:3]; wx.Yield()
        v._ASEPlotView__redraw(); res["zoom_kept"] = list(v._ASEPlotView__axes[0].get_xlim())
        v._ASEPlotView__onView(None); res["zoom_home"] = list(v._ASEPlotView__axes[0].get_xlim())
        # 3D in Voxel mode: the fit's surfaces; a rotation kept as the cursor moves; Stack: still one run
        g3 = v._ASEPlotView__g3d
        res["v3d_shown"] = g3.IsShown()
        g3.SetValue(True); v._ASEPlotView__on3d(); wx.Yield()
        a3 = v._ASEPlotView__ax3d
        res["v3d_axes"] = [getattr(a, "name", None) for a in v._ASEPlotView__fig.axes]
        res["v3d_panels"] = len(v._ASEPlotView__panels)
        res["v3d_curves"] = len(v._ASEPlotView__panels[0].curves) if v._ASEPlotView__panels else None
        a3.view_init(elev=15, azim=20)
        displayCtx.worldLocation.xyz = ovl.voxToWorldMat.dot([2, 2, 1, 1])[:3]; wx.Yield()
        v._ASEPlotView__redraw(); wx.Yield()
        res["v3d_kept"] = [v._ASEPlotView__ax3d.elev, v._ASEPlotView__ax3d.azim]
        v._ASEPlotView__cbStack.SetValue(True); v._ASEPlotView__redraw(); wx.Yield()
        res["v3d_stack"] = [getattr(a, "name", None) for a in v._ASEPlotView__fig.axes]
        v._ASEPlotView__cbStack.SetValue(False)
        shot(v, "voxel_3d.png")
        g3.SetValue(False); v._ASEPlotView__on3d(); wx.Yield()
        res["v3d_off"] = [getattr(a, "name", None) for a in v._ASEPlotView__fig.axes]
        displayCtx.worldLocation.xyz = ovl.voxToWorldMat.dot([3, 2, 1, 1])[:3]; wx.Yield()
        m = v._ASEPlotView__mode; m.SetSelection(1)
        evt = wx.CommandEvent(wx.wxEVT_CHOICE, m.GetId()); evt.SetEventObject(m); m.GetEventHandler().ProcessEvent(evt)
        wx.CallLater(1000, step3, v)
    except Exception:
        res["err2"] = traceback.format_exc(); finish()
def step3(v):
    try:
        res["roi_regions"] = v._ASEPlotView__region.GetItems()
        srcs = v._ASEPlotView__currentSources()
        res["srcs"] = [(x.kind, x.label) for x in srcs]
        if srcs:
            vx = v._ASEPlotView__voxel(srcs[0]); res["vox"] = str(vx)
            res["regs"] = str(srcs[0].run.regions_at(vx[0])) if vx[0] is not None else None
        f_ = v._ASEPlotView__fig; res["dpi"] = (f_.dpi, getattr(f_.canvas, "device_pixel_ratio", None), f_.get_size_inches().tolist())
        res["mode"] = v._ASEPlotView__mode.GetSelection()
        res["fig_texts"] = [t.get_text() for a in v._ASEPlotView__fig.axes for t in a.texts]
        res["roi_status"] = v._ASEPlotView__status.GetLabel()
        res["roi_readout"] = v._ASEPlotView__readout.GetLabel()
        shot(v, "roi.png")
        # the anatomy selected and no fit file chosen yet: ROI mode still plots the loaded fit run
        sel = displayCtx.getSelectedOverlay()
        v._ASEPlotView__primary = None
        displayCtx.selectOverlay(overlayList[[o.name for o in overlayList].index("ase_base")]); wx.Yield()
        v._ASEPlotView__redraw(); wx.Yield()
        res["roi_anat_regions"] = v._ASEPlotView__region.GetItems()
        res["bar_labels"] = sorted(w.GetLabel() for w in v.centrePanel.GetChildren()
                                   if isinstance(w, wx.StaticText) and w.IsShown() and w.GetLabel()
                                   and w is not v._ASEPlotView__status and w is not v._ASEPlotView__readout)
        res["download_hidden"] = not v._ASEPlotView__btnDl.IsShown()
        displayCtx.selectOverlay(sel); wx.Yield()
        v._ASEPlotView__g3d.SetValue(True); v._ASEPlotView__on3d(); wx.Yield()       # ROI mode in 3D
        res["roi3d"] = ([getattr(a, "name", None) for a in v._ASEPlotView__fig.axes],
                        [a.get_title() for a in v._ASEPlotView__fig.axes])
        shot(v, "roi_3d.png")
        v._ASEPlotView__g3d.SetValue(False); v._ASEPlotView__on3d(); wx.Yield()
        v._ASEPlotView__onShowRegion(None); res["after_region"] = [o.name for o in overlayList]
        opts = displayCtx.getOpts(displayCtx.getSelectedOverlay()); opts.volume = 4
        wx.Yield()
        ortho = [p for p in frame.viewPanels if not isinstance(p, ASEPlotView)][0]
        if not ortho.isPanelOpen(P.ASEInfoPanel): ortho.togglePanel(P.ASEInfoPanel)   # no preset opens it but Quality
        wx.Yield()
        info = [c for c in ortho.getPanels() if isinstance(c, P.ASEInfoPanel)]
        res["info_has"] = bool(info)
        if info:
            res["info_text"] = info[0]._ASEInfoPanel__html.ToText()[:1500]
        if not ortho.isPanelOpen(P.ASEFilesPanel): ortho.togglePanel(P.ASEFilesPanel)
        wx.Yield()
        fp = ortho.getPanel(P.ASEFilesPanel)
        res["files_groups"] = [g for g, _ in fp.list_files(S)]
        fp._ASEFilesPanel__session = None                  # as after a preset that loads nothing
        loader.set_files_session(frame, S); res["files_session"] = fp.sessionDir
        shot(frame, "frame.png")
        # the preset again, into the open views (Load preset…: clears, then loads): "under" files go to the
        # bottom without errors, nothing left over from before
        res["before_reload"] = len(overlayList)
        loader.clear_overlays(overlayList)
        loader.load_files(overlayList, displayCtx, _presets.resolve(_presets.get("Fit review"), S, RUN)[0])
        wx.CallLater(2000, step4)
        return
    except Exception:
        res["err3"] = traceback.format_exc()
    finish()
def step4():
    try:
        res["drawn_bottom_first"] = [o.name for o in displayCtx.getOrderedOverlays()]
        res["after_reload"] = len(overlayList)
        res["display_names"] = [displayCtx.getDisplay(o).name for o in overlayList]
        # no run given: the run dialog opens with nothing selected and OK disabled; choosing a run loads it
        from fsleyes_hemo.rundialog import RunDialog
        def answer():
            dl = [w for w in wx.GetTopLevelWindows() if isinstance(w, RunDialog)]
            if not dl:
                res["dialog"] = "not shown"; return
            d = dl[0]
            res["dialog_ok_enabled_before"] = d.ok.IsEnabled()
            res["dialog_selected_before"] = d.list.selected_run()
            res["dialog_runs"] = len(d.list.runs)
            d.list.select_run(RUN); wx.Yield()
            res["dialog_ok_enabled_after"] = d.ok.IsEnabled()
            d.EndModal(wx.ID_OK)
        loader.clear_overlays(overlayList)
        wx.CallLater(1000, answer)
        loader.open_session(frame, overlayList, displayCtx, S, "Fit review")     # modal until answered
        res["after_dialog"] = len(overlayList)
    except Exception:
        res["err4"] = traceback.format_exc()
    finish()
def shot(w, name):
    sz = w.GetClientSize(); dc = wx.ClientDC(w); bmp = wx.Bitmap(sz.width, sz.height)
    m = wx.MemoryDC(bmp); m.Blit(0, 0, sz.width, sz.height, dc, 0, 0); m.SelectObject(wx.NullBitmap)
    bmp.SaveFile(os.path.join(os.path.dirname(OUT), name), wx.BITMAP_TYPE_PNG)
def finish():
    json.dump(res, open(OUT, "w"), indent=1, default=str)
    def c():
        L = open(OUT + ".close", "w")
        try:
            L.write("closing\n"); L.flush()
            frame.Close(askUnsaved=False)
            L.write("closed\n")
        except Exception:
            L.write(traceback.format_exc())
        L.close()
    wx.CallLater(300, c); wx.CallLater(800, lambda: os._exit(0))
wx.CallLater(2000, step1)
