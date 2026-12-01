"""
Copyright © 2026 by BGEO. All rights reserved.
Bulk time-series matrices for results caching (EPANET BIN / SWMM OUT).
"""

# -*- coding: utf-8 -*-
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import numpy as np
import pandas as pd
import wntr
from swmm_api.output_file.definitions import OBJECTS

from .epanet.bin_handler import (
    _convert_dataframe_from_si,
    _get_unit_system,
    _round_dataframe,
)
from .epanet.inp_handler import EpanetInpHandler
from .exceptions import SimulationError, ValidationError
from .timeseries import (
    EPANET_LINK_VARIABLES,
    EPANET_NODE_VARIABLES,
    SWMM_VARIABLES,
)

ObjectKind = Literal["node", "link", "system"]

SYSTEM_FIELD = "__system__"


@dataclass(frozen=True)
class ResultsVariableMatrix:
    """One variable as a time × objects matrix in display units."""

    object_type: ObjectKind
    variable: str
    object_ids: tuple[str, ...]
    values: np.ndarray


@dataclass(frozen=True)
class ResultsCacheMatrices:
    """All catalog variables for one simulation output."""

    start: str | None
    times_seconds: tuple[int, ...]
    units: str | None
    matrices: tuple[ResultsVariableMatrix, ...]

    def estimated_bytes(self) -> int:
        total = 0
        for block in self.matrices:
            total += block.values.nbytes
        return total


def _index_to_seconds(index: Sequence[Any]) -> tuple[int, ...]:
    if not len(index):
        return ()
    first = index[0]
    if isinstance(first, datetime):
        start = first
        return tuple(int((stamp - start).total_seconds()) for stamp in index)
    return tuple(int(step) for step in index)


def _dataframe_to_f32(df: pd.DataFrame) -> tuple[tuple[str, ...], np.ndarray]:
    ids = tuple(str(col) for col in df.columns)
    arr = df.to_numpy(dtype=np.float64, copy=False)
    return ids, np.round(arr, 4).astype(np.float32, copy=False)


def _variable_matrix_swmm(
    results: Any,
    kind: str,
    labels: Sequence[str],
    variable: str,
) -> np.ndarray | None:
    """Read one OUT variable for every element of a kind (time × elements)."""
    part = results.get_part(kind=kind, variable=variable, show_progress=False)
    if part is None:
        return None

    if isinstance(part, pd.Series):
        if len(labels) != 1:
            return None
        arr = part.to_numpy(dtype=np.float64)
        return np.round(arr, 4).astype(np.float32).reshape(-1, 1)

    if part.empty:
        return None

    columns = part.columns
    if isinstance(columns, pd.MultiIndex):
        for level in range(columns.nlevels):
            if set(labels).issubset(set(columns.get_level_values(level))):
                part = part.copy()
                part.columns = columns.get_level_values(level)
                break
        else:
            return None

    arr = part.reindex(columns=list(labels)).to_numpy(dtype=np.float64)
    return np.round(arr, 4).astype(np.float32)


def _system_vector_swmm(results: Any, out_var: str) -> np.ndarray | None:
    kind = OBJECTS.SYSTEM
    part = results.get_part(kind=kind, variable=out_var, show_progress=False)
    if part is None:
        return None
    if isinstance(part, pd.DataFrame) and part.shape[1] == 1:
        series = part.iloc[:, 0]
    elif isinstance(part, pd.Series):
        series = part
    else:
        return None
    return np.round(series.to_numpy(dtype=np.float64), 4).astype(np.float32).reshape(-1, 1)


