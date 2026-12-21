# FreeSurfer recons (`recon`; `hemoRecon.py`)

The anatomy stage reads each session's FreeSurfer recon from `anatomy.fsRecon`
(`o2co2_ase/fsrecon/<subject>_<session>`). The cohort's recons were made outside the pipeline (FreeSurfer 7.4.1,
single-threaded, `recon-all -i <T1> -all`, then `segmentBS.sh`; 5-12 h each). The `recon` stage makes them for new
sessions the same way, so a new session goes **unpack → convert → recon → anat → ...**.

```
bash bin/hemoSubmit.sh recon                                   # every converted session with a T1 and no recon
bash bin/hemoSubmit.sh recon --sessions sub-mdh210_ses-261218  # these
bash bin/hemoRecon.sh list                                     # every session: its T1 and its recon's state
```

## Per session

In the clean FreeSurfer environment of [unpack.md](unpack.md) (`freesurfer.home`; `LD_LIBRARY_PATH` and the login
shell's `FSFAST_HOME`, `MNI_DIR`, `SUBJECTS_DIR`, ... cleared; `SUBJECTS_DIR` set to the recon's folder):

1. **The T1:** the first name of `recon.t1` present in the session's `anat/` (study file:
   `acq-memprage_rec-rmsnorm_T1w`, then `acq-memprage_rec-rms_T1w`). The cohort's recons used the normalized RMS
   T1; the XA60 sessions (mdh210-212) have no normalized copy and use the RMS one. The record names the T1 used.
2. `recon-all -sd <dir> -s <name>.inprogress -i <T1> -all -openmp <n> -itkthreads <n>`, `n` the task's cores
   (`slurm.recon.cpus`, default 4; `--cpus` for one submission). Only some recon-all steps use threads.
3. `segmentBS.sh <name>.inprogress <dir>`: the brainstem substructures (`recon.brainstem`, default on), which the
   anatomy stage converts (`brainstemSsLabels.v13.FSvoxelSpace.mgz`). It runs on the MATLAB runtime bundled with
   FreeSurfer 7.4.1 (no license).
4. The recon is checked (`T1.mgz`, `aseg.mgz`, `aparc+aseg.mgz`, the brainstem labels), its record written
   (`scripts/hemo-recon.json`: the T1 and its MD5, FreeSurfer's version, the commands, threads, hours; the
   commands' output in `scripts/hemo-recon.log`), and `<name>.inprogress` renamed to `<name>`.

## Existing recons are never touched

A session whose recon folder exists, or that has a `<name>.inprogress` folder (a failed or running attempt), is
not reconned: `hemoSubmit.sh recon` leaves it out of the default list, and refuses it in `--sessions`. To redo
one, remove its folder by hand. Because the work happens under `<name>.inprogress`, a half-made recon never sits
where the anatomy stage looks: `anat` checks that the recon is there (`mri/`) before submitting, and says
"submit recon first" or "not finished" otherwise.

## Settings

| key | default (study file) | meaning |
|---|---|---|
| `recon.t1` | `[]` (`["acq-memprage_rec-rmsnorm_T1w", "acq-memprage_rec-rms_T1w"]`) | the T1 to recon, in order of preference |
| `recon.brainstem` | `true` | also `segmentBS.sh` |
| `anatomy.fsRecon` | (`../../../o2co2_ase/fsrecon/{subject}_{session}`) | where the recon goes, and where the anatomy stage reads it |
| `freesurfer.home` | (`/usr/local/freesurfer/stable7.4.1`) | the FreeSurfer that runs |
| `slurm.recon.*` | 4 cores, `8G`, 1 day | per session; the cores are recon-all's threads |
