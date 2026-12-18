"""Load presets: which files of a session to open, their display overrides, and the panels to show.

A preset is a JSON file:
  {"name": "Fit review", "description": "...",
   "files": [{"key": "fit:OEF", "display": {"displayRange": [0, 0.6]}},
             {"key": "session:baseName", "under": true, "optional": true},
             {"key": "session:aseProcName", "echo": 1}, ...],
   "panels": ["ASE plot", "Hemo file info"]}
Files are named by their records (records.py): "session:<setting>" (the session manifest's names; "echo",
"select"), "motion_qc:<name glob>", "fit:<manifest key glob>" (the fit run the user chose) and, in group
presets, "painted:<column glob>". Nothing is searched for on disk: a key the records do not hold matches
nothing, and the preset reports it missing (unless "optional"). A "pattern" item (a glob relative to the
session or group run folder) is for files no record names; "{name}" as a pattern or in a display value
stands for a token (group runs: {background}, {regions}, {regionLut} from painted_manifest.json).

A preset with fit: keys needs a run (needs_run), and nothing picks one for the user (the Load preset
dialog lists the runs, nothing selected; the launcher asks, or takes --run or a fit run folder). Files load
in the order listed, so the first one sets FSLeyes' display space: presets list an ASE-grid file first,
which keeps the maps on their own grid. "under": true moves a file below the others after loading (an
anatomy under the maps). "bits": true on a qualityFlags file adds one mask overlay per quality bit (and one
for any bit), made in memory (quality.py). "display": {"visible": false} loads a file hidden (its eye toggle
off). "clipBy": [from, to] in a display clips the map by its sibling file (the name with from replaced by
to: a t-map by its p-map), with "clippingRange".
Built-in presets ship in fsleyes_hemo/presets/; user presets are saved to ~/.config/ase_fsleyes/presets/.
A group preset ("kind": "group") opens a group statistics run (hemoView.sh <group_stats run>).
"""
import glob
import json
import os
import re

from . import records

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")
USER_DIR = os.path.expanduser(os.environ.get("ASE_FSLEYES_PRESETS", "~/.config/ase_fsleyes/presets"))


def _slug(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("_").lower() or "preset"


FIRST = "Layout"            # the initial setup: listed first


def list_presets():
    """{name: preset dict}, Layout first, then built-ins, then user presets; a user preset with a
    built-in's name replaces it."""
    out = {}
    for d, origin in ((BUILTIN_DIR, "built-in"), (USER_DIR, "user")):
        for f in sorted(glob.glob(os.path.join(d, "*.json"))):
            try:
                with open(f) as fh:
                    p = json.load(fh)
            except (OSError, ValueError):
                continue
            p["_file"] = f
            p["_origin"] = origin
            out[p.get("name") or os.path.splitext(os.path.basename(f))[0]] = p
    if FIRST in out:
        out = dict([(FIRST, out[FIRST])] + [(k, v) for k, v in out.items() if k != FIRST])
    return out


def get(name):
    ps = list_presets()
    if name in ps:
        return ps[name]
    for k, p in ps.items():                       # also by file name / slug
        if _slug(k) == _slug(name) or os.path.splitext(os.path.basename(p["_file"]))[0] == name:
            return p
    raise KeyError("no preset named %r (have: %s)" % (name, ", ".join(ps)))


def save(preset, name=None):
    """Write a user preset; returns its path."""
    p = {k: v for k, v in preset.items() if not k.startswith("_")}
    if name:
        p["name"] = name
    os.makedirs(USER_DIR, exist_ok=True)
    f = os.path.join(USER_DIR, _slug(p["name"]) + ".json")
    with open(f, "w") as fh:
        json.dump(p, fh, indent=2)
        fh.write("\n")
    return f


class NeedsRun(ValueError):
    """A preset with fit files was resolved without a fit run."""


def _items(preset):
    return [({"pattern": it} if isinstance(it, str) else it) for it in (preset or {}).get("files", [])]


def label(item):
    """How an item is named in messages: its key, or its pattern."""
    return item.get("key") or item.get("pattern", "")


def needs_run(preset):
    """True if the preset loads files of a fit run (the user must choose which)."""
    return any(records.split_key(it.get("key", ""))[0] == "fit" for it in _items(preset))


def needs_source(preset):
    """True if the preset shows one regional source (a key naming {source}): the user must choose which."""
    return any("{source}" in it.get("key", "") for it in _items(preset))


def expand(item, folder, run=None, tokens=None):
    """Absolute paths an item names, in order: a record key through the records, a "{name}" pattern as
    tokens[name], another pattern as a glob relative to folder (exactly there: no search elsewhere)."""
    if item.get("key"):
        key = _fill(item["key"], tokens)
        if re.search(r"\{\w+\}", key):                 # a token this folder has no value for: nothing
            return []
        return records.resolve(dict(item, key=key), folder, run)
    pattern = item.get("pattern", "")
    t = re.match(r"^\{(\w+)\}$", pattern)
    if t:
        f = (tokens or {}).get(t.group(1))
        return [f] if f and (os.path.isfile(f) or os.path.islink(f)) else []
    return sorted(f for f in glob.glob(os.path.join(folder, pattern)) if os.path.isfile(f) or os.path.islink(f))


class Entry(object):
    def __init__(self, path, display=None, under=False, source=None, bits=False):
        self.path = path
        self.display = display or {}
        self.under = under
        self.source = source
        self.bits = bits              # a qualityFlags file: also one mask overlay per quality bit


def _fill(v, tokens):
    if isinstance(v, str) and tokens:
        return re.sub(r"\{(\w+)\}", lambda m: tokens.get(m.group(1), m.group(0)), v)
    return v


def resolve(preset, session, run=None, tokens=None):
    """(entries, missing): files to load in order, and the items that matched nothing (not optional), by
    key or pattern. Raises NeedsRun for a preset with fit files and no run."""
    if run is None and needs_run(preset):
        raise NeedsRun("preset %s loads fit files: choose a fit run" % preset.get("name", ""))
    entries, missing, seen = [], [], set()
    for item in _items(preset):
        hits = expand(item, session, run, tokens)
        if not hits and not item.get("optional"):
            missing.append(label(item))
        for i, full in enumerate(hits):
            full = os.path.abspath(full)
            if full in seen:
                continue
            seen.add(full)
            disp = {k: _fill(v, tokens) for k, v in (item.get("display") or {}).items()}
            if i == 0:                                  # "displayFirst": the first match differs (shown)
                disp.update({k: _fill(v, tokens) for k, v in (item.get("displayFirst") or {}).items()})
            cb = disp.pop("clipBy", None)
            if cb and len(cb) == 2:
                d, b = os.path.split(full)
                if b.endswith(cb[0]):
                    disp["clipImage"] = os.path.join(d, b[:-len(cb[0])] + cb[1])
            entries.append(Entry(full, disp, bool(item.get("under")), label(item), bool(item.get("bits"))))
    return entries, missing


def from_loaded(name, session, files, panels, displays=None):
    """A preset from the files open now: each by its record key when a record names it (a fit run's file
    as fit:<key>, so loading the preset asks which run), else by its path relative to the session."""
    items = []
    for f in files:
        it = records.key_of(session, f)
        if it is None:
            rel = os.path.relpath(os.path.abspath(f), session)
            if rel.startswith(".."):
                continue
            it = {"pattern": rel}
        if displays and displays.get(f):
            it["display"] = displays[f]
        items.append(it)
    return {"name": name, "description": "saved from FSLeyes", "files": items, "panels": list(panels)}
