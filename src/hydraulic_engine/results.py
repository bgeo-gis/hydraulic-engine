"""
Copyright © 2026 by BGEO. All rights reserved.
Read time-series matrices and single columns from EPANET BIN and SWMM OUT results.
"""

# -*- coding: utf-8 -*-
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import wntr
from swmm_api.output_file.definitions import OBJECTS
from wntr.epanet.util import HydParam, from_si

from .epanet.bin_handler import _get_unit_system
from .epanet.inp_handler import EpanetInpHandler
from .exceptions import SimulationError, ValidationError

_SWMM_COL_SEP = ";"

EPANET_NODE_SI: dict[str, HydParam] = {
    "demand": HydParam.Demand,
    "head": HydParam.HydraulicHead,
    "pressure": HydParam.Pressure,
}

EPANET_LINK_SI: dict[str, HydParam] = {
    "flowrate": HydParam.Flow,
    "velocity": HydParam.Velocity,
    "headloss": HydParam.HeadLoss,
}

_SWMM_KINDS = frozenset(OBJECTS.LIST_)
_EPANET_KINDS = frozenset(("node", "link"))

# Slim reads seek once per value. A wide selection is faster as one sequential pass.
_FULL_READ_MIN_COLUMNS = 4096
_FULL_READ_MIN_FRACTION = 0.02


@dataclass(frozen=True)
class VariableBlock:
    """One result variable as a time × objects matrix."""

    kind: str
    variable: str
    object_ids: tuple[str, ...]
    values: np.ndarray


@dataclass(frozen=True)
class ResultTables:
    """Matrices for one simulation output."""

    times: tuple[Any, ...]
    blocks: tuple[VariableBlock, ...]
    flow_units: str | None = None

    def series(self, kind: str, variable: str, object_id: str) -> np.ndarray:
        for block in self.blocks:
            if block.kind != kind or block.variable != variable:
                continue
            if object_id not in block.object_ids:
                continue
            col_idx = block.object_ids.index(object_id)
            return block.values[:, col_idx].copy()
        raise KeyError(f"No column {kind}/{variable}/{object_id!r} in result tables")


def _apply_dtype(values: np.ndarray, dtype: np.dtype | type | None) -> np.ndarray:
    if dtype is None:
        return values
    if values.dtype.kind in ("i", "u", "b") and np.issubdtype(dtype, np.floating):
        return values.astype(dtype, copy=False)
    return np.asarray(values, dtype=dtype)


def _normalize_swmm_kinds(kinds: Sequence[str] | None) -> list[str]:
    if kinds is None:
        return list(OBJECTS.LIST_)
    out = list(kinds)
    unknown = [k for k in out if k not in _SWMM_KINDS]
    if unknown:
        raise ValidationError(f"Invalid SWMM object kind(s): {unknown}")
    return out


def _normalize_epanet_kinds(kinds: Sequence[str] | None) -> list[str]:
    if kinds is None:
        return ["node", "link"]
    out = list(kinds)
    unknown = [k for k in out if k not in _EPANET_KINDS]
    if unknown:
        raise ValidationError(f"Invalid EPANET result kind(s): {unknown}")
    return out


def _swmm_field_name(kind: str, label: str, variable: str) -> str:
    return _SWMM_COL_SEP.join((kind, label, variable))


def _swmm_resolve_object_id(
    results: Any,
    kind: str,
    object_id: str | None,
) -> str:
    labels = list(results.labels.get(kind) or [])
    if not labels:
        raise KeyError(f"No labels for SWMM kind {kind!r}")
    if kind == OBJECTS.SYSTEM:
        if object_id is None:
            return labels[0]
        if object_id not in labels:
            raise KeyError(f"System label {object_id!r} not in OUT")
        return object_id
    if not object_id:
        raise ValidationError(f"object_id is required for SWMM kind {kind!r}")
    if object_id not in labels:
        raise KeyError(f"{kind} {object_id!r} not in OUT")
    return object_id


def _swmm_times(results: Any) -> tuple[Any, ...]:
    index = getattr(results, "index", None)
    if index is None:
        raise SimulationError("No time steps in SWMM OUT")
    if len(index) == 0:
        raise SimulationError("No time steps in SWMM OUT")
    return tuple(index)


