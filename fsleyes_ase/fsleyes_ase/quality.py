"""The voxel quality bits of a fit run (computeVoxelQuality.m): names, the rule and threshold each one
tested, which bits are set at a voxel and why, and how many voxels each one flags.

qualityFlags holds one integer per voxel: bit b set = criterion b failed (qualityMask = no bit set).
Bit names come from the manifest (qualityBits, fits since 2026-12-08), else from the ROI table's
fracExcl_b<k>_<name> columns (the enabled bits), else from the table below. Thresholds come from the
manifest's fitOpts.quality; the vein threshold (relative mode: vein_relK x the subject's tissue median
vCBV) from the manifest's qualityInfo when the fit recorded it.
"""
import os

import numpy as np

from . import fitrun, placeholders

# computeVoxelQuality.m bitTable()
BIT_NAMES = ["implausible", "quadSign", "vcbvZ", "lowSNR", "csf", "vein",
             "zshimEdge", "zshimEcho", "zshimFrac", "r2pEcho", "imErrS0"]
# display labels where they differ from the name (bit 4: its fraction is non-tissue, not only CSF)
BIT_LABELS = {"csf": "(CSF)", "imErrS0": "imErr/S0"}
# one color per bit (FSLeyes mask colors, RGB 0-1)
BIT_COLORS = [(0.85, 0.10, 0.10), (1.00, 0.55, 0.00), (0.95, 0.85, 0.10), (0.20, 0.70, 0.20),
               (0.10, 0.75, 0.85), (0.15, 0.35, 0.95), (0.60, 0.25, 0.85), (0.95, 0.30, 0.70),
               (0.55, 0.35, 0.15), (0.50, 0.50, 0.50), (0.00, 0.50, 0.50)]

_BIT_OVERLAYS = {}          # id(overlay) -> (manifest file, bit or None for "any bit")


def register_overlay(ovl, manifest_file, bit):
    _BIT_OVERLAYS[id(ovl)] = (manifest_file, bit)


def overlay_run(ovl):
    """(manifest file, bit) for an overlay made by bit_images, else None."""
    return _BIT_OVERLAYS.get(id(ovl))


def _f(x, fmt="%.3g"):
    return fmt % x if x is not None and np.isfinite(x) else "-"


