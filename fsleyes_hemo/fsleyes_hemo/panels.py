"""Control panels (Settings menu of an ortho / lightbox view, and of the ASE plot):

  Hemo file info      the selected overlay: description, header essentials, provenance (current / stale on
                     request: it reads every input), and the frames row of the current volume
  Hemo manifests      the directory manifests of the loaded overlays, each once, as collapsible trees
  Hemo session files  every NIfTI of the session the selected overlay belongs to; placeholders (not yet
                     downloaded from the cluster) greyed with their size; double-click loads (and
                     downloads with asepull first); Load preset...
  Hemo regions        every region of the selected file's fit run or group statistics run: filter, sort,
                     details, outline (regionpanel.py)
"""
import html
import importlib.util
import json
import os
import threading

import wx

import fsleyes.controls.controlpanel as ctrlpanel
import fsleyes.views.canvaspanel as canvaspanel

from . import loader, placeholders, quality, session, sidecar


def _supported():
    from .view import ASEPlotView
    return [canvaspanel.CanvasPanel, ASEPlotView]


_prov = None


def provenance_module():
    """lib/hemoProvenance.py of this repository (for current / stale), or None outside the repo."""
    global _prov
    if _prov is None:
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        f = os.path.join(repo, "lib", "hemoProvenance.py")
        if os.path.isfile(f):
            spec = importlib.util.spec_from_file_location("hemoProvenance", f)
            _prov = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_prov)
        else:
            _prov = False
    return _prov or None


def _esc(x):
    return html.escape("%s" % (x,))


STATUS_COLORS = {"current": "#1a7f37", "unverified": "#6e7781", "probably stale": "#bf8700", "stale": "#cf222e"}
STATUS_NOTES = {
    "current": "file and inputs unchanged",
    "unverified": "nothing found changed, but some files are not downloaded here (or older than the cluster's) "
                  "and could not be checked",
    "probably stale": "an input not downloaded here changed on the cluster after this file was made",
}


def _status_html(st):
    """The result of hemoProvenance.status: the state, a note, and one line per reason."""
    state, why = st
    col = STATUS_COLORS.get(state, "#000000")
    note = STATUS_NOTES.get(state, "")
    items = "".join("<li>%s</li>" % _esc(w) for w in why)
    return '<br><font color="%s"><b>%s</b></font>%s%s' % (col, _esc(state), (": " + _esc(note)) if note else "",
                                                         ("<ul>%s</ul>" % items) if items else "")


QUALITY_KEYS = ("qualityFlags", "qualityMask", "kZ", "vCBV_z", "csfFrac", "imErrS0", "zshimFracLow", "SNR_e", "Gz_e",
                "zshimEdge_e")
_QUALITY = {}               # manifest file -> quality.Quality (cached: maps are read once)


def _quality_for(ovl, sc):
    """(Quality, bit or None, is a bit overlay) when the overlay is a quality file of a fit run (flags, mask,
    a criterion's input map) or a bit overlay; else None."""
    reg = quality.overlay_run(ovl)
    if reg:
        man, bit = reg
    else:
        key = sc.get("fitKey") or ""
        if not any(key == k or key.startswith(k) for k in QUALITY_KEYS):
            return None
        path = getattr(ovl, "dataSource", None)
        run = session.fit_run_of(path) if path else None
        man = session.fit_manifest(run) if run else None
        bit = None
        if not man:
            return None
    if man not in _QUALITY:
        _QUALITY[man] = quality.Quality(man)
    Q = _QUALITY[man]
    return (Q, bit, bool(reg)) if Q.has_flags() else None


