# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.14.2] - 2026-12-04

### Changed

- `read_swmm_matrices` reads a wide filter (at least 4096 columns, or 2% of the
  OUT) in one `to_numpy` pass. A small slice still uses `get_part(slim=True)`.

## [0.14.1] - 2026-12-02

### Fixed

- `read_swmm_matrices` works with real `SwmmOutput.index` (`DatetimeIndex`) and with slim
  `get_part` frames that use two-level MultiIndex columns or plain object-label columns.

## [0.14.0] - 2026-12-01

### Added

- `hydraulic_engine.results` to read SWMM OUT and EPANET BIN as time × object
  matrices (`read_swmm_matrices`, `read_epanet_matrices`) or single columns
  (`read_swmm_series`, `read_epanet_series`). SWMM uses native OUT names and
  units; EPANET hydraulics are converted to INP file units. Omit `kinds` /
  `variables` to read the full OUT catalog in one `to_numpy` pass; pass filters
  for selective slim reads.

## [0.13.1] - 2026-11-12

### Fixed

- Declare `six` as a dependency. WNTR still imports it but does not list it, which broke clean CI installs.
- Title stamp tests and the SWMM write stub used by exception-chain tests after the local-time `[TITLE]` change.

## [0.13.0] - 2026-11-12

### Added

- EPANET and SWMM `write` stamp a Hydraulic Engine `[TITLE]` (package version and local datetime with UTC offset). Optional `title_extra` lines are appended as opaque caller context.

## [0.12.0] - 2026-10-05

### Changed

- EPANET curve settings use the WNTR type `HEAD`. `EpanetCurveType.PUMP` is no longer accepted.

### Added

- SWMM `[LOSSES]` is create-or-replace through `SwmmFeatureSettings.losses` (`SwmmLoss`: `entrance`, `exit`, `average`, `has_flap_gate`, `seepage_rate`). `get_objects()` returns the same names under `losses`.

## [0.11.0] - 2026-10-01

### Added

- SWMM `SwmmFeatureSettings` gains create-or-replace groups `raingages`, `inflows`, `treatment`
  and `lid_usage` (`SwmmRaingage`, `SwmmInflow`, `SwmmTreatment`, `SwmmLidUsage`). Identity comes
  from the object fields (`node` + `constituent`, `node` + `pollutant`, `subcatchment` + `lid`;
  raingages use `name` or the dict key). Existing entries are updated field by field; missing ones
  are created and need their required fields.
- SWMM `SwmmReportSettings` and the `report_settings` argument of
  `SwmmInpHandler.update_inp_from_settings` / `SwmmRunner.run` write the `[REPORT]` section
  (`input`, `continuity`, `flowstats`, `controls`, and `nodes` / `links` / `subcatchments` as
  `ALL`, `NONE` or an id list), so `get_report_element_selection` and the OUT export follow them.

- `SwmmInpHandler.get_objects()` also returns `treatment`, `lid_usage` and `report`.

### Changed

- EPANET patterns and curves are create-or-replace and are applied before network
  features, so a demand, pump, valve or tank can reference one that was not in
  the source INP. A new pattern needs `multipliers`; a new curve needs
  `curve_type` and `points` (`PUMP` is stored as WNTR `HEAD`). Junctions, pipes,
  pumps, valves, tanks and reservoirs stay update-only.
- `SwmmCurve.points` is annotated as `list[list[float]]` (the previous `list[float, float]` could
  not be decoded from JSON by annotation-driven builders).
- SWMM `curves`, `patterns` and `timeseries` in `SwmmOtherSettings` are now create-or-replace:
  missing entries are created (curves need `kind` + `points`, patterns `cycle` + `factors`,
  timeseries `data`) instead of being ignored.
- `SwmmInpHandler.get_objects()` serializes composite section keys (INFLOWS, TREATMENT, LID_USAGE,
  DWF) as `a|b` instead of the Python tuple repr.

### Fixed

- `SwmmInpHandler.get_objects()` returns `None` instead of `NaN` for unset optional fields, so the
  result is valid strict JSON (the `/swmm/inp/objects` response no longer depends on lenient encoders).
