"""Unit tests for hydraulic_engine.results."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
import wntr

from hydraulic_engine.results import (
    read_epanet_matrices,
    read_epanet_series,
    read_swmm_matrices,
    read_swmm_series,
)


class _FakeInpHandler:
    def __init__(self) -> None:
        self.file_object = wntr.network.WaterNetworkModel()
        self.file_object.options.hydraulic.inpfile_units = "LPS"
        self.file_object.options.time.start_clocktime = 0


class _FakeSwmmOutput:
    def __init__(self) -> None:
        self.start_date = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
        self.index = pd.DatetimeIndex(
            [
                self.start_date,
                self.start_date.replace(minute=5),
            ]
        )
        self.labels = {
            "subcatchment": ["S1"],
            "node": ["N1"],
            "link": [],
            "pollutant": [],
            "system": [""],
        }
        self.variables = {
            "subcatchment": ["runoff"],
            "node": ["depth"],
            "link": [],
            "pollutant": [],
            "system": ["runoff"],
        }
        self._data = None
        self.to_numpy_calls = 0
        self.get_part_calls = 0

    def to_numpy(self, ignore_filesize=False, **kwargs):
        self.to_numpy_calls += 1
        dtype = np.dtype(
            [
                ("datetime", "f8"),
                ("node;N1;depth", "f4"),
                ("subcatchment;S1;runoff", "f4"),
            ]
        )
        return np.array([(0.0, 0.1, 1.0), (1.0, 0.2, 2.0)], dtype=dtype)

    def get_part(self, kind=None, label=None, variable=None, slim=False, show_progress=False, **kwargs):
        self.get_part_calls += 1
        if kind == "node" and label == "N1" and variable == "depth":
            return pd.Series([0.1, 0.2], index=self.index)
        kinds = [kind] if isinstance(kind, str) else list(kind or [])
        if "node" in kinds and label is None and variable is None:
            depth = pd.Series([0.1, 0.2], index=self.index)
            frame = pd.DataFrame({("node", "N1", "depth"): depth}, index=self.index)
            frame.columns = pd.MultiIndex.from_tuples(frame.columns)
            return frame
        var_names = [variable] if isinstance(variable, str) else list(variable or [])
        if "node" in kinds and "depth" in var_names and label is None:
            depth = pd.Series([0.1, 0.2], index=self.index)
            frame = pd.DataFrame({("N1", "depth"): depth}, index=self.index)
            frame.columns = pd.MultiIndex.from_tuples(frame.columns, names=["label", "variable"])
            return frame
        if kind == "node" and label is None and variable == "depth" and slim:
            return pd.DataFrame({"N1": [0.1, 0.2]}, index=self.index)
        return pd.DataFrame()


def test_swmm_full_catalog_includes_subcatchment():
    tables = read_swmm_matrices(_FakeSwmmOutput())
    kinds = {b.kind for b in tables.blocks}
    assert "subcatchment" in kinds
    assert "node" in kinds
    sub = next(b for b in tables.blocks if b.kind == "subcatchment" and b.variable == "runoff")
    assert sub.object_ids == ("S1",)
    assert sub.values[:, 0].tolist() == pytest.approx([1.0, 2.0])


def test_swmm_kind_filter_excludes_subcatchment():
    tables = read_swmm_matrices(_FakeSwmmOutput(), kinds=["node"])
    assert all(b.kind == "node" for b in tables.blocks)


def test_swmm_slim_two_level_multiindex():
    out = _FakeSwmmOutput()
    tables = read_swmm_matrices(out, kinds=["node"], variables=["depth"])
    block = tables.blocks[0]
    assert block.kind == "node"
    assert block.variable == "depth"
    assert block.object_ids == ("N1",)
    assert out.get_part_calls == 1
    assert out.to_numpy_calls == 0


def test_swmm_wide_filter_uses_full_read():
    out = _FakeSwmmOutput()
    out.labels = {**out.labels, "node": [f"N{i}" for i in range(5000)]}
    out.number_columns = 5000

    def to_numpy(ignore_filesize=False, **kwargs):
        out.to_numpy_calls += 1
        dtype = np.dtype([("datetime", "f8"), ("node;N0;depth", "f4")])
        return np.array([(0.0, 0.1), (1.0, 0.2)], dtype=dtype)

    out.to_numpy = to_numpy
    tables = read_swmm_matrices(out, kinds=["node"], variables=["depth"])
    assert out.to_numpy_calls == 1
    assert out.get_part_calls == 0
    assert tables.blocks[0].object_ids == ("N0",)


def test_swmm_fraction_filter_uses_full_read():
    out = _FakeSwmmOutput()
    out.labels = {**out.labels, "node": [f"N{i}" for i in range(100)]}
    out.number_columns = 1000

    def to_numpy(ignore_filesize=False, **kwargs):
        out.to_numpy_calls += 1
        dtype = np.dtype([("datetime", "f8"), ("node;N0;depth", "f4")])
        return np.array([(0.0, 0.1), (1.0, 0.2)], dtype=dtype)

    out.to_numpy = to_numpy
    read_swmm_matrices(out, kinds=["node"], variables=["depth"])
    assert out.to_numpy_calls == 1
    assert out.get_part_calls == 0


def test_swmm_slim_plain_columns():
    out = _FakeSwmmOutput()
    tables = read_swmm_matrices(out, kinds=["node"], variables=["depth"])
    assert tables.times == tuple(out.index)


def test_swmm_series_matches_matrix_column():
    out = _FakeSwmmOutput()
    tables = read_swmm_matrices(out, kinds=["node"], variables=["depth"])
    direct = read_swmm_series(out, "node", "depth", "N1")
    assert tables.series("node", "depth", "N1").tolist() == direct.tolist()


def test_swmm_series_missing_raises():
    out = _FakeSwmmOutput()
    with pytest.raises(KeyError):
        read_swmm_series(out, "node", "depth", "MISSING")


def test_epanet_demand_inp_units():
    index = [0, 300]
    demand_si = pd.DataFrame({"J1": [0.01, 0.02]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": demand_si}

    tables = read_epanet_matrices(_FakeInpHandler(), results)
    series = read_epanet_series(_FakeInpHandler(), results, "node", "demand", "J1")
    col = tables.series("node", "demand", "J1")
    assert col[0] == pytest.approx(10.0, rel=1e-3)
    assert series[0] == pytest.approx(10.0, rel=1e-3)


def test_epanet_quality_unchanged():
    index = [0]
    frame = pd.DataFrame({"J1": [1.5]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"quality": frame}

    values = read_epanet_series(_FakeInpHandler(), results, "node", "quality", "J1")
    assert values[0] == pytest.approx(1.5)


def test_epanet_status_integer():
    index = [0, 1]
    status = pd.DataFrame({"P1": [0, 1]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": pd.DataFrame({"J1": [0.0, 0.0]}, index=index)}
    results.link = {"status": status, "flowrate": pd.DataFrame({"P1": [0.01, 0.02]}, index=index)}

    tables = read_epanet_matrices(_FakeInpHandler(), results, variables=["status"])
    block = tables.blocks[0]
    assert block.values.dtype.kind in ("i", "u", "f")
    assert block.values[0, 0] == 0


def test_epanet_missing_id_raises():
    index = [0]
    demand_si = pd.DataFrame({"J1": [0.01]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": demand_si}

    with pytest.raises(KeyError):
        read_epanet_series(_FakeInpHandler(), results, "node", "demand", "NOPE")


def test_nan_preserved():
    index = [0]
    demand_si = pd.DataFrame({"J1": [float("nan")]}, index=index)
    results = wntr.sim.SimulationResults()
    results.node = {"demand": demand_si}

    series = read_epanet_series(_FakeInpHandler(), results, "node", "demand", "J1")
    assert np.isnan(series[0])


def test_optional_float32_dtype():
    out = _FakeSwmmOutput()
    arr = read_swmm_series(out, "node", "depth", "N1", dtype=np.float32)
    assert arr.dtype == np.float32
