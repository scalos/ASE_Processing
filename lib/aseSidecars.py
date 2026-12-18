"""aseSidecars.py: sidecars and directory manifests for the files of an ASE session (the viewer reads them).

Every NIfTI file of a session has a sidecar, <dir>/provenance/<name>.json: its provenance record
(hemoProvenance.py) with four more fields the FSLeyes viewer shows:

  description  one line, shown above everything else
  manifest     the directory manifest the file belongs to (path relative to the file's folder)
  frames       one row per volume: {"fields": [...], "rows": [[...], ...], "axis": {"field", "unit"}}
               (absent for 3D files; "axis" names the field the 1D plot uses as its x-axis)
  display      how FSLeyes shows it: overlayType (volume | label | mask), cmap, displayRange, lut
  encoding     (aseSorted only) how the values are stored: int16 + slope, 0 = no value

Every directory has a manifest: session_ase/manifest.json, motion_qc/manifest.json, and each fit run's
existing <outPref>_manifest.json. The pipeline writes all of these; the viewer only reads them, so the
rules that map file names to descriptions live here and nowhere else.

Commands (through hemoProvenance.py):
  session <session_ase>      sidecars for every NIfTI of the session (records it already has are kept and
                             only gain the description fields; files without one get a record marked
                             "provenance": "unknown"), then the session and motion_qc manifests
  fitrun <run folder>        sidecars for a fit run's NIfTI files, from its manifest: provenance records
                             (inputs with MD5s) when called right after the fit (aseFit.sh), or
                             --unknown for runs fitted earlier
  backfill <root>            session for each session under root, fitrun --unknown for each fit run
                             (files that already have a real record keep it)
  storage <root> [--csv f]   bytes per file class (raw, processed, segmentations, QC, fit runs,
                             aseSorted, sweep image sets, other) per session and in total
  compress <root> [--dryRun] gzip the .nii files of every fit run under root (a session, a subjects
                             folder, or one run): each is checked against the original before the .nii
                             is removed; the run's manifest paths and the provenance records that name a
                             file follow it (MD5s updated only where they matched the old file)

Python 3.6 or later, standard library only.
"""
import datetime
import glob
import hashlib
import gzip
import json
import os
import re
import struct
import sys

import hemoProvenance as prov

NIFTI_RE = re.compile(r"\.nii(\.gz)?$")


# ------------------------------------------------------------------ NIfTI header (standard library only)
def nifti_shape(path):
    """The image dimensions (tuple) from a NIfTI-1 header, or None if it cannot be read."""
    try:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rb") as f:
            h = f.read(348)
    except (OSError, EOFError):
        return None
    if len(h) < 348:
        return None
    for end in ("<", ">"):
        if struct.unpack(end + "i", h[:4])[0] == 348:
            dim = struct.unpack(end + "8h", h[40:56])
            n = max(0, min(dim[0], 7))
            return tuple(dim[1:1 + n])
    return None


def n_volumes(path):
    s = nifti_shape(path)
    if not s:
        return None
    return s[3] if len(s) > 3 else 1


def stem(path):
    return prov.stem(path)


def now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def as_list(v):
    """MATLAB's jsonencode writes a one-element array as a scalar and an empty one as []."""
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


# ------------------------------------------------------------------ display presets
def disp(cmap=None, rng=None, kind="volume", lut=None):
    d = {"overlayType": kind}
    if cmap:
        d["cmap"] = cmap
    if rng is not None:
        d["displayRange"] = list(rng)
    if lut:
        d["lut"] = lut
    return d


GREY = disp("greyscale")
MASK = disp("greyscale", (0, 1))
LABEL = disp(kind="label", lut="freesurfercolorlut")
DIVERGING = "brain_colours_diverging_bwr"     # blue-white-red, as MATLAB's [b; w; r] maps
RAINBOW = "brain_colours_x_rain"              # in place of MATLAB's parula
HOT = "hot"


# ------------------------------------------------------------------ session file names (the settings)
_CFG = None


def use_settings(cfg):
    """Use these merged settings (lib/hemoConfig.py load) for the session file names."""
    global _CFG
    _CFG = cfg


def settings():
    global _CFG
    if _CFG is None:
        import hemoConfig
        _CFG = hemoConfig.load()
    return _CFG


def name(key):
    """A session file setting (session-relative), e.g. name("hdrFileName")."""
    return settings()["ase"]["files"][key]


