#!/usr/bin/env python3
"""A group run's subjects' regional OEF and NCRC coupling in one long CSV: one row per subject and region.

Columns: SubjectID, region, OEF, bER, HR, deltaO2, deltaCO2.
  Subjects and files come from the group run's group_manifest.json (hemoGroupStats.sh): its subjects, the
  fit run each one used (fitRuns) and its regional-source table (sourceTables), so the values are those
  the group statistics modelled. A fit run or table that is gone is an error: nothing is written.
  OEF       the ROI fit (column OEF of the fit run's tables/ase_fit_results_ROI_Stats.csv): the fit of the
            region-averaged signal.
  bER ...   coupling of resting-state BOLD with each physiological trace: the region mean of the Fisher-z
            map, from the subject's <source>_ROI_Stats.csv (hemoRegionStats.sh). bER is the measure bER_z,
            HR HR_z and so on (RERt, HR, deltaO2, deltaCO2 in tables made before 2026-12-15); see
            docs/regional-sources.md. A group run without tables of the source reads each subject's standard one (<subj>/session_<source>/tables/).
            The table is read as it is now: remade since the group run (hemoRegionStats.sh), it gives the
            new values.
Regions: every region of either table, in the fit table's order; a value a table lacks is left empty, as
is NaN.

  python3 Scripts/ncrcRegionTable.py <group run folder> --out <file.csv> [--source ncrc]

Cluster paths in the manifest are looked up in the mirror when the group run is there (download the
tables first: asepull <path>; placeholders are reported, not read).
"""
import argparse
import csv
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hemoProvenance                                          # noqa: E402

FIT_TABLE = "ase_fit_results_ROI_Stats.csv"
# output column: the source table's column, by name (the first one present)
COUPLING = [("bER", ("bER_z", "RERt")), ("HR", ("HR_z", "HR")), ("deltaO2", ("deltaO2_z", "deltaO2")),
            ("deltaCO2", ("deltaCO2_z", "deltaCO2"))]
COLUMNS = ["SubjectID", "region", "OEF"] + [c for c, _ in COUPLING]


def read_table(path):
    """{region: row}, the region order and the columns of a per-subject ROI table (first column: regions)."""
    with open(path, newline="") as fh:
        rd = csv.reader(fh)
        head = next(rd)
        rows, order = {}, []
        for r in rd:
            if r:
                rows[r[0]] = dict(zip(head[1:], r[1:]))
                order.append(r[0])
    return rows, order, head[1:]


def value(s):
    """A table cell as written out: empty for missing or NaN."""
    try:
        return "" if s is None or math.isnan(float(s)) else s
    except ValueError:
        return ""


def inputs(group, source):
    """[(subject, fit table, coupling table)] from the group run's manifest, paths made local."""
    mf = os.path.join(group, "group_manifest.json")
    if not os.path.isfile(mf):
        raise RuntimeError("no group_manifest.json in %s (a group run of hemoGroupStats.sh?)" % group)
    with open(mf) as fh:
        man = json.load(fh)
    if not man.get("fitRuns"):
        raise RuntimeError("%s lists no fit runs (group runs before 2026-12-14 have no fitRuns)" % mf)
    mirror = hemoProvenance.find_mirror(mf)
    local = mirror.local if mirror else (lambda p: p)
    tables = {t["subject"]: t["table"] for t in man.get("sourceTables") or [] if t.get("source") == source}
    root = man.get("allSubjDir") or ""
    out = []
    for fr in man["fitRuns"]:
        s = fr["subject"]
        ct = tables.get(s) or os.path.join(root, s, "session_" + source, "tables", source + "_ROI_Stats.csv")
        out.append((s, local(os.path.join(fr["run"], "tables", FIT_TABLE)), local(ct)))
    return out, bool(tables)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("group", help="group run folder (group_stats/<run>, with group_manifest.json)")
    ap.add_argument("--out", required=True, help="output CSV")
    ap.add_argument("--source", default="ncrc", help="regional source (regional.sources) [ncrc]")
    a = ap.parse_args(argv)
    subs, listed = inputs(os.path.abspath(a.group), a.source)

    problems = []
    for s, ft, ct in subs:
        for f in (ft, ct):
            if not os.path.isfile(f):
                problems.append("%s: missing %s" % (s, f))
            elif os.path.getsize(f) == 0:
                problems.append("%s: not downloaded (asepull %s)" % (s, f))
    if problems:
        print("Error: the group run's inputs are not all there; nothing written:\n  " + "\n  ".join(problems),
              file=sys.stderr)
        return 1

    out, notes = [], []
    for s, ft, ct in subs:
        fit, order, _ = read_table(ft)
        cpl, corder, ccols = read_table(ct)
        cols = {n: next((w for w in want if w in ccols), None) for n, want in COUPLING}
        lacking = [n for n, c in cols.items() if c is None]
        if lacking:
            notes.append("%s: without %s (not in its %s table)" % (s, ", ".join(lacking), a.source))
        for reg in order + [r for r in corder if r not in fit]:
            row = {"SubjectID": s, "region": reg, "OEF": value(fit.get(reg, {}).get("OEF"))}
            for n, c in cols.items():
                row[n] = value(cpl.get(reg, {}).get(c)) if c else ""
            out.append(row)

    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out)
    print("%s: %d subjects, %d rows, from %s" % (a.out, len(subs), len(out), os.path.basename(os.path.abspath(a.group))))
    if not listed:
        print("  the group run used no %s tables: each subject's standard table was read" % a.source)
    for n in notes:
        print("  " + n)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        print("Error: %s" % e, file=sys.stderr)
        sys.exit(1)
