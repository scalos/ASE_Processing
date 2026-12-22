#!/usr/bin/env python3
"""hemoAsl.py: the ASL stage. Per session, every ASL run of the BIDS dataset to CBF (and arrival time) maps in
the run's own space, on the T1 grid and on the ASE grid (docs/asl.md; ASL step of docs/architecture-plan.md).

  hemoAsl.py run   [--sessions a,b] [--overwrite]    make what is missing or stale
  hemoAsl.py check [--sessions a,b]                  the state of every output (current, stale, ...)
  hemoAsl.py plan  [--sessions a,b]                  what each run would do (volumes, timing, oxford_asl
                                                     options), from the BIDS files alone; runs nothing
Common options: --config FILE, --set K=V (repeatable). Sessions: BIDS labels (sub-bch046_ses-250816) or source
IDs (bch046_250816); default: every session of the BIDS dataset that has an ASL run (perf/*_asl.nii.gz).

Everything about a run comes from its BIDS files, nothing from the sequence's name:
  *_asl_aslcontext.tsv       each volume's type: label and control pairs, m0scan (averaged into the M0),
                             noRF and deltam / cbf volumes (left out)
  *_asl.json                 ArterialSpinLabelingType (PCASL / CASL: --casl), PostLabelingDelay (one value or one
                             per volume: the pairs are grouped by delay, shortest first), LabelingDuration
                             (PCASL bolus) or BolusCutOffDelayTime (PASL bolus; asl.runs.<acq>.bolus otherwise),
                             RepetitionTimePreparation (the M0's TR), SliceTiming (--slicedt, --sliceband),
                             B0FieldSource, PhaseEncodingDirection, TotalReadoutTime, UnconfirmedFields
  fmap/*_epi.nii.gz          with B0FieldIdentifier = the run's B0FieldSource, in opposite phase-encoding
                             directions: topup, then applytopup on the whole run
Steps per run, in a scratch folder (FSL from asl.fslDir; AFNI on PATH):
  1. topup (if a field map pair names the run), applytopup --method=jac to every volume
  2. 3dvolreg of every volume to the middle one (asl.volregOpts)
  3. label/control pairs in delay order, the mean M0
  4. oxford_asl: the model and voxelwise calibration (-c M0 --tr <its TR> --cmethod asl.cmethod), no motion
     correction or registration of its own (done here, with AFNI, as for the ASE)
  5. the M0 registered to the anatomy's registration target (3dAllineate, asl.regCost / regWarp / regOpts)
  6. CBF (and arrival time) resampled once onto the T1 grid, and once onto the ASE grid when the session's ASE
     registration (ase.files.tformApplyName) exists: the two transforms composed (cat_matvec)
Outputs: <derivatives>/sub-<s>/ses-<t>/perf/ (<run> = the run's name without _asl, e.g.
sub-mdh199_ses-250713_acq-pcasl_dir-PA):
  <run>_cbf.nii.gz, <run>_att.nii.gz (several delays), <run>_m0scan.nii.gz, <run>_desc-brain_mask.nii.gz
                                         the run's own space (motion- and distortion-corrected)
  <run>_space-T1w_cbf.nii.gz, ..._att    the anatomy's grid (FreeSurfer's conformed 1 mm)
  <run>_space-ase_cbf.nii.gz, ..._att    the ASE base's grid
  <run>_from-asl_to-T1w_mode-image_xfm.aff12.1D   the registration (AFNI matrix)
  <run>_oxford_asl/                      oxford_asl's own output (logfile, native_space/), kept for review
  provenance/<name>.json, provenance/stage-asl.json   records (BIDS URIs; lib/hemoProvenance.py)

Needs nibabel and numpy, FSL (oxford_asl, topup, applytopup, fslmerge) and AFNI (3dvolreg, 3dAllineate,
cat_matvec).
"""
import argparse
import collections
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402
import hemoProvenance as prov  # noqa: E402
from hemoConvert import code_version, now, read_json, write_json  # noqa: E402
from hemoAnat import sessions as anat_sessions, place, AnatError  # noqa: E402

STAGE = "asl"
STAGE_RECORD = "stage-asl.json"
PAIR_TYPES = ("label", "control")
LEFT_OUT = ("noRF", "deltam", "cbf")


class AslError(Exception):
    pass


