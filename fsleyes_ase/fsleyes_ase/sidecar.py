"""Per-file sidecars and directory manifests, as written by lib/aseSidecars.py.

The sidecar of <dir>/<name>.nii[.gz] is <dir>/provenance/<name>.json: the provenance record plus
description, manifest, frames, display (and encoding for aseSorted). The viewer reads it and nothing
else about the file's meaning: no rules based on file names live here.
"""
import json
import os
import re

RECORD_DIR = "provenance"
NIFTI_RE = re.compile(r"\.nii(\.gz)?$")


def stem(path):
    b = os.path.basename(path)
    for ext in (".nii.gz", ".nii", ".gz"):
        if b.endswith(ext):
            return b[:-len(ext)]
    return os.path.splitext(b)[0]


def sidecar_path(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), RECORD_DIR, stem(path) + ".json")


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load(path):
    """The sidecar of an image (dict), or {} if it has none."""
    return read_json(sidecar_path(path)) or {}


def manifest_path(path, sc=None):
    """The directory manifest the file's sidecar names, as a path here (None if it names none).
    Sidecars hold absolute paths of the machine that wrote them (since 2026-12-14; relative before):
    one that does not exist here is looked up in the asesync mirror holding path."""
    sc = load(path) if sc is None else sc
    m = sc.get("manifest")
    if not m:
        return None
    here = os.path.dirname(os.path.abspath(path))
    if not os.path.isabs(m):
        return os.path.normpath(os.path.join(here, m))
    if os.path.exists(m):
        return m
    from .regions import resolve_recorded               # here: sidecar itself needs only the standard library
    return resolve_recorded(m, here) or m


def is_fit_manifest(man):
    return isinstance(man, dict) and "taus_full" in man and "paths" in man


class Frames(object):
    """A sidecar frames table: fields, rows (one per volume), optional axis {field, unit}."""

    def __init__(self, table):
        self.fields = list(table.get("fields") or [])
        self.rows = [list(r) for r in table.get("rows") or []]
        self.axis = table.get("axis") or None

    def __len__(self):
        return len(self.rows)

    def column(self, name):
        if name not in self.fields:
            return None
        i = self.fields.index(name)
        return [r[i] if i < len(r) else None for r in self.rows]

    def row(self, k):
        """{field: value} of volume k (None if out of range)."""
        if k is None or k < 0 or k >= len(self.rows):
            return None
        return dict(zip(self.fields, self.rows[k]))

    @property
    def axis_field(self):
        return (self.axis or {}).get("field")

    @property
    def axis_unit(self):
        return (self.axis or {}).get("unit")


def frames(sc):
    t = sc.get("frames") if sc else None
    return Frames(t) if t else None


FIT_GROUPS = ("maps", "model", "quality", "zshim", "tables")   # a fit run's folders since 2026-12-14


def _candidates(path, base):
    """Where a recorded file may be here: the path itself (relative ones from base), then by its name in
    base and in base's group folders (a run copied, mirrored or moved: its recorded paths are another
    machine's)."""
    out = [path if os.path.isabs(path) or base is None else os.path.join(base, path)]
    if base:
        name = os.path.basename(path)
        out += [os.path.join(base, name)] + [os.path.join(base, g, name) for g in FIT_GROUPS]
    return out


def resolve_nifti(path, base=None):
    """A path as it exists here: relative to base, with .nii / .nii.gz / no extension (fit runs before
    2026-12-08 stored paths without one), or the same file name inside base or one of its group folders."""
    if not path:
        return None
    for c in _candidates(path, base):
        b = NIFTI_RE.sub("", c)
        for x in (c, b + ".nii.gz", b + ".nii"):
            if os.path.isfile(x):
                return x
    return None


def resolve_file(path, base=None):
    """Any file (CSV, ...) by its recorded path, or by its name inside base or one of its group folders."""
    if not path:
        return None
    for c in _candidates(path, base):
        if os.path.isfile(c):
            return c
    return None
    for c in ([path] if os.path.isabs(path) else []) + ([os.path.join(base, path),
                                                         os.path.join(base, os.path.basename(path))] if base else []):
        if os.path.isfile(c):
            return c
    return None
