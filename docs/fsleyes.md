# Viewing ASE data in FSLeyes (`fsleyes_ase`)

`fsleyes_ase/` is a FSLeyes plugin. It shows the 1D ASE signal curve under the cursor next to the maps, describes every file, and loads sets of files with their display settings ("presets"). It also opens painted group statistics runs: the maps on the MDH template, a searchable list of regions with their statistics, and each subject's values of a region in the plot (since 2026-12-10). It replaces the MATLAB `ASE_Viewer` as the default viewer; `aseView.sh --matlab` still opens the old one.

Plan and design: the "ASE Viewer → FSLeyes Plugin Plan" doc (claude.ai artifact). Built and checked on real data 2026-12-08; group statistics, the regions panel and the group plot added 2026-12-10: decisions and validation at the end of this page.

## Install

FSLeyes comes with FSL. Install the plugin into FSLeyes' own Python, once per machine:

```bash
$FSLDIR/bin/python -m pip install -e /path/to/ASE_Processing/fsleyes_ase
#   (older FSL: $FSLDIR/bin/fslpython -m pip install -e ...)
```

`-e` (editable) means a `git pull` updates the plugin; no reinstall is needed unless `pyproject.toml` changes (it did on 2026-12-10, for the ASE regions panel: run the install line once more). This also installs the `fsleyes-ase` command in `$FSLDIR/bin`. FSLeyes ≥ 1.0 is needed; it was developed against 1.20 and used with 1.18 on macOS.

## Open a session

```bash
bash bin/aseView.sh <subject>                         # views and panels, no volumes ("Layout")
bash bin/aseView.sh <subject> --preset "Fit review"   # asks which fit run (nothing preselected)
bash bin/aseView.sh <subject> --preset "Fit review" --run finalQuality   # the run by tag or folder name
bash bin/aseView.sh <subject>/session_ase/fits/<run>  # that run, "Fit review"
bash bin/aseView.sh <file.nii.gz>                     # "Layout" with the file loaded
bash bin/aseView.sh <subject> --preset "Motion QC"
bash bin/aseView.sh <subject> --download              # fetch placeholders the preset needs (asepull)
bash bin/aseView.sh --list-presets                    # the presets, built-in and your own
bash bin/aseView.sh <allSubjDir>/group_stats/<run>    # a painted group statistics run ("Group statistics")
```

