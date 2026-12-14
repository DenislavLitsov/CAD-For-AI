"""Reading pipeline, composite, regression and rule files: JSON always, YAML with the yaml extra (section 5.2).

Duplicate keys (two steps with one id) are reported, never silently merged: JSON through object_pairs_hook, YAML
through a SafeLoader subclass. `pipeline` values of design.run, design.sweep and design.search are a file of the
workspace (*.cadforai.json|yaml|yml), or the pipeline itself: an object (a mapping), or JSON text starting with "{".
`check_var_names` rejects caller vars (design.run vars / --set, design.sweep grid keys) that the pipeline neither
declares nor reads.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = [
    "check_var_names",
    "is_yaml",
    "load_pipeline",
    "load_plugins_of",
    "locate",
    "parse_json",
    "parse_yaml",
    "read_document",
    "read_pipeline",
]

_YAML_SUFFIXES = (".yaml", ".yml")


def is_yaml(path: Path | str) -> bool:
    """True for *.yaml and *.yml files."""
    return str(path).lower().endswith(_YAML_SUFFIXES)


class _Duplicates(list):  # type: ignore[type-arg]
    pass


def parse_json(text: str, source: str = "") -> tuple[Any, list[str]]:
    """(document, problems): syntax errors and duplicate keys are problems, never exceptions."""
    dups = _Duplicates()

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in items:
            if key in out:
                dups.append(key)
            out[key] = value
        return out

    try:
        data = json.loads(text, object_pairs_hook=pairs)
    except json.JSONDecodeError as exc:
        where = f"{source}: " if source else ""
        return None, [f"{where}not valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}"]
    return data, [f"duplicate key {k!r}" for k in dict.fromkeys(dups)]


def parse_yaml(text: str, source: str = "") -> tuple[Any, list[str]]:
    """(document, problems) of YAML text (safe loader; duplicate keys reported); needs the yaml extra."""
    try:
        import yaml
    except ImportError as exc:
        raise CadError(
            "E_DEP_MISSING",
            f"{source or 'the file'} is YAML, which needs the yaml extra",
            'pip install "cad-for-ai[yaml]", or write the file as JSON',
        ) from exc
    dups: list[str] = []

    class Loader(yaml.SafeLoader):
        pass

    def construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
        out: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in out:
                dups.append(str(key))
            out[key] = loader.construct_object(value_node, deep=deep)
        return out

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    try:
        data = yaml.load(text, Loader=Loader)  # a SafeLoader subclass
    except yaml.YAMLError as exc:
        where = f"{source}: " if source else ""
        mark = getattr(exc, "problem_mark", None)
        pos = f" at line {mark.line + 1} column {mark.column + 1}" if mark is not None else ""
        return None, [f"{where}not valid YAML{pos}: {getattr(exc, 'problem', None) or exc}"]
    return data, [f"duplicate key {k!r}" for k in dict.fromkeys(dups)]


def read_document(path: Path, source: str = "") -> tuple[Any, list[str]]:
    """Read a JSON or YAML file (by its suffix): (document, problems)."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"cannot read {source or path.name}: {exc.strerror or exc}",
            "pass a file of the workspace",
        ) from exc
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, [f"{source or path.name}: not UTF-8 text"]
    if is_yaml(path):
        return parse_yaml(text, source or path.name)
    return parse_json(text, source or path.name)


def locate(ws: Any, ref: str) -> Path:
    """A file of the workspace (confined by Workspace.path_in); E_REF_NOT_FOUND when it does not exist."""
    path = ws.path_in(ref)
    if not path.is_file():
        import difflib

        known = sorted(p.name for p in Path(ws.root).glob("*.cadforai.*"))
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no pipeline file {ref}",
            "pass a *.cadforai.json|yaml file of the workspace, or the pipeline as JSON text",
            param="pipeline",
            allowed=known[:20] or None,
            did_you_mean=difflib.get_close_matches(Path(ref).name, known, n=3, cutoff=0.6),
        )
    return path


