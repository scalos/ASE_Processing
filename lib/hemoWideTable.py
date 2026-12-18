#!/usr/bin/env python3
"""hemoWideTable.py: the extra columns of group_ROI_wide.csv (settings group.wideTable), checked and resolved for
hemoGroupROIStats.m. Python 3.6+, standard library only.

  hemoWideTable.py resolve --out <file> [config options]    write the resolved JSON (region lists read from files)
  hemoWideTable.py show [config options]                    print it

group.wideTable = {
  "columns":     {"<name>": "<column>", ...}     a fit ROI-table column (nVox_kept) or a regional source's table
                                                 column as <source>.<column> (ncrc.nVox, ncrc.bER_z_nFinite)
  "regionFlags": {"<name>": [region patterns] or "<file>", ...}     1 for regions matching a pattern (* and ?), else 0;
                                                                    a file: one region per line as <code> <name>
                                                                    (# comments), each checked against the LUT(s)
                                                                    of paths.segLUTs; absolute or from the study
                                                                    file's folder; patterns only in a list
  "labelCode":   "<name>"                        a column with each region's label code, from the LUT(s) of
                                                 paths.segLUTs (the fit's), right after the region column
  "dropRegions": [region patterns] or "<file>"   rows of these regions left out of the wide table (a file as in
                                                 regionFlags)
A list of region patterns may also hold codes (16 or "16"): the LUT's name for each.
  "recode":      {"<covariate column>": {"<value>": "<label>", ...}}  e.g. {"sex": {"1": "M", "2": "F"}}; the wide
                                                                    table only (models keep the table's coding)
  "rename":      {"<column>": "<new name>", ...}                    e.g. {"roi": "region"}; applied last, so the
                                                                    other keys use the usual names
}
The extra columns go at the end of the table: columns, then region flags, in the order given.
Resolved JSON: {"columns": [{"name", "source", "column"}] (source "" = the fit), "regionFlags": [{"name", "patterns", "file"}],
                "recode": [{"column", "pairs": [{"from", "to"}]}], "rename": [{"from", "to"}],
                "labelCode": [] or [{"name", "luts", "regions", "codes"}], "dropRegions": {"patterns", "file"}}
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hemoConfig  # noqa: E402

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
KEYS = ("columns", "regionFlags", "recode", "rename", "labelCode", "dropRegions", "order")
SOURCE_COL = re.compile(r"^(?:([A-Za-z0-9]+)\.)?([A-Za-z0-9_]+)$")


class WideTableError(Exception):
    pass


def read_region_file(path):
    """[(code, name, line number)]: one region per line as <code> <name> (whitespace between), # comments."""
    out = []
    with open(path) as f:
        for i, line in enumerate(f, 1):
            parts = line.split("#", 1)[0].split()
            if not parts:
                continue
            if len(parts) != 2 or not re.match(r"^-?\d+$", parts[0]):
                raise WideTableError("%s, line %d: give <code> <name> (e.g. 174 Pons), not %r"
                                     % (path, i, line.split("#", 1)[0].strip()))
            out.append((int(parts[0]), parts[1], i))
    return out


def read_lut(path):
    """(code, name) pairs of a LUT: code and name per line, whitespace or comma between; lines whose first field
    is not an integer (a header, comments) are skipped, as are FreeSurfer-style color columns after the name."""
    out = []
    with open(path) as f:
        for line in f:
            parts = re.split(r"[\s,]+", line.strip())
            if len(parts) >= 2 and re.match(r"^-?\d+$", parts[0]):
                out.append((int(parts[0]), parts[1]))
    return out


def lut_codes(luts):
    """{region name: code} over the LUT files, in order; a name given two different codes is an error."""
    codes = {}
    for path in luts:
        if not os.path.isfile(path):
            raise WideTableError("group.wideTable: LUT not found: %s" % path)
        for code, name in read_lut(path):
            if name in codes and codes[name] != code:
                raise WideTableError("group.wideTable: region %s has codes %d and %d in the LUTs (%s)"
                                     % (name, codes[name], code, ", ".join(luts)))
            codes.setdefault(name, code)
    return codes


def region_list(v, baseDir, where, codes):
    """Region patterns from a list (codes in it, 174 or "174", become the LUT's names for them), or names from a file (absolute or from baseDir) whose every <code> <name>
    must be in the LUTs as given; codes: a function returning {name: code} of the LUTs. (patterns, file or "")."""
    src = ""
    if isinstance(v, str):
        src = v if os.path.isabs(v) else os.path.normpath(os.path.join(baseDir, v))
        if not os.path.isfile(src):
            raise WideTableError("group.wideTable.%s: region list not found: %s" % (where, src))
        rows = read_region_file(src)
        lut = codes()
        bad = []
        for code, name, i in rows:
            if name not in lut:
                bad.append("line %d: %s is not in the LUT" % (i, name))
            elif lut[name] != code:
                bad.append("line %d: %s is %d in the LUT, not %d" % (i, name, lut[name], code))
        if bad:
            raise WideTableError("group.wideTable.%s: %s does not match the LUT:\n  %s" % (where, src, "\n  ".join(bad)))
        pats = [name for _, name, _ in rows]
    elif isinstance(v, list) and all((isinstance(p, str) and p) or (isinstance(p, int) and not isinstance(p, bool))
                                     for p in v):
        pats = []
        for p in v:                                # a code (174 or "174"): the LUT's name(s) for it
            if isinstance(p, int) or re.match(r"^-?\d+$", p):
                names = [n for n, c in codes().items() if c == int(p)]
                if not names:
                    raise WideTableError("group.wideTable.%s: no region has code %s in the LUT" % (where, p))
                pats += names
            else:
                pats.append(p)
    else:
        raise WideTableError("group.wideTable.%s: a list of region patterns and codes, or a file path" % where)
    if not pats:
        raise WideTableError("group.wideTable.%s: no regions listed%s" % (where, " in " + src if src else ""))
    return pats, src


