#!/usr/bin/env python3
"""hemoColumns.py: the column dictionaries of a group run's tables, one JSON file beside each CSV
(tables/group_ROI_wide.json, ..._long.json, ..._Stats.json, group_subjects.json), as BIDS describes a .tsv's
columns: per column a Description, and where known Units, Levels and Origin (where the values came from).
Python 3.6+, standard library only.

    hemoColumns.py describe --run <group run folder> [--config <study.json>] [--set key=value ...]

Read: the run's group_manifest.json (stats, covariates, regional sources and derived measures used, the wide
table's settings), the settings (regional.sources.<name>.doc), and the BIDS dataset's participants.json and
sessions.json (the covariates' descriptions; a covariate table given with --covTable has none). A column it
cannot describe gets an empty Description and is listed on stderr, so a new column is noticed. Called by
hemoGroupStats.sh after the statistics; describe it again by hand for an older run.
"""
import argparse
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hemoConfig  # noqa: E402

# the fit's ROI-table columns (docs/outputs.md, "ROI table"); <map>_raw, _med below
FIT = {
    "OEF": ("oxygen extraction fraction of the region's ROI fit (its averaged signal), clipped to the fit's "
            "physiological bounds", ""),
    "R2P": ("R2' of the region's ROI fit, clipped to the fit's bounds", "1/s"),
    "vCBV": ("venous cerebral blood volume fraction of the region's ROI fit, clipped to the fit's bounds", ""),
    "R2": ("R2 of the region's ROI fit, clipped to the fit's bounds", "1/s"),
    "nVox": ("effective voxel count of the region in the fit (occupancy-weighted)", "voxels"),
    "nVox_kept": ("voxels the quality mask kept in the region", "voxels"),
    "fracExcluded": ("fraction of the region's voxels the quality mask excluded", ""),
    "RMS_L": ("RMS of the long-regime fit (log space)", ""),
    "RMS_S": ("RMS of the short-regime fit (log space)", ""),
    "nFrames_L": ("frames used in the long-regime fit", ""),
    "nFrames_S": ("frames used in the short-regime fit", ""),
}
MAPS = ("OEF", "R2P", "vCBV", "R2")
STATS = {
    "n": ("subjects in the region's model (finite value, nVox >= minVox)", ""),
    "mean": ("mean over the subjects in the model", None),
    "sd": ("standard deviation over the subjects in the model", None),
    "adjMean": ("the model's estimate at the cohort's mean covariate values (numeric covariates centred; "
                "categorical ones averaged over their observed mix)", None),
}
TERM = {
    "beta": "coefficient of", "se": "standard error of the coefficient of", "t": "t statistic of the coefficient of",
    "p": "p value of the coefficient of",
    "q": "Benjamini-Hochberg FDR q (across regions, per stat and term) of the coefficient of",
}


def read_header(path):
    with open(path, newline="") as f:
        return next(csv.reader(f), [])


def as_list(v):
    """A manifest list: MATLAB's jsonencode writes a one-element struct array as an object."""
    if isinstance(v, dict):
        return [v]
    return v if isinstance(v, list) else []


