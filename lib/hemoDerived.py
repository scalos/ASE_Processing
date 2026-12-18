#!/usr/bin/env python3
"""hemoDerived.py: derived measures for group statistics, made per subject and region from other measures
(hemoGroupStats.sh runs it; docs/derived-measures.md).

  hemoDerived.py list [config options]
      Every name an expression can use: the fit's ROI-table columns (fit.<column>), each regional source's
      measures (<source>.<measure>, <source>.<measure>_med), and the derived measures defined.
  hemoDerived.py resolve --stats a,b --out <file> [config options]
      Check group.derived, and write the definitions of the derived measures among --stats to <file>
      (JSON, for hemoGroupROIStats: each with its expression in postfix order and what each input means).

A derived measure is defined in the study file under group.derived:
  {"OMI_pcasl": {"expr": "fit.OEF * asl.CBF_pcasl_med", "doc": "oxygen metabolism index, pCASL"}}
An expression uses numbers, + - * / ^, parentheses and names, each with its origin:
  fit.<column>        a column of the fit run's ROI table (fit.OEF: ROI fit; fit.OEF_med: voxel median)
  <source>.<column>   a regional source's table column: <measure> (regional mean) or <measure>_med (median)
  cov.<column>        a numeric covariate-table column: one value per subject (e.g. cov.Hb)
Config options: --config <study file>, --set key=value (repeatable), as lib/hemoConfig.py.
Python 3.6 or later, standard library only.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hemoConfig   # noqa: E402
import hemoSources  # noqa: E402

DERIVED_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

# The fit's ROI-table columns an expression may use (docs/outputs.md, ROI table): the fit writes them,
# this list says what they are. Keep it in step with fitASE's ROI table.
_MAPS = {"OEF": "oxygen extraction fraction", "R2P": "R2' (reversible relaxation rate, 1/s)",
         "vCBV": "venous cerebral blood volume fraction", "R2": "R2 (1/s)"}
FIT_COLUMNS = {}
for _m, _what in _MAPS.items():
    FIT_COLUMNS[_m] = "%s from fitting the region's averaged signal (ROI fit), clipped to physBd" % _what
    FIT_COLUMNS[_m + "_med"] = "%s, median of the voxel map over the region's voxels (kept voxels with quality)" % _what
    FIT_COLUMNS[_m + "_raw"] = "%s from the ROI fit, unclipped (runs with the raw output group)" % _what
FIT_COLUMNS["nVox"] = "effective voxel count of the region in the fit (occupancy-weighted)"
FIT_COLUMNS["nVox_kept"] = "voxels kept by the quality criteria"
FIT_COLUMNS["fracExcluded"] = "fraction of the region's voxels the quality criteria excluded"

OPS = {"+": (1, "L"), "-": (1, "L"), "*": (2, "L"), "/": (2, "L"), "^": (4, "R"), "neg": (3, "R")}
TOKEN = re.compile(r"\s*(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z][A-Za-z0-9]*\.[A-Za-z][A-Za-z0-9_]*)"
                   r"|(?P<op>[-+*/^()]))")


class DerivedError(Exception):
    pass


def tokens(expr):
    out, pos = [], 0
    expr = expr.rstrip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            bad = expr[pos:].lstrip()
            hint = " (names need their origin: fit.OEF, asl.CBF_pcasl_med, cov.Hb)" if re.match(r"[A-Za-z]", bad) else ""
            raise DerivedError("cannot read %r at %r%s" % (expr, bad[:20], hint))
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        pos = m.end()
    return out


def postfix(expr):
    """Shunting-yard: the expression's tokens in postfix order (numbers, names, + - * / ^, neg)."""
    out, stack, prev = [], [], None          # prev: kind of the previous token, for unary minus
    for kind, tok in tokens(expr):
        if kind in ("num", "name"):
            if prev in ("num", "name", ")"):
                raise DerivedError("%r: an operator is missing before %r" % (expr, tok))
            out.append((kind, tok))
            prev = kind
        elif tok == "(":
            if prev in ("num", "name", ")"):
                raise DerivedError("%r: an operator is missing before (" % expr)
            stack.append(tok)
            prev = "("
        elif tok == ")":
            while stack and stack[-1] != "(":
                out.append(("op", stack.pop()))
            if not stack:
                raise DerivedError("%r: unbalanced )" % expr)
            stack.pop()
            if prev in (None, "(", "op"):
                raise DerivedError("%r: empty or incomplete parentheses" % expr)
            prev = ")"
        else:
            op = tok
            if prev in (None, "(", "op"):
                if tok == "-":
                    op = "neg"
                elif tok == "+":
                    continue                          # unary plus: nothing to do
                else:
                    raise DerivedError("%r: %s has nothing on its left" % (expr, tok))
            p, assoc = OPS[op]
            while stack and stack[-1] != "(":
                q, _ = OPS[stack[-1]]
                if q > p or (q == p and assoc == "L"):
                    out.append(("op", stack.pop()))
                else:
                    break
            stack.append(op)
            prev = "op"
    if prev in (None, "(", "op"):
        raise DerivedError("%r: ends with an operator or is empty" % expr)
    while stack:
        if stack[-1] == "(":
            raise DerivedError("%r: unbalanced (" % expr)
        out.append(("op", stack.pop()))
    return out


