"""Shared fixtures."""

import pytest


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Home Assistant writes its example blueprints here, so use a temporary folder."""
    return hass_tmp_config_dir


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The test automations use sun triggers, whose timers Home Assistant drops at stop."""
    return True
