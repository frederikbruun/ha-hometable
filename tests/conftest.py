"""Shared fixtures."""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The test automations use sun triggers, whose timers Home Assistant drops at stop."""
    return True
