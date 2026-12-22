"""Regions for the Regions panel, without wx: readable names and search, a group statistics run
(hemoGroupStats.sh output painted by hemoPaintStats.sh) and a subject's fit run, each giving its region list,
the row of numbers per region, the details of one region and where it lies.

A group run is a folder with group_ROI_Stats.csv; painting adds painted_manifest.json, the painted maps,
painted_regions.nii.gz (the regions actually painted, by LUT code) and painted_regions.lut. A subject's
regions come from its fit run: the ROI table (_ROI_Stats.csv) and the ROI membership (_roiMembership).
"""
import csv
import json
import os
import re

import numpy as np

from . import placeholders, quality

GROUP_TABLE = "group_ROI_Stats.csv"
PAINT_MANIFEST = "painted_manifest.json"
GROUP_LONG = "group_ROI_long.csv"        # one row per subject, region and summary (hemoGroupStats.sh)
GROUP_MANIFEST = "group_manifest.json"
# a group run keeps its tables in tables/ and the painting in painted/, as its group_manifest.json records
# (runs since 2026-12-14; older flat runs are not read: run the group statistics again)

# ------------------------------------------------------------------ names
_PARTS = sorted("""caudal rostral anterior posterior isthmus cingulate superior inferior middle frontal temporal
parietal occipital lateral medial orbitofrontal pars opercularis orbitalis triangularis pericalcarine postcentral
precentral paracentral precuneus cuneus lingual fusiform parahippocampal entorhinal insula transverse supramarginal
pole frontalpole temporalpole""".split(), key=len, reverse=True)
_WHOLE = {"bankssts": "banks of STS", "frontalpole": "frontal pole", "temporalpole": "temporal pole",
          "Thalamus-Proper": "thalamus", "VentralDC": "ventral DC", "UnsegmentedWhiteMatter": "unsegmented WM",
          "Inf-Lat-Vent": "inferior lateral ventricle"}


def _split_words(w):
    """'caudalanteriorcingulate' -> 'caudal anterior cingulate' (Desikan names); other words unchanged."""
    if w in _WHOLE:
        return _WHOLE[w]
    out, i, low = [], 0, w.lower()
    while i < len(low):
        for p in _PARTS:
            if low.startswith(p, i):
                out.append(p)
                i += len(p)
                break
        else:
            return w
    return " ".join(_WHOLE.get(x, x) for x in out)


def pretty(raw):
    """A readable region name: 'ctx-lh-caudalanteriorcingulate' -> 'L caudal anterior cingulate',
    'wm-rh-superiorfrontal' -> 'R WM superior frontal', 'Left-Putamen' -> 'L putamen',
    'CC_Mid_Posterior' -> 'CC mid posterior'."""
    r = str(raw)
    side, rest = "", r
    for pre, s in (("ctx-lh-", "L "), ("ctx-rh-", "R "), ("wm-lh-", "L WM "), ("wm-rh-", "R WM "),
                   ("Left-", "L "), ("Right-", "R ")):
        if r.startswith(pre):
            side, rest = s, r[len(pre):]
            break
    if rest in _WHOLE:
        return side + _WHOLE[rest]
    words = []
    for w in re.split(r"[-_ ]+", rest):
        if not w:
            continue
        if w.isupper() and len(w) <= 4:                 # CC, DC, WM, ...
            words.append(w)
        else:
            words.append(_split_words(w).lower() if w.lower() == w or w in _WHOLE else _camel(w))
    return side + " ".join(words)


def _camel(w):
    """'Accumbens' -> 'accumbens'; 'WhiteMatter' -> 'white matter'."""
    parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", w)
    return " ".join(p if (p.isupper() and len(p) > 1) else p.lower() for p in parts) or w


