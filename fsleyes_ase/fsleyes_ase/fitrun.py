"""One fit run as the 1D plot needs it: the frame map from its manifest, aseSorted (the data as fitted),
the coefficient and parameter maps, the ROI table and the ROI membership. Read only, nothing recomputed
(a run without aseSorted has no 1D plot)."""
import csv
import gzip
import json
import os
import threading

import numpy as np

from . import placeholders, sidecar


class NoSortedData(Exception):
    """The run has no aseSorted file (fitted before 2026-12-08, or without the fitOutputs group 'sorted')."""


def _list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


class FitRun(object):
    MAPS = ("R2", "R2P", "vCBV", "OEF", "RMS_L", "RMS_S", "imErr", "qualityMask")

    def __init__(self, manifest_file):
        self.manifest_file = os.path.abspath(manifest_file)
        self.dir = os.path.dirname(self.manifest_file)
        with open(self.manifest_file) as f:
            self.man = json.load(f)
        m = self.man
        self.paths = m.get("paths") or {}
        self.taus = np.array([_num(x) for x in _list(m.get("taus_full"))])
        self.TEs = np.array([_num(x) for x in _list(m.get("TEs_full"))])
        self.echo = np.array([int(x) for x in _list(m.get("frameEcho"))])
        n = len(self.taus)
        use = _list(m.get("usePts_full"))
        self.use = np.array([bool(x) for x in use]) if len(use) == n else np.ones(n, bool)
        self.short = np.zeros(n, bool)
        self.long = np.zeros(n, bool)
        for i in _list(m.get("shortInds_good")):
            self.short[int(i) - 1] = True
        for i in _list(m.get("longInds_good")):
            self.long[int(i) - 1] = True
        self.nEchos = int(self.echo.max()) if n else 0
        self.t_crit = _num(m.get("t_crit"))
        fo = m.get("fitOpts") or {}
        buf = _list(fo.get("tCrit_buffer"))
        buf = [_num(b) for b in buf] or [0.0]
        self.tcrit_buffer = (buf[0], buf[-1])               # [below above]; a scalar is symmetric
        edges = [_num(x) for x in _list(m.get("regimeEdges"))]
        self.regime_edges = tuple(edges) if len(edges) == 2 and all(np.isfinite(edges)) else None
        self.regime_source = str(m.get("regimeEdgesSource") or ("t_crit" if self.regime_edges else ""))
        self.normErr = bool(fo.get("normErr", True))
        self.name = os.path.basename(self.dir)
        self._lock = threading.Lock()
        self._sorted = None
        self._loadError = None                 # (file stamp, message) of the last failed load
        self._slope = 1.0
        self._noValue = 0
        self._vol = {}
        self._membership = None
        self._roi = None
        self.affine = None
        self.shape = None

    # ---------------------------------------------------------------- files
    def regime_band(self):
        """(short max, long min, source) in ms: the edges the fit used (manifest regimeEdges, fits since
        2026-12-08), else t_crit -/+ tCrit_buffer as the fit computed them; None without t_crit."""
        if self.regime_edges is not None:
            return self.regime_edges[0], self.regime_edges[1], self.regime_source
        if not np.isfinite(self.t_crit):
            return None
        below, above = self.tcrit_buffer
        return max(0.0, self.t_crit - below), self.t_crit + above, "t_crit"

    def file(self, key):
        return sidecar.resolve_nifti(self.paths.get(key), self.dir) if key in self.paths else None

    @property
    def sorted_file(self):
        return self.file("aseSorted")

    def has_sorted(self):
        return self.sorted_file is not None

    def sorted_placeholder(self):
        """Cluster size in bytes if aseSorted is an asesync placeholder (not downloaded), else None."""
        f = self.sorted_file
        info = placeholders.placeholder_info(f) if f else None
        return info[0] if info else None

    def _stamp(self):
        f = self.sorted_file
        try:
            st = os.stat(f)
            return (f, st.st_size, st.st_mtime)
        except (OSError, TypeError):
            return (f, None, None)

    def load_error(self):
        """The message of the last failed load, while aseSorted is unchanged on disk; None once it changes
        (downloaded, rewritten), so the next load tries again."""
        if self._loadError and self._loadError[0] == self._stamp():
            return self._loadError[1]
        return None

    # ---------------------------------------------------------------- data
    def load(self):
        """Read aseSorted into memory (int16 or float32 as stored; gzip files are not seekable, so it is read
        whole once). Raises NoSortedData if the run has none. A failure is remembered (load_error) until the
        file changes, so a caller does not retry an unreadable file in a loop."""
        stamp = self._stamp()
        try:
            self._load()
        except NoSortedData:
            raise
        except Exception as e:                       # noqa: BLE001: remembered, then raised again
            self._loadError = (stamp, "%s: %s" % (type(e).__name__, e))
            raise
        self._loadError = None

    def _load(self):
        import nibabel as nib
        with self._lock:
            if self._sorted is not None:
                return
            f = self.sorted_file
            if f is None:
                raise NoSortedData("%s has no aseSorted (fitted before 2026-12-08, or without the fitOutputs group 'sorted'): "
                                   "refit to see the 1D plot" % self.name)
            img = nib.load(f)
            sc = sidecar.load(f)
            enc = sc.get("encoding") or self.man.get("aseSorted") or {}
            # nibabel moves scl_slope from the header to the array proxy when it loads an image
            hdr_slope = float(getattr(img.dataobj, "slope", 1.0))
            raw = np.asanyarray(img.dataobj.get_unscaled())
            if np.issubdtype(raw.dtype, np.integer):
                if not np.isfinite(hdr_slope) or hdr_slope == 0 or (hdr_slope == 1.0 and enc.get("slope")):
                    hdr_slope = float(enc.get("slope", 1.0))
                self._slope = hdr_slope
                self._noValue = 0
            else:
                self._slope = 1.0
                self._noValue = None
            if raw.ndim == 3:
                raw = raw[..., None]
            if raw.shape[3] != len(self.taus):
                raise ValueError("%s has %d frames, its manifest lists %d" % (f, raw.shape[3], len(self.taus)))
            self.affine = img.affine
            self.shape = raw.shape[:3]
            self._sorted = raw

    @property
    def loaded(self):
        return self._sorted is not None

    def signal(self, ijk):
        """Signal per frame at voxel ijk (NaN = no value)."""
        self.load()
        i, j, k = (int(x) for x in ijk)
        if not (0 <= i < self.shape[0] and 0 <= j < self.shape[1] and 0 <= k < self.shape[2]):
            return np.full(len(self.taus), np.nan)
        v = self._sorted[i, j, k, :].astype(float)
        if self._noValue is not None:
            v[self._sorted[i, j, k, :] == self._noValue] = np.nan
        return v * self._slope

    def world_to_voxel(self, xyz):
        """Nearest voxel of the run's grid to a world (scanner mm) coordinate, or None outside it."""
        self.load()
        ijk = np.linalg.solve(self.affine, np.r_[np.asarray(xyz, float), 1.0])[:3]
        ijk = np.round(ijk).astype(int)
        if np.any(ijk < 0) or np.any(ijk >= np.array(self.shape)):
            return None
        return tuple(int(x) for x in ijk)

    def volume(self, key):
        """A map or coefficient file as float32 (cached), or None: none recorded, or not downloaded yet (an
        asesync placeholder: not cached, so it is read once downloaded)."""
        if key not in self._vol:
            f = self.file(key)
            if f and placeholders.is_placeholder(f):
                return None
            v = None
            if f:
                import nibabel as nib
                v = np.asarray(nib.load(f).get_fdata(dtype=np.float32))
            self._vol[key] = v
        return self._vol[key]

    # Files the viewer reads itself (not loaded as overlays), by what needs them: the plot (fit curves and
    # readout), the quality bits (the flags, each rule's input maps, the brain mask), the regions.
    NEEDS = {
        "plot": ("CoeffsLong", "CoeffsShort") + MAPS,
        "quality": ("qualityFlags", "R2", "R2P", "vCBV", "OEF", "kZ", "vCBV_z", "csfFrac", "imErrS0",
                    "zshimFracLow", "R2P_Fstat", "SNR_e*", "Gz_e*", "zshimEdge_e*"),
        "regions": ("roiMembership", "ROI_Stats"),
    }

    def needed_files(self, *parts):
        """The files of NEEDS[parts] (all parts by default) that are asesync placeholders here, with the raw
        maps of those that have one and, for quality, the brain mask: what to download for the viewer to
        work in full. Each a few MB."""
        import fnmatch
        keys = []
        for p in parts or tuple(self.NEEDS):
            for k in self.NEEDS[p]:
                keys += [x for x in self.paths if fnmatch.fnmatchcase(x, k) or x == k + "_raw"]
        out = []
        for k in dict.fromkeys(keys):
            f = self.file(k) if k not in ("roiMembership", "ROI_Stats") else sidecar.resolve_file(
                self.paths.get(k), self.dir)
            if f and placeholders.is_placeholder(f):
                out.append(f)
        if not parts or "quality" in parts:
            m = self.mask_path()
            if m and placeholders.is_placeholder(m):
                out.append(m)
        return out

    def mask_path(self):
        """The brain mask aseSorted was written inside, as a path here: its recorded path, else the same place
        inside this session folder (a mirror or copy: sidecar.relocate), or None."""
        mf = self.mask_file
        if not mf:
            return None
        from . import session as _session
        root = _session.session_root(self.dir)
        c = sidecar.relocate(mf, root) if root else mf
        return c if c and (os.path.isfile(c) or os.path.islink(c)) else None

    def value(self, key, ijk):
        v = self.volume(key)
        if v is None:
            return np.nan
        try:
            x = v[tuple(int(a) for a in ijk)]
        except IndexError:
            return np.nan
        return float(x) if np.ndim(x) == 0 else np.asarray(x, float)

    def coeffs(self, ijk):
        """(long, short) fit coefficients at a voxel, or None each."""
        out = []
        for key in ("CoeffsLong", "CoeffsShort"):
            v = self.value(key, ijk)
            out.append(None if np.ndim(v) == 0 else np.atleast_1d(v))
        return tuple(out)

    def readout(self, ijk):
        r = {k: self.value(k, ijk) for k in self.MAPS}
        return {k: (v if np.ndim(v) == 0 else np.nan) for k, v in r.items()}

    # ---------------------------------------------------------------- ROIs
    @property
    def mask_file(self):
        """The brain mask aseSorted was written inside (None: written unmasked, or not recorded)."""
        return (self.man.get("aseSorted") or {}).get("maskFile") or None

    def has_rois(self):
        return "roiMembership" in self.paths and "ROI_Stats" in self.paths

    def grid(self):
        """(affine, shape) of the run's 3D grid: from aseSorted once loaded, else from the header of a map
        (no need to read aseSorted), or (None, None)."""
        if self.affine is not None:
            return self.affine, self.shape
        import nibabel as nib
        for key in ("qualityFlags", "OEF", "R2P", "vCBV", "qualityMask"):
            f = self.file(key)
            if f and not placeholders.is_placeholder(f):
                try:
                    img = nib.load(f)
                except Exception:                        # noqa: BLE001: try the next map
                    continue
                return img.affine, tuple(img.shape[:3])
        if self.sorted_file and not placeholders.is_placeholder(self.sorted_file):
            self.load()
            return self.affine, self.shape
        return None, None

    def membership(self):
        """(region, voxel, frac, weight) arrays; region 0-based row of the ROI table, voxel (i, j, k)."""
        if self._membership is None:
            f = sidecar.resolve_file(self.paths.get("roiMembership"), self.dir)
            if f and placeholders.is_placeholder(f):
                if getattr(self, "_membershipPulled", False):
                    return ()                            # tried once (offline?): not again at every click
                self._membershipPulled = True
                placeholders.pull([f])                   # about 1 MB: which voxels make each region
                if placeholders.is_placeholder(f):
                    return ()
            if not f or not os.path.isfile(f) or os.path.getsize(f) == 0:
                self._membership = ()                    # not downloaded (or no table): no regions
                return self._membership
            _, shape = self.grid()
            if shape is None:
                self._membership = ()
                return self._membership
            opener = gzip.open if f.endswith(".gz") else open
            with opener(f, "rt") as fh:
                rd = csv.reader(fh)
                head = next(rd, None)
                if head is None:
                    self._membership = ()
                    return self._membership
                cols = {h.strip(): i for i, h in enumerate(head)}
                rows = np.array([[float(x) for x in r] for r in rd if r])
            if rows.size == 0:
                rows = np.zeros((0, len(head)))
            reg = rows[:, cols["region"]].astype(int) - 1
            lin = rows[:, cols["voxel"]].astype(np.int64) - 1                  # MATLAB: column-major, 1-based
            nx, ny, _ = shape
            ijk = np.stack([lin % nx, (lin // nx) % ny, lin // (nx * ny)], axis=1)
            self._membership = (reg, ijk, rows[:, cols["frac"]], rows[:, cols["weight"]])
        return self._membership

    def roi_table(self):
        """(names, {column: array}) from the ROI table (rows in the membership's region order)."""
        if self._roi is None:
            f = sidecar.resolve_file(self.paths.get("ROI_Stats"), self.dir)
            names, cols = [], {}
            if f:
                with open(f) as fh:
                    rd = csv.reader(fh)
                    head = next(rd)
                    data = [r for r in rd if r]
                names = [r[0] for r in data]
                for i, h in enumerate(head[1:], 1):
                    cols[h] = np.array([_num(r[i]) if i < len(r) else np.nan for r in data])
            rn = _list(self.man.get("roiNames"))
            if rn and len(rn) == len(names):
                names = rn
            self._roi = (names, cols)
        return self._roi

    def regions_at(self, ijk):
        """[(region index, name, frac)] of the regions containing a voxel, largest fraction first."""
        m = self.membership()
        if not m:
            return []
        reg, vox, frac, _ = m
        hit = np.all(vox == np.asarray(ijk, int), axis=1)
        names, _ = self.roi_table()
        out = [(int(r), names[r] if r < len(names) else "region %d" % (r + 1), float(f))
               for r, f in zip(reg[hit], frac[hit])]
        return sorted(out, key=lambda x: -x[2])

    def roi_voxels(self, region):
        """(ijk, frac, weight) of a region's member voxels."""
        reg, vox, frac, w = self.membership()
        sel = reg == region
        return vox[sel], frac[sel], w[sel]

    def roi_signal(self, region):
        """Weighted mean signal per frame over the region (the weights the ROI fit used; entries without
        a value left out frame by frame, as the fit's regionMeans)."""
        self.load()
        vox, _, w = self.roi_voxels(region)
        keep = w > 0
        vox, w = vox[keep], w[keep]
        if len(w) == 0:
            return np.full(len(self.taus), np.nan)
        X = self._sorted[vox[:, 0], vox[:, 1], vox[:, 2], :].astype(float) * self._slope
        if self._noValue is not None:
            X[self._sorted[vox[:, 0], vox[:, 1], vox[:, 2], :] == self._noValue] = np.nan
        ok = np.isfinite(X) & (X > 0)
        X[~ok] = 0
        with np.errstate(invalid="ignore", divide="ignore"):
            return (w @ X) / (w @ ok.astype(float))

    def roi_coeffs(self, region):
        names, cols = self.roi_table()
        def vec(prefix):
            ks = sorted((k for k in cols if k.startswith(prefix)), key=lambda k: int(k.rsplit("_", 1)[1]))
            return np.array([cols[k][region] for k in ks]) if ks else None
        return vec("B_L_"), vec("B_S_")

    def roi_readout(self, region):
        names, cols = self.roi_table()
        get = lambda k: float(cols[k][region]) if k in cols else np.nan
        r = {k: get(k) for k in ("R2", "R2P", "vCBV", "OEF", "RMS_L", "RMS_S")}
        r["imErr"] = np.nan
        r["nVox"] = get("nVox")
        return r


def fit_curves(BL, BS, nEchos, TEe_s):
    """Log-signal model curves (tau in ms) for one echo, as the fit (ASE_Viewer.fitCurves):
         long : ln S = a - R2*TE - R2'*|tau|     (one echo: a - R2'*|tau|)
         short: ln S = b + k*tau^2 - R2*TE        (one echo: b + k*tau^2)
    Returns (long, short) functions of tau (ms), or None each."""
    yL = yS = None
    if BL is None or len(BL) == 0 or np.any(~np.isfinite(BL)):
        return None, None
    if nEchos > 1 and len(BL) >= 3:
        R2, R2P, te = BL[1], BL[2], BL[1] * TEe_s
    else:
        R2P, te = BL[1] if len(BL) > 1 else 0.0, 0.0
    a = BL[0]
    yL = lambda t: a - te - R2P * np.abs(np.asarray(t, float)) / 1000.0
    if BS is None or len(BS) == 0 or not np.isfinite(BS[0]):
        return yL, None
    k = BS[1] if len(BS) > 1 and np.isfinite(BS[1]) else 0.0
    b = BS[0]
    yS = lambda t: b + k * (np.asarray(t, float) / 1000.0) ** 2 - te
    return yL, yS