class Settings(object):
    def __init__(self, cfg):
        p, a = cfg["paths"], cfg["asl"]
        if not p["bidsRoot"]:
            raise AslError("paths.bidsRoot is not set (the BIDS dataset)")
        self.bidsRoot = os.path.normpath(p["bidsRoot"])
        self.derivRoot = os.path.normpath(p["allSubjDir"])
        self.idPattern = cfg["convert"]["idPattern"]
        self.regTarget = cfg["anatomy"]["regTargetName"]
        self.fsT1 = (cfg["anatomy"].get("derivedVolumes") or {}).get("T1.mgz", "")   # FreeSurfer's header
        f = cfg["ase"]["files"]
        self.aseDir, self.aseBase, self.aseInv = f["aseSubjDir"], f["baseName"], f["tformApplyName"]
        self.fslDir = a["fslDir"] or os.environ.get("FSLDIR", "")
        self.runs = a["runs"] or {}
        self.spatial = bool(a["spatial"])
        self.cmethod = a["cmethod"]
        self.volregOpts = a["volregOpts"].split()
        self.regCost, self.regWarp, self.regOpts = a["regCost"], a["regWarp"], a["regOpts"].split()
        self.topupConfig = a["topupConfig"]
        self.aseGrid = bool(a["aseGrid"])
        self.settings = collections.OrderedDict(
            (k, a[k]) for k in ("fslDir", "runs", "spatial", "cmethod", "volregOpts", "regCost", "regWarp",
                                "regOpts", "topupConfig", "aseGrid"))
        self.settings["fslDir"] = self.fslDir

    def perf_dir(self, sub, ses):
        return os.path.join(self.derivRoot, "sub-" + sub, "ses-" + ses, "perf")

    def raw_runs(self, sub, ses):
        return sorted(glob.glob(os.path.join(self.bidsRoot, "sub-" + sub, "ses-" + ses, "perf", "*_asl.nii.gz")))

    def reg_target(self, sub, ses):
        return os.path.join(self.derivRoot, "sub-" + sub, "ses-" + ses, "anat",
                            "sub-%s_ses-%s_%s.nii.gz" % (sub, ses, self.regTarget))

    def t1_header(self, sub, ses):
        """The anatomy stage's FreeSurfer T1 (its labels' header: the T1-grid maps get it, so tools that compare
        headers field by field see one grid); the registration target when there is none."""
        if self.fsT1:
            f = os.path.join(self.derivRoot, "sub-" + sub, "ses-" + ses, "anat",
                             "sub-%s_ses-%s_%s.nii.gz" % (sub, ses, self.fsT1))
            if os.path.isfile(f):
                return f
        return self.reg_target(sub, ses)

    def ase_files(self, sub, ses):
        d = os.path.join(self.derivRoot, "sub-" + sub, "ses-" + ses, self.aseDir)
        return os.path.join(d, self.aseBase), os.path.join(d, self.aseInv)


# ------------------------------------------------------------------ reading a run
def entity(name, key):
    m = re.search(r"(?:^|_)%s-([A-Za-z0-9]+)" % key, os.path.basename(name))
    return m.group(1) if m else ""


def read_context(path):
    with open(path) as f:
        rows = list(csv.reader(f, delimiter="\t"))
    if not rows or rows[0][0].strip() != "volume_type":
        raise AslError("%s: no volume_type column" % os.path.basename(path))
    return [r[0].strip() for r in rows[1:] if r and r[0].strip()]


def slice_timing(st):
    """(slicedt, slices per band or 0: oxford_asl's --sliceband) from a SliceTiming list: slices acquired in order of their index within each
    band of a multiband readout (band b holds slices b*n .. b*n+n-1, all bands at the same times)."""
    if not st:
        return 0.0, 0
    st = [float(x) for x in st]
    times = sorted(set(round(t, 6) for t in st))
    n = len(times)
    if len(st) % n:
        raise AslError("SliceTiming: %d slices, %d distinct times: not whole bands" % (len(st), n))
    for i, t in enumerate(st):
        if abs(round(t, 6) - times[i % n]) > 1e-6:
            raise AslError("SliceTiming is not ascending within each band (slice %d at %.4f s): oxford_asl's "
                           "--slicedt cannot describe it" % (i, t))
    dt = (times[-1] - times[0]) / (n - 1) if n > 1 else 0.0
    steps = [b - a for a, b in zip(times, times[1:])]
    if steps and max(abs(s - dt) for s in steps) > 0.25 * dt:
        raise AslError("SliceTiming steps are uneven (%.4f to %.4f s): oxford_asl's --slicedt is one step"
                       % (min(steps), max(steps)))
    return round(dt, 5), (n if len(st) > n else 0)