def cov_columns(path):
    """The covariate table's columns (header line, may start with #; whitespace- or comma-separated)."""
    try:
        with open(path) as f:
            line = f.readline()
    except OSError:
        return []
    return [c for c in re.split(r"[\s,]+", line.strip().lstrip("#")) if c]


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class Describer:
    def __init__(self, man, cfg):
        s = man.get("settings") or {}
        self.man = man
        self.stats = [x.replace(".", "_") for x in s.get("stats") or []]
        self.covs = s.get("covariates") or []
        self.cats = s.get("categorical") or []
        self.regCovs = [x.replace(".", "_") for x in s.get("regionalCovariates") or []]
        self.minVox = s.get("minVox")
        self.tableName = s.get("tableName", "")
        self.sources = (cfg.get("regional") or {}).get("sources") or {}
        self.derived = {d["name"]: d for d in as_list(man.get("derived")) if isinstance(d, dict) and "name" in d}
        self.wt = man.get("wideTable") or {}
        self.covDoc = {}
        cov = man.get("covTable") or ""
        bids = (cfg.get("paths") or {}).get("bidsRoot") or ""
        if os.path.basename(cov) == "covariates.txt" and bids:      # made from the BIDS dataset's tables
            for n in ("sessions.json", "participants.json"):
                for k, v in load_json(os.path.join(bids, n)).items():
                    if isinstance(v, dict) and k not in self.covDoc:
                        self.covDoc[k] = dict(v, Origin="BIDS %s (%s)" % (n.replace(".json", ".tsv"), bids))
        self.covTable = cov
        self.covCols = set(cov_columns(cov)) | set(self.covs) | set(self.cats)

    # ---- single names ----
    def fit_column(self, c):
        """A fit ROI-table column, or None."""
        origin = "the fit run's ROI table (%s), one per included subject (group_manifest.json fitRuns)" % (
            self.tableName or "tables/*_ROI_Stats.csv")
        if c in FIT:
            d, u = FIT[c]
            return self._e(d, u, origin)
        m = re.match(r"^(%s)_(raw|med)$" % "|".join(MAPS), c)
        if m:
            d, u = FIT[m.group(1)]
            what = ("unclipped ROI-fit value" if m.group(2) == "raw" else
                    "median of the voxel map over the region's voxels (kept voxels with the quality mask), not "
                    "an ROI fit")
            return self._e("%s: %s" % (m.group(1), what), u, origin)
        m = re.match(r"^fracExcl_b(\d+)_(\w+)$", c)
        if m:
            return self._e("fraction of the region's voxels flagged by quality criterion %s (bit %s); criteria "
                           "overlap" % (m.group(2), m.group(1)), "", origin)
        if re.match(r"^B_[LS]_\d$", c):
            return self._e("coefficient %s of the %s-regime fit" % (c[-1], "long" if c[2] == "L" else "short"),
                           "", origin)
        return None

    def source_column(self, c):
        """<source>_<measure>[_med|_nFinite] or <source>_nVox, or None."""
        for src in sorted(self.sources, key=len, reverse=True):
            if not c.startswith(src + "_"):
                continue
            rest = c[len(src) + 1:]
            sd = self.sources[src] if isinstance(self.sources[src], dict) else {}
            origin = ("regional source %s: each session's <session>/%s/tables/%s_ROI_Stats.csv "
                      "(group_manifest.json sourceTables). %s" % (src, src, src, sd.get("doc", ""))).strip()
            meas = list((sd.get("measures") or {}).keys()) + list((sd.get("normalized") or {}).keys())
            if rest == "nVox":
                return self._e("voxels of the region in source %s's labels" % src, "voxels", origin)
            for m in sorted(meas, key=len, reverse=True):
                if rest == m:
                    return self._e("%s of source %s: the region's mean" % (m, src), "", origin)
                if rest == m + "_med":
                    return self._e("%s of source %s: the region's median" % (m, src), "", origin)
                if rest == m + "_nFinite":
                    return self._e("%s of source %s: the region's voxels with a value" % (m, src), "voxels", origin)
        return None

    def derived_column(self, c):
        d = self.derived.get(c)
        if not d:
            return None
        ins = "; ".join("%s: %s" % (i.get("name"), i.get("meaning")) for i in d.get("inputs") or [])
        return self._e("%s%s" % (d.get("doc") or "derived measure", " (" + d["expr"] + ")" if d.get("expr") else ""),
                       "", "derived per subject and region (group.derived) from %s" % ins)

    def covariate(self, c):
        if c in self.covDoc:
            e = dict(self.covDoc[c])
            e.setdefault("Description", "")
            return e
        if c in self.covCols:
            return self._e("column %s of the covariate table" % c, "", "covariate table %s" % self.covTable)
        return None

    def measure(self, c):
        """Any value column: fit, source, derived."""
        return self.fit_column(c) or self.source_column(c) or self.derived_column(c)

    @staticmethod
    def _e(desc, units="", origin=""):
        e = {"Description": desc}
        if units:
            e["Units"] = units
        if origin:
            e["Origin"] = origin
        return e

    # ---- tables ----
    def region(self, name="roi"):
        return self._e("region name, as the fit's LUT (paths.segLUTs) and the ROI tables give it")

    def subject(self):
        return self._e("session ID (sub-<subject>_ses-<session>)")

    def wide(self, header):
        ren = {r["to"]: r["from"] for r in as_list(self.wt.get("rename")) if isinstance(r, dict)}
        cols = {c["name"]: c for c in as_list(self.wt.get("columns")) if isinstance(c, dict)}
        flags = {f["name"]: f for f in as_list(self.wt.get("regionFlags")) if isinstance(f, dict)}
        codes = {c["name"]: c for c in as_list(self.wt.get("labelCode")) if isinstance(c, dict)}
        recode = {r["column"]: r for r in as_list(self.wt.get("recode")) if isinstance(r, dict)}
        out = {}
        for h in header:
            o = ren.get(h, h)
            if o == "subject":
                e = self.subject()
            elif o == "roi":
                e = self.region()
            elif o in codes:
                e = self._e("the region's code in the LUT(s) %s; empty: not in them" % ", ".join(codes[o].get("luts") or []),
                            "", "group.wideTable.labelCode")
            elif o in flags:
                f = flags[o]
                where = f.get("file") or ", ".join(f.get("patterns") or [])
                e = self._e("1: the region is in the list %s; 0: not" % where, "", "group.wideTable.regionFlags")
                e["Levels"] = {"1": "in the list", "0": "not in the list"}
            elif o in cols:
                c = cols[o]
                inner = (self.source_column("%s_%s" % (c["source"], c["column"])) if c.get("source")
                         else self.fit_column(c["column"])) or {"Description": ""}
                e = dict(inner)
                e["Description"] = ("%s (column %s%s)" % (inner.get("Description", ""),
                                    c["source"] + "." if c.get("source") else "", c["column"])).strip()
                e["Origin"] = ("group.wideTable.columns; " + inner.get("Origin", "")).strip("; ")
            else:
                e = self.measure(o) or self.covariate(o)
                if e is not None and o in recode:
                    e = dict(e)
                    e["Levels"] = {p["to"]: "%s in the covariate table" % p["from"] for p in as_list(recode[o].get("pairs"))}
                    e["Description"] += " (relabelled in this table by group.wideTable.recode; models use the table's coding)"
            if o != h and e is not None:
                e = dict(e, Description=e.get("Description", "") + " [renamed from %s]" % o)
            out[h] = e
        return out

    def long(self, header):
        out = {}
        for h in header:
            if h == "subject":
                e = self.subject()
            elif h == "roi":
                e = self.region()
            elif h == "stat":
                e = self._e("the measure of this row (the run's --stats; <source>.<measure> as <source>_<measure>)")
            elif h == "value":
                e = self._e("the measure's value for the subject and region, as used in the model")
            elif h == "nVox":
                e = self._e("the region's voxel count for this measure, compared with minVox (%s)" % self.minVox,
                            "voxels")
            elif h == "inSubset":
                e = self._e("1: the subject passes the plots' subset filter (group.subsetLine); 0: not")
            elif h in self.regCovs:
                m = self.measure(h) or {"Description": ""}
                e = dict(m, Description="regional covariate: " + m.get("Description", ""))
            else:
                e = self.covariate(h) or self.measure(h)
            out[h] = e
        return out

    def stats_table(self, header):
        terms = self.terms(header)
        out = {}
        for h in header:
            if h in ("Row", "roi", "region"):
                out[h] = self.region()
                continue
            out[h] = None
            for st in sorted(self.stats + list(self.derived), key=len, reverse=True):
                if not h.startswith(st + "_"):
                    continue
                rest = h[len(st) + 1:]
                base = self.measure(st) or {}
                if rest in STATS:
                    d, u = STATS[rest]
                    out[h] = self._e("%s: %s" % (st, d), base.get("Units", "") if u is None else u,
                                     "model of %s per region (hemoGroupROIStats.m)" % st)
                    break
                m = re.match(r"^(.+)_(beta|se|t|p|q)$", rest)
                if m and m.group(1) in terms:
                    out[h] = self._e("%s: %s %s" % (st, TERM[m.group(2)], terms[m.group(1)]), "",
                                     "model of %s per region (hemoGroupROIStats.m)" % st)
                    break
        return out

    def terms(self, header):
        """Model terms in the Stats table's names: numeric covariates, categorical levels, regional covariates."""
        t = {}
        for c in self.covs:
            if c in self.cats or any(re.match(r"^.+_%s_.+_(beta|se|t|p|q)$" % re.escape(c), h) for h in header):
                for h in header:
                    m = re.match(r"^.+?_(%s_[^_]+)_(beta|se|t|p|q)$" % re.escape(c), h)
                    if m:
                        t[m.group(1)] = "%s level %s against the reference level (first in sorted order)" % (
                            c, m.group(1)[len(c) + 1:])
            if c not in self.cats:
                t.setdefault(c, "%s (centred on the cohort's mean)" % c)
        for c in self.regCovs:
            t[c] = "the regional covariate %s (the region's value, centred per region)" % c
        return t

    def subjects(self, header):
        out = {}
        for h in header:
            if h == "subject":
                e = self.subject()
            elif h == "included":
                e = self._e("1: in the analysis; 0: left out (reason)")
            elif h == "reason":
                e = self._e("why the subject is left out (empty when included)")
            elif h == "runDir":
                e = self._e("the subject's fit run")
            elif h.endswith("Table") and h[:-5] in self.sources:
                e = self._e("the subject's %s regional-source table" % h[:-5])
            else:
                e = self.covariate(h)
            out[h] = e
        return out


