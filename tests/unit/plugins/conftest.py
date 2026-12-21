"""Keep exercising user-supplied providers independently of built-in availability."""

from dataclasses import replace

import pytest

from cad_for_ai.plugins.contract import spec_of
from cad_for_ai.testing.contract import plugin_sandbox


@pytest.fixture
def reserved_cam(tmp_path):
    """Expose the contracts alone in a disposable registry, preserving their real signatures and cases."""
    entries = [spec_of("cam." + key) for key in ("face", "read", "contour", "post")]
    with plugin_sandbox(tmp_path) as reg:
        for entry in entries:
            reg.register(replace(entry, stability="planned", cacheable=False, examples=(), validated_by=()))
        yield reg
