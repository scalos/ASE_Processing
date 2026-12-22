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


def relocate(path, folder):
    """A path a record holds, as a path here: the path itself if it exists; a relative one from folder; an
    absolute one recorded on another machine (the cluster), at the same place inside folder: the part of the
    path after folder's own name (a run or session copied or mirrored keeps its inside layout). Nothing is
    found by searching or by file name alone."""
    if not path:
        return None
    if not os.path.isabs(path):
        return os.path.join(folder, path) if folder else path
    if os.path.lexists(path) or not folder:
        return path
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    name = os.path.basename(os.path.normpath(folder))
    if name in parts:
        return os.path.join(folder, *parts[len(parts) - parts[::-1].index(name):])
    return path


def resolve_nifti(path, base=None):
    """A recorded NIfTI as it exists here (relocate: inside the run folder base), with .nii / .nii.gz / no
    extension (fit runs before 2026-12-08 recorded paths without one); None if it is not there."""
    c = relocate(path, base)
    if not c:
        return None
    b = NIFTI_RE.sub("", c)
    for x in (c, b + ".nii.gz", b + ".nii"):
        if os.path.isfile(x):
            return x
    return None


def resolve_file(path, base=None):
    """Any recorded file (CSV, ...) as it exists here (relocate), or None."""
    c = relocate(path, base)
    return c if c and os.path.isfile(c) else None
    for c in ([path] if os.path.isabs(path) else []) + ([os.path.join(base, path),
                                                         os.path.join(base, os.path.basename(path))] if base else []):
        if os.path.isfile(c):
            return c
    return None
