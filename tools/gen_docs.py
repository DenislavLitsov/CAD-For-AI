"""Build the public operation guide, client catalog, documentation index and file schemas.

Only built-ins and public user guides enter this output. No workspace plugins or local results are loaded.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from build_site import RAW, check_text, navigation, page_paths, read_public, topic_map
from record_examples import ROOT, SNAPSHOT, verify_record

from cad_for_ai.core import errors, schemas
from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import Registry, plain_json, use_registry

BASE = "https://github.com/DenislavLitsov/CAD-For-AI/blob/main"
START = [
    "# CAD_For_AI",
    "",
    "> Local CAD toolkit and MCP server for AI agents. Build parametric parts, inspect STEP or STL, check manufacturing limits and measure moving assemblies through Python, CLI or MCP.",
    "",
    "## Start here",
    "",
    f"- [Documentation overview]({RAW}/docs/index.md) — task map and local documentation build",
    f"- [Agent guide]({RAW}/docs/agent-guide.md) — tool selection, units, errors and verification",
    f"- [Quickstart]({RAW}/docs/quickstart.md) — build a part, export STL and measure the reopened file",
    f"- [3D printing over MCP]({RAW}/docs/agent-guide.md#export-stl-slice-and-check-g-code-over-mcp) — export STL or 3MF, slice with OrcaSlicer or PrusaSlicer and check G-code against CAD",
    f"- [Work with a person in the local viewer]({RAW}/docs/domains/viewer-follow.md) — read signed selections and notes, or point out a face or finding with viewer.focus",
    f"- [Interactive viewer]({RAW}/docs/viewer.md) — view geometry and work with an agent",
    f"- [Connect an AI client]({RAW}/docs/connect.md) — test the local MCP server, generate settings and verify client activity",
    f"- [Repository instructions]({RAW}/AGENTS.md) — use and extend the package",
    f"- [Agent skill]({RAW}/skills/cad-for-ai/SKILL.md) — optional project instructions",
    f"- [Operation catalog]({RAW}/docs/reference/catalog.json) — JSON names, status, keywords and interfaces",
    f"- [Offline topics]({RAW}/docs/reference/topics.json) — CLI and MCP topic names mapped to Markdown files",
    f"- [Capabilities]({RAW}/docs/capabilities.md) — domains and implemented operations",
    f"- [Validation]({RAW}/docs/validation.md) — recorded example checks",
    f"- [Agent benchmark]({RAW}/docs/benchmark.md) — search, response sizes and 38 results checked against independent calculations",
    f"- [Errors]({RAW}/docs/errors.md) — codes, exit status and recovery",
]


def encode(data: Any) -> str:
    return json.dumps(plain_json(data), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def page(desc, spec, record: dict | None) -> str:
    name = desc.name
    planned = desc.stability == "planned"
    status = (
        "Reserved interface. A provider is required before this operation can run."
        if planned
        else desc.stability.title()
    )
    lines = [f"# {name}", "", desc.summary, "", f"**{status}** · version {desc.version}", ""]
    if spec.requires:
        lines.extend(["Requires " + ", ".join(f"`{req}`" for req in spec.requires) + ".", ""])
    if spec.accepts or spec.produces:
        lines.extend(
            [
                "Accepted model kinds include " + ", ".join(spec.accepts) + "."
                if spec.accepts
                else "Creates geometry from input parameters.",
                f"Output model kind is `{spec.produces}`."
                if spec.produces
                else "Read the measurements and findings in the result.",
                "",
            ]
        )
    lines.extend(["## Inputs", "", "| Parameter | Type and units | Default | Meaning |", "| --- | --- | --- | --- |"])
    for p in desc.params:
        default = "required" if p.required else f"`{cell(json.dumps(plain_json(p.default), default=str))}`"
        lines.append(f"| `{p.name}` | `{cell(p.type)}` | {default} | {cell(p.doc)} |")
    for key in ("feature", "save_as"):
        if key in desc.schema["properties"] and key not in [p.name for p in desc.params]:
            lines.append(f"| `{key}` | string | automatic | {cell(desc.schema['properties'][key]['description'])} |")
    if not desc.schema["properties"]:
        lines = lines[:-2] + ["No parameters required."]
    lines.append("")
    for group in spec.exclusive:
        lines.extend(["Choose at most one of " + ", ".join(f"`{key}`" for key in group) + ".", ""])
    if desc.returns:
        lines.extend(["## Results", "", "| Metric | Unit | Shape | Meaning |", "| --- | --- | --- | --- |"])
        lines.extend(f"| `{key}` | {val.unit} | {val.shape} | {cell(val.doc)} |" for key, val in desc.returns.items())
        lines.append("")
    if desc.notes:
        lines.extend(["## Interpretation", "", desc.notes, ""])
    if desc.errors or desc.findings:
        lines.extend(
            [
                "[Diagnostics](../errors.md) include "
                + ", ".join(f"`{key}`" for key in (*desc.errors, *desc.findings))
                + ".",
                "",
            ]
        )
    if planned:
        lines.extend(
            [
                "## Acceptance cases",
                "",
                "Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.",
                "",
            ]
        )
        for case in acceptance(name):
            lines.extend(
                [case.derivation, "", "```json", encode({"params": case.params, "expect": case.expect}), "```", ""]
            )
    else:
        for i, example in enumerate(desc.examples, 1):
            lines.extend([f"## Example {i}", ""])
            if example.note:
                lines.extend([example.note, ""])
            if i == 1 and record and record.get("setup"):
                lines.extend([record["setup"], ""])
            if example.setup:
                lines.extend(
                    [
                        (
                            "Start in a fresh temporary workspace. Run each setup call below with `cad_call` "
                            "in order. Check `ok` and wait for any job to finish before continuing."
                        ),
                        "",
                    ]
                )
                for step in example.setup:
                    lines.extend(["```json", encode(step), "```", ""])
                for key, number in example.result_from.items():
                    lines.extend(
                        [f"Replace the example value for `{key}` with the `id` returned by setup call {number}.", ""]
                    )
            lines.extend(
                [
                    f"Pass this object to the MCP tool `cad_call`. For `cadforai {name} --json -` send just `params` on stdin.",
                    "",
                    "```json",
                    encode({"op": name, "params": example.params}),
                    "```",
                    "",
                ]
            )
            if i == 1 and record:
                lines.extend(
                    [
                        "Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.",
                        "",
                        "```json",
                        encode(record["envelope"]),
                        "```",
                        "",
                    ]
                )
            if example.expect:
                lines.extend(["| Expected metric | Value | Absolute tolerance |", "| --- | --- | --- |"])
                lines.extend(f"| `{cell(k)}` | {cell(v)} | {tol} |" for k, (v, tol) in example.expect.items())
                lines.append("")
    if desc.validated_by:
        lines.extend(["## Verification", ""])
        for node in desc.validated_by:
            lines.append(f"- [`{node}`]({BASE}/{node.split('::')[0]})")
        lines.append("")
    related = "../plugins/wanted.md" if planned else f"../capabilities.md#{name.split('.')[0]}"
    lines.extend(
        [
            f"[Related operations]({related}) · [Agent guide](../agent-guide.md) · `cadforai describe {name} --format json`"
        ]
    )
    return "\n".join(lines)


def check_recipe(name: str, body: str, entries: dict) -> None:
    """Keep the operation and stability shown in the recipe's header in sync with discovery."""
    header, delimiter, _ = body.removeprefix("---\n").partition("\n---\n")
    fields = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
    entry = entries.get(fields.get("op"))
    if not body.startswith("---\n") or not delimiter or entry is None or fields.get("stability") != entry.stability:
        raise ValueError(f"Check op and stability in {name} against the built-in registry")


