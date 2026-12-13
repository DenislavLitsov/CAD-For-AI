"""Test helpers of section 12.2: call, envelope, approx, fixture_model, polygon, stub_op, profile and table, plus
fake_ops (the core's fake ops x.coretest.*) and case_context (the regression runner's per-case hook).

Test modules never import each other; shared helpers live here. The `ws` workspace fixture is defined in this
repository's tests/conftest.py (section 12.2); plugin projects get it from testing/pytest_plugin.py (WP-plugins).
"""

from __future__ import annotations

from cad_for_ai.testing.helpers import (
    FAKE_OP_PREFIX,
    PolygonFormulas,
    approx,
    call,
    case_context,
    envelope,
    fake_ops,
    fixture_model,
    polygon,
    profile,
    stub_op,
    table,
)

__all__ = [
    "FAKE_OP_PREFIX",
    "PolygonFormulas",
    "approx",
    "call",
    "case_context",
    "envelope",
    "fake_ops",
    "fixture_model",
    "polygon",
    "profile",
    "stub_op",
    "table",
]
