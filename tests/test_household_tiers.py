"""Household wealth tiers in the sample generator (checklist I14).

Run from the repo root:  python -m pytest tests/test_household_tiers.py -q
Skipped where the generator's GIS dependencies are not installed (e.g. the cluster).
"""
import sys
from pathlib import Path

import numpy as np
import pytest

for module in ("geopandas", "rasterio", "fiona", "scipy", "shapely"):
    pytest.importorskip(module)
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "sample_generation"))
from input_generator import allocate_households   # noqa: E402


def grid_allocation(rwi, rwi_std, households, adjustment):
    """The allocation used until Dec 2026 (commit 035566d), copied verbatim, for comparison."""
    standard_deviation = max(float(rwi_std), 0.1)
    x_values = np.linspace(-3.0, 3.0, 1000)
    center = float(rwi) + adjustment
    pdf = np.exp(-0.5 * ((x_values - center) / standard_deviation) ** 2)
    pdf /= pdf.sum()
    bins = [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5]
    raw = np.array([
        pdf[(x_values >= bins[i]) & (x_values < bins[i + 1])].sum() * households
        for i in range(5)
    ])
    result = np.floor(raw).astype(int)
    order = np.argsort(-(raw - result))
    for index in range(int(households - result.sum())):
        result[order[index % len(order)]] += 1
    return result.tolist()


def test_richest_households_stay_in_tier_5():
    """ZAF GHSL_3640: rwi 2.14, std 0.5, HDI shift +1.0. The grid version put ~15 % of its
    households in each of tiers 1-3; nearly all lie above 1.5, so they belong in tier 5."""
    old = grid_allocation(2.14, 0.5, 7193, 1.0)
    new = allocate_households(2.14, 0.5, 7193, 1.0)
    assert min(old[:3]) > 1000                 # the sample itself has 1067 / 1068 / 1068
    assert new[:3] == [0, 0, 0] and new[4] > 0.99 * 7193
    assert allocate_households(2.2, 0.1, 500, 1.0) == [0, 0, 0, 0, 500]   # centre beyond the old grid


def test_poorest_households_stay_in_tier_1():
    assert allocate_households(-2.4, 0.1, 500, -0.8) == [500, 0, 0, 0, 0]


def test_counts_follow_the_normal_shares():
    """Each tier is within one household of its exact share, and the tiers add up."""
    from scipy.stats import norm
    edges = [-np.inf, -1.5, -0.5, 0.5, 1.5, np.inf]
    rng = np.random.default_rng(1)
    for _ in range(500):
        rwi, std, adj = rng.uniform(-2, 2.3), rng.uniform(0.05, 0.8), rng.uniform(-1, 1)
        households = int(rng.integers(0, 60_000))
        tiers = np.array(allocate_households(rwi, std, households, adj))
        exact = np.diff(norm.cdf(edges, loc=rwi + adj, scale=max(std, 0.1))) * households
        assert tiers.sum() == households and (tiers >= 0).all()
        assert np.abs(tiers - exact).max() < 1


def test_unchanged_where_nothing_fell_outside_the_old_bins():
    """Where the normal has no mass outside [-2.5, 2.5], the new counts match the grid
    version's to within 0.2 % of the households: the grid (step 0.006) only approximated
    the integral at the tier limits."""
    for rwi, std, households, adj in [(0.0, 0.5, 1000, 0.0), (0.4, 0.3, 2500, -0.3),
                                      (-0.9, 0.25, 800, -0.6), (0.6, 0.4, 12_000, 0.4)]:
        old, new = grid_allocation(rwi, std, households, adj), allocate_households(rwi, std, households, adj)
        assert sum(new) == households
        assert max(abs(a - b) for a, b in zip(old, new)) <= max(2, 0.002 * households)