def _blocks_from_swmm_array(
    arr: np.ndarray,
    results: Any,
    kinds: list[str],
    variables: Sequence[str] | None,
    dtype: np.dtype | type | None,
) -> list[VariableBlock]:
    grouped: dict[tuple[str, str], dict[str, np.ndarray]] = {}
    for name in arr.dtype.names or ():
        if name == "datetime":
            continue
        parts = name.split(_SWMM_COL_SEP, 2)
        if len(parts) != 3:
            continue
        kind, label, variable = parts
        if kind not in kinds:
            continue
        if variables is not None and variable not in variables:
            continue
        grouped.setdefault((kind, variable), {})[label] = np.asarray(arr[name])

    blocks: list[VariableBlock] = []
    for (kind, variable), label_map in sorted(grouped.items()):
        label_order = [lbl for lbl in results.labels.get(kind, []) if lbl in label_map]
        if not label_order:
            label_order = sorted(label_map.keys())
        matrix = np.column_stack([label_map[lbl] for lbl in label_order])
        blocks.append(
            VariableBlock(
                kind=kind,
                variable=variable,
                object_ids=tuple(label_order),
                values=_apply_dtype(matrix, dtype),
            )
        )
    return blocks


def _add_swmm_block(
    blocks: list[VariableBlock],
    *,
    kind: str,
    variable: str,
    present: list[str],
    columns: list[np.ndarray],
    dtype: np.dtype | type | None,
) -> None:
    if not columns:
        return
    matrix = np.column_stack(columns)
    blocks.append(
        VariableBlock(
            kind=kind,
            variable=variable,
            object_ids=tuple(present),
            values=_apply_dtype(matrix, dtype),
        )
    )


def _blocks_from_swmm_frame(
    part: pd.DataFrame | pd.Series,
    results: Any,
    kinds: list[str],
    variables: Sequence[str] | None,
    dtype: np.dtype | type | None,
) -> list[VariableBlock]:
    if isinstance(part, pd.Series):
        return []
    if part.empty:
        return []

    blocks: list[VariableBlock] = []
    cols = part.columns

    if isinstance(cols, pd.MultiIndex):
        if cols.nlevels == 3:
            for kind in kinds:
                catalog_vars = list(results.variables.get(kind) or [])
                var_list = list(variables) if variables is not None else catalog_vars
                labels = list(results.labels.get(kind) or [])
                for variable in var_list:
                    if variable not in catalog_vars:
                        continue
                    columns: list[np.ndarray] = []
                    present: list[str] = []
                    for label in labels:
                        key = (kind, label, variable)
                        if key not in part.columns:
                            continue
                        present.append(label)
                        columns.append(part[key].to_numpy())
                    _add_swmm_block(
                        blocks,
                        kind=kind,
                        variable=variable,
                        present=present,
                        columns=columns,
                        dtype=dtype,
                    )
            return blocks

        if cols.nlevels == 2:
            by_kind_var: dict[tuple[str, str], dict[str, np.ndarray]] = {}
            for col in cols:
                label, variable = col[0], col[1]
                for kind in kinds:
                    labels = results.labels.get(kind) or []
                    if label in labels:
                        catalog_vars = results.variables.get(kind) or []
                        if variables is not None and variable not in variables:
                            continue
                        if variable in catalog_vars:
                            by_kind_var.setdefault((kind, variable), {})[str(label)] = part[col].to_numpy()
                            break
            for (kind, variable), label_map in sorted(by_kind_var.items()):
                label_order = [lbl for lbl in results.labels.get(kind, []) if lbl in label_map]
                if not label_order:
                    label_order = sorted(label_map.keys())
                _add_swmm_block(
                    blocks,
                    kind=kind,
                    variable=variable,
                    present=label_order,
                    columns=[label_map[lbl] for lbl in label_order],
                    dtype=dtype,
                )
            return blocks

    # Plain column index (slim get_part with a single kind and variable).
    var_list = list(variables) if variables is not None else []
    for kind in kinds:
        catalog_vars = list(results.variables.get(kind) or [])
        labels = list(results.labels.get(kind) or [])
        if var_list:
            for variable in var_list:
                if variable not in catalog_vars:
                    continue
                present = [str(c) for c in cols if str(c) in labels]
                if not present:
                    present = [str(c) for c in cols]
                columns = [part[c].to_numpy() for c in present]
                _add_swmm_block(
                    blocks,
                    kind=kind,
                    variable=variable,
                    present=present,
                    columns=columns,
                    dtype=dtype,
                )
        else:
            for variable in catalog_vars:
                present = [lbl for lbl in labels if lbl in part.columns]
                if not present:
                    continue
                columns = [part[lbl].to_numpy() for lbl in present]
                _add_swmm_block(
                    blocks,
                    kind=kind,
                    variable=variable,
                    present=present,
                    columns=columns,
                    dtype=dtype,
                )
    return blocks


