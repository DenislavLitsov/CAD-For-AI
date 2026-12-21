"""Scaffolds of section 7.7: `cadforai plugin new NAME --kind K [--implements OP] [--package]` and `plugin pack`.

Kinds (templates in cad_for_ai/templates/): calc, measure, check, build (produces a mesh), format (a reader and a
writer), tool (a ToolAdapter, its data file for exit codes and quirks, and an op that runs it), rules (a rule pack
for check.rules) and composite (a pipeline file with an op: header). Every generated op file comes with a test file;
both pass `cadforai plugin test` unchanged, and the plugin loader skips the test_*.py files.

Workspace mode (the default) writes into the workspace: cadforai_plugins/<plugin>.py and test_<plugin>.py (rule
packs go to cadforai_profiles/rules/<plugin>.json, composite ops to cadforai_plugins/<plugin>.cadforai.json).
--package writes a distribution cadforai-<plugin>/ (pyproject with the entry point, MIT licence, `[test]` extra
of cad-for-ai[plugin-dev], src/cadforai_<plugin>/, tests/, a three-OS CI workflow, AGENTS.md, README.md).
--implements OP generates a provider x.<plugin>.<op> of a reserved contract with the interface's signature,
metrics and acceptance cases (the test file holds them, pre-filled), and a body to write.

NAME is x.<plugin>.<op>, x.<plugin> (the op name then comes from the interface or the kind) or <plugin>.
"""

from __future__ import annotations

import datetime
import inspect
import json
import keyword
import re
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cad_for_ai.core.errors import CadError, register_error

__all__ = [
    "KINDS",
    "PluginName",
    "new_plugin",
    "pack",
    "parse_name",
    "render",
    "template_dir",
]

register_error(
    "E_SCAFFOLD_EXISTS",
    exit=2,
    fix="pass --force to overwrite, or choose another plugin name",
    doc="the scaffold would overwrite existing files",
)

KINDS: tuple[str, ...] = ("calc", "measure", "check", "build", "format", "tool", "rules", "composite")
_DEFAULT_OP = {
    "calc": "calc",
    "measure": "measure",
    "check": "check",
    "build": "build",
    "format": "",
    "tool": "run",
    "rules": "",
    "composite": "summary",
}
_DOMAIN = {
    "calc": "Analytic calculators",
    "measure": "Measurement",
    "check": "Manufacturing checks",
    "build": "Meshes, surfaces, repair, assets",
    "format": "File exchange",
    "tool": "plugins",
    "rules": "Manufacturing checks",
    "composite": "Measurement",
}
_SUMMARY = {
    "calc": "An analytic calculator op.",
    "measure": "A measurement op.",
    "check": "A manufacturing check op.",
    "build": "A model-building op.",
    "format": "A file format reader and writer.",
    "tool": "An op that runs an external program.",
    "rules": "A rule pack of shop limits.",
    "composite": "A composite op built from other ops.",
}
_TEMPLATES = {  # kind -> (op file template, test template)
    "calc": ("op_calc.py.tmpl", "test_op_calc.py.tmpl"),
    "measure": ("op_measure.py.tmpl", "test_op_measure.py.tmpl"),
    "check": ("op_check.py.tmpl", "test_op_check.py.tmpl"),
    "build": ("op_build.py.tmpl", "test_op_build.py.tmpl"),
    "format": ("op_format.py.tmpl", "test_op_format.py.tmpl"),
    "tool": ("tool_adapter.py.tmpl", "test_tool_adapter.py.tmpl"),
    "rules": ("rules.json.tmpl", ""),
    "composite": ("composite.cadforai.json.tmpl", "test_composite.py.tmpl"),
}
_SEG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_RESERVED_PLUGINS = ("coretest",)


def template_dir() -> Path:
    """cad_for_ai/templates (shipped in the wheel)."""
    return Path(__file__).resolve().parent.parent / "templates"


def render(name: str, values: Mapping[str, Any]) -> str:
    """Fill template `name` (string.Template: ${var}, $$ for a literal $); a missing value raises KeyError."""
    text = (template_dir() / name).read_text(encoding="utf-8")
    return string.Template(text).substitute({k: str(v) for k, v in values.items()})


