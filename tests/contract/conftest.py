"""Options of the generic contract suites (section 7.6): --update-golden lets test_golden.py write
tests/golden/<op>.json. Registered here (this directory is WP-plugins' own) because tests/conftest.py is the
core's; run `pytest tests/contract/test_golden.py --update-golden`, or set CADFORAI_UPDATE_GOLDEN=1 for runs that
start from another directory."""

from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """--update-golden (also registered by cad_for_ai.testing.pytest_plugin; a second registration is skipped)."""
    try:
        parser.addoption(
            "--update-golden",
            action="store_true",
            default=False,
            help="write tests/golden/<op>.json from the current examples (CHANGELOG 'results changed' for changes)",
        )
    except ValueError:
        pass