def quality_html(Q, ijk, bit=None):
    """The quality bits at a voxel (each rule, the value tested, set or not) and the counts per bit."""
    out = []
    if ijk is not None:
        rows = Q.at(ijk)
        nset = sum(1 for r in rows if r[3])
        head = "kept" if not nset else '<font color="#cf222e">excluded</font> by %d criteri%s' % (
            nset, "on" if nset == 1 else "a")
        try:
            outside = not bool(Q.inside()[tuple(int(x) for x in ijk)])
        except IndexError:
            outside = True
        if outside:
            head += " <i>(outside the %s: not counted, not in the masks)</i>" % _esc(Q.inside_source)
        cells = "".join(
            '<tr><td>%s%s%s</td><td>%s</td><td>%s</td></tr>' % (
                "<b>" if b == bit else "", _esc(lab), "</b>" if b == bit else "", _esc(val),
                '<font color="#cf222e"><b>set</b></font>' if on else '<font color="#6e7781">-</font>')
            for b, lab, val, on in rows)
        out.append("<p><b>Quality at voxel %s</b>: %s</p><table border=0 cellpadding=1>%s</table>" % (
            _esc(tuple(int(x) for x in ijk)), head, cells))
        if not any(k.endswith("_raw") for k in Q.run.paths):
            out.append("<p><font size=-1><i>Values from the clipped maps (this fit wrote no _raw maps, "
                       "fitOutputs group 'raw'); b0 and b5 tested the raw ones.</i></font></p>")
    n, per, anyn = Q.counts()
    if n:
        names = dict(Q.bits)
        cells = "".join("<tr><td>b%d %s</td><td align=right>%d</td><td align=right>%.1f%%</td></tr>" % (
            b, _esc(names.get(b, "")), per.get(b, 0), 100.0 * per.get(b, 0) / n) for b, _ in Q.bits)
        cells += "<tr><td><b>any bit</b></td><td align=right><b>%d</b></td><td align=right><b>%.1f%%</b></td></tr>" % (
            anyn, 100.0 * anyn / n)
        out.append("<p><b>Flagged</b> in the %s (%d voxels); bits overlap</p><table border=0 cellpadding=1>%s</table>"
                   % (_esc(Q.inside_source), n, cells))
    return "".join(out)