@dataclass(frozen=True)
class PluginName:
    """A parsed NAME: plugin segment and op segment (empty for kinds without an op: format, rules)."""

    plugin: str
    op: str

    @property
    def full(self) -> str:
        """x.<plugin>.<op>."""
        return f"x.{self.plugin}.{self.op}" if self.op else f"x.{self.plugin}"


def _bad_name(name: str, why: str) -> CadError:
    return CadError(
        "E_PARAM_TYPE",
        f"plugin name {name!r}: {why}",
        "use x.<plugin>.<op> with lower-case segments, e.g. x.belt.length (replace <you> with your plugin name)",
        param="name",
    )


def parse_name(name: str, *, kind: str = "calc", implements: str | None = None) -> PluginName:
    """x.<plugin>.<op> | x.<plugin> | <plugin>.<op> | <plugin> -> PluginName; the op defaults to the interface's
    op name (--implements) or the kind's default (calc, measure, check, build, run, summary)."""
    text = str(name).strip()
    parts = text.split(".")
    if parts and parts[0] == "x":
        parts = parts[1:]
    if not parts or len(parts) > 2 or not parts[0]:
        raise _bad_name(text, "expected x.<plugin>.<op> or x.<plugin>")
    for seg in parts:
        if not _SEG_RE.match(seg) or keyword.iskeyword(seg):
            raise _bad_name(text, f"segment {seg!r} must match [a-z][a-z0-9_]* and not be a Python keyword")
    plugin = parts[0]
    if plugin in _RESERVED_PLUGINS:
        raise _bad_name(text, f"{plugin!r} is reserved for the core's test ops")
    if len(parts) == 2:
        op = parts[1]
    elif implements:
        op = implements.split(".")[-1]
    else:
        op = _DEFAULT_OP.get(kind, "")
    if kind in ("format", "rules") and not implements:
        op = ""
    return PluginName(plugin, op)


def _values(pn: PluginName, kind: str, *, module: str) -> dict[str, Any]:
    func = pn.op or pn.plugin
    if keyword.iskeyword(func):
        func += "_op"
    return {
        "plugin": pn.plugin,
        "Plugin": "".join(w.capitalize() for w in pn.plugin.split("_")),
        "PLUGIN": pn.plugin.upper(),
        "op": pn.op,
        "op_name": pn.full,
        "func": func,
        "module": module,
        "ext": pn.plugin,
        "kind": kind,
        "domain": _DOMAIN.get(kind, "plugins"),
        "summary": _SUMMARY.get(kind, "A CAD_For_AI plugin."),
        "year": datetime.date.today().year,
        "dist": f"cadforai-{pn.plugin.replace('_', '-')}",
        "package": f"cadforai_{pn.plugin}",
        "namespace": f"x.{pn.plugin}",
        "keyword": kind,
    }


def _write(files: Mapping[Path, str], *, force: bool) -> list[Path]:
    existing = [p for p in files if p.exists()]
    if existing and not force:
        shown = ", ".join(p.name for p in existing[:3])
        raise CadError(
            "E_SCAFFOLD_EXISTS",
            f"{len(existing)} file(s) exist already: {shown}",
            "pass --force to overwrite them, or choose another plugin name",
            param="name",
        )
    written = []
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written


# ---------------------------------------------------------------------------------------------------------------
# --implements


def _annotation_text(annotation: Any) -> str:
    if isinstance(annotation, str):
        return annotation
    # A provider need not enable postponed annotations. Preserve the
    # toolkit's unit and reference aliases when Python has resolved them.
    from cad_for_ai.core import types

    for key in types.__all__:
        if annotation is getattr(types, key):
            return key
    return inspect.formatannotation(annotation)


def _names_in(annotation: str) -> set[str]:
    bare = re.sub(r"'[^']*'|\"[^\"]*\"", "", annotation)
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", bare))


def _literal(value: Any) -> str:
    """A Python literal with double-quoted strings (the style of the generated files)."""
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{_literal(k)}: {_literal(v)}" for k, v in value.items()) + "}"
    if isinstance(value, tuple):
        inner = ", ".join(_literal(v) for v in value)
        return f"({inner},)" if len(value) == 1 else f"({inner})"
    if isinstance(value, list):
        return "[" + ", ".join(_literal(v) for v in value) + "]"
    return repr(value)


