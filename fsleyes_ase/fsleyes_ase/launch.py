"""fsleyes-ase: open FSLeyes on an ASE session with a load preset and the plugin's panels.

  fsleyes-ase <session | subject folder | file> [--preset "Fit review"] [--download] [--fsleyes PATH]
  fsleyes-ase --list-presets

A file opens with the preset of its session, and is added if the preset does not include it. A fit run
folder, or a file in one, makes the preset use that run in place of the newest.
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

DEFAULT_PRESET = "Fit review"

RUNSCRIPT = """\
import json
from fsleyes_ase import loader
_a = json.loads({args!r})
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


def build_command(target, preset=DEFAULT_PRESET, download=False, fsleyes=None, extra_args=()):
    """(argv, runscript path) for FSLeyes on target. Raises ValueError for a target with no session."""
    target = os.path.abspath(os.path.expanduser(target))
    s = session.find_session(target)
    if not s:
        raise ValueError("no ASE session (ase_hdr.json) found at or around %s" % target)
    presets.get(preset)                                   # KeyError for an unknown preset
    extra = [target] if os.path.isfile(target) else []
    run = session.fit_run_of(target) if os.path.isfile(target) else (
        target if session.fit_manifest(target) and os.path.basename(os.path.dirname(target)) == "fits" else None)
    exe = find_fsleyes(fsleyes)
    if not exe:
        raise ValueError("fsleyes not found (use --fsleyes, or source FSL's setup)")
    fd, script = tempfile.mkstemp(prefix="fsleyes_ase_", suffix=".py")
    a = json.dumps({"session": s, "preset": preset, "download": bool(download), "extra": extra, "run": run})
    with os.fdopen(fd, "w") as fh:
        fh.write(RUNSCRIPT.format(args=a))
    return [exe, "--showAllPlugins"] + list(extra_args) + ["-r", script], script


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fsleyes-ase", description=__doc__.split("\n\n")[0])
    ap.add_argument("target", nargs="?", help="session folder (session_ase), subject folder, or a file in one")
    ap.add_argument("--preset", default=DEFAULT_PRESET, help='load preset (default "%(default)s")')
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