def matches(query, raw, nice=None):
    """Every word of query is found in the readable or the raw name (case ignored; '-' and '_' count as
    spaces; L / R also match left / lh, right / rh), so 'caud ant cing' finds both caudal anterior cingulates
    and 'lh put' the left putamen."""
    words = query.lower().replace("-", " ").replace("_", " ").split()
    if not words:
        return True
    nice = nice if nice is not None else pretty(raw)
    side = " left lh" if nice.startswith("L ") else (" right rh" if nice.startswith("R ") else "")
    hay = (str(raw) + " " + nice + side).lower().replace("-", " ").replace("_", " ")
    return all(w in hay for w in words)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def nearest_to_centre(ijk, weights=None):
    """The member voxel closest to the (weighted) centre of a region: a voxel that is in the region even
    when the region is curved, so the views cut through it."""
    ijk = np.asarray(ijk, float)
    if len(ijk) == 0:
        return None
    w = np.ones(len(ijk)) if weights is None else np.asarray(weights, float)
    if not np.any(w > 0):
        w = np.ones(len(ijk))
    c = (w[:, None] * ijk).sum(0) / w.sum()
    k = int(np.argmin(((ijk - c) ** 2).sum(1)))
    return tuple(int(x) for x in ijk[k])


# ------------------------------------------------------------------ files
GROUP_KEYS = {GROUP_TABLE: ("tables", "stats"), GROUP_LONG: ("tables", "long"),
              "group_subjects.csv": ("tables", "subjects"), PAINT_MANIFEST: ("painted",)}


def group_manifest(d):
    try:
        with open(os.path.join(d, GROUP_MANIFEST)) as fh:
            m = json.load(fh)
        return m if isinstance(m, dict) else None
    except (OSError, ValueError):
        return None


def in_run(path, d):
    """A path a run's record holds, as a path here: itself, the same place inside the run folder d (the
    record's path after the run's own folder name: a run copied or mirrored), or under the asesync mirror."""
    if not path:
        return None
    if os.path.lexists(path):
        return path
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    name = os.path.basename(os.path.normpath(d))
    if name in parts:
        c = os.path.join(d, *parts[len(parts) - parts[::-1].index(name):])
        if os.path.lexists(c):
            return c
    return resolve_recorded(path, d)


def group_file(d, name):
    """A file of the group run d where its group_manifest.json records it, or None (no manifest, or a run
    not painted); a placeholder counts as there."""
    v = group_manifest(d)
    for k in GROUP_KEYS.get(name, ()):
        v = v.get(k) if isinstance(v, dict) else None
    return in_run(v, d) if isinstance(v, str) else None


def find_group_dir(path):
    """The group statistics run a path belongs to (a folder whose group_manifest.json names its table), or
    None; a file in its tables/ or painted/ folder belongs to it too."""
    if not path:
        return None
    d = os.path.abspath(path if os.path.isdir(path) else os.path.dirname(path))
    for c in (d, os.path.dirname(d)):              # the run folder, or one of its folders (tables/, painted/)
        f = group_file(c, GROUP_TABLE)
        if f and os.path.isfile(f):
            return c
    return None


