#!/usr/bin/env python3
"""hemoSessions.py: the sessions of the BIDS dataset, as the pipeline sees them (docs/sessions.md).

A session's ID is sub-<subject>_ses-<session> (sub-bch046_ses-250816). Its working folder for a modality is
<allSubjDir>/sub-<subject>/ses-<session>/<folder> (ASE: ase.files.aseSubjDir), allSubjDir being the pipeline's
BIDS derivatives dataset.

  hemoSessions.py ids [--subset FILE]         the session IDs, one per line (FILE: first column, '#' skipped)
  hemoSessions.py dir ID                      the session's ASE folder
  hemoSessions.py ase-run ID                  the session's ASE run: its label, then one echo-1..nEchos
                                              magnitude file per line (exit 1 with the reason if none)
  hemoSessions.py ase-runs                    every session's choice or problem (a table)
  hemoSessions.py covtable OUT                participants.tsv + sessions.tsv as a covariate table
                                              (whitespace-separated, excluded subjects as '#' rows)
Common options: --config FILE, --set K=V.

The ASE run of a session is the ase_run column of sub-<s>_sessions.tsv (e.g. run-2): the entities of its files
apart from echo and part, run-1 for a session's only run (whose files carry no run entity). It is written by
hemoConvert.py tables (seeded from convert.seedList) and can be edited by hand. Empty (n/a): the session's only
ASE run is used; with several, the session stops until one is chosen. Never guessed.
"""
import argparse
import collections
import glob
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hemoConfig  # noqa: E402

ID_RE = re.compile(r"^sub-([A-Za-z0-9]+)_ses-([A-Za-z0-9]+)$")
RUN_COLUMN = "ase_run"
NA = ("", "n/a", "NA")
ENTITY_ORDER = ("task", "acq", "ce", "rec", "dir", "run", "mod", "echo", "flip", "inv", "mt", "part", "chunk")
RUN_DOC = ("The ASE run this session's ASE processing uses: the entities of its files without echo and part "
           "(e.g. run-2; run-1 for a session's only run, whose files have no run entity). The runs' parameters are "
           "listed in the session's scans.tsv. Seeded from convert.seedList by hemoConvert.py tables, editable here: "
           "the converter keeps a value and reports a disagreement with the seed list as a conflict. n/a: the "
           "session's only ASE run; with several runs and n/a the session stops until one is chosen.")


class SessionError(Exception):
    pass


def session_id(sub, ses):
    return "sub-%s_ses-%s" % (sub, ses)


def split_id(sid):
    m = ID_RE.match(sid or "")
    if not m:
        raise SessionError("%s is not a session ID (sub-<subject>_ses-<session>)" % sid)
    return m.group(1), m.group(2)


def bids_root(cfg):
    r = cfg["paths"]["bidsRoot"]
    if not r:
        raise SessionError("paths.bidsRoot is not set")
    return os.path.normpath(r)


def bids_sessions(root):
    """[(subject, session)] of the dataset, sorted."""
    out = []
    for d in sorted(glob.glob(os.path.join(root, "sub-*", "ses-*"))):
        if os.path.isdir(d):
            out.append((os.path.basename(os.path.dirname(d))[4:], os.path.basename(d)[4:]))
    return out


def session_dir(cfg, sid, folder=None):
    sub, ses = split_id(sid)
    if folder is None:
        folder = cfg["ase"]["files"]["aseSubjDir"]
    return os.path.join(cfg["paths"]["allSubjDir"], "sub-" + sub, "ses-" + ses, folder)


def read_tsv(path):
    """(columns, [OrderedDict]) of a BIDS .tsv; ([], []) if missing."""
    if not os.path.isfile(path):
        return [], []
    with open(path) as f:
        lines = [l.rstrip("\r\n") for l in f if l.strip()]
    if not lines:
        return [], []
    cols = lines[0].split("\t")
    rows = [collections.OrderedDict(zip(cols, l.split("\t") + [""] * (len(cols) - len(l.split("\t")))))
            for l in lines[1:]]
    return cols, rows


