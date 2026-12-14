"""Check a closed and vented shell for resin and powder traps."""

import json
from pathlib import Path

from cad_for_ai import call, session


def inspect(model):
    resin = call("check.sla", model=model).unwrap()
    powder = call("check.sls", model=model).unwrap()
    return {
        "sla_verdict": resin.verdict,
        "sls_verdict": powder.verdict,
        "islands": resin.data["islands"],
        "drain_holes": resin.data["drain_holes"],
        "resin_mm3": resin.data["trapped_volume_mm3"],
        "powder_mm3": powder.data["trapped_powder_volume_mm3"],
        "escape_holes": powder.data["escape_holes"],
    }


def main():
    session(Path.cwd())
    shell = "fixture:hollow_sphere"
    before = inspect(shell)
    # A cylinder passes through both poles of the shell, which spans z=0 to 20 mm.
    drill = call("mesh.primitive", shape="cylinder", r_mm=3, h_mm=50, segments=48)
    drill.unwrap()
    vented = call("mesh.boolean", a=shell, b=drill.models["out"], op="cut", expect_bodies=1)
    vented.unwrap()
    after = inspect(vented.models["out"])
    assert before["resin_mm3"] > 0 and before["powder_mm3"] > 0
    assert after["drain_holes"] == 2 and after["resin_mm3"] == 0
    return {"before": before, "after": after, "model": vented.models["out"]}


if __name__ == "__main__":
    result = {"ok": True, "recipe": "resin_prep", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
