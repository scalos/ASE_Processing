"""Tools menu entries: Load hemo preset... and Save hemo preset...."""
import os

import wx

import fsleyes.actions.base as base

from . import loader, placeholders, presets, session


def _current_session(overlayList, displayCtx):
    """The session or group statistics run of the selected overlay (else of any overlay), or None."""
    from . import regions
    ovl = displayCtx.getSelectedOverlay()
    for o in ([ovl] if ovl is not None else []) + list(overlayList):
        p = getattr(o, "dataSource", None)
        if not p:
            continue
        g = regions.find_group_dir(p)
        if g:
            return g
        s = session.session_root(p)
        if s:
            return s
    return None


def folder_kind(path):
    """("group", group run folder), ("session", session folder) or (None, None)."""
    from . import regions
    if not path:
        return None, None
    g = regions.find_group_dir(path)
    if g:
        return "group", g
    s = session.find_session(path)
    if s:
        return "session", s
    return None, None


class PresetDialog(wx.Dialog):
    """Folder (a session, or a group statistics run) + preset choice (+ its description) + the fit run,
    shown only for presets that load fit files, and the regional source, shown only for presets that show
    one (nothing preselected: OK is disabled until each list shown has a choice). The presets offered follow the folder: group presets for a group run, the others for a
    session."""

    def __init__(self, parent, folder=None):
        wx.Dialog.__init__(self, parent, title="Load hemo preset",
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.allPresets = presets.list_presets()
        self.presets = {}
        self.dir = wx.DirPickerCtrl(self, path=folder or "", message="Session or group statistics run")
        self.kindLabel = wx.StaticText(self, label="")
        self.choice = wx.Choice(self, choices=[])
        self.desc = wx.StaticText(self, label="", size=(440, 60))
        from .rundialog import RunList, SourceList
        self.runLabel = wx.StaticText(self, label="Fit run (this preset requires one; choose from below):")
        self.runs = RunList(self)
        self.sourceLabel = wx.StaticText(self, label="Regional source (this preset shows one; choose from below):")
        self.sources = SourceList(self)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="Folder: a session (session_ase, or the subject folder), or a group "
                                        "statistics run (group_stats/<run>):"), 0, wx.ALL, 4)
        s.Add(self.dir, 0, wx.EXPAND | wx.ALL, 4)
        s.Add(self.kindLabel, 0, wx.LEFT | wx.RIGHT, 6)
        s.Add(wx.StaticText(self, label="Preset:"), 0, wx.ALL, 4)
        s.Add(self.choice, 0, wx.EXPAND | wx.ALL, 4)
        s.Add(self.desc, 0, wx.EXPAND | wx.ALL, 4)
        s.Add(self.runLabel, 0, wx.ALL, 4)
        s.Add(self.runs, 1, wx.EXPAND | wx.ALL, 4)
        s.Add(self.sourceLabel, 0, wx.ALL, 4)
        s.Add(self.sources, 1, wx.EXPAND | wx.ALL, 4)
        s.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 4)
        self.SetSizer(s)
        self.ok = self.FindWindowById(wx.ID_OK)
        self.choice.Bind(wx.EVT_CHOICE, self.__onChoice)
        self.dir.Bind(wx.EVT_DIRPICKER_CHANGED, self.__onDir)
        self.runs.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda ev: self.__update())
        self.runs.Bind(wx.EVT_LIST_ITEM_DESELECTED, lambda ev: self.__update())
        self.sources.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda ev: self.__update())
        self.sources.Bind(wx.EVT_LIST_ITEM_DESELECTED, lambda ev: self.__update())
        self.__onDir()

    @property
    def kind(self):
        return folder_kind(self.dir.GetPath())[0]

    @property
    def folder(self):
        return folder_kind(self.dir.GetPath())[1]

    def setFolder(self, path):
        self.dir.SetPath(path)
        self.__onDir()

    def __onDir(self, ev=None):
        kind, f = folder_kind(self.dir.GetPath())
        self.kindLabel.SetLabel({"group": "Group statistics run %s" % os.path.basename(f or ""),
                                 "session": "Session %s" % (f or "")}.get(kind, "No session or group statistics "
                                                                                  "run here yet"))
        want = "group" if kind == "group" else "session"
        self.presets = {k: v for k, v in self.allPresets.items()
                        if (v.get("kind") == "group") == (want == "group")}
        keep = self.choice.GetStringSelection()
        names = list(self.presets)
        self.choice.SetItems(names)
        if names:
            self.choice.SetSelection(names.index(keep) if keep in names else 0)
        self.runs.set_session(f if kind == "session" else None)
        self.sources.set_session(f if kind == "session" else None)
        self.__onChoice()

    @property
    def needsRun(self):
        return self.kind == "session" and presets.needs_run(self.presets.get(self.presetName))

    @property
    def needsSource(self):
        return self.kind == "session" and presets.needs_source(self.presets.get(self.presetName))

    def __update(self, force=False):
        need, needS = self.needsRun, self.needsSource
        if force or self.runLabel.IsShown() != need or self.sourceLabel.IsShown() != needS:
            self.runLabel.Show(need)
            self.runs.Show(need)
            self.sourceLabel.Show(needS)
            self.sources.Show(needS)
            self.Layout()
            self.Fit()
        if self.ok is not None:
            self.ok.Enable(self.kind is not None and bool(self.presetName)
                           and (not need or self.runs.selected_run() is not None)
                           and (not needS or self.sources.selected_source() is not None))

    def __onChoice(self, ev=None):
        n = self.choice.GetStringSelection()
        self.desc.SetLabel((self.presets.get(n) or {}).get("description", ""))
        self.desc.Wrap(440)
        self.__update(force=True)

    @property
    def runDir(self):
        return self.runs.selected_run() if self.needsRun else None

    @property
    def sourceName(self):
        return self.sources.selected_source() if self.needsSource else None

    @property
    def presetName(self):
        return self.choice.GetStringSelection()

    @property
    def sessionDir(self):
        return self.dir.GetPath()


