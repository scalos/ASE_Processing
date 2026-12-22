#!/usr/bin/env python3
"""makeNcrcBrainstemLabels.py: each subject's FreeSurfer brainstem labels (midbrain 173, pons 174, medulla 175,
SCP 178) in the NCRC space (TT_N27), made exactly as the collaborators made the NCRC aparc+aseg labels. One-off,
2026-12-17: the NCRC labels (aparc+aseg, wmparc) hold the brainstem only as a whole (Brain-Stem, 16), so the NCRC
values of Midbrain, Pons and Medulla_Oblongata were NaN (0 voxels).

The collaborators' chain (AFNI history of analyzed/<subj>/session_afni_nortc/anat_fs_aparc_aseg_al_al+tlrc):
  anat_fs_aparc_aseg.nii   the recon's aparc+aseg on a shifted, padded grid
  3dAllineate -1Dmatrix_apply anat_fs_brain_al_mat.aff12.1D -interp NN -final NN -master anat_fs_al+orig
  3dNwarpApply -nwarp 'anat_fs_brain_alQ_WARP+tlrc anat_fs_brain_al_al.aff12.1D' -master TT_N27+tlrc -ainterp NN

Per subject:
  1. The whole-voxel shift that maps fsrecon/<subj>/mri/aparc+aseg.mgz onto anat_fs_aparc_aseg.nii; the two must
     then agree voxel for voxel, or the subject is skipped (a different recon or grid).
  2. brainstemSsLabels.v13.FSvoxelSpace.mgz (same grid as aparc+aseg.mgz) shifted the same way, written with
     anat_fs_aparc_aseg.nii's header.
  3. The two AFNI steps, with the subject's own anat_fs_aparc_aseg_al_al+tlrc as the final grid.
  --check also runs steps 3 on anat_fs_aparc_aseg.nii and compares with the collaborators' TLRC labels.

Output (never into o2co2_ase): <allSubjDir>/<subj>/session_ncrc/labels/brainstemSs_al_al_tlrc.nii.gz and a .json
record beside it. Add it to regional.sources.ncrc.labels, then rerun hemoRegionStats.sh --source ncrc --overwrite.

Needs nibabel and numpy (FreeSurfer's fspython or FSL's python) and AFNI on the PATH.
  makeNcrcBrainstemLabels.py [--subj id]... [--o2co2 dir] [--check] [--overwrite] [--dryRun] [--config f] [--set k=v]
"""
import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import nibabel as nib

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))
import hemoConfig  # noqa: E402

OUT_NAME = "brainstemSs_al_al_tlrc.nii.gz"


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode != 0:
        raise RuntimeError("%s failed:\n%s" % (cmd[0], r.stdout[-1500:]))


def find_shift(src, ref):
    """Whole-voxel shift d with ref[i + d] == src[i]; None if no shift makes the two agree exactly."""
    ps, pr = np.argwhere(src > 0), np.argwhere(ref > 0)
    if len(ps) == 0 or len(ps) != len(pr):
        return None
    d = pr.min(0) - ps.min(0)
    return d if np.array_equal(shift(src, d), ref) else None


def shift(vol, d):
    out = np.zeros_like(vol)
    src_sl, dst_sl = [], []
    for k, n in zip(d, vol.shape):
        k = int(k)
        src_sl.append(slice(max(0, -k), min(n, n - k)))
        dst_sl.append(slice(max(0, k), min(n, n + k)))
    out[tuple(dst_sl)] = vol[tuple(src_sl)]
    return out


def link_in(path, work):
    """Links a dataset (all its files: .HEAD/.BRIK/.BRIK.gz, or one file) into work; returns its name there.
    AFNI splits arguments at spaces, so it is only ever given these short relative names."""
    stem = path[:-len(".HEAD")] if path.endswith(".HEAD") else path
    files = glob.glob(stem + ".HEAD") + glob.glob(stem + ".BRIK*") if stem != path or not os.path.isfile(path) \
        else [path]
    for f in files:
        dst = os.path.join(work, os.path.basename(f))
        if not os.path.lexists(dst):
            os.symlink(os.path.abspath(f), dst)
    return os.path.basename(stem)