def _metric_text(key: str, metric: Any) -> str:
    extra = ""
    if metric.shape != "scalar":
        extra += f", shape={_literal(metric.shape)}"
    if metric.priority != 1:
        extra += f", priority={metric.priority}"
    return f"        {_literal(key)}: Metric({_literal(metric.unit)}, {_literal(metric.doc)}{extra}),"


def _implements_texts(pn: PluginName, interface_name: str) -> tuple[str, str, str]:
    """(op module, test module, domain) of a provider of `interface_name`."""
    from cad_for_ai.core.op import acceptance
    from cad_for_ai.plugins.contract import spec_of

    try:
        iface = spec_of(interface_name)
    except CadError as exc:
        if exc.code not in ("E_OP_UNKNOWN", "E_OP_VERSION"):
            raise
        raise CadError(
            "E_OP_UNKNOWN",
            f"no reserved contract named {interface_name!r}",
            "list them with: cadforai ops --planned",
            param="implements",
            did_you_mean=exc.did_you_mean,
        ) from None
    if iface.stability != "planned":
        raise CadError(
            "E_PARAM_RANGE",
            f"{interface_name} is an op, not a reserved contract (@interface)",
            "pass the name of a reserved contract listed by cadforai ops --planned",
            param="implements",
        )
    cases = acceptance(interface_name)
    import cad_for_ai.plugin as plugin_api

    exports = set(plugin_api.__all__)
    sig = inspect.signature(iface.func)
    params = [p for p in sig.parameters.values() if p.name != "ctx"]
    from_plugin = {"CadError", "Ctx", "Metric", "Result", "op"}
    from_typing: set[str] = set()
    lines = []
    for p in params:
        ann = _annotation_text(p.annotation)
        for ident in _names_in(ann):
            if ident in exports:
                from_plugin.add(ident)
            elif ident in ("Annotated", "Literal", "Any", "Optional", "Union"):
                from_typing.add(ident)
        default = "" if p.default is inspect.Parameter.empty else f" = {_literal(p.default)}"
        lines.append(f"{p.name}: {ann}{default}")
    func = pn.op if not keyword.iskeyword(pn.op) else pn.op + "_op"
    hints = []
    for p in params:
        idents = _names_in(_annotation_text(p.annotation))
        if "FileIn" in idents:
            hints.append(f"    # {p.name}: a file the caller names; open it with ctx.workspace.file_path({p.name})\n")
        if "FileOut" in idents:
            hints.append(
                f"    # {p.name}: the file to write; write it at ctx.workspace.path_in({p.name}) (inside the workspace)\n"
                f'    # and return Result(..., files={{"out": {p.name}}})\n'
            )
    examples = []
    for case in cases:
        expect = {
            path: (value, float(f"{abs(rel * value):.6g}") if isinstance(value, (int, float)) and value else rel)
            for path, (value, rel) in case.expect.items()
        }
        examples.append({"params": dict(case.params), "expect": expect})
    doc_lines = inspect.cleandoc(iface.doc or iface.summary).splitlines()
    doc_block = '    """' + doc_lines[0]
    if len(doc_lines) > 1:
        rest = [("    " + line) if line.strip() else "" for line in doc_lines[1:]]
        doc_block += "\n" + "\n".join(rest) + '\n    """\n'
    else:
        doc_block += '"""\n'
    produces = f'\n    produces="{iface.produces}",' if iface.produces else ""
    typing_line = f"from typing import {', '.join(sorted(from_typing))}\n\n" if from_typing else ""
    signature = "\n" + "".join(f"    {line},\n" for line in ["ctx: Ctx", *lines])
    module = (
        f'"""{pn.full}: provider of the reserved contract {interface_name} (generated by\n'
        f"`cadforai plugin new x.{pn.plugin} --implements {interface_name}`; write the body).\n"
        '"""\n\n'
        "from __future__ import annotations\n\n"
        f"{typing_line}"
        f"from cad_for_ai.plugin import {', '.join(sorted(from_plugin))}\n\n\n"
        "@op(\n"
        f'    "{pn.full}",\n'
        '    version="0.1.0",\n'
        f'    implements="{interface_name}",{produces}\n'
        '    stability="experimental",\n'
        "    returns={\n" + "\n".join(_metric_text(k, m) for k, m in iface.returns.items()) + "\n    },\n"
        "    examples=[\n" + "".join(f"        {_literal(ex)},\n" for ex in examples) + "    ],\n"
        ")\n"
        f"def {func}({signature}) -> Result:\n"
        f"{doc_block}"
        f"{''.join(hints)}"
        "    raise CadError(\n"
        '        "E_NOT_IMPLEMENTED",\n'
        f'        "{pn.full}: the body of this provider of {interface_name} is not written yet",\n'
        f'        "write {func}() so that the acceptance cases in test_{pn.plugin}.py pass",\n'
        "    )\n"
    )
    test = _implements_test(pn, interface_name, cases)
    return module, test, iface.domain