def run_preset_dialog(parent, overlayList, displayCtx, frame, sessionDir=None):
    """Ask for a folder (session or group statistics run) and a preset, offer to download what is missing,
    then replace what is open with it and open its panels."""
    with PresetDialog(parent, sessionDir or _current_session(overlayList, displayCtx)) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        name, kind, folder, run, source = dlg.presetName, dlg.kind, dlg.folder, dlg.runDir, dlg.sourceName
    if kind == "group":
        return _load_group(parent, overlayList, displayCtx, frame, folder, name)
    s = folder
    if not s:
        wx.MessageBox("No ASE session or group statistics run found in %s." % dlg.sessionDir, "Load hemo preset")
        return
    p = presets.get(name)
    if presets.needs_run(p) and (not run or os.path.dirname(os.path.dirname(os.path.abspath(run)))
                                 != os.path.abspath(s)):
        wx.MessageBox("%s shows one fit run: choose it in the list." % name, "Load hemo preset")
        return
    if presets.needs_source(p) and not source:
        wx.MessageBox("%s shows one regional source: choose it in the list." % name, "Load hemo preset")
        return
    entries, missing = presets.resolve(p, s, run, tokens=loader.source_tokens(source))
    msgs = []
    if missing:
        msgs.append("Nothing matches: " + ", ".join(missing))
    ph = [e.path for e in entries if placeholders.is_placeholder(e.path)]
    ph += [f for f in loader.viewer_files(run, entries) if f not in ph]

    def finish():
        still = [e for e in entries if placeholders.is_placeholder(e.path)]
        if still:
            msgs.append("Left out (not downloaded): " + ", ".join(os.path.basename(e.path) for e in still))
        loader.show_plugins()
        loader.clear_overlays(overlayList)       # a preset replaces what is open
        loader.load_files(overlayList, displayCtx, entries)
        loader.open_panels(frame, p.get("panels") or [])
        loader.set_files_session(frame, s, force=True)
        if msgs:
            wx.MessageBox("\n".join(msgs), "Load hemo preset")

    _offer_download(parent, ph, finish)


def _offer_download(parent, ph, finish):
    """Ask to download the placeholders ph (Yes: asepull, then finish; No: finish without them)."""
    if ph:
        total = sum(placeholders.placeholder_info(f)[0] for f in ph)
        names = [os.path.basename(f) for f in ph]
        listed = "\n".join(names[:12]) + ("\n... and %d more" % (len(names) - 12) if len(names) > 12 else "")
        a = wx.MessageBox("%d file(s) of this preset are not downloaded yet (%s), with those the viewer reads "
                          "for the plot, the quality bits and the regions:\n%s\n\nDownload them now with "
                          "asepull? (No loads the rest.)" % (len(ph), placeholders.human(total), listed),
                          "Load hemo preset", wx.YES_NO | wx.CANCEL)
        if a == wx.CANCEL:
            return
        if a == wx.YES:
            from .panels import download_then
            download_then(parent, ph, finish)
            return
    finish()