def extract_epanet_results_cache(
    inp_handler: EpanetInpHandler,
    results: wntr.sim.SimulationResults,
    *,
    round_decimals: int = 4,
) -> ResultsCacheMatrices:
    """Extract results-catalog matrices from EPANET results (INP units)."""
    unit_system = _get_unit_system(inp_handler)
    units = inp_handler.file_object.options.hydraulic.inpfile_units
    node_data = results.node or {}
    link_data = results.link or {}

    ref_index: Sequence[Any] = ()
    if "demand" in node_data:
        ref_index = node_data["demand"].index
    elif link_data.get("flowrate") is not None:
        ref_index = link_data["flowrate"].index
    if not len(ref_index):
        raise SimulationError("No time steps in EPANET results")

    times_seconds = _index_to_seconds(ref_index)
    blocks: list[ResultsVariableMatrix] = []

    for variable in EPANET_NODE_VARIABLES:
        param, wntr_key = EPANET_NODE_VARIABLES[variable]
        frame = node_data.get(wntr_key)
        if frame is None or frame.empty:
            continue
        if param is not None:
            frame = _convert_dataframe_from_si(frame, unit_system, param, round_decimals)
        else:
            frame = _round_dataframe(frame, round_decimals)
        object_ids, matrix = _dataframe_to_f32(frame)
        blocks.append(
            ResultsVariableMatrix(object_type="node", variable=variable, object_ids=object_ids, values=matrix)
        )

    for variable in EPANET_LINK_VARIABLES:
        param, wntr_key = EPANET_LINK_VARIABLES[variable]
        frame = link_data.get(wntr_key)
        if frame is None or frame.empty:
            continue
        if param is not None:
            frame = _convert_dataframe_from_si(frame, unit_system, param, round_decimals)
        else:
            frame = _round_dataframe(frame, round_decimals)
        object_ids, matrix = _dataframe_to_f32(frame)
        blocks.append(
            ResultsVariableMatrix(object_type="link", variable=variable, object_ids=object_ids, values=matrix)
        )

    if not blocks:
        raise SimulationError("No result variables available in EPANET BIN")

    return ResultsCacheMatrices(
        start=None,
        times_seconds=times_seconds,
        units=units,
        matrices=tuple(blocks),
    )


def extract_swmm_results_cache(
    results: Any,
    *,
    round_decimals: int = 4,
) -> ResultsCacheMatrices:
    """Extract results-catalog matrices from a loaded SwmmOutput."""
    start = getattr(results, "start_date", None)
    index = getattr(results, "index", None) or []
    if not len(index):
        raise SimulationError("No time steps in SWMM OUT")

    if start and isinstance(index[0], datetime):
        resolved_start = start if isinstance(start, datetime) else index[0]
        times_seconds = tuple(int((stamp - resolved_start).total_seconds()) for stamp in index)
        start_iso = resolved_start.isoformat()
    else:
        times_seconds = _index_to_seconds(index)
        start_iso = start.isoformat() if isinstance(start, datetime) else None

    blocks: list[ResultsVariableMatrix] = []
    labels_node = list(results.labels.get(OBJECTS.NODE) or [])
    labels_link = list(results.labels.get(OBJECTS.LINK) or [])

    for variable, out_var in SWMM_VARIABLES["node"].items():
        if not labels_node:
            continue
        matrix = _variable_matrix_swmm(results, OBJECTS.NODE, labels_node, out_var)
        if matrix is None:
            continue
        blocks.append(
            ResultsVariableMatrix(
                object_type="node",
                variable=variable,
                object_ids=tuple(str(label) for label in labels_node),
                values=matrix,
            )
        )

    for variable, out_var in SWMM_VARIABLES["link"].items():
        if not labels_link:
            continue
        matrix = _variable_matrix_swmm(results, OBJECTS.LINK, labels_link, out_var)
        if matrix is None:
            continue
        blocks.append(
            ResultsVariableMatrix(
                object_type="link",
                variable=variable,
                object_ids=tuple(str(label) for label in labels_link),
                values=matrix,
            )
        )

    for variable, out_var in SWMM_VARIABLES["system"].items():
        matrix = _system_vector_swmm(results, out_var)
        if matrix is None:
            continue
        blocks.append(
            ResultsVariableMatrix(
                object_type="system",
                variable=variable,
                object_ids=(SYSTEM_FIELD,),
                values=matrix,
            )
        )

    if not blocks:
        raise SimulationError("No result variables available in SWMM OUT")

    return ResultsCacheMatrices(
        start=start_iso,
        times_seconds=times_seconds,
        units=None,
        matrices=tuple(blocks),
    )


def column_values(
    bundle: ResultsCacheMatrices,
    object_type: ObjectKind,
    variable: str,
    object_id: str | None,
) -> list[float | None]:
    """Read one column from cached matrices (for tests and API assembly)."""
    for block in bundle.matrices:
        if block.object_type != object_type or block.variable != variable:
            continue
        if object_type == "system":
            if object_id not in (None, SYSTEM_FIELD):
                raise ValidationError("system series must not name an object_id")
            col_idx = 0
        else:
            if not object_id or object_id not in block.object_ids:
                raise KeyError(f"{object_type} '{object_id}' not in cache for {variable}")
            col_idx = block.object_ids.index(object_id)
        column = block.values[:, col_idx]
        out: list[float | None] = []
        for value in column.tolist():
            if value != value:
                out.append(None)
            else:
                out.append(float(value))
        return out
    raise KeyError(f"Variable {object_type}/{variable} not in results cache")
