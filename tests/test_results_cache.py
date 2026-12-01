"""Unit tests for hydraulic_engine.results_cache."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest
import wntr

from hydraulic_engine.results_cache import (
    SYSTEM_FIELD,
    column_values,
    extract_epanet_results_cache,
    extract_swmm_results_cache,
)
from hydraulic_engine.timeseries import (
    SeriesRequest,
    extract_epanet_timeseries,
    extract_swmm_timeseries,
)
from tests.test_timeseries import _FakeInpHandler, _FakeSwmmOutput


def test_epanet_results_cache_matches_extract():
    index = [0, 300]
    demand_si = pd.DataFrame({"J1": [0.01, 0.02]}, index=index)
    head_si = pd.DataFrame({"J1": [100.0, 101.0]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": demand_si, "head": head_si}

    inp = _FakeInpHandler()
    bundle = extract_epanet_results_cache(inp, results)
    single = extract_epanet_timeseries(
        inp,
        results,
        [
            SeriesRequest(object_type="node", object_id="J1", variable="demand"),
            SeriesRequest(object_type="node", object_id="J1", variable="head"),
        ],
    )

    assert bundle.times_seconds == tuple(single["times_seconds"])
    assert column_values(bundle, "node", "demand", "J1") == single["series"][0]["values"]
    assert column_values(bundle, "node", "head", "J1") == single["series"][1]["values"]


def test_swmm_results_cache_matches_extract():
    out = _FakeSwmmOutput()

    def get_part(kind, label=None, variable=None, show_progress=False, **kwargs):
        if kind == "node" and label is None and variable == "depth":
            return pd.DataFrame({"N1": out._node_depth["N1"]})
        if kind == "node" and label == "N1" and variable == "depth":
            return out._node_depth["N1"]
        return None

    out.labels = {"node": ["N1"], "link": []}
    out.variables = {"node": ["depth"], "link": []}
    out.get_part = get_part  # type: ignore[method-assign]

    bundle = extract_swmm_results_cache(out)
    single = extract_swmm_timeseries(
        out,
        [SeriesRequest(object_type="node", object_id="N1", variable="depth")],
    )
    assert bundle.times_seconds == tuple(single["times_seconds"])
    extracted = single["series"][0]["values"]
    cached = column_values(bundle, "node", "depth", "N1")
    assert len(cached) == len(extracted)
    for got, expected in zip(cached, extracted, strict=True):
        assert got == pytest.approx(expected, abs=1e-4)


def test_epanet_results_cache_preserves_nan():
    index = [0]
    demand_si = pd.DataFrame({"J1": [float("nan")]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": demand_si}

    bundle = extract_epanet_results_cache(_FakeInpHandler(), results)
    values = column_values(bundle, "node", "demand", "J1")
    assert values == [None]


def test_swmm_system_field():
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    stamps = [start, start.replace(minute=5)]
    series = pd.Series([1.5, 2.5], index=stamps)

    class _SystemOut:
        start_date = start
        index = stamps
        labels = {"node": [], "link": []}
        variables = {"system": ["runoff"]}

        def get_part(self, kind, label=None, variable=None, show_progress=False, **kwargs):
            if kind == "system" and variable == "runoff":
                return series
            return None

    bundle = extract_swmm_results_cache(_SystemOut())
    assert column_values(bundle, "system", "runoff", None) == [1.5, 2.5]
    assert bundle.matrices[0].object_ids == (SYSTEM_FIELD,)
