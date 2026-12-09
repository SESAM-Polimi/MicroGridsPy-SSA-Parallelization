"""Income per person for every cluster of a sample (port of Matteo Pieraccini's income_add.py).

    python affordability/income.py AGO --inputs /path/to/analysis_tables

Method (Hruschka et al. 2015, Bull World Health Organ 93:483-490, adapted to gridded data):
each cluster gets a wealth percentile p from its Relative Wealth Index (RWI, Chi et al. 2022):
the clusters are ordered by RWI and p is the share of the country's population (pop_sum, schools
excluded) living in poorer clusters, plus half the cluster's own (decision 1, checklist D18).
Hruschka et al. rank the households (and, in their main specification, the individuals) of a
nationally representative survey; ranking people, not places, is the same idea on gridded data.
income_add.py ranked the cluster among the country's RWI map cells, each cell counting once
whatever its population (rank="cells"); in AGO that put 78 % of the people at the top clip.
Each cluster's income per person is the value at p of a distribution with the regional Gini
(Kummu et al. 2025, disposable income), combined from a log-normal and a Pareto distribution:

    W(p) = W_lognormal(p) ** (1 - GAMMA) * W_pareto(p) ** GAMMA,    GAMMA = 0.32

The incomes are then scaled so that the mean income per person (clusters weighted by pop_sum)
equals national GNI per capita (WDI, 2021), nominal (Atlas) and PPP: decision 2 of checklist
D16. income_add.py used the unweighted mean over clusters (calibration="clusters"), which in
AGO put the mean income per person at 1.86 times GNI. Schools get no income.

Inputs, from the sample row: cat, lat, lon, rwi, pop_sum. From --inputs (or $MGPY2_ANALYSIS_INPUTS),
laid out as analysis_handover/tables on branch input (the RWI cells only for rank="cells"):
    {inputs}/polyg_adm1_gini_disp_SSA.gpkg            regional Gini polygons (Kummu et al. 2025)
    {inputs}/RWI/{ISO}_relative_wealth_index.csv      RWI map cells (Chi et al. 2022)
and affordability/tables/gni.csv (in the repository).

Differences from income_add.py, none of which changes a number on AGO (tests/test_income.py):
- region names come from the Gini polygons (Subnat), not from GADM, which is no longer read;
  GADM was only used for a label and for a name-matching fallback that never ran;
- a cluster on the border of two Gini polygons takes the first one instead of making the
  whole polygon assignment fail;
- a missing RWI stops the run; income_add.py put such a cluster at the top percentile.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

TABLES = Path(__file__).resolve().parent / "tables"
GNI_TABLE = TABLES / "gni.csv"
INPUTS_ENV = "MGPY2_ANALYSIS_INPUTS"

GAMMA = 0.32            # Pareto weight: Hruschka et al. 2015 best fit to poverty headcounts
P_CLIP = (0.02, 0.98)   # percentile clip, our calibration against outliers
GINI_YEAR = "2021"      # Kummu Gini column
GNI_YEAR = "2021"       # WDI GNI columns gni_nominal_2021 / gni_ppp_2021
METRIC_CRS = "EPSG:3857"   # for nearest-polygon distances, as in income_add.py


# ---------------------------------------------------------------- the income distribution
def gini_to_sigma(gini):
    """Log-normal sigma with the given Gini: G = 2 Phi(sigma / sqrt 2) - 1."""
    return np.sqrt(2) * norm.ppf((np.asarray(gini) + 1) / 2)


def gini_to_alpha(gini):
    """Pareto shape with the given Gini: G = 1 / (2 alpha - 1)."""
    gini = np.asarray(gini)
    return (1 + gini) / (2 * gini)


def wealth_pareto(p, mean, gini):
    alpha = gini_to_alpha(gini)
    return (1 - 1 / alpha) * mean / (1 - np.asarray(p)) ** (1 / alpha)


def wealth_lognormal(p, mean, gini):
    sigma = gini_to_sigma(gini)
    return np.exp(np.log(mean) - sigma ** 2 / 2 + sigma * norm.ppf(p))


def wealth(p, mean, gini, gamma=GAMMA):
    """Income at percentile p of the combined distribution with this mean and Gini."""
    return wealth_lognormal(p, mean, gini) ** (1 - gamma) * wealth_pareto(p, mean, gini) ** gamma


# ---------------------------------------------------------------- the wealth percentile
def percentile_from_cells(rwi, cells_rwi):
    """Percentile of each cluster in the national distribution of RWI map cells.

    A cell's percentile is its average rank divided by the number of cells; a cluster takes the
    percentile of the first cell whose RWI is not below its own (income_add.py, searchsorted)."""
    cells = np.sort(np.asarray(cells_rwi, dtype=float))
    ranks = pd.Series(cells).rank(method="average").to_numpy() / len(cells)
    index = np.clip(np.searchsorted(cells, np.asarray(rwi, dtype=float), side="left"), 0, len(cells) - 1)
    return ranks[index]


def percentile_from_people(rwi, population):
    """Population percentile of each cluster: clusters ordered by RWI, p = (population in poorer
    clusters + half the population with the same RWI) / total. Equal RWI, equal p."""
    frame = pd.DataFrame({"rwi": np.asarray(rwi, dtype=float), "pop": np.asarray(population, dtype=float)})
    by_rwi = frame.groupby("rwi", sort=True)["pop"].sum()
    below = by_rwi.cumsum() - by_rwi
    p_of_rwi = (below + 0.5 * by_rwi) / by_rwi.sum()
    return frame["rwi"].map(p_of_rwi).to_numpy()


# ---------------------------------------------------------------- inputs
@dataclass(frozen=True)
class AnalysisInputs:
    gini_polygons: Path
    rwi_cells: Path

    @classmethod
    def for_country(cls, root, country: str) -> "AnalysisInputs":
        root = Path(root)
        return cls(gini_polygons=root / "polyg_adm1_gini_disp_SSA.gpkg",
                   rwi_cells=root / "RWI" / f"{country.upper()}_relative_wealth_index.csv")

    def check(self, country: str):
        missing = [str(p) for p in (self.gini_polygons,) if not p.exists()]
        if missing:
            raise SystemExit(f"{country}: input file(s) not found: {', '.join(missing)}")


def national_gni(country: str, year: str = GNI_YEAR, table: Path = GNI_TABLE) -> tuple[float, float]:
    """(nominal Atlas, PPP) GNI per capita, current US$ and international $, from WDI."""
    gni = pd.read_csv(table).set_index("iso3")
    if country not in gni.index:
        raise SystemExit(f"{country}: not in {table}")
    return float(gni.loc[country, f"gni_nominal_{year}"]), float(gni.loc[country, f"gni_ppp_{year}"])


def cluster_type(cat: pd.Series) -> pd.Series:
    prefix = cat.astype(str).str.split("_").str[0]
    return prefix.map({"GHSL": "urban", "SPARSE": "rural", "SCHOOL": "school"}).fillna("unknown")


def assign_gini(sample: pd.DataFrame, polygons, country: str, year: str = GINI_YEAR) -> pd.DataFrame:
    """Regional Gini for every row: the Gini polygon containing it, else (except schools) the
    nearest polygon with a value, measured in EPSG:3857 as in income_add.py."""
    import geopandas as gpd

    regions = polygons[polygons["iso3"] == country][["Subnat", year, "geometry"]]
    regions = regions.rename(columns={year: "gini", "Subnat": "gini_region"})
    points = gpd.GeoDataFrame(sample[["cat"]].copy(),
                              geometry=gpd.points_from_xy(sample["lon"], sample["lat"]), crs="EPSG:4326")
    inside = gpd.sjoin(points, regions.to_crs(points.crs), how="left", predicate="intersects")
    inside = inside[~inside.index.duplicated(keep="first")]          # border points: first polygon
    out = pd.DataFrame({"gini": inside["gini"], "gini_region": inside["gini_region"],
                        "gini_from": np.where(inside["gini"].notna(), "polygon", None)}, index=sample.index)

    todo = out["gini"].isna() & (cluster_type(sample["cat"]) != "school")
    if todo.any():
        valid = regions[regions["gini"].notna()].to_crs(METRIC_CRS)
        near = gpd.sjoin_nearest(points[todo].to_crs(METRIC_CRS), valid, how="left")
        near = near[~near.index.duplicated(keep="first")]
        out.loc[todo, ["gini", "gini_region"]] = near[["gini", "gini_region"]].to_numpy()
        out.loc[todo, "gini_from"] = "nearest polygon"
    out["gini"] = out["gini"].astype(float)
    return out


# ---------------------------------------------------------------- the computation
def compute_income(sample: pd.DataFrame, cells_rwi, gini: pd.Series, gni: tuple[float, float],
                   gamma: float = GAMMA, p_clip=P_CLIP, calibration: str = "people",
                   rank: str = "people") -> pd.DataFrame:
    """Percentile and income per person of every non-school row (NaN for schools).

    rank: "people" ranks clusters by RWI over the population (decision 1); "cells" ranks them
    among the RWI map cells, as income_add.py (needs cells_rwi).
    calibration: "people" scales incomes so that the population-weighted mean equals GNI per
    capita (decision 2); "clusters" uses the unweighted mean over clusters, as income_add.py."""
    if calibration not in ("people", "clusters"):
        raise ValueError(f"calibration must be 'people' or 'clusters', not {calibration!r}")
    if rank not in ("people", "cells"):
        raise ValueError(f"rank must be 'people' or 'cells', not {rank!r}")
    kind = cluster_type(sample["cat"])
    people = kind != "school"
    if sample.loc[people, "rwi"].isna().any():
        bad = sample.loc[people & sample["rwi"].isna(), "cat"].tolist()
        raise SystemExit(f"RWI missing for {len(bad)} clusters, e.g. {bad[:5]}")
    if gini[people].isna().any():
        raise SystemExit(f"Gini missing for {int(gini[people].isna().sum())} clusters")

    population = sample.loc[people, "pop_sum"].to_numpy(dtype=float)
    if (rank == "people" or calibration == "people") and not (np.isfinite(population).all() and (population > 0).all()):
        raise SystemExit("pop_sum must be positive for every non-school cluster")
    weights = population if calibration == "people" else None

    if rank == "people":
        p = percentile_from_people(sample.loc[people, "rwi"], population)
    else:
        p = percentile_from_cells(sample.loc[people, "rwi"], cells_rwi)
    p = np.clip(p, *p_clip)
    out = pd.DataFrame(index=sample.index, data={"type": kind, "p": np.nan,
                                                 "income_nominal_pc": np.nan, "income_ppp_pc": np.nan})
    out.loc[people, "p"] = p
    for column, target in zip(("income_nominal_pc", "income_ppp_pc"), gni):
        # the scale cancels in the calibration below, so the raw values use the target mean
        raw = wealth(p, target, gini[people].to_numpy(), gamma)
        out.loc[people, column] = raw * target / np.average(raw, weights=weights)
    return out


def run(sample: pd.DataFrame, country: str, inputs: AnalysisInputs) -> pd.DataFrame:
    import geopandas as gpd

    inputs.check(country)
    polygons = gpd.read_file(inputs.gini_polygons)
    gini = assign_gini(sample, polygons, country)
    income = compute_income(sample, None, gini["gini"], national_gni(country))
    return pd.concat([sample, gini, income], axis=1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("country", help="ISO3 code, e.g. AGO")
    parser.add_argument("--sample", type=Path, help="sample CSV (default data/sample_input_2025/{ISO}/advanced_sample.csv)")
    parser.add_argument("--inputs", type=Path, default=os.environ.get(INPUTS_ENV),
                        help=f"folder with the Gini polygons and RWI cells (default: ${INPUTS_ENV})")
    parser.add_argument("--out", type=Path, help="output CSV (default next to the sample, {ISO}_clusters_income.csv)")
    args = parser.parse_args(argv)
    if args.inputs is None:
        parser.error(f"give --inputs or set ${INPUTS_ENV}")
    country = args.country.upper()
    sample_path = args.sample or Path(__file__).resolve().parents[1] / "data" / "sample_input_2025" / country / "advanced_sample.csv"
    result = run(pd.read_csv(sample_path, low_memory=False), country, AnalysisInputs.for_country(args.inputs, country))
    out = args.out or sample_path.with_name(f"{country}_clusters_income.csv")
    result.to_csv(out, index=False)
    print(f"{country}: {int(result['p'].notna().sum())} clusters with income -> {out}")


if __name__ == "__main__":
    sys.exit(main())
