"""fsleyes-hemo: open FSLeyes on an ASE session with a load preset and the plugin's panels.

  fsleyes-hemo <session | subject folder | fit run | file> [--preset "Layout"] [--run RUN] [--source SOURCE]
              [--download]
  fsleyes-hemo --list-presets

A file opens with the preset of its session, and is added if the preset does not include it. Presets
that load fit files use the fit run the user names: a fit run folder (or a file in one) as the target, or
--run (folder name or tag); without one FSLeyes opens a list of the session's fit runs to choose from
(nothing preselected; cancelling loads no fit files). Presets that show one regional source (Regional
sources) use --source (its name, e.g. ncrc), else ask the same way. A group statistics run
(the folder with group_manifest.json, or a file in it; runs since 2026-12-14) opens with "Group statistics".
FSLeyes is started with --showAllPlugins and a runscript (-r) that does the loading, so this works
with any FSLeyes >= 1.0 that has fsleyes_hemo installed in its Python (pip install -e fsleyes_hemo).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

from . import presets, session

DEFAULT_PRESET = "Layout"                 # no volumes; the session-files panel lists them
RUN_PRESET = "Fit review"                 # the default for a fit run folder
GROUP_PRESET = "Group statistics"         # the default for a group statistics run

RUNSCRIPT = """\
import json
from fsleyes_hemo import loader
_a = json.loads({args!r})
if _a.get("group"):
    loader.open_group(frame, overlayList, displayCtx, _a["group"], _a["preset"], _a["download"], extra=_a["extra"])
else:
    loader.open_session(frame, overlayList, displayCtx, _a["session"], _a["preset"], _a["download"],
                        extra=_a["extra"], run=_a["run"], source=_a.get("source"))
"""


def find_fsleyes(explicit=None):
    if explicit:
        return explicit
    for c in (shutil.which("fsleyes"),
              os.path.join(os.environ.get("FSLDIR", ""), "bin", "fsleyes") if os.environ.get("FSLDIR") else None,
              os.path.join(os.path.dirname(sys.executable), "fsleyes")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def build_command(target, preset=None, download=False, fsleyes=None, extra_args=(), run=None, source=None):
    """(argv, runscript path) for FSLeyes on target; run names a fit run (folder, name or tag), source a
    regional source of the subject. Raises ValueError for a target with no session, or a run or source it
    does not have."""
    from . import regions
    target = os.path.abspath(os.path.expanduser(target))
    extra = [target] if os.path.isfile(target) and target.endswith((".nii", ".nii.gz")) else []
    g = regions.find_group_dir(target)
    if g:
        preset = preset or GROUP_PRESET
        if presets.get(preset).get("kind") != "group":
            raise ValueError("%s is a group statistics run: use a group preset (e.g. %s)" % (g, GROUP_PRESET))
        a = {"session": None, "group": g, "preset": preset, "download": bool(download), "extra": extra,
             "run": None}
        return _command(a, fsleyes, extra_args)
    s = session.find_session(target)
    if not s:
        raise ValueError("no ASE session (ase_hdr.json) or group statistics run (group_manifest.json; runs since 2026-12-14) found at "
                         "or around %s" % target)
    extra = [target] if os.path.isfile(target) else []
    is_run = session.is_fit_run(target)
    run_of_target = session.fit_run_of(target) if os.path.isfile(target) else (target if is_run else None)
    if run:
        run = session.find_run(s, run)
        if run_of_target and os.path.abspath(run_of_target) != run:
            raise ValueError("--run %s is not the fit run of %s (%s)" % (os.path.basename(run), target,
                                                                        os.path.basename(run_of_target)))
    else:
        run = run_of_target
    if not preset:
        preset = RUN_PRESET if is_run else DEFAULT_PRESET
    if presets.get(preset).get("kind") == "group":         # KeyError for an unknown preset
        raise ValueError("preset %s is for group statistics runs, not sessions" % preset)
    if source:
        from . import records
        have = sorted(records.source_records(s))
        if source not in have:
            raise ValueError("--source %s: %s has %s" % (source, session.subject_of(s),
                                                         "sources " + ", ".join(have) if have else "no regional sources"))
    a = {"session": s, "group": None, "preset": preset, "download": bool(download), "extra": extra, "run": run,
         "source": source}
    return _command(a, fsleyes, extra_args)


def _command(a, fsleyes, extra_args):
    exe = find_fsleyes(fsleyes)
    if not exe:
        raise ValueError("fsleyes not found (use --fsleyes, or source FSL's setup)")
    fd, script = tempfile.mkstemp(prefix="fsleyes_hemo_", suffix=".py")
    with os.fdopen(fd, "w") as fh:
        fh.write(RUNSCRIPT.format(args=json.dumps(a)))
    return [exe, "--showAllPlugins"] + list(extra_args) + ["-r", script], script


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fsleyes-hemo", description=__doc__.split("\n\n")[0])
    ap.add_argument("target", nargs="?", help="session folder (session_ase), subject folder, group statistics run "
                                               "folder, or a file in one")
    ap.add_argument("--preset", help='load preset (default "%s"; "%s" for a fit run folder)' % (DEFAULT_PRESET, RUN_PRESET))
    ap.add_argument("--run", help="fit run for presets that load fit files: its folder name or tag (e.g. "
                                   "finalQuality); default: ask in FSLeyes, unless the target is a fit run")
    ap.add_argument("--source", help="regional source for presets that show one (Regional sources): its name "
                                      "(e.g. ncrc); default: ask in FSLeyes")
    ap.add_argument("--download", action="store_true",
                    help="download files the preset needs that are placeholders (asepull) instead of leaving "
                         "them out")
    ap.add_argument("--fsleyes", help="FSLeyes executable (default: fsleyes on PATH, $FSLDIR/bin/fsleyes)")
    ap.add_argument("--list-presets", action="store_true", help="list the presets and exit")
    ap.add_argument("--print", dest="dry", action="store_true", help="print the FSLeyes command and exit")
    a, rest = ap.parse_known_args(argv)
    if a.list_presets:
        for n, p in presets.list_presets().items():
            print("%-22s %s" % (n, p.get("description", "")))
        return 0
    if not a.target:
        ap.print_usage(sys.stderr)
        return 2
    try:
        cmd, script = build_command(a.target, a.preset, a.download, a.fsleyes, rest, run=a.run, source=a.source)
    except (ValueError, KeyError) as e:
        print("fsleyes-hemo: %s" % (e.args[0] if e.args else e), file=sys.stderr)
        return 1
    if a.dry:
        print(" ".join(cmd))
        print(open(script).read())
        os.unlink(script)
        return 0
    try:
        return subprocess.call(cmd)
    except KeyboardInterrupt:
        return 130
    finally:
        try:
            os.unlink(script)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
