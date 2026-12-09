"""affordability/income.py: income per person per cluster (checklist C29, decisions D16 and D18).

Run from the repo root:  python -m pytest tests/test_income.py -q

The last test reproduces Matteo's AGO_clusters_income.csv; it needs data that is not in the
repository and is skipped unless MGPY2_ANALYSIS_INPUTS (Gini polygons, RWI cells) and
MGPY2_INCOME_REFERENCE (his sample.csv and AGO_clusters_income.csv) are set.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "affordability"))
import income  # noqa: E402


# --- the formulas of income_add.py, copied verbatim, as the reference for the port ----------
def _ref_wealth_combined(rank, wealth_percap, gini, gamma=0.5):
    alpha = (1 + gini) / (2 * gini)
    threshold = (1 - (1 / alpha)) * wealth_percap
    w_pareto = threshold / ((1 - rank) ** (1 / alpha))
    sigma = np.sqrt(2) * norm.ppf((gini + 1) / 2)
    mu = np.log(wealth_percap) - (sigma ** 2) / 2
    w_lognormal = np.exp(mu + sigma * norm.ppf(rank))
    return (w_lognormal ** (1 - gamma)) * (w_pareto ** gamma)


def test_wealth_is_the_income_add_formula():
    rng = np.random.default_rng(0)
    p, mean, gini = rng.uniform(0.02, 0.98, 50), rng.uniform(200, 9000, 50), rng.uniform(0.2, 0.8, 50)
    np.testing.assert_allclose(income.wealth(p, mean, gini, 0.32), _ref_wealth_combined(p, mean, gini, 0.32), rtol=1e-12)


@pytest.mark.parametrize("gini", [0.3, 0.5, 0.7])
def test_each_component_has_the_given_mean(gini):
    """Both distributions are parametrised by their mean: integrating W(p) over p gives it back."""
    from scipy.integrate import quad
    for component in (income.wealth_lognormal, income.wealth_pareto):
        mean, _ = quad(lambda p: component(p, 1000.0, gini), 0, 1, limit=200)
        assert mean == pytest.approx(1000.0, rel=1e-6)


def test_gini_parameters():
    for g in (0.25, 0.5, 0.75):
        assert 2 * norm.cdf(income.gini_to_sigma(g) / np.sqrt(2)) - 1 == pytest.approx(g)
        assert 1 / (2 * income.gini_to_alpha(g) - 1) == pytest.approx(g)


def test_percentile_from_cells_follows_searchsorted():
    cells = [3.0, 1.0, 2.0, 2.0]             # sorted 1, 2, 2, 3; average ranks 1, 2.5, 2.5, 4
    p = income.percentile_from_cells([0.5, 1.0, 1.5, 2.0, 3.0, 9.0], cells)
    np.testing.assert_allclose(p, [0.25, 0.25, 0.625, 0.625, 1.0, 1.0])


def test_percentile_from_people():
    # populations 100, 300, 100 (ties share one p), 500; total 1000
    p = income.percentile_from_people([0.1, -0.2, 0.1, -0.5, 0.9], [50, 300, 50, 100, 500])
    np.testing.assert_allclose(p, [0.45, 0.25, 0.45, 0.05, 0.75])


def test_people_rank_puts_each_share_of_people_at_its_percentile():
    """With the people rank, the share of the population below percentile q is about q."""
    rng = np.random.default_rng(1)
    pop = rng.lognormal(7, 1.5, 5000)
    rwi = rng.normal(size=5000) + 0.5 * np.log(pop)        # big clusters tend to be richer
    p = income.percentile_from_people(rwi, pop)
    for q in (0.1, 0.5, 0.9):
        assert pop[p < q].sum() / pop.sum() == pytest.approx(q, abs=0.02)


def _sample():
    return pd.DataFrame({"cat": ["GHSL_1", "GHSL_2", "SPARSE_1", "SCHOOL_1"],
                         "lat": [0.0, 0.0, 0.0, 0.0], "lon": [0.0, 0.0, 0.0, 0.0],
                         "rwi": [-0.5, 0.4, -1.0, np.nan], "pop_sum": [5000.0, 20000.0, 300.0, 0.0]})


def test_compute_income_calibrates_on_people_and_skips_schools():
    s = _sample()
    out = income.compute_income(s, cells_rwi=None, gini=pd.Series(0.45, index=s.index), gni=(1000.0, 3000.0))
    people = out["type"] != "school"
    pop = s.loc[people, "pop_sum"]
    np.testing.assert_allclose(out.loc[[2, 0, 1], "p"], [0.02, (300 + 2500) / 25300, (5300 + 10000) / 25300])  # 150/25300 clipped
    assert out.loc[~people, ["p", "income_nominal_pc"]].isna().all().all()
    assert np.average(out.loc[people, "income_nominal_pc"], weights=pop) == pytest.approx(1000.0)
    assert np.average(out.loc[people, "income_ppp_pc"], weights=pop) == pytest.approx(3000.0)


def test_legacy_calibration_on_clusters():
    s = _sample()
    out = income.compute_income(s, np.linspace(-1.5, 1.5, 101), pd.Series(0.45, index=s.index), (1000.0, 3000.0),
                                calibration="clusters", rank="cells")
    assert out.loc[out["type"] != "school", "income_nominal_pc"].mean() == pytest.approx(1000.0)
    assert (np.diff(out.loc[[2, 0, 1], "income_nominal_pc"]) > 0).all()


def test_missing_rwi_stops():
    s = _sample()
    s.loc[0, "rwi"] = np.nan
    with pytest.raises(SystemExit, match="RWI missing"):
        income.compute_income(s, None, pd.Series(0.4, index=s.index), (1000.0, 3000.0))


def test_assign_gini_inside_border_and_nearest():
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box
    polygons = gpd.GeoDataFrame({"iso3": ["XXX", "XXX"], "Country": ["X", "X"], "Subnat": ["West", "East"],
                                 "2021": [0.40, 0.50]},
                                geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs="EPSG:4326")
    s = pd.DataFrame({"cat": ["GHSL_1", "GHSL_2", "SPARSE_1", "SCHOOL_1"],
                      "lon": [0.5, 1.0, 2.01, 5.0], "lat": [0.5, 0.5, 0.5, 0.5]})
    g = income.assign_gini(s, polygons, "XXX")
    assert g.loc[0, "gini"] == 0.40 and g.loc[0, "gini_from"] == "polygon"
    assert g.loc[1, "gini"] in (0.40, 0.50)                        # on the border: one polygon, no failure
    assert g.loc[2, "gini"] == 0.50 and g.loc[2, "gini_from"] == "nearest polygon"
    assert np.isnan(g.loc[3, "gini"])                              # schools are not given a fallback


def test_single_national_polygon_gets_the_country_as_region():
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box
    polygons = gpd.GeoDataFrame({"iso3": ["YYY"], "Country": ["Yland"], "Subnat": [None], "2021": [0.47]},
                                geometry=[box(0, 0, 1, 1)], crs="EPSG:4326")
    g = income.assign_gini(pd.DataFrame({"cat": ["GHSL_1"], "lon": [0.5], "lat": [0.5]}), polygons, "YYY")
    assert g.loc[0, "gini_region"] == "Yland" and g.loc[0, "gini"] == 0.47


@pytest.mark.skipif(not (os.environ.get(income.INPUTS_ENV) and os.environ.get("MGPY2_INCOME_REFERENCE")),
                    reason="needs MGPY2_ANALYSIS_INPUTS and MGPY2_INCOME_REFERENCE")
def test_reproduces_matteo_ago():
    """The port gives Matteo's AGO numbers. Two known differences in the Gini assignment, both in
    income_add.py's fallbacks: six schools outside every Gini polygon (no income either way), and
    SPARSE_57, 0.6 km from Zaire and 38 km from Cabinda, which income_add.py gave to Cabinda."""
    pytest.importorskip("geopandas")
    ref_dir = Path(os.environ["MGPY2_INCOME_REFERENCE"])
    ref = pd.read_csv(ref_dir / "AGO_clusters_income.csv")
    sample = pd.read_csv(ref_dir / "sample.csv")
    inputs = income.AnalysisInputs.for_country(os.environ[income.INPUTS_ENV], "AGO")
    import geopandas as gpd

    gini = income.assign_gini(sample, gpd.read_file(inputs.gini_polygons), "AGO")
    differs = ~np.isclose(gini["gini"], ref["gini"])
    assert set(sample.loc[differs, "cat"]) - {"SPARSE_57"} <= set(sample.loc[sample.cat.str.startswith("SCHOOL"), "cat"])
    assert differs.sum() == 7

    out = income.compute_income(sample, pd.read_csv(inputs.rwi_cells)["rwi"], ref["gini"], income.national_gni("AGO"),
                                calibration="clusters", rank="cells")
    for column in ("p", "income_nominal_pc", "income_ppp_pc"):
        np.testing.assert_allclose(out[column], ref[column], rtol=1e-12, equal_nan=True)


def test_three_levels_person_household_cluster():
    s = _sample().assign(h_tier1=[500, 1000, 30, np.nan], h_tier2=[500, 3000, 30, np.nan],
                         h_tier3=0, h_tier4=0, h_tier5=0)
    inc = income.compute_income(s, None, pd.Series(0.45, index=s.index), (1000.0, 3000.0))
    levels = income.add_levels(s, inc, persons_per_household=5.0)
    np.testing.assert_allclose(levels["households"], [1000, 4000, 60, 0])
    np.testing.assert_allclose(levels["income_nominal_hh"], inc["income_nominal_pc"] * 5.0)
    np.testing.assert_allclose(levels["income_ppp_cluster"], inc["income_ppp_pc"] * s["pop_sum"])
    # the clusters' incomes add up to GNI per capita times the population (decision 2)
    people = inc["type"] != "school"
    assert levels.loc[people, "income_nominal_cluster"].sum() == pytest.approx(1000.0 * s.loc[people, "pop_sum"].sum())


def test_household_size_is_the_generators():
    table = pd.read_csv(REPO / "sample_generation" / "tables" / "household_size_undesa2022.csv").set_index("iso3")
    assert income.household_size("AGO") == table.loc["AGO", "household_size"]


def test_weighted_gini_and_quantile():
    assert income.weighted_gini([1.0, 1.0, 1.0], [1, 2, 3]) == pytest.approx(0.0)
    assert income.weighted_gini([0.0, 1.0], [1, 1]) == pytest.approx(0.5)            # two people, one has all
    assert income.weighted_gini([1.0, 3.0], [1, 1]) == pytest.approx(income.weighted_gini([1.0, 1.0, 3.0, 3.0], [1, 1, 1, 1]))
    assert income.weighted_quantile([1.0, 2.0, 3.0], [1, 1, 1], 0.5) == pytest.approx(2.0)
    assert np.isnan(income.weighted_gini([], []))