def read_pipeline(ws: Any, pipeline: str | Mapping[str, Any]) -> tuple[Mapping[str, Any] | Any, list[str], str]:
    """(document, problems, source) of a `pipeline` value: a mapping (the document itself), JSON text starting with
    "{", else a workspace file (source "file:<workspace-relative path>")."""
    if isinstance(pipeline, Mapping):
        return dict(pipeline), [], "inline"
    text = pipeline.strip()
    if text.startswith("{"):
        data, problems = parse_json(text, "pipeline")
        return data, problems, "inline"
    path = locate(ws, pipeline)
    data, problems = read_document(path, ws.rel(path))
    return data, problems, f"file:{ws.rel(path)}"


def load_pipeline(ctx: Any, pipeline: str | Mapping[str, Any] | None, steps: dict | None, extra_vars: Any = ()) -> Any:
    """The validated Pipeline of a file, an object or JSON text (`pipeline`) or of inline `steps`;
    E_PIPELINE_INVALID."""
    import hashlib

    from cad_for_ai.pipeline.validate import build_pipeline

    defaults = dict(getattr(ctx.settings, "defaults", {}) or {})
    if pipeline is None and steps is None:
        raise CadError(
            "E_PARAM_MISSING",
            "design.run needs a pipeline file (pipeline=) or inline steps (steps=)",
            "pass pipeline=<file>.cadforai.json or steps={id: {op, with}}",
            param="pipeline",
        )
    if steps is not None:
        text = json.dumps(steps, sort_keys=True, separators=(",", ":"), default=str)
        name = "inline-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        raw = {"cadforai": 1, "name": name, "steps": steps}
        return build_pipeline(raw, source="inline", name=name, extra_vars=extra_vars, config_defaults=defaults)
    assert pipeline is not None
    raw, problems, source = read_pipeline(ctx.workspace, pipeline)
    return build_pipeline(raw, source=source, problems=problems, extra_vars=extra_vars, config_defaults=defaults)


def check_var_names(pipeline: Any, names: Any, param: str) -> None:
    """E_PARAM_RANGE for a caller var (design.run vars, design.sweep grid keys) that the pipeline neither declares
    (vars, matrix) nor reads ($vars.<name>, vars.<name> in expressions): a misspelt var would run the defaults."""
    import difflib

    known = set(pipeline.vars) | set(pipeline.matrix or {}) | set(pipeline.var_reads)
    unknown = [str(n) for n in names if str(n) not in known]
    if not unknown:
        return
    close = difflib.get_close_matches(unknown[0], sorted(known), n=3, cutoff=0.6)
    raise CadError(
        "E_PARAM_RANGE",
        f"{param}: pipeline {pipeline.name} has no var {unknown[0]!r}"
        + (f" (and {len(unknown) - 1} more unknown)" if len(unknown) > 1 else ""),
        f"rename it to {close[0]}" if len(close) == 1 else "pass vars the pipeline declares or reads",
        param=param,
        allowed=sorted(known)[:30],
        did_you_mean=close,
    )


def load_plugins_of(ctx: Any, pipeline: Any) -> None:
    """Load a pipeline's plugins: list (workspace-relative files) into this process. Where plugin files are off
    (settings.allow_plugins false, e.g. CADFORAI_ALLOW_PLUGINS=0 on an HTTP server) the list is refused with
    E_SCRIPTS_DISABLED before any file is imported (the loader would skip the files, and their ops would then be
    unknown)."""
    if not pipeline.plugins:
        return
    from cad_for_ai.plugins.loader import files_allowed, load_plugins

    if not files_allowed() or not bool(getattr(ctx.settings, "allow_plugins", True)):
        listed = ", ".join(str(p) for p in pipeline.plugins)[:80]
        raise CadError(
            "E_SCRIPTS_DISABLED",
            f"the pipeline lists plugins: ({listed}), but plugin files are off here (settings.allow_plugins)",
            "drop plugins: from the pipeline, or allow plugin files (allow_plugins in cadforai.json; a server needs "
            "--allow-plugins)",
            param="pipeline",
        )
    for rec in load_plugins(extra_paths=[str(ctx.workspace.path_in(p)) for p in pipeline.plugins]):
        if rec.status != "ok" and not rec.origin.startswith("dist:"):
            raise CadError(
                "E_PLUGIN",
                f"pipeline plugin {rec.name} did not load: {rec.error or rec.status}",
                "fix the plugin file listed in plugins:",
                log=rec.log,
            )
