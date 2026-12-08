"""Loading session files into FSLeyes with the display settings their sidecars carry (and a preset's
overrides), and opening the plugin's panels. Used by the launcher (fsleyes-ase), the Load preset tool
and the session files panel."""
import logging
import os

from . import placeholders, presets, sidecar

log = logging.getLogger(__name__)

PLOT_VIEW = "ASE plot"
CONTROL_NAMES = {"ASE file info": "ASEInfoPanel", "ASE manifests": "ASEManifestPanel",
                 "ASE session files": "ASEFilesPanel"}


def apply_display(displayCtx, ovl, d):
    """Apply a display dict (overlayType, cmap, displayRange, lut, alpha); a setting FSLeyes refuses is
    logged and skipped."""
    if not d:
        return
    display = displayCtx.getDisplay(ovl)
    t = d.get("overlayType")
    if t:
        try:
            display.overlayType = t
        except Exception as e:                    # noqa: BLE001 (props raises various types)
            log.warning("overlayType %s refused for %s: %s", t, ovl.name, e)
    opts = displayCtx.getOpts(ovl)
    for key, attr in (("cmap", "cmap"), ("lut", "lut"), ("alpha", None)):
        if key not in d:
            continue
        try:
            if key == "alpha":
                display.alpha = float(d[key])
            elif hasattr(opts, attr):
                setattr(opts, attr, d[key])
        except Exception as e:                    # noqa: BLE001
            log.warning("%s %s refused for %s: %s", key, d[key], ovl.name, e)
    if "displayRange" in d and hasattr(opts, "displayRange"):
        try:
            opts.displayRange = tuple(float(x) for x in d["displayRange"])
        except Exception as e:                    # noqa: BLE001
            log.warning("displayRange refused for %s: %s", ovl.name, e)


def load_files(overlayList, displayCtx, entries):
    """Load preset entries (or plain paths) in order; returns the overlays. Placeholders and empty files
    are skipped (download them first)."""
    import fsleyes.actions.loadoverlay as loadoverlay
    out = []
    for e in entries:
        if isinstance(e, str):
            e = presets.Entry(e)
        if placeholders.is_placeholder(e.path) or placeholders.is_empty_nifti(e.path):
            log.warning("not loaded (placeholder or empty file): %s", e.path)
            continue
        got = []

        def onLoad(paths, overlays):
            got.extend(overlays)

        loadoverlay.loadOverlays([e.path], onLoad=onLoad, inmem=displayCtx.loadInMemory, blocking=True)
        if not got:
            continue
        ovl = got[0]
        overlayList.append(ovl)
        sc = sidecar.load(e.path)
        disp = dict(sc.get("display") or {})
        disp.update(e.display or {})
        apply_display(displayCtx, ovl, disp)
        out.append((ovl, e))
    # files marked "under" go below the others (the first file loaded stays the display-space reference)
    for ovl, e in out:
        if e.under:
            overlayList.remove(ovl)
            overlayList.insert(0, ovl)
    return [o for o, _ in out]


def show_plugins():
    import fsleyes.plugins as plugins
    plugins.showThirdPartyPlugin("fsleyes_ase")


def open_panels(frame, names):
    """Open the plugin's view and controls named in a preset (on the first ortho/lightbox view)."""
    from . import panels as P
    from .view import ASEPlotView
    import fsleyes.views.canvaspanel as canvaspanel
    canvas = [v for v in frame.viewPanels if isinstance(v, canvaspanel.CanvasPanel)]
    if not canvas:                     # FSLeyes started with a runscript opens no view: an ortho view first
        from fsleyes.views.orthopanel import OrthoPanel
        canvas = [frame.addViewPanel(OrthoPanel, defaultLayout=True)]
    if PLOT_VIEW in names and not any(isinstance(v, ASEPlotView) for v in frame.viewPanels):
        frame.addViewPanel(ASEPlotView, title=PLOT_VIEW)
    for n in names:
        cls = getattr(P, CONTROL_NAMES.get(n, ""), None)
        if cls is None or not canvas:
            continue
        vp = canvas[0]
        if not vp.isPanelOpen(cls):
            vp.togglePanel(cls)


def open_session(frame, overlayList, displayCtx, session, preset_name, download=False, extra=(), run=None):
    """Load a preset from a session (the launcher's runscript), plus extra files it does not include;
    run, a fit run folder, stands in for the newest fit run (fits/latest).
    Placeholders are downloaded first when download is True, otherwise left out with a message."""
    show_plugins()
    p = presets.get(preset_name)
    entries, missing = presets.resolve(p, session, run)
    have = set(os.path.abspath(e.path) for e in entries)
    entries += [presets.Entry(os.path.abspath(f)) for f in extra if os.path.abspath(f) not in have]
    for m in missing:
        print("fsleyes-ase: nothing matches %s in %s" % (m, session))
    ph = [e.path for e in entries if placeholders.is_placeholder(e.path)]
    if ph:
        total = sum(placeholders.placeholder_info(f)[0] for f in ph)
        if download:
            print("fsleyes-ase: downloading %d file(s), %s" % (len(ph), placeholders.human(total)))
            r = placeholders.pull(ph)
            print(r.stdout)
        else:
            print("fsleyes-ase: %d file(s) not downloaded yet (%s), left out: %s\n  (--download fetches them)"
                  % (len(ph), placeholders.human(total), ", ".join(os.path.basename(f) for f in ph)))
    load_files(overlayList, displayCtx, entries)
    open_panels(frame, p.get("panels") or [])
    set_files_session(frame, session)


def set_files_session(frame, session):
    """Point the session-files panel at the session (it follows the selected overlay, and a preset may
    load none)."""
    from . import panels as P
    for vp in frame.viewPanels:
        fp = vp.getPanel(P.ASEFilesPanel) if hasattr(vp, "getPanel") else None
        if fp is not None and fp.sessionDir() is None:
            fp.setSession(session)
