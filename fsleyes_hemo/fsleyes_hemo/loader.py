"""Loading session files into FSLeyes with the display settings their sidecars carry (and a preset's
overrides), and opening the plugin's panels. Used by the launcher (fsleyes-hemo), the Load preset tool
and the session files panel."""
import logging
import os
import re

from . import placeholders, presets, sidecar

log = logging.getLogger(__name__)

PLOT_VIEW = "ASE plot"
CONTROL_NAMES = {"Hemo file info": "ASEInfoPanel", "Hemo manifests": "ASEManifestPanel",
                 "Hemo session files": "ASEFilesPanel", "Hemo regions": "ASERegionsPanel"}
# panel names of presets saved before the rename (2026-12-18), still read
OLD_CONTROL_NAMES = {"ASE file info": "Hemo file info", "ASE manifests": "Hemo manifests",
                     "ASE session files": "Hemo session files", "ASE regions": "Hemo regions"}


def _set(opts, attr, value, ovl):
    if not hasattr(opts, attr):
        return
    try:
        setattr(opts, attr, value)
    except Exception as e:                        # noqa: BLE001 (props raises various types)
        log.warning("%s %s refused for %s: %s", attr, value, ovl.name, e)


def apply_display(displayCtx, ovl, d, overlayList=None):
    """Apply a display dict (overlayType, cmap, negativeCmap, useNegativeCmap, displayRange, lut, lutFile,
    outline, outlineWidth, alpha, visible, color, clipImage, clippingRange); a setting FSLeyes refuses is
    logged and skipped. lutFile registers an FSLeyes lookup table file and uses it; clipImage (a file path,
    loaded already) shows the overlay only where that image's values lie in clippingRange."""
    if not d:
        return
    display = displayCtx.getDisplay(ovl)
    if "visible" in d:
        display.enabled = bool(d["visible"])
    t = d.get("overlayType")
    if t:
        try:
            display.overlayType = t
        except Exception as e:                    # noqa: BLE001 (props raises various types)
            log.warning("overlayType %s refused for %s: %s", t, ovl.name, e)
    opts = displayCtx.getOpts(ovl)
    if "lutFile" in d and hasattr(opts, "lut") and (placeholders.is_placeholder(d["lutFile"])
                                                     or not os.path.isfile(d["lutFile"])):
        log.warning("lookup table %s not downloaded (or missing): %s shown without region names",
                    d["lutFile"], ovl.name)
    elif "lutFile" in d and hasattr(opts, "lut"):
        try:
            import fsleyes.colourmaps as fslcm
            key = "ase_" + os.path.splitext(os.path.basename(d["lutFile"]))[0] + "_%x" % (hash(d["lutFile"]) & 0xffffff)
            lut = fslcm.getLookupTable(key) if fslcm.isLookupTableRegistered(key) else \
                fslcm.registerLookupTable(d["lutFile"], overlayList, displayCtx, key=key,
                                          name=os.path.basename(d["lutFile"]))
            opts.lut = lut
        except Exception as e:                    # noqa: BLE001
            log.warning("lookup table %s refused for %s: %s", d["lutFile"], ovl.name, e)
    for key in ("outline", "useNegativeCmap"):
        if key in d:
            _set(opts, key, bool(d[key]), ovl)
    if "outlineWidth" in d:
        _set(opts, "outlineWidth", float(d["outlineWidth"]), ovl)
    if "negativeCmap" in d:
        _set(opts, "negativeCmap", d["negativeCmap"], ovl)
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
    if "color" in d and hasattr(opts, "colour"):
        try:
            opts.colour = tuple(float(x) for x in d["color"])
        except Exception as e:                    # noqa: BLE001
            log.warning("color refused for %s: %s", ovl.name, e)
    if "displayRange" in d and hasattr(opts, "displayRange"):
        try:
            opts.displayRange = tuple(float(x) for x in d["displayRange"])
        except Exception as e:                    # noqa: BLE001
            log.warning("displayRange refused for %s: %s", ovl.name, e)
    if "clipImage" in d and hasattr(opts, "clipImage"):
        clip = _overlay_by_path(overlayList, d["clipImage"]) if overlayList is not None else None
        if clip is None:
            log.warning("clip image %s not loaded: %s shown unclipped", d["clipImage"], ovl.name)
        else:
            _nan_outside_clip(clip, d.get("clippingRange"))
            _set(opts, "clipImage", clip, ovl)
            if "clippingRange" in d:
                rng = tuple(float(x) for x in d["clippingRange"])
                _set(opts, "clippingRange", rng, ovl)
                _keep_clipping(overlayList, opts, ovl, rng)
    elif "clippingRange" in d:
        _set(opts, "clippingRange", tuple(float(x) for x in d["clippingRange"]), ovl)


