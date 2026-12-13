"""The one module plugin code imports (section 7.2): the op decorator, results, errors, Ctx, extension points, the
kernel classes and every parameter type of section 4.2."""

from __future__ import annotations

from cad_for_ai.core import types as _types
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.extensions import (
    Plugin,
    SliceJob,
    SliceOutput,
    SlicerAdapter,
    Zone,
    reader,
    register_op_loader,
    register_slicer,
    writer,
)
from cad_for_ai.core.op import Case, Example, Metric, interface, op
from cad_for_ai.core.profiles import register_profile_kind
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.schemas import register_schema
from cad_for_ai.core.tools import ToolAdapter, ToolRun, register_tool, run_tool
from cad_for_ai.core.types import *  # Length PosLength Angle ... ProfileRef Pose (section 4.2)
from cad_for_ai.core.units import register_unit
from cad_for_ai.kernel import (
    AsmModel,
    BrepModel,
    FlatModel,
    LayerPlan,
    MeshModel,
    PointCloudModel,
    Selection,
    SketchModel,
    SurfaceModel,
    ToolpathModel,
    bed_fit,
    carry,
    guards,
    layer_sections,
    planar_section,
    voxelize,
)
from cad_for_ai.kernel.fixtures import fixture
from cad_for_ai.kernel.model import Intent, register_intent_kind, register_model_kind

API_VERSION = "1"

__all__ = [
    "API_VERSION",
    "AsmModel",
    "BrepModel",
    "CadError",
    "Case",
    "Check",
    "Ctx",
    "Example",
    "Finding",
    "FlatModel",
    "Intent",
    "LayerPlan",
    "MeshModel",
    "Metric",
    "Plugin",
    "PointCloudModel",
    "Result",
    "Selection",
    "SketchModel",
    "SliceJob",
    "SliceOutput",
    "SlicerAdapter",
    "SurfaceModel",
    "ToolAdapter",
    "ToolRun",
    "ToolpathModel",
    "Zone",
    "bed_fit",
    "carry",
    "fixture",
    "guards",
    "interface",
    "layer_sections",
    "op",
    "planar_section",
    "reader",
    "register_error",
    "register_finding",
    "register_intent_kind",
    "register_model_kind",
    "register_op_loader",
    "register_profile_kind",
    "register_schema",
    "register_slicer",
    "register_tool",
    "register_unit",
    "run_tool",
    "voxelize",
    "writer",
]
__all__ += _types.__all__