def plan_run(S, nii):
    """What the run is and what oxford_asl gets, from its BIDS files. Raises AslError if a value is missing."""
    base = nii[:-len("_asl.nii.gz")]
    side, ctx = base + "_asl.json", base + "_asl_aslcontext.tsv"
    for f in (side, ctx):
        if not os.path.isfile(f):
            raise AslError("%s: no %s" % (os.path.basename(nii), os.path.basename(f)))
    j = read_json(side)
    types = read_context(ctx)
    n = len(types)
    pld = j.get("PostLabelingDelay")
    if pld is None:
        raise AslError("%s: no PostLabelingDelay" % os.path.basename(side))
    plds = [float(x) for x in pld] if isinstance(pld, list) else [float(pld)] * n
    if len(plds) != n:
        raise AslError("%s: PostLabelingDelay has %d values, aslcontext %d volumes" % (
            os.path.basename(side), len(plds), n))
    kind = str(j.get("ArterialSpinLabelingType", "")).upper()
    if kind not in ("PCASL", "CASL", "PASL"):
        raise AslError("%s: ArterialSpinLabelingType %r (PCASL, CASL or PASL)" % (os.path.basename(side), kind))
    acq = entity(nii, "acq")
    over = S.runs.get(acq, {}) if acq else {}
    # pairs, in the order of the series; then grouped by delay
    pairs, i, order = [], 0, None
    left = collections.Counter()
    m0 = []
    while i < n:
        t = types[i]
        if t in PAIR_TYPES:
            if i + 1 >= n or types[i + 1] not in PAIR_TYPES or types[i + 1] == t:
                raise AslError("volume %d (%s) is not followed by its %s" % (
                    i, t, "control" if t == "label" else "label"))
            o = "tc" if t == "label" else "ct"
            if order and o != order:
                raise AslError("volume %d: pairs change order (%s, then %s)" % (i, order, o))
            if abs(plds[i] - plds[i + 1]) > 1e-6:
                raise AslError("volumes %d and %d: a pair with two delays" % (i, i + 1))
            order = o
            pairs.append((plds[i], i))
            i += 2
            continue
        if t == "m0scan":
            m0.append(i)
        elif t in LEFT_OUT:
            left[t] += 1
        else:
            raise AslError("volume %d: unknown volume_type %r" % (i, t))
        i += 1
    if not pairs:
        raise AslError("no label/control pairs")
    delays = sorted(set(round(p, 6) for p, _ in pairs))
    groups = [[v for p, v in pairs if abs(p - d) < 1e-6] for d in delays]
    volumes = [v for g in groups for k in g for v in (k, k + 1)]
    # bolus
    if kind in ("PCASL", "CASL"):
        bolus = over.get("bolus", j.get("LabelingDuration"))
        if isinstance(bolus, list):
            bolus = bolus[0] if len(set(bolus)) == 1 else None
    else:
        bco = j.get("BolusCutOffDelayTime")
        bolus = over.get("bolus", bco[0] if isinstance(bco, list) and bco else bco)
    if bolus is None:
        raise AslError("no bolus duration: %s, or asl.runs.%s.bolus" % (
            "LabelingDuration" if kind != "PASL" else "BolusCutOffDelayTime", acq or "<acq>"))
    m0tr = j.get("RepetitionTimePreparation", j.get("RepetitionTime"))
    if isinstance(m0tr, list):
        m0tr = m0tr[m0[0]] if m0 else m0tr[0]
    if not m0:
        raise AslError("no m0scan volume: voxelwise calibration needs one (M0Type %s)" % j.get("M0Type", "?"))
    dt, band = slice_timing(j.get("SliceTiming"))
    opts = ["--iaf=" + order, "--ibf=tis", "--bolus=%g" % float(bolus)]
    if kind in ("PCASL", "CASL"):
        opts += ["--casl", "--fixbolus", "--plds=" + ",".join("%g" % d for d in delays)]
    else:                                    # PASL: BIDS's PostLabelingDelay is the inversion time
        opts += ["--tis=" + ",".join("%g" % d for d in delays)]
        if len(delays) > 1:
            opts += ["--fixbolus"]           # Q2TIPS / QUIPSS II cut the bolus (one delay: oxford_asl fixes it)
    opts += ["--rpts=" + ",".join(str(len(g)) for g in groups)]
    if dt:
        opts += ["--slicedt=%g" % dt] + (["--sliceband=%d" % band] if band else [])
    for k in ("alpha", "t1b", "t1"):
        if over.get(k) is not None:
            opts += ["--%s=%g" % (k, float(over[k]))]
    opts += ["--spatial"] if S.spatial else []
    opts += ["--tr=%g" % float(m0tr), "--cmethod=" + S.cmethod]
    opts += [str(x) for x in over.get("options", [])]
    return collections.OrderedDict([
        ("run", os.path.basename(base)), ("asl", nii), ("sidecar", side), ("context", ctx), ("acq", acq),
        ("type", kind), ("volumes", n), ("pairs", len(pairs)), ("order", order), ("delays", delays),
        ("repeats", [len(g) for g in groups]), ("pairVolumes", volumes), ("m0Volumes", m0),
        ("leftOut", dict(left)), ("bolus", float(bolus)), ("m0TR", float(m0tr)), ("slicedt", dt),
        ("sliceband", band), ("oxfordAsl", opts), ("unconfirmed", j.get("UnconfirmedFields", [])),
        ("fieldmap", field_map(S, nii, j))])


