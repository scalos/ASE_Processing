#!/usr/bin/env python3
"""hemoAnat.py: the anatomy stage. Per session, the subject's FreeSurfer anatomy in T1 space, once, for
every modality (step A1 of docs/architecture-plan.md; docs/anatomy.md).

  hemoAnat.py run   [--sessions a,b] [--overwrite]    make what is missing or stale (a remade output that holds
                                                     the same image keeps its old file: same_image)
  hemoAnat.py check [--sessions a,b]                  the state of every output (current, stale, ...)
Common options: --config FILE, --set K=V (repeatable). Sessions: BIDS labels (sub-bch046_ses-250816) or source
IDs (bch046_250816, split by convert.idPattern); default: every session of the BIDS dataset.

Per session (BIDS dataset paths.bidsRoot, derivatives paths.allSubjDir):
  derivatives/freesurfer/sub-<s>_ses-<t>   -> the recon (anatomy.fsRecon), a relative link: the recon is not
                                               run here, and its files stay where they are
  <derivatives>/sub-<s>/ses-<t>/anat/
    sub-<s>_ses-<t>_<name>.nii.gz (+ .json)    anatomy.derivedVolumes: FreeSurfer volumes as NIfTI, no
                                               resampling (FreeSurfer's conformed 256^3 grid)
    ..._<regTargetName>.nii.gz                 registration target: T1 x step(aseg), 3dUnifize
    ..._<tissueMaskName>.nii.gz                tissue mask: aparc+aseg > 0 minus anatomy.xventExcludeLabels
    provenance/<name>.json                     each output's record (BIDS URIs; lib/hemoProvenance.py)
    provenance/stage-anat.json                 the stage's record: recon, raw T1 trace, outputs, warnings
Raw T1 trace: the recon's input (mri/orig/001.mgz, ...) is compared voxel by voxel with the session's raw T1s;
the one it matches becomes an input of the converted T1, so the chain reaches the DICOMs (convert.json).

Needs nibabel and numpy (the volumes), and AFNI's 3dcalc and 3dUnifize.
"""
import argparse
import collections
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402
import hemoProvenance as prov  # noqa: E402
from hemoConvert import code_version, now, read_json, write_json, label  # noqa: E402

BIDS_VERSION = "1.10.0"
STAGE = "anat"
STAGE_RECORD = "stage-anat.json"
REQUIRED = ("T1.mgz", "aseg.mgz", "aparc+aseg.mgz")


class AnatError(Exception):
    pass


class Settings(object):
    def __init__(self, cfg):
        p, a = cfg["paths"], cfg["anatomy"]
        if not p["bidsRoot"]:
            raise AnatError("paths.bidsRoot is not set (the BIDS dataset)")
        self.allSubjDir = p["allSubjDir"]
        self.bidsRoot = os.path.normpath(p["bidsRoot"])
        self.derivRoot = os.path.normpath(p["allSubjDir"])
        self.fsRoot = os.path.join(self.bidsRoot, "derivatives", "freesurfer")
        self.fsRecon = a["fsRecon"]
        self.volumes = collections.OrderedDict(a["derivedVolumes"] or {})
        self.regTarget = a["regTargetName"]
        self.tissueMask = a["tissueMaskName"]
        self.excludeLabels = [int(x) for x in str(a["xventExcludeLabels"]).split(",") if x.strip()]
        self.idPattern = cfg["convert"]["idPattern"]
        self.settings = collections.OrderedDict([
            ("fsRecon", self.fsRecon), ("derivedVolumes", self.volumes), ("regTargetName", self.regTarget),
            ("tissueMaskName", self.tissueMask), ("xventExcludeLabels", a["xventExcludeLabels"])])
        missing = [v for v in REQUIRED if not self.volumes.get(v)]
        if missing:
            raise AnatError("anatomy.derivedVolumes must name %s" % ", ".join(missing))

    def recon(self, sub, ses):
        if "{subject}" not in self.fsRecon or "{session}" not in self.fsRecon:
            raise AnatError("anatomy.fsRecon must be set and hold {subject} and {session}")
        d = self.fsRecon.replace("{subject}", sub).replace("{session}", ses)
        return os.path.normpath(d if os.path.isabs(d) else os.path.join(self.allSubjDir, d))

    def anat_dir(self, sub, ses):
        return os.path.join(self.derivRoot, "sub-" + sub, "ses-" + ses, "anat")

    def out(self, sub, ses, name):
        return os.path.join(self.anat_dir(sub, ses), "sub-%s_ses-%s_%s.nii.gz" % (sub, ses, name))