class ASEInfoPanel(ctrlpanel.ControlPanel):

    @staticmethod
    def title():
        return "Hemo file info"

    @staticmethod
    def supportedViews():
        return _supported()

    @staticmethod
    def defaultLayout():
        return {"location": wx.RIGHT}

    def __init__(self, parent, overlayList, displayCtx, viewPanel):
        ctrlpanel.ControlPanel.__init__(self, parent, overlayList, displayCtx, viewPanel)
        import wx.html as wxhtml
        self.__html = wxhtml.HtmlWindow(self, style=wxhtml.HW_SCROLLBAR_AUTO)
        self.__check = wx.Button(self, label="Check current / stale")
        self.__status = {}
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.__html, 1, wx.EXPAND)
        s.Add(self.__check, 0, wx.ALL, 3)
        self.SetSizer(s)
        self.SetMinSize((320, 300))
        self.__check.Bind(wx.EVT_BUTTON, self.__onCheck)
        self.__name = "ASEInfoPanel_{}".format(id(self))
        self.__volOpts = None
        self.__followCursor = False             # the page has a per-voxel part (quality bits)
        displayCtx.addListener("selectedOverlay", self.__name, self.__refresh)
        displayCtx.addListener("location", self.__name, self.__onLocation)
        overlayList.addListener("overlays", self.__name, self.__refresh)
        self.__refresh()

    def __onLocation(self, *a):
        if self.__followCursor:
            self.__refresh()

    def destroy(self):
        self.displayCtx.removeListener("selectedOverlay", self.__name)
        self.displayCtx.removeListener("location", self.__name)
        self.overlayList.removeListener("overlays", self.__name)
        self.__unlistenVolume()
        ctrlpanel.ControlPanel.destroy(self)

    def __unlistenVolume(self):
        if self.__volOpts is not None:
            try:
                self.__volOpts.removeListener("volume", self.__name)
            except Exception:                          # noqa: BLE001
                pass
            self.__volOpts = None

    def __refresh(self, *a):
        if self.destroyed:
            return
        self.__unlistenVolume()
        ovl = self.displayCtx.getSelectedOverlay()
        if ovl is None:
            self.__html.SetPage("<p>No overlay selected.</p>")
            return
        try:
            opts = self.displayCtx.getOpts(ovl)
            if hasattr(opts, "volume"):
                opts.addListener("volume", self.__name, self.__refresh, overwrite=True)
                self.__volOpts = opts
        except Exception:                              # noqa: BLE001
            opts = None
        self.__html.SetPage(self.__page(ovl, opts))

    def __page(self, ovl, opts):
        path = getattr(ovl, "dataSource", None)
        sc = sidecar.load(path) if path else {}
        out = []
        qa = None
        try:
            qa = _quality_for(ovl, sc)
        except Exception:                              # noqa: BLE001: never break the panel
            import logging
            logging.getLogger(__name__).exception("quality section failed")
        self.__followCursor = qa is not None
        out.append("<h4>%s</h4>" % _esc(sc.get("description") or ovl.name))
        if path:
            out.append("<p><font size=-1>%s</font></p>" % _esc(path))
        if qa is not None and qa[2]:
            out.append("<p><i>Made in memory from %s (voxels inside the %s).</i></p>" % (
                _esc(os.path.basename(qa[0].run.file("qualityFlags") or "qualityFlags")), _esc(qa[0].inside_source)))
        elif not sc:
            out.append("<p><i>No sidecar (run hemoProvenance.py session / backfill on this session).</i></p>")
        if qa is not None:
            try:
                ijk = opts.getVoxel() if opts is not None and hasattr(opts, "getVoxel") else None
            except Exception:                          # noqa: BLE001
                ijk = None
            out.append(quality_html(qa[0], ijk, qa[1]))
        # header essentials
        try:
            shape = tuple(ovl.shape)
            pix = tuple(round(float(p), 3) for p in ovl.pixdim[:3])
            dtype = str(ovl.dtype)
            out.append("<p><b>Header</b><br>shape %s, voxel %s mm, %s</p>" % (_esc(shape), _esc(pix), _esc(dtype)))
        except Exception:                              # noqa: BLE001 (non-image overlays)
            pass
        enc = sc.get("encoding")
        if enc:
            out.append("<p><b>Stored as</b> %s, scale %s, %s = no value; mask %s</p>" % (
                _esc(enc.get("encoding")), _esc(enc.get("slope")), _esc(enc.get("noValue")),
                _esc(os.path.basename(enc.get("maskFile") or "") or "none")))
        # frames row of the current volume
        fr = sidecar.frames(sc)
        vol = getattr(opts, "volume", None) if opts is not None else None
        if fr is not None and vol is not None:
            row = fr.row(vol)
            if row:
                cells = "".join("<tr><td>%s</td><td>%s</td></tr>" % (_esc(k), _esc(v)) for k, v in row.items())
                out.append("<p><b>Volume %d</b> of %d</p><table border=0 cellpadding=1>%s</table>" % (
                    vol, len(fr), cells))
        # provenance
        if sc:
            unknown = sc.get("provenance") == "unknown"
            st = self.__status.get(path)
            stxt = _status_html(st) if st else ""
            if unknown:
                out.append("<p><b>Provenance</b> unknown (described %s)%s</p>" % (_esc(sc.get("described") or "later"),
                                                                                 stxt))
            else:
                ins = "".join("<li>%s</li>" % _esc(i.get("file")) for i in sc.get("inputs") or [])
                sets = ", ".join("%s=%s" % (_esc(k), _esc(v)) for k, v in (sc.get("settings") or {}).items())
                out.append("<p><b>Provenance</b><br>made by %s, %s, code %s%s<br>%s</p><ul>%s</ul>" % (
                    _esc(sc.get("madeBy")), _esc(sc.get("made")), _esc(sc.get("code")), stxt,
                    ("settings: " + sets) if sets else "", ins))
            if sc.get("manifest"):
                out.append("<p>manifest: %s</p>" % _esc(sc["manifest"]))
        return "".join(out)

    def __onCheck(self, ev):
        ovl = self.displayCtx.getSelectedOverlay()
        path = getattr(ovl, "dataSource", None) if ovl is not None else None
        P = provenance_module()
        if not path or P is None:
            return
        self.__check.Disable()
        self.__check.SetLabel("Checking...")

        def work():
            try:
                res = P.status(path)
            except Exception as e:                     # noqa: BLE001
                res = ("error", [str(e)])
            wx.CallAfter(done, res)

        def done(res):
            if self.destroyed:
                return
            self.__status[path] = res
            self.__check.SetLabel("Check current / stale")
            self.__check.Enable()
            self.__refresh()
        threading.Thread(target=work, daemon=True).start()


