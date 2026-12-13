"""Public parameter types of section 4.2: unit-annotated aliases for op signatures (standard library only).

Every dimensional parameter is annotated `Annotated[T, Unit(<symbol>)]` and its name ends in `_<symbol>` (longest
registered suffix wins). `Range` adds bounds, `Doc` a description and `Ref` marks model, entity, profile, result and
file references (grammar of section 4.9). `cad_for_ai.types` and `cad_for_ai.plugin` re-export this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

__all__ = [
    "DIR_TOKENS",
    "Angle",
    "AngleRange",
    "Angles3",
    "AngularSpeed",
    "Area",
    "AsmIn",
    "BrepIn",
    "Capacity",
    "CloudIn",
    "Conductivity",
    "Density",
    "Detail",
    "Dir3",
    "Doc",
    "EdgeSel",
    "Energy",
    "EntitySel",
    "Expansion",
    "FaceSel",
    "FileIn",
    "FileOut",
    "FlatIn",
    "FlowRate",
    "Force",
    "Frequency",
    "GeomIn",
    "HeatFlux",
    "Hours",
    "Length",
    "LengthRange",
    "Lengths",
    "LineLoad",
    "Mass",
    "MassKg",
    "MeshIn",
    "ModelRef",
    "Money",
    "MoneyPerHour",
    "MoneyPerKg",
    "MoneyPerMetre",
    "NonNegLength",
    "OneFace",
    "PathLength",
    "Percent",
    "PlaneSpec",
    "Point2",
    "Point3",
    "PosLength",
    "Pose",
    "Power",
    "ProfileRef",
    "Range",
    "Ratio",
    "Ref",
    "ResultRef",
    "Rpm",
    "SecondMoment",
    "SketchIn",
    "SolidIn",
    "Speed",
    "Stiffness",
    "Stress",
    "SurfaceIn",
    "TempDelta",
    "Temperature",
    "Time",
    "ToolpathIn",
    "Torque",
    "TorsionStiffness",
    "Unit",
    "Vec3",
    "Volume",
]


@dataclass(frozen=True)
class Unit:
    """A registered unit symbol (table of section 4.2) without the leading "_"; the parameter name ends in it."""

    symbol: str


@dataclass(frozen=True)
class Range:
    """Numeric bounds; become JSON Schema minimum, exclusiveMinimum, maximum and exclusiveMaximum."""

    ge: float | None = None
    gt: float | None = None
    le: float | None = None
    lt: float | None = None


@dataclass(frozen=True)
class Doc:
    """A description attached to a type; becomes the JSON Schema description."""

    text: str


@dataclass(frozen=True)
class Ref:
    """A reference parameter (section 4.9): model kinds, entity kinds, or "profile" "result" "file" "outfile" "any".

    entity=True: "model::selector", or a selector relative to the op's `model` parameter. many=False: the selector
    must resolve to exactly one entity (else E_REF_AMBIGUOUS / E_REF_NOT_FOUND).
    """

    kinds: tuple[str, ...]
    entity: bool = False
    many: bool = True


# Direction tokens accepted wherever a Dir3 is (section 2.5 rule 7); coercion tries them before selectors (4.4).
DIR_TOKENS: tuple[str, ...] = ("+x", "-x", "+y", "-y", "+z", "-z")

Length = Annotated[float, Unit("mm")]
PosLength = Annotated[float, Unit("mm"), Range(gt=0)]
NonNegLength = Annotated[float, Unit("mm"), Range(ge=0)]
Lengths = Annotated[list[float], Unit("mm")]
PathLength = Annotated[float, Unit("m")]
Angle = Annotated[float, Unit("deg")]
Angles3 = Annotated[tuple[float, float, float], Unit("deg")]
AngleRange = Annotated[tuple[float, float], Unit("deg")]
LengthRange = Annotated[tuple[float, float], Unit("mm")]
Area = Annotated[float, Unit("mm2")]
Volume = Annotated[float, Unit("mm3")]
SecondMoment = Annotated[float, Unit("mm4")]
Capacity = Annotated[float, Unit("ml")]
Mass = Annotated[float, Unit("g")]
MassKg = Annotated[float, Unit("kg")]
Force = Annotated[float, Unit("n")]
Torque = Annotated[float, Unit("nmm")]
Stress = Annotated[float, Unit("mpa")]
Density = Annotated[float, Unit("g_cm3")]
Stiffness = Annotated[float, Unit("n_per_mm")]
LineLoad = Annotated[float, Unit("n_per_mm")]
TorsionStiffness = Annotated[float, Unit("nmm_per_deg")]
Time = Annotated[float, Unit("s")]
Hours = Annotated[float, Unit("h")]
Frequency = Annotated[float, Unit("hz")]
Rpm = Annotated[float, Unit("rpm")]
AngularSpeed = Annotated[float, Unit("deg_s")]
Speed = Annotated[float, Unit("mm_s")]
FlowRate = Annotated[float, Unit("mm3_s")]
Energy = Annotated[float, Unit("j")]
Power = Annotated[float, Unit("w")]
Temperature = Annotated[float, Unit("degc")]
TempDelta = Annotated[float, Unit("c")]
Expansion = Annotated[float, Unit("per_c")]
Conductivity = Annotated[float, Unit("w_per_m_k")]
HeatFlux = Annotated[float, Unit("w_per_mm2")]
Money = Annotated[float, Unit("money")]
MoneyPerKg = Annotated[float, Unit("money_per_kg")]
MoneyPerHour = Annotated[float, Unit("money_per_h")]
MoneyPerMetre = Annotated[float, Unit("money_per_m")]
Percent = Annotated[float, Unit("pct")]
Ratio = Annotated[float, Unit("ratio")]
Point2 = Annotated[tuple[float, float], Unit("mm")]
Point3 = Annotated[tuple[float, float, float], Unit("mm")]
Vec3 = tuple[float, float, float]
Dir3 = Annotated[tuple[float, float, float], Doc("direction, normalised on input; or a token +x -x +y -y +z -z")]
Pose = dict[str, float | str]  # joint -> value: a number in the joint's unit, or a string with units ("30deg")
ModelRef = Annotated[str, Ref(("any",))]
MeshIn = Annotated[str, Ref(("mesh", "brep"))]  # brep tessellated with W_AUTO_TESSELLATED
SurfaceIn = Annotated[str, Ref(("surface", "mesh", "brep"))]  # anything with triangles
CloudIn = Annotated[str, Ref(("pointcloud",))]
BrepIn = Annotated[str, Ref(("brep",))]
SolidIn = Annotated[str, Ref(("brep", "mesh"))]  # measured on the most exact kind given
SketchIn = Annotated[str, Ref(("sketch", "flat"))]
FlatIn = Annotated[str, Ref(("flat", "sketch"))]
AsmIn = Annotated[str, Ref(("asm",))]
ToolpathIn = Annotated[str, Ref(("toolpath",))]
GeomIn = Annotated[str, Ref(("brep", "mesh", "surface", "pointcloud", "sketch", "flat"))]
EntitySel = Annotated[
    str, Ref(("face", "edge", "vertex", "body", "part", "entity", "point", "axis", "plane"), entity=True)
]
FaceSel = Annotated[str, Ref(("face",), entity=True)]
OneFace = Annotated[str, Ref(("face",), entity=True, many=False)]
EdgeSel = Annotated[str, Ref(("edge",), entity=True)]
PlaneSpec = Annotated[str, Ref(("plane",), entity=True, many=False)]  # "plane:z=5", "plane(plate.end)", "xy"
ProfileRef = Annotated[str, Ref(("profile",))]  # "printer:fdm_generic_0.4", "material:petg"
ResultRef = Annotated[str, Ref(("result",))]  # "r:91ab03c4", "r:91ab03c4.data.min_mm"
FileIn = Annotated[str, Ref(("file",))]
FileOut = Annotated[str, Ref(("outfile",))]
Detail = Literal["summary", "normal", "full"]