- `SwmmInpHandler.update_inp_from_settings` no longer fails on sections that swmm-api has not parsed
  yet (`RAINGAGES`, `REPORT`, `INFLOWS`, `TREATMENT`, `LID_USAGE`, `CURVES`, `PATTERNS`, `TIMESERIES`
  present in the INP): they are read through `inp[...]` instead of `inp.get(...)`, which returned the
  raw section text.
- `SwmmOutletCurveType` values are the INP keywords (`TABULAR/DEPTH`, `FUNCTIONAL/HEAD`, ...), so
  outlets are no longer written with an invalid `FUNCTIONAL_DEPTH` keyword. The member names
  (`TABULAR_DEPTH`) are still accepted when decoding.

## [0.10.1] - 2026-09-29

### Fixed

- EPANET node statistics store the node elevation in `rpt_node_stats.top_elev`
  (`elevation` on Giswater 3) instead of the maximum hydraulic head.
- EPANET and SWMM load, write, validation and simulation errors (`FileLoadError`,
  `FileWriteError`, `ValidationError`, `SimulationError`) now include the root cause from the
  exception chain (e.g. `(Error 205) undefined time pattern, 'TEST' | (Error 200) one or more
  errors in input file '...'`) instead of only the generic outer message. Added
  `format_exception_chain` in `utils`.
- EPANET and SWMM runners report numbered RPT error lines (`Error 205: ...`) in
  `result.errors`, which the previous `error:` check missed.

## [0.10.0] - 2026-09-21

### Added

- Add `EpanetInpHandler.get_objects()` and `SwmmInpHandler.get_objects()` returning
  JSON-serializable network + options dicts in **INP file units** (never raw
  WNTR/swmm-api objects). EPANET converts SI→INP via `from_si` / `HydParam`.
- Add `convert_feature_from_si` / `convert_option_from_si` helpers in
  `epanet/units.py` (inverse of the existing to_si path).

## [0.9.0] - 2026-09-14

### Added

- Add EPANET INP→SI unit conversion helpers (`epanet/units.py`) and
  `EpanetInpHandler.get_demands()` returning junction demands in INP units.
- Document EPANET vs SWMM settings unit contracts in `docs/units.md`.

### Changed

- EPANET `update_inp_from_settings` applies options before features so
  `inpfile_units` / `headloss` from the same call govern feature conversion.
- **Breaking change / Migration:** Callers must pass EPANET settings in **INP file units**
  (the network `UNITS` / `inpfile_units`), not SI. **If the caller previously
  converted INP values to SI before calling `update_inp_from_settings`, that
  conversion should now be removed.** SWMM settings remain unchanged
  (passthrough in `FLOW_UNITS`). See `docs/units.md`.

### Fixed

- EPANET `update_inp_from_settings` converts INP-unit feature and pressure
  option values to SI with WNTR `to_si` / `HydParam` (including conditional
  D-W roughness, typed valve settings, and curve point axes).
- EPANET controls/rules text now uses network `inpfile_units` via WNTR INP
  parsers (aligned with feature settings and INP file units).

## [0.8.0] - 2026-09-10

### Added

- Add EPANET `EpanetControl` / `EpanetRule` and SWMM `SwmmControl` hybrid text models for create-or-replace via `update_inp_from_settings`.
- Add EPANET `get_rules()`, split `get_controls()` to simple controls only, and SWMM `get_controls()` with summary counts.
- Add GitHub Actions CI workflow that runs pytest on Python 3.10–3.12.

### Changed

- Align public EPANET/SWMM exports: `SwmmRunResult`, `EpanetFileHandler`, and `SimulationCancelled` are now part of the package API.
- Re-export `config` explicitly from `hydraulic_engine.config` for a clearer import surface.
- Hybrid `run()` error contract: `SimulationCancelled` / `SimulationError` (with optional `.result`) are raised for cancel and engine crashes; RPT/output `SUCCESS`/`WARNING`/`ERROR` still return a result. Callers should catch `SimulationCancelled` for clean cancel UX.
- `validate_inp` raises `ModelNotLoadedError` / `FileLoadError` instead of returning an invalid dict for missing state/path.
- `EpanetRunner.export_result` types `client` as `HePgDao | HeFrostClient` (DATABASE vs FROST).

### Fixed

- Align `EpanetInpHandler.get_summary()` with SWMM: return empty summary when no INP is loaded (no raise).
- Clean temporary INP files created for settings after `run()`, and expose `runner.cleanup()` for result-file temps after export.
- Strip SWMM ``>`` / ``<`` markers in `numeric_values` for pandas string dtypes as well as object columns.