def pe_vector(ped):
    m = re.match(r"^([ijk])(-?)$", ped or "")
    if not m:
        raise AslError("PhaseEncodingDirection %r" % ped)
    v = [0, 0, 0]
    v["ijk".index(m.group(1))] = -1 if m.group(2) else 1
    return v


def field_map(S, nii, j):
    """The run's spin-echo field map pair (by B0FieldSource), or None."""
    src = j.get("B0FieldSource")
    if not src:
        return None
    srcs = src if isinstance(src, list) else [src]
    fdir = os.path.join(os.path.dirname(os.path.dirname(nii)), "fmap")
    epis = []
    for f in sorted(glob.glob(os.path.join(fdir, "*_epi.nii.gz"))):
        fj = read_json(f[:-len(".nii.gz")] + ".json") if os.path.isfile(f[:-len(".nii.gz")] + ".json") else {}
        ident = fj.get("B0FieldIdentifier")
        ids = ident if isinstance(ident, list) else [ident]
        if any(s in ids for s in srcs):
            epis.append((f, fj))
    if not epis:
        raise AslError("B0FieldSource %s, but no fmap/*_epi.nii.gz has it as B0FieldIdentifier" % src)
    dirs = set(fj.get("PhaseEncodingDirection") for _, fj in epis)
    if len(dirs) < 2:
        raise AslError("the field map %s has one phase-encoding direction (%s): topup needs two" % (src, dirs))
    for f, fj in epis:
        if fj.get("TotalReadoutTime") is None:
            raise AslError("%s: no TotalReadoutTime" % os.path.basename(f))
    ped, trt = j.get("PhaseEncodingDirection"), j.get("TotalReadoutTime")
    if ped is None or trt is None:
        raise AslError("the ASL run has a field map but no PhaseEncodingDirection / TotalReadoutTime")
    return collections.OrderedDict([("source", src), ("epis", [f for f, _ in epis]),
                                    ("directions", [fj["PhaseEncodingDirection"] for _, fj in epis]),
                                    ("readout", [float(fj["TotalReadoutTime"]) for _, fj in epis]),
                                    ("aslDirection", ped), ("aslReadout", float(trt))])


# ------------------------------------------------------------------ tools
class Tools(object):
    def __init__(self, S, work, log):
        self.work, self.log = work, log
        self.env = dict(os.environ, FSLOUTPUTTYPE="NIFTI_GZ")
        if S.fslDir:
            self.env["FSLDIR"] = S.fslDir
            self.env["PATH"] = os.path.join(S.fslDir, "bin") + os.pathsep + self.env.get("PATH", "")
        self.commands = []

    def __call__(self, cmd, quiet=True):
        self.commands.append(" ".join(cmd))
        r = subprocess.run(cmd, cwd=self.work, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True)
        if r.returncode != 0:
            raise AslError("%s failed: %s" % (cmd[0], r.stdout.strip()[-1200:]))
        return r.stdout

    def which(self, names):
        missing = [n for n in names if not shutil.which(n, path=self.env["PATH"])]
        if missing:
            raise AslError("not found: %s (FSL: asl.fslDir or $FSLDIR; AFNI: PATH)" % ", ".join(missing))

    def fsl_version(self):
        d = self.env.get("FSLDIR") or os.path.dirname(os.path.dirname(shutil.which("oxford_asl", path=self.env["PATH"]) or ""))
        try:
            return open(os.path.join(d, "etc", "fslversion")).read().strip()
        except OSError:
            return "unknown"


def write_aff12(src, dst):
    """An AFNI affine (12 numbers: one row, or 3 rows of 4) rewritten as one row, which cat_matvec needs."""
    vals = [float(x) for line in open(src) for x in line.split("#")[0].split()]
    if len(vals) != 12:
        raise AslError("%s: %d numbers, not an affine's 12" % (src, len(vals)))
    with open(dst, "w") as fh:
        fh.write(" ".join("%.9g" % v for v in vals) + "\n")


