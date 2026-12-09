"""Income of the wealth groups (household tiers) inside each cluster (checklist D19).

The people of a cluster do not all earn the cluster's mean income. Inside a cluster we spread
them with the same log-normal/Pareto mix used between clusters, around the cluster's mean, and
cut the distribution into the cluster's own household tiers h_tier1..h_tier5 (tier 1 the
poorest). Each tier's income is the mean income of its slice.

The spread inside clusters uses a within-cluster Gini, one per Gini region, chosen so that
inequality between the region's clusters plus inequality inside them reproduces the region's
Gini (Kummu et al. 2025). With clusters ranked over people (D18) the clusters already carry most
of the regional inequality; using the full regional Gini inside every cluster again, as
affordability_analysis.py did, counted it twice (AGO: overall Gini 0.61 for 0.505 going in).

affordability_analysis.py also took the tier shares of the whole country and the income at the
midpoint of each slice. Both are available here (shares=..., band="midpoint") for comparison.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from income import TIERS, wealth, weighted_gini

GRID = 400                 # quantile points per cluster for the tier means
SOLVE_GRID = 200           # quantile groups per cluster when matching the regional Gini
GINI_WITHIN_MIN = 0.01     # floor when the clusters alone already exceed the regional Gini


def spread(mean, gini_within, n):
    """Incomes at n equally spaced quantiles inside each cluster, scaled to keep the cluster
    mean exactly (the log-normal/Pareto mix keeps it only approximately)."""
    q = (np.arange(n) + 0.5) / n
    mean = np.asarray(mean, dtype=float)[:, None]
    x = wealth(q[None, :], mean, np.asarray(gini_within, dtype=float).reshape(-1, 1) * np.ones_like(mean))
    return x / x.mean(axis=1, keepdims=True) * mean


def overall_gini(mean, population, gini_within, n=SOLVE_GRID):
    """Gini over the people of a set of clusters, each spread with gini_within."""
    x = spread(mean, gini_within, n)
    return weighted_gini(x.ravel(), np.repeat(np.asarray(population, dtype=float) / n, n))


def solve_gini_within(mean, population, target):
    """Within-cluster Gini such that between + within reproduces the target Gini.
    Returns (gini_within, reached): reached is False when the clusters' own differences already
    exceed the target and the floor GINI_WITHIN_MIN is used."""
    gap = lambda g: overall_gini(mean, population, g) - target
    if gap(GINI_WITHIN_MIN) >= 0:
        return GINI_WITHIN_MIN, False
    return brentq(gap, GINI_WITHIN_MIN, 0.95, xtol=1e-4), True


def gini_within_by_region(result: pd.DataFrame) -> pd.DataFrame:
    """One within-cluster Gini per Gini region of the non-school clusters."""
    people = result[result["type"] != "school"]
    rows = []
    for region, group in people.groupby("gini_region", dropna=False):
        target = float(np.average(group["gini"], weights=group["pop_sum"]))
        g, reached = solve_gini_within(group["income_nominal_pc"], group["pop_sum"], target)
        rows.append({"gini_region": region, "gini_within": g, "gini_within_reached": reached,
                     "gini_between_region": weighted_gini(group["income_nominal_pc"].to_numpy(), group["pop_sum"].to_numpy())})
    return pd.DataFrame(rows)


def tier_shares(households: pd.DataFrame) -> np.ndarray:
    """Each cluster's household shares by tier (rows sum to 1; NaN where no households)."""
    counts = households[TIERS].fillna(0).to_numpy(dtype=float)
    total = counts.sum(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(total > 0, counts / total, np.nan)


def tier_incomes(mean, gini_within, shares, band="mean", grid=GRID):
    """Income per person of each tier: the mean of the tier's slice of the cluster distribution
    (band="mean"), or the income at the slice midpoint (band="midpoint", affordability_analysis.py).
    With band="mean", tier incomes weighted by tier shares give back the cluster mean."""
    mean = np.asarray(mean, dtype=float)
    shares = np.asarray(shares, dtype=float)
    edges = np.concatenate([np.zeros((len(mean), 1)), np.cumsum(shares, axis=1)], axis=1)
    edges[:, -1] = 1.0                                     # guard against rounding
    if band == "midpoint":
        mid = np.clip((edges[:, :-1] + edges[:, 1:]) / 2, 1e-9, 1 - 1e-9)
        out = wealth(mid, mean[:, None], np.asarray(gini_within, dtype=float).reshape(-1, 1) * np.ones_like(mid))
    elif band == "mean":
        x = spread(mean, gini_within, grid)
        cumulative = np.concatenate([np.zeros((len(mean), 1)), np.cumsum(x, axis=1) / grid], axis=1)
        positions = np.arange(grid + 1) / grid
        integral = np.stack([np.interp(edges[i], positions, cumulative[i]) for i in range(len(mean))])
        width = np.diff(edges, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            out = np.diff(integral, axis=1) / width
    else:
        raise ValueError(f"band must be 'mean' or 'midpoint', not {band!r}")
    return np.where(shares > 0, out, np.nan)


def add_wealth_groups(result: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Columns gini_within and, per tier k, income_{nominal,ppp}_tier{k}_{pc,hh}; plus the table
    of within-cluster Gini values by region."""
    regions = gini_within_by_region(result)
    out = pd.DataFrame(index=result.index)
    out["gini_within"] = result["gini_region"].map(regions.set_index("gini_region")["gini_within"])
    people = (result["type"] != "school").to_numpy()
    nominal = np.full((len(result), 5), np.nan)
    nominal[people] = tier_incomes(result.loc[people, "income_nominal_pc"], out.loc[people, "gini_within"],
                                   tier_shares(result.loc[people]))
    ppp_ratio = (result["income_ppp_pc"] / result["income_nominal_pc"]).to_numpy()[:, None]   # one value per country
    for k in range(5):
        for kind, values in (("nominal", nominal[:, k]), ("ppp", nominal[:, k] * ppp_ratio[:, 0])):
            out[f"income_{kind}_tier{k + 1}_pc"] = values
            out[f"income_{kind}_tier{k + 1}_hh"] = values * result["household_size"]
    return out, regions


def overall_gini_with_tiers(result: pd.DataFrame) -> float:
    """Gini over people once each cluster is split into its tiers (five groups per cluster)."""
    people = result[result["type"] != "school"]
    shares = tier_shares(people)
    incomes = people[[f"income_nominal_tier{k}_pc" for k in range(1, 6)]].to_numpy()
    weights = shares * people["pop_sum"].to_numpy()[:, None]
    keep = np.isfinite(incomes) & (weights > 0)
    return weighted_gini(incomes[keep], weights[keep])