class ASEManifestPanel(ctrlpanel.ControlPanel):

    @staticmethod
    def title():
        return "Hemo manifests"

    @staticmethod
    def supportedViews():
        return _supported()

    @staticmethod
    def defaultLayout():
        return {"location": wx.RIGHT}

    def __init__(self, parent, overlayList, displayCtx, viewPanel):
        ctrlpanel.ControlPanel.__init__(self, parent, overlayList, displayCtx, viewPanel)
        self.__tree = wx.TreeCtrl(self, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.__tree, 1, wx.EXPAND)
        self.SetSizer(s)
        self.SetMinSize((320, 300))
        self.__name = "ASEManifestPanel_{}".format(id(self))
        overlayList.addListener("overlays", self.__name, self.__refresh)
        self.__refresh()

    def destroy(self):
        self.overlayList.removeListener("overlays", self.__name)
        ctrlpanel.ControlPanel.destroy(self)

    @staticmethod
    def manifests(paths):
        """The manifests named by the sidecars of paths, each once, in overlay order."""
        out = []
        for p in paths:
            if not p:
                continue
            m = sidecar.manifest_path(p)
            if m is None:                               # fit runs without sidecars: their own manifest
                run = session.fit_run_of(p)
                m = session.fit_manifest(run) if run else None
            if m and os.path.isfile(m) and m not in out:
                out.append(m)
        return out

    def __refresh(self, *a):
        if self.destroyed:
            return
        t = self.__tree
        t.DeleteAllItems()
        root = t.AddRoot("manifests")
        for m in self.manifests([getattr(o, "dataSource", None) for o in self.overlayList]):
            data = sidecar.read_json(m)
            ses = session.session_root(m)
            label = os.path.relpath(m, os.path.dirname(ses)) if ses else m
            node = t.AppendItem(root, label)
            self.__add(node, data)
            t.Expand(node)

    def __add(self, parent, v, depth=0):
        t = self.__tree
        if isinstance(v, dict):
            for k, x in v.items():
                if isinstance(x, (dict, list)) and x:
                    n = t.AppendItem(parent, "%s  (%s)" % (k, self.__summary(x)))
                    self.__add(n, x, depth + 1)
                else:
                    t.AppendItem(parent, "%s: %s" % (k, self.__short(x)))
        elif isinstance(v, list):
            if all(not isinstance(x, (dict, list)) for x in v):
                t.AppendItem(parent, self.__short(v, 400))
            else:
                for i, x in enumerate(v[:500]):
                    n = t.AppendItem(parent, "[%d]  %s" % (i, self.__summary(x)))
                    self.__add(n, x, depth + 1)

    @staticmethod
    def __summary(x):
        if isinstance(x, dict):
            for k in ("file", "name", "description"):
                if k in x and not isinstance(x[k], (dict, list)):
                    return "%s" % x[k]
            return "%d keys" % len(x)
        if isinstance(x, list):
            return "%d items" % len(x)
        return "%s" % x

    @staticmethod
    def __short(x, n=160):
        s = json.dumps(x) if not isinstance(x, str) else x
        return s if len(s) <= n else s[:n] + " ..."


