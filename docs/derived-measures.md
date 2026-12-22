# Derived measures: measures computed from other measures in the group analysis

A derived measure is a formula over other measures, worked out per subject and region, then modelled like any other measure (`--stats <name>`). The model, painting, wide table and viewer plots are the same. An example is an oxygen metabolism index: the fit's OEF times a regional source's CBF. Derived measures are defined only in the settings. The code holds no study-specific formulas.

## Defining one (settings: `group.derived`)

```json
"group": {
  "derived": {
    "OMI_pcasl": {"expr": "fit.OEF * asl.CBF_pcasl_med", "doc": "OEF x CBF, pCASL subjects"},
    "OEFrel": {"expr": "fit.OEF_med / fit.OEF", "doc": "voxel median over ROI fit"}
  }
}
```

- **`expr`** is the formula. It may contain numbers (`2`, `1.5e-3`), `+ - * / ^`, a leading minus and parentheses, plus names. Every name says where it comes from:

  | name | value |
  |---|---|
  | `fit.<column>` | a column of the fit run's ROI table. `fit.OEF` is the ROI fit (the region's averaged signal, fitted). `fit.OEF_med` is the median of the voxel map. ([outputs.md](outputs.md), ROI table) |
  | `<source>.<measure>`, `<source>.<measure>_med` | a regional source's regional mean, or its median ([regional-sources.md](regional-sources.md)). Normalized measures such as `asl.rCBF_pcasl` count too. |
  | `cov.<column>` | a numeric column of the covariate table: one value per subject, the same in every region (e.g. `cov.Hb`) |

  Bare names (`OEF`) are refused. The formula has to say whether it means the ROI fit or the voxel median, and a source's mean or median. An expression needs at least one `fit.` or source name.
- **`doc`** (optional) says what the measure is. It goes into the report.
- **Name:** letters, digits and `_`, starting with a letter. A name may not be a fit column (`OEF`), a source measure's results name (`asl_CBF_pcasl`), or a covariate-table column.

The formula is checked when the settings load, before MATLAB starts (`lib/hemoDerived.py`). It is parsed, never run as code. Errors name the setting and the problem, for example `group.derived.X.expr: asl.CBF: not a column of source asl (CBF_pcasl, CBF_pcasl_med, ...)`.

## Listing the names

```bash
hemoGroupStats --listMeasures
```

This prints every name a formula can use. Each fit ROI-table column has its meaning: the list is kept in code next to the fit (`FIT_COLUMNS` in `lib/hemoDerived.py`) and should match docs/outputs.md. Each source's measures and medians follow, with the source's `doc`, and then the derived measures already defined.

## In group statistics

```bash
hemoGroupStats --fitTag <label> --stats OEF,OMI_pcasl
```

- **Values:** for each subject and region, every input is read from that subject's tables and the formula is applied. If any input is missing, the value is missing too: a region that is not in a table, a subject without the source's table, or a covariate that is `NA`. Results that are not finite (x/0) also count as missing.
- **`minVox`:** a derived value's voxel count is the smallest count among its inputs. For the fit that is `nVox`; for a source column, the voxels with data (`<measure>_nFinite`). So `--minVox 50` drops a region where either the fit or the CBF map has fewer than 50 usable voxels.
- **Names in the results:** the derived measure keeps its own name: `OMI_pcasl_adjMean`, `OMI_pcasl_age_t`. `--paint` paints it like the others.
- **Records:** `group_report.txt` gives each derived measure's formula and the meaning of each input (for example "regional median of CBF_pcasl (source asl)"). `group_manifest.json` has `derived`: each measure's name, `expr`, `doc` and inputs, with every input's meaning and its source's `doc`. The fit runs and source tables behind the values are already listed there (`fitRuns`, `sourceTables`).
- **Outputs:** `group_ROI_wide.csv` has a column per derived measure, with values from before `minVox`. `group_ROI_long.csv` has its rows like every other stat.

A derived measure is only as good as its inputs. A product of two measures carries the noise of both, and when one input varies much more than the other, that input dominates. See the 12/16 meeting notes on the OEF×CBF index.
