"""The MCP prompts of section 6: design_loop(goal), independent_review(model, process) and new_plugin(need)."""

from __future__ import annotations

__all__ = ["PROMPTS", "design_loop", "independent_review", "new_plugin"]

_PROCESSES = ("fdm", "sla", "sls", "cnc", "molding", "sheet", "laser")


def design_loop(goal: str) -> str:
    """The design loop for a goal: find, describe, call, check, iterate, card."""
    return (
        f"Goal: {goal}\n"
        "Work as a loop of numbers, not pictures:\n"
        "1. cad_session() once: note the workspace path; set defaults (printer, material) when the goal names them.\n"
        "2. cad_find('<task words>') for each step; cad_describe(op) before the first call of an op.\n"
        "3. Build the model with cad_call (or a cad_run pipeline with assertions for several steps); pass models by "
        "name@vN and keep the r:IDs.\n"
        "4. Measure what the goal asks (measure.summary first, then specific measure.* ops) and compare against the "
        "goal's numbers; record design intents (model.intent) for fits, walls and loads.\n"
        "5. Check manufacturability for the process (check.*), then report.card for one verdict; read summary, verdict "
        "and the top findings; apply each error's fix or retry.\n"
        "6. Change one parameter at a time; since=<previous r:ID> shows only what moved. Use view.ascii (mark=<r:ID>) "
        "to see where findings are.\n"
        "7. Stop when every check passes and the goal's numbers hold; report the final model name@vN, the key numbers "
        "with units, and anything left 'incomplete'."
    )


def independent_review(model: str, process: str = "fdm") -> str:
    """An adversarial checklist for reviewing a model or a change as a second, independent agent."""
    proc = process if process in _PROCESSES else "fdm"
    return (
        f"Review {model} for {proc} as an independent, adversarial reviewer: assume something is wrong and find it.\n"
        "- Tessellation: are angles, radii and volumes from a mesh where a B-rep was available? Compare with "
        "crosscheck=true; small facets bias curvature and draft.\n"
        "- Units: any number without a unit suffix, any file read with W_UNITS_ASSUMED, inches read as mm?\n"
        "- Degenerate input: zero-thickness walls, open or non-manifold meshes (check.solid), slivers removed, "
        "clockwise outlines, empty sections.\n"
        "- Windows paths and names: backslashes, spaces, drive letters, case; refs by name@vN, not bare names, in "
        "parallel work.\n"
        "- Nondeterminism: run twice (cache=false) and compare ids and numbers; W_NONDETERMINISTIC or "
        "W_CACHED_NONDETERMINISTIC.\n"
        "- Strength versus fit: a joint that fits and moves (asm.sweep) may still break; look for load intents and "
        "FE or calc evidence, and verdict 'incomplete'.\n"
        f"- As-printed versus as-designed: for {proc}, are thin walls, necks and bridges printed solid (slice and "
        "gcode.coverage), and are first-layer and clearance compensations applied?\n"
        "Report each problem with the r:ID that shows it, its numbers with units, and the fix; turn every confirmed "
        "one into a regression check with report.regress."
    )


def new_plugin(need: str) -> str:
    """How to add a missing capability as a plugin op with its acceptance test."""
    return (
        f"Need: {need}\n"
        "1. cad_find('<need words>', include_planned=true): an existing op, or a reserved contract to implement.\n"
        "2. Scaffold: cadforai plugin new x.<plugin>.<op> --kind calc|measure|check|build|format|tool|rules|composite "
        "(add --implements <reserved op> to fill a contract); it writes cadforai_plugins/<plugin>.py and "
        "test_<plugin>.py.\n"
        "3. Write the body: typed parameters with unit suffixes (_mm, _deg, ...), one Args line each, returns with "
        "units, method and accuracy on the result, CadError with a fix for bad input.\n"
        "4. Write an analytic acceptance test (a closed-form value in its docstring), then cadforai plugin test "
        "cadforai_plugins/<plugin>.py.\n"
        "5. Call it: cad_call('x.<plugin>.<op>', {...}); restart the MCP server if it was started before the file "
        "existed."
    )


PROMPTS = {
    "design_loop": (design_loop, "A numbers-first design loop toward a goal."),
    "independent_review": (independent_review, "An adversarial review checklist for a model and its process."),
    "new_plugin": (new_plugin, "Add a missing op as a plugin with an acceptance test."),
}