def mirror_root(path):
    """The asesync mirror folder containing path (the folder with .asesync), or None."""
    d = os.path.abspath(path)
    while True:
        if os.path.isdir(os.path.join(d, ".asesync")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def resolve_recorded(path, near):
    """A file recorded by its path on the machine that wrote it (e.g. the cluster): the path itself if it
    exists, else the same file under the asesync mirror holding near (the longest tail of the path that
    exists there, e.g. /autofs/.../yen/templates/MDH_brain_al.nii -> <mirror>/templates/MDH_brain_al.nii),
    else None. A placeholder counts as existing (it can be downloaded)."""
    if not path:
        return None
    if os.path.exists(path):
        return path
    root = mirror_root(near)
    if not root:
        return None
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    for k in range(len(parts) - 1):                     # longest tail first; at least the file name + folder
        c = os.path.join(root, *parts[k:])
        if len(parts) - k >= 2 and (os.path.isfile(c) or os.path.islink(c)):
            return c
    return None


def _read_table(f):
    """(row names, {column: list of str}) of a CSV whose first column holds row names."""
    with open(f) as fh:
        rd = csv.reader(fh)
        head = [h.strip().strip('"') for h in next(rd)]
        data = [r for r in rd if r]
    names = [r[0] for r in data]
    cols = {h: [r[i] if i < len(r) else "" for r in data] for i, h in enumerate(head) if i > 0}
    return names, cols


def read_lut(f):
    """{code: name} of an FSLeyes lookup table (code r g b name) or a code<TAB>name LUT."""
    out = {}
    with open(f) as fh:
        for line in fh:
            p = line.split()
            if not p or p[0].startswith("#"):
                continue
            try:
                code = int(float(p[0]))
            except ValueError:
                continue
            name = " ".join(p[4:]) if len(p) >= 5 and all(_isnum(x) for x in p[1:4]) else " ".join(p[1:])
            out[code] = name
    return out


def _isnum(x):
    try:
        float(x)
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ group run
_COMPARE = {"dir": None}     # the group run whose results a subject's region details show (per FSLeyes session)


def set_compare_group(path):
    """Use this group statistics run for a subject's region details (None: none)."""
    _COMPARE["dir"] = find_group_dir(path) if path else None


def compare_group():
    return _COMPARE["dir"]


class GroupRun(object):
    """A group statistics run: its table, the painted maps and region image, and their manifest."""

    kind = "group"

    def __init__(self, folder):
        self.dir = os.path.abspath(folder)
        self.name = os.path.basename(self.dir)
        self.table_file = group_file(self.dir, GROUP_TABLE)
        if not self.table_file:
            raise ValueError("%s: no group statistics run (no %s naming its %s; runs before 2026-12-14 are "
                             "not read: run hemoGroupStats.sh again)" % (self.dir, GROUP_MANIFEST, GROUP_TABLE))
        if placeholders.is_placeholder(self.table_file):
            raise ValueError("%s is not downloaded yet (asepull it, or open with --download)" % self.table_file)
        self.names, raw = _read_table(self.table_file)
        self.cols = {k: np.array([_num(x) for x in v]) for k, v in raw.items()}
        self.nice = [pretty(n) for n in self.names]
        mf = group_file(self.dir, PAINT_MANIFEST)       # None: not painted
        self.manifest = {}
        if mf and os.path.isfile(mf) and not placeholders.is_placeholder(mf):
            with open(mf) as fh:
                self.manifest = json.load(fh)
        self._regions = None
        self._codes = None
        self.affine = None
        self.shape = None

    # summaries and model terms, from the column names: <stat>_n, <stat>_<term>_beta
    def summaries(self):
        return [c[:-2] for c in self.cols if c.endswith("_n") and c[:-2] + "_mean" in self.cols]

    def terms(self, stat):
        """Model terms of a summary (age, sex_2, ...), from its <stat>_<term>_beta columns; another
        summary's columns that share the prefix (OEF_med_age_beta for OEF) are not terms of it."""
        pre = stat + "_"
        others = [s[len(pre):] + "_" for s in self.summaries() if s != stat and s.startswith(pre)]
        out = []
        for c in self.cols:
            if c.startswith(pre) and c.endswith("_beta"):
                t = c[len(pre):-len("_beta")]
                if t and not any(t.startswith(o) for o in others):
                    out.append(t)
        return out

    @staticmethod
    def per_decade(term):
        """Age slopes are shown per decade (the table stores them per year)."""
        return term == "age"

    def col(self, name):
        return self.cols.get(name, np.full(len(self.names), np.nan))

    def rows(self, stat, term):
        """One dict per region: name, nice, n, beta (per decade for age), t, p, q."""
        k = 10.0 if self.per_decade(term) else 1.0
        n = self.col(stat + "_n")
        b = self.col("%s_%s_beta" % (stat, term)) * k
        t, p, q = (self.col("%s_%s_%s" % (stat, term, x)) for x in ("t", "p", "q"))
        return [dict(i=i, name=self.names[i], nice=self.nice[i], n=n[i], beta=b[i], t=t[i], p=p[i], q=q[i])
                for i in range(len(self.names))]

    def points(self, region, stat):
        """Each subject's value of a region and summary, from group_ROI_long.csv: a dict of arrays (subject,
        value, nVox, and every covariate column: age, sex, ...), finite values only; None without the file."""
        if self._long is None:
            self._long = self._read_long()
        if not self._long:
            return None
        rows = self._long["by"].get((region, stat), [])
        cols = self._long["cols"]
        out = {c: [] for c in cols}
        for r in rows:
            for c in cols:
                out[c].append(r[c])
        num = {}
        for c, v in out.items():
            try:
                num[c] = np.array([float(x) if x not in ("", "NaN", "nan") else np.nan for x in v])
            except ValueError:
                num[c] = np.array(v, dtype=object)
        ok = np.isfinite(num["value"]) if "value" in num else np.zeros(0, bool)
        return {c: v[ok] for c, v in num.items()}

    _long = None

    def columns(self):
        """The subject columns of group_ROI_long.csv: the covariates, the plot columns, inSubset."""
        if self._long is None:
            self._long = self._read_long()
        return [c for c in (self._long or {}).get("cols", []) if c not in ("subject", "roi", "stat", "value", "nVox")]

    def covariates(self):
        """The model's covariate columns (age, sex, ...): the run's settings (group_manifest.json), as
        group_ROI_long.csv spells them; regional covariates (ncrc.bER_z) are the column ncrc_bER_z, a value
        per subject and region."""
        cols = self.columns()
        st = (group_manifest(self.dir) or {}).get("settings") or {}
        want, rc = st.get("covariates") or [], st.get("regionalCovariates") or []
        want = [want] if isinstance(want, str) else want
        rc = [rc] if isinstance(rc, str) else rc
        want = list(want) + [r.replace(".", "_") for r in rc]
        low = {c.lower(): c for c in cols}
        return [low[w.lower()] for w in want if w.lower() in low]

    def plot_columns(self):
        """Columns the plot can color or mark by: every subject column but inSubset."""
        return [c for c in self.columns() if c != "inSubset"]

    def plot_style(self):
        """The run's plot settings (group.colorBy, markerBy, subsetLine) as groupplot's style; a column the
        long table lacks is dropped."""
        p = (group_manifest(self.dir) or {}).get("plot") or {}
        low = {c.lower(): c for c in self.plot_columns()}
        st = {k: low.get(str(p.get(k) or "").lower(), "") for k in ("colorBy", "markerBy")}
        st["subset"] = str(p.get("subsetLine") or "") if "inSubset" in self.columns() else ""
        return st

    def _read_long(self):
        import csv
        f = group_file(self.dir, GROUP_LONG)
        if f and placeholders.is_placeholder(f):
            placeholders.pull([f])                   # about 1 MB: each subject's value per region
        if not f or not os.path.isfile(f):
            return {}
        by = {}
        with open(f, newline="") as fh:
            rd = csv.DictReader(fh)
            cols = [c for c in rd.fieldnames if c not in ("roi", "stat")]
            for r in rd:
                by.setdefault((r["roi"], r["stat"]), []).append(r)
        return {"cols": cols, "by": by}

    def index_of(self, name):
        """Row of a region by its raw name (as in a subject's ROI table), or None."""
        try:
            return self.names.index(name)
        except ValueError:
            return None

    def brief(self, i):
        """(summaries, lines) as details, without mean, SD, SE and t: for a subject's region details."""
        stats, lines = self.details(i)
        skip = ("mean", "SD")
        return stats, [(lab, v) for lab, v in lines
                       if lab not in skip and not lab.endswith(": SE") and not lab.endswith(": SE per decade")
                       and not lab.endswith(": t")]

    def details(self, i):
        """(summaries, [(label, [value per summary])]) for one region: n, mean, SD, adjusted mean, then
        beta, SE, t, p, q of each term (age per decade)."""
        stats = self.summaries()
        lines = [("n", [self.col(s + "_n")[i] for s in stats]),
                 ("mean", [self.col(s + "_mean")[i] for s in stats]),
                 ("SD", [self.col(s + "_sd")[i] for s in stats]),
                 ("adjusted mean", [self.col(s + "_adjMean")[i] for s in stats])]
        terms = []
        for s in stats:
            for t in self.terms(s):
                if t not in terms:
                    terms.append(t)
        for t in terms:
            k = 10.0 if self.per_decade(t) else 1.0
            unit = " per decade" if self.per_decade(t) else ""
            lines.append(("%s: beta%s" % (t, unit), [self.col("%s_%s_beta" % (s, t))[i] * k for s in stats]))
            lines.append(("%s: SE%s" % (t, unit), [self.col("%s_%s_se" % (s, t))[i] * k for s in stats]))
            for x in ("t", "p", "q"):
                lines.append(("%s: %s" % (t, x), [self.col("%s_%s_%s" % (s, t, x))[i] for s in stats]))
        return stats, lines

    # files
    def _here(self, f):
        """A path the painting manifest recorded (absolute), as a path here (in_run: the run folder, the
        mirror), or None."""
        return in_run(f, self.dir) if f and os.path.isabs(f) else None

    def file(self, key):
        """A painted file named in the manifest (regions, regionLut, report), or None."""
        return self._here(self.manifest.get(key))

    def map_file(self, column):
        """The painted map of a column, as the painting manifest records it, or None."""
        f = self._here((self.manifest.get("maps") or {}).get(column))
        return f if f and (os.path.isfile(f) or os.path.islink(f)) else None

    def background(self):
        return resolve_recorded(self.manifest.get("background"), self.dir)

    def dropped(self):
        d = self.manifest.get("dropped") or []
        return [d] if isinstance(d, str) else list(d)

    # region image
    def has_regions(self):
        f = self.file("regions")
        return bool(f and os.path.isfile(f) and not placeholders.is_placeholder(f))

    def _load_regions(self):
        if self._regions is None:
            import nibabel as nib
            img = nib.load(self.file("regions"))
            self._regions = np.asarray(img.dataobj).astype(np.int64)
            self.affine, self.shape = img.affine, self._regions.shape[:3]
            lf = self.file("regionLut")
            if lf and placeholders.is_placeholder(lf):
                placeholders.pull([lf])                  # a few kB: names of the painted regions
            lut = read_lut(lf) if lf and os.path.isfile(lf) else {}
            low = {v.lower(): k for k, v in lut.items()}
            self._codes = [low.get(n.lower()) for n in self.names]
        return self._regions

    def region_voxels(self, i):
        """(ijk array, weights) of region i in the painted image (empty: not painted)."""
        R = self._load_regions()
        c = self._codes[i]
        if c is None:
            return np.zeros((0, 3), int), np.zeros(0)
        ijk = np.argwhere(R == c)
        return ijk, np.ones(len(ijk))

    def region_at(self, ijk):
        """Region index (row of the table) at a voxel of the painted image, or None."""
        R = self._load_regions()
        try:
            c = int(R[tuple(int(x) for x in ijk)])
        except IndexError:
            return None
        if c == 0 or c not in self._codes:
            return None
        return self._codes.index(c)

    def painted(self, i):
        self._load_regions()
        return self._codes[i] is not None


# ------------------------------------------------------------------ subject fit run
class SubjectRegions(object):
    """The regions of one fit run: its ROI table, membership and quality bits."""

    kind = "subject"
    VALUES = ("OEF", "R2P", "vCBV", "R2")

    def __init__(self, run):
        self.run = run
        self.name = run.name
        self.names, self.cols = run.roi_table()
        self.nice = [pretty(n) for n in self.names]
        self._q = None

    @property
    def affine(self):
        return self.run.grid()[0]

    @property
    def shape(self):
        return self.run.grid()[1]

    def col(self, name):
        return self.cols.get(name, np.full(len(self.names), np.nan))

    def rows(self):
        """One dict per region: name, nice, nVox, kept (%), OEF (ROI fit)."""
        nv, kept, oef = self.col("nVox"), self.col("nVox_kept"), self.col("OEF")
        out = []
        for i in range(len(self.names)):
            k = 100.0 * kept[i] / nv[i] if np.isfinite(kept[i]) and nv[i] > 0 else np.nan
            out.append(dict(i=i, name=self.names[i], nice=self.nice[i], nVox=nv[i], kept=k, OEF=oef[i]))
        return out

    def values(self, i):
        """[(parameter, ROI fit, voxel median)]."""
        return [(k, self.col(k)[i], self.col(k + "_med")[i]) for k in self.VALUES]

    def quality(self):
        if self._q is None:
            self._q = quality.Quality(self.run)
        return self._q

    def bit_shares(self, i):
        """[(bit, label, flagged, only)] as fractions of the region (voxels weighted by how much of each
        lies in the region, as the ROI table): flagged = the table's fracExcl_b<k> (the bit set, whatever
        else is), only = the bit is the only one set (from qualityFlags; NaN without it). Also the total
        excluded fraction as bit None."""
        Q = self.quality()
        vox, frac, _ = self.run.roi_voxels(i)
        fl = Q.flags() if Q.has_flags() and not placeholders.is_placeholder(self.run.file("qualityFlags")) else None
        v = fl[vox[:, 0], vox[:, 1], vox[:, 2]] if fl is not None and len(vox) else None
        tot = frac.sum() if len(frac) else 0.0
        out = []
        for bit, name in Q.bits:
            label = "b%d %s" % (bit, quality.BIT_LABELS.get(name, name))
            col = "fracExcl_b%d_%s" % (bit, name)
            flagged = self.col(col)[i] if col in self.cols else (
                float((frac * ((v >> bit) & 1)).sum() / tot) if v is not None and tot > 0 else np.nan)
            only = float((frac * (v == (1 << bit))).sum() / tot) if v is not None and tot > 0 else np.nan
            out.append((bit, label, flagged, only))
        allx = self.col("fracExcluded")[i] if "fracExcluded" in self.cols else (
            float((frac * (v != 0)).sum() / tot) if v is not None and tot > 0 else np.nan)
        out.append((None, "excluded (any bit)", allx, np.nan))
        return out

    def region_voxels(self, i):
        vox, frac, _ = self.run.roi_voxels(i)
        return vox, frac

    def region_at(self, ijk):
        regs = self.run.regions_at(ijk)
        return regs[0][0] if regs else None

    def painted(self, i):
        return True


def source_dir_of(path):
    """The regional source folder (<session>/<source>/, its manifest.json of kind "regional source") a file is
    in, directly or one folder down (inputs/), or None."""
    from . import records
    d = os.path.dirname(os.path.abspath(path))
    for c in (d, os.path.dirname(d)):
        m = records._json(os.path.join(c, "manifest.json"))
        if isinstance(m, dict) and m.get("kind") == "regional source":
            return c
    return None


class SourceRegions(object):
    """The regions of one subject's regional source (hemoRegionStats.sh): its label volumes and LUT, as its
    manifest names them, and its region table (one row per LUT entry: nVox, <measure>, <measure>_med).
    A region is the voxels holding its code in any label volume, as the table counted them (regionTable.m);
    at a voxel, the first label volume whose code is a region decides."""

    kind = "source"

    def __init__(self, folder):
        from . import records, sidecar
        self.dir = os.path.abspath(folder)
        self.manifest = records._json(os.path.join(self.dir, "manifest.json")) or {}
        m = self.manifest
        self.source = m.get("source") or os.path.basename(self.dir)
        self.subject = m.get("subject") or os.path.basename(os.path.dirname(self.dir))
        self.name = "%s (%s)" % (self.source, self.subject)
        self.measures = list((m.get("measures") or {}).keys())
        self.label_files = [sidecar.relocate(x.get("file"), self.dir) for x in m.get("labels") or []
                            if isinstance(x, dict) and x.get("file")]
        self.lut_files = [resolve_recorded(f, self.dir) for f in m.get("luts") or []]
        t = sidecar.relocate(m.get("table"), self.dir) if m.get("table") else None
        if t and placeholders.is_placeholder(t):
            placeholders.pull([t])                       # tens of kB
        if not t or not os.path.isfile(t) or placeholders.is_placeholder(t):
            raise IOError("no region table for regional source %s (%s)" % (self.name, t))
        self.names, raw = _read_table(t)
        self.cols = {}
        for k, v in raw.items():
            try:
                self.cols[k] = np.array([float(x) if x not in ("", "NaN", "nan") else np.nan for x in v])
            except ValueError:
                pass
        self.nice = [pretty(n) for n in self.names]
        self._labels = None
        self._codes = None
        self.affine, self.shape = None, None
        if self.label_files:
            import nibabel as nib
            f = self.label_files[0]
            if os.path.isfile(f) and not placeholders.is_placeholder(f):
                h = nib.load(f)
                self.affine, self.shape = h.affine, h.shape[:3]

    def col(self, name):
        return self.cols.get(name, np.full(len(self.names), np.nan))

    def _load(self):
        """The label volumes (int32) and the code of each region (row), loaded once (downloaded if needed:
        each well under 1 MB)."""
        if self._labels is None:
            import nibabel as nib
            ph = [f for f in self.label_files + [f for f in self.lut_files if f]
                  if placeholders.is_placeholder(f)]
            if ph:
                placeholders.pull(ph)
            vols = []
            for f in self.label_files:
                img = nib.load(f)
                vols.append(np.asarray(img.dataobj).astype(np.int32))
                self.affine, self.shape = img.affine, vols[-1].shape[:3]
            lut = {}
            for f in self.lut_files:
                if f and os.path.isfile(f):
                    lut.update(read_lut(f))
            low = {v.lower(): k for k, v in lut.items()}
            self._codes = [low.get(n.lower()) for n in self.names]
            self._labels = vols
        return self._labels

    def rows(self):
        """One dict per region: name, nice, nVox and each measure's mean."""
        nv = self.col("nVox")
        out = []
        for i in range(len(self.names)):
            r = dict(i=i, name=self.names[i], nice=self.nice[i], nVox=nv[i])
            for m in self.measures:
                r[m] = self.col(m)[i]
            out.append(r)
        return out

    def values(self, i):
        """[(measure, mean, median)]."""
        return [(m, self.col(m)[i], self.col(m + "_med")[i]) for m in self.measures]

    def region_voxels(self, i):
        vols = self._load()
        c = self._codes[i]
        if c is None or not vols:
            return np.zeros((0, 3), int), np.zeros(0)
        hit = np.zeros(vols[0].shape[:3], bool)
        for v in vols:
            hit |= v[..., 0] == c if v.ndim == 4 else v == c
        ijk = np.argwhere(hit)
        return ijk, np.ones(len(ijk))

    def regions_at(self, ijk):
        """Indices of the regions holding a voxel, in label-volume order (the first decides)."""
        vols = self._load()
        idx = tuple(int(x) for x in ijk)
        out = []
        for v in vols:
            try:
                c = int(v[idx] if v.ndim == 3 else v[idx + (0,)])
            except IndexError:
                continue
            if c and c in self._codes:
                i = self._codes.index(c)
                if i not in out:
                    out.append(i)
        return out

    def region_at(self, ijk):
        r = self.regions_at(ijk)
        return r[0] if r else None

    def painted(self, i):
        return True


def fmt(x, digits=4):
    """A table number: '-' for NaN, p and q to 3 significant digits, small values in e-notation."""
    if x is None or not np.isfinite(x):
        return "-"
    if x != 0 and abs(x) < 1e-3:
        return "%.2e" % x
    return ("%%.%dg" % digits) % x
