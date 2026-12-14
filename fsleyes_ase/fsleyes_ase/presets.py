"""Load presets: which files of a session to open, their display overrides, and the panels to show.

A preset is a JSON file:
  {"name": "Fit review", "description": "...",
   "files": [{"pattern": "fits/{run}/*_OEF.nii*", "display": {"displayRange": [0, 0.6]}},
             {"pattern": "anat_fs_brain.nii.gz", "under": true, "optional": true}, ...],
   "panels": ["ASE plot", "ASE file info"]}
Patterns are relative to the session folder (glob). "fits/{run}" is the fit run the user chose: a preset
with such a pattern needs a run (needs_run), and nothing picks one for the user (the Load preset dialog
lists the runs, nothing selected; the launcher asks, or takes --run or a fit run folder). The old
"fits/latest" and "fits/latest:<tag>" (saved presets) are read the same way. Files load in the order listed, so the first one sets
FSLeyes' display space: presets list an ASE-grid file first, which keeps the maps on their own grid.
"under": true moves a file below the others after loading (an anatomy under the maps).
"bits": true on a qualityFlags file adds one mask overlay per quality bit (and one for any bit), made in
memory (quality.py). "display": {"visible": false} loads a file hidden (its eye toggle off).
Built-in presets ship in fsleyes_ase/presets/; user presets are saved to ~/.config/ase_fsleyes/presets/.

A group preset ("kind": "group") opens a group statistics run (aseView.sh <group_stats run>): patterns are
relative to the run folder, and "{background}", "{regions}", "{regionLut}" (as a pattern or in a display
value) stand for the files its painted_manifest.json names. "clipBy": [from, to] in a display clips the map
by its sibling file (the name with from replaced by to: a t-map by its p-map), with "clippingRange".
"""
import glob
import json
import os
import re

from . import session as sess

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


RUN_PATTERN = re.compile(r"^fits/(?:\{run\}|latest(?::[^/]+)?)/(.*)$")


class NeedsRun(ValueError):
    """A preset with fit files was resolved without a fit run."""


def needs_run(preset):
    """True if the preset loads files of a fit run (the user must choose which)."""
    for item in (preset or {}).get("files", []):
        pat = item if isinstance(item, str) else item.get("pattern", "")
        if RUN_PATTERN.match(pat):
            return True
    return False


def expand(pattern, session, run=None, tokens=None):
    """Session-relative paths matching a pattern (sorted), with fits/{run} (also the old fits/latest[:tag])
    resolved to run, the chosen fit run folder (nothing without one); a "{name}" pattern is tokens[name]
    (absolute)."""
    t = re.match(r"^\{(\w+)\}$", pattern)
    if t:
        f = (tokens or {}).get(t.group(1))
        return [f] if f and (os.path.isfile(f) or os.path.islink(f)) else []
    m = RUN_PATTERN.match(pattern)
    if m:
        if run is None:
            return []
        pattern = os.path.join(os.path.relpath(run, session), m.group(1))
    found = sorted(os.path.relpath(f, session) for f in glob.glob(os.path.join(session, pattern))
                   if os.path.isfile(f) or os.path.islink(f))
    if not found and m:
        # fit runs since 2026-12-14 keep their files in group folders (maps/, model/, quality/, zshim/,
        # tables/): fits/{run}/<name> also matches fits/{run}/<group>/<name> (not provenance records)
        found = sorted(r for r in (os.path.relpath(f, session)
                                   for f in glob.glob(os.path.join(run, "*", m.group(1)))
                                   if os.path.isfile(f) or os.path.islink(f))
                       if os.path.basename(os.path.dirname(r)) != "provenance")
    if not found and not m:
        # session files sit in subfolders (raw/, preproc/, anat/, anat_ase/ ...) since the 2026-12 layout:
        # a pattern without its folder also matches one level down (not fit runs or provenance records)
        found = sorted(r for r in (os.path.relpath(f, session) for f in glob.glob(os.path.join(session, "*", pattern))
                                   if os.path.isfile(f) or os.path.islink(f))
                       if r.split(os.sep)[0] not in SKIP_DIRS)
    return found


SKIP_DIRS = ("fits", "provenance", "sweeps")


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
    """(entries, missing): files to load in order, and the patterns that matched nothing (not optional).
    Raises NeedsRun for a preset with fit files and no run."""
    if run is None and needs_run(preset):
        raise NeedsRun("preset %s loads fit files: choose a fit run" % preset.get("name", ""))
    entries, missing, seen = [], [], set()
    for item in preset.get("files", []):
        if isinstance(item, str):
            item = {"pattern": item}
        hits = expand(item["pattern"], session, run, tokens)
        if not hits and not item.get("optional"):
            missing.append(item["pattern"])
        for rel in hits:
            full = os.path.join(session, rel)
            if full in seen:
                continue
            seen.add(full)
            disp = {k: _fill(v, tokens) for k, v in (item.get("display") or {}).items()}
            cb = disp.pop("clipBy", None)
            if cb and len(cb) == 2:
                d, b = os.path.split(full)
                if b.endswith(cb[0]):
                    disp["clipImage"] = os.path.join(d, b[:-len(cb[0])] + cb[1])
            entries.append(Entry(full, disp, bool(item.get("under")), item["pattern"], bool(item.get("bits"))))
    return entries, missing


def from_loaded(name, session, files, panels, displays=None):
    """A preset from the files open now (paths relative to the session; a file of a fit run is saved as
    fits/{run}/<name>, so loading the preset asks which run)."""
    items = []
    for f in files:
        rel = os.path.relpath(os.path.abspath(f), session)
        if rel.startswith(".."):
            continue
        parts = rel.split(os.sep)
        if len(parts) == 3 and parts[0] == "fits" and sess.fit_manifest(os.path.join(session, "fits", parts[1])):
            rel = "fits/{run}/" + parts[2]
        it = {"pattern": rel}
        if displays and displays.get(f):
            it["display"] = displays[f]
        items.append(it)
    return {"name": name, "description": "saved from FSLeyes", "files": items, "panels": list(panels)}
