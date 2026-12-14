"""Save a failing wall review, replace the named part, then replay the same assertion."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())

    def coupon(wall):
        return call("mesh.primitive", shape="box", size_mm=[12, 10, wall], save_as="review_coupon").unwrap()

    coupon(0.6)
    review = call("measure.thickness", model="review_coupon", samples=500, limit_mm=0.8)
    review.unwrap()
    case = call(
        "report.regress",
        from_result=review.id,
        asserts=["min_mm >= 0.8mm"],
        title="Coupon wall stays at least 0.8 mm",
        source="wall thickness review",
        file="coupon.cadforai.json",
    ).unwrap()

    def verify():
        return call("check.regress", file=case.data["file"], ids=[case.data["id"]]).unwrap().verdict

    before = verify()
    coupon(1.0)
    after = verify()
    assert (before, after) == ("fail", "pass")
    return {
        "file": case.data["file"],
        "case_id": case.data["id"],
        "initial_mm": review.data["min_mm"],
        "before": before,
        "after": after,
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "regression_case", "data": main(), "files": ["coupon.cadforai.json"]}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
