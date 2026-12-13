# Test data of the io package

Hand-written inputs of the reserved contracts of `ops/io/planned.py` (their acceptance cases name these paths):

- `ifc_wall.ifc`: IFC4 (ISO 10303-21 text), length unit mm, one `IfcBuildingStorey` holding one `IfcWall` whose body
  is an `IfcExtrudedAreaSolid` of a 1000 x 200 mm rectangle extruded 2500 mm: one element, one storey,
  V = 1000 x 200 x 2500 = 5.0e8 mm3.
- `usd_cube.usda`: USD ASCII, `metersPerUnit = 0.01`, one `Cube` prim of size 1: 1 unit = 10 mm, V = 10^3 = 1000 mm3.

Every other io test builds its files inside the test (numpy, zipfile, trimesh, ezdxf, OCP or io.write).