def _nan_outside_clip(clip, rng):
    """FSLeyes keeps a voxel whose clip-image value is NaN (both range tests fail), so outside the painted
    regions (NaN in a painted map) the clipped map was drawn everywhere, at its NaN color (yellow on macOS).
    Set the clip image's NaN, in memory only, to a value the clipping range excludes: its largest value if
    that is above the range (1 or near it for a p-map), else just above the range."""
    import numpy as np
    try:
        data = clip[:]
        bad = np.isnan(data)
        if not bad.any():
            return
        hi = float(rng[1]) if rng else float(np.nanmax(data))
        top = float(np.nanmax(data)) if (~bad).any() else hi
        fill = top if top > hi else hi + max(abs(hi), 1.0)
        data = np.array(data, copy=True)
        data[bad] = fill
        clip[:] = data
        log.info("clip image %s: %d NaN voxels set to %g (in memory) so they are clipped", clip.name,
                 int(bad.sum()), fill)
    except Exception as e:                        # noqa: BLE001
        log.warning("clip image %s: NaN voxels left as they are: %s", clip.name, e)


_CLIP = []                  # [(opts, overlay, range)] whose clipping range by a clip image is kept


def _keep_clipping(overlayList, opts, ovl, rng):
    """FSLeyes resets a clipping range set by a clip image to that image's whole range whenever the overlay
    list changes (it re-offers the clip image choices). Put the range back after such a reset, but not after
    the user set another one: only while the range is the reset value (its top at the limit)."""
    _CLIP.append((opts, ovl, rng))
    if getattr(overlayList, "_ase_clip_listener", False):
        return

    def restore(*a):
        def later():
            for o, ov, r in list(_CLIP):
                if ov not in overlayList:
                    _CLIP.remove((o, ov, r))
                    continue
                try:
                    cr = o.clippingRange
                    if o.clipImage is not None and abs(cr.xhi - cr.xmax) < 1e-9 * max(1.0, abs(cr.xmax)) + 1e-12:
                        o.clippingRange = r
                except Exception:                     # noqa: BLE001 (destroyed opts)
                    _CLIP.remove((o, ov, r))
        try:
            import wx
            wx.CallAfter(later)
        except Exception:                             # noqa: BLE001
            later()
    overlayList.addListener("overlays", "fsleyes_hemo_clipping", restore)
    overlayList._ase_clip_listener = True


def _overlay_by_path(overlayList, path):
    want = os.path.realpath(path)
    for o in overlayList:
        src = getattr(o, "dataSource", "") or ""
        if src and os.path.realpath(src) == want:
            return o
    return None


def clear_overlays(overlayList):
    """Remove every overlay (Load preset… replaces what is open; files on disk are untouched, overlays made
    in memory such as quality bit masks and kept region outlines are dropped)."""
    _CLIP.clear()
    overlayList.clear()


def load_files(overlayList, displayCtx, entries):
    """Load preset entries (or plain paths) in order; returns the overlays. Placeholders and empty files
    are skipped (download them first)."""
    import fsleyes.actions.loadoverlay as loadoverlay
    out, later = [], []                      # later: clipping by another image, once every file is loaded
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
        _name_with_run(displayCtx, ovl, e.path)
        sc = sidecar.load(e.path)
        disp = dict(sc.get("display") or {})
        disp.update(e.display or {})
        clip = {}
        if "clipImage" in disp:              # set once every file is loaded (the clip image may come later)
            clip = {k: disp.pop(k) for k in ("clipImage", "clippingRange") if k in disp}
        apply_display(displayCtx, ovl, disp, overlayList)
        if clip:
            later.append((ovl, clip))
        out.append((ovl, e))
        if e.bits:
            add_quality_bits(overlayList, displayCtx, e.path)
    for ovl, clip in later:
        apply_display(displayCtx, ovl, clip, overlayList)
    # files marked "under" go below the others, in the display order, as FSLeyes' overlay list panel moves
    # them: taking one out of the overlay list and putting it back made FSLeyes rebuild its display while
    # the first build was pending, once views were open ("Error initialising the display", Load preset).
    for ovl, e in out:
        if e.under:
            _to_bottom(overlayList, displayCtx, ovl)
    world_if_axes_swapped(displayCtx)
    return [o for o, _ in out]