def _selected_swmm_column_count(
    results: Any,
    kinds: Sequence[str],
    variables: Sequence[str] | None,
) -> int:
    labels = getattr(results, "labels", None) or {}
    catalog = getattr(results, "variables", None) or {}
    total = 0
    for kind in kinds:
        kind_labels = list(labels.get(kind) or [])
        kind_vars = list(catalog.get(kind) or [])
        if variables is None:
            chosen = kind_vars
        else:
            chosen = [name for name in kind_vars if name in variables]
        total += len(kind_labels) * len(chosen)
    return total


def _prefer_swmm_full_read(
    results: Any,
    kinds: Sequence[str] | None,
    variables: Sequence[str] | None,
    kind_list: Sequence[str],
) -> bool:
    """True when a sequential ``to_numpy`` read beats per-value slim seeks."""
    if kinds is None and variables is None:
        return True
    selected = _selected_swmm_column_count(results, kind_list, variables)
    if selected >= _FULL_READ_MIN_COLUMNS:
        return True
    number_columns = getattr(results, "number_columns", None)
    if isinstance(number_columns, int) and number_columns > 0:
        return selected / number_columns >= _FULL_READ_MIN_FRACTION
    return False


def read_swmm_matrices(
    results: Any,
    *,
    kinds: Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    dtype: np.dtype | type | None = None,
) -> ResultTables:
    """
    Extract time × object matrices from a loaded swmm_api ``SwmmOutput``.

    A full catalog, or a wide filter (thousands of columns, or a few percent of
    the file), is read once via ``to_numpy``. A small slice still uses
    ``get_part(slim=True)``.
    """
    kind_list = _normalize_swmm_kinds(kinds)
    times = _swmm_times(results)

    if _prefer_swmm_full_read(results, kinds, variables, kind_list):
        arr = results.to_numpy(ignore_filesize=True)
        blocks = _blocks_from_swmm_array(arr, results, kind_list, variables, dtype)
    else:
        kwargs: dict[str, Any] = {"slim": True, "show_progress": False}
        if kinds is not None:
            kwargs["kind"] = list(kinds)
        if variables is not None:
            kwargs["variable"] = list(variables)
        part = results.get_part(**kwargs)
        if isinstance(part, pd.DataFrame) and part.empty:
            part = pd.DataFrame()
        blocks = _blocks_from_swmm_frame(part, results, kind_list, variables, dtype)

    if not blocks:
        raise SimulationError("No result variables available in SWMM OUT")

    return ResultTables(times=times, blocks=tuple(blocks), flow_units=None)


def read_swmm_series(
    results: Any,
    kind: str,
    variable: str,
    object_id: str | None = None,
    *,
    dtype: np.dtype | type | None = None,
) -> np.ndarray:
    """Return one time series column from SWMM OUT (native OUT units)."""
    if kind not in _SWMM_KINDS:
        raise ValidationError(f"Invalid SWMM object kind: {kind!r}")
    label = _swmm_resolve_object_id(results, kind, object_id)
    field = _swmm_field_name(kind, label, variable)

    cached = getattr(results, "_data", None)
    if cached is not None and field in getattr(cached.dtype, "names", ()):
        return _apply_dtype(np.asarray(cached[field]), dtype)

    part = results.get_part(
        kind=kind,
        label=label,
        variable=variable,
        slim=True,
        show_progress=False,
    )
    if part is None or (isinstance(part, pd.DataFrame) and part.empty):
        raise KeyError(f"{kind} {label!r} variable {variable!r} not in OUT")
    if isinstance(part, pd.Series):
        return _apply_dtype(part.to_numpy(), dtype)
    if isinstance(part, pd.DataFrame):
        if part.shape[1] == 1:
            return _apply_dtype(part.iloc[:, 0].to_numpy(), dtype)
        col = (kind, label, variable)
        if col in part.columns:
            return _apply_dtype(part[col].to_numpy(), dtype)
    raise KeyError(f"{kind} {label!r} variable {variable!r} not in OUT")


