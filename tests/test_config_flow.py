"""Formulaire de configuration : détection des compteurs, erreurs, nouvelle connexion."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import aiohttp
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sinergy.api import MeteringPoint, SinergyAuthError, SinergyError
from custom_components.sinergy.const import (
    CONF_HISTORY_DAYS,
    CONF_METERING_POINT,
    CONF_PORTAL,
    CONF_ROLE,
    CONF_STATISTIC_ID,
    CONF_SUBJECT_ID,
    DEFAULT_PORTAL,
    DOMAIN,
)

from .common import METERING_POINT, METERING_POINT_2, PORTAL, SUBJECT_ID

DISCOVER = "custom_components.sinergy.config_flow.SinergyClient.async_discover"
TEST_LOGIN = "custom_components.sinergy.config_flow.SinergyClient.async_test_login"
SETUP = "custom_components.sinergy.async_setup_entry"

USER_INPUT = {
    CONF_USERNAME: "client@example.ch",
    CONF_PASSWORD: "mot-de-passe",
    CONF_PORTAL: f" {PORTAL}/ ",
    CONF_HISTORY_DAYS: 30,
}
POINT_1 = MeteringPoint(METERING_POINT, SUBJECT_ID, "1", "Rue d'Exemple 1")
POINT_2 = MeteringPoint(METERING_POINT_2, SUBJECT_ID, "1", "Chemin du Test 2")


async def _start(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_formulaire_par_defaut(hass: HomeAssistant) -> None:
    result = await _start(hass)
    schema = {str(k): k for k in result["data_schema"].schema}
    assert schema[CONF_PORTAL].default() == DEFAULT_PORTAL


async def test_un_seul_compteur(hass: HomeAssistant) -> None:
    result = await _start(hass)
    with (
        patch(DISCOVER, AsyncMock(return_value=[POINT_1])),
        patch(SETUP, AsyncMock(return_value=True)) as setup,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Rue d'Exemple 1"
    assert result["result"].unique_id == METERING_POINT
    assert result["data"] == {
        CONF_USERNAME: "client@example.ch",
        CONF_PASSWORD: "mot-de-passe",
        CONF_PORTAL: PORTAL,
        CONF_HISTORY_DAYS: 30,
        CONF_METERING_POINT: METERING_POINT,
        CONF_SUBJECT_ID: SUBJECT_ID,
        CONF_ROLE: "1",
        CONF_STATISTIC_ID: f"{DOMAIN}:{METERING_POINT.lower()}",
    }
    assert len(setup.mock_calls) == 1


async def test_plusieurs_compteurs(hass: HomeAssistant) -> None:
    result = await _start(hass)
    with patch(DISCOVER, AsyncMock(return_value=[POINT_1, POINT_2])):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "compteur"

    with patch(SETUP, AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_METERING_POINT: METERING_POINT_2}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_METERING_POINT] == METERING_POINT_2
    assert result["title"] == "Chemin du Test 2"


@pytest.mark.parametrize(
    ("effet", "erreur"),
    [
        (SinergyAuthError("refus"), "invalid_auth"),
        (SinergyError("panne"), "cannot_connect"),
        (aiohttp.ClientError(), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
        ([], "no_meter"),
    ],
)
async def test_erreurs_puis_succes(hass: HomeAssistant, effet, erreur) -> None:
    result = await _start(hass)
    mock = (
        AsyncMock(side_effect=effet)
        if isinstance(effet, Exception)
        else AsyncMock(return_value=effet)
    )
    with patch(DISCOVER, mock):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": erreur}

    with (
        patch(DISCOVER, AsyncMock(return_value=[POINT_1])),
        patch(SETUP, AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_portail_non_https_refuse(hass: HomeAssistant) -> None:
    """Le mot de passe n'est jamais envoyé à une adresse non chiffrée."""
    result = await _start(hass)
    with patch(DISCOVER, AsyncMock()) as discover:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**USER_INPUT, CONF_PORTAL: "http://portail.example.ch"}
        )
    assert result["errors"] == {"base": "invalid_portal"}
    discover.assert_not_called()


async def test_compteur_deja_configure(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    result = await _start(hass)
    with patch(DISCOVER, AsyncMock(return_value=[POINT_1])):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_nouvelle_connexion(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    result = await mock_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    with patch(TEST_LOGIN, AsyncMock(side_effect=SinergyAuthError("refus"))):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "faux"}
        )
    assert result["errors"] == {"base": "invalid_auth"}

    with (
        patch(TEST_LOGIN, AsyncMock()),
        patch(SETUP, AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "nouveau"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_entry.data[CONF_PASSWORD] == "nouveau"
