"""Choosing a fit run: the list used by the Load preset dialog and, at launch, by presets that load fit
files when no run was named. Nothing is preselected: the user picks the run."""
import os

import wx

from . import session as sess


class RunList(wx.ListCtrl):
    """The fit runs of a session (newest first): date, tag, settings that tell runs apart."""

    COLS = (("Date", 120), ("Tag", 200), ("Settings", 330))

    def __init__(self, parent, session=None):
        wx.ListCtrl.__init__(self, parent, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(660, 150))
        for i, (name, w) in enumerate(self.COLS):
            self.InsertColumn(i, name, width=w)
        self.runs = []
        self.set_session(session)

    def set_session(self, session):
        self.DeleteAllItems()
        self.runs = []
        if not session:
            return
        runs = [r for r in reversed(sess.fit_runs(session)) if sess.fit_manifest(r)]
        for i, r in enumerate(runs):
            info = sess.run_info(r)
            self.InsertItem(i, info["date"] or info["name"])
            self.SetItem(i, 1, info["tag"])
            self.SetItem(i, 2, info["settings"])
            self.runs.append(r)

    def selected_run(self):
        i = self.GetFirstSelected()
        return self.runs[i] if 0 <= i < len(self.runs) else None

    def select_run(self, run):
        """Select a run by folder (for tests)."""
        for i, r in enumerate(self.runs):
            if os.path.abspath(r) == os.path.abspath(run):
                self.Select(i)
                self.Focus(i)
                return True
        return False


class RunDialog(wx.Dialog):
    """Pick the fit run a preset shows. OK stays disabled until a run is selected."""

    def __init__(self, parent, session, preset_name):
        wx.Dialog.__init__(self, parent, title="Choose the fit run",
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.list = RunList(self, session)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="%s shows one fit run of %s. Which one?"
                            % (preset_name, _session_label(session))), 0, wx.ALL, 6)
        s.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        if not self.list.runs:
            s.Add(wx.StaticText(self, label="This session has no fit runs."), 0, wx.ALL, 6)
        btns = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.ok = self.FindWindowById(wx.ID_OK)
        self.ok.Enable(False)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda ev: self.ok.Enable(True))
        self.list.Bind(wx.EVT_LIST_ITEM_DESELECTED, lambda ev: self.ok.Enable(self.list.selected_run() is not None))
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda ev: self.EndModal(wx.ID_OK))

    @property
    def run(self):
        return self.list.selected_run()


def _session_label(session):
    s = os.path.abspath(session)
    return os.path.basename(os.path.dirname(s)) if os.path.basename(s) == "session_ase" else os.path.basename(s)


def choose_run(parent, session, preset_name):
    """The run the user picks, or None (cancelled, or no runs)."""
    with RunDialog(parent, session, preset_name) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.run