### Removed

- Remove unused `tools_config` stub (all functions raised `NotImplementedError`).
- Remove unused SWMM-only fields (`flow_routing_error`, `runoff_error`) from `EpanetRunResult`.
- Drop Python 3.9 support (`requires-python >=3.10`; WNTR no longer installs cleanly on 3.9).

## [0.7.0] - 2026-07-31

### Added

- Add SWMM export to PostgreSQL via `SwmmRunner.export_result`, `SwmmRptHandler.export_to_database`, and `SwmmOutHandler.export_to_database`.
- Add shared SWMM export helpers in `swmm/export_db.py` (report selection, COPY streaming, clean/finalize).
- Add `SwmmInpHandler.get_report_element_selection()` so OUT time series follow the INP `[REPORT]` NODES / LINKS / SUBCATCHMENTS settings.
- Add SWMM and EPANET export tests.

### Changed

- Rewrite the README into a shorter package overview covering SWMM and EPANET run, file handling, and export.

## [0.6.0] - 2026-07-27

### Added

- Add cooperative simulation abort via `step_callback`: `RunStatus.CANCELLED`, `SimulationCancelled`, and full early exit in EPANET (hydraulics + water quality) and SWMM runners when the callback returns `False`.

### Changed

- Refactor `EpanetBinHandler.export_to_database` for large networks: vectorized unit conversion, PostgreSQL `COPY` streaming, vectorized stats, staging-table inserts, and a faster `only_extrema` path.

## [0.5.0] - 2026-07-24

### Added

- Add `only_extrema` parameter to `EpanetBinHandler.export_to_database` to skip time series inserts and only export aggregated stats.

## [0.4.1] - 2026-06-23

### Fixed

- Add no-op `__post_init__` on `EpanetBaseObject` so `EpanetPipe` partial construction (e.g. `EpanetPipe(roughness=...)`) no longer raises `AttributeError` on `super().__post_init__()`.

## [0.4.0] - 2026-05-25

### Added

- New exceptions: `ModelNotLoadedError`, `ValidationError`, `DatabaseError`, `APIError`, `ExportError`, `SimulationError`.
- Basic `__post_init__` validation on EPANET/SWMM model dataclasses.

### Changed

- Refactored error handling across all modules to raise exceptions instead of silently returning fallback values (`None`, `False`, `0`, `{}`).
- Improved consistency with Python error-handling best practices.

## [0.3.2] - 2026-04-30

### Changed

- Improve error handling with custom hydraulic-engine exceptions

### Added

- Usable example scripts for the package

## [0.3.1] - 2026-03-04

### Changed

- Improve post process arcs performance for EPANET export to Database

## [0.3.0] - 2026-03-02

### Changed

- Make package compatible with Python 3.9
- Make export to database for EPANET compatible with schema version 3.5

## [0.2.0] - 2026-01-22

### Added

- Export results to database for EPANET

## [0.1.0] - 2026-01-16

### Added

- This CHANGELOG.md file
- Package folder structure
- Database connection files
- SWMM runner file
- SWMM inp, rpt and out handler files
- Parameter management to the SWMM simulation
- SWMM models file
- EPANET runner file
- EPANET inp, rpt and out handler files
- Parameter management to the EPANET simulation
- EPANET models file
- **FROST-Server / SensorThings API integration**
  - `tools_api.py`: Abstract API client framework with FROST-Server implementation
  - `tools_sensorthings.py`: High-level helper functions for SensorThings API operations
  - `create_frost_connection()`: Global API client connection management
  - `export_to_frost()`: Export SWMM/EPANET simulation results to FROST-Server
  - Support for batch operations to efficiently create/update Things, Datastreams, and Observations
  - Integration with existing export framework (`ExportDataSource.FROST`)

[unreleased]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.14.2...main
[0.14.2]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.14.1...v0.14.2
[0.14.1]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.14.0...v0.14.1
[0.14.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.13.1...v0.14.0
[0.13.1]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.13.0...v0.13.1
[0.13.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.10.1...v0.11.0
[0.10.1]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.3.1...0.3.2
[0.3.1]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/bgeo-gis/hydraulic-engine/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/bgeo-gis/hydraulic-engine/releases/tag/v0.1.0
