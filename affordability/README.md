# affordability

Post-processing of the samples and results for paper 1. Ported from Matteo Pieraccini's
scripts on branch `input` (`analysis_handover/`).

| Script | What it does |
|---|---|
| `income.py` | income per person, per household and per cluster (port of `income_add.py`) |

## income.py

```
python affordability/income.py AGO --inputs /path/to/analysis_tables
```

Writes, next to the sample, `{ISO}_clusters_income.csv` (the sample columns plus the ones
below) and `{ISO}_clusters_income_summary.json` (plausibility figures, also printed).

| Column | Meaning |
|---|---|
| `gini`, `gini_region`, `gini_from` | regional Gini, its region, and whether the cluster lies in the polygon or took the nearest one |
| `type` | urban (GHSL), rural (SPARSE) or school; schools get no income |
| `p` | wealth percentile of the cluster, over people, clipped to 0.02-0.98 |
| `income_nominal_pc`, `income_ppp_pc` | income per person (person_c), current US$ and PPP international $ |
| `households`, `household_size` | households of the cluster (sum of `h_tier1..5`) and persons per household (UN DESA, as the generator) |
| `income_*_hh` | income per household (household_c) |
| `income_*_cluster` | income of the whole cluster |

Method, inspired by Hruschka et al. (2015) and adapted to gridded data:
1. Clusters are ordered by RWI; a cluster's percentile `p` is the share of the country's
   population in poorer clusters plus half its own. Hruschka et al. rank the households of a
   representative survey, i.e. people; ranking map cells instead would count empty land
   (decision 1, checklist D18).
2. Income per person is `W(p)` from a log-normal/Pareto mix with the regional Gini, Pareto
   weight 0.32 (the best fit in Hruschka et al.). Percentiles are clipped to 0.02-0.98, our
   own calibration against outliers.
3. Incomes are scaled so that the mean income per person equals national GNI per capita
   (decision 2, D16). GNI per capita is kept as the national value for now (decision 3).

Matteo's original behaviour remains available as `rank="cells", calibration="clusters"` in
`compute_income`, for the reproduction test.

`--inputs` (or `$MGPY2_ANALYSIS_INPUTS`) is a folder laid out as `analysis_handover/tables`:

| File | Source |
|---|---|
| `polyg_adm1_gini_disp_SSA.gpkg` | Kummu et al., global subnational Gini and GNI per capita PPP 1990-2023, v3, July 2025, disposable-income Gini, doi 10.5281/zenodo.16410778 (SSA regions) |
| `RWI/{ISO}_relative_wealth_index.csv` | Chi, Fang, Chatterjee & Blumenstock (2022), PNAS, doi 10.1073/pnas.2113658119, April 2021 release; only for `rank="cells"` |

In the repository:

| File | Source |
|---|---|
| `tables/gni.csv` | World Bank WDI, `NY.GNP.PCAP.CD` (Atlas, current US$) and `NY.GNP.PCAP.PP.KD` (PPP), 2021 |
| `../sample_generation/tables/household_size_undesa2022.csv` | UN DESA Database on Household Size and Composition 2022, latest observation |

Tests: `python -m pytest tests/test_income.py -q`. One test reproduces Matteo's
`AGO_clusters_income.csv` and runs only with the inputs and his reference files
(`MGPY2_ANALYSIS_INPUTS`, `MGPY2_INCOME_REFERENCE`).

Not here yet: income by wealth group inside a cluster (the tier incomes of
`affordability_analysis.py`), which comes with the port of that script.