def to_tlrc(label_nii, afni, tlrc_master, out, work):
    """The collaborators' two steps, nearest neighbour; out is a NIfTI name in work."""
    inp = link_in(label_nii, work)
    mat = link_in(os.path.join(afni, "anat_fs_brain_al_mat.aff12.1D"), work)
    orig = link_in(os.path.join(afni, "anat_fs_al+orig.HEAD"), work)
    warp = link_in(os.path.join(afni, "anat_fs_brain_alQ_WARP+tlrc.HEAD"), work)
    aff = link_in(os.path.join(afni, "anat_fs_brain_al_al.aff12.1D"), work)
    master = link_in(tlrc_master + ".HEAD", work)
    run(["3dAllineate", "-1Dmatrix_apply", mat, "-interp", "NN", "-final", "NN", "-master", orig,
         "-prefix", "orig_al+orig", "-input", inp], work)
    run(["3dNwarpApply", "-nwarp", "%s %s" % (warp, aff), "-master", master, "-ainterp", "NN",
         "-source", "orig_al+orig", "-prefix", out], work)
    for f in glob.glob(os.path.join(work, "orig_al+orig.*")):
        os.remove(f)


def one(subj, o2, dst_root, check, log):
    afni = os.path.join(o2, "analyzed", subj, "session_afni_nortc")
    mri = os.path.join(o2, "fsrecon", subj, "mri")
    need = {"aparc_nii": os.path.join(afni, "anat_fs_aparc_aseg.nii"),
            "tlrc_labels": os.path.join(afni, "anat_fs_aparc_aseg_al_al+tlrc.HEAD"),
            "warp": os.path.join(afni, "anat_fs_brain_alQ_WARP+tlrc.HEAD"),
            "affine": os.path.join(afni, "anat_fs_brain_al_al.aff12.1D"),
            "mat": os.path.join(afni, "anat_fs_brain_al_mat.aff12.1D"),
            "orig_master": os.path.join(afni, "anat_fs_al+orig.HEAD"),
            "aparc_mgz": os.path.join(mri, "aparc+aseg.mgz"),
            "brainstem": os.path.join(mri, "brainstemSsLabels.v13.FSvoxelSpace.mgz")}
    missing = [k for k, p in need.items() if not os.path.isfile(p)]
    if missing:
        return "skipped: missing " + ", ".join(os.path.basename(need[k]) for k in missing)

    ref_img = nib.load(need["aparc_nii"])
    ref = np.asarray(ref_img.dataobj).astype(np.int32)
    src = np.asarray(nib.load(need["aparc_mgz"]).dataobj).astype(np.int32)
    if src.shape != ref.shape:
        return "skipped: aparc+aseg.mgz %s and anat_fs_aparc_aseg.nii %s differ in shape" % (src.shape, ref.shape)
    d = find_shift(src, ref)
    if d is None:
        return "skipped: aparc+aseg.mgz does not match anat_fs_aparc_aseg.nii by any whole-voxel shift"
    bs_img = nib.load(need["brainstem"])
    if bs_img.shape[:3] != src.shape or not np.allclose(bs_img.affine, nib.load(need["aparc_mgz"]).affine, atol=1e-3):
        return "skipped: the brainstem labels are not on aparc+aseg.mgz's grid"
    bs = shift(np.asarray(bs_img.dataobj).astype(np.int16), d)

    out_dir = os.path.join(dst_root, subj, "session_ncrc", "labels")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, OUT_NAME)
    work = tempfile.mkdtemp(prefix="ncrcbs_", dir=out_dir)
    try:
        hdr = ref_img.header.copy()
        hdr.set_data_dtype(np.int16)
        bs_nii = os.path.join(work, "brainstem_fsgrid.nii")
        nib.save(nib.Nifti1Image(bs, ref_img.affine, hdr), bs_nii)
        tlrc_master = need["tlrc_labels"][:-len(".HEAD")]
        to_tlrc(bs_nii, afni, tlrc_master, OUT_NAME, work)
        result = np.squeeze(np.asarray(nib.load(os.path.join(work, OUT_NAME)).dataobj))
        counts = {int(k): int(v) for k, v in zip(*np.unique(result[result > 0], return_counts=True))}
        tl = np.squeeze(np.asarray(nib.load(need["tlrc_labels"]).dataobj))
        inside16 = float(np.mean(tl[np.isin(result, [173, 174, 175])] == 16)) if counts else float("nan")
        rec = {"made": datetime.datetime.now().replace(microsecond=0).isoformat(), "subject": subj,
               "script": "Scripts/makeNcrcBrainstemLabels.py",
               "inputs": {k: os.path.abspath(v) for k, v in need.items()},
               "shift_voxels": [int(x) for x in d], "voxels": counts,
               "share_of_173_175_in_tlrc_brainstem16": round(inside16, 4)}
        if check:
            to_tlrc(need["aparc_nii"], afni, tlrc_master, "check.nii.gz", work)
            mine = np.squeeze(np.asarray(nib.load(os.path.join(work, "check.nii.gz")).dataobj))
            rec["check_aparc_aseg_identical_share"] = round(float(np.mean(mine[(mine > 0) | (tl > 0)] ==
                                                                          tl[(mine > 0) | (tl > 0)])), 6)
        shutil.move(os.path.join(work, OUT_NAME), out)
        with open(out[:-len(".nii.gz")] + ".json", "w") as f:
            json.dump(rec, f, indent=2)
            f.write("\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    msg = "wrote %s: voxels %s; %.0f%% of 173-175 inside TLRC Brain-Stem (16)" % (out, counts, 100 * inside16)
    if check:
        msg += "; check: aparc+aseg reproduced, %.4f%% of voxels identical" % (100 * rec["check_aparc_aseg_identical_share"])
    return msg


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--subj", action="append", default=[], help="subject ID (repeatable) [every subject with a warp]")
    ap.add_argument("--o2co2", default="", help="the o2co2_ase folder [<allSubjDir>/../o2co2_ase]")
    ap.add_argument("--check", action="store_true", help="also reproduce the collaborators' TLRC aparc+aseg")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--dryRun", action="store_true")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args()
    cfg = hemoConfig.load(config=a.config, sets=a.sets)
    root = cfg["paths"]["allSubjDir"]
    o2 = os.path.normpath(a.o2co2 or os.path.join(root, "..", "o2co2_ase"))
    if not shutil.which("3dNwarpApply"):
        sys.exit("AFNI (3dNwarpApply) not on the PATH")
    subs = a.subj or sorted(os.path.basename(os.path.dirname(os.path.dirname(p))) for p in
                            glob.glob(os.path.join(o2, "analyzed", "*", "session_afni_nortc",
                                                   "anat_fs_brain_alQ_WARP+tlrc.HEAD")))
    print("o2co2_ase: %s\noutput: %s/<subj>/session_ncrc/labels/%s\n%d subject(s)" % (o2, root, OUT_NAME, len(subs)))
    nfail = 0
    for s in subs:
        out = os.path.join(root, s, "session_ncrc", "labels", OUT_NAME)
        if os.path.isfile(out) and not a.overwrite:
            print("[%s] exists (--overwrite to redo)" % s)
            continue
        if a.dryRun:
            print("[%s] would be made" % s)
            continue
        try:
            msg = one(s, o2, root, a.check, print)
        except Exception as e:                                   # one subject's failure stops none of the others
            msg = "failed: %s" % e
        print("[%s] %s" % (s, msg))
        nfail += not msg.startswith("wrote")
    print("Done; %d not made" % nfail)
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
