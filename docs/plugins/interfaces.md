# Interfaces (reserved contracts)

An interface declares a typed signature, returned metrics and one or more analytic acceptance cases.
The example below assumes a plugin has registered the sample `shop.face` interface shown later on this page.
Built-in CNC operations such as [cam.face](../ops/cam.face.md) are ready to call directly.

```
cadforai ops --planned                   # every reserved contract: signature and metrics
cadforai describe shop.face               # parameters, metrics, notes
cadforai shop.face model=... ...          # E_NOT_IMPLEMENTED (exit 7), fix: the scaffold command + providers
cadforai plugin new x.myshop --implements shop.face   # the cases become its tests
```

## Implementing one

`--implements shop.face` writes `x.myshop.face` with `implements="shop.face"`, the interface's parameters, metrics and
a test per acceptance case; you write the body. The kit's accept area runs every case on the provider: `expect` maps
a metric path (`passes`, `freqs_hz[0]`) to `(value, relative tolerance)`; an expected 0 takes the tolerance as
absolute. A provider accepts every interface parameter and returns every declared metric. Case input files are
copied into the workspace: open file parameters with `ctx.workspace.file_path(path)`, write outputs at
`ctx.workspace.path_in(path)`.

Once installed, calling `shop.face` runs the provider; it stays callable as `x.myshop.face`. With two available
providers the call gives E_OP_CONFLICT until config `"providers": {"shop.face": "x.myshop.face"}` picks one. Publish
the plugin and add it to `ecosystem/plugins.json` with its kit status; once the shipped index lists it, the fix of
E_NOT_IMPLEMENTED names `pip install cadforai-myshop`.

## Declaring one

```python
from cad_for_ai.plugin import Case, Ctx, Metric, Result, SolidIn, PosLength, ProfileRef, interface


@interface(
    "shop.face",
    version="1.0.0",
    returns={"passes": Metric("count", "facing passes"), "coverage_ratio": Metric("ratio", "face covered")},
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=50,y_mm=50,z_mm=10",
                "tool": "tool:endmill_6",
                "stepover_mm": 5,
                "depth_mm": 0.5,
            },
            expect={"passes": (10, 0), "coverage_ratio": (1.0, 1e-9)},
            derivation="50 / 5",
        )
    ],
)
def face(ctx: Ctx, model: SolidIn, tool: ProfileRef, stepover_mm: PosLength, depth_mm: PosLength) -> Result:
    """Facing passes over the top face of a solid.

    Args:
        model: the part.
        tool: a tool profile.
        stepover_mm: distance between passes.
        depth_mm: depth from the top.
    """
```

The body is never run. The kit checks an interface like an op (spec, schema) plus its cases: >= 1, every path a
declared metric, a finite number to match, params valid for the signature, registered fixtures, a derivation.
See the [generated list of interfaces](wanted.md) for the current catalog.