def on_grid_of(src, master, dst):
    """src's voxels (AFNI resampled them onto master's grid) with master's header geometry: affine, qform/sform
    codes and units, so tools that compare grids field by field (regionTable) see the same grid."""
    nib, np = _nib()
    s, m = nib.load(src), nib.load(master)
    if s.shape[:3] != m.shape[:3] or not np.allclose(s.affine, m.affine, atol=1e-3):
        raise AslError("%s is not on %s's grid" % (os.path.basename(src), os.path.basename(master)))
    h = m.header.copy()
    h.set_data_dtype(np.float32)
    h.set_intent("none")
    h["scl_slope"], h["scl_inter"] = 1, 0
    h["descrip"] = b""
    img = nib.Nifti1Image(np.asarray(s.dataobj, dtype=np.float32), m.affine, h)
    img.set_qform(m.get_qform(), int(m.header["qform_code"]))
    img.set_sform(m.get_sform(), int(m.header["sform_code"]))
    nib.save(img, dst)


def _nib():
    import nibabel as nib
    import numpy as np
    return nib, np


def select_volumes(src, dst, idx, mean=False):
    nib, np = _nib()
    img = nib.load(src)
    d = np.asarray(img.dataobj, dtype=np.float32)[..., idx]
    if mean:
        d = d.mean(axis=3)
    h = img.header.copy()
    h.set_data_dtype(np.float32)
    nib.save(nib.Nifti1Image(d, img.affine, h), dst)


# ------------------------------------------------------------------ one run
def process_run(S, P, sub, ses, pdir, T, work, log, tag):
    """Runs the steps for plan P in work; returns {kind: path in work} of the outputs."""
    run = P["run"]
    os.symlink(P["asl"], os.path.join(work, "asl_raw.nii.gz"))
    series = "asl_raw.nii.gz"
    if P["fieldmap"]:
        fm = P["fieldmap"]
        rows, names = [], []
        nib, np = _nib()
        for k, f in enumerate(fm["epis"]):
            n = "epi%d.nii.gz" % k
            os.symlink(f, os.path.join(work, n))
            names.append(n)
            img = nib.load(f)
            nv = img.shape[3] if len(img.shape) > 3 else 1
            rows += ["%d %d %d %.6f" % tuple(pe_vector(fm["directions"][k]) + [fm["readout"][k]])] * nv
        with open(os.path.join(work, "acqparams.txt"), "w") as fh:
            fh.write("\n".join(rows) + "\n")
        want = "%d %d %d %.6f" % tuple(pe_vector(fm["aslDirection"]) + [fm["aslReadout"]])
        if want not in rows:
            raise AslError("no field map volume with the run's phase encoding and readout (%s)" % want)
        T(["fslmerge", "-t", "fmap.nii.gz"] + names)
        dims = nib.load(os.path.join(work, "fmap.nii.gz")).shape[:3]
        cnf = S.topupConfig
        if cnf == "b02b0.cnf" and any(d % 2 for d in dims):
            cnf = "b02b0_1.cnf"                 # its subsampling needs even dimensions
        log("%s %s: topup (%s, %d field map volume(s))" % (tag, run, cnf, len(rows)))
        T(["topup", "--imain=fmap", "--datain=acqparams.txt", "--config=" + cnf, "--out=topup",
           "--iout=topup_hifi"])
        T(["applytopup", "--imain=asl_raw", "--inindex=%d" % (rows.index(want) + 1), "--datain=acqparams.txt",
           "--topup=topup", "--method=jac", "--out=asl_dc"])
        series = "asl_dc.nii.gz"
    nib, np = _nib()
    nv = nib.load(os.path.join(work, series)).shape[3]
    mid = (nv - 1) // 2
    log("%s %s: 3dvolreg to volume %d of %d" % (tag, run, mid, nv))
    T(["3dvolreg"] + S.volregOpts + ["-base", "%s[%d]" % (series, mid), "-1Dfile", "motion.1D",
                                      "-prefix", "asl_mc.nii.gz", "-overwrite", series])
    select_volumes(os.path.join(work, "asl_mc.nii.gz"), os.path.join(work, "tc.nii.gz"), P["pairVolumes"])
    select_volumes(os.path.join(work, "asl_mc.nii.gz"), os.path.join(work, "m0.nii.gz"), P["m0Volumes"],
                   mean=True)
    log("%s %s: oxford_asl %s" % (tag, run, " ".join(P["oxfordAsl"])))
    T(["oxford_asl", "-i", "tc", "-o", "oxasl", "-c", "m0"] + P["oxfordAsl"])
    nat = os.path.join(work, "oxasl", "native_space")
    cbf = os.path.join(nat, "perfusion_calib.nii.gz")
    if not os.path.isfile(cbf):
        raise AslError("oxford_asl made no native_space/perfusion_calib.nii.gz (see %s_oxford_asl/logfile)" % run)
    out = collections.OrderedDict([("cbf", cbf), ("m0scan", os.path.join(work, "m0.nii.gz")),
                                   ("desc-brain_mask", os.path.join(nat, "mask.nii.gz"))])
    att = os.path.join(nat, "arrival.nii.gz")
    if len(P["delays"]) > 1 and os.path.isfile(att):
        out["att"] = att
    # registration: the M0 to the anatomy's registration target
    tgt = S.reg_target(sub, ses)
    os.symlink(tgt, os.path.join(work, "regtarget.nii.gz"))
    log("%s %s: registering the M0 to %s" % (tag, run, os.path.basename(tgt)))
    T(["3dAllineate", "-base", "regtarget.nii.gz", "-source", "m0.nii.gz", "-cost", S.regCost,
       "-warp", S.regWarp] + S.regOpts + ["-prefix", "m0_T1w.nii.gz", "-1Dmatrix_save", "xfm.aff12.1D",
                                          "-overwrite"])
    out["from-asl_to-T1w_mode-image_xfm"] = os.path.join(work, "xfm.aff12.1D")
    maps = [k for k in ("cbf", "att") if k in out]
    for k in maps:
        dst = "T1w_%s.nii.gz" % k
        T(["3dAllineate", "-1Dmatrix_apply", "xfm.aff12.1D", "-source", out[k], "-master", "regtarget.nii.gz",
           "-final", "linear", "-prefix", "afni_" + dst, "-overwrite"])
        on_grid_of(os.path.join(work, "afni_" + dst), S.t1_header(sub, ses), os.path.join(work, dst))
        out["space-T1w_" + k] = os.path.join(work, dst)
    base, inv = S.ase_files(sub, ses)
    aseNote = "not asked (asl.aseGrid false)"
    if S.aseGrid:
        if os.path.isfile(base) and os.path.isfile(inv):
            os.symlink(base, os.path.join(work, "ase_base.nii.gz"))
            write_aff12(inv, os.path.join(work, "ase_inv.aff12.1D"))
            # one resampling: cat_matvec's product of the ASE registration's inverse and xfm, in this order
            # (checked on bch046 against the two resamplings: M0 r 0.9996; the other order 0.9948)
            comp = T(["cat_matvec", "-ONELINE", "ase_inv.aff12.1D", "xfm.aff12.1D"])
            with open(os.path.join(work, "ase_xfm.aff12.1D"), "w") as fh:
                fh.write(comp.strip().splitlines()[-1] + "\n")
            for k in maps:
                dst = "ase_%s.nii.gz" % k
                T(["3dAllineate", "-1Dmatrix_apply", "ase_xfm.aff12.1D", "-source", out[k], "-master",
                   "ase_base.nii.gz", "-final", "linear", "-prefix", "afni_" + dst, "-overwrite"])
                on_grid_of(os.path.join(work, "afni_" + dst), base, os.path.join(work, dst))
                out["space-ase_" + k] = os.path.join(work, dst)
            aseNote = "made"
        else:
            aseNote = "no ASE registration yet (%s): run asl again after ase.preprocess" % os.path.relpath(
                inv, S.derivRoot)
    return out, aseNote