def resolve(spec, baseDir, luts=()):
    """spec: group.wideTable; baseDir: the folder relative region-list files are read from (the study file's);
    luts: the fit's LUT files (paths.segLUTs), for labelCode."""
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        raise WideTableError("group.wideTable must be an object")
    bad = [k for k in spec if k not in KEYS]
    if bad:
        raise WideTableError("group.wideTable: unknown keys %s (known: %s)" % (bad, ", ".join(KEYS)))
    luts = [p for p in luts if p]
    lutCache = {}

    def codes():                                   # the LUTs' {name: code}, read once, when first needed
        if "c" not in lutCache:
            if not luts:
                raise WideTableError("group.wideTable: a region list or labelCode needs the LUT, and paths.segLUTs is empty")
            lutCache["c"] = lut_codes(luts)
        return lutCache["c"]

    out = {"columns": [], "regionFlags": [], "recode": [], "rename": [], "labelCode": [],
           "dropRegions": {"patterns": [], "file": ""}, "order": []}
    names = set()

    def new_name(n, where):
        if not isinstance(n, str) or not NAME.match(n):
            raise WideTableError("group.wideTable.%s: column name %r: letters, digits and _, starting with a letter"
                                 % (where, n))
        if n.lower() in names:
            raise WideTableError("group.wideTable: column %s named twice" % n)
        names.add(n.lower())

    fc = spec.get("columns") or {}
    if not isinstance(fc, dict):
        raise WideTableError("group.wideTable.columns must be an object {name: column}")
    for n, col in fc.items():
        new_name(n, "columns")
        m = SOURCE_COL.match(col) if isinstance(col, str) else None
        if not m:
            raise WideTableError("group.wideTable.columns.%s: give a fit ROI-table column (nVox_kept) or "
                                 "<source>.<column> (ncrc.nVox)" % n)
        out["columns"].append({"name": n, "source": m.group(1) or "", "column": m.group(2)})

    rf = spec.get("regionFlags") or {}
    if not isinstance(rf, dict):
        raise WideTableError("group.wideTable.regionFlags must be an object {name: [patterns] or file}")
    for n, v in rf.items():
        new_name(n, "regionFlags")
        pats, src = region_list(v, baseDir, "regionFlags." + n, codes)
        out["regionFlags"].append({"name": n, "patterns": pats, "file": src})

    lc = spec.get("labelCode") or ""
    if lc:
        if not isinstance(lc, str):
            raise WideTableError("group.wideTable.labelCode: the column's name (e.g. \"code\")")
        new_name(lc, "labelCode")
        c = codes()
        out["labelCode"].append({"name": lc, "luts": list(luts), "regions": list(c), "codes": list(c.values())})

    dr = spec.get("dropRegions")
    if dr:
        pats, src = region_list(dr, baseDir, "dropRegions", codes)
        out["dropRegions"] = {"patterns": pats, "file": src}

    rc = spec.get("recode") or {}
    if not isinstance(rc, dict):
        raise WideTableError("group.wideTable.recode must be an object {column: {value: label}}")
    for col, m in rc.items():
        if not isinstance(m, dict) or not m:
            raise WideTableError("group.wideTable.recode.%s: give {value: label, ...}" % col)
        out["recode"].append({"column": col, "pairs": [{"from": str(k), "to": str(x)} for k, x in m.items()]})

    rn = spec.get("rename") or {}
    if not isinstance(rn, dict):
        raise WideTableError("group.wideTable.rename must be an object {column: new name}")
    targets = set()
    for old, new in rn.items():
        if not isinstance(new, str) or not NAME.match(new):
            raise WideTableError("group.wideTable.rename.%s: new name %r: letters, digits and _, starting with a "
                                 "letter" % (old, new))
        if new.lower() in targets:
            raise WideTableError("group.wideTable.rename: %s given twice as a new name" % new)
        targets.add(new.lower())
        out["rename"].append({"from": old, "to": new})

    od = spec.get("order") or []
    if not isinstance(od, list) or not all(isinstance(x, str) for x in od):
        raise WideTableError("group.wideTable.order: a list of column names, with \"*\" for every column not named")
    seen = set()
    for x in od:
        if x != "*" and not NAME.match(x):
            raise WideTableError("group.wideTable.order: %r is not a column name (or \"*\")" % x)
        if x.lower() in seen:
            raise WideTableError("group.wideTable.order: %s given twice" % x)
        seen.add(x.lower())
    out["order"] = list(od)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["resolve", "show"])
    ap.add_argument("--out", default="")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
        luts = [p.strip() for p in (cfg["paths"].get("segLUTs") or "").split(",") if p.strip()]
        r = resolve(cfg["group"].get("wideTable"), os.path.dirname(os.path.abspath(cfg["_resolved"]["study"])), luts)
    except (WideTableError, hemoConfig.ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    text = json.dumps(r, indent=2) + "\n"
    if a.command == "show" or not a.out:
        sys.stdout.write(text)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