def axes_swapped(affine):
    """True when an affine's voxel axes are not in world axis order (x, y, z): e.g. FreeSurfer's conformed
    LIA grid, whose second voxel axis runs along z. Flips and small obliquity do not count."""
    import numpy as np
    m = np.abs(np.asarray(affine, float)[:3, :3])
    return list(m.argmax(axis=0)) != [0, 1, 2]


def world_if_axes_swapped(displayCtx):
    """Display in world space when the reference image (FSLeyes' display space: the first file loaded)
    has its voxel axes in another order than the world's. FSLeyes draws a reference image's voxel axes as
    the screen axes, flipping but never swapping them, so such a reference shows coronal slices in the
    axial view. Images in world axis order (the ASE grid) stay the reference, keeping maps on their grid."""
    ref = displayCtx.displaySpace
    if isinstance(ref, str) or not axes_swapped(ref.voxToWorldMat):
        return
    log.info("display space set to world: %s has its voxel axes in another order", ref.name)
    displayCtx.displaySpace = "world"


def fit_display_name(path):
    """"OEF [finalQuality]" for a file of a fit run (the run's output prefix dropped, its tag added), so
    the overlay list says which run each map is from; None for other files."""
    from . import session
    d = session.fit_run_of(path)                   # the run folder (its maps/ model/ ... since 2026-12-14)
    if not d:
        return None
    man = session.fit_manifest(d)
    if not man:
        return None
    base = os.path.basename(path)
    for ext in (".nii.gz", ".nii"):
        if base.endswith(ext):
            base = base[:-len(ext)]
    prefix = os.path.basename(man)[:-len("manifest.json")]          # e.g. ase_fit_results_
    if prefix and base.startswith(prefix) and len(base) > len(prefix):
        base = base[len(prefix):]
    return "%s [%s]" % (base, session.run_tag(d))


def source_display_name(path):
    """"bER_z [ncrc]" for a regional source's measure volume, "aparc_aseg labels [ncrc]"-style for its label
    volumes (from the source's manifest, which names them), so the overlay list does not show the names of
    the links' targets; None for other files."""
    from . import records, sidecar
    a = os.path.abspath(path)
    d = os.path.dirname(a)
    for c in (d, os.path.dirname(d)):
        m = records._json(os.path.join(c, "manifest.json"))
        if not (isinstance(m, dict) and m.get("kind") == "regional source"):
            continue
        src = m.get("source") or os.path.basename(c)
        for k, v in (m.get("measures") or {}).items():
            if isinstance(v, dict) and sidecar.relocate(v.get("file"), c) == a:
                return "%s [%s]" % (k, src)
        for v in m.get("labels") or []:
            if isinstance(v, dict) and sidecar.relocate(v.get("file"), c) == a:
                return "%s [%s labels]" % (re.sub(r"\.nii(\.gz)?$", "", os.path.basename(a)), src)
    return None


def _name_with_run(displayCtx, ovl, path):
    name = fit_display_name(path) or source_display_name(path)
    if name:
        try:
            displayCtx.getDisplay(ovl).name = name
        except Exception as e:                    # noqa: BLE001
            log.warning("could not rename %s: %s", ovl.name, e)


def _to_bottom(overlayList, displayCtx, ovl):
    """Draw ovl below every other overlay (displayCtx.overlayOrder: bottom first)."""
    try:
        idx = overlayList.index(ovl)
        order = displayCtx.overlayOrder
        pos = list(order).index(idx)
        if pos != 0:
            order.move(pos, 0)
    except Exception as e:                        # noqa: BLE001
        log.warning("could not move %s below the others: %s", ovl.name, e)