class ASEFilesPanel(ctrlpanel.ControlPanel):

    @staticmethod
    def title():
        return "Hemo session files"

    @staticmethod
    def supportedViews():
        return _supported()

    @staticmethod
    def defaultLayout():
        return {"location": wx.LEFT}

    def __init__(self, parent, overlayList, displayCtx, viewPanel):
        ctrlpanel.ControlPanel.__init__(self, parent, overlayList, displayCtx, viewPanel)
        self.__label = wx.StaticText(self, label="")
        self.__tree = wx.TreeCtrl(self, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT)
        self.__btnPreset = wx.Button(self, label="Load preset...")
        self.__btnOpen = wx.Button(self, label="Open session...")
        bs = wx.BoxSizer(wx.HORIZONTAL)
        bs.Add(self.__btnOpen, 0, wx.ALL, 2)
        bs.Add(self.__btnPreset, 0, wx.ALL, 2)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.__label, 0, wx.ALL, 3)
        s.Add(self.__tree, 1, wx.EXPAND)
        s.Add(bs, 0)
        self.SetSizer(s)
        self.SetMinSize((280, 300))
        self.__session = None
        self.__paths = {}
        self.__tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.__onActivate)
        self.__btnPreset.Bind(wx.EVT_BUTTON, self.__onPreset)
        self.__btnOpen.Bind(wx.EVT_BUTTON, self.__onOpen)
        self.__name = "ASEFilesPanel_{}".format(id(self))
        displayCtx.addListener("selectedOverlay", self.__name, self.__onSelected)
        self.__onSelected()

    def destroy(self):
        self.displayCtx.removeListener("selectedOverlay", self.__name)
        ctrlpanel.ControlPanel.destroy(self)

    @property
    def sessionDir(self):
        return self.__session

    def setSession(self, s):
        self.__session = s
        self.__populate()

    def __onSelected(self, *a):
        ovl = self.displayCtx.getSelectedOverlay()
        p = getattr(ovl, "dataSource", None) if ovl is not None else None
        s = session.session_root(p) if p else None
        if s and s != self.__session:
            self.setSession(s)
        elif self.__session is None:
            self.__populate()

    SKIP = ("provenance", "sweeps")        # and the session's fit runs folder (listed run by run)

    @staticmethod
    def list_files(s):
        """(folder relative to the session, [files]) for the session top level, each session subfolder (raw,
        preproc, anat, anat_ase, motion_qc ...) and each fit run, newest first. A folder's files include those
        of its own subfolders (a fit run's maps/ model/ quality/ zshim/ ...), one level down; provenance
        folders are skipped."""
        import glob

        def niftis(d):
            return glob.glob(os.path.join(d, "*.nii")) + glob.glob(os.path.join(d, "*.nii.gz"))

        groups = []
        skip = ASEFilesPanel.SKIP + (os.path.basename(session.fits_dir(s)),)
        subs = sorted(d for d in os.listdir(s) if os.path.isdir(os.path.join(s, d))
                      and d not in skip and not d.startswith("."))
        for sub in ["."] + subs + [os.path.relpath(r, s) for r in reversed(session.fit_runs(s))]:
            d = os.path.normpath(os.path.join(s, sub))
            fs = niftis(d)
            if sub != ".":                                     # the session's own subfolders are listed apart
                for c in sorted(os.listdir(d)):
                    if os.path.isdir(os.path.join(d, c)) and c not in ASEFilesPanel.SKIP and not c.startswith("."):
                        fs += niftis(os.path.join(d, c))
            fs = sorted(fs, key=lambda f: (os.path.dirname(os.path.relpath(f, d)), os.path.basename(f)))
            if fs:
                groups.append((sub, fs))
        return groups

    def __populate(self):
        t = self.__tree
        t.DeleteAllItems()
        self.__paths = {}
        root = t.AddRoot("files")
        s = self.__session
        if not s:
            self.__label.SetLabel("No session: open one, or select a file of a session.")
            return
        self.__label.SetLabel(s)
        grey = wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
        loaded = set(os.path.realpath(o.dataSource) for o in self.overlayList if getattr(o, "dataSource", None))
        for sub, fs in self.list_files(s):
            node = t.AppendItem(root, "session folder" if sub == "." else sub)
            folder = os.path.normpath(os.path.join(s, sub))
            kids = {}                         # subfolder (maps, model ...) -> its node
            opened = [node] if sub == "." else []      # folders with a file loaded open (no run is assumed)
            for f in fs:
                parent = node
                inner = os.path.dirname(os.path.relpath(f, folder))
                if inner and inner != ".":
                    if inner not in kids:
                        kids[inner] = t.AppendItem(node, inner)
                    parent = kids[inner]
                if os.path.realpath(f) in loaded:
                    opened += [node, parent]
                ph = placeholders.placeholder_info(f)
                desc = sidecar.load(f).get("description")
                lab = os.path.basename(f)
                if ph:
                    lab += "   [not downloaded, %s]" % placeholders.human(ph[0])
                elif placeholders.is_empty_nifti(f):
                    lab += "   [empty file]"
                if desc:
                    lab += "  - " + desc
                it = t.AppendItem(parent, lab)
                self.__paths[it] = f
                if ph or placeholders.is_empty_nifti(f):
                    t.SetItemTextColour(it, grey)
            for n in dict.fromkeys(opened):            # outer first
                t.Expand(n)

    def __onActivate(self, ev):
        f = self.__paths.get(ev.GetItem())
        if not f:
            return
        if placeholders.is_empty_nifti(f):
            wx.MessageBox("%s is an empty file." % f, "Hemo session files")
            return
        if placeholders.is_placeholder(f):
            offer_download(self, [f], "Load %s?" % os.path.basename(f), lambda: self.__load(f))
            return
        self.__load(f)

    def __load(self, f):
        loader.load_files(self.overlayList, self.displayCtx, [f])
        self.__populate()

    def __onPreset(self, ev):
        from .tools import run_preset_dialog
        run_preset_dialog(self, self.overlayList, self.displayCtx, self.viewPanel.frame, self.__session)

    def __onOpen(self, ev):
        with wx.DirDialog(self, "Session folder (session_ase, or the subject folder)") as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            s = session.find_session(dlg.GetPath())
        if not s:
            wx.MessageBox("No ASE session found there (no ase_hdr.json).", "Hemo session files")
            return
        self.setSession(s)


