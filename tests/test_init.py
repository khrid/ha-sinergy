"""Import des statistiques, capteurs, simulation (dry run), diagnostics, déchargement."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.sinergy import statistic_id_for
from custom_components.sinergy.api import SinergyAuthError, SinergyError
from custom_components.sinergy.const import CONF_STATISTIC_ID, DOMAIN, LEGACY_STATISTIC_ID
from custom_components.sinergy.diagnostics import async_get_config_entry_diagnostics

from .common import METERING_POINT, energy_points

GET_QH = "custom_components.sinergy.SinergyClient.async_get_quarter_hours"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=dt_util.get_time_zone("Europe/Zurich"))


@pytest.fixture(autouse=True)
async def setup_tz(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    await hass.config.async_set_time_zone("Europe/Zurich")
    freezer.move_to(NOW)


@pytest.fixture(autouse=True)
def no_pause():
    with patch("custom_components.sinergy.PAUSE_SECONDS", 0):
        yield


def fake_portal(kwh_per_quarter: float = 0.1):
    """Simule le portail : 96 quarts d'heure par jour demandé."""

    async def _get(metering_point, subject_id, day_from: date, day_to: date, role="1"):
        points = []
        day = day_from
        while day <= day_to:
            points += energy_points(day, kwh_per_quarter)
            day += timedelta(days=1)
        return points

    return AsyncMock(side_effect=_get)


async def setup(hass: HomeAssistant, entry: MockConfigEntry, portal: AsyncMock) -> None:
    entry.add_to_hass(hass)
    with patch(GET_QH, portal):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)


def daily(hass: HomeAssistant, statistic_id: str) -> list[dict]:
    return statistics_during_period(
        hass,
        dt_util.as_utc(NOW - timedelta(days=10)),
        None,
        {statistic_id},
        "day",
        None,
        {"change", "sum"},
    ).get(statistic_id, [])


async def test_import_historique(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    portal = fake_portal(0.1)
    await setup(hass, mock_entry, portal)
    assert mock_entry.state is ConfigEntryState.LOADED

    stat_id = f"{DOMAIN}:{METERING_POINT.lower()}"
    days = await hass.async_add_executor_job(daily, hass, stat_id)
    # history_days = 3 : du 6 au 8 décembre, hier compris, pas aujourd'hui.
    assert [round(d["change"], 3) for d in days] == [9.6, 9.6, 9.6]
    assert round(days[-1]["sum"], 3) == 28.8

    state = hass.states.get("sensor.sinergy_consommation_derniere_journee")
    assert state is not None
    assert float(state.state) == 9.6
    assert state.attributes["jour"] == "2026-12-08"
    assert hass.states.get("sensor.sinergy_derniere_donnee_importee").state.startswith(
        "2026-12-08T22:00"
    )


async def test_reprise_sans_doublon(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    portal = fake_portal(0.1)
    await setup(hass, mock_entry, portal)

    # Le lendemain : seule la nouvelle journée est demandée et ajoutée.
    freezer.move_to(NOW + timedelta(days=1))
    portal.reset_mock()
    with patch(GET_QH, portal):
        await mock_entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)

    assert portal.await_args.args[2] == date(2026, 12, 9)
    days = await hass.async_add_executor_job(daily, hass, f"{DOMAIN}:{METERING_POINT.lower()}")
    assert [round(d["change"], 3) for d in days] == [9.6] * 4
    assert round(days[-1]["sum"], 3) == 38.4


async def test_identifiant_historique_conserve(hass: HomeAssistant, entry_data: dict) -> None:
    """Les installations d'avant 0.3 gardent leur statistique « sinergy:consommation »."""
    data = {k: v for k, v in entry_data.items() if k != CONF_STATISTIC_ID}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=METERING_POINT, data=data)
    assert statistic_id_for(entry) == LEGACY_STATISTIC_ID


async def test_identifiants_refuses_demande_reconnexion(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await setup(hass, mock_entry, AsyncMock(side_effect=SinergyAuthError("refus")))
    assert mock_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_portail_indisponible_reessaie(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await setup(hass, mock_entry, AsyncMock(side_effect=SinergyError("panne")))
    assert mock_entry.state is ConfigEntryState.SETUP_RETRY


async def test_simulation_sans_import(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    portal = fake_portal(0.1)
    await setup(hass, mock_entry, portal)
    stat_id = f"{DOMAIN}:{METERING_POINT.lower()}"
    before = await hass.async_add_executor_job(daily, hass, stat_id)

    with patch(GET_QH, fake_portal(0.2)):
        response = await hass.services.async_call(
            DOMAIN,
            "simulation",
            {"date_debut": "2026-12-01", "date_fin": "2026-12-02"},
            blocking=True,
            return_response=True,
        )
    await async_wait_recording_done(hass)

    assert response["import"] is False
    assert response["intervalles"] == 192
    assert response["heures"] == 48
    assert response["kwh_par_jour"] == {"2026-12-01": 19.2, "2026-12-02": 19.2}
    assert response["kwh_total"] == 38.4
    assert await hass.async_add_executor_job(daily, hass, stat_id) == before


@pytest.mark.parametrize(
    "donnees",
    [
        {"date_debut": "2026-12-02", "date_fin": "2026-12-01"},
        {"date_debut": "2026-10-01", "date_fin": "2026-12-01"},
        {"date_debut": "2026-12-01", "config_entry_id": "inconnu"},
    ],
)
async def test_simulation_parametres_invalides(
    hass: HomeAssistant, mock_entry: MockConfigEntry, donnees: dict
) -> None:
    await setup(hass, mock_entry, fake_portal())
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "simulation", donnees, blocking=True, return_response=True
        )


async def test_simulation_reservee_aux_administrateurs(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_read_only_user: MockUser
) -> None:
    await setup(hass, mock_entry, fake_portal())
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "simulation",
            {"date_debut": "2026-12-01"},
            blocking=True,
            return_response=True,
            context=Context(user_id=hass_read_only_user.id),
        )


async def test_diagnostics_masques(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    await setup(hass, mock_entry, fake_portal())
    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    texte = str(diag)
    for secret in ("mot-de-passe", "client@example.ch", METERING_POINT, "123456", "Rue d'Exemple"):
        assert secret not in texte
    assert diag["entry"]["data"][CONF_PASSWORD] == "**REDACTED**"
    assert diag["data"]["derniere_journee_kwh"] == 9.6


async def test_dechargement_ferme_la_session(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await setup(hass, mock_entry, fake_portal())
    session = mock_entry.runtime_data.client._session
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.NOT_LOADED
    assert session.closed