def describe(runDir, cfg):
    man = load_json(os.path.join(runDir, "group_manifest.json"))
    if not man:
        raise SystemExit("Error: no group_manifest.json in %s" % runDir)
    D = Describer(man, cfg)
    tdir = os.path.join(runDir, "tables")
    missing = []
    for name, fn in (("group_ROI_wide", D.wide), ("group_ROI_long", D.long), ("group_ROI_Stats", D.stats_table),
                     ("group_subjects", D.subjects)):
        csvf = os.path.join(tdir, name + ".csv")
        if not os.path.isfile(csvf):
            continue
        d = fn(read_header(csvf))
        for k, v in d.items():
            if v is None:
                d[k] = {"Description": ""}
                missing.append("%s.%s" % (name, k))
        tmp = os.path.join(tdir, name + ".json.tmp")
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
            f.write("\n")
        os.replace(tmp, os.path.join(tdir, name + ".json"))
    if missing:
        print("note: no description for %d column(s): %s" % (len(missing), ", ".join(missing)), file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["describe"])
    ap.add_argument("--run", required=True, help="the group run folder")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    a = ap.parse_args(argv)
    try:
        cfg = hemoConfig.load(config=a.config, sets=a.sets)
    except hemoConfig.ConfigError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    return describe(a.run, cfg)


if __name__ == "__main__":
    sys.exit(main())
