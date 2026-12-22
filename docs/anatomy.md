# The anatomy stage (`hemoAnat.sh`)

Step A1 of [architecture-plan.md](architecture-plan.md). Per session, the stage makes the subject's FreeSurfer anatomy in T1 space, once, in the BIDS derivatives. Every modality then registers to it. It reads the BIDS dataset written by `hemoConvert.sh` ([bids-convert.md](bids-convert.md)) and the FreeSurfer recons. Recons are not run here: they are the collaborators' and are linked, not copied.

```
bin/hemoAnat.sh run   [--sessions a,b] [--overwrite]    make what is missing or stale
bin/hemoAnat.sh check [--sessions a,b]                  the state of every output
```

Common options:
- `--config <file>` and `--set key=value`, as for every script.
- `--sessions` takes BIDS labels (`sub-bch046_ses-250816`) or source IDs (`bch046_250816`, split by `convert.idPattern`). The default is every session in the dataset.

Requirements:
- nibabel and numpy: the wrapper uses `$HEMO_PYTHON` when set, else `python3` if it has them, else FreeSurfer's `fspython`.
- AFNI (`3dcalc`, `3dUnifize`).
- No FreeSurfer: the `.mgz` volumes are read with nibabel.

Settings:
- `paths.allSubjDir` (the derivatives dataset, `hemoProc/derivatives/hemostat`) and `paths.bidsRoot` (`../..`).
- The `anatomy` keys `fsRecon`, `derivedVolumes`, `regTargetName`, `tissueMaskName` and `xventExcludeLabels` ([settings.md](settings.md)).

## What a session gets

```
<bidsRoot>/derivatives/
  freesurfer/
    dataset_description.json
    sub-bch046_ses-250816 -> ../../../o2co2_ase/fsrecon/bch046_250816      relative link (anatomy.fsRecon)
  hemostat/
    dataset_description.json            GeneratedBy; DatasetLinks raw (../..) and freesurfer (../freesurfer)
    sub-bch046/ses-250816/anat/
      sub-bch046_ses-250816_desc-fs_T1w.nii.gz          T1.mgz
      sub-bch046_ses-250816_desc-aseg_dseg.nii.gz       aseg.mgz
      sub-bch046_ses-250816_desc-aparcaseg_dseg.nii.gz  aparc+aseg.mgz
      sub-bch046_ses-250816_desc-wmparc_dseg.nii.gz     wmparc.mgz
      sub-bch046_ses-250816_desc-brainstem_dseg.nii.gz  brainstemSsLabels.v13.FSvoxelSpace.mgz
      sub-bch046_ses-250816_desc-fsbrain_T1w.nii.gz     brainmask.mgz
      sub-bch046_ses-250816_desc-regtarget_T1w.nii.gz   registration target: T1 x step(aseg), 3dUnifize
      sub-bch046_ses-250816_desc-tissue_mask.nii.gz     aparc+aseg > 0 minus xventExcludeLabels
      *.json                                            sidecars: Description, Sources (BIDS URIs)
      provenance/<name>.json                            each output's record
      provenance/stage-anat.json                        the stage's record (below)
```

- **The volumes.** They keep FreeSurfer's conformed 256³ grid: no resampling, the same voxels and data type as `mri_convert` gives, and the same transform up to float32 rounding: nibabel and `mri_convert` can round the origin differently by one float32 step (about 1.5e-5 mm; 9 of 23 cohort sessions, 2026-12-22), enough to move the ASE → T1 registration by about 0.4° / 0.1 mm (`3dAllineate` is sensitive to it; [architecture-plan.md](architecture-plan.md), status 2026-12-21). On bch046 all eight outputs are identical to `asePreProcess.sh` stage 4's former `anat/anat_fs_*` files.
- **`derivedVolumes`.** T1, aseg and aparc+aseg are required. A volume missing from a recon is a warning: for example, a recon without the brainstem module gets no brainstem labels.
- **The recon link.** It is relative, so it resolves on the cluster and in the mirror alike. Where a recon lives is a setting: `anatomy.fsRecon`, with `{subject}` and `{session}` (the BIDS labels), relative to `paths.allSubjDir`. A changed setting moves the link on the next run, and the run logs it.

## The raw T1 trace

The recon's input (`mri/orig/001.mgz`, …) is compared voxel by voxel with each raw T1 of the session in the BIDS dataset. The one that matches becomes an input of `desc-fs_T1w`. Its record then reaches the raw file, and through `sourcedata/…/convert.json` the DICOMs.

The outcome is written in the stage record and in the T1's sidecar (`RawT1Trace`):

| outcome | meaning |
|---|---|
| `traced: <raw T1> is identical voxels` | the recon was run on that file (bch046: `rec-rmsnorm`, the RMS-combined, normalized MEMPRAGE) |
| `traced: … same image, scaled differently` | the same image at another intensity scale (correlation > 0.9999) |
| `not traced: no raw T1 in the dataset for this session` | the T1 series was not copied into `raw_data` (architecture-plan.md, question 7), or the recon came from another visit (mdh200) |
| `NOT MATCHED: …` | the session has raw T1s and none is the recon's input: a warning. The comparisons are listed with their correlations. |

Once the missing T1s are copied and reconverted, `run` picks them up: the trace is redone and the T1 gets its raw input.

## Records and staleness

- **Output records.** Each output has a record (`lib/hemoProvenance.py`) with BIDS URIs:
  - `bids::<path>` for this dataset;
  - `bids:raw:<path>` and `bids:freesurfer:<path>` for the linked datasets.
  - Paths outside every linked dataset stay absolute.
  
  A record therefore reads the same on the cluster, in the mirror and in a copy.
- **Raw inputs.** A raw BIDS input counts as current while its MD5 still matches the one `convert.json` recorded.
- **The stage record** (`provenance/stage-anat.json`) holds:
  - the settings and the code version;
  - the recon: its link, its target and its FreeSurfer build stamp;
  - the trace, the outputs and the warnings.
- **`run` skips current sessions.** A session whose outputs are all current is skipped; `--overwrite` redoes it. Otherwise the stage says what changed and remakes the session's outputs.
- **A remade output holding the same image keeps its old file** (since 2026-12-18): same stored voxels, bit for bit (data type and scaling included), on the same grid (shape, voxel sizes, sform and qform). Header extensions (AFNI's time-stamped history), the description and the compressed bytes are ignored. So `--overwrite` (e.g. after a raw T1 is added, to trace it) leaves what was made from the anatomy current; the log says `<file> unchanged (same image): kept`. Records and sidecars are rewritten either way.
- **`check`** lists every session that is not current, with the reasons, down the chain. For example, a changed raw T1 makes `desc-fs_T1w` stale, and the registration target with it.

## Relation to `asePreProcess.sh`

Since step A2 (2026-12-17), `asePreProcess.sh` stage 4 links the session's `ase/anat/` files (`anat_fs_*`, names from `anatomy.fsVolumes`) to this stage's outputs, with a record per link, and stops with "run hemoAnat.sh run" when one is missing or not current. It no longer converts the recon itself.

The old AFNI anatomy route was removed on 2026-12-17:
- the `session_afni_nortc` "_al" volumes;
- `anatSource`, `transferSrcDir`, `transferNames`, and the SynthSeg tissue-fraction keys.

The collaborators' `o2co2_ase/analyzed/*/session_afni_nortc` folders are untouched. The NCRC and CBF regional sources still read their labels there.