def add_quality_bits(overlayList, displayCtx, flags_path):
    """One mask overlay per quality bit of the fit run qualityFlags_path belongs to, plus one for any bit
    (shown, the others hidden), inside the brain mask. Made in memory: nothing is written."""
    import fsl.data.image as fslimage
    from . import quality, session
    run = session.fit_run_of(flags_path)
    man = session.fit_manifest(run) if run else None
    if not man:
        log.warning("no fit run manifest for %s: no quality bit overlays", flags_path)
        return []
    import nibabel as nib
    affine = nib.load(flags_path).affine
    Q, imgs = quality.bit_images(man)
    made = []
    tag = session.run_tag(run)
    for name, data, bit, color in imgs:
        ovl = fslimage.Image(data, xform=affine, name="%s [%s]" % (name, tag))
        overlayList.append(ovl)
        quality.register_overlay(ovl, man, bit)
        apply_display(displayCtx, ovl, {"overlayType": "mask", "color": color, "alpha": 70,
                                         "visible": bit is None})
        made.append(ovl)
    return made


def show_plugins():
    import fsleyes.plugins as plugins
    plugins.showThirdPartyPlugin("fsleyes_hemo")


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
        cls = getattr(P, CONTROL_NAMES.get(OLD_CONTROL_NAMES.get(n, n), ""), None)
        if cls is None or not canvas:
            continue
        vp = canvas[0]
        if not vp.isPanelOpen(cls):
            vp.togglePanel(cls)


def open_session(frame, overlayList, displayCtx, session, preset_name, download=False, extra=(), run=None,
                 source=None):
    """Load a preset from a session (the launcher's runscript), plus extra files it does not include;
    run is the fit run folder for presets that load fit files (fits/{run}): without one the user is asked
    (nothing preselected; cancelled: no fit files, the panels open). source: the regional source for presets
    that show one ({source} in their keys), else asked the same way.
    Placeholders are downloaded first when download is True, otherwise left out with a message."""
    show_plugins()
    p = presets.get(preset_name)
    if run is None and presets.needs_run(p):
        from .rundialog import choose_run
        run = choose_run(frame, session, preset_name)
        if run is None:
            print("fsleyes-hemo: no fit run chosen: %s loads no fit files" % preset_name)
    if source is None and presets.needs_source(p):
        from .rundialog import choose_source
        source = choose_source(frame, session, preset_name)
        if source is None:
            print("fsleyes-hemo: no regional source chosen: %s loads none" % preset_name)
    if run is None and presets.needs_run(p):
        entries, missing = [], []
    else:
        entries, missing = presets.resolve(p, session, run, tokens=source_tokens(source))
        if source is None and presets.needs_source(p):
            missing = []                          # its source items: not chosen, not missing
    have = set(os.path.abspath(e.path) for e in entries)
    entries += [presets.Entry(os.path.abspath(f)) for f in extra if os.path.abspath(f) not in have]
    for m in missing:
        print("fsleyes-hemo: nothing matches %s in %s" % (m, session))
    _fetch_or_skip(entries, download, "the session", also=viewer_files(run, entries))
    load_files(overlayList, displayCtx, entries)
    open_panels(frame, p.get("panels") or [])
    set_files_session(frame, session)


def source_tokens(source):
    """The {source} placeholder of session presets that show one regional source."""
    return {"source": source} if source else {}


def viewer_files(run, entries=()):
    """Placeholders the viewer reads itself for the fit run shown (run, else that of a loaded entry): fit
    coefficients and maps for the plot, the quality bits' inputs and brain mask, the region membership.
    A few MB each; aseSorted is not among them (the plot offers it)."""
    from . import fitrun, session as _session
    runs = [run] if run else []
    runs += [_session.fit_run_of(e.path) for e in entries]
    out = []
    for r in dict.fromkeys(x for x in runs if x):
        man = _session.fit_manifest(r)
        if man:
            try:
                out += fitrun.FitRun(man).needed_files()
            except Exception as e:                     # noqa: BLE001: never block loading
                log.warning("files the viewer reads for %s: %s", r, e)
    return list(dict.fromkeys(out))


def set_files_session(frame, session, force=False):
    """Point the session-files panel at the session (it follows the selected overlay, and a preset may
    load none); force: also when it shows another session (Load preset switched sessions)."""
    from . import panels as P
    for vp in frame.viewPanels:
        fp = vp.getPanel(P.ASEFilesPanel) if hasattr(vp, "getPanel") else None
        if fp is not None and (force or fp.sessionDir is None):
            fp.setSession(session)


