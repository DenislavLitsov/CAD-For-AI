"""Pipelines (section 5.2), composite ops (7.5), design exploration, regression files and design scripts
(section 8.15). Modules import only the standard library, numpy, manifold3d and cad_for_ai at module level (the
lazy-import rule of section 2.2); yaml, build123d and the other optional libraries are imported inside functions.

spec: the pipeline data model; load: reading JSON and YAML files (duplicate keys reported); schema: the JSON Schemas
pipeline-1, composite-1, regression-1 and rules-1; validate: whole-file validation into one E_PIPELINE_INVALID (or
E_PIPELINE_CYCLE); plan: expansion of foreach and matrix and the critical-path order; refs: $ references and the
expression environment; calls: running op calls on the core pool; execute: the engine behind design.run; baseline:
run records and comparisons; composite: the op loader of *.cadforai.json|yaml composite ops; explore: grids,
bisection and golden-section search; regress: regression files; diffs: result differences; scripts and
script_worker: model.script.

The warning codes of the package are registered here (every op module of the package imports it).
"""

from __future__ import annotations

from cad_for_ai.core.errors import register_error

CODES = {
    "W_RUNS_ERRORED": {
        "exit": 0,
        "fix": "read msg: fix the step named there, or narrow the range or grid",
        "doc": "pipeline runs of a sweep or search errored; their values are unknown",
    },
    "W_OUTPUT_UNRESOLVED": {
        "exit": 0,
        "fix": "fix the $ reference of the output named in msg",
        "doc": "a pipeline output could not be resolved and is null",
    },
    "W_CASE_PINNED": {
        "exit": 0,
        "fix": "write the model without @vN in the case, its recipe or its script, or add pinned: true to the case when "
        "it is meant",
        "doc": "a regression case checks an old version of a model, not the newest one",
        "critical": True,
        "marker": "fixed version",
    },
    "W_CASE_FILES": {
        "exit": 0,
        "fix": "move all cases into one file and delete the other",
        "doc": "a project keeps regression cases in a JSON and in a YAML file",
    },
}

for _code, _info in CODES.items():
    register_error(_code, **_info)  # type: ignore[arg-type]
del _code, _info
