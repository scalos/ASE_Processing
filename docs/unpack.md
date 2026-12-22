# Unpacking raw DICOM sessions (`unpack`; `hemoUnpack.py`)

Some sessions arrive as one folder of unsorted files, as the scanner exports them (mdh210-212, XA60: about
1700 `MR.*` files each). The conversion reads one folder per series (`convert.dicomDir`, e.g.
`raw_data/<id>/dcm/<NNN>/`), the layout FreeSurfer's `dcmunpack` makes. The `unpack` stage runs `dcmunpack` to
make it, so a new session goes **unpack → convert → anat → ...**.

```
bash bin/hemoSubmit.sh unpack                                  # every raw session, one task each
bash bin/hemoSubmit.sh unpack --sessions mdh210_261218         # these
bash bin/hemoUnpack.sh list                                    # every session folder: raw or unpacked
```

## Which sessions are raw

A session folder (`unpack.rawDir`, with `{id}`; study file: `../../../o2co2_ase/raw_data/{id}`) is **raw** when it
holds files and its series folder (`convert.dicomDir`) is missing or empty. Which files are DICOM is up to
`dcmunpack`'s scan (it reads headers, not names). A session already unpacked is never touched; `--sessions` with
one stops the submission. `convert` lists only sessions whose `dcm/` holds series folders, and says
"submit unpack first" for one that does not.

## What a task does

In a clean FreeSurfer environment (`freesurfer.home`; study file: 7.4.1): `LD_LIBRARY_PATH` is cleared (the
login shell's MATLAB 7.14 libraries made `mri_probedicom` fail with `CXXABI_1.3.8 not found`), and so are the
login shell's FreeSurfer variables (`FSFAST_HOME`, `MNI_DIR`, `SUBJECTS_DIR`, ...: `SetUpFreeSurfer.sh` keeps
values already set, and the login shell's point at 6.0). Then:

1. **Scan** (the slow part: `dcmunpack` runs `mri_probedicom` twice per file, about 1 s a file, 27 min for mdh210):
   `dcmunpack -src <session> -index-out index.dat -scanonly series-info.dat`. No `-targ`, so no series need
   naming (with `-targ`, dcmunpack stops with "need input runs").
2. **Copy every series** the scan found, reusing its index (seconds):
   `dcmunpack -src <session> -targ <temp> -index-in index.dat -copy-only -run <N> dcm nii series_<N> ...`.
   `-copy-only` copies the DICOMs into `dcm/<NNN>/` (zero-padded) and runs no conversion; `nii series_<N>` is
   required by `-run` and unused. Each `dcm/<NNN>/` also holds dcmunpack's `log/` (a header dump of the series);
   the converter reads only the digit-named folders.
3. **Check and move into place:** each series folder must hold the files the index lists for it. Only then does
   `dcm/` move into the session folder; the rest (dcmunpack's logs, the scan, `unpack.json`) becomes `dcm.unpack/`.

The temporary folder is beside the session folder (`.<id>.unpacking`), so dcmunpack's search of the session
folder never sees it. A failed task leaves the session raw and its temporary folder for inspection; the next
attempt removes it (only a folder this script made: it carries a marker file).

`dcmunpack -auto-runseq` (its "every series" option) is not used: it writes flat files named by series
description instead of `dcm/<NNN>/`, and skips scouts and setters by name.

## The record: `dcm.unpack/unpack.json`

The session, its source and series folders, FreeSurfer's home and version (`build-stamp.txt`), both commands,
start time and duration, per series its folder, description (from the scan) and file count, and `filesLeftOut`:
files in the session folder the scan did not take as DICOM.

## Speed

Sessions run in parallel, one array task each, so a batch takes about as long as one session (30 min for
1700 files). One session's scan cannot be spread over cores: dcmunpack probes files one by one. Reading is not
the limit (the time goes to starting `mri_probedicom` twice per file), so copying the files to a node's local
disk first would not help.

## Settings

| key | default (study file) | meaning |
|---|---|---|
| `unpack.rawDir` | empty (`../../../o2co2_ase/raw_data/{id}`) | a raw session's folder; absolute, or from `allSubjDir` |
| `convert.dicomDir` | (`../../../o2co2_ase/raw_data/{id}/dcm`) | where the series folders go (the folder the conversion reads) |
| `freesurfer.home` | empty (`/usr/local/freesurfer/stable7.4.1`) | the FreeSurfer whose `dcmunpack` runs (and later `recon-all`) |
| `slurm.unpack.*` | 1 core, `2G`, 3 h | per session |
