#!/usr/bin/env python3
"""The pipeline's settings: one loader for bash, MATLAB and Python. Standard library only (Python >= 3.6).

Layers, later wins:
  1. config/schema.json   every key with its type, default and meaning (defaults live only here)
  2. the study file       what this study changes: --config <file>, else $HEMO_CONFIG, else config/study.json
  3. --set overrides      section.key=value, or key=value when the key name is unique; values are JSON
                          when they parse as JSON (numbers, true/false/null, [..], {..}), else text

Checks: unknown sections or keys, wrong types, values outside a key's choices and missing required keys
are errors. Relative paths of "path"/"pathlist" keys with a "base" are made absolute from that key.
"auto" names that follow from anatomy.fsVolumes are resolved here, once, for every script.

Sections: shared ones (paths, anatomy, group, ...) and one per modality part, named <modality>.<part>
(ase.acquisition, ase.files, ase.preproc, ase.fit). A study file nests them ({"ase": {"fit": {...}}}), and so
do the merged settings (cfg["ase"]["fit"]; MATLAB cfg.ase.fit); --set and get use the dotted name
(ase.fit.Hct).

Commands:
  hemoConfig.py resolve [--out FILE]          merged settings as JSON (what MATLAB reads with jsondecode)
  hemoConfig.py get SECTION.KEY[.SUB]         one value, as text (lists comma-joined)
  hemoConfig.py shell [SECTION ...]           bash assignments (default: SHELL_SECTIONS and slurm):
                                             key='value'; lists as arrays; objects as section_key_sub;
                                             keys of other sections as section_key (dots as _);
                                             configStudy = the study file
  hemoConfig.py docs                          the settings tables (markdown) for docs/settings.md
Common options: --config FILE, --set K=V (repeatable).

From Python: import hemoConfig; cfg = hemoConfig.load(config=None, sets=()).
"""
import json
import os
import re
import sys
import time
from collections import OrderedDict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(REPO, "config", "schema.json")
DEFAULT_STUDY = os.path.join(REPO, "config", "study.json")
# sections bash reads as plain variables (their key names are unique across them)
SHELL_SECTIONS = ("paths", "anatomy", "ase.acquisition", "ase.files", "ase.preproc", "matlab", "group")
# sections whose keys marked "file" name files in a session (session_files)
FILE_SECTIONS = ("ase.files", "anatomy")


class ConfigError(Exception):
    pass


def _read_json(path, what):
    try:
        with open(path) as f:
            return json.load(f, object_pairs_hook=OrderedDict)
    except FileNotFoundError:
        raise ConfigError("%s not found: %s" % (what, path))
    except ValueError as e:
        raise ConfigError("%s is not valid JSON (%s): %s" % (what, path, e))


def schema():
    return _read_json(SCHEMA, "schema")


def section(cfg, name, create=False):
    """The settings of a section by its dotted name (ase.fit -> cfg["ase"]["fit"])."""
    v = cfg
    for part in name.split("."):
        if create:
            v = v.setdefault(part, OrderedDict())
        elif not isinstance(v, dict) or part not in v:
            raise ConfigError("no section %s" % name)
        else:
            v = v[part]
    return v


def section_of(S, name):
    """(section, rest) for a dotted setting name: the longest section name that prefixes it."""
    best = None
    for sec in S["sections"]:
        if (name == sec or name.startswith(sec + ".")) and (best is None or len(sec) > len(best)):
            best = sec
    if best is None:
        return None, name
    return best, name[len(best) + 1:]


def study_path(config=None):
    """The study file in use: config, else $HEMO_CONFIG, else config/study.json."""
    if not config and not os.environ.get("HEMO_CONFIG") and os.environ.get("ASE_CONFIG"):
        raise ConfigError("ASE_CONFIG is set, but it was renamed HEMO_CONFIG on 2026-12-18: set HEMO_CONFIG instead "
                          "(and unset ASE_CONFIG), or give --config")
    p = config or os.environ.get("HEMO_CONFIG") or DEFAULT_STUDY
    return os.path.abspath(os.path.expanduser(p))