def _implements_test(pn: PluginName, interface_name: str, cases: Sequence[Any]) -> str:
    from cad_for_ai.plugins.contract import case_files_dir

    files = {p.name for p in case_files_dir().glob("*") if p.is_file()}
    needs_files = any(isinstance(v, str) and v in files for c in cases for v in _flat(c.params))
    out = [
        f'"""Acceptance tests of {pn.full}, the provider of {interface_name}: the interface\'s cases, pre-filled',
        '(generated; the plugin loader skips test_*.py files)."""',
        "",
        "from __future__ import annotations",
        "",
        "from typing import Any",
        "",
        "from cad_for_ai.plugins.contract import case_close, "
        + ("copy_case_files, " if needs_files else "")
        + "resolve_path",
        "from cad_for_ai.testing import call",
        "",
    ]
    for i, case in enumerate(cases, 1):
        derivation = str(case.derivation).replace('"""', "'''")
        out += [
            "",
            f"def test_case_{i}(ws: Any) -> None:",
            f'    """{interface_name} case {i}: {derivation}."""',
        ]
        if needs_files:
            out.append("    copy_case_files(ws.root)")
        out.append(f"    params = {_literal(dict(case.params))}")
        out.append(f"    res = call({_literal(pn.full)}, **params)")
        for path, (value, rel) in case.expect.items():
            out.append(f"    assert case_close(resolve_path(res.data, {_literal(path)}), {value!r}, {rel!r})")
    return "\n".join(out) + "\n"


def _flat(value: Any) -> list[Any]:
    if isinstance(value, Mapping):
        return [x for v in value.values() for x in _flat(v)]
    if isinstance(value, (list, tuple)):
        return [x for v in value for x in _flat(v)]
    return [value]


# ---------------------------------------------------------------------------------------------------------------
# workspace mode and packages


def _kind_files(pn: PluginName, kind: str, *, module: str) -> tuple[dict[str, str], str]:
    """{relative file name: text} of the plugin's own files (op module or data file, test, tool data) and the
    domain, without placement."""
    values = _values(pn, kind, module=module)
    op_tmpl, test_tmpl = _TEMPLATES[kind]
    files: dict[str, str] = {}
    if kind == "rules":
        files[f"{pn.plugin}.json"] = render(op_tmpl, values)
    elif kind == "composite":
        files[f"{pn.plugin}.cadforai.json"] = render(op_tmpl, values)
        files[f"test_{pn.plugin}.py"] = render(test_tmpl, values)
    else:
        files[f"{module}.py"] = render(op_tmpl, values)
        files[f"test_{pn.plugin}.py"] = render(test_tmpl, values)
        if kind == "tool":
            files[f"{module}_tool.json"] = render("tool_data.json.tmpl", values)
    return files, str(values["domain"])


