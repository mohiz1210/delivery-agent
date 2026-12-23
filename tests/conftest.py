"""Pytest configuration and headless backend setup."""

import matplotlib
import pytest

# Force headless Agg backend for all automated test runs
matplotlib.use("Agg")


@pytest.fixture
def reference_ui_city(monkeypatch):
    """Preserve the reference geometry used by explicit coordinate fixtures."""
    from delivery.instance import load_instance

    reference = load_instance(["513303", "522356", "514549"])
    monkeypatch.setattr("delivery.ui.backend.get_canonical_instance", lambda: reference)