# ------------------------------------------------------------------ types
def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return (_is_int(v) or isinstance(v, float)) and not isinstance(v, bool)


def _check(name, spec, v):
    """Raises ConfigError if v does not fit spec."""
    t = spec["type"]
    if v is None:
        if spec.get("null") or spec.get("required"):
            return
        raise ConfigError("%s may not be null" % name)
    ok = {"string": lambda x: isinstance(x, str),
          "path": lambda x: isinstance(x, str),
          "pathlist": lambda x: isinstance(x, str),
          "int": _is_int,
          "number": _is_num,
          "bool": lambda x: isinstance(x, bool),
          "list": lambda x: isinstance(x, list) or _is_num(x) or isinstance(x, str),
          "object": lambda x: isinstance(x, dict)}[t](v)
    if not ok:
        raise ConfigError("%s must be %s (got %s)" % (name, t, json.dumps(v)))
    if "enum" in spec and v not in spec["enum"]:
        raise ConfigError("%s must be one of %s (got %s)" % (name, ", ".join(map(str, spec["enum"])), json.dumps(v)))
    if "itemEnum" in spec:                          # a list whose every item is one of these
        bad = [x for x in (v if isinstance(v, list) else [v]) if x not in spec["itemEnum"]]
        if bad:
            raise ConfigError("%s: items must be among %s (got %s)"
                              % (name, ", ".join(map(str, spec["itemEnum"])), json.dumps(bad)))


def _parse_value(text, spec):
    """--set value: JSON when it parses (except for text keys), else the text itself."""
    if spec is not None and spec["type"] in ("string", "path", "pathlist"):
        if len(text) >= 2 and text[0] == text[-1] == '"':
            try:
                return json.loads(text)
            except ValueError:
                pass
        return text
    try:
        return json.loads(text, object_pairs_hook=OrderedDict)
    except ValueError:
        return text


# ------------------------------------------------------------------ merging
def _defaults(S):
    out = OrderedDict()
    for sec, sd in S["sections"].items():
        d = section(out, sec, create=True)
        for key, spec in sd["keys"].items():
            if spec["type"] == "object" and "keys" in spec:
                d[key] = OrderedDict((k, v.get("default")) for k, v in spec["keys"].items())
            elif spec["type"] == "object":                 # a map: named entries, checked by its user
                d[key] = OrderedDict(spec.get("default") or {})
            else:
                d[key] = spec.get("default")
    return out


def _sections_in(S, layer, where, prefix=""):
    """[(section name, values)] of a study-file-shaped dict, whose <modality>.<part> sections are nested."""
    out = []
    for name, vals in layer.items():
        if name.startswith("_") or name in ("doc", "comment"):
            continue                                   # notes
        full = prefix + name
        if full in S["sections"]:
            if not isinstance(vals, dict):
                raise ConfigError("%s: section '%s' must be an object" % (where, full))
            out.append((full, vals))
        elif isinstance(vals, dict) and any(s.startswith(full + ".") for s in S["sections"]):
            out += _sections_in(S, vals, where, full + ".")
        else:
            raise ConfigError("%s: unknown section '%s'%s (sections: %s)"
                              % (where, full, _suggest(full, S["sections"]), ", ".join(S["sections"])))
    return out


def _merge(S, cfg, layer, where):
    """Merges a study-file-shaped dict into cfg, checking names and types."""
    for sec, vals in _sections_in(S, layer, where):
        keys = S["sections"][sec]["keys"]
        c = section(cfg, sec)
        for key, v in vals.items():
            if key.startswith("_"):
                continue
            if key not in keys:
                raise ConfigError("%s: unknown key %s.%s%s" % (where, sec, key, _suggest(key, keys)))
            spec = keys[key]
            if spec["type"] == "object" and "keys" not in spec:     # a map: entries merge by name
                if not isinstance(v, dict):
                    raise ConfigError("%s: %s.%s must be an object" % (where, sec, key))
                c[key].update(v)
            elif spec["type"] == "object":
                if not isinstance(v, dict):
                    raise ConfigError("%s: %s.%s must be an object" % (where, sec, key))
                for sub, sv in v.items():
                    if sub not in spec["keys"]:
                        raise ConfigError("%s: unknown key %s.%s.%s%s" % (where, sec, key, sub, _suggest(sub, spec["keys"])))
                    _check("%s.%s.%s" % (sec, key, sub), spec["keys"][sub], sv)
                    c[key][sub] = sv
            else:
                _check("%s.%s" % (sec, key), spec, v)
                c[key] = v