`aseView.sh` calls `fsleyes-ase` (or, when that is not on PATH, the plugin in FSLeyes' own Python: `$FSLDIR/bin/fsleyes-ase`), which starts FSLeyes with `--showAllPlugins` and a small runscript that loads the preset. Inside FSLeyes the plugin is also reachable without the launcher:

- **View → ASE plot**
- **Settings → (Ortho view) → ASE file info / ASE manifests / ASE session files / ASE regions**
- **Tools → Load ASE preset… / Save ASE preset…**

(FSLeyes hides third-party plugins unless started with `--showAllPlugins`, or until they are enabled once from **File → Load plugin**.)

## The ASE plot

Select any file of a fit run (a map, `_aseSorted`, …); the plot shows that run. Three modes: Voxel, ROI, and Group (a group statistics run's subjects for one region).

- **Voxel mode:** the signal (log scale, as `ASE_Viewer`) of the voxel under the cursor, per echo, coloured by regime (short / long / excluded), with the fitted short- and long-regime curves, the band between the regimes (the edges the fit used: `regimeEdges` in the manifest, so `tauRegimeEdges` when set, else t_crit with `tCrit_buffer` and the 1.5x t_crit line) and the readout (R2, R2′, vCBV, OEF, RMS, imErr).
- **ROI mode:** the weighted mean signal of a region (the same weights the fit used, from `_roiMembership.csv.gz`) with the ROI fit from `_ROI_Stats.csv`. The region list holds the regions containing the cursor voxel, largest fraction first; **Show region** adds the region as an overlay.
- **Group mode:** each subject's value of one region in a group statistics run (`group_ROI_long.csv`), against the model term chosen in the ASE regions panel (the plot has the same summary and term choices, kept in step with the panel; so is the region). Age: value against age, the group model's line (age and sex at the sample's mix: the same least-squares fit the table reports) and, dashed, the model refitted on the run's subset (`group.subsetLine`, e.g. `age<40`; off unless set). A categorical term (any covariate with levels: `sex_2`, or e.g. `group_mdt`; numbers or text, two or more levels): one column per level, with a grey box (median, quartiles) and each level's mean with its 95% confidence interval (t interval of the plotted values). **Adjusted** (shown for categorical terms, on by default): values adjusted to the mean of the model's continuous terms (age), so the level means are the model's estimates and their differences the table's β; off: raw values and raw means. The y-axis label says which. Levels are labelled `<column> <level>` (`sex 2`, `group mdt`). Colour: one per level of the run's `group.colourBy` column (the **colour** choice beside the term switches to any column of `group_ROI_long.csv`, or one colour, without rerunning); marker shape: one per level of `group.markerBy`. Nothing is read from subject names. The subject whose map you last selected, or the point you click, is circled and named; the readout gives the table's numbers for the region (n, adjusted mean, β, p, q) and that subject's value against the model's prediction. The group run is the FSLeyes session's group run: the last one opened, or the one chosen with **Group run…** (on the plot in Group mode, or in the regions panel; both change the same choice); the status line names it. Choosing a region of a group run in the regions panel switches the plot to Group mode; on a subject, switch to it yourself to see where the subject sits. **Save CSV…** saves the subjects' values and the lines.
- **Voxel / ROI mode, 3D** (checkbox **3D**, since 2026-12-11; fit runs with two echoes or more): the fit as surfaces over tau (x) and the echo time TE (y), log signal vertical. With two echoes the long-regime fit `ln S = a − R2·TE − R2′·|tau|` has two regressors, so it is a plane: its tilt along TE is R2 (the 2D plot's two echo lines are its edges, R2·ΔTE apart), along tau R2′. The short regime `ln S = b + k·tau² − R2·TE` is a sheet curved along tau with the same tilt along TE. Each frame sits at its own tau and TE, coloured and shaped as in 2D, with a grey stem to its regime's surface (its residual); excluded frames have none. The long plane continues faintly to tau = 0, where its height above the short sheet (orange segment) is vCBV (`a − b`, the same at every TE). The short regime has only echo-1 frames in our data (echo 2 starts at tau ≈ 32 ms after the TE offset), so the short sheet's TE tilt is the long fit's R2, not fitted from short frames. The regime band is drawn as two faint walls; the current frame is the green point; clicking a frame moves the volume slider, as in 2D. The fit may be weighted (z-shim); the surfaces are the weighted fit, and the plot does not show the weights. 3D shows the selected run only (Stack is for 2D). Surfaces, lines and points outside the vertical range (that of the used frames, plus the vCBV gap) are cut, as the 2D plot cuts them at its limits. Rotation, Home and the standard angle work as in Group mode; changing mode goes back to the standard angle. Single-echo runs fit `[1, −tau]` only (a line): 3D then says so and shows 2D.
- **Group mode, 3D** (checkbox **3D**, since 2026-12-11): the model as a surface over two of its columns, the summary vertical: the chosen term's column and a second column of the model, chosen in the box next to 3D (continuous columns listed first; e.g. sex against age). Each subject sits at its own values, with a grey stem to the surface: its residual, the distance the test judges the coefficients against. The surface is the same least-squares fit as the table and the 2D lines (its tilt along each axis is that term's β); model terms on neither axis are held at the sample's mean (categorical: its mix), and each point is moved by the same amount, so the stems stay the residuals (the vertical axis label then says "adjusted to mean …"). A categorical axis has one position per level, with the model's line at each level; with two levels the surface is the plane of the 0/1 column, so the two lines are parallel, β apart. **Adjusted** (shown when the second axis is continuous): each point also slid along the surface to that column's mean (grey, dotted path), landing on the 2D Adjusted values, with the model's line at the mean in red: the 2D Adjusted plot is this view seen along the second axis. Opens at matplotlib's standard angle (elevation 30°, azimuth −60°); drag to rotate; the rotation is kept while you change region, summary or subject; **Home** (toolbar) goes back to the standard angle, as does turning 3D off and on. The toolbar's zoom box does not apply in 3D. Nothing in it is specific to age or sex: any two columns of the model work, in either order. **Save CSV…** adds `z_plotted` (and `z_slid_to_mean_<column>`) and the surface's grid.
- The current volume of `_aseSorted` is marked: a green vertical line and its point drawn larger in green (in its echo's marker shape). Clicking a point sets the volume slider to that frame; moving the slider moves the mark.
- Points are drawn at 60% opacity with the black fit lines behind them (echo 1 solid, echo 2 dashed).
- **Zoom:** the toolbar next to the controls (matplotlib's; in a narrow panel the controls and the toolbar wrap onto a second line): Zoom (drag a rectangle), Pan, Back / Forward, Home. A zoom stays while the cursor moves to other voxels, until Home. While Zoom or Pan is on, a click on a point does not change the frame.
- Checkboxes: excluded points, fits, t_crit band, legend; **Stack** gives one panel per loaded fit run (and per other 4D file with the same axis unit), top of the overlay list first.
- **Save figure…** (PNG/PDF/SVG) and **Save CSV…** (the plotted points and curves).
- Other 4D files (motion QC sets, raw series) are plotted against the frame axis their sidecar names (e.g. dTE in ms).

Fit runs made before 2026-12-08 have no `_aseSorted`; the plot then says so. Refit to get it (fit output group `sorted`, on by default).

If `_aseSorted` is an asesync placeholder (not downloaded), the plot says so with its size instead of reading it: double-click it in ASE session files (or `asepull` it), then select the map again. If it cannot be read for another reason, the error is shown once and the load is not retried until the file changes on disk. (Before PR #25, 2026-12-08, a placeholder made the plot retry the load endlessly: FSLeyes at full CPU, showing "Loading ...".)

## Panels

- **ASE file info:** the selected file's description, path, header essentials, storage encoding, the frames-table row of the current volume, and its provenance. **Check current / stale** runs `aseProvenance.py check` on it (reads every input, so it runs on request, in the background). In the mirror it reads the cluster paths of the record under the mirror and reports inputs not downloaded as unverified, or probably stale when they changed on the cluster after the file was made ([outputs.md](outputs.md), Provenance).
- **ASE manifests:** the directory manifests of the loaded files (session, motion QC, fit run), each once, as collapsible trees.
- **ASE regions:** every region of the selected file's fit run, or of its group statistics run (below). **Show** (when a fit run and a group run are both available, since 2026-12-11): which of the two the panel lists. Until you choose, the panel follows the selected overlay; once chosen, the choice stays while you select other overlays. The group run offered is the session's group run (the last opened, or chosen with **Group run…**, which the panel shows in both cases), so Group run… also changes the group run listed. A source whose images are not loaded (the group run after its template maps were removed, or a subject's run while only group maps are loaded) is still listed with its details and still drives the ASE plot, but its regions get no outline or cursor move, and the line above the list says "not displayed": a subject's ASE grid and the MDH template are not registered to each other. A filter box matches readable and raw names word by word ("caud ant cing" finds both caudal anterior cingulates; "lh put" the left putamen); columns sort on a click. Choosing a region outlines it (one green outline that moves to each new choice; **Keep outline** pins it as its own overlay), puts the cursor on its voxel nearest its centre, and for a fit run shows the region in the ASE plot (ROI mode). A click in the image selects the region there. **Copy details** copies the details as tab-separated text.
  - *Fit run:* columns nVox, % kept, OEF (ROI fit). Details: ROI fit and voxel median of OEF, R2′, vCBV and R2; nVox and kept; per quality bit the share of the region it flags (with any other bits: the ROI table's `fracExcl_b<k>`) and the share it alone flags (from `qualityFlags`), voxels weighted by how much of each lies in the region, as the ROI table; and the total excluded. Then the same region's results in a group statistics run (matched by region name): n, adjusted mean, and β, p, q of each term, for every summary. The run is the last group run opened in this FSLeyes session, or the one chosen with **Group run…** (the line above the list names it).
  - *Group run:* a summary (OEF, OEF_med, …) and a term (age per decade, sex_2, …); columns n, β, t, p, q. p < 0.05 is coloured by sign (red up, blue down), q < 0.05 bold; sorted by p. Details: every summary side by side (n, mean, SD, adjusted mean, then β, SE, t, p, q of each term). Regions painting dropped (overlap, templates disagree: e.g. Left-Hippocampus, brainstem parts) are greyed and cannot be outlined.
- **ASE session files:** every NIfTI of the session's top level, `motion_qc/` and each fit run, with descriptions. Files not downloaded from the cluster (asesync placeholders) are greyed, with their size; double-click loads a file, asking to download a placeholder first. **Open session…** and **Load preset…** buttons. Load preset (also Tools → Load ASE preset…) replaces what is open: it removes every overlay first, including masks and outlines made in memory (quality bit masks, kept region outlines); double-clicking a file adds it. Its folder may be a session or a group statistics run, so one FSLeyes session can switch between a subject and the group (one at a time: they are on different grids, a subject's ASE grid and the MDH template, with no registration between them). The presets offered follow the folder (Group statistics for a group run, the others for a session); the fit run list appears only for a preset that needs a run.

## Presets

A preset is a JSON file: the files to load, display overrides, and the panels to open. Built-in ones are in `fsleyes_ase/fsleyes_ase/presets/`.

**Files are named by their records** (since 2026-12-14; `fsleyes_ase/records.py`), never searched for on disk:

| key | file | from |
|---|---|---|
| `session:<setting>` | a session file by its settings name (`baseName`, `brainMaskName`, `aseProcName` with `"echo": k`, `segNames_grid` with `"select": "aparc_aseg"`) | the session manifest (`layout.names`) |
| `motion_qc:<name glob>` | a motion QC file (`anchors_*`) | the motion QC manifest |
| `fit:<key glob>` | a file of the chosen fit run by its manifest key (`OEF`, `SNR_e*`, `aseSorted`) | the run's `_manifest.json` |
| `painted:<column glob>` | a painted map of a group run (`*_t`) | `painted_manifest.json` |

A key the records do not hold matches nothing, and the preset says which (unless `"optional": true`); a session without a manifest has no session files. Recorded paths are the cluster's: a fit run's or group run's file is found by its place inside the run folder (here, in the mirror or a copy), templates under the mirror. A `"pattern"` item (a glob relative to the session or group run folder, matched only where it says) is for files no record names, such as hand-made ones. Built-in presets:

| preset | loads |
|---|---|
| Layout (default) | the initial setup: opens the workspace (ortho view, ASE plot, file info, manifests, session files) and loads no images; then load a preset or double-click files |
| Fit review (default for a fit run folder) | the chosen fit run's `_aseSorted`, R2′, vCBV, OEF, quality mask; `ase_base` underneath; plot, info, manifests |
| Preprocessing QC | `ase_e1_proc`, brain mask, segmentations on the ASE grid, the anatomy underneath, `ase_base_al` |
| Motion QC | `ase_e1_proc`, `motion_qc/anchors_*`, `motion_qc/repdiff_*`; plot |
| Z-shim | the chosen fit run's R2′, Gz, z-shim fraction low, SNR, `_aseSorted`; plot |
| Quality | the chosen fit run's quality bits: one mask per enabled bit and one for any bit (shown), the maps each criterion tests (hidden), OEF over `ase_base`; info, plot, session files. See below |

**Quality preset.** `qualityFlags` holds one number per voxel (bit *b* set = criterion *b* failed), which no colour map makes readable. The preset decodes it into masks made in memory (nothing is written): "excluded: any bit", and one per enabled bit, named with its rule and threshold and the share of the brain mask it flags (e.g. `b2 vcbvZ: |vCBV_z| > 10.75 (7.3%)`), each in its own colour. Toggle them with the eye icons. With a bit mask, `qualityFlags`, `qualityMask` or a criterion's input map selected, **ASE file info** shows, at the cursor, every bit's rule, the value it tested and whether it is set, and the count of voxels each bit flags. The masks and counts cover the brain mask (the fit flags the whole field of view). Bit names and thresholds come from the fit's manifest (`qualityBits`, `qualityInfo` with the vein threshold, fits since 2026-12-08), else from the ROI table and `fitOpts.quality`. Without the fit output group `raw` the values shown for b0 and b5 are the clipped maps. Selecting a bit mask makes the plot show that run.

**Choosing the fit run.** Nothing picks a fit run for you. Fit review, Quality and Z-shim (and any saved preset with fit files) show one run, and you name it: open a fit run folder, pass `--run <tag or folder name>`, or choose it in the list FSLeyes shows (date and tag). Nothing is selected in that list and OK stays disabled until you pick a run; cancelling opens the panels without fit files. The Load preset dialog has the same list below the preset. Fit maps are named with their run's tag in the overlay list (`OEF [finalQuality]`, quality bit masks too), and the session files panel expands only the runs with a file loaded. In a preset, `fit:` keys are files of the chosen run. `"optional": true` lets an item match nothing; `"under": true` puts the file below the others; `"bits": true` (on a `qualityFlags` file) adds the quality bit masks; `"display": {"visible": false}` loads a file hidden. Files load in the order listed, and the first one sets FSLeyes' display space, so presets start with a file on the ASE grid.

**Group statistics preset** (`aseView.sh <group_stats run>`; `"kind": "group"`: `painted:` keys, `{background}`, `{regions}`, `{regionLut}` from its `painted_manifest.json`, and `"clipBy"` to clip a map by its sibling file). A group run's tables and painting are found through its `group_manifest.json`; group runs made before 2026-12-14 (flat, without it) are not read: run the group statistics again. It needs a painted run ([outputs.md](outputs.md), Painted maps; group runs since 2026-12-14). It loads the background named in the manifest (the MDH brain; a cluster path is found under the asesync mirror), the painted regions as a label overlay with their names (hidden; the location panel names the region under the cursor), the adjusted means (hidden), the p-maps (hidden) and the t-map of every summary and term, each shown only where its p-map is below 0.05 (FSLeyes clip image, clipping range 0–0.05; exact per region, whatever its n; FSLeyes would keep voxels whose p is NaN, outside the painted regions, so the loaded p-maps have NaN set to 1 in memory, the files unchanged), red-yellow up and blue down from |t| 2 to 6. Only the OEF age t-map is visible at first; switch maps with the eye icons. 30 maps of the template's size take about 0.6 GB of memory.

**Tools → Save ASE preset…** saves the open files (with their current colour maps and ranges) and panels as a user preset in `~/.config/ase_fsleyes/presets/` (`$ASE_FSLEYES_PRESETS` overrides). Each file is saved by its record key when a record names it (a fit run's file as `fit:<key>`, so loading the preset asks which run; a session file by its setting), otherwise by its path relative to the session. A user preset with a built-in's name replaces it.

## Placeholders

On a machine that mirrors the cluster with asesync ([asesync.md](asesync.md)), files not yet downloaded are 0-byte placeholders. FSLeyes cannot open them, so the plugin skips them when loading a preset and says which. `--download` (or answering Yes in the dialogs) fetches them with `asepull` first, showing the total size.

## Tests

```bash
cd fsleyes_ase && $FSLDIR/bin/python -m unittest tests.test_core tests.test_regions tests.test_gui
```

`test_core`: unit tests on a synthetic session (fit run reading, plot, the 3D fit plot (its echo lines are the 2D curves, each stem is the frame's residual to its regime's surface, the vCBV gap, picking, one echo refused), presets and the chosen fit run, quality bits, launcher and `--run`). `test_regions`: region names and search, group runs (summaries, terms, rows, details, the painted region image, the background found in the mirror, per-subject values), a fit run's per-bit shares, the comparison by region name, the group plot (fit equals least squares, categorical terms: adjusted means equal the model's estimates, text and three-level columns, picking, CSV), the 3D plot (the surface is the model, points moved off the terms not on the axes, the slid points equal the 2D adjusted values, either axis order, three text levels, CSV), the group preset and launcher. `test_gui`: FSLeyes on the same session: Fit review (panels, voxel and ROI plots, readout, zoom kept and Home, 3D in Voxel and ROI mode (a rotation kept as the cursor moves, Stack still one run, back to 2D), Show region, frames row, session-files panel), the preset loaded again into open views (no display errors, nothing left over), the fit run dialog (nothing preselected, OK disabled until a run is chosen); and on a synthetic group run: the Group statistics preset (clipping by p, NaN p-values), the regions panel (filter, outline, cursor, click, Keep; Show with a fit run and a group run loaded, the choice kept, a group run whose files are removed listed without outline or cursor move), the plot's Group mode in step with the panel, its 3D view (second-axis choice, Adjusted shown, the standard angle, a rotation kept through a redraw, Home, back to 2D), a subject's region in the ASE plot with the group's results, and the Load preset dialog for both kinds of folder. It runs under `xvfb-run` on Linux; on macOS set `DISPLAY=:0` (a window opens briefly) and give `ASE_GUI_OUT` an existing folder for its screenshots. Under xvfb FSLeyes does not exit on Close (plain FSLeyes too), so the test ends with `os._exit`.

The MATLAB side is tested by `tests/test_fitViewerOutputs.m` (`_aseSorted` int16 / single, ROI membership file, compressed maps); the provenance mirror check by `tests/test_aseProvenance.py`.

## Decisions (2026-12-08)

Made during the build without input, then reviewed with the user at the check-in the same day; all kept, plus the later ones at the end of the table.

| decision | alternative | why |
|---|---|---|
| `_aseSorted` is int16 with a scale factor, only voxels in the brain mask (`sortedEncoding`, `brainMaskFile`); `single` available | float32 everywhere | About 4× smaller (bch046: 32 MB). Scale = max/32000, so the rounding error is < 0.002% of the brightest voxel, far below the noise |
| Fit images written as `.nii.gz` by default (`compressOutputs`) | keep `.nii` | Maps compress 3–10×. All readers here (MATLAB `existingNifti`, sweep collection, the plugin) accept both |
| ROI membership file holds the final fit weights (after quality, noise and z-shim weighting), not only the overlap fractions | fractions only | The plot's ROI curve then matches the fitted ROI curve; written only with `_aseSorted` (group `sorted`) |
| Sweeps don't save `_aseSorted` (`aseSweep.sh --saveSorted` to keep) | save in every run | Hundreds of runs per sweep; the plot is rarely needed there |
| Preprocessing sidecars come from one `aseProvenance.py session` call after stage 9, driven by a file-name table in `aseSidecars.py` | each stage writes its own description | One place to maintain; works the same for old sessions (backfill; run on the cluster for every session 2026-12-08) |
| Fit sidecars are written by `aseFit.sh` after MATLAB (`aseProvenance.py fitrun`) | written by MATLAB | MATLAB has no MD5; keeps one record writer |
| Description-only records are marked `"provenance": "unknown"` and never make a downstream file stale | no record | Lets old sessions get descriptions without inventing provenance |
| Colour maps: `brain_colours_x_rain` for maps (parula in `ASE_Viewer`), `brain_colours_diverging_bwr` for signed maps and OEF (as `ASE_Viewer`), `hot` for QC | viridis / a bundled parula | Built into FSLeyes |
| Fit review puts `ase_base` (ASE grid) under the maps | `ase_base_al` / anatomy | Keeps the display on the ASE grid, so maps are not resampled |
| ROI mode picks the region with the largest fraction at the cursor voxel; others in the list | ask | One click fewer; the list shows the rest |
| Launcher uses a FSLeyes runscript (`-r`) | a saved FSLeyes layout | Layout strings are FSLeyes-internal and version-dependent |
| Per-window sweep image sets deleted after a successful `--collect` with no subjects left (`--keepImages`) | keep | ≈ 0.5 GB per subject and window; rebuilt if needed. Fit sidecars then report them as a missing input (stale), which is accurate |
| `compress` gzips only old fit runs, not the raw series (`ase_<series>.nii`) | also raw | `rawNii` (`ase_%SERIES%.nii`) is fixed in `asePreProcess.sh`, `aseSweep.sh` and `aseSweepMotionDecide.m`; gzipped raw files would be reconverted from DICOM. Raw stays `.nii` |
| `aseView.sh` opens FSLeyes; the MATLAB viewer is behind `--matlab` | keep MATLAB default | retired 2026-12-11: `ASE_Viewer.m` and `--matlab` removed (git history keeps them) |
| Default preset "Layout" (no volumes); a fit run folder opens with Fit review | Fit review always | Load only what is needed, from the session-files panel |
| Plot: black fit lines behind the points, points at 60% opacity, current frame's point in green | coloured dashed lines in front, opaque points | Lines visible through dense points; chosen from mock-ups |
| Quality bits decoded into in-memory masks inside the brain mask | write per-bit files; a colour map of the flags | Nothing written; readable; the fit flags the whole field of view |

## Validation (2026-12-08)

- **MATLAB:** `runtests('tests')`, 90 passed (R2025b, macOS), including `test_fitViewerOutputs`.
- **A real fit** (bch046, run `20261208_100720_test`): every expected output written; `_aseSorted` int16, 32 MB, exactly the 97,637 voxels of `ase_brain_mask`; maps `.nii.gz`; a provenance record per file. Read with `fitrun.FitRun`: 196 frames as in the manifest; in all 156 fitted regions the ROI signal from `_roiMembership` uses the fit's long frames (`nFrames_L` equal) and its mean residual against the ROI fit is ≈ 0 (max 6e-4 in log S); the RMS differs from `RMS_L` by 3% (median) because the ROI fit weights frames by z-shim F², which are not saved. The fit's maps cover more voxels than the brain mask (bch046: 44k outside it); there the voxel plot says the voxel is outside the brain mask.
- **On macOS** (FSLeyes 1.18), bch046: Layout, Fit review and Quality presets, plot (zoom, current frame, ROI mode), panels, provenance check in the mirror.
- **Not yet tried on real data:** the Motion QC, Preprocessing QC and Z-shim presets; Save ASE preset.

## Group statistics and regions (2026-12-10)

Decisions:

- **One mode on screen at a time.** Group maps are on the MDH template, a subject's on its own ASE grid, with no registration between them in the viewer, so they are never shown together. Load preset (which accepts a session or a group statistics run) clears what is open, so one FSLeyes session switches between them; the two are linked by region name instead (a subject's region details show the group's results; the plot's Group mode circles the subject).
- **t-maps** are shown where the uncorrected p < 0.05 (the painted p-map as FSLeyes clip image); the regions panel lists q (FDR) too, and marks q < 0.05 in bold.
- **No default fit run.** Presets that load fit files show the run the user names (fit run folder, `--run`, or the run list); nothing picks the newest. Fit maps carry the run's tag in their overlay names.
- **The session's group run** (the plot's Group mode and the regions panel's comparison) is the last one opened, or the one chosen with a Group run… button; the plot never picks one by itself.
- **The group plot** is a mode of the ASE plot, not a separate view. Categorical terms are general (any covariate, text or numeric levels, two or more); values adjusted to the mean of the continuous terms by default (their level means are then the model's estimates), raw on request; boxes and 95% CIs show the spread.

Validation (finalQuality group run `20261210_131325_finalQuality`, 18 subjects; bch046):

- Painting writes the region image, its LUT, the p-maps and `painted_manifest.json`; repainted on the cluster from this branch. Left-Hippocampus, Midbrain, Pons and Medulla_Oblongata are dropped (the two templates overlap or disagree) and greyed in the panel.
- The per-bit shares the panel computes match the ROI table's `fracExcl_b<k>` exactly; all 163 of bch046's regions match the group table by name.
- The plot's model line refits the table's model: age and sex β equal the table's in every region checked; in the categorical view the level means equal the model's estimates (to 1e-13 in every region and summary).
- Fixed while testing: t-maps drawn over the whole field of view (NaN p-values pass FSLeyes' clipping; the loader sets them to 1 in memory); the regions LUT not downloaded with `--download`; "Error initialising display" when a preset was loaded into open views (overlays are reordered in the display order now).
- Rendering checked by reading pixels of FSLeyes' offscreen canvas (window screenshots are black under the test harness on macOS); the user checked the group view and Fit review by eye.

