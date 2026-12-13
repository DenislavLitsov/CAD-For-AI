"""Kernel abstraction (section 4.10): the model kinds mesh, surface, pointcloud, brep, sketch, flat, asm and toolpath,
names, carry, selections, sections, bed fit, conversions, guards, layers, voxels, fits, segmentation, STL, fixtures.

Kernel modules import only the standard library, numpy and manifold3d at module level; OCP, build123d, scipy and
shapely are imported inside functions. Here `carry` is the function kernel.carry.carry and `guards` the module.
Importing this package registers the built-in model kinds and the built-in intent kinds (kernel.intents).
"""

from __future__ import annotations

from cad_for_ai.kernel import guards, intents
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.kernel.bed import bed_fit
from cad_for_ai.kernel.brep import BrepModel, FaceOrigin, SheetParams
from cad_for_ai.kernel.carry import carry
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.layers import LayerPlan, layer_sections
from cad_for_ai.kernel.mesh import Material, MeshModel, RayHits
from cad_for_ai.kernel.model import EdgeProps, FaceProps, Intent, Model, Provenance, Selection
from cad_for_ai.kernel.names import Fingerprint, Name, NameTable
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.sections import Section2D, planar_section
from cad_for_ai.kernel.sketch import Profile2D, SketchModel
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.kernel.toolpath import ToolpathModel
from cad_for_ai.kernel.voxel import VoxelGrid, voxelize

__all__ = [
    "AsmModel",
    "BrepModel",
    "Coupling",
    "EdgeProps",
    "FaceOrigin",
    "FaceProps",
    "Fingerprint",
    "FlatModel",
    "Intent",
    "Joint",
    "LayerPlan",
    "Material",
    "MeshModel",
    "Model",
    "Name",
    "NameTable",
    "PartRef",
    "PointCloudModel",
    "Profile2D",
    "Provenance",
    "RayHits",
    "Section2D",
    "Selection",
    "SheetParams",
    "SketchModel",
    "SurfaceModel",
    "ToolpathModel",
    "VoxelGrid",
    "bed_fit",
    "carry",
    "guards",
    "intents",
    "layer_sections",
    "planar_section",
    "voxelize",
]
