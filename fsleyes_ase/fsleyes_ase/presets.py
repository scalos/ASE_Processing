"""Load presets: which files of a session to open, their display overrides, and the panels to show.

A preset is a JSON file:
  {"name": "Fit review", "description": "...",
   "files": [{"pattern": "fits/latest/*_OEF.nii*", "display": {"displayRange": [0, 0.6]}},
             {"pattern": "anat_fs_brain.nii.gz", "under": true, "optional": true}, ...],
   "panels": ["ASE plot", "ASE file info"]}
Patterns are relative to the session folder (glob). "fits/latest" is the newest fit run with a manifest,
"fits/latest:<tag>" the newest run tagged <tag>. Files load in the order listed, so the first one sets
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


def list_presets():
    """{name: preset dict}, built-ins first; a user preset with a built-in's name replaces it."""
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


def expand(pattern, session, run=None, tokens=None):
    """Session-relative paths matching a pattern (sorted), with fits/latest[:tag] resolved (to run, when
    given: a particular fit run in place of the newest); a "{name}" pattern is tokens[name] (absolute)."""
    t = re.match(r"^\{(\w+)\}$", pattern)
    if t:
        f = (tokens or {}).get(t.group(1))
        return [f] if f and (os.path.isfile(f) or os.path.islink(f)) else []
    m = re.match(r"fits/latest(?::([^/]+))?/(.*)$", pattern)
    if m:
        run = run or sess.latest_run(session, m.group(1))
        if run is None:
            return []
        pattern = os.path.join(os.path.relpath(run, session), m.group(2))
    return sorted(os.path.relpath(f, session) for f in glob.glob(os.path.join(session, pattern))
                  if os.path.isfile(f) or os.path.islink(f))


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
    """(entries, missing): files to load in order, and the patterns that matched nothing (not optional)."""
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
    """A preset from the files open now (paths relative to the session; a file in the newest fit run is
    saved as fits/latest/<name>, so the preset follows new runs)."""
    latest = sess.latest_run(session)
    items = []
    for f in files:
        rel = os.path.relpath(os.path.abspath(f), session)
        if rel.startswith(".."):
            continue
        if latest and os.path.dirname(os.path.abspath(f)) == latest:
            rel = "fits/latest/" + os.path.basename(f)
        it = {"pattern": rel}
        if displays and displays.get(f):
            it["display"] = displays[f]
        items.append(it)
    return {"name": name, "description": "saved from FSLeyes", "files": items, "panels": list(panels)}
