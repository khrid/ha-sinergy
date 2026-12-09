"""Options : coût d'après les tarifs ElCom."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sinergy.const import (
    OPT_ABONNEMENTS,
    OPT_CATEGORIE,
    OPT_COMMUNE,
    OPT_COMMUNE_NOM,
    OPT_COUT,
    OPT_OPERATEUR,
    OPT_OPERATEUR_NOM,
    OPT_RECHERCHE,
    OPT_TVA,
)
from custom_components.sinergy.elcom import ElcomError, TarifAnnuel

CF = "custom_components.sinergy.config_flow"
OPERATEURS = {798: "Sinergy Infrastructure SA", 1: "Autre SA", 2: "Autre Énergie SA"}
COMMUNES = {6136: "Martigny", 6137: "Martigny-Combe"}
TARIFS = {2026: TarifAnnuel(2026, 11.5, 6.9, 2.3, 0.8, 72, 81.6)}


@pytest.fixture
def elcom():
    with (
        patch(f"{CF}.async_get_operators", AsyncMock(return_value=OPERATEURS)) as ops,
        patch(f"{CF}.async_get_communes", AsyncMock(return_value=COMMUNES)) as communes,
        patch(f"{CF}.async_get_tarifs", AsyncMock(return_value=TARIFS)) as tarifs,
        patch("custom_components.sinergy.async_setup_entry", AsyncMock(return_value=True)),
    ):
        yield ops, communes, tarifs


async def _init(hass: HomeAssistant, entry: MockConfigEntry):
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    return result


def saisie(**kw) -> dict:
    return {
        OPT_COUT: True,
        OPT_RECHERCHE: "sinergy",
        OPT_CATEGORIE: "H2",
        OPT_TVA: True,
        OPT_ABONNEMENTS: False,
        **kw,
    }


async def test_proposition_par_defaut(hass, mock_entry, elcom) -> None:
    result = await _init(hass, mock_entry)
    defauts = {str(k): k.default() for k in result["data_schema"].schema if callable(k.default)}
    assert defauts[OPT_COUT] is False
    assert defauts[OPT_CATEGORIE] == "H2"
    assert defauts[OPT_TVA] is True


async def test_desactiver(hass, mock_entry, elcom) -> None:
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], saisie(**{OPT_COUT: False})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options[OPT_COUT] is False
    elcom[0].assert_not_called()


async def test_un_gestionnaire_puis_commune(hass, mock_entry, elcom) -> None:
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(result["flow_id"], saisie())
    assert result["step_id"] == "commune"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {OPT_COMMUNE: "6136"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        OPT_COUT: True,
        OPT_RECHERCHE: "sinergy",
        OPT_CATEGORIE: "H2",
        OPT_TVA: True,
        OPT_ABONNEMENTS: False,
        OPT_OPERATEUR: 798,
        OPT_OPERATEUR_NOM: "Sinergy Infrastructure SA",
        OPT_COMMUNE: 6136,
        OPT_COMMUNE_NOM: "Martigny",
    }
    elcom[2].assert_awaited_once()
    assert elcom[2].await_args.args[1:] == (798, "H2", 6136)


async def test_plusieurs_gestionnaires_une_commune(hass, mock_entry, elcom) -> None:
    elcom[1].return_value = {1234: "Ailleurs"}
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], saisie(**{OPT_RECHERCHE: "autre"})
    )
    assert result["step_id"] == "operateur"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {OPT_OPERATEUR: "2"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options[OPT_OPERATEUR_NOM] == "Autre Énergie SA"
    assert mock_entry.options[OPT_COMMUNE] == 1234


async def test_aucun_gestionnaire(hass, mock_entry, elcom) -> None:
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], saisie(**{OPT_RECHERCHE: "inexistant"})
    )
    assert result["errors"] == {OPT_RECHERCHE: "no_operator"}


async def test_elcom_indisponible(hass, mock_entry, elcom) -> None:
    elcom[0].side_effect = ElcomError("panne")
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(result["flow_id"], saisie())
    assert result["errors"] == {"base": "elcom_unavailable"}


async def test_communes_indisponibles(hass, mock_entry, elcom) -> None:
    elcom[1].side_effect = ElcomError("panne")
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(result["flow_id"], saisie())
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "elcom_unavailable"


async def test_pas_de_tarif(hass, mock_entry, elcom) -> None:
    elcom[2].side_effect = ElcomError("vide")
    result = await _init(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(result["flow_id"], saisie())
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {OPT_COMMUNE: "6137"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_tariff"
