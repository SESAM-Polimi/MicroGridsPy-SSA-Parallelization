"""affordability/wealth_groups.py: income of the household tiers inside each cluster (checklist D19).

Run from the repo root:  python -m pytest tests/test_wealth_groups.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "affordability"))
import income  # noqa: E402
import wealth_groups as wg  # noqa: E402


# affordability_analysis.py's tier split, copied verbatim as the reference for band="midpoint"
def _ref_tiers_hh(mean_income_pc, gini, household_size, tier_distribution):
    gini = np.clip(gini, 0.2, 0.8)
    cumulative_pct = np.cumsum([0] + tier_distribution)
    tier_incomes_pc = []
    for i in range(5):
        median_pct = (cumulative_pct[i] + cumulative_pct[i + 1]) / 2
        tier_incomes_pc.append(max(0, income.wealth(median_pct, mean_income_pc, gini, 0.32)))
    return [x * household_size for x in tier_incomes_pc]


def test_midpoint_band_is_affordability_analysis_split():
    shares = [0.1, 0.2, 0.3, 0.25, 0.15]
    ours = wg.tier_incomes([1500.0], [0.45], np.array([shares]), band="midpoint")[0] * 4.8
    np.testing.assert_allclose(ours, _ref_tiers_hh(1500.0, 0.45, 4.8, shares), rtol=1e-12)


def test_tier_means_add_back_to_the_cluster_mean():
    rng = np.random.default_rng(2)
    shares = rng.dirichlet(np.ones(5), size=200)
    shares[:20, :2] = 0                                   # clusters with no tier 1-2 households
    shares /= shares.sum(axis=1, keepdims=True)
    mean = rng.uniform(100, 5000, 200)
    tiers = wg.tier_incomes(mean, rng.uniform(0.1, 0.6, 200), shares)
    np.testing.assert_allclose(np.nansum(tiers * shares, axis=1), mean, rtol=1e-10)
    for row in tiers:                                      # richer tiers earn more
        defined = row[np.isfinite(row)]
        assert (np.diff(defined) > 0).all()
    assert np.isnan(tiers[:20, :2]).all()                 # empty tiers have no income


def test_tier_shares_from_household_counts():
    h = pd.DataFrame({t: v for t, v in zip(income.TIERS, ([1, 0], [1, 0], [2, 0], [0, 0], [0, np.nan]))})
    s = wg.tier_shares(h)
    np.testing.assert_allclose(s[0], [0.25, 0.25, 0.5, 0, 0])
    assert np.isnan(s[1]).all()


def test_within_gini_restores_the_regional_gini():
    rng = np.random.default_rng(3)
    mean = rng.lognormal(7, 0.6, 300)
    pop = rng.lognormal(7, 1.0, 300)
    target = 0.45
    g, reached = wg.solve_gini_within(mean, pop, target)
    assert reached and 0 < g < target
    assert wg.overall_gini(mean, pop, g) == pytest.approx(target, abs=2e-3)
    # using the full regional Gini inside every cluster overshoots: inequality counted twice
    assert wg.overall_gini(mean, pop, target) > target + 0.03


def test_floor_when_clusters_alone_exceed_the_regional_gini():
    mean = np.array([100.0, 10_000.0])
    g, reached = wg.solve_gini_within(mean, [1.0, 1.0], target=0.2)
    assert g == wg.GINI_WITHIN_MIN and not reached


def test_add_wealth_groups_columns_and_households():
    r = pd.DataFrame({"type": ["urban", "rural", "school"], "gini_region": ["A", "A", None],
                      "gini": [0.4, 0.4, np.nan], "pop_sum": [10_000.0, 500.0, 0.0],
                      "income_nominal_pc": [2000.0, 600.0, np.nan], "income_ppp_pc": [8000.0, 2400.0, np.nan],
                      "household_size": [5.0, 5.0, 5.0],
                      **{t: v for t, v in zip(income.TIERS, ([0, 50, 0], [0, 40, 0], [500, 10, 0], [1000, 0, 0], [500, 0, 0]))}})
    out, regions = wg.add_wealth_groups(r)
    assert list(regions["gini_region"]) == ["A"]
    assert out.loc[2].isna().all()                        # schools
    np.testing.assert_allclose(out.loc[0, "income_ppp_tier4_pc"], 4 * out.loc[0, "income_nominal_tier4_pc"])
    np.testing.assert_allclose(out.loc[0, "income_nominal_tier3_hh"], 5 * out.loc[0, "income_nominal_tier3_pc"])
    assert np.isnan(out.loc[0, "income_nominal_tier1_pc"]) and np.isnan(out.loc[1, "income_nominal_tier4_pc"])