class Quality(object):
    """The quality bits of one fit run."""

    def __init__(self, run):
        self.run = run if isinstance(run, fitrun.FitRun) else fitrun.FitRun(run)
        m = self.run.man
        self.q = ((m.get("fitOpts") or {}).get("quality")) or {}
        self.info = m.get("qualityInfo") or {}
        self._flags = None
        self._counts = None
        self.bits = self._bits()

    # ------------------------------------------------------------ bits
    def _bits(self):
        """[(bit, name)] of the enabled bits."""
        mb = self.run.man.get("qualityBits")
        if isinstance(mb, dict):
            mb = [mb]
        if mb:
            return [(int(b["bit"]), str(b["name"])) for b in mb if b.get("enabled")]
        _, cols = self.run.roi_table()
        out = []
        for c in cols:
            if c.startswith("fracExcl_b"):
                k, _, name = c[len("fracExcl_b"):].partition("_")
                if k.isdigit():
                    out.append((int(k), name))
        if out:
            return sorted(out)
        uses = ["useBounds", "useQuadSign", "useVcbvZ", "useSNR", "useCSF", "useVein", "useZshimEdge",
                "useZshimEcho", "useZshimFrac", "useR2PEcho", "useImErrS0"]
        return [(b, BIT_NAMES[b]) for b, u in enumerate(uses) if self.q.get(u)]

    def has_flags(self):
        return self.run.file("qualityFlags") is not None

    def flags(self):
        """qualityFlags as an int array (cached)."""
        if self._flags is None:
            v = self.run.volume("qualityFlags")
            self._flags = None if v is None else np.nan_to_num(v).astype(np.int64)
        return self._flags

    def mask(self, bit):
        """Voxels with the bit set (bit None: any bit), bool array."""
        fl = self.flags()
        return (fl != 0) if bit is None else ((fl >> bit) & 1).astype(bool)

    # ------------------------------------------------------------ rules
    def rule(self, bit):
        """The test the bit records, with its threshold, e.g. '|vCBV_z| > 10.75'."""
        q = self.q
        g = lambda k: ("%g" % q[k]) if q.get(k) is not None else "?"
        if bit == 0:
            return "R2, R2', vCBV or OEF outside physBd, or no fit"
        if bit == 1:
            return "kZ > %s (short-regime curvature of the wrong sign)" % g("quadSign_kZmin")
        if bit == 2:
            return "|vCBV_z| > %s" % g("vcbvZ_max")
        if bit == 3:
            return "min SNR over echoes < %s" % g("snr_min")
        if bit == 4:
            return "(CSF) fraction > %s (not brain tissue)" % g("csf_max")
        if bit == 5:
            t = self.vein_threshold()
            if str(q.get("vein_mode", "")).lower() == "relative":
                return "raw vCBV > %s x tissue median%s" % (g("vein_relK"), (" = %s" % _f(t)) if t else "")
            return "raw vCBV > %s" % g("vein_vCBVmax")
        if bit == 6:
            return "z-shim estimate at the grid edge or outside the sampled moments (any echo)"
        if bit == 7:
            return "|Gz_e1 - Gz_e2| > %s uT/m" % g("zshimEcho_maxDiff")
        if bit == 8:
            return "zshimFracLow > %s" % g("zshimFrac_max")
        if bit == 9:
            return "R2' differs between echoes, p < %s" % g("r2pEcho_pMax")
        if bit == 10:
            return "imErr / S0 > %s (misfit per unit signal)" % g("imErrS0_max")
        return ""

    def vein_threshold(self):
        t = self.info.get("veinThreshold")
        if t is not None:
            return float(t)
        if str(self.q.get("vein_mode", "")).lower() != "relative" and self.q.get("vein_vCBVmax") is not None:
            return float(self.q["vein_vCBVmax"])
        return None

    def label(self, bit):
        """Overlay name: 'b2 vcbvZ: |vCBV_z| > 10.75' (bit 4: 'b4 (CSF): ...')."""
        name = dict(self.bits).get(bit, BIT_NAMES[bit] if bit < len(BIT_NAMES) else "bit %d" % bit)
        return "b%d %s: %s" % (bit, BIT_LABELS.get(name, name), self.rule(bit))

    # ------------------------------------------------------------ at a voxel
    def _v(self, key, ijk):
        """A map's value at the voxel, the raw (unclipped) map when the fit wrote one."""
        for k in (key + "_raw", key):
            if k in self.run.paths:
                return self.run.value(k, ijk)
        return np.nan

    def tested(self, bit, ijk):
        """The value(s) the bit tested at the voxel, as text."""
        v = lambda k: self._v(k, ijk)
        if bit == 0:
            return "R2 %s, R2' %s, vCBV %s, OEF %s" % (_f(v("R2")), _f(v("R2P")), _f(v("vCBV")), _f(v("OEF")))
        if bit == 1:
            return "kZ %s" % _f(v("kZ"))
        if bit == 2:
            return "vCBV_z %s" % _f(v("vCBV_z"))
        if bit == 3:
            s = [v(k) for k in sorted(self.run.paths) if k.startswith("SNR_e")]
            s = [x for x in s if np.isfinite(x)]
            return "SNR %s" % (_f(min(s)) if s else "-")
        if bit == 4:
            return "(CSF) fraction %s" % _f(v("csfFrac"))
        if bit == 5:
            return "vCBV %s" % _f(v("vCBV"))
        if bit == 6:
            e = [v(k) for k in sorted(self.run.paths) if k.startswith("zshimEdge_e")]
            return "edge codes %s" % ", ".join(_f(x, "%.0f") for x in e) if e else "-"
        if bit == 7:
            a, b = v("Gz_e1"), v("Gz_e2")
            return "Gz %s / %s uT/m, diff %s" % (_f(a), _f(b), _f(abs(a - b)))
        if bit == 8:
            return "zshimFracLow %s" % _f(v("zshimFracLow"))
        if bit == 9:
            return "R2' F %s" % _f(v("R2P_Fstat"))
        if bit == 10:
            return "imErr/S0 %s" % _f(v("imErrS0"))
        return ""

    def at(self, ijk):
        """[(bit, label, tested value text, set)] for every enabled bit at the voxel."""
        fl = self.flags()
        try:
            f = int(fl[tuple(int(a) for a in ijk)]) if fl is not None else 0
        except IndexError:
            f = 0
        return [(b, self.label(b), self.tested(b, ijk), bool((f >> b) & 1)) for b, _ in self.bits]

    # ------------------------------------------------------------ counts
    def inside(self):
        """The voxels counted and shown: the brain mask the run's aseSorted names (looked up in the session
        folder), else the voxels with a fit. The fit flags the whole field of view."""
        if getattr(self, "_inside", None) is None:
            fl = self.flags()
            inside = None
            if fl is None:
                self._inside_source = "brain mask"
                return np.zeros((0, 0, 0), bool)
            f = self.run.mask_path()                   # preproc/ase_brain_mask (session layout since 2026-12-14)
            if f and placeholders.is_placeholder(f) and not getattr(self, "_maskPulled", False):
                self._maskPulled = True                # a few kB, and the counts mean little without it
                placeholders.pull([f])
            if f and os.path.isfile(f) and os.path.getsize(f) > 0:
                import nibabel as nib
                m = np.asarray(nib.load(f).dataobj) > 0
                if m.shape == fl.shape:
                    inside = m
            self._inside_source = "brain mask"
            if inside is None:
                r2 = self.run.volume("R2")
                if r2 is not None:
                    inside, self._inside_source = np.isfinite(r2) & (r2 != 0), "voxels with a fit"
                else:
                    inside, self._inside_source = np.ones(fl.shape, bool), "field of view"
            if f and placeholders.is_placeholder(f) or inside is None:
                return inside                          # not cached: the mask is read once downloaded
            self._inside = inside
        return self._inside

    @property
    def inside_source(self):
        self.inside()
        return self._inside_source

    def counts(self):
        """(n voxels counted, {bit: n flagged}, n flagged by any bit), inside()."""
        if self._counts is None:
            fl = self.flags()
            if fl is None:
                self._counts = (0, {}, 0)
                return self._counts
            inside = self.inside()
            n = int(inside.sum())
            per = {b: int((((fl >> b) & 1).astype(bool) & inside).sum()) for b, _ in self.bits}
            self._counts = (n, per, int(((fl != 0) & inside).sum()))
        return self._counts


def bit_images(run, affine=None):
    """[(name, float32 mask, bit or None, RGB)]: any bit first, then one per enabled bit."""
    Q = Quality(run)
    if not Q.has_flags() or Q.flags() is None:          # none, or not downloaded yet
        return Q, []
    n, per, anyn = Q.counts()
    pct = lambda k: " (%.1f%%)" % (100.0 * k / n) if n else ""
    inside = Q.inside()
    out = [("excluded: any bit%s" % pct(anyn), (Q.mask(None) & inside).astype(np.float32), None, (0.9, 0.1, 0.1))]
    for b, _ in Q.bits:
        out.append((Q.label(b) + pct(per.get(b, 0)), (Q.mask(b) & inside).astype(np.float32), b,
                    BIT_COLORS[b % len(BIT_COLORS)]))
    return Q, out
