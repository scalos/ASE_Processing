"""fsleyes-ase: open FSLeyes on an ASE session with a load preset and the plugin's panels.

  fsleyes-ase <session | subject folder | file> [--preset "Layout"] [--download] [--fsleyes PATH]
  fsleyes-ase --list-presets

A file opens with the preset of its session, and is added if the preset does not include it. A fit run
folder, or a file in one, makes the preset use that run in place of the newest. A group statistics run
(the folder with group_ROI_Stats.csv, or a file in it) opens with "Group statistics".
FSLeyes is started with --showAllPlugins and a runscript (-r) that does the loading, so this works
with any FSLeyes >= 1.0 that has fsleyes_ase installed in its Python (pip install -e fsleyes_ase).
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
from fsleyes_ase import loader
_a = json.loads({args!r})
if _a.get("group"):
    loader.open_group(frame, overlayList, displayCtx, _a["group"], _a["preset"], _a["download"], extra=_a["extra"])
else:
    loader.open_session(frame, overlayList, displayCtx, _a["session"], _a["preset"], _a["download"],
                        extra=_a["extra"], run=_a["run"])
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


def build_command(target, preset=None, download=False, fsleyes=None, extra_args=()):
    """(argv, runscript path) for FSLeyes on target. Raises ValueError for a target with no session."""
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
        raise ValueError("no ASE session (ase_hdr.json) or group statistics run (group_ROI_Stats.csv) found at "
                         "or around %s" % target)
    extra = [target] if os.path.isfile(target) else []
    is_run = os.path.isdir(target) and session.fit_manifest(target) and os.path.basename(os.path.dirname(target)) == "fits"
    run = session.fit_run_of(target) if os.path.isfile(target) else (target if is_run else None)
    if not preset:
        preset = RUN_PRESET if is_run else DEFAULT_PRESET
    if presets.get(preset).get("kind") == "group":         # KeyError for an unknown preset
        raise ValueError("preset %s is for group statistics runs, not sessions" % preset)
    a = {"session": s, "group": None, "preset": preset, "download": bool(download), "extra": extra, "run": run}
    return _command(a, fsleyes, extra_args)


def _command(a, fsleyes, extra_args):
    exe = find_fsleyes(fsleyes)
    if not exe:
        raise ValueError("fsleyes not found (use --fsleyes, or source FSL's setup)")
    fd, script = tempfile.mkstemp(prefix="fsleyes_ase_", suffix=".py")
    with os.fdopen(fd, "w") as fh:
        fh.write(RUNSCRIPT.format(args=json.dumps(a)))
    return [exe, "--showAllPlugins"] + list(extra_args) + ["-r", script], script


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fsleyes-ase", description=__doc__.split("\n\n")[0])
    ap.add_argument("target", nargs="?", help="session folder (session_ase), subject folder, group statistics run "
                                               "folder, or a file in one")
    ap.add_argument("--preset", help='load preset (default "%s"; "%s" for a fit run folder)' % (DEFAULT_PRESET, RUN_PRESET))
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
        cmd, script = build_command(a.target, a.preset, a.download, a.fsleyes, rest)
    except (ValueError, KeyError) as e:
        print("fsleyes-ase: %s" % (e.args[0] if e.args else e), file=sys.stderr)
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