def new_plugin(
    name: str,
    *,
    kind: str = "calc",
    implements: str | None = None,
    package: bool = False,
    dest: str | Path | None = None,
    force: bool = False,
) -> list[Path]:
    """Write a plugin scaffold and return the files written (see the module docstring). `dest`: the workspace root
    (workspace mode; default the current workspace) or the directory that receives cadforai-<plugin>/ (--package;
    default the current directory). Existing files raise E_SCAFFOLD_EXISTS unless `force`."""
    if kind not in KINDS:
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown kind {kind!r}",
            f"use one of: {', '.join(KINDS)}",
            param="kind",
            allowed=KINDS,
        )
    pn = parse_name(name, kind=kind, implements=implements)
    module = pn.plugin
    if implements:
        op_text, test_text, domain = _implements_texts(pn, implements)
        own = {f"{module}.py": op_text, f"test_{pn.plugin}.py": test_text}
        kind_used = "implements"
    else:
        own, domain = _kind_files(pn, kind, module=module)
        kind_used = kind
    if package:
        return _write_package(pn, kind_used, own, domain, dest=dest, force=force, implements=implements)
    root = _workspace_root(dest)
    files: dict[Path, str] = {}
    for rel, text in own.items():
        if kind_used == "rules":
            files[root / "cadforai_profiles" / "rules" / rel] = text
        else:
            files[root / "cadforai_plugins" / rel] = text
    return _write(files, force=force)


def _workspace_root(dest: str | Path | None) -> Path:
    if dest is not None:
        return Path(dest)
    from cad_for_ai.core.workspace import Workspace

    return Path(Workspace.find().root)


def _ops_in_source(text: str) -> list[tuple[str, str | None]]:
    """[(op name, implemented interface or None)] of the @op decorators in a plugin module's source (literal
    names only; nothing is imported)."""
    import ast

    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    found: list[tuple[str, str | None]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        first = node.args[0]
        if name != "op" or not isinstance(first, ast.Constant) or not isinstance(first.value, str):
            continue
        implements = next(
            (
                kw.value.value
                for kw in node.keywords
                if kw.arg == "implements" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)
            ),
            None,
        )
        found.append((first.value, implements))
    return sorted(set(found), key=lambda item: found.index(item))


def _use_texts(pn: PluginName, ops: Sequence[str]) -> dict[str, str]:
    """README values: the ops line, the CLI lines and the Python call of the package's first op (or, for a
    package without ops, of what its extensions serve)."""
    if ops:
        first = ops[0]
        shown = ", ".join(f"`{o}`" for o in ops[:8]) + (f" and {len(ops) - 8} more" if len(ops) > 8 else "")
        return {
            "ops_line": f"Ops: {shown}.",
            "use_lines": f"cadforai describe {first}\ncadforai {first} k=v",
            "python_call": f'cad.call("{first}", ...)',
        }
    return {
        "ops_line": "No ops of its own: it registers extensions (readers, writers, units, ...) that built-in ops use.",
        "use_lines": "cadforai plugin ls",
        "python_call": "cad.call(...)",
    }


def _package_texts(
    pn: PluginName,
    kind: str,
    own: Mapping[str, str],
    domain: str,
    *,
    implements: str | None,
    ops: Sequence[str] | None = None,
    generated_by: str = "cadforai plugin new --package",
) -> dict[str, str]:
    """{path relative to the package dir: text} of a distribution around the plugin's own files. `ops`: the op
    names the package registers (default: the scaffold's op)."""
    values = _values(pn, kind, module=pn.plugin)
    if implements:
        values["keyword"] = implements
        values["summary"] = f"A provider of the reserved contract {implements}."
    elif kind == "pack":  # a packed plugin's kind is unknown: its domain says what it is for
        values["keyword"] = domain.lower()
    pkg = str(values["package"])
    modules: list[str] = []
    data = False
    out: dict[str, str] = {}
    for rel, text in own.items():
        if rel.startswith("test_"):
            out[f"tests/{rel}"] = text
        elif rel.endswith(".cadforai.json"):
            out[f"src/{pkg}/ops/{rel}"] = text
            data = True
        elif kind == "rules" and rel.endswith(".json"):
            out[f"src/{pkg}/rules/{rel}"] = text
            data = True
        elif rel.endswith(".py"):
            out[f"src/{pkg}/{rel}"] = text
            modules.append(f"{pkg}.{rel[:-3]}")
        else:
            out[f"src/{pkg}/{rel}"] = text
    names = list(ops) if ops is not None else ([pn.full] if pn.op else [])
    provider = names[0] if names else pn.full
    values.update(
        {
            "domain": domain,
            "modules": "".join(f'"{m}", ' for m in modules).rstrip(" ") if modules else "",
            "data": f'"{pkg}",' if data else "",
            "generated_by": generated_by,
            "implements_note": f"; `{provider}` implements the reserved contract `{implements}`" if implements else "",
            **_use_texts(pn, names),
        }
    )
    out["pyproject.toml"] = render("plugin_pyproject.toml.tmpl", values)
    out[f"src/{pkg}/__init__.py"] = render("plugin_init.py.tmpl", values)
    out["README.md"] = render("plugin_README.md.tmpl", values)
    out["AGENTS.md"] = render("plugin_AGENTS.md.tmpl", values)
    out["LICENSE"] = render("plugin_LICENSE.tmpl", values)
    out[".github/workflows/ci.yml"] = render("plugin_ci.yml.tmpl", values)
    return out


