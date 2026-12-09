"""Fixtures communes."""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sinergy.const import (
    CONF_HISTORY_DAYS,
    CONF_METERING_POINT,
    CONF_PORTAL,
    CONF_ROLE,
    CONF_STATISTIC_ID,
    CONF_SUBJECT_ID,
    DOMAIN,
)

from .common import METERING_POINT, PORTAL, SUBJECT_ID


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Recorder de test (dépendance de l'intégration) et intégrations de custom_components.

    Le recorder doit être demandé avant « hass ».
    """
    return


@pytest.fixture
def entry_data() -> dict:
    return {
        CONF_USERNAME: "client@example.ch",
        CONF_PASSWORD: "mot-de-passe",
        CONF_PORTAL: PORTAL,
        CONF_HISTORY_DAYS: 3,
        CONF_METERING_POINT: METERING_POINT,
        CONF_SUBJECT_ID: SUBJECT_ID,
        CONF_ROLE: "1",
        CONF_STATISTIC_ID: f"{DOMAIN}:{METERING_POINT.lower()}",
    }


@pytest.fixture
def mock_entry(entry_data) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Rue d'Exemple 1", unique_id=METERING_POINT, data=entry_data
    )
