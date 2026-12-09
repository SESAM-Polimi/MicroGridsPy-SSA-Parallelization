# affordability

Post-processing of the samples and results for paper 1. Ported from Matteo Pieraccini's
scripts on branch `input` (`analysis_handover/`).

| Script | What it does |
|---|---|
| `income.py` | income per person of every cluster (port of `income_add.py`) |

## income.py

```
python affordability/income.py AGO --inputs /path/to/analysis_tables
```

Writes `{ISO}_clusters_income.csv` next to the sample, with the sample columns plus `gini`,
`gini_region`, `gini_from`, `type`, `p`, `income_nominal_pc` and `income_ppp_pc`.

Method: Hruschka et al. (2015), adapted to gridded data. Each cluster gets a wealth
percentile `p` from its RWI and an income per person `W(p)` from a log-normal/Pareto mix
(Pareto weight 0.32, the best fit in Hruschka et al.) with the regional Gini. Incomes are
scaled to the national GNI per capita. Percentiles are clipped to 0.02-0.98, our own
calibration against outliers.

`--inputs` (or `$MGPY2_ANALYSIS_INPUTS`) is a folder laid out as `analysis_handover/tables`:

| File | Source |
|---|---|
| `polyg_adm1_gini_disp_SSA.gpkg` | Kummu et al., global subnational Gini and GNI per capita PPP 1990-2023, v3, July 2025, disposable-income Gini, doi 10.5281/zenodo.16410778 (SSA regions) |
| `RWI/{ISO}_relative_wealth_index.csv` | Chi, Fang, Chatterjee & Blumenstock (2022), PNAS, doi 10.1073/pnas.2113658119, national CSVs of the April 2021 release |

In the repository:

| File | Source |
|---|---|
| `tables/gni.csv` | World Bank WDI, `NY.GNP.PCAP.CD` (Atlas, current US$) and `NY.GNP.PCAP.PP.KD` (PPP), 2021 |

Tests: `python -m pytest tests/test_income.py -q`. One test reproduces Matteo's
`AGO_clusters_income.csv` and runs only with the inputs and his reference files
(`MGPY2_ANALYSIS_INPUTS`, `MGPY2_INCOME_REFERENCE`).