# ------------------------------------------------------------------ session files
def _frames_from_header(session, echo):
    """One row per raw frame of an echo (acquisition order) from ase_hdr.json (+ ase_frame_use.1D)."""
    try:
        with open(os.path.join(session, name("hdrFileName"))) as f:
            h = json.load(f)
    except (OSError, ValueError):
        return None
    echos = h.get("echos")
    if isinstance(echos, dict):
        echos = [echos]
    e = [x for x in echos or [] if int(x.get("echo", -1)) == int(echo)]
    if not e:
        return None
    e = e[0]
    dte = as_list(e.get("dTE_ms"))
    zm = as_list(e.get("ZMoment"))
    try:
        nSweep = int(round(float(e["MaxDTE_ms"]) / float(e["StepDTE_ms"]))) + 1
    except (KeyError, ValueError, ZeroDivisionError):
        return None
    nReps = (len(dte) - len(dte) % nSweep) // nSweep      # readASEHeader: z-shim frames = the remainder
    use = None
    fu = os.path.join(session, name("frameUseName"))
    if os.path.isfile(fu):
        with open(fu) as f:
            vals = [l.split()[0] for l in f if l.strip() and not l.lstrip().startswith("#")]
        if len(vals) == len(dte):
            use = [float(v) != 0 for v in vals]
    rows = []
    for i, d in enumerate(dte):
        sweep = i < nSweep * nReps
        rows.append([d, (i // nSweep) + 1 if sweep else 0, "sweep" if sweep else "zshim",
                     zm[i] if i < len(zm) else 0, (not use[i]) if use else False])
    return {"fields": ["dTE_ms", "rep", "block", "zMoment", "excluded"], "rows": rows,
            "axis": {"field": "dTE_ms", "unit": "ms"}}


def _echo_of_series(session, series):
    try:
        with open(os.path.join(session, name("hdrFileName"))) as f:
            h = json.load(f)
    except (OSError, ValueError):
        return None
    echos = h.get("echos")
    if isinstance(echos, dict):
        echos = [echos]
    for e in echos or []:
        if str(e.get("series", "")).lstrip("0") == str(series).lstrip("0"):
            return e.get("echo")
    return None


SEG_NAMES = {"aparc_aseg": "aparc+aseg", "wmparc": "wmparc", "bstem": "brainstem", "aseg": "aseg",
             "wmgmbs": "WM / GM / brainstem"}

# (pattern on the path relative to session_ase, function(match, session) -> (description, display, frames))
SESSION_RULES = [
    (r"ase_(\d+)$", lambda m, s: ("converted echo series %s (raw frames, acquisition order)" % m.group(1), GREY,
                                  _frames_from_header(s, _echo_of_series(s, m.group(1)) or 0))),
    (r"ase_e(\d+)_proc$", lambda m, s: ("motion-corrected echo %s, acquisition order" % m.group(1), GREY,
                                        _frames_from_header(s, m.group(1)))),
    (r"ase_base$", lambda m, s: ("registration and motion reference: one raw echo-1 spin echo", GREY, None)),
    (r"ase_base_al$", lambda m, s: ("ASE base registered to the anatomy (anatomy grid)", GREY, None)),
    (r"ase_brain_mask$", lambda m, s: ("whole-brain mask on the ASE grid (1 = brain)", MASK, None)),
    (r"anat_fs_T1(_al)?$", lambda m, s: ("FreeSurfer T1", GREY, None)),
    (r"anat_fs_brain(_al)?$", lambda m, s: ("registration target: T1 x step(aseg), unifized", GREY, None)),
    (r"anat_fs_brainmask(_al)?$", lambda m, s: ("FreeSurfer skull-stripped brain (brainmask.mgz)", GREY, None)),
    (r"anat_fs_xvent_mask(_al)?$", lambda m, s: ("tissue mask: aparc+aseg > 0 without non-tissue labels (CSF, ventricles, choroid plexus, vessels, exterior)",
                                                 MASK, None)),
    (r"anat_fs_tissueFrac(_al)?$", lambda m, s: ("SynthSeg tissue fraction", MASK, None)),
    (r"anat_fs_xvent_mask(_al)?_ase$", lambda m, s: ("tissue fraction on the ASE grid ((CSF) criterion of the "
                                                     "quality mask, bit 4)", MASK, None)),
    (r"anat_fs_(aparc_aseg|wmparc|bstem|aseg|wmgmbs)(_al)?_ase$",
     lambda m, s: ("%s segmentation in ASE space (1 mm grid; ROI membership is sampled from it)"
                   % SEG_NAMES[m.group(1)], LABEL, None)),
    (r"anat_fs_(aparc_aseg|wmparc|bstem|aseg|wmgmbs)(_al)?$",
     lambda m, s: ("FreeSurfer %s segmentation (anatomy grid)" % SEG_NAMES[m.group(1)], LABEL, None)),
    (r"motion_qc/anchors_(raw|mc)$", lambda m, s: ("echo-1 anchor frames, %s (4D)" % _rawmc(m.group(1)), GREY, None)),
    (r"motion_qc/anchors_std_(raw|mc)$", lambda m, s: ("standard deviation of the echo-1 anchor frames, %s"
                                                       % _rawmc(m.group(1)), disp(HOT), None)),
    (r"motion_qc/repdiff_(raw|mc)$", lambda m, s: ("each sweep frame of repetition r minus the same frame of "
                                                   "repetition 1, echo 1 %s" % _rawmc(m.group(1)),
                                                   disp(DIVERGING), None)),
    (r"motion_qc/repdiff_rms_(raw|mc)$", lambda m, s: ("RMS over frames of the repetition differences, echo 1 %s"
                                                       % _rawmc(m.group(1)), disp(HOT), None)),
    (r"sweeps/([^/]+)/ase_e(\d+)_proc_sw-(.+?)-(corr|raw)(-w(\d+))?$",
     lambda m, s: ("sweep %s image set, echo %s, %s%s" % (m.group(1), m.group(2),
                                                         "motion-corrected" if m.group(4) == "corr" else "raw",
                                                         ", anchor window %s ms" % m.group(6) if m.group(6) else ""),
                   GREY, _frames_from_header(s, m.group(2)))),
    (r"sweeps/([^/]+)/ase_e(\d+)_proc_(.+)$",
     lambda m, s: ("echo %s as fitted by sweep condition %s (link to its image set)" % (m.group(2), m.group(3)),
                   GREY, _frames_from_header(s, m.group(2)))),
]
SESSION_RULES = [(re.compile(p), f) for p, f in SESSION_RULES]


def _rawmc(x):
    return "raw" if x == "raw" else "motion-corrected"


def describe_session_file(session, rel):
    """(description, display, frames) for a session NIfTI, by its path relative to session_ase, or else by
    its name alone (files in the session subfolders: raw/, preproc/, anat/, ...)."""
    key = NIFTI_RE.sub("", rel.replace(os.sep, "/"))
    qc = name("motionQCDir")
    if qc and qc != "motion_qc" and key.startswith(qc + "/"):
        key = "motion_qc/" + key[len(qc) + 1:]                 # the rules name the default folder
    for k in (key, key.rsplit("/", 1)[-1]):
        for rx, fn in SESSION_RULES:
            m = rx.match(k)
            if m:
                return fn(m, session)
    return None, None, None


def session_niftis(session):
    """NIfTI files of a session folder: top level, each subfolder (raw/, preproc/, anat/, motion_qc/ ...)
    and sweeps/<name>/ (not fit runs)."""
    fits = settings()["ase"]["files"]["fitsSubdir"]
    out = []
    for pat in ("*.nii", "*.nii.gz", "*/*.nii", "*/*.nii.gz", "sweeps/*/*.nii", "sweeps/*/*.nii.gz"):
        out += [f for f in glob.glob(os.path.join(session, pat))
                if os.path.relpath(f, session).split(os.sep)[0] not in (fits, "provenance")]
    return sorted(set(out))


def _in_qc(session, f):
    return os.path.dirname(f) == os.path.join(session, name("motionQCDir"))


def _in_sweeps(session, f):
    return os.path.relpath(f, session).split(os.sep)[0] == "sweeps"


def annotate_file(path, description, display, frames, manifest, extra=None):
    fields = {"manifest": prov.absolute(manifest, os.path.dirname(os.path.abspath(path)))}
    if description:
        fields["description"] = description
    if display:
        fields["display"] = display
    if frames is not None:
        nv = n_volumes(path)
        if nv is None or nv == len(frames["rows"]):
            fields["frames"] = frames
        else:
            print("note: %s has %s volumes, its frame table %d rows: frames left out"
                  % (path, nv, len(frames["rows"])), file=sys.stderr)
    if extra:
        fields.update(extra)
    rec = prov.load_record(path)
    if rec is None:
        fields["described"] = now()
    return prov.annotate(path, fields)


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _settings_files(session):
    out = {}
    for f in sorted(glob.glob(os.path.join(session, "*_settings.txt")) +
                    glob.glob(os.path.join(session, "*", "*_settings.txt"))):
        with open(f) as fh:
            out[prov.absolute(f)] = [l.rstrip("\n") for l in fh if l.strip()]
    return out


def _file_entry(path, base):
    rec = prov.load_record(path) or {}
    e = {"file": prov.absolute(path), "bytes": os.path.getsize(path)}
    for k in ("description", "madeBy", "made"):
        if rec.get(k):
            e[k] = rec[k]
    if prov.is_unknown_record(rec) or not rec:
        e["provenance"] = "unknown"
    sh = nifti_shape(path)
    if sh:
        e["shape"] = list(sh)
    return e


def write_manifest(path, man):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(man, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def session_manifest(session, files):
    hdr = _read_json(os.path.join(session, name("hdrFileName"))) or {}
    echos = hdr.get("echos")
    if isinstance(echos, dict):
        echos = [echos]
    acq = {}
    if hdr:
        acq = {"B0_T": hdr.get("B0_T"), "MagneticFieldStrength": hdr.get("MagneticFieldStrength"),
               "echos": [{k: e.get(k) for k in ("echo", "series", "EchoTime_ms", "nFrames", "MaxDTE_ms",
                                                 "StepDTE_ms", "SliceThickness_mm") if k in e} for e in echos or []]}
    dec = _read_json(os.path.join(session, name("motionDecisionName")))
    motion = None
    if dec:
        motion = {k: dec.get(k) for k in ("motionMode", "decision", "applied", "reason", "metric_vox", "metric_mm",
                                         "worstFrame", "anchorFrames", "excludedFrames", "nExcluded",
                                         "repetitionsDropped", "baseFrame", "brainMask", "settings", "created")
                  if k in dec}
    stages = {}
    for f in files:
        rec = prov.load_record(f) or {}
        mb = rec.get("madeBy")
        if mb and mb != "unknown":
            st = stages.setdefault(mb, {"files": [], "last": None})
            st["files"].append(prov.absolute(f))
            if rec.get("made") and (st["last"] is None or rec["made"] > st["last"]):
                st["last"] = rec["made"]
    fits = fit_runs(session)
    return {"kind": "session", "written": now(), "session": session_id_of(session),
            "acquisition": acq, "stages": stages, "settings": _settings_files(session), "motion": motion,
            "fitRuns": [prov.absolute(d) for d in fits],
            "layout": layout_record(session),
            "files": [_file_entry(f, session) for f in files if not _in_qc(session, f) and not _in_sweeps(session, f)]}


def layout_record(session):
    """The session's layout for the manifest: its folders and the names the settings give each file (patterns
    kept), plus what an earlier migration recorded (old -> new names) from the manifest already there."""
    import hemoConfig
    cfg = settings()
    rec = {"folders": hemoConfig.session_dirs(cfg), "names": hemoConfig.session_files(cfg)}
    old = _read_json(os.path.join(session, "manifest.json")) or {}
    mig = (old.get("layout") or {}).get("migrations")
    if mig:
        rec["migrations"] = mig
    return rec


def motion_qc_manifest(session, files):
    dec = _read_json(os.path.join(session, name("motionDecisionName"))) or {}
    return {"kind": "motion_qc", "written": now(),
            "anchorFrames": dec.get("anchorFrames"), "settings": dec.get("settings"),
            "decision": dec.get("decision"),
            "files": [_file_entry(f, os.path.join(session, name("motionQCDir"))) for f in files]}


def do_session(session, quiet=False):
    session = os.path.abspath(session)
    if not os.path.isdir(session):
        sys.exit("aseSidecars session: not a folder: %s" % session)
    files = session_niftis(session)
    n = 0
    for f in files:
        rel = os.path.relpath(f, session)
        desc, display, frames = describe_session_file(session, rel)
        if os.path.islink(f) and not desc:
            desc = "link to %s" % os.readlink(f)
        man = os.path.join(session, "manifest.json")
        if _in_qc(session, f):
            man = os.path.join(session, name("motionQCDir"), "manifest.json")
        annotate_file(f, desc, display, frames, man)
        n += 1
    write_manifest(os.path.join(session, "manifest.json"), session_manifest(session, files))
    qc = [f for f in files if _in_qc(session, f)]
    if qc:
        write_manifest(os.path.join(session, name("motionQCDir"), "manifest.json"), motion_qc_manifest(session, qc))
    if not quiet:
        print("%s: %d sidecar(s), manifest.json%s" % (session, n, " and %s/manifest.json" % name("motionQCDir") if qc else ""))
    return n


# ------------------------------------------------------------------ fit runs
FIT_MAPS = {
    "OEF": ("oxygen extraction fraction (clipped to physBd_OEF)", disp(DIVERGING, (0, 1))),
    "R2P": ("R2' (1/s; clipped to physBd_R2P)", disp(RAINBOW, (0, 15))),
    "vCBV": ("venous CBV (fraction; clipped to physBd_vCBV)", disp("red-yellow", (0, 0.15))),
    "R2": ("R2 (1/s; clipped to physBd_R2)", disp(RAINBOW, (0, 30))),
    "imErr": ("RMS misfit of the full ASE model over the used frames (normalized by mean signal when normErr)",
              disp(HOT)),
    "RMS_L": ("long-regime fit RMS (log space)", disp(HOT, (0, 0.1))),
    "RMS_S": ("short-regime fit RMS (log space)", disp(HOT, (0, 0.1))),
    "CoeffsLong": ("long-regime fit coefficients, one volume each", GREY),
    "CoeffsShort": ("short-regime fit coefficients, one volume each", GREY),
    "aseSorted": ("ASE data as fitted: frames in manifest order, z-shim corrected when dBCorr", GREY),
    "qualityMask": ("voxel quality mask: 1 = kept, 0 = excluded", MASK),
    "qualityFlags": ("voxel quality flags: bit b set = criterion b failed (computeVoxelQuality)",
                     disp("hsv", (0, 1023))),
    "imErrS0": ("imErr / S0: unnormalized full-model RMS misfit / echo-1 spin-echo signal (quality bit 10)", MASK),
    "csfFrac": ("(CSF) fraction: share of the voxel that is not brain tissue by FreeSurfer labels: mostly CSF, also vessels, choroid plexus, exterior (1 - tissue fraction)", MASK),
    "GzJoint": ("through-slice gradient Gz, joint fit of all echoes (uT/m; used for the correction)",
                disp(DIVERGING, (-100, 100))),
    "zshimFracLow": ("fraction of used long frames with F < zshim_Fmin", disp(HOT, (0, 1))),
    "vCBV_quad": ("vCBV from the short-regime curvature (fraction)", disp("red-yellow", (0, 0.15))),
    "vCBV_SE": ("standard error of vCBV", disp(HOT)),
    "vCBVquad_SE": ("standard error of vCBV_quad", disp(HOT)),
    "vCBV_z": ("z of vCBV - vCBV_quad", disp(DIVERGING, (-5, 5))),
    "kZ": ("short-regime curvature k / SE(k)", disp(DIVERGING, (-5, 5))),
    "R2P_e1": ("echo-1 long-regime R2' (1/s)", disp(RAINBOW, (0, 15))),
    "R2P_e2": ("echo-2 long-regime R2' (1/s)", disp(RAINBOW, (0, 15))),
    "R2P_Fstat": ("F statistic, joint against per-echo R2'", disp(HOT, (0, 50))),
}
FIT_PER_ECHO = {
    "sigma": ("repetition noise sigma, echo %s (signal units)", disp(HOT)),
    "SNR": ("spin-echo SNR (signal / sigma), echo %s", disp(RAINBOW, (0, 200))),
    "Gz": ("through-slice gradient Gz, echo %s (uT/m)", disp(DIVERGING, (-100, 100))),
    "zshimAmp": ("z-shim profile amplitude, echo %s", GREY),
    "zshimAtten": ("measured attenuation y(M=0)/A, echo %s", disp(HOT, (0, 1))),
    "zshimEdge": ("z-shim edge bits, echo %s (1 = grid edge, 2 = peak outside the sampled moments)",
                  disp("hsv", (0, 3))),
}


def describe_fit_key(key):
    if key in FIT_MAPS:
        return FIT_MAPS[key]
    m = re.match(r"(.+)_e(\d+)$", key)
    if m and m.group(1) in FIT_PER_ECHO:
        d, dsp = FIT_PER_ECHO[m.group(1)]
        return d % m.group(2), dsp
    m = re.match(r"(.+)_raw$", key)
    if m and m.group(1) in FIT_MAPS:
        d, dsp = FIT_MAPS[m.group(1)]
        return d.split(" (clipped")[0] + ", unclipped", dsp
    return None, None


FIT_GROUPS = ("maps", "model", "quality", "zshim", "tables")   # a fit run's folders (ase.fit.fitOutputs)


def resolve_nifti(path, base):
    """A manifest path as it exists here: relative paths from base; the fit wrote paths without extension
    before 2026-12-08 (niftiwrite added .nii) and with .nii.gz since; the run may also have moved (mirror),
    so the file name is looked up in base as well."""
    cands = [path] if os.path.isabs(path) else [os.path.join(base, path)]
    cands.append(os.path.join(base, os.path.basename(path)))
    cands += [os.path.join(base, g, os.path.basename(path)) for g in FIT_GROUPS]   # runs since 2026-12-14
    for c in cands:
        b = NIFTI_RE.sub("", c)
        for x in (c, b + ".nii.gz", b + ".nii"):
            if os.path.isfile(x):
                return x
    return None


def find_fit_manifest(run):
    m = sorted(glob.glob(os.path.join(run, "*_manifest.json")))
    return m[0] if m else None


def fit_frames(man, key, path):
    """Frame tables of aseSorted and the coefficient files."""
    if key == "aseSorted":
        taus = as_list(man.get("taus_full"))
        n = len(taus)
        te = as_list(man.get("TEs_full"))
        echo = as_list(man.get("frameEcho"))
        src = as_list(man.get("frameSrc"))
        use = as_list(man.get("usePts_full"))
        short = set(int(i) for i in as_list(man.get("shortInds_good")))
        long_ = set(int(i) for i in as_list(man.get("longInds_good")))
        rows = []
        for i in range(n):
            reg = "short" if (i + 1) in short else "long" if (i + 1) in long_ else "none"
            used = bool(use[i]) if i < len(use) else True
            rows.append([taus[i], te[i] if i < len(te) else None, echo[i] if i < len(echo) else None,
                         int(src[i]) - 1 if i < len(src) and src[i] is not None else None, reg, used])
        return {"fields": ["tau_ms", "TE_ms", "echo", "srcVolume", "regime", "used"], "rows": rows,
                "axis": {"field": "tau_ms", "unit": "ms"}}
    if key in ("CoeffsLong", "CoeffsShort"):
        nv = n_volumes(path) or 0
        if key == "CoeffsLong":
            names = (["intercept: ln C + vCBV", "R2 (1/s)", "R2' (1/s)"] if nv == 3
                     else ["intercept: ln C + vCBV - R2*TE", "R2' (1/s)"])
        else:
            names = ["intercept: ln C (- R2*TE1 removed)", "k (1/s^2): curvature of ln S in tau^2"][:nv]
        if len(names) != nv:
            return None
        return {"fields": ["coefficient"], "rows": [[x] for x in names]}
    return None


def fit_inputs(man, cfg):
    """Input files of a fit run (absolute paths as the fit saw them)."""
    fo = man.get("fitOpts") or {}
    ins = [man.get("hdr_File")] + as_list(man.get("sorted_ASE_Files"))
    for k in ("frameUseFile", "brainMaskFile"):
        ins.append(fo.get(k) or (cfg or {}).get(k))
    for k in ("segFiles", "segLUTs", "qualityMaskFiles"):
        ins += as_list(fo.get(k) or (cfg or {}).get(k))
    seen, out = set(), []
    for i in ins:
        if isinstance(i, list):
            i = i[0] if i else None
        if i and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def do_fitrun(run, unknown=False, code=None, quiet=False, keep_real=False):
    run = os.path.abspath(run)
    mpath = find_fit_manifest(run)
    if not mpath:
        print("note: %s has no *_manifest.json (unfinished or failed run): skipped" % run, file=sys.stderr)
        return 0
    man = _read_json(mpath)
    if man is None:
        print("note: %s cannot be read: skipped" % mpath, file=sys.stderr)
        return 0
    cfg = _read_json(os.path.join(run, "config_resolved.json"))
    paths = man.get("paths") or {}
    md5cache = {}

    def md5_of(p):
        if p not in md5cache:
            md5cache[p] = prov.md5(p)
        return md5cache[p]

    inputs = []
    if not unknown:
        for i in fit_inputs(man, cfg):
            if os.path.isfile(i):
                inputs.append({"file": prov.absolute(i, run), "md5": md5_of(i)})
            else:
                print("note: fit input not found (left out of the records): %s" % i, file=sys.stderr)
    made = man.get("runTimestamp")
    try:
        made = datetime.datetime.strptime(str(made), "%Y%m%d_%H%M%S").isoformat()
    except ValueError:
        pass
    n = 0
    for key, p in sorted(paths.items()):
        if not isinstance(p, str):
            continue
        f = resolve_nifti(p, run)
        if not f or not NIFTI_RE.search(f):
            continue
        desc, display = describe_fit_key(key)
        fields = {"manifest": prov.absolute(mpath), "fitKey": key}
        if desc:
            fields["description"] = desc
        if display:
            fields["display"] = display
        fr = fit_frames(man, key, f)
        if fr is not None:
            fields["frames"] = fr
        if key == "aseSorted" and man.get("aseSorted"):
            fields["encoding"] = man["aseSorted"]
        old = prov.load_record(f)
        if unknown or (keep_real and old is not None and not prov.is_unknown_record(old)):
            if old is None:
                fields["described"] = now()
                fields["madeBy"] = "ASE_fitting"
            prov.annotate(f, fields)
        else:
            rec = {"file": prov.absolute(f), "madeBy": "ASE_fitting", "made": made, "code": code or "unknown",
                   "settings": {"run": os.path.basename(run)}, "inputs": inputs, "output": {"md5": md5_of(f)}}
            rec.update(fields)
            prov.save_record(f, rec)
        n += 1
    if not quiet:
        print("%s: %d sidecar(s)%s" % (run, n, " (provenance unknown)" if unknown else ""))
    s = session_above(run)
    if s:
        refresh_fit_runs(s)
    return n


def session_above(path):
    """The nearest folder above path with a session manifest (kind session), or None."""
    d = os.path.dirname(os.path.abspath(path))
    while d != os.path.dirname(d):
        if (_read_json(os.path.join(d, "manifest.json")) or {}).get("kind") == "session":
            return d
        d = os.path.dirname(d)
    return None


def refresh_fit_runs(session):
    """Bring the session manifest's fitRuns up to date (after a fit: the manifest is written at preprocessing).
    The fits folder is listed at the time of writing, so fits finishing together all end up listed. A folder
    without a session manifest (kind session) is left alone."""
    mf = os.path.join(session, "manifest.json")
    man = _read_json(mf)
    if not isinstance(man, dict) or man.get("kind") != "session":
        return False
    runs = [prov.absolute(d) for d in fit_runs(session)]
    if man.get("fitRuns") == runs:
        return False
    man["fitRuns"] = runs
    write_manifest(mf, man)
    return True


# ------------------------------------------------------------------ sessions under a root
def session_id_of(session):
    """The session ID of a session's modality folder: sub-<s>_ses-<t> from .../sub-<s>/ses-<t>/<folder>."""
    ses = os.path.dirname(os.path.abspath(session))
    sub = os.path.dirname(ses)
    b, s = os.path.basename(ses), os.path.basename(sub)
    if b.startswith("ses-") and s.startswith("sub-"):
        return "%s_%s" % (s, b)
    return b


def sessions_under(root, aseSubjDir="ase"):
    """The ASE folders of every session under root (<root>/sub-*/ses-*/<aseSubjDir>), or root itself."""
    root = os.path.abspath(root)
    if glob.glob(os.path.join(root, "ase_hdr.json")) or os.path.basename(root) == aseSubjDir:
        return [root]
    return sorted(d for d in glob.glob(os.path.join(root, "sub-*", "ses-*", aseSubjDir)) if os.path.isdir(d))


def fit_runs(session):
    return sorted(d for d in glob.glob(os.path.join(session, settings()["ase"]["files"]["fitsSubdir"], "*"))
                  if os.path.isdir(d))


# ------------------------------------------------------------------ compress old fit runs
def gzip_verified(src):
    """src (.nii) -> src.gz, checked by decompressing; src removed. Returns (new path, old md5, new md5)."""
    dst = src + ".gz"
    tmp = dst + ".tmp_%d" % os.getpid()
    old = prov.md5(src)
    try:
        with open(src, "rb") as fi, gzip.open(tmp, "wb", compresslevel=6) as fo:
            for chunk in iter(lambda: fi.read(1 << 20), b""):
                fo.write(chunk)
        h = hashlib.md5()
        with gzip.open(tmp, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != old:
            raise IOError("decompressed copy of %s differs from it" % src)
        st = os.stat(src)
        os.utime(tmp, (st.st_atime, st.st_mtime))
        os.replace(tmp, dst)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.remove(src)
    return dst, old, prov.md5(dst)


def _relink_value(v, base, moved):
    """A manifest string naming a moved file (with .nii or no extension), rewritten to the .nii.gz."""
    if not isinstance(v, str) or not v:
        return v
    p = v if os.path.isabs(v) else os.path.join(base, v)
    p = os.path.normpath(p)
    key = p if p.endswith(".nii") else p + ".nii"
    if key in moved:
        return prov.absolute((v[:-4] if v.endswith(".nii") else v) + ".nii.gz", base)
    return v


def _relink(x, base, moved):
    if isinstance(x, dict):
        return dict((k, _relink(v, base, moved)) for k, v in x.items())
    if isinstance(x, list):
        return [_relink(v, base, moved) for v in x]
    return _relink_value(x, base, moved)


def _fix_records(session, moved):
    """Provenance records under session naming a moved file: file names follow; MD5s that matched the old
    file become the new file's (a record that was stale stays stale)."""
    n = 0
    for dp, dn, fn in os.walk(session):
        if os.path.basename(dp) != prov.RECORD_DIR:
            continue
        owner_dir = os.path.dirname(dp)
        for f in fn:
            if not f.endswith(".json"):
                continue
            rp = os.path.join(dp, f)
            rec = _read_json(rp)
            if not isinstance(rec, dict):
                continue
            changed = False
            me = os.path.normpath(os.path.join(owner_dir, rec.get("file") or ""))
            if me in moved:
                new, old, newmd5 = moved[me]
                rec["file"] = prov.absolute(new)
                out = rec.get("output")
                if isinstance(out, dict) and out.get("md5") == old:
                    out["md5"] = newmd5
                changed = True
            for inp in rec.get("inputs") or []:
                if not isinstance(inp, dict) or not inp.get("file"):
                    continue
                p = inp["file"] if os.path.isabs(inp["file"]) else os.path.join(owner_dir, inp["file"])
                p = os.path.normpath(p)
                if p in moved:
                    new, old, newmd5 = moved[p]
                    inp["file"] = prov.absolute(inp["file"] + ".gz", owner_dir)
                    if inp.get("md5") == old:
                        inp["md5"] = newmd5
                    changed = True
            if changed:
                tmp = rp + ".tmp"
                with open(tmp, "w") as fh:
                    json.dump(rec, fh, indent=2)
                    fh.write("\n")
                os.replace(tmp, rp)
                n += 1
    return n


def compress_run(run, dry=False):
    """gzip a fit run's .nii files; returns (files, bytes before, bytes after, moved {old: (new, md5, md5)})."""
    moved, before, after = {}, 0, 0
    for f in sorted(glob.glob(os.path.join(run, "*.nii"))):
        if os.path.islink(f) or os.path.exists(f + ".gz"):
            continue
        sz = os.path.getsize(f)
        if sz < 352:                                  # a placeholder (asesync) or an empty file
            continue
        before += sz
        if dry:
            moved[os.path.normpath(f)] = (f + ".gz", None, None)
            continue
        new, old, newmd5 = gzip_verified(f)
        after += os.path.getsize(new)
        moved[os.path.normpath(f)] = (new, old, newmd5)
    if moved and not dry:
        for m in glob.glob(os.path.join(run, "*_manifest.json")) + glob.glob(os.path.join(run, "config_resolved.json")):
            data = _read_json(m)
            if data is None:
                continue
            new = _relink(data, run, moved)
            if new != data:
                write_manifest(m, new)
    return len(moved), before, after, moved


def cmd_compress(a):
    root = os.path.abspath(a.root)
    if os.path.basename(os.path.dirname(root)) == "fits":
        targets = [(os.path.dirname(os.path.dirname(root)), [root])]
    else:
        targets = [(s, fit_runs(s)) for s in sessions_under(root, a.aseSubjDir)]
    tot_n, tot_b, tot_a = 0, 0, 0
    for session, runs in targets:
        moved_all = {}
        for r in runs:
            n, b, af, moved = compress_run(r, a.dryRun)
            if n:
                print("%s: %d file(s), %s%s" % (os.path.relpath(r, os.path.dirname(session)), n, human(b),
                                                "" if a.dryRun else " -> %s" % human(af)))
            tot_n, tot_b, tot_a = tot_n + n, tot_b + b, tot_a + af
            moved_all.update(moved)
        if moved_all and not a.dryRun:
            k = _fix_records(session, moved_all)
            if k and not a.quiet:
                print("%s: %d provenance record(s) updated" % (session, k))
    if a.dryRun:
        print("would compress %d file(s), %s" % (tot_n, human(tot_b)))
    else:
        print("compressed %d file(s): %s -> %s" % (tot_n, human(tot_b), human(tot_a)))
    return 0


# ------------------------------------------------------------------ storage report
STORAGE_CLASSES = ["raw", "processed", "segmentations", "anatomy", "qc", "fit maps", "aseSorted", "fit other",
                   "sweep image sets", "other"]


def storage_class(rel):
    r = rel.replace(os.sep, "/")
    b = os.path.basename(r)
    if r.startswith("fits/"):
        if "_aseSorted" in b:
            return "aseSorted"
        return "fit maps" if NIFTI_RE.search(b) else "fit other"
    if r.startswith("sweeps/"):
        return "sweep image sets" if NIFTI_RE.search(b) else "other"
    if r.startswith("motion_qc/") or b == "motion_report.png":
        return "qc"
    if re.match(r"ase_\d+\.nii", b):
        return "raw"
    if re.match(r"ase_e\d+_proc", b) or b.startswith("ase_base"):
        return "processed"
    if re.match(r"anat_fs_.*_ase\.nii", b):
        return "segmentations"
    if b.startswith("anat_fs_"):
        return "anatomy"
    return "other"


def storage_session(session):
    sizes = dict((c, 0) for c in STORAGE_CLASSES)
    for dp, dn, fn in os.walk(session):
        for f in fn:
            p = os.path.join(dp, f)
            if os.path.islink(p):
                continue
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            sizes[storage_class(os.path.relpath(p, session))] += sz
    return sizes


def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or u == "TB":
            return ("%.0f %s" if u == "B" else "%.1f %s") % (n, u)
        n /= 1000.0


def do_storage(args):
    sessions = sessions_under(args.root, args.aseSubjDir)
    if not sessions:
        sys.exit("hemoProvenance storage: no session folders under %s" % args.root)
    tot = dict((c, 0) for c in STORAGE_CLASSES)
    rows = []
    for s in sessions:
        sz = storage_session(s)
        rows.append((s, sz))
        for c in STORAGE_CLASSES:
            tot[c] += sz[c]
    used = [c for c in STORAGE_CLASSES if tot[c] > 0]
    w = max([len(os.path.relpath(s, args.root)) for s, _ in rows] + [7])
    print(("%-" + str(w) + "s") % "session" + "".join("%18s" % c for c in used) + "%12s" % "total")
    for s, sz in rows:
        print(("%-" + str(w) + "s") % os.path.relpath(s, args.root)
              + "".join("%18s" % human(sz[c]) for c in used) + "%12s" % human(sum(sz.values())))
    if len(rows) > 1:
        print(("%-" + str(w) + "s") % "total" + "".join("%18s" % human(tot[c]) for c in used)
              + "%12s" % human(sum(tot.values())))
    if args.csv:
        with open(args.csv, "w") as f:
            f.write("session," + ",".join(STORAGE_CLASSES) + ",total\n")
            for s, sz in rows:
                f.write("%s,%s,%d\n" % (prov.absolute(s), ",".join(str(sz[c]) for c in STORAGE_CLASSES),
                                        sum(sz.values())))
    return 0


# ------------------------------------------------------------------ command line
def _settings_args(a):
    if getattr(a, "config", None) or getattr(a, "sets", None):
        import hemoConfig
        use_settings(hemoConfig.load(a.config, a.sets or ()))


def cmd_session(a):
    _settings_args(a)
    do_session(a.session)
    return 0


def cmd_fitrun(a):
    do_fitrun(a.run, unknown=a.unknown, code=a.code)
    return 0


def cmd_backfill(a):
    sessions = sessions_under(a.root, a.aseSubjDir)
    if not sessions:
        sys.exit("hemoProvenance backfill: no session folders under %s" % a.root)
    for s in sessions:
        for r in fit_runs(s):
            do_fitrun(r, keep_real=True, unknown=True, quiet=a.quiet)
        do_session(s, quiet=a.quiet)
    return 0


def add_commands(sub):
    s = sub.add_parser("session", help="sidecars for every NIfTI of a session folder, and its manifests")
    s.add_argument("session")
    s.add_argument("--config", help="study file (lib/hemoConfig.py); default $HEMO_CONFIG or config/study.json")
    s.add_argument("--set", action="append", dest="sets", default=[], help="key=value setting (repeatable)")
    s.set_defaults(func=cmd_session)
    f = sub.add_parser("fitrun", help="sidecars for the NIfTI files of a fit run (from its manifest)")
    f.add_argument("run")
    f.add_argument("--unknown", action="store_true",
                   help="describe only (provenance unknown): for runs fitted before records were kept")
    f.add_argument("--code", help="code version (git commit) the fit ran with")
    f.set_defaults(func=cmd_fitrun)
    b = sub.add_parser("backfill", help="session + fitrun --unknown for every session under a folder")
    b.add_argument("root")
    b.add_argument("--aseSubjDir", default="ase")
    b.add_argument("--quiet", action="store_true")
    b.set_defaults(func=cmd_backfill)
    st = sub.add_parser("storage", help="bytes per file class, per session and in total")
    st.add_argument("root")
    st.add_argument("--aseSubjDir", default="ase")
    st.add_argument("--csv", help="also write the table (bytes) as CSV")
    st.set_defaults(func=do_storage)
    c = sub.add_parser("compress", help="gzip the .nii files of old fit runs (checked; manifests and records follow)")
    c.add_argument("root")
    c.add_argument("--aseSubjDir", default="ase")
    c.add_argument("--dryRun", action="store_true", help="list what would be compressed")
    c.add_argument("--quiet", action="store_true")
    c.set_defaults(func=cmd_compress)

