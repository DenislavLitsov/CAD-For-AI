"""The capability taxonomy of section 2.1 as data: namespace -> domain, one-line description, v0.1 status.

Plugins declare `Plugin.domains` and `@op(domain=...)` with these domain names, so `cad_find("")` and
docs/capabilities.md list their ops under a domain; x.* ops without one get PLUGIN_DOMAIN. Planned (reserved)
op names are not listed here: they come from the @interface registrations.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

__all__ = ["BY_NAMESPACE", "PLUGIN_DOMAIN", "TAXONOMY", "NamespaceRow", "Status"]

Status = Literal["ship", "basic", "beta", "planned"]


@dataclass(frozen=True)
class NamespaceRow:
    """One namespace of the taxonomy; `status` is the namespace's main status (exceptions are noted per op)."""

    namespace: str
    domain: str
    description: str
    status: Status


PLUGIN_DOMAIN = "plugins"

TAXONOMY: tuple[NamespaceRow, ...] = (
    NamespaceRow("io", "File exchange", "read, write and inspect CAD, mesh, 2D and point-cloud files", "ship"),
    NamespaceRow(
        "model",
        "Model inspection, names, intent",
        "inspect models, faces, edges and history; tags, intents, conversions, transforms, diffs and design scripts",
        "ship",
    ),
    NamespaceRow(
        "sketch",
        "2D sketching and constraints",
        "constrained 2D sketches from shapes, paths, offsets, sections and traced images",
        "ship",
    ),
    NamespaceRow(
        "part",
        "Exact parametric solids",
        "exact B-rep features: extrude, revolve, sweep, loft, fillet, chamfer, shell, draft, holes, threads, patterns",
        "ship",
    ),
    NamespaceRow(
        "sheet", "Sheet metal", "sheet-metal bases, flanges, hems, flat patterns and sheets from solids", "basic"
    ),
    NamespaceRow(
        "draw",
        "2D drawings, DXF/SVG for laser/CNC",
        "2D projected views, sections, dimensions and kerf compensation for DXF and SVG",
        "basic",
    ),
    NamespaceRow(
        "mesh",
        "Meshes, surfaces, repair, assets",
        "mesh primitives, booleans, hulls, offsets, hollowing, splits, repair, decimation, remeshing and smoothing",
        "ship",
    ),
    NamespaceRow("sdf", "Implicit/organic", "organic shapes from signed-distance parts, and lattices", "ship"),
    NamespaceRow("gen", "Part generators", "ribbon-wall vessels, enclosures and brackets", "ship"),
    NamespaceRow(
        "print",
        "FDM design and prep",
        "print-in-place hinges and swivels, fit gauges, first-layer relief, zones, orientation and plate layout",
        "ship",
    ),
    NamespaceRow(
        "asm",
        "Assemblies and kinematics",
        "assemblies with joints and couplings: poses, interference, motion sweeps and bills of materials",
        "ship",
    ),
    NamespaceRow(
        "calc",
        "Analytic calculators",
        "beams, sections, plates, columns, torsion, snap fits, bolts, press fits, gears, springs, bend allowance",
        "ship",
    ),
    NamespaceRow(
        "std",
        "Standard parts",
        "screws, nuts, washers, hole specs, threads, bearings, gears and springs from standard tables",
        "basic",
    ),
    NamespaceRow(
        "fit",
        "Fits and tolerances",
        "ISO 286 fits, fit suggestions and checks, tolerance stack-ups and printed clearances",
        "ship",
    ),
    NamespaceRow(
        "measure",
        "Measurement",
        "distances, angles, radii, areas, volumes, mass, thickness, clearance, curvature, draft and deviation",
        "ship",
    ),
    NamespaceRow(
        "check",
        "Manufacturing checks",
        "FDM, SLA, SLS, CNC, molding, sheet-metal and laser-cut checks; intents, rule packs and regressions",
        "ship",
    ),
    NamespaceRow(
        "slice", "Slicing", "slicer detection, configuration and guarded runs (OrcaSlicer, PrusaSlicer)", "ship"
    ),
    NamespaceRow(
        "gcode",
        "As-printed twin",
        "G-code read back as beads: statistics, fill, coverage, gaps, seams, bridges, comparison and the twin",
        "ship",
    ),
    NamespaceRow(
        "fe",
        "Finite elements",
        "solid and printed stress, vibration, heat flow, buckling and loads through motion",
        "ship",
    ),
    NamespaceRow("design", "Design exploration", "pipelines with assertions, parameter sweeps and searches", "ship"),
    NamespaceRow("report", "Reports and regressions", "regression checks, result diffs and the report card", "ship"),
    NamespaceRow("view", "Views (numbers first)", "ASCII views with finding marks, and PNG renders", "ship"),
    NamespaceRow("meta", "Meta and workspace", "environment doctor, unit conversion and validation records", "ship"),
    NamespaceRow("ws", "Meta and workspace", "workspace info, model versions and garbage collection", "ship"),
    NamespaceRow("viewer", "Meta and workspace", "what the human selected or noted in the CAD_For_AI viewer", "ship"),
    NamespaceRow(
        "cam", "CAM, nesting", "CAM toolpaths: facing, pockets, contours, drilling and post-processing", "planned"
    ),
    NamespaceRow("nest", "CAM, nesting", "rectangular and true-shape nesting of parts on sheets", "planned"),
    NamespaceRow(
        "arch", "Architecture/BIM", "walls, slabs, openings, stairs and scaling buildings for print", "planned"
    ),
    NamespaceRow(
        "asset", "Assets (rendering)", "UV unwrapping, levels of detail, texture baking and materials", "planned"
    ),
    NamespaceRow("scan", "Scans and reverse engineering", "registering scans to models", "planned"),
    NamespaceRow("frame", "Structural frames, weldments", "structural members along paths", "planned"),
    NamespaceRow("route", "Pipe, hose and cable routing", "pipe routes with bends", "planned"),
    NamespaceRow("mold", "Mould tooling", "core and cavity splits", "planned"),
    NamespaceRow("flatten", "Developable surfaces, packaging", "flattening developable surfaces", "planned"),
    NamespaceRow("opt", "Optimisation", "topology and parameter optimization", "planned"),
    NamespaceRow("cost", "Cost", "cost estimates for FDM, CNC and sheet-metal parts", "planned"),
    NamespaceRow("ecad", "Electronics enclosures", "board outlines from KiCad and IDF files", "planned"),
)

BY_NAMESPACE: Mapping[str, NamespaceRow] = MappingProxyType({row.namespace: row for row in TAXONOMY})
