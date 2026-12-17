"""Per-subject and per-region CBF from the collaborators' ASL maps, computed as the asl regional source does
(docs/regional-sources.md): 0 is no data; region values are medians; relative CBF = region median over the
median of all cortical GM voxels pooled. Joined with ROI-fit OEF from a group run's wide table.

  $FSLDIR/bin/python Scripts/cbfIndexData.py <folder holding ase/ and o2co2_ase/> <group run folder> <out prefix>

Writes <out prefix>_regions.csv (subject, seq, age, sex, inCohort, region, code, kind, cbf, rel, cover, OEF) and
<out prefix>_subjects.csv (gm, wm, gm_wm, coverage, cortical OEF). Needs the CBF maps and aparc+aseg labels
downloaded (asepull).
"""
import glob, os, sys
import numpy as np, nibabel as nib, pandas as pd
ROOT, RUN, OUT = sys.argv[1:4]
A = os.path.join(ROOT, "o2co2_ase", "analyzed")
cov = {}
for line in open(os.path.join(ROOT, "ase", "cov_table_ase")):
    w = line.lstrip("#").split()
    if len(w) >= 3 and w[0] != "subjinit":
        cov[w[0]] = dict(sex=int(w[1]), age=int(w[2]))
lut = dict((int(l.split()[0]), l.split()[1]) for l in open(os.path.join(ROOT, "ase", "GM_WM_long.txt")) if l.strip())
W = pd.read_csv(os.path.join(RUN, "tables", "group_ROI_wide.csv"))
cohort = set(W.subject)
rows, subs = [], []
for f in sorted(glob.glob(os.path.join(A, "*", "session_p*asl", "*_CBF_al.nii.gz"))):
    s = f.split(os.sep)[-3]; seq = "pCASL" if "pcasl" in f else "PASL"
    C = np.asanyarray(nib.load(f).dataobj).astype(float).squeeze()
    C[C == 0] = np.nan                                            # no data (outside slab / field of view)
    L = np.asanyarray(nib.load(os.path.join(A, s, "session_afni_nortc", "anat_fs_aparc_aseg_al+orig.HEAD")).dataobj).squeeze().astype(int)
    ctx = ((L > 1000) & (L < 1036)) | ((L > 2000) & (L < 2036))
    gm = np.nanmedian(C[ctx]); wm = np.nanmedian(C[np.isin(L, [2, 41])])
    oef = W[W.subject == s].set_index("roi").OEF if s in cohort else pd.Series(dtype=float)
    for c, name in lut.items():
        if c >= 3000: continue
        m = L == c
        if m.sum() < 50: continue
        x = C[m]
        rows.append(dict(subject=s, seq=seq, **cov.get(s, {}), inCohort=s in cohort, region=name, code=c,
                         kind="ctx" if 1000 < c < 3000 else "deep", cbf=np.nanmedian(x), rel=np.nanmedian(x) / gm,
                         cover=np.isfinite(x).mean(), OEF=oef.get(name, np.nan)))
    subs.append(dict(subject=s, seq=seq, **cov.get(s, {}), inCohort=s in cohort, gm=gm, wm=wm, gm_wm=gm / wm,
                     ctxCover=np.isfinite(C[ctx]).mean(),
                     OEF_ctx=oef[[n for n in oef.index if n.startswith("ctx-")]].median() if len(oef) else np.nan))
pd.DataFrame(rows).to_csv(OUT + "_regions.csv", index=False)
pd.DataFrame(subs).to_csv(OUT + "_subjects.csv", index=False)
print(pd.DataFrame(subs).round(3).to_string())
