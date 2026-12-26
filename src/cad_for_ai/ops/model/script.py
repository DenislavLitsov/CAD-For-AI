"""model.script: run a code-as-CAD design script (a file or inline source) into named, tagged models with intents."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn

_EXAMPLE_SOURCE = (
    "import manifold3d as m3d\n"
    "from cad_for_ai.script import intent\n"
    "def build(s=10.0):\n"
    "    intent('max_mass', ['all'], max_g=5.0)\n"
    "    return m3d.Manifold.cube((s, s, s))\n"
)


@op(
    "model.script",
    version="1.0.0",
    produces="brep",
    returns={
        "parts": Metric("str", "part names the script returned", shape="list", priority=0),
        "tags": Metric("count", "tags set by the script (tag() calls and their faces)"),
        "intents": Metric("count", "intents the script declared"),
        "rebound": Metric("count", "face names re-matched against the previous version"),
        "converted": Metric("str", "unit strings of params converted: params.<key>: <text> -> <value>", shape="list"),
    },
    cost="slow",
    stability="stable",
    exclusive=[("script", "source")],
    errors=(
        "E_SCRIPTS_DISABLED",
        "E_TIMEOUT",
        "E_TOOL_FAILED",
        "E_PARAM_UNKNOWN",
        "E_DEP_MISSING",
        "E_REF_NOT_FOUND",
        "W_BODIES_FAULTY",
    ),
    keywords=("code-as-cad", "build123d", "cadquery", "manifold3d", "trimesh", "python", "parametric", "design script"),
    validated_by=(
        "tests/ops/model/test_script.py::test_default_names",
        "tests/ops/model/test_script.py::test_dashed_save_as",
        "tests/ops/model/test_script.py::test_infinite_loop_times_out",
        "tests/ops/model/test_script.py::test_scripts_disabled_file_and_inline",
        "tests/ops/model/test_script.py::test_inline_source_runs_like_a_file",
        "tests/ops/model/test_script.py::test_duck_typed_val_wrapped_is_accepted",
        "tests/ops/model/test_script.py::test_names_stable_when_a_parameter_moves_a_hole",
        "tests/ops/model/test_script.py::test_parts_tags_and_intents",
        "tests/ops/model/test_script.py::test_what_a_script_reads_is_a_cache_dependency",
    ),
    examples=[
        Example({"source": _EXAMPLE_SOURCE}, expect={"intents": (1, 0.0)}, note="a 10 mm cube with a max_mass intent"),
        Example(
            {
                "source": (
                    "import manifold3d as m3d\n"
                    "from cad_for_ai.script import P, design\n"
                    "@design(params={'side_mm': P(10.0, 'mm', ge=1, le=100)})\n"
                    "def build(side_mm):\n"
                    "    return m3d.Manifold.cube((side_mm,) * 3)\n"
                ),
                "params": {"side_mm": "2 cm"},
            },
            expect={"intents": (0, 0.0)},
            note="a trusted local script converts 2 cm to a 20 mm side before building the cube",
        ),
    ],
)
def script(
    ctx: Ctx,
    script: FileIn | None = None,
    source: str | None = None,
    params: dict = {},  # noqa: B006 - the documented signature; never mutated
    entry: str = "build",
) -> Result:
    """Run a design script (build123d, CadQuery, manifold3d) into named models with intents.

    Args:
        script: a .py file of the workspace.
        source: the script as inline source.
        params: the script's params (unit strings convert).
        entry: the function to call.

    Notes:
        A child process, killed at the timeout; allow_scripts=false refuses it. Several parts are saved as
        <base>-<part>, models.out their assembly; <base> is save_as, else the file stem (inline script_<sha8>).
        A repeated call runs again when a file, module, package or model the script used has changed, or a file it
        wrote; always when it starts a program or calls an op that is never stored (io.write).
    """
    import re

    from cad_for_ai.kernel.model import Provenance, load_model
    from cad_for_ai.pipeline import scripts

    if not bool(getattr(ctx.settings, "allow_scripts", True)):
        why = "settings.allow_scripts is false"
        fix = "set allow_scripts true in cadforai.json, or start the server with --allow-scripts"
        if getattr(ctx.settings, "sources", {}).get("settings.allow_scripts") == "restricted":
            why = "the user has not trusted this folder"  # its own cadforai.json cannot switch them on
            fix = "ask the user to review and trust this folder in the CAD_For_AI viewer"
        raise CadError("E_SCRIPTS_DISABLED", f"design scripts are disabled here ({why})", fix)
    if script is None and source is None:
        raise CadError(
            "E_PARAM_MISSING",
            "model.script needs a script file (script=) or inline source (source=)",
            "pass script=<file>.py or source='def build(): ...'",
            param="script",
        )
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", entry or ""):
        raise CadError("E_PARAM_TYPE", f"entry {entry!r} is not a function name", "pass a Python name", param="entry")
    ws = ctx.workspace
    if source is not None:
        path = ws.store_script(source)
        label = "inline"
    else:
        assert script is not None
        path = ws.path_in(script)
        if not path.is_file():
            raise CadError(
                "E_REF_NOT_FOUND", f"no script file {script}", "pass a .py file of the workspace", param="script"
            )
        label = ws.rel(path)
    base, named = _base_name(ctx, path, source is not None)
    part_name = re.sub(r"[^a-z0-9_]", "_", base)  # a single part's name (its faces' feature): no "-"
    result = scripts.run_script(ctx, path, params, entry, part_name)
    records = list(result.get("parts") or [])
    names = [str(r["name"]) for r in records]
    single = len(records) == 1
    from pathlib import Path

    parts_dir = Path(str(result["_parts_dir"]))
    provenance = Provenance(
        op=f"model.script@{ctx.spec.version if ctx.spec is not None else '1.0.0'}",
        params_hash=scripts.params_hash({"params": params, "script": label}),
        inputs=(),
        kernels={},
        lineage=("model.script",),
    )
    rebound = 0
    models: dict[str, Any] = {}
    tag_count = 0
    for rec in records:
        name = str(rec["name"])
        model = load_model(parts_dir / str(rec["stem"]))
        if model.kind == "brep":
            target = base if single else f"{base}-{name}"
            prev = _previous(ws, target)
            model, matched, _ = scripts.name_brep(model, prev, name)
            rebound += matched
        part_tags = dict((result.get("tags") or {}).get(name) or {})
        if single:
            part_tags.update(result.get("selector_tags") or {})
        tag_count += len(part_tags)
        models[name] = model.evolve(tags={**dict(model.tags), **part_tags}, provenance=provenance)
    intents = scripts.script_intents(result.get("intents") or [], names, single, f"script:{label}")
    data: dict[str, Any] = {"parts": names, "tags": tag_count, "intents": len(intents), "rebound": rebound}
    if result.get("converted"):
        data["converted"] = [str(n) for n in result["converted"]]
    method = "exact_brep" if all(m.kind == "brep" for m in models.values()) else "exact_mesh"
    if single:
        only = models[names[0]]
        out = only.evolve(intents=(*tuple(only.intents), *intents))
        _check_targets(ctx, out, intents, names)
        produced_out: Any = ctx.save(out, "out", name=base) if named else out
        return Result(data=data, models={"out": produced_out}, method=method)
    from cad_for_ai.core.workspace import sanitize_name
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    asm_tags: dict[str, str] = {}
    for name, model in models.items():
        for tag, selector in model.tags.items():
            key = tag if tag not in asm_tags else f"{name}_{tag}"
            asm_tags[key] = f"{name}/{selector}"
    for tag, selector in (result.get("selector_tags") or {}).items():
        asm_tags.setdefault(tag, selector)
        tag_count += 1
    data["tags"] = tag_count
    # PartRef needs the actual pinned version, including any deduplication.
    # Keep these names private until the assembly and all its targets are valid.
    targets = {name: sanitize_name(f"{base}-{name}") for name in models}
    with ws.saving_names([*targets.values(), base]):
        refs = {}
        for name, model in models.items():
            ref = ctx.save(model, role=name, name=targets[name])
            refs[name] = PartRef(hash=model.version_hash(), source=ref)
        asm = AsmModel(parts=refs, tags=asm_tags, intents=intents, provenance=provenance).with_parts(models)
        _check_targets(ctx, asm, intents, names)
        out_ref = ctx.save(asm, "out", name=base)
    produced: dict[str, Any] = {name: str(part.source) for name, part in refs.items()}
    produced["out"] = out_ref if named else asm
    return Result(data=data, models=produced, method=method)


def _base_name(ctx: Ctx, path: Any, inline: bool) -> tuple[str, bool]:
    """(workspace base name of the outputs, whether model.script saves them under it itself). save_as and pipeline
    steps keep the runtime's names (core sanitize_name, so "my-plate" stays "my-plate" and its previous version is
    found); a plain call would get the feature id script1 for every script, so the base is then the script's
    file stem, or script_<sha8> of an inline source."""
    import re

    from cad_for_ai.core.workspace import sanitize_name

    if ctx.save_as:
        return sanitize_name(ctx.save_as), False
    step = getattr(ctx.opts, "step_id", None) if ctx.opts is not None else None
    feature = str(ctx.feature or "")
    if step or (feature and not re.fullmatch(r"script\d+", feature)):
        return sanitize_name(feature or "script"), False
    stem = f"script_{path.stem[:8]}" if inline else path.stem
    return sanitize_name(stem), True


def _check_targets(ctx: Ctx, model: Any, intents: Any, parts: list[str]) -> None:
    """Every target of a script intent selects something on the output (as model.intent requires): else
    E_REF_NOT_FOUND naming the intent, the target and the part names."""
    for item in intents:
        for target in item.targets:
            try:
                ctx.entities(target, model)
            except CadError as err:
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"design script intent {item.id} ({item.kind}): target {target!r} selects nothing ({err.msg})",
                    "name parts, tags or selectors of the returned model in intent(...)",
                    allowed=parts if len(parts) > 1 else None,
                ) from err


def _previous(ws: Any, name: str) -> Any:
    """The latest saved version of `name` (the previous output of this script), or None. It only passes its face
    names on; as a dependency it would make every repeat a new run, because the run itself replaces it."""
    from cad_for_ai.core.reads import recording

    try:
        with recording(None):
            return ws.load(ws.resolve(name))
    except CadError:
        return None
