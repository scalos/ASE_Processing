# Region lookup tables

`wmgmbs_lut.txt`: three aggregate regions for ROI fits, written per subject by
`Scripts/makeRegionSeg.m` as `anat_fs_wmgmbs_ase.nii.gz` (same 1 mm grid as `anat_fs_aparc_aseg_ase.nii.gz`).

| code | name | FreeSurfer aparc+aseg labels |
|---|---|---|
| 60001 | WM | 2, 41 (Left/Right-Cerebral-White-Matter) |
| 60002 | GM | cortex: 3, 42 and 1000–2999 (aparc); deep GM: 10, 11, 12, 13, 17, 18, 26, 28 (Left-Thalamus, -Caudate, -Putamen, -Pallidum, -Hippocampus, -Amygdala, -Accumbens-area, -VentralDC) and 49, 50, 51, 52, 53, 54, 58, 60 (the same on the right) |
| 60003 | BS | 16 (Brain-Stem) |

The voxel-median regions of `aseSweepCollect.m` (`wm`, `gm`, `bs`) use the same labels
(`Aux_Mat_Functions/asegOccupancy.m`), where a region covers at least half of an ASE voxel.
ROI fits use the pipeline's ROI membership instead (`minOverlapFrac`, default 0.25, weighted by occupancy).

`maskVsImErr.lut`: FSLeyes lookup table for the category maps of `Scripts/compareMaskImErr.m`
(`imErrCompare/maps/<subject>_<run>_maskVsImErr.nii.gz`: 1 kept by both, 2 excluded by the quality mask
only, 3 by An Lab's imErr < 30 only, 4 by both). Label 1 has no entry, so kept voxels show the underlay;
colours as in `Scripts/maskImErrMapFigure.m`. Load with
`fsleyes <underlay> <map> -ot label -l <repo>/calibration/luts/maskVsImErr.lut` (a path works for `-l`),
or in the GUI: overlay display settings → overlay type "Label image" → lookup table → Load.