def _suggest(key, keys):
    low = key.lower()
    near = [k for k in keys if k.lower() == low or low in k.lower() or k.lower() in low]
    return " (did you mean %s?)" % ", ".join(near[:3]) if near else ""


def _leaf_index(S):
    """key name -> section, for names unique across the flat sections."""
    idx, dup = {}, set()
    for sec in S["sections"]:
        for key in S["sections"][sec]["keys"]:
            if key in idx:
                dup.add(key)
            idx[key] = sec
    for d in dup:
        del idx[d]
    return idx


def _set_layer(S, sets):
    """--set items -> a study-file-shaped dict (merged after the study file)."""
    layer = OrderedDict()
    idx = _leaf_index(S)
    for item in sets:
        if "=" not in item:
            raise ConfigError("--set expects key=value (got: %s)" % item)
        name, text = item.split("=", 1)
        name = name.strip()
        sec, rest = section_of(S, name)
        if sec is None or not rest:
            if "." in name or name not in idx:
                raise ConfigError("--set %s: unknown or ambiguous key; use section.key" % name)
            sec, rest = idx[name], name
        parts = [sec] + rest.split(".")
        if parts[1] not in S["sections"][sec]["keys"]:
            raise ConfigError("--set %s: unknown key%s" % (name, _suggest(parts[1], S["sections"][sec]["keys"])))
        spec = S["sections"][sec]["keys"][parts[1]]
        if len(parts) == 2:
            v = _parse_value(text, spec)
            if spec["type"] == "object" and isinstance(v, dict):
                layer.setdefault(sec, OrderedDict()).setdefault(parts[1], OrderedDict()).update(v)
            else:
                layer.setdefault(sec, OrderedDict())[parts[1]] = v
        elif len(parts) == 3 and spec["type"] == "object" and "keys" not in spec:
            layer.setdefault(sec, OrderedDict()).setdefault(parts[1], OrderedDict())[parts[2]] = _parse_value(text, None)
        elif len(parts) == 3 and spec["type"] == "object":
            v = _parse_value(text, spec["keys"].get(parts[2]))
            layer.setdefault(sec, OrderedDict()).setdefault(parts[1], OrderedDict())[parts[2]] = v
        else:
            raise ConfigError("--set %s: unknown key" % name)
    return layer


