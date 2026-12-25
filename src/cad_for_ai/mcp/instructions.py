"""The MCP server's instructions and tool descriptions (section 6): the whole listing stays within 1,000 tokens and the
instructions within 200 (core.render.estimate_tokens)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

__all__ = ["INSTRUCTIONS", "SERVER_NAME", "TOOLS"]

SERVER_NAME = "cad-for-ai"

INSTRUCTIONS = (
    "CAD_For_AI: CAD modeling, measurement, manufacturing checks, slicing and FE as numbers. Loop: cad_find('task "
    "words') -> cad_describe(op) -> cad_call(op, params); batch with cad_run (parallel pipelines with assertions); "
    "finish with report.card. Units are in names (_mm _deg _g _n _mpa); '0.25 in' is converted. Models: 'bracket' "
    "(newest), 'bracket@v3' or a path. Entities: 'bracket::hole.wall[0]', 'bracket::faces(type=cyl,r=5)', "
    "'box::lid/pin.wall'. Read summary and verdict first; drill down with cad_show(id, path). Errors carry fix and retry: "
    "apply them. since=<id> returns only changes. Long work returns a job: cad_job(id, 'wait')."
    " 'This'/'selected' = viewer.selection; pins: viewer.notes."
)

TOOLS: Mapping[str, str] = MappingProxyType(
    {
        "cad_find": (
            "Find ops by task words. Empty query: namespaces with op counts. One signature line per op, best first; "
            "include_planned adds reserved ops with their known providers."
        ),
        "cad_describe": (
            "Read parameters, units, metrics, errors and an example. schema=true adds JSON Schema. "
            "examples=true lists all examples with setup calls. format=json includes availability and expectations."
        ),
        "cad_call": (
            "Run one op ('op1,op2' runs several on shared params; 'op1.k' sets k for one). Returns the compact JSON "
            "envelope or {job} after wait_s seconds. detail=summary|normal|full. Select paths in fields, e.g. "
            "com_mm.2 or checks.rows.0.value. Use since=r:ID for changes."
        ),
        "cad_run": (
            "Run a pipeline (file path, inline YAML/JSON text, or a steps mapping) in parallel with assertions; vars "
            "override, only selects steps; {job} after wait_s."
        ),
        "cad_job": "Job control: status | wait | result | cancel | list.",
        "cad_show": (
            "Read exact r:ID fields (data.min_mm or checks.rows.0.value), j:ID, a model "
            "(info|faces|edges|tags|intents|history) or 'ws'. Join page text in order and decode JSON."
        ),
        "cad_session": (
            "Show or set the workspace (its path is always shown) and default params; expose lists ops to add as "
            "direct tools (tools/list_changed)."
        ),
    }
)