def _fetch_or_skip(entries, download, where, also=()):
    """Download the entries' placeholders, and those of the files their display settings name (a lookup
    table) and of also (download), or report them as left out."""
    files = [e.path for e in entries] + [v for e in entries for k, v in (e.display or {}).items()
                                         if k in ("lutFile",) and isinstance(v, str)] + list(also)
    ph = sorted(set(f for f in files if placeholders.is_placeholder(f)))
    if not ph:
        return
    total = sum(placeholders.placeholder_info(f)[0] for f in ph)
    if download:
        print("fsleyes-hemo: downloading %d file(s), %s" % (len(ph), placeholders.human(total)))
        placeholders.pull(ph, capture=False)      # asepull's progress (amount, speed) in the terminal
    else:
        print("fsleyes-hemo: %d file(s) of %s not downloaded yet (%s), left out: %s\n  (--download fetches them)"
              % (len(ph), where, placeholders.human(total), ", ".join(os.path.basename(f) for f in ph)))


def open_group(frame, overlayList, displayCtx, group_dir, preset_name, download=False, extra=()):
    """Load a group statistics run (hemoGroupStats.sh, painted by hemoPaintStats.sh) with a group preset: the
    background anatomy and the painted maps from its painted_manifest.json; then the preset's panels."""
    from . import regions
    show_plugins()
    p = presets.get(preset_name)
    small = [regions.group_file(group_dir, f) for f in (regions.GROUP_TABLE, regions.PAINT_MANIFEST)]
    small = [f for f in small if f]
    if download and any(placeholders.is_placeholder(f) for f in small):
        placeholders.pull([f for f in small if placeholders.is_placeholder(f)])
    g = regions.GroupRun(group_dir)
    entries, missing = presets.resolve(p, group_dir, tokens=group_tokens(g))
    have = set(os.path.abspath(e.path) for e in entries)
    entries += [presets.Entry(os.path.abspath(f)) for f in extra if os.path.abspath(f) not in have]
    for m in missing:
        print("fsleyes-hemo: nothing matches %s in %s" % (m, group_dir))
    if not g.manifest:
        print("fsleyes-hemo: %s has no %s: paint it (hemoGroupStats.sh --paint, or hemoPaintStats.sh --table) to see "
              "maps and regions" % (group_dir, regions.PAINT_MANIFEST))
    _fetch_or_skip(entries, download, os.path.basename(group_dir), also=[g.file("regions") or ""])
    load_files(overlayList, displayCtx, entries)
    open_panels(frame, p.get("panels") or [])
    apply_group_view(frame, group_dir, p.get("groupView"), group_tokens(g))
    regions.set_compare_group(group_dir)          # a subject's regions then show this run's results


def group_tokens(g):
    """Values of the {background} {regions} {regionLut} placeholders in group presets."""
    t = {}
    bg = g.background()
    if bg:
        t["background"] = bg
    for k in ("regions", "regionLut"):
        f = g.file(k)
        if f:
            t[k] = f
    from . import regions
    rc = ((regions.group_manifest(g.dir) or {}).get("settings") or {}).get("regionalCovariates") or []
    if rc and isinstance(rc[0], str):            # its name in the results: ncrc.bER_z -> ncrc_bER_z
        t["regionalCovariate"] = rc[0].replace(".", "_")
    return t


def apply_group_view(frame, group_dir, view, tokens=None):
    """A group preset's "groupView": {"stat": ..., "term": ...} (tokens filled, e.g. "{regionalCovariate}"):
    the measure and model term the ASE plot (Group mode) and the regions panel start on. A value the run
    does not have is ignored."""
    if not view:
        return
    import wx
    from .presets import _fill
    stat = _fill(view.get("stat"), tokens)
    term = _fill(view.get("term"), tokens)

    def go():
        from .view import ASEPlotView
        from .regionpanel import ASERegionsPanel
        for vp in frame.viewPanels:
            if isinstance(vp, ASEPlotView):
                vp.setGroupSelection(stat=stat, term=term, switch=True)
            p = vp.getPanel(ASERegionsPanel) if hasattr(vp, "getPanel") else None
            if p is not None:
                p.followPlot(group_dir, None, stat, term)
    wx.CallLater(500, go)                              # after the panels have read the run