def _epanet_times(node_data: dict[str, Any], link_data: dict[str, Any]) -> tuple[Any, ...]:
    ref_index: Sequence[Any] = ()
    if "demand" in node_data:
        ref_index = node_data["demand"].index
    elif link_data.get("flowrate") is not None:
        ref_index = link_data["flowrate"].index
    if not len(ref_index):
        raise SimulationError("No time steps in EPANET results")
    return tuple(ref_index)


def _epanet_convert_matrix(
    values: np.ndarray,
    variable: str,
    kind: str,
    unit_system: wntr.epanet.util.FlowUnits,
) -> np.ndarray:
    param = (EPANET_NODE_SI if kind == "node" else EPANET_LINK_SI).get(variable)
    if param is None:
        return values
    factor = from_si(unit_system, 1.0, param)
    if values.dtype.kind in ("i", "u", "b"):
        return values
    return values * factor


def _epanet_dataframe_to_matrix(
    df: pd.DataFrame,
    variable: str,
    kind: str,
    unit_system: wntr.epanet.util.FlowUnits,
    dtype: np.dtype | type | None,
) -> np.ndarray:
    raw = df.to_numpy(copy=False)
    converted = _epanet_convert_matrix(raw, variable, kind, unit_system)
    return _apply_dtype(converted, dtype)


def read_epanet_matrices(
    inp_handler: EpanetInpHandler,
    results: wntr.sim.SimulationResults,
    *,
    kinds: Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    dtype: np.dtype | type | None = None,
) -> ResultTables:
    """Extract matrices from WNTR ``SimulationResults`` in INP file units where applicable."""
    kind_list = _normalize_epanet_kinds(kinds)
    unit_system = _get_unit_system(inp_handler)
    flow_units = inp_handler.file_object.options.hydraulic.inpfile_units
    node_data = results.node or {}
    link_data = results.link or {}
    times = _epanet_times(node_data, link_data)

    blocks: list[VariableBlock] = []
    if "node" in kind_list:
        for variable, frame in node_data.items():
            if variables is not None and variable not in variables:
                continue
            if frame is None or frame.empty:
                continue
            matrix = _epanet_dataframe_to_matrix(frame, variable, "node", unit_system, dtype)
            blocks.append(
                VariableBlock(
                    kind="node",
                    variable=variable,
                    object_ids=tuple(str(col) for col in frame.columns),
                    values=matrix,
                )
            )
    if "link" in kind_list:
        for variable, frame in link_data.items():
            if variables is not None and variable not in variables:
                continue
            if frame is None or frame.empty:
                continue
            matrix = _epanet_dataframe_to_matrix(frame, variable, "link", unit_system, dtype)
            blocks.append(
                VariableBlock(
                    kind="link",
                    variable=variable,
                    object_ids=tuple(str(col) for col in frame.columns),
                    values=matrix,
                )
            )

    if not blocks:
        raise SimulationError("No result variables available in EPANET BIN")

    return ResultTables(times=times, blocks=tuple(blocks), flow_units=flow_units)


def read_epanet_series(
    inp_handler: EpanetInpHandler,
    results: wntr.sim.SimulationResults,
    kind: str,
    variable: str,
    object_id: str,
    *,
    dtype: np.dtype | type | None = None,
) -> np.ndarray:
    """Return one node or link series in INP file units where applicable."""
    if kind not in _EPANET_KINDS:
        raise ValidationError(f"Invalid EPANET result kind: {kind!r}")
    data = (results.node if kind == "node" else results.link) or {}
    if variable not in data:
        raise KeyError(f"Variable {variable!r} not in EPANET {kind} results")
    frame = data[variable]
    if object_id not in frame.columns:
        raise KeyError(f"{kind} {object_id!r} not in EPANET results for {variable!r}")
    unit_system = _get_unit_system(inp_handler)
    col = frame[object_id].to_numpy()
    converted = _epanet_convert_matrix(col, variable, kind, unit_system)
    return _apply_dtype(converted, dtype)