# ------------------------------------------------------------------ the stage
def stage_record_path(S, sub, ses):
    return os.path.join(S.perf_dir(sub, ses), prov.RECORD_DIR, STAGE_RECORD)


def outputs_state(S, sub, ses):
    """(all current?, [(output, state, reasons)]) from the stage record; an ASE-grid map now possible but not
    made counts as not current."""
    rp = stage_record_path(S, sub, ses)
    if not os.path.isfile(rp):
        return False, []
    rec = read_json(rp)
    rows, ok = [], True
    for ref in rec.get("outputs", []):
        p = prov.resolve_ref(ref, rp) if ref.startswith("bids:") else ref
        st, why = prov.status(p)
        rows.append((p, st, why))
        ok = ok and st == "current"
    runs = [os.path.basename(r)[:-len("_asl.nii.gz")] for r in S.raw_runs(sub, ses)]
    done = [r.get("run") for r in rec.get("runs", [])]
    if sorted(runs) != sorted(done):
        rows.append((S.perf_dir(sub, ses), "stale", ["the session's ASL runs changed (%s; made: %s)" % (
            ", ".join(runs) or "none", ", ".join(done) or "none")]))
        ok = False
    if S.aseGrid and any(r.get("aseGrid", "").startswith("no ASE registration") for r in rec.get("runs", [])):
        base, inv = S.ase_files(sub, ses)
        if os.path.isfile(inv):
            rows.append((S.perf_dir(sub, ses), "stale", ["the ASE registration exists now: the ASE-grid maps "
                                                         "can be made"]))
            ok = False
    return ok, rows


