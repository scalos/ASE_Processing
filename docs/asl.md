# The ASL stage

`hemoAsl.sh` (`lib/hemoAsl.py`) turns every ASL run of the BIDS dataset into CBF maps, and arrival-time maps
for runs with several delays. The maps come in the run's own space, on the anatomy's T1 grid and on the ASE grid.
On the cluster it is the stage `asl` (`hemoSubmit.sh asl`, [slurm.md](slurm.md)); it needs the anatomy stage
(`anat`). Built 2026-12-18, checked on the laptop on bch046 (PASL; cortex CBF median 44.7, WM 28.3 ml/100 g/min) and
mdh199 (pCASL, 5 delays; cortex 46.9, WM 26.3, deep GM 49.3 ml/100 g/min; arrival time about 1.45 s; 25 min,
mostly oxford_asl's spatial model). It replaces the collaborators' maps (`asl` regional source on main, `cbf-plan.md` in hemostat_lab)
once its outputs become a regional source (step E of [architecture-plan.md](architecture-plan.md)).

```bash
bash bin/hemoAsl.sh plan                         # every run: volumes, delays, M0, field map, oxford_asl options; runs nothing
bash bin/hemoAsl.sh run --sessions bch046_250816 # one session (about 7 min for PASL on a laptop)
bash bin/hemoAsl.sh check                        # current / stale per output
bash bin/hemoSubmit.sh asl                       # the cluster: every session with an ASL run, one task each
```

## Everything from the BIDS files

Nothing is keyed on the sequence's name. A run is `perf/*_asl.nii.gz` with:

| file / field | used for |
|---|---|
| `*_asl_aslcontext.tsv` | each volume's type. `label` / `control` pairs (label or control first: `--iaf tc` / `ct`, one order per run), `m0scan` (averaged into the M0), `noRF`, `deltam`, `cbf` (left out) |
| `PostLabelingDelay` | one value, or one per volume: the pairs are grouped by delay, shortest first (`--ibf tis`, `--plds` or, for PASL, `--tis`, and `--rpts`). Any number of pairs per delay, so bch039's 13-pair last block and mdh199's 15 are both read as they are |
| `ArterialSpinLabelingType` | `PCASL` / `CASL`: `--casl --fixbolus`; `PASL`: neither (with one delay oxford_asl fixes the bolus and arrival itself) |
| `LabelingDuration` (PCASL) / `BolusCutOffDelayTime` (PASL) | `--bolus`; `asl.runs.<acq>.bolus` when the sidecar has none (this study's PASL: 0.6 s, from the protocol printout) |
| `RepetitionTimePreparation` | the M0's TR (`--tr`), for oxford_asl's short-TR correction of the M0 |
| `SliceTiming` | `--slicedt` (the step) and `--sliceband` (slices per band: 10 for the multiband-6 pCASL). The stage stops if slices are not acquired in index order within each band (oxford_asl cannot describe it) |
| `B0FieldSource` → `fmap/*_epi` with that `B0FieldIdentifier` | topup from the field map volumes (`PhaseEncodingDirection`, `TotalReadoutTime` from their sidecars); applytopup on the whole run, with the field map volume of the run's own direction and readout |
| `UnconfirmedFields` | copied into the stage record's warnings (none in this study since 2026-12-23: the pCASL timing is confirmed, [bids-convert.md](bids-convert.md)) |

`hemoAsl.sh plan` shows all of it per run (checked 2026-12-18 on the 11 sessions with ASL in the mirror).

## Steps

Per run, in a scratch folder in the derivatives (removed afterwards):

1. **Distortion:** with a field map pair, `topup` (`asl.topupConfig`, `b02b0.cnf`; `b02b0_1.cnf` when a dimension is
   odd), then `applytopup --method=jac` on every volume. PASL has no field map here, so no distortion correction.
2. **Motion:** `3dvolreg` of every volume (M0 included) to the middle one (`asl.volregOpts`), as the ASE.
3. **Inputs:** the label/control pairs in delay order (`tc.nii.gz`), the mean of the M0 volumes (`m0.nii.gz`).
4. **Model:** `oxford_asl -i tc -c m0 --tr <M0 TR> --cmethod voxel` with the options above, `--spatial`, and
   `asl.runs.<acq>` (`alpha`, `t1b`, `t1`, `options`). No structural image, motion correction or registration in
   oxford_asl (both are done here with AFNI). Voxelwise calibration, as the ASL white paper.
5. **Registration:** the M0 to the anatomy's registration target (`anatomy.regTargetName`, the T1 brain) with
   `3dAllineate` (`asl.regCost` lpa+, `asl.regWarp` affine_general, `asl.regOpts`): the same target and cost as
   the ASE registration, and as the collaborators' ASL registration.
6. **Resampling:** CBF and arrival time onto the T1 grid (`-final linear`), and onto the ASE base's grid when the
   session's ASE registration exists (`ase.files.tformApplyName`): the two matrices composed with `cat_matvec`,
   so each ASE-grid map is one resampling. The order of the composition was checked on bch046 against two
   resamplings (M0: r 0.9996, the other order 0.9948; CBF: r 0.9994). The T1-grid maps get the header of the
   anatomy stage's FreeSurfer T1 (`anatomy.derivedVolumes` `T1.mgz`), the ASE-grid maps the ASE base's, so
   `regionTable` (which compares headers field by field) accepts them with the session's labels.

A rerun that makes the same image keeps the old file (as `hemoAnat`), so downstream records stay current.

## Outputs

In `<derivatives>/sub-<s>/ses-<t>/perf/`, `<run>` being the run's name without `_asl` (e.g.
`sub-mdh199_ses-250713_acq-pcasl_dir-PA`):

| file | |
|---|---|
| `<run>_cbf.nii.gz` | CBF, ml/100 g/min (oxford_asl's `perfusion_calib`), the run's space |
| `<run>_att.nii.gz` | arterial transit time, s (several delays only) |
| `<run>_m0scan.nii.gz`, `<run>_desc-brain_mask.nii.gz` | the mean M0 (corrected) and oxford_asl's mask |
| `<run>_space-T1w_cbf.nii.gz`, `..._space-T1w_att.nii.gz` | on the anatomy's grid (FreeSurfer's 1 mm) |
| `<run>_space-ase_cbf.nii.gz`, `..._space-ase_att.nii.gz` | on the ASE base's grid |
| `<run>_from-asl_to-T1w_mode-image_xfm.aff12.1D` | the registration (AFNI matrix) |
| `<run>_oxford_asl/` | oxford_asl's own output (`logfile`, `native_space/`), for review |
| `provenance/` | a record per output, and `stage-asl.json`: per run the plan, every command, the FSL version, whether the ASE-grid maps were made |

Each map has a JSON sidecar (description, sources, units; the CBF's also the oxford_asl options, delays,
repeats, bolus and M0 TR).

**Current or not.** A session is current when every output's record is (its inputs and settings unchanged), the
set of ASL runs is the same, and no ASE-grid map is missing that could now be made: a session run before its ASE
preprocessing shows as stale once the ASE registration exists, and `run` then adds the ASE-grid maps. A changed
ASE registration makes the ASE-grid maps stale.

## Settings (`asl`)

| key | default | |
|---|---|---|
| `fslDir` | empty ($FSLDIR, else PATH) | this study: `/usr/pubsw/packages/fsl/6.0.7.24` (FSL is not on the cluster's PATH) |
| `runs` | `{}` | per `acq-` label: `bolus`, `alpha`, `t1b`, `t1`, `options`; this study: `pasl.bolus` 0.6 |
| `spatial` | true | `--spatial` |
| `cmethod` | `voxel` | `--cmethod` |
| `volregOpts` | `-Fourier -twopass` | motion correction |
| `regCost`, `regWarp`, `regOpts` | `lpa+`, `affine_general`, `-twopass -cmass -autoweight -fineblur 1` | registration of the M0 to the T1 |
| `topupConfig` | `b02b0.cnf` | |
| `aseGrid` | true | the ASE-grid maps |

Resources on the cluster: `slurm.asl` (2 cores, 8 GB, 3 h per session).

## Against the collaborators' processing

Their pCASL script (`yen/batch_script_library/batch_afni_o2co2_kwong_261001_pcasl_forSam`, read 2026-12-18) and
the stage share topup from the spin-echo pair (readout 0.00057 × 85 = 0.04845 s, the sidecars' value),
`--casl --fixbolus --spatial`, label first, delays 0.2–2.2 s, an M0 calibration, and an AFNI lpa+ registration of
an M0 to the anatomy. Where they differ:

- **Volumes:** the script cuts volumes 0–85 into blocks of 12/12/12/20/30 for every session, so in the 86-volume
  runs (bch039, bch040) the last block holds the 2 noRF and 2 M0 volumes as if they were pairs. The stage reads
  each volume's type and delay.
- **`--sliceband`:** the script gives 6 (the multiband factor); oxford_asl wants the slices per band, 10.
- **Calibration:** the script registers `native_space/perfusion.nii.gz`, which oxford_asl leaves uncalibrated even
  with `-c`; the calibrated map is `perfusion_calib` (the stage's CBF). Its `--tr` is oxford_asl's default (3.2 s),
  the data's is 3.58 s.
- **Motion:** the script corrects motion twice (`mc-afni2`, then oxford_asl's `--mc`); the stage once (3dvolreg).
- **PASL:** the collaborators quantified PASL in AFNI (labeling efficiency 0.95, partition coefficient 0.98,
  values clipped at 0 and 150); the stage uses oxford_asl for both sequences, with its defaults (0.98, 0.9) and no
  clipping.

## Open

- **pCASL M0 TR.** The pCASL timing is confirmed (labeling duration, delays, no background suppression;
  [bids-convert.md](bids-convert.md)). But the M0 volumes are fully relaxed (mdh199: M0 / the fully relaxed
  signal fitted from the control blocks, median 1.00; it would be 0.92 in GM with a 3.58 s recovery), while
  `--tr` is the sidecar's `RepetitionTimePreparation`, the readout TR 3.58 s. oxford_asl therefore scales the M0 up
  by 1/(1 − exp(−3.58/1.3)) ≈ 1.07, and the pCASL CBF reads about 6% low. Undecided: give the M0 volumes a
  long `RepetitionTimePreparation` in the conversion rule (or a per-run `--tr` setting). It would raise pCASL
  CBF, not explain why it reads high.
- PASL: the end of the Q2TIPS train (second `BolusCutOffDelayTime`) is unknown; oxford_asl does not use it.
- bch001's pCASL and bch045's PASL DICOMs are not in `raw_data` yet: those sessions have no ASL run.
- The PASL runs have no field map: no distortion correction (as the collaborators').
