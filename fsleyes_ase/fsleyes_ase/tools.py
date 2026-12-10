"""Tools menu entries: Load ASE preset... and Save ASE preset...."""
import os

import wx

import fsleyes.actions.base as base

from . import loader, placeholders, presets, session


def _current_session(overlayList, displayCtx):
    ovl = displayCtx.getSelectedOverlay()
    for o in ([ovl] if ovl is not None else []) + list(overlayList):
        p = getattr(o, "dataSource", None)
        s = session.session_root(p) if p else None
        if s:
            return s
    return None


class PresetDialog(wx.Dialog):
    """Session folder + preset choice (+ its description)."""

    def __init__(self, parent, sessionDir=None):
        wx.Dialog.__init__(self, parent, title="Load ASE preset",
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.presets = {k: v for k, v in presets.list_presets().items() if v.get("kind") != "group"}
        names = list(self.presets)                 # group presets open a group run (aseView.sh <run>)
        self.dir = wx.DirPickerCtrl(self, path=sessionDir or "", message="Session folder")
        self.choice = wx.Choice(self, choices=names)
        self.desc = wx.StaticText(self, label="", size=(420, 60))
        if names:
            self.choice.SetSelection(0)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="Session (session_ase, or the subject folder):"), 0, wx.ALL, 4)
        s.Add(self.dir, 0, wx.EXPAND | wx.ALL, 4)
        s.Add(wx.StaticText(self, label="Preset:"), 0, wx.ALL, 4)
        s.Add(self.choice, 0, wx.EXPAND | wx.ALL, 4)
        s.Add(self.desc, 1, wx.EXPAND | wx.ALL, 4)
        s.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 4)
        self.SetSizerAndFit(s)
        self.choice.Bind(wx.EVT_CHOICE, self.__onChoice)
        self.__onChoice()

    def __onChoice(self, ev=None):
        n = self.choice.GetStringSelection()
        self.desc.SetLabel((self.presets.get(n) or {}).get("description", ""))
        self.desc.Wrap(420)

    @property
    def presetName(self):
        return self.choice.GetStringSelection()

    @property
    def sessionDir(self):
        return self.dir.GetPath()


def run_preset_dialog(parent, overlayList, displayCtx, frame, sessionDir=None):
    """Ask for a session and preset, offer to download what is missing, load, open the panels."""
    with PresetDialog(parent, sessionDir or _current_session(overlayList, displayCtx)) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        name, picked = dlg.presetName, dlg.sessionDir
    s = session.find_session(picked) if picked else None
    if not s:
        wx.MessageBox("No ASE session found in %s (no ase_hdr.json)." % picked, "Load ASE preset")
        return
    p = presets.get(name)
    entries, missing = presets.resolve(p, s)
    msgs = []
    if missing:
        msgs.append("Nothing matches: " + ", ".join(missing))
    ph = [e.path for e in entries if placeholders.is_placeholder(e.path)]

    def finish():
        still = [e for e in entries if placeholders.is_placeholder(e.path)]
        if still:
            msgs.append("Left out (not downloaded): " + ", ".join(os.path.basename(e.path) for e in still))
        loader.show_plugins()
        loader.clear_overlays(overlayList)       # a preset replaces what is open
        loader.load_files(overlayList, displayCtx, entries)
        loader.open_panels(frame, p.get("panels") or [])
        if msgs:
            wx.MessageBox("\n".join(msgs), "Load ASE preset")

    if ph:
        total = sum(placeholders.placeholder_info(f)[0] for f in ph)
        a = wx.MessageBox("%d file(s) of this preset are not downloaded yet (%s):\n%s\n\nDownload them now "
                          "with asepull? (No loads the rest.)"
                          % (len(ph), placeholders.human(total), "\n".join(os.path.basename(f) for f in ph)),
                          "Load ASE preset", wx.YES_NO | wx.CANCEL)
        if a == wx.CANCEL:
            return
        if a == wx.YES:
            from .panels import download_then
            download_then(parent, ph, finish)
            return
    finish()


class LoadPresetAction(base.Action):

    @staticmethod
    def title():
        return "Load ASE preset..."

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
        return "Save ASE preset..."

    def __init__(self, overlayList, displayCtx, frame):
        base.Action.__init__(self, overlayList, displayCtx, self.__run)
        self.__frame = frame

    def __run(self):
        s = _current_session(self.overlayList, self.displayCtx)
        if not s:
            wx.MessageBox("None of the open files belongs to an ASE session.", "Save ASE preset")
            return
        with wx.TextEntryDialog(self.__frame, "Preset name:", "Save ASE preset") as dlg:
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
        wx.MessageBox("Saved %s" % f, "Save ASE preset")