# ------------------------------------------------------------------ sessions and datasets
def sessions(S, given):
    have = sorted((os.path.basename(os.path.dirname(d))[4:], os.path.basename(d)[4:])
                  for d in glob.glob(os.path.join(S.bidsRoot, "sub-*", "ses-*")) if os.path.isdir(d))
    if not given:
        return have
    import re
    out = []
    for g in given:
        if g.startswith("sub-") and "_ses-" in g:
            sub, ses = g[4:].split("_ses-", 1)
        else:
            m = re.match(S.idPattern, g)
            if not m:
                raise AnatError("%s: neither sub-<s>_ses-<t> nor a source ID (convert.idPattern)" % g)
            sub, ses = label(m.group("subject")), label(m.group("session"))
        if (sub, ses) not in have:
            raise AnatError("%s: no session sub-%s/ses-%s in %s" % (g, sub, ses, S.bidsRoot))
        out.append((sub, ses))
    return out


def write_dataset_descriptions(S):
    os.makedirs(S.derivRoot, exist_ok=True)
    os.makedirs(S.fsRoot, exist_ok=True)
    d = os.path.join(S.derivRoot, "dataset_description.json")
    desc = read_json(d) if os.path.isfile(d) else collections.OrderedDict([
        ("Name", os.path.basename(S.derivRoot)), ("BIDSVersion", BIDS_VERSION), ("DatasetType", "derivative")])
    desc["GeneratedBy"] = [collections.OrderedDict([("Name", os.path.basename(S.derivRoot)),
                                                    ("Version", code_version())])]
    links = desc.setdefault("DatasetLinks", collections.OrderedDict())
    links["raw"] = os.path.relpath(S.bidsRoot, S.derivRoot)
    links["freesurfer"] = os.path.relpath(S.fsRoot, S.derivRoot)
    write_json(d, desc)
    f = os.path.join(S.fsRoot, "dataset_description.json")
    if not os.path.isfile(f):
        write_json(f, collections.OrderedDict([
            ("Name", "FreeSurfer recons"), ("BIDSVersion", BIDS_VERSION), ("DatasetType", "derivative"),
            ("GeneratedBy", [collections.OrderedDict([
                ("Name", "FreeSurfer"),
                ("Description", "recon-all, run outside this pipeline; each sub-<s>_ses-<t> is a link to the "
                                "recon (anatomy.fsRecon)")])])]))


def link_recon(S, sub, ses, log):
    target = S.recon(sub, ses)
    if not os.path.isdir(os.path.join(target, "mri")):
        raise AnatError("no FreeSurfer recon (no mri/ folder) at %s (anatomy.fsRecon)" % target)
    link = os.path.join(S.fsRoot, "sub-%s_ses-%s" % (sub, ses))
    rel = os.path.relpath(target, S.fsRoot)
    if os.path.islink(link) and os.readlink(link) != rel:
        log("  recon link changed: %s -> %s" % (os.readlink(link), rel))
        os.remove(link)
    elif os.path.exists(link) and not os.path.islink(link):
        raise AnatError("%s exists and is not a link" % link)
    if not os.path.islink(link):
        os.symlink(rel, link)
    return link, target


def freesurfer_version(recon):
    f = os.path.join(recon, "scripts", "build-stamp.txt")
    try:
        with open(f) as fh:
            return fh.read().strip() or None
    except OSError:
        return None


# ------------------------------------------------------------------ volumes
def _nib():
    try:
        import nibabel
        import numpy
    except ImportError as e:
        raise AnatError("hemoAnat needs nibabel and numpy (%s)" % e)
    return nibabel, numpy


