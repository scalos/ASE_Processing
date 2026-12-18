"""fsleyes_hemo: FSLeyes plugin for ASE sessions (docs/fsleyes.md).

Modules without wx (tested in fsleyes_hemo/tests): sidecar, placeholders, session, fitrun, plotdata,
plotting, presets. FSLeyes glue: view (the 1D plot), panels (file info, manifests, session files),
tools (load / save preset), launch (the fsleyes-hemo command).

The viewer only reads what the pipeline wrote: per-file sidecars (<dir>/provenance/<name>.json), directory
manifests and the fit run's files. It recomputes nothing.
"""

__version__ = "0.1.0"