def sidecar(path, sources, description, extra=None):
    d = collections.OrderedDict([("Description", description), ("Sources", sources)])
    d.update(extra or {})
    stem = re.sub(r"(\.nii\.gz|\.aff12\.1D)$", "", path)
    write_json(stem + ".json", d)


DESCRIPTIONS = {
    "cbf": ("CBF (ml/100 g/min), oxford_asl, voxelwise calibration; the run's space", "ml/100g/min"),
    "att": ("Arterial transit time (s), oxford_asl; the run's space", "s"),
    "m0scan": ("Mean M0 (motion- and distortion-corrected); the run's space; registered to the anatomy", ""),
    "desc-brain_mask": ("oxford_asl's brain mask; the run's space", ""),
    "space-T1w_cbf": ("CBF (ml/100 g/min) on the anatomy's grid (one linear resampling)", "ml/100g/min"),
    "space-T1w_att": ("Arterial transit time (s) on the anatomy's grid", "s"),
    "space-ase_cbf": ("CBF (ml/100 g/min) on the ASE base's grid (ASL -> T1 -> ASE composed; one linear "
                      "resampling)", "ml/100g/min"),
    "space-ase_att": ("Arterial transit time (s) on the ASE base's grid", "s"),
}


def run_session(S, sub, ses, overwrite=False, log=print):
    tag = "[sub-%s ses-%s]" % (sub, ses)
    raws = S.raw_runs(sub, ses)
    if not raws:
        log("%s no ASL run (perf/*_asl.nii.gz): nothing to do" % tag)
        return None
    if not overwrite:
        ok, rows = outputs_state(S, sub, ses)
        if ok and rows:
            log("%s current (%d outputs); --overwrite to redo" % (tag, len(rows)))
            return None
        for p, st, why in rows:
            if st != "current":
                log("%s %s is %s: %s" % (tag, os.path.basename(p), st, "; ".join(why)))
    tgt = S.reg_target(sub, ses)
    if not os.path.isfile(tgt):
        raise AslError("no registration target %s: run the anatomy stage first" % os.path.relpath(tgt, S.derivRoot))
    plans = [plan_run(S, r) for r in raws]
    pdir = S.perf_dir(sub, ses)
    os.makedirs(pdir, exist_ok=True)
    code, warnings, outputs, runs = code_version(), [], [], []
    uri = lambda p, of: prov.bids_ref(p, of)                         # noqa: E731
    for P in plans:
        run = P["run"]
        if P["unconfirmed"]:
            warnings.append("%s: unconfirmed in the sidecar: %s" % (run, ", ".join(P["unconfirmed"])))
        work = tempfile.mkdtemp(prefix=".asl_%s_" % run, dir=S.derivRoot)
        T = Tools(S, work, log)
        try:
            T.which(["oxford_asl", "topup", "applytopup", "fslmerge", "3dvolreg", "3dAllineate", "cat_matvec"])
            made, aseNote = process_run(S, P, sub, ses, pdir, T, work, log, tag)
            inputs = [P["asl"], P["sidecar"], P["context"]] + (P["fieldmap"]["epis"] if P["fieldmap"] else [])
            regIn = inputs + [tgt]
            base, inv = S.ase_files(sub, ses)
            settings = collections.OrderedDict([
                ("oxford_asl", " ".join(P["oxfordAsl"])), ("volregOpts", " ".join(S.volregOpts)),
                ("topupConfig", S.topupConfig if P["fieldmap"] else ""), ("fsl", T.fsl_version())])
            regSet = dict(settings, regCost=S.regCost, regWarp=S.regWarp, regOpts=" ".join(S.regOpts))
            ox = os.path.join(pdir, run + "_oxford_asl")
            if os.path.isdir(ox):
                shutil.rmtree(ox)
            shutil.copytree(os.path.join(work, "oxasl"), ox, symlinks=True)
            for kind, src in made.items():
                ext = ".aff12.1D" if kind.endswith("_xfm") else ".nii.gz"
                dst = os.path.join(pdir, "%s_%s%s" % (run, kind, ext))
                if ext == ".nii.gz":
                    place(src, dst, log, tag)
                else:
                    shutil.copyfile(src, dst)
                ins = inputs if not (kind.startswith("space-") or kind.endswith("_xfm")) else regIn
                if kind.startswith("space-ase_"):
                    ins = regIn + [base, inv]
                desc, units = DESCRIPTIONS.get(kind, ("ASL-T1w registration (AFNI matrix: T1w grid to ASL)", ""))
                extra = collections.OrderedDict([("Units", units)] if units else [])
                if kind == "cbf":
                    extra.update([("OxfordAslOptions", P["oxfordAsl"]), ("Delays", P["delays"]),
                                  ("Repeats", P["repeats"]), ("Bolus", P["bolus"]), ("M0TR", P["m0TR"])])
                sidecar(dst, [uri(i, dst) for i in ins], desc, extra)
                prov.make_record(dst, "hemoAsl (%s)" % kind, ins,
                                 regSet if kind.startswith("space-") or kind.endswith("_xfm") else settings,
                                 code, STAGE)
                outputs.append(dst)
            log("%s %s: %s (ASE grid: %s)" % (tag, run, ", ".join(made), aseNote))
            runs.append(collections.OrderedDict([
                ("run", run), ("plan", collections.OrderedDict((k, v) for k, v in P.items()
                                                               if k not in ("asl", "sidecar", "context"))),
                ("commands", T.commands), ("aseGrid", aseNote), ("oxfordAslDir", uri(ox, stage_record_path(S, sub, ses)))]))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    rp = stage_record_path(S, sub, ses)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    rec = collections.OrderedDict([
        ("stage", STAGE), ("subject", sub), ("session", ses), ("made", now()), ("code", code),
        ("settings", S.settings), ("runs", runs), ("outputs", [uri(o, rp) for o in outputs]),
        ("warnings", warnings)])
    write_json(rp, rec)
    for w in warnings:
        log("%s warning: %s" % (tag, w))
    return rec