def write_tsv(path, cols, rows):
    with open(path + ".tmp", "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "n/a")) for c in cols) + "\n")
    os.replace(path + ".tmp", path)


def sessions_tsv(root, sub):
    return os.path.join(root, "sub-" + sub, "sub-%s_sessions.tsv" % sub)


def parse_entities(name):
    """OrderedDict of the entities of a BIDS file name (without sub and ses), and its suffix."""
    stem = os.path.basename(name).split(".")[0]
    parts = stem.split("_")
    ents = collections.OrderedDict()
    for p in parts[:-1]:
        k, _, v = p.partition("-")
        if k not in ("sub", "ses"):
            ents[k] = v
    return ents, parts[-1]


def run_label(ents):
    """The run's label: its entities apart from echo and part; run-1 when none is left (a session's only run)."""
    keys = [k for k in ENTITY_ORDER if k in ents and k not in ("echo", "part")]
    keys += [k for k in ents if k not in ENTITY_ORDER and k not in ("echo", "part")]
    return "_".join("%s-%s" % (k, ents[k]) for k in keys) or "run-1"


def ase_runs(root, sub, ses):
    """{label: {echo number: magnitude file}} of the session's ASE files."""
    runs = collections.OrderedDict()
    for f in sorted(glob.glob(os.path.join(root, "sub-" + sub, "ses-" + ses, "ase", "*_ase.nii*"))):
        ents, suffix = parse_entities(f)
        if suffix != "ase" or ents.get("part", "mag") != "mag" or "echo" not in ents:
            continue
        runs.setdefault(run_label(ents), {})[int(ents["echo"])] = f
    return runs


def chosen_run(root, sub, ses):
    """The ase_run value of the session in sessions.tsv, or "" (n/a, no column, no row)."""
    _, rows = read_tsv(sessions_tsv(root, sub))
    for r in rows:
        if r.get("session_id") == "ses-" + ses:
            v = r.get(RUN_COLUMN, "")
            return "" if v in NA else v
    return ""


def ase_run(cfg, sid):
    """(label, [echo-1..nEchos magnitude files], how) or SessionError with what to do."""
    root = bids_root(cfg)
    sub, ses = split_id(sid)
    runs = ase_runs(root, sub, ses)
    tsv = os.path.relpath(sessions_tsv(root, sub), root)
    if not runs:
        raise SessionError("no ASE run in %s" % os.path.join("sub-" + sub, "ses-" + ses, "ase"))
    want = chosen_run(root, sub, ses)
    if want:
        if want not in runs:
            raise SessionError("%s: %s is %s, which is not one of the session's ASE runs (%s)"
                               % (tsv, RUN_COLUMN, want, ", ".join(runs)))
        label, how = want, "%s in %s" % (RUN_COLUMN, tsv)
    elif len(runs) == 1:
        label, how = list(runs)[0], "the session's only ASE run (%s is n/a)" % RUN_COLUMN
    else:
        raise SessionError("%d ASE runs (%s) and no choice: set %s in %s"
                           % (len(runs), ", ".join(runs), RUN_COLUMN, tsv))
    n = int(cfg["ase"]["acquisition"]["nEchos"])
    missing = [e for e in range(1, n + 1) if e not in runs[label]]
    if missing:
        raise SessionError("ASE run %s has no echo %s (nEchos is %d)" % (label, ",".join(map(str, missing)), n))
    return label, [runs[label][e] for e in range(1, n + 1)], how


def session_ids(cfg, subset=None):
    root = bids_root(cfg)
    have = [session_id(s, t) for s, t in bids_sessions(root)]
    if not subset:
        return have
    if not os.path.isfile(subset):
        raise SessionError("session list not found: %s" % subset)
    out = []
    with open(subset) as f:
        for line in f:
            w = line.split()
            if not w or w[0].startswith("#"):
                continue
            split_id(w[0])
            if w[0] not in have:
                raise SessionError("%s (in %s) is not a session of %s" % (w[0], subset, root))
            out.append(w[0])
    return out


# ------------------------------------------------------------------ seeding the run choice
def seed_from_list(cfg, split_source_id, log=print):
    """{(sub, ses): label} from convert.seedList (a datalist: column 1 the source ID, column
    ase.acquisition.echo1Col the echo-1 series as ase_<NNN>), through each session's scans.tsv."""
    path = cfg["convert"]["seedList"]
    if not path:
        return {}
    if not os.path.isfile(path):
        raise SessionError("convert.seedList not found: %s" % path)
    col = int(cfg["ase"]["acquisition"]["echo1Col"])
    root = bids_root(cfg)
    seeds = {}
    with open(path) as f:
        for line in f:
            w = line.split()
            if not w or w[0].startswith("#"):
                continue
            ids = split_source_id(w[0])
            if not ids or len(w) < col:
                continue
            m = re.match(r"^(?:ase_)?([0-9]+)$", w[col - 1])
            if not m:
                continue
            sub, ses = ids
            if not os.path.isdir(os.path.join(root, "sub-" + sub, "ses-" + ses)):
                continue                                   # not converted (yet): nothing to seed
            _, scans = read_tsv(os.path.join(root, "sub-" + sub, "ses-" + ses, "sub-%s_ses-%s_scans.tsv" % (sub, ses)))
            hit = [r["filename"] for r in scans if r.get("filename", "").startswith("ase/")
                   and r.get("source_series", "").lstrip("0") == m.group(1).lstrip("0")]
            if not hit:
                log("seed list: %s echo-1 series %s is not a converted ASE file of sub-%s ses-%s"
                    % (w[0], m.group(1), sub, ses))
                seeds[(sub, ses)] = None
                continue
            ents, _ = parse_entities(hit[0])
            if ents.get("echo") != "1" or ents.get("part", "mag") != "mag":
                log("seed list: %s series %s is %s, not an echo-1 magnitude" % (w[0], m.group(1), hit[0]))
                seeds[(sub, ses)] = None
                continue
            seeds[(sub, ses)] = run_label(ents)
    return seeds


def apply_run_choice(root, sub, ses_rows, seeds, log=print):
    """Fills ase_run in a subject's session rows: a value already there is kept; an empty one takes the
    seed. Returns the conflicts (kept value vs seed)."""
    conflicts = []
    for r in ses_rows:
        ses = r["session_id"][4:]
        have = r.get(RUN_COLUMN, "")
        have = "" if have in NA else have
        seed = seeds.get((sub, ses))
        runs = ase_runs(root, sub, ses)
        if have and runs and have not in runs:
            log("sub-%s ses-%s: %s %s is not one of the session's ASE runs (%s; reconverted?): replaced by %s"
                % (sub, ses, RUN_COLUMN, have, ", ".join(runs), seed or "n/a (the seed list has none)"))
            have = ""
        if have:
            if seed and seed != have:
                conflicts.append("sub-%s ses-%s: %s is %s, the seed list says %s (kept; edit one of them)"
                                 % (sub, ses, RUN_COLUMN, have, seed))
            r[RUN_COLUMN] = have
        else:
            r[RUN_COLUMN] = seed or "n/a"
    return conflicts


# ------------------------------------------------------------------ covariates for group statistics
def covariate_table(cfg, out):
    """Writes participants.tsv + sessions.tsv as a covariate table for hemoGroupROIStats (whitespace-separated,
    first column the session ID, excluded subjects as '#' rows). Returns the source files and their MD5s."""
    root = bids_root(cfg)
    pfile = os.path.join(root, "participants.tsv")
    pcols, prows = read_tsv(pfile)
    if not prows:
        raise SessionError("no participants.tsv in %s (hemoConvert.py tables writes it)" % root)
    pcols = [c for c in pcols if c not in ("participant_id", "exclude")]
    parts = dict((r["participant_id"][4:], r) for r in prows)
    sources = [pfile]
    rows, scols = [], []
    for sub, ses in bids_sessions(root):
        st = sessions_tsv(root, sub)
        cols, srows = read_tsv(st)
        if st not in sources and srows:
            sources.append(st)
        for c in cols:
            if c not in ("session_id", RUN_COLUMN) and c not in scols and c not in pcols:
                scols.append(c)
        srow = next((r for r in srows if r.get("session_id") == "ses-" + ses), {})
        rows.append((sub, ses, srow))
    clean = lambda v: "NA" if v in ("", "n/a") else re.sub(r"\s+", "_", v)   # noqa: E731
    with open(out, "w") as f:
        f.write(" ".join(["#subject"] + pcols + scols) + "\n")
        for sub, ses, srow in rows:
            p = parts.get(sub)
            if p is None:
                continue
            ex = p.get("exclude", "n/a")
            line = " ".join([session_id(sub, ses)] + [clean(p.get(c, "")) for c in pcols] +
                            [clean(srow.get(c, "")) for c in scols])
            f.write(("#" + line if ex not in NA else line) + "\n")
    return [(s, md5(s)) for s in sources]


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("command", choices=["ids", "dir", "ase-run", "ase-runs", "covtable"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--subset", default="")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
        if a.command == "ids":
            for s in session_ids(cfg, a.subset):
                print(s)
        elif a.command == "dir":
            print(session_dir(cfg, a.arg))
        elif a.command == "ase-run":
            label, files, how = ase_run(cfg, a.arg)
            print(label + "\t" + how)
            for f in files:
                print(f)
        elif a.command == "ase-runs":
            bad = 0
            for s in session_ids(cfg):
                try:
                    label, _, how = ase_run(cfg, s)
                    print("%-24s %-14s %s" % (s, label, how))
                except SessionError as e:
                    bad += 1
                    print("%-24s %-14s %s" % (s, "STOP", e))
            return 1 if bad else 0
        elif a.command == "covtable":
            for f, h in covariate_table(cfg, a.arg):
                print("%s\t%s" % (h, f))
        return 0
    except SessionError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    except hemoConfig.ConfigError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