def _write_package(
    pn: PluginName,
    kind: str,
    own: Mapping[str, str],
    domain: str,
    *,
    dest: str | Path | None,
    force: bool,
    implements: str | None,
) -> list[Path]:
    base = Path(dest) if dest is not None else Path.cwd()
    root = base / f"cadforai-{pn.plugin.replace('_', '-')}"
    texts = _package_texts(pn, kind, own, domain, implements=implements)
    return _write({root / rel: text for rel, text in texts.items()}, force=force)


def pack(source: str | Path, *, dest: str | Path | None = None, force: bool = False) -> list[Path]:
    """Turn a workspace plugin (cadforai_plugins/<plugin>.py, or a directory holding exactly one plugin file)
    into a distribution cadforai-<plugin>/ under `dest` (default the current directory): the module, its test
    file and its tool data file are copied unchanged; the op names (x.<plugin>.*) stay the same."""
    src = Path(source)
    if src.is_dir():
        found = [
            p for p in sorted(src.glob("*.py")) if not p.name.startswith(("test_", "_")) and p.name != "conftest.py"
        ]
        if len(found) != 1:
            raise CadError(
                "E_PARAM_RANGE",
                f"{src.name} holds {len(found)} plugin files",
                "pass the plugin file itself: cadforai plugin pack cadforai_plugins/<plugin>.py",
                param="dir",
            )
        src = found[0]
    if not src.is_file() or src.suffix != ".py":
        raise CadError(
            "E_MODEL_LOAD",
            f"{src.as_posix()} is not a plugin file",
            "pass a workspace plugin file such as cadforai_plugins/belt.py",
            param="dir",
        )
    pn = PluginName(src.stem, "")
    if not _SEG_RE.match(pn.plugin):
        raise _bad_name(src.stem, "plugin file names match [a-z][a-z0-9_]*")
    own: dict[str, str] = {src.name: src.read_text(encoding="utf-8")}
    test = src.with_name(f"test_{src.stem}.py")
    if test.is_file():
        own[test.name] = test.read_text(encoding="utf-8")
    data = src.with_name(f"{src.stem}_tool.json")
    if data.is_file():
        own[data.name] = data.read_text(encoding="utf-8")
    domain = _domain_of(own[src.name])
    found = _ops_in_source(own[src.name])
    implements = next((iface for _, iface in found if iface), None)
    root = (Path(dest) if dest is not None else Path.cwd()) / f"cadforai-{pn.plugin.replace('_', '-')}"
    texts = _package_texts(
        pn,
        "pack",
        own,
        domain,
        implements=implements,
        ops=[name for name, _ in found],
        generated_by="cadforai plugin pack",
    )
    written = _write({root / rel: text for rel, text in texts.items()}, force=force)
    return written


def _domain_of(source: str) -> str:
    match = re.search(r"domain=\"([^\"]+)\"", source)
    return match.group(1) if match else "plugins"


def describe_files(paths: Sequence[Path], root: Path | None = None) -> list[str]:
    """Written paths as POSIX strings, relative to `root` when they are below it."""
    out = []
    for p in paths:
        if root is not None:
            try:
                out.append(p.resolve().relative_to(Path(root).resolve()).as_posix())
                continue
            except ValueError:
                pass
        out.append(p.as_posix())
    return out
