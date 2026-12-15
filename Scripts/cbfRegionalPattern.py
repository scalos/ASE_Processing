"""Regional CBF pattern, pCASL against PASL, in the young subjects (docs/cbf-sequence-comparison.md).

Relative CBF per region: cortical and deep GM regions over the subject's mean cortical GM CBF; with --wm also
the wmparc WM regions (3xxx/4xxx) over the subject's mean cerebral WM CBF, and each WM region's neighbouring
cortex (code - 2000) for the leakage check. Compares the region profiles of subjects aged 30 or younger.

  $FSLDIR/bin/python Scripts/cbfRegionalPattern.py <folder holding o2co2_ase> <out.csv> [--wm]

Needs the CBF maps and the aparc+aseg (and with --wm, wmparc) labels downloaded (asepull).
"""
import glob, os, sys, itertools
import numpy as np, nibabel as nib, pandas as pd
from scipy import stats
M, OUT = sys.argv[1], sys.argv[2]; A = os.path.join(M, "o2co2_ase", "analyzed"); WMP = "--wm" in sys.argv[3:]
deep = {10:"L-Thal",11:"L-Caud",12:"L-Put",13:"L-Pall",17:"L-Hippo",18:"L-Amyg",26:"L-Accum",49:"R-Thal",50:"R-Caud",51:"R-Put",52:"R-Pall",53:"R-Hippo",54:"R-Amyg",58:"R-Accum"}
ages = {}
for line in open(os.path.join(M, "o2co2_ase", "cov_table_ase")):
    w = line.lstrip("#").split()
    if len(w) >= 3 and w[0] != "subjinit": ages[w[0]] = int(w[2])
rows = []
for f in sorted(glob.glob(os.path.join(A, "*", "session_p*asl", "*_CBF_al.nii.gz"))):
    s = f.split(os.sep)[-3]; seq = "pCASL" if "pcasl" in f else "PASL"
    C = np.asanyarray(nib.load(f).dataobj).astype(float).squeeze()
    L = np.asanyarray(nib.load(os.path.join(A, s, "session_afni_nortc", "anat_fs_aparc_aseg_al+orig.HEAD")).dataobj).squeeze().astype(int)
    gm = (L >= 1000) & (L < 3000); ref_gm = C[gm].mean(); ref_wm = C[np.isin(L, [2, 41])].mean()
    codes = [c for c in np.unique(L) if 1000 <= c < 3000 and c not in (1000, 2000)] + list(deep)
    for c in codes:
        m = L == c
        if m.sum() < 50: continue
        rows.append(dict(subject=s, seq=seq, age=ages.get(s), region=int(c), kind="ctx" if c >= 1000 else "deep", rel=C[m].mean() / ref_gm))
    if WMP:
        Wp = os.path.join(A, s, "session_afni_nortc", "anat_fs_wmparc_al+orig.HEAD")
        if os.path.getsize(Wp.replace("HEAD", "BRIK")) > 0:
            W = np.asanyarray(nib.load(Wp).dataobj).squeeze().astype(int)
            for c in np.unique(W):
                if 3000 <= c < 5000 and c not in (3000, 4000):
                    m = W == c
                    if m.sum() < 50: continue
                    rows.append(dict(subject=s, seq=seq, age=ages.get(s), region=int(c), kind="wm", rel=C[m].mean() / ref_wm,
                                     ctx_rel=C[L == c - 2000].mean() / ref_gm))
            rows.append(dict(subject=s, seq=seq, age=ages.get(s), region=5001, kind="wm_deep", rel=C[np.isin(W, [5001, 5002])].mean() / ref_wm))
T = pd.DataFrame(rows)
T.to_csv(OUT, index=False)
young = T[T.age <= 30]
for kind in (["ctx", "deep"], ["ctx"], ["wm"]):
    d = young[young.kind.isin(kind)]
    if d.empty: continue
    P = d.pivot_table(index="region", columns="subject", values="rel")
    seqs = d.groupby("subject").seq.first()
    pc = [s for s in P if seqs[s] == "pCASL"]; pa = [s for s in P if seqs[s] == "PASL"]
    r_cross = stats.pearsonr(P[pc].mean(1), P[pa].mean(1))[0]
    pair = lambda grp: np.mean([stats.pearsonr(P[a], P[b])[0] for a, b in itertools.combinations(grp, 2)])
    cross_pairs = np.mean([stats.pearsonr(P[a], P[b])[0] for a in pc for b in pa])
    print("%s: %d regions | group-mean profiles pCASL vs PASL r = %.2f | single-subject pairs: within pCASL %.2f, within PASL %.2f, across %.2f"
          % ("+".join(kind), len(P), r_cross, pair(pc), pair(pa), cross_pairs))
    ratio = (P[pa].mean(1) / P[pc].mean(1)).sort_values()
    print("   PASL/pCASL relative-CBF ratio across regions: median %.2f, 10-90%% %.2f-%.2f" % (ratio.median(), ratio.quantile(.1), ratio.quantile(.9)))
    print("   most below (PASL low):", ", ".join("%d %.2f" % (k, v) for k, v in ratio.head(6).items()))
    print("   most above (PASL high):", ", ".join("%d %.2f" % (k, v) for k, v in ratio.tail(6).items()))
    if kind == ["wm"] and "ctx_rel" in d:
        for s in P:
            x = d[d.subject == s]; print("   %s %s: WM rel vs neighbouring cortex rel r = %.2f" % (s, seqs[s], stats.pearsonr(x.rel, x.ctx_rel)[0]))