def mgz_to_nifti(src, dst):
    """A FreeSurfer volume as NIfTI-1: the same voxels, data type and voxel-to-scanner transform."""
    nib, np = _nib()
    img = nib.load(src)
    out = nib.Nifti1Image(np.asanyarray(img.dataobj), img.affine)
    out.set_qform(img.affine, code=1)
    out.set_sform(img.affine, code=1)
    nib.save(out, dst)


def compare_images(a, b):
    """(verdict, correlation): identical voxels / same image, scaled differently / different / different grid."""
    nib, np = _nib()
    A, B = nib.as_closest_canonical(nib.load(a)), nib.as_closest_canonical(nib.load(b))
    if A.shape[:3] != B.shape[:3]:
        return "different grid %s vs %s" % (A.shape[:3], B.shape[:3]), None
    x = np.asanyarray(A.dataobj).reshape(A.shape[:3])
    y = np.asanyarray(B.dataobj).reshape(B.shape[:3])
    if np.array_equal(x, y):
        return "identical voxels", 1.0
    xf, yf = x.astype("float64").ravel(), y.astype("float64").ravel()
    r = float(np.corrcoef(xf, yf)[0, 1]) if xf.std() > 0 and yf.std() > 0 else 0.0
    return ("same image, scaled differently" if r > 0.9999 else "different"), round(r, 6)


def same_image(a, b):
    """True when two NIfTI files hold the same image: bit-identical stored voxels (data type and scaling
    included) on the same grid (shape, voxel sizes and units, sform and qform with their codes). Header
    extensions (AFNI's time-stamped history), the description and the compressed bytes are ignored."""
    nib, np = _nib()
    A, B = nib.load(a), nib.load(b)
    ha, hb = A.header, B.header
    if A.shape != B.shape or ha.get_data_dtype() != hb.get_data_dtype():
        return False
    for k in ("pixdim", "xyzt_units", "qform_code", "sform_code", "quatern_b", "quatern_c", "quatern_d",
              "qoffset_x", "qoffset_y", "qoffset_z", "srow_x", "srow_y", "srow_z", "scl_slope", "scl_inter",
              "dim_info", "intent_code"):
        x, y = np.asarray(ha[k]), np.asarray(hb[k])
        if not np.array_equal(x, y, equal_nan=True):
            return False
    x, y = A.dataobj.get_unscaled(), B.dataobj.get_unscaled()
    return np.array_equal(x, y, equal_nan=x.dtype.kind in "fc")


def place(tmp, dst, log=print, tag=""):
    """Moves a new output into place, unless dst already holds the same image (same_image): then dst is kept
    as it is, so what was made from it stays current. Returns True when dst was replaced."""
    if os.path.isfile(dst) and same_image(tmp, dst):
        os.remove(tmp)
        log("%s %s unchanged (same image): kept" % (tag, os.path.basename(dst)))
        return False
    shutil.move(tmp, dst)
    return True


def trace_raw_t1(S, sub, ses, recon):
    """The raw T1 the recon was run on: {"status", "rawT1", "reconInput", "comparisons"}."""
    origs = sorted(glob.glob(os.path.join(recon, "mri", "orig", "[0-9][0-9][0-9].mgz")))
    raws = sorted(glob.glob(os.path.join(S.bidsRoot, "sub-" + sub, "ses-" + ses, "anat", "*_T1w.nii*")))
    res = collections.OrderedDict([("status", ""), ("rawT1", None), ("reconInput", [os.path.basename(o) for o in origs]),
                                   ("comparisons", [])])
    if not origs:
        res["status"] = "not traced: the recon has no mri/orig/NNN.mgz (its input)"
        return res
    if not raws:
        res["status"] = "not traced: no raw T1 in the dataset for this session"
        return res
    for o in origs:
        for r in raws:
            verdict, corr = compare_images(o, r)
            res["comparisons"].append(collections.OrderedDict([
                ("reconInput", os.path.basename(o)), ("rawT1", os.path.basename(r)), ("result", verdict),
                ("correlation", corr)]))
            if verdict in ("identical voxels", "same image, scaled differently") and res["rawT1"] is None:
                res["rawT1"] = r
                res["status"] = "traced: %s is %s (%s)" % (os.path.basename(r), verdict, os.path.basename(o))
    if res["rawT1"] is None:
        res["status"] = "NOT MATCHED: the recon's input is none of the session's raw T1s"
    return res


