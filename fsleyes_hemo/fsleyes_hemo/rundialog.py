"""Choosing a fit run or a regional source: the lists used by the Load preset dialog and, at launch, by
presets that load fit files (or name {source}) when none was named. Nothing is preselected: the user picks."""
import os

import wx

from . import session as sess


class RunList(wx.ListCtrl):
    """The fit runs of a session (newest first): date and tag."""

    COLS = (("Date", 130), ("Tag", 300))

    def __init__(self, parent, session=None):
        wx.ListCtrl.__init__(self, parent, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(450, 150))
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
    from . import session as _session
    return _session.subject_of(session)


def choose_run(parent, session, preset_name):
    """The run the user picks, or None (cancelled, or no runs)."""
    with RunDialog(parent, session, preset_name) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.run


class SourceList(wx.ListCtrl):
    """The regional sources of a session's subject (records.source_records): name, measures, made."""

    COLS = (("Source", 90), ("Measures", 240), ("Made", 120))

    def __init__(self, parent, session=None):
        wx.ListCtrl.__init__(self, parent, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(450, 110))
        for i, (name, w) in enumerate(self.COLS):
            self.InsertColumn(i, name, width=w)
        self.sources = []
        self.set_session(session)

    def set_session(self, session):
        from . import records
        self.DeleteAllItems()
        self.sources = []
        if not session:
            return
        for i, (name, (d, m)) in enumerate(sorted(records.source_records(session).items())):
            self.InsertItem(i, name)
            self.SetItem(i, 1, ", ".join(m.get("measures") or {}))
            self.SetItem(i, 2, str(m.get("created") or "").replace("T", " ")[:16])
            self.SetItemData(i, i)
            self.sources.append(name)

    def selected_source(self):
        i = self.GetFirstSelected()
        return self.sources[i] if 0 <= i < len(self.sources) else None

    def select_source(self, name):
        """Select a source by name (for tests)."""
        if name in self.sources:
            i = self.sources.index(name)
            self.Select(i)
            self.Focus(i)
            return True
        return False


class SourceDialog(wx.Dialog):
    """Pick the regional source a preset shows. OK stays disabled until a source is selected."""

    def __init__(self, parent, session, preset_name):
        wx.Dialog.__init__(self, parent, title="Choose the regional source",
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.list = SourceList(self, session)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="%s shows one regional source of %s. Which one?"
                            % (preset_name, _session_label(session))), 0, wx.ALL, 6)
        s.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        if not self.list.sources:
            s.Add(wx.StaticText(self, label="This subject has no regional sources (hemoRegionStats)."), 0, wx.ALL, 6)
        btns = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.ok = self.FindWindowById(wx.ID_OK)
        self.ok.Enable(False)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda ev: self.ok.Enable(True))
        self.list.Bind(wx.EVT_LIST_ITEM_DESELECTED,
                       lambda ev: self.ok.Enable(self.list.selected_source() is not None))
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda ev: self.EndModal(wx.ID_OK))

    @property
    def source(self):
        return self.list.selected_source()


def choose_source(parent, session, preset_name):
    """The source the user picks, or None (cancelled, or none)."""
    with SourceDialog(parent, session, preset_name) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.source