# ------------------------------------------------------------------ derived values
def _resolve(S, cfg, where):
    for sec, sd in S["sections"].items():
        for key, spec in sd["keys"].items():
            if spec.get("required") and section(cfg, sec)[key] in (None, ""):
                raise ConfigError("%s: %s.%s is required (set it in the study file)" % (where, sec, key))
    root = cfg["paths"]["allSubjDir"]
    cfg["paths"]["allSubjDir"] = root = os.path.abspath(os.path.expanduser(root))

    def absol(p):
        p = os.path.expanduser(p)
        return p if (not p or os.path.isabs(p)) else os.path.join(root, p)
    for sec, sd in S["sections"].items():                 # every key with "base": "allSubjDir"
        for key, spec in sd["keys"].items():
            v = section(cfg, sec)[key]
            if spec.get("base") == "allSubjDir" and v:
                if spec["type"] == "path":
                    section(cfg, sec)[key] = absol(v)
                elif spec["type"] == "pathlist":
                    section(cfg, sec)[key] = ",".join(absol(p.strip()) for p in v.split(",") if p.strip())
    if not cfg["paths"]["paintLUTs"]:
        cfg["paths"]["paintLUTs"] = cfg["paths"]["segLUTs"]

    # "auto" names, from the FreeSurfer volumes (were resolved in asePreProcess.sh and aseFit.sh)
    s = p = cfg["anatomy"]
    # the segmentations are the session names fsVolumes gives aparc+aseg, wmparc and the brainstem
    fsmap = dict(i.split("=", 1) for i in s["fsVolumes"].split(",") if "=" in i)
    segs = [fsmap[k] for k in fsmap if k in ("aparc+aseg.mgz", "wmparc.mgz") or k.startswith("brainstemSsLabels")]
    t1dir = os.path.dirname(fsmap.get("T1.mgz", ""))
    auto = {"regBaseName": os.path.join(t1dir, "anat_fs_brain.nii.gz"),
            "segNames": ",".join(segs),
            "qualityMaskNames": s["xventName"]}
    if p["brainMaskSource"] == "auto":
        src = [i.split("=", 1)[1] for i in s["fsVolumes"].split(",") if i.startswith("brainmask.mgz=")]
        if cfg["ase"]["files"]["brainMaskName"] and not src:
            raise ConfigError("%s: anatomy.brainMaskSource=auto needs a brainmask.mgz entry in anatomy.fsVolumes" % where)
        if src:
            p["brainMaskSource"] = src[0]
    for key, v in auto.items():
        if s[key] == "auto":
            s[key] = v


def load(config=None, sets=(), resolve=True):
    """Merged, checked settings (an OrderedDict of sections)."""
    S = schema()
    cfg = _defaults(S)
    path = study_path(config)
    _merge(S, cfg, _read_json(path, "study file"), path)
    _merge(S, cfg, _set_layer(S, sets), "--set")
    if resolve:
        _resolve(S, cfg, path)
        cfg["_sessionFiles"] = session_files(cfg)
    cfg["_resolved"] = OrderedDict([
        ("by", "lib/hemoConfig.py"), ("schemaVersion", S.get("schemaVersion")),
        ("study", path), ("sets", list(sets)), ("time", time.strftime("%Y-%m-%dT%H:%M:%S"))])
    return cfg


def lookup(cfg, name):
    v = cfg
    for part in name.split("."):
        if not isinstance(v, dict) or part not in v:
            raise ConfigError("no setting %s" % name)
        v = v[part]
    return v