def cmd_check(S, ids, log=print):
    bad = 0
    for sub, ses in ids:
        if not S.raw_runs(sub, ses):
            log("[sub-%s ses-%s] no ASL run" % (sub, ses))
            continue
        ok, rows = outputs_state(S, sub, ses)
        if not rows:
            log("[sub-%s ses-%s] not made" % (sub, ses))
            bad += 1
            continue
        log("[sub-%s ses-%s] %s" % (sub, ses, "current" if ok else "NOT current"))
        for p, st, why in rows:
            if st != "current":
                log("  %-8s %s: %s" % (st, os.path.basename(p), "; ".join(why)))
        bad += 0 if ok else 1
    return 1 if bad else 0


def cmd_plan(S, ids, log=print):
    bad = 0
    for sub, ses in ids:
        for r in S.raw_runs(sub, ses):
            try:
                P = plan_run(S, r)
            except AslError as e:
                log("[sub-%s ses-%s] %s: %s" % (sub, ses, os.path.basename(r), e))
                bad += 1
                continue
            fm = P["fieldmap"]
            log("[sub-%s ses-%s] %s: %s, %d volumes: %d pairs (%s) at %s s x %s; M0 volumes %s (TR %g s)%s%s" % (
                sub, ses, P["run"], P["type"], P["volumes"], P["pairs"], P["order"],
                ",".join("%g" % d for d in P["delays"]), ",".join(map(str, P["repeats"])),
                ",".join(map(str, P["m0Volumes"])), P["m0TR"],
                "; left out %s" % dict(P["leftOut"]) if P["leftOut"] else "",
                "; topup from %d field map volume(s)" % len(fm["epis"]) if fm else "; no field map"))
            log("    oxford_asl %s" % " ".join(P["oxfordAsl"]))
            if P["unconfirmed"]:
                log("    unconfirmed: %s" % ", ".join(P["unconfirmed"]))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("command", choices=["run", "check", "plan"])
    ap.add_argument("--sessions", default="", help="sub-<s>_ses-<t> or source IDs, comma-separated [all with ASL]")
    ap.add_argument("--overwrite", action="store_true", help="redo sessions whose outputs are current")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
        S = Settings(cfg)
        import hemoAnat
        given = [s for s in a.sessions.split(",") if s]
        ids = anat_sessions(hemoAnat.Settings(cfg), given)
        if not given:
            ids = [(sub, ses) for sub, ses in ids if S.raw_runs(sub, ses)]
        if not ids:
            raise AslError("no sessions with an ASL run in %s" % S.bidsRoot)
        if a.command == "check":
            return cmd_check(S, ids)
        if a.command == "plan":
            return cmd_plan(S, ids)
        failed = []
        for sub, ses in ids:
            try:
                run_session(S, sub, ses, a.overwrite)
            except (AslError, AnatError) as e:
                print("[sub-%s ses-%s] FAILED: %s" % (sub, ses, e))
                failed.append("sub-%s_ses-%s" % (sub, ses))
        print("Done: %d session(s), %d failed%s" % (len(ids), len(failed),
                                                     (": " + ", ".join(failed)) if failed else ""))
        return 1 if failed else 0
    except (AslError, AnatError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