def afni(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode != 0:
        raise AnatError("%s failed: %s" % (cmd[0], r.stdout.strip()[-800:]))


def sidecar(path, sources, description, extra=None):
    d = collections.OrderedDict([("Description", description), ("Sources", sources)])
    d.update(extra or {})
    write_json(path[:-len(".nii.gz")] + ".json", d)


# ------------------------------------------------------------------ the stage
def stage_record_path(S, sub, ses):
    return os.path.join(S.anat_dir(sub, ses), prov.RECORD_DIR, STAGE_RECORD)


def outputs_state(S, sub, ses):
    """(all current?, [(output, state, reasons)]) from the stage record's outputs."""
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
    return ok, rows


def run_session(S, sub, ses, overwrite=False, log=print):
    tag = "[sub-%s ses-%s]" % (sub, ses)
    if not overwrite:
        ok, rows = outputs_state(S, sub, ses)
        if ok and rows:
            log("%s current (%d outputs); --overwrite to redo" % (tag, len(rows)))
            return None
        for p, st, why in rows:
            if st != "current":
                log("%s %s is %s: %s" % (tag, os.path.basename(p), st, "; ".join(why)))
    link, recon = link_recon(S, sub, ses, log)
    mri = os.path.join(link, "mri")
    missing = [v for v in REQUIRED if not os.path.isfile(os.path.join(mri, v))]
    if missing:
        raise AnatError("the recon lacks %s (%s)" % (", ".join(missing), os.path.join(recon, "mri")))
    adir = S.anat_dir(sub, ses)
    os.makedirs(adir, exist_ok=True)
    code, warnings, outputs = code_version(), [], []
    trace = trace_raw_t1(S, sub, ses, recon)
    log("%s raw T1: %s" % (tag, trace["status"]))
    if trace["status"].startswith("NOT MATCHED"):
        warnings.append("raw T1: " + trace["status"])
    work = tempfile.mkdtemp(prefix=".anat_", dir=S.derivRoot)
    uri = lambda p, of: prov.bids_ref(p, of)                         # noqa: E731
    try:
        made = {}
        for mgz, name in S.volumes.items():
            if not name:                                 # "": a default volume this study does not want
                continue
            src = os.path.join(mri, mgz)
            if not os.path.isfile(src):
                warnings.append("%s not in the recon: %s not made" % (mgz, name))
                continue
            dst = S.out(sub, ses, name)
            tmp = os.path.join(work, os.path.basename(dst))
            mgz_to_nifti(src, tmp)
            place(tmp, dst, log, tag)
            inputs = [src] + ([trace["rawT1"]] if mgz == "T1.mgz" and trace["rawT1"] else [])
            extra = {"RawT1Trace": trace["status"]} if mgz == "T1.mgz" else None
            sidecar(dst, [uri(i, dst) for i in inputs],
                    "FreeSurfer %s as NIfTI (no resampling; FreeSurfer's conformed grid)" % mgz, extra)
            prov.make_record(dst, "hemoAnat (FreeSurfer volume to NIfTI)", inputs, {"volume": mgz}, code, STAGE)
            made[mgz] = dst
            outputs.append(dst)
            log("%s %s -> %s" % (tag, mgz, os.path.relpath(dst, S.derivRoot)))
        # registration target: T1 x step(aseg), 3dUnifize (AFNI in the work folder: no spaces in its paths)
        t1, aseg, aparc = made["T1.mgz"], made["aseg.mgz"], made["aparc+aseg.mgz"]
        for f, n in ((t1, "t1.nii.gz"), (aseg, "aseg.nii.gz"), (aparc, "aparc.nii.gz")):
            os.symlink(f, os.path.join(work, n))
        dst = S.out(sub, ses, S.regTarget)
        afni(["3dcalc", "-a", "t1.nii.gz", "-b", "aseg.nii.gz", "-expr", "a*step(b)", "-datum", "float",
              "-prefix", "brain.nii.gz", "-overwrite"], work)
        afni(["3dUnifize", "-prefix", "regtarget.nii.gz", "-overwrite", "brain.nii.gz"], work)
        place(os.path.join(work, "regtarget.nii.gz"), dst, log, tag)
        sidecar(dst, [uri(t1, dst), uri(aseg, dst)], "Registration target: T1 x step(aseg), 3dUnifize")
        prov.make_record(dst, "hemoAnat (registration target: 3dcalc a*step(b), 3dUnifize)", [t1, aseg], {}, code, STAGE)
        outputs.append(dst)
        log("%s registration target -> %s" % (tag, os.path.relpath(dst, S.derivRoot)))
        # tissue mask: aparc+aseg > 0 minus the excluded labels
        dst = S.out(sub, ses, S.tissueMask)
        excl = "+".join("equals(a,%d)" % l for l in S.excludeLabels) or "0"
        afni(["3dcalc", "-a", "aparc.nii.gz", "-expr", "step(a)-step(%s)" % excl, "-datum", "byte",
              "-prefix", "tissue.nii.gz", "-overwrite"], work)
        place(os.path.join(work, "tissue.nii.gz"), dst, log, tag)
        sidecar(dst, [uri(aparc, dst)], "Tissue mask: aparc+aseg > 0 minus anatomy.xventExcludeLabels",
                {"ExcludedLabels": S.excludeLabels})
        prov.make_record(dst, "hemoAnat (tissue mask: aparc+aseg > 0 minus excluded labels)", [aparc],
                         {"excludeLabels": ",".join(map(str, S.excludeLabels))}, code, STAGE)
        outputs.append(dst)
        log("%s tissue mask -> %s" % (tag, os.path.relpath(dst, S.derivRoot)))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    rp = stage_record_path(S, sub, ses)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    rec = collections.OrderedDict([
        ("stage", STAGE), ("subject", sub), ("session", ses), ("made", now()), ("code", code),
        ("settings", S.settings),
        ("recon", collections.OrderedDict([("link", uri(link, rp)), ("target", recon),
                                           ("freesurfer", freesurfer_version(recon))])),
        ("rawT1", collections.OrderedDict((k, uri(v, rp) if k == "rawT1" and v else v) for k, v in trace.items())),
        ("outputs", [uri(o, rp) for o in outputs]), ("warnings", warnings)])
    write_json(rp, rec)
    for w in warnings:
        log("%s warning: %s" % (tag, w))
    return rec


def cmd_check(S, ids, log=print):
    bad = 0
    for sub, ses in ids:
        ok, rows = outputs_state(S, sub, ses)
        if not rows:
            log("[sub-%s ses-%s] not made" % (sub, ses))
            bad += 1
            continue
        rp = stage_record_path(S, sub, ses)
        log("[sub-%s ses-%s] %s; raw T1: %s" % (sub, ses, "current" if ok else "NOT current",
                                                read_json(rp).get("rawT1", {}).get("status", "?")))
        for p, st, why in rows:
            if st != "current":
                log("  %-8s %s: %s" % (st, os.path.basename(p), "; ".join(why)))
        bad += 0 if ok else 1
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("command", choices=["run", "check"])
    ap.add_argument("--sessions", default="", help="sub-<s>_ses-<t> or source IDs, comma-separated [all]")
    ap.add_argument("--overwrite", action="store_true", help="redo sessions whose outputs are current")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        S = Settings(hemoConfig.load(config=a.config, sets=a.sets))
        ids = sessions(S, [s for s in a.sessions.split(",") if s])
        if not ids:
            raise AnatError("no sessions in %s" % S.bidsRoot)
        if a.command == "check":
            return cmd_check(S, ids)
        write_dataset_descriptions(S)
        failed = []
        for sub, ses in ids:
            try:
                run_session(S, sub, ses, a.overwrite)
            except AnatError as e:
                print("[sub-%s ses-%s] FAILED: %s" % (sub, ses, e))
                failed.append("sub-%s_ses-%s" % (sub, ses))
        print("Done: %d session(s), %d failed%s" % (len(ids), len(failed),
                                                     (": " + ", ".join(failed)) if failed else ""))
        return 1 if failed else 0
    except (AnatError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