def _load_group(parent, overlayList, displayCtx, frame, g, name):
    """Load preset for a group statistics run: replaces what is open with the painted maps."""
    from . import regions
    small = [regions.group_file(g, f) for f in (regions.GROUP_TABLE, regions.PAINT_MANIFEST)]
    small = [f for f in small if f]
    if any(placeholders.is_placeholder(f) for f in small):        # a few kB: needed to know the files
        placeholders.pull([f for f in small if placeholders.is_placeholder(f)])
    try:
        grp = regions.GroupRun(g)
    except ValueError as e:
        wx.MessageBox(str(e), "Load hemo preset")
        return
    entries, _ = presets.resolve(presets.get(name), g, tokens=loader.group_tokens(grp))
    files = [e.path for e in entries] + [v for e in entries for k, v in (e.display or {}).items()
                                         if k == "lutFile" and isinstance(v, str)] + [grp.file("regions") or ""]
    ph = sorted(set(f for f in files if f and placeholders.is_placeholder(f)))

    def finish():
        loader.clear_overlays(overlayList)
        loader.open_group(frame, overlayList, displayCtx, g, name, download=False)

    _offer_download(parent, ph, finish)


class LoadPresetAction(base.Action):

    @staticmethod
    def title():
        return "Load hemo preset..."

    def __init__(self, overlayList, displayCtx, frame):
        base.Action.__init__(self, overlayList, displayCtx, self.__run)
        self.__frame = frame

    def __run(self):
        run_preset_dialog(self.__frame, self.overlayList, self.displayCtx, self.__frame)


def _display_of(displayCtx, ovl):
    """The display settings worth keeping in a preset."""
    d = {}
    try:
        display = displayCtx.getDisplay(ovl)
        opts = displayCtx.getOpts(ovl)
        d["overlayType"] = display.overlayType
        if display.alpha != 100:
            d["alpha"] = display.alpha
        if hasattr(opts, "cmap") and getattr(opts.cmap, "name", None):
            d["cmap"] = opts.cmap.name
        if hasattr(opts, "displayRange"):
            d["displayRange"] = [float(opts.displayRange.xlo), float(opts.displayRange.xhi)]
        if hasattr(opts, "lut") and getattr(opts.lut, "key", None):
            d["lut"] = opts.lut.key
    except Exception:                                  # noqa: BLE001
        pass
    return d


class SavePresetAction(base.Action):

    @staticmethod
    def title():
        return "Save hemo preset..."

    def __init__(self, overlayList, displayCtx, frame):
        base.Action.__init__(self, overlayList, displayCtx, self.__run)
        self.__frame = frame

    def __run(self):
        s = _current_session(self.overlayList, self.displayCtx)
        if not s:
            wx.MessageBox("None of the open files belongs to an ASE session.", "Save hemo preset")
            return
        with wx.TextEntryDialog(self.__frame, "Preset name:", "Save hemo preset") as dlg:
            if dlg.ShowModal() != wx.ID_OK or not dlg.GetValue().strip():
                return
            name = dlg.GetValue().strip()
        # bottom of the display order first (as drawn, also after reordering in the overlay list panel),
        # as presets load in order (first = bottom)
        files, displays = [], {}
        for o in self.displayCtx.getOrderedOverlays():
            p = getattr(o, "dataSource", None)
            if not p:
                continue
            files.append(p)
            displays[p] = _display_of(self.displayCtx, o)
        from . import panels as P
        from .view import ASEPlotView
        names = []
        if any(isinstance(v, ASEPlotView) for v in self.__frame.viewPanels):
            names.append(loader.PLOT_VIEW)
        for v in self.__frame.viewPanels:
            for title, cls in loader.CONTROL_NAMES.items():
                c = getattr(P, cls)
                if hasattr(v, "isPanelOpen") and v.isPanelOpen(c) and title not in names:
                    names.append(title)
        p = presets.from_loaded(name, s, files, names, displays)
        f = presets.save(p)
        wx.MessageBox("Saved %s" % f, "Save hemo preset")