# ------------------------------------------------------------------ output
def text(v):
    """A value as the text bash scripts use."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        return repr(v)                                 # 1.0 stays 1.0, as in the JSON
    if isinstance(v, (list, tuple)):
        return ",".join(text(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v)
    return str(v)


def _q(s):
    return "'" + s.replace("'", "'\\''") + "'"


def grid_name(cfg, src):
    """Session name of a segmentation or mask moved to the ASE grid: <aseGridDir>/<stem><segSuffix>.nii.gz."""
    s = cfg["ase"]["files"]
    b = os.path.basename(src)
    for ext in (".gz", ".nii"):
        if b.endswith(ext):
            b = b[:-len(ext)]
    return os.path.join(s["aseGridDir"], b + s["segSuffix"] + ".nii.gz") if s["aseGridDir"] else \
        os.path.join(os.path.dirname(src), b + s["segSuffix"] + ".nii.gz")


def session_files(cfg):
    """{setting: [session-relative names]} of every session file setting (schema "file", in ase.files and
    anatomy), with the ASE-grid copies of segNames / qualityMaskNames / xventName under "<key>_grid". Patterns
    (%SERIES%, %ECHO%) are kept. Written into resolved settings as _sessionFiles (MATLAB: cfg.x_sessionFiles)."""
    out = OrderedDict()
    sch = schema()["sections"]
    for key, spec, v in [(k, sp, section(cfg, sec).get(k)) for sec in FILE_SECTIONS
                         for k, sp in sch[sec]["keys"].items()]:
        kind = spec.get("file")
        if not kind or not v or v == "auto":
            continue
        if kind == "one":
            names = [v]
        elif kind == "list":
            names = [x.strip() for x in v.split(",") if x.strip()]
        else:
            names = [x.split("=", 1)[1].strip() for x in v.split(",") if "=" in x]
        out[key] = names
        if key in ("segNames", "qualityMaskNames", "xventName"):
            out[key + "_grid"] = [grid_name(cfg, n) for n in names]
    return out


def session_dirs(cfg):
    """The session subfolders the file settings name (raw, preproc, anat, ...), plus aseGridDir and motionQCDir."""
    dirs = []
    for names in session_files(cfg).values():
        for n in names:
            d = os.path.dirname(n)
            if d and not os.path.isabs(d) and d not in dirs:
                dirs.append(d)
    for d in (cfg["ase"]["files"]["aseGridDir"], cfg["ase"]["files"]["motionQCDir"]):
        if d and d not in dirs:
            dirs.append(d)
    return dirs


def shell(cfg, sections=None):
    lines = []
    for sec in sections or SHELL_SECTIONS + ("slurm",):
        pre = sec.replace(".", "_")
        for key, v in section(cfg, sec).items():
            if isinstance(v, dict) and all(re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", s) for s in v):
                for sub, sv in v.items():
                    lines.append("%s_%s_%s=%s" % (pre, key, sub, _q(text(sv))))
            elif isinstance(v, dict):                  # a map whose names are not shell names: one JSON text
                lines.append("%s_%s=%s" % (pre, key, _q(json.dumps(v))))
            elif isinstance(v, list):
                lines.append("%s=(%s)" % (key, " ".join(_q(text(x)) for x in v)))
            elif sec in SHELL_SECTIONS:
                lines.append("%s=%s" % (key, _q(text(v))))
            else:
                lines.append("%s_%s=%s" % (pre, key, _q(text(v))))
    if "ase.files" in (sections or SHELL_SECTIONS):
        lines.append("sessionDirs=(%s)" % " ".join(_q(d) for d in session_dirs(cfg)))
    if "_resolved" in cfg:
        lines.append("configStudy=%s" % _q(cfg["_resolved"]["study"]))
    return "\n".join(lines) + "\n"


def docs():
    S = schema()
    out = []
    for sec, sd in S["sections"].items():
        out += ["", "## %s" % sec, "", sd["doc"], "", "| key | type | default | meaning |", "|---|---|---|---|"]
        for key, spec in sd["keys"].items():
            rows = [(key, spec)] if spec["type"] != "object" or "keys" not in spec else \
                [("%s.%s" % (key, k), v) for k, v in spec["keys"].items()]
            for name, sp in rows:
                d = "required" if sp.get("required") else ("`%s`" % json.dumps(sp.get("default")) if "default" in sp else "")
                if len(d) > 60:
                    d = d[:57] + "…`"
                out.append("| `%s` | %s | %s | %s |" % (name, sp["type"], d, sp["doc"].replace("|", "\\|")))
    return "\n".join(out).lstrip("\n") + "\n"


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="hemoConfig.py", description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["resolve", "get", "shell", "docs"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], dest="sets")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    try:
        if a.command == "docs":
            sys.stdout.write(docs())
            return 0
        cfg = load(a.config, a.sets)
        if a.command == "resolve":
            s = json.dumps(cfg, indent=2) + "\n"
            if a.out:
                tmp = a.out + ".tmp%d" % os.getpid()
                with open(tmp, "w") as f:
                    f.write(s)
                os.replace(tmp, a.out)
            else:
                sys.stdout.write(s)
        elif a.command == "get":
            if len(a.args) != 1:
                raise ConfigError("get takes one name, e.g. paths.allSubjDir")
            print(text(lookup(cfg, a.args[0])))
        elif a.command == "shell":
            S = schema()
            for s in a.args:
                if s not in S["sections"]:
                    raise ConfigError("no section %s (sections: %s)" % (s, ", ".join(S["sections"])))
            sys.stdout.write(shell(cfg, a.args or None))
        return 0
    except ConfigError as e:
        print("Config error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