def build(reg: Registry) -> dict[str, str]:
    entries = reg.manifest()
    if reg.broken:
        raise RuntimeError(f"Fix broken registrations before building the guide: {reg.broken}")
    results = json.loads(SNAPSHOT.read_text("utf8"))
    pages = {}
    catalog = {}
    index = list(START)
    public = set(page_paths(navigation()))
    full = [
        "# CAD_For_AI full agent manual",
        "",
        "Use this manual for offline indexing or detailed reference. The installed registry reports local availability.",
        "Check each operation's requirements and run meta.validation for reproducible examples.",
        "",
    ]
    capability = [
        "# CAD tools by task",
        "",
        "Check local availability with `cadforai ops --all --format json`. Each linked page lists inputs, units, output metrics, examples and limitations. Stability describes the software contract. Review the method and accuracy before using a result.",
        "",
    ]
    wanted = [
        "# Extension interfaces",
        "",
        "These interfaces have examples and acceptance conditions. A provider must implement them before use. See [writing plugins](writing-plugins.md).",
        "",
    ]
    validation = [
        "# Example validation",
        "",
        f"The first examples of {len(results)} implemented operations have {sum(len(row['checks']) for row in results.values())} recorded comparisons. Each runs in a separate workspace. Numeric expectations use absolute tolerances on stored values. Text and boolean checks use the expected value. A successful call can report a failed or incomplete design check.",
        "",
        "Use `cadforai meta.validation op=measure.mass` to replay the examples for one operation. Read `evaluated`, `failed` and `skipped`. Live slicer examples require `live_tools=true`. From a clone, run `python tools/record_examples.py --check` to check the first examples without replacing the evidence. Add `--live-tools` to include slicer recognition and the reference slice.",
        "",
        "| Operation | Execution | Metric | Expected | Measured | Tolerance |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for folder in ("concepts", "domains", "recipes", "reference", "plugins"):
        guides = sorted(name for name in public if name.startswith(folder + "/") and name != "plugins/wanted.md")
        if guides:
            index.extend(["", f"## {folder.title()}", ""])
        for name in guides:
            body = read_public(ROOT, f"docs/{name}")
            if folder == "recipes":
                check_recipe(name, body, entries)
            heading = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), Path(name).stem)
            index.append(f"- [{heading}]({RAW}/docs/{name})")
    implemented = sorted(n for n, entry in entries.items() if entry.stability != "planned")
    reserved = sorted(set(entries) - set(implemented))
    if set(implemented) != set(results):
        raise ValueError(
            f"Update recorded examples with tools/record_examples.py for {sorted(set(implemented) ^ set(results))}"
        )
    count = f"**{len(implemented)} implemented operations**"
    if reserved:
        count += f" and [{len(reserved)} reserved interfaces](plugins/wanted.md)"
    else:
        wanted[2] = (
            "All built-in operations have implementations. Some require optional packages or local tools. "
            "See [capabilities](../capabilities.md) for operations and [writing plugins](writing-plugins.md) "
            "to add new interfaces."
        )
    capability.extend([count + ".", ""])
    for ns in reg.namespaces():
        if not ns.ops:
            continue
        capability.extend([f"## {ns.namespace}", "", f"{ns.domain} · {ns.ops} operations", ""])
        index.extend(["", f"## {ns.domain}", ""])
        for n in implemented:
            item = entries[n]
            if item.namespace == ns.namespace:
                capability.append(f"- [`{n}`](ops/{n}.md) ({item.stability}) — {item.summary}")
                index.append(f"- [{n}]({RAW}/docs/ops/{n}.md) — {item.stability}. {item.summary}")
        capability.append("")
    for n in implemented + reserved:
        entry = entries[n]
        op = reg.get(n)
        desc = reg.describe(n)
        row = results.get(n)
        if row:
            verify_record(op, row)
        pages[f"docs/ops/{n}.md"] = page(desc, op, row)
        catalog[n] = {
            "name": n,
            "summary": entry.summary,
            "stability": entry.stability,
            "keywords": entry.keywords,
            "domain": entry.domain,
            "requires": entry.requires,
            "accepts": op.accepts,
            "produces": op.produces,
            "signature": entry.sig,
            "reference": f"{RAW}/docs/ops/{n}.md",
            "describe": f"cadforai describe {n} --format json",
        }
        if not row:
            wanted.append(f"- [`{n}`](../ops/{n}.md) — {entry.summary}")
            continue
        if not row["checks"] or any(not item.expect for item in op.examples):
            raise ValueError(f"{n}: add an explicit expectation to each runnable example")
        catalog[n]["verification"] = {
            "examples": len(op.examples),
            "recorded_fields": list(row["checks"]),
            "live_tools": n in {"slice.detect", "slice.run"},
            "replay": f"cadforai meta.validation op={n}"
            + (" live_tools=true" if n in {"slice.detect", "slice.run"} else ""),
        }
        prefix = f"| [{n}](ops/{n}.md)"
        for path, comparison in row["checks"].items():
            validation.append(
                f"{prefix} | checked | `{cell(path)}` | {cell(comparison['expected'])} | {cell(comparison['actual'])} | {comparison['absolute_tolerance']} |"
            )
    codes = [
        "# Error and warning reference",
        "",
        "Read `error.fix` in the actual result for a correction specific to that call. Exit 1 means a failed or incomplete check. Warnings have exit 0 unless another condition changes the exit code.",
        "",
        "| Code | Exit | Meaning | Recovery |",
        "| --- | --- | --- | --- |",
    ]
    for code, info in sorted(errors.CODES.items()):
        codes.append(f"| `{code}` | {info.exit} | {cell(info.doc)} | {cell(info.fix)} |")
    codes.extend(["", "## Finding codes", "", "| Code | Unit | Meaning |", "| --- | --- | --- |"])
    codes.extend(f"| `{code}` | {f.unit} | {cell(f.doc)} |" for code, f in sorted(errors.FINDINGS.items()))
    index.extend(["", "## Extensions", "", f"- [Extension interfaces]({RAW}/docs/plugins/wanted.md)"])
    for path, lines in [
        ("docs/errors.md", codes),
        ("docs/capabilities.md", capability),
        ("docs/validation.md", validation),
        ("docs/plugins/wanted.md", wanted),
        ("llms.txt", index),
    ]:
        pages[path] = "\n".join(lines)

    # One delimited Markdown source per topic gives local retrievers a stable URI
    # for each chunk, including the examples and their measured results.
    def include(name: str):
        relative = f"docs/{name}"
        body = pages[relative] if relative in pages else read_public(ROOT, relative)
        full.extend(["", "---", "", f"Source document [{name}]({RAW}/{relative})", "", body.strip()])

    start = ["agent-guide.md", "index.md", "quickstart.md", "connect.md", "viewer.md", "capabilities.md"]
    for guide in start:
        include(guide)
    full.extend(
        ["## Implemented operation signatures", "", "```text", "\n".join(entries[n].sig for n in implemented), "```"]
    )
    for guide in sorted(public - set(start) - {"plugins/wanted.md"}):
        if not guide.startswith("ops/"):
            include(guide)
    full.append("# Implemented operations")
    for name in implemented:
        include(f"ops/{name}.md")
    if reserved:
        full.append("# Reserved interfaces requiring a provider")
    include("plugins/wanted.md")
    for name in reserved:
        include(f"ops/{name}.md")
    pages["llms-full.txt"] = "\n".join(full)
    pages["docs/reference/catalog.json"] = encode(
        {"implemented": [catalog[n] for n in implemented], "reserved": [catalog[n] for n in reserved]}
    )
    pages["docs/reference/topics.json"] = encode(topic_map([*public, *(f"ops/{n}.md" for n in entries)]))
    # Keep the optional skill installed by cadforai init in sync with the public source.
    pages["src/cad_for_ai/data/skill/SKILL.md"] = read_public(ROOT, "skills/cad-for-ai/SKILL.md")
    for key in schemas.schema_names():
        pages[f"schemas/{key}.json"] = encode(schemas.get_schema(key))
    return {
        path: "\n".join(line.rstrip() for line in content.splitlines()).rstrip() + "\n"
        for path, content in pages.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        reg = Registry(plugins=False, cache_dir=temp)
        with use_registry(reg):
            files = build(reg)
    issues = []
    for rel, body in files.items():
        dest = ROOT / rel
        check_text(rel, body)
        if dest.exists() and dest.read_text("utf8") == body:
            continue
        if args.check:
            issues.append(rel)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(body, encoding="utf-8", newline="\n")
    for page_path in (ROOT / "docs/ops").glob("*.md"):
        rel = page_path.relative_to(ROOT).as_posix()
        if rel not in files:
            issues.append(f"unknown page {rel}")
    for path in (ROOT / "docs/recipes").glob("*.md"):
        if not (ROOT / "examples" / path.stem / "example.py").is_file():
            issues.append(f"missing executable example for {path.name}")
    print(json.dumps({"documents": len(files), "issues": issues}))
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