def _download_heading(files, total):
    names = [os.path.basename(f) for f in files]
    head = names[0] if len(names) == 1 else "%s and %d more" % (names[0], len(names) - 1)
    return "Downloading %s (%s)" % (head, placeholders.human(total))


def download_then(parent, files, then):
    """Download placeholders with asepull, then call then() if it worked. The dialog shows rsync's progress
    (amount, percent, speed, time left); Cancel interrupts asepull (what arrived whole is kept)."""
    import signal
    total = sum((placeholders.placeholder_info(f) or (0, 0))[0] for f in files)
    head = _download_heading(files, total)
    dlg = wx.ProgressDialog("Download from the cluster", head + "\nConnecting...\n", maximum=100, parent=parent,
                            style=wx.PD_APP_MODAL | wx.PD_ELAPSED_TIME | wx.PD_CAN_ABORT | wx.PD_AUTO_HIDE)
    state = {"proc": None, "cancelled": False, "last": None, "result": None}

    def on_line(s):
        p = placeholders.parse_progress(s)
        if p is not None:
            state["last"] = p
            wx.CallAfter(update)

    def update():
        p = state["last"]
        if p is None or state["result"] is not None or not dlg:
            return
        cont, _ = dlg.Update(min(p["pct"], 99), head + "\n" + placeholders.progress_text(p, total))
        if not cont and not state["cancelled"]:
            cancel()

    def cancel():
        state["cancelled"] = True
        if state["proc"] is not None and state["proc"].poll() is None:
            state["proc"].send_signal(signal.SIGINT)      # asepull stops rsync and keeps the files that arrived

    def watch():                                         # Cancel before the first progress line
        if state["result"] is not None or not dlg:
            return
        if dlg.WasCancelled() and not state["cancelled"]:
            cancel()
        wx.CallLater(200, watch)

    def work():
        try:
            state["result"] = placeholders.pull_streaming(files, on_line,
                                                          started=lambda pr: state.__setitem__("proc", pr))
        except Exception as e:                           # noqa: BLE001
            state["result"] = (None, str(e))
        wx.CallAfter(done)

    def done():
        dlg.Destroy()
        rc, out = state["result"]
        still = [f for f in files if placeholders.is_placeholder(f)]
        if state["cancelled"]:
            if still:
                wx.MessageBox("Download cancelled: %d of %d file(s) not downloaded." % (len(still), len(files)),
                              "Download")
                return
        elif rc != 0 or still:
            wx.MessageBox("Download failed for %d file(s):\n%s" % (len(still) or len(files), (out or "")[-2000:]),
                          "Download")
            return
        then()
    threading.Thread(target=work, daemon=True).start()
    watch()


def offer_download(parent, files, what, then):
    """A short dialog: what the files are for, their size; Download fetches them (download_then), then
    calls then()."""
    files = [f for f in dict.fromkeys(files) if placeholders.is_placeholder(f)]
    if not files:
        then()
        return
    total = sum(placeholders.placeholder_info(f)[0] for f in files)
    names = "\n".join("  " + os.path.basename(f) for f in files[:8]) + (
        "\n  ... and %d more" % (len(files) - 8) if len(files) > 8 else "")
    with wx.MessageDialog(parent, "%s\n\n%s\n\nNot downloaded yet: %s from the cluster (asepull)." % (
            what, names, placeholders.human(total)), "Download", wx.YES_NO | wx.ICON_QUESTION) as dlg:
        dlg.SetYesNoLabels("Download", "Cancel")
        if dlg.ShowModal() != wx.ID_YES:
            return
    download_then(parent, files, then)


from .regionpanel import ASERegionsPanel  # noqa: E402,F401  (loader.open_panels finds panels here)