def source_columns(cfg):
    """{source: {column: meaning}}: each source's measures and normalized measures, mean and median."""
    out = {}
    for name in hemoSources.sources(cfg):
        d = hemoSources.source_def(cfg, name)
        doc = d["doc"].strip()
        cols = {}
        for m in list(d["measures"]) + list(d["normalized"]):
            if m in d["normalized"]:
                r = d["normalized"][m]
                what = "%s (%s %s by its %s over reference %s)" % (m, r["measure"], {"divide": "divided", "subtract": "minus",
                                                                    "zscore": "z-scored"}[r["op"]], r["stat"], r["by"])
            else:
                what = m
            cols[m] = "regional mean of %s (source %s)" % (what, name)
            cols[m + "_med"] = "regional median of %s (source %s)" % (what, name)
        out[name] = {"doc": doc, "columns": cols}
    return out


def input_meaning(name, srcs):
    """(kind, source, column, meaning) of an expression name, or DerivedError."""
    origin, col = name.split(".", 1)
    if origin == "fit":
        if col not in FIT_COLUMNS:
            raise DerivedError("%s: not a fit ROI-table column (%s)" % (name, ", ".join(FIT_COLUMNS)))
        return "fit", "", col, FIT_COLUMNS[col]
    if origin == "cov":
        return "cov", "", col, "covariate-table column %s (one value per subject)" % col
    if origin not in srcs:
        raise DerivedError("%s: %s is not fit, cov or a regional source (%s)"
                           % (name, origin, ", ".join(srcs) or "none defined"))
    cols = srcs[origin]["columns"]
    if col not in cols:
        raise DerivedError("%s: not a column of source %s (%s)" % (name, origin, ", ".join(cols)))
    return "source", origin, col, cols[col]


def definitions(cfg):
    """group.derived, checked: {name: {"expr", "doc", "postfix", "inputs"}}."""
    raw = hemoConfig.lookup(cfg, "group.derived") or {}
    if not isinstance(raw, dict):
        raise DerivedError("group.derived: an object {name: {expr, doc}}")
    srcs = source_columns(cfg)
    out = {}
    for name, d in raw.items():
        where = "group.derived.%s" % name
        if not DERIVED_NAME.match(name):
            raise DerivedError("%s: name: letters, digits and _, starting with a letter" % where)
        if name in FIT_COLUMNS or name in srcs or name in ("fit", "cov"):
            raise DerivedError("%s: the name of a fit column or an origin; choose another" % where)
        if any(name == "%s_%s" % (s, c) for s in srcs for c in srcs[s]["columns"]):
            raise DerivedError("%s: the results name of a source measure; choose another" % where)
        if isinstance(d, str):
            d = {"expr": d}
        if not isinstance(d, dict) or not isinstance(d.get("expr"), str):
            raise DerivedError("%s: an object {\"expr\": text, \"doc\": text}" % where)
        unknown = set(d) - {"expr", "doc"}
        if unknown:
            raise DerivedError("%s: unknown key(s) %s (expr, doc)" % (where, ", ".join(sorted(unknown))))
        try:
            pf = postfix(d["expr"])
        except DerivedError as e:
            raise DerivedError("%s.expr: %s" % (where, e))
        inputs, seen = [], {}
        for kind, tok in pf:
            if kind == "name" and tok not in seen:
                try:
                    k, s, c, meaning = input_meaning(tok, srcs)
                except DerivedError as e:
                    raise DerivedError("%s.expr: %s" % (where, e))
                seen[tok] = len(inputs)
                inputs.append({"name": tok, "kind": k, "source": s, "column": c, "meaning": meaning,
                               "sourceDoc": srcs[s]["doc"] if s else ""})
        if not any(i["kind"] != "cov" for i in inputs):
            raise DerivedError("%s.expr: uses no regional measure (fit.<column> or <source>.<column>)" % where)
        # postfix for MATLAB: numbers as text, inputs as $<index> (1-based), operators as themselves
        code = [tok if kind != "name" else "$%d" % (seen[tok] + 1) for kind, tok in pf]
        out[name] = {"expr": d["expr"], "doc": d.get("doc", ""), "postfix": code, "inputs": inputs}
    return out


def list_(cfg):
    print("Fit ROI-table columns (fit.<column>):")
    for c, m in FIT_COLUMNS.items():
        print("  fit.%-18s %s" % (c, m))
    srcs = source_columns(cfg)
    for s, d in srcs.items():
        print("\nSource %s (%s.<column>)%s" % (s, s, (": " + d["doc"]) if d["doc"] else ""))
        for c, m in d["columns"].items():
            print("  %s.%-*s %s" % (s, max(18 - len(s), 1), c, m))
    print("\nCovariate-table columns: cov.<column> (one value per subject)")
    defs = definitions(cfg)
    print("\nDerived measures (group.derived; --stats <name>):")
    if not defs:
        print("  (none)")
    for n, d in defs.items():
        print("  %s = %s%s" % (n, d["expr"], ("  # " + d["doc"]) if d["doc"] else ""))
    return 0


def resolve(cfg, stats, out):
    defs = definitions(cfg)
    want = [s for s in stats if s in defs]
    with open(out, "w") as f:
        json.dump({n: defs[n] for n in want}, f, indent=2)
        f.write("\n")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="hemoDerived.py", description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["list", "resolve"])
    ap.add_argument("--stats", default="")
    ap.add_argument("--out")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = hemoConfig.load(a.config, a.sets)
        if a.command == "resolve":
            if not a.out:
                ap.error("resolve needs --out")
            return resolve(cfg, [s.strip() for s in a.stats.split(",") if s.strip()], a.out)
        return list_(cfg)
    except (DerivedError, hemoSources.SourceError, hemoConfig.ConfigError, OSError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
