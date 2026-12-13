"""Import des statistiques, capteurs, simulation (dry run), diagnostics, déchargement."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import socket
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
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

from custom_components.sinergy import cost_statistic_id, statistic_id_for
from custom_components.sinergy.api import SinergyAuthError, SinergyError, message_injoignable
from custom_components.sinergy.const import CONF_STATISTIC_ID, DOMAIN, LEGACY_STATISTIC_ID
from custom_components.sinergy.diagnostics import async_get_config_entry_diagnostics
from custom_components.sinergy.elcom import ElcomError, TarifAnnuel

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


def fake_portal(kwh_per_quarter: float = 0.1, par_jour: dict[date, float | None] | None = None):
    """Simule le portail : quarts d'heure de chaque jour demandé.

    ``par_jour`` remplace la valeur de certains jours (None = jour absent de la réponse).
    """
    par_jour = par_jour or {}

    async def _get(metering_point, subject_id, day_from: date, day_to: date, role="1"):
        points = []
        day = day_from
        while day <= day_to:
            # Valeur selon le jour RÉEL du quart d'heure (horodaté en début) : le
            # point « 24:00 » d'une réponse appartient au lendemain.
            for t, _ in energy_points(day):
                kwh = par_jour.get(dt_util.as_local(t).date(), kwh_per_quarter)
                if kwh is not None:
                    points.append((t, kwh))
            day += timedelta(days=1)
        return points

    return AsyncMock(side_effect=_get)


async def setup(hass: HomeAssistant, entry: MockConfigEntry, portal: AsyncMock) -> None:
    entry.add_to_hass(hass)
    with patch(GET_QH, portal):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)


def daily(hass: HomeAssistant, statistic_id: str, since: datetime | None = None) -> list[dict]:
    return statistics_during_period(
        hass,
        dt_util.as_utc(since or NOW - timedelta(days=10)),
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

    # Fenêtre de reprise des corrections : les 3 derniers jours importés, puis le nouveau
    # (requête dès la veille : le quart 00:00-00:15 du 6 est dans la réponse du 5).
    assert portal.await_args.args[2] == date(2026, 12, 5)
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


async def refresh_next_day(hass, entry, freezer, portal, days: int = 1) -> None:
    freezer.move_to(NOW + timedelta(days=days))
    with patch(GET_QH, portal):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def test_corrections_du_portail_reprises(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Valeurs estimées corrigées plus tard par le portail : les 3 derniers jours sont repris."""
    await setup(hass, mock_entry, fake_portal(0.1))
    corrige = fake_portal(0.1, {date(2026, 12, 8): 0.2})
    await refresh_next_day(hass, mock_entry, freezer, corrige)

    # Fenêtre de reprise : du 6 au 9 décembre (requête dès le 5) ; seul le 8 change.
    assert corrige.await_args.args[2] == date(2026, 12, 5)
    stat_id = f"{DOMAIN}:{METERING_POINT.lower()}"
    days = await hass.async_add_executor_job(daily, hass, stat_id)
    assert [round(d["change"], 3) for d in days] == [9.6, 9.6, 19.2, 9.6]
    # Totaux recalculés et continus : aucune valeur négative, total final cohérent.
    assert round(days[-1]["sum"], 3) == 48.0
    assert mock_entry.runtime_data.data.heures_corrigees == 24
    assert mock_entry.runtime_data.data.heures_importees == 24


async def test_jour_absent_de_la_reponse_conserve(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Un jour déjà importé, absent d'une réponse ultérieure, garde ses valeurs."""
    await setup(hass, mock_entry, fake_portal(0.1))
    await refresh_next_day(hass, mock_entry, freezer, fake_portal(0.1, {date(2026, 12, 7): None}))

    days = await hass.async_add_executor_job(daily, hass, f"{DOMAIN}:{METERING_POINT.lower()}")
    assert [round(d["change"], 3) for d in days] == [9.6] * 4
    assert round(days[-1]["sum"], 3) == 38.4


@pytest.mark.parametrize(
    ("jour", "quarts"),
    [(date(2026, 3, 29), 92), (date(2026, 10, 25), 100)],
    ids=["heure-d-ete-23h", "heure-d-hiver-25h"],
)
async def test_changement_d_heure(
    hass: HomeAssistant,
    entry_data: dict,
    freezer: FrozenDateTimeFactory,
    jour: date,
    quarts: int,
) -> None:
    freezer.move_to(datetime(jour.year, jour.month, jour.day + 1, 12, tzinfo=NOW.tzinfo))
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=METERING_POINT, data={**entry_data, "history_days": 1}
    )
    await setup(hass, entry, fake_portal(0.1))

    stat_id = f"{DOMAIN}:{METERING_POINT.lower()}"
    since = datetime(jour.year, jour.month, jour.day, tzinfo=NOW.tzinfo) - timedelta(days=1)
    days = await hass.async_add_executor_job(daily, hass, stat_id, since)
    assert [round(d["change"], 3) for d in days] == [round(quarts * 0.1, 3)]
    assert entry.runtime_data.data.heures_importees == quarts // 4


async def test_erreur_reseau_sans_adresse_dans_les_journaux(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """Le message d'erreur réseau d'origine (avec l'adresse appelée) n'est pas journalisé."""
    erreur = aiohttp.ClientConnectionError(f"https://portail.example.ch/x/{METERING_POINT}")
    await setup(hass, mock_entry, AsyncMock(side_effect=erreur))
    assert mock_entry.state is ConfigEntryState.SETUP_RETRY
    assert METERING_POINT not in caplog.text


TARIFS = {
    2026: TarifAnnuel(2026, 11.5, 6.9, 2.3, 0.8, 72.0, 81.6),  # 21,5 ct hors TVA (sans Swissgrid)
    2027: TarifAnnuel(2027, 11.4, 5.2, 2.3, 0.8, 72.0, 74.4),
}
GET_TARIFS = "custom_components.sinergy.async_get_tarifs"


@pytest.fixture
def entry_cout(entry_data: dict) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Rue d'Exemple 1",
        unique_id=METERING_POINT,
        data=entry_data,
        options={
            "cout": True,
            "operateur": 798,
            "operateur_nom": "Sinergy Infrastructure SA",
            "commune": 6136,
            "commune_nom": "Martigny",
            "categorie": "H2",
            "tva": False,
        },
    )


async def test_cout_calcule(hass: HomeAssistant, entry_cout: MockConfigEntry) -> None:
    with patch(GET_TARIFS, AsyncMock(return_value=TARIFS)) as tarifs:
        await setup(hass, entry_cout, fake_portal(0.1))
    await async_wait_recording_done(hass)
    assert tarifs.await_args.args[1:] == (798, "H2", 6136)

    cout_id = cost_statistic_id(f"{DOMAIN}:{METERING_POINT.lower()}")
    days = await hass.async_add_executor_job(daily, hass, cout_id)
    # 9,6 kWh par jour à 0,215 CHF = 2,064 CHF
    assert [round(d["change"], 3) for d in days] == [2.064, 2.064, 2.064]
    assert round(days[-1]["sum"], 3) == 6.192

    prix = hass.states.get("sensor.sinergy_prix_du_kwh")
    assert float(prix.state) == 0.215
    assert prix.attributes["prix_annee_suivante"] == 0.197
    assert prix.attributes["frais_comptage_chf_an"] == 81.6
    assert float(hass.states.get("sensor.sinergy_cout_derniere_journee").state) == 2.06


async def test_cout_avec_tva_et_correction(
    hass: HomeAssistant, entry_cout: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    entry_cout = MockConfigEntry(
        domain=DOMAIN,
        unique_id=METERING_POINT,
        data=dict(entry_cout.data),
        options={**entry_cout.options, "tva": True},
    )
    with patch(GET_TARIFS, AsyncMock(return_value=TARIFS)):
        await setup(hass, entry_cout, fake_portal(0.1))
        await refresh_next_day(
            hass, entry_cout, freezer, fake_portal(0.1, {date(2026, 12, 8): 0.2})
        )
    await async_wait_recording_done(hass)
    cout_id = cost_statistic_id(f"{DOMAIN}:{METERING_POINT.lower()}")
    days = await hass.async_add_executor_job(daily, hass, cout_id)
    jour = round(9.6 * 0.215 * 1.081, 3)
    assert [round(d["change"], 3) for d in days] == [jour, jour, round(jour * 2, 3), jour]


async def test_elcom_indisponible_n_empeche_pas_l_import(
    hass: HomeAssistant, entry_cout: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    with patch(GET_TARIFS, AsyncMock(side_effect=ElcomError("panne"))):
        await setup(hass, entry_cout, fake_portal(0.1))
    assert entry_cout.state is ConfigEntryState.LOADED
    assert "Tarifs ElCom indisponibles" in caplog.text
    days = await hass.async_add_executor_job(daily, hass, f"{DOMAIN}:{METERING_POINT.lower()}")
    assert len(days) == 3
    assert hass.states.get("sensor.sinergy_prix_du_kwh").state == "unknown"


async def test_simulation_avec_cout(hass: HomeAssistant, entry_cout: MockConfigEntry) -> None:
    with patch(GET_TARIFS, AsyncMock(return_value=TARIFS)):
        await setup(hass, entry_cout, fake_portal(0.1))
    with patch(GET_QH, fake_portal(0.1)):
        response = await hass.services.async_call(
            DOMAIN, "simulation", {"date_debut": "2026-12-01"}, blocking=True, return_response=True
        )
    assert response["chf_par_jour"] == {"2026-12-01": 2.06}
    assert response["chf_total"] == 2.06


async def test_sans_option_cout_pas_de_capteur_de_prix(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await setup(hass, mock_entry, fake_portal())
    assert hass.states.get("sensor.sinergy_prix_du_kwh") is None


async def test_cout_avec_abonnements(hass: HomeAssistant, entry_cout: MockConfigEntry) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=METERING_POINT,
        data=dict(entry_cout.data),
        options={**entry_cout.options, "abonnements": True},
    )
    with patch(GET_TARIFS, AsyncMock(return_value=TARIFS)):
        await setup(hass, entry, fake_portal(0.1))
    await async_wait_recording_done(hass)
    cout_id = cost_statistic_id(f"{DOMAIN}:{METERING_POINT.lower()}")
    days = await hass.async_add_executor_job(daily, hass, cout_id)
    # 2,064 CHF d'énergie + 153,60 CHF / 365 jours d'abonnements
    attendu = round(2.064 + 153.6 / 365, 3)
    assert [round(d["change"], 3) for d in days] == [attendu] * 3


def _erreur_dns() -> aiohttp.ClientError:
    dns = getattr(aiohttp, "ClientConnectorDNSError", aiohttp.ClientConnectorError)
    return dns(MagicMock(), socket.gaierror(-3, "Temporary failure in name resolution"))


@pytest.mark.parametrize(
    ("erreur", "attendu"),
    [
        (_erreur_dns(), "introuvable (DNS)"),
        (
            aiohttp.ClientConnectorError(MagicMock(), socket.gaierror(-2, "x")),
            "introuvable (DNS)",
        ),
        (
            aiohttp.ClientConnectorError(MagicMock(), ConnectionRefusedError()),
            "connexion impossible",
        ),
        (TimeoutError(), "délai dépassé"),
        (aiohttp.ServerDisconnectedError(), "coupée par le serveur"),
        (aiohttp.ClientPayloadError("x"), "injoignable (ClientPayloadError)"),
    ],
)
def test_message_injoignable(erreur: BaseException, attendu: str) -> None:
    message = message_injoignable(erreur)
    assert attendu in message
    assert message.startswith("Serveur Sinergy")


async def refresh(hass: HomeAssistant, entry: MockConfigEntry, portal: AsyncMock) -> None:
    with patch(GET_QH, portal):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def test_echec_passager_puis_retour(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """Coupure réseau : données gardées, nouvel essai rapproché, puis retour à la normale."""
    await setup(hass, mock_entry, fake_portal())
    coordinator = mock_entry.runtime_data
    jour = "sensor.sinergy_consommation_derniere_journee"
    portail = "binary_sensor.sinergy_portail_joignable"
    valeur = hass.states.get(jour).state
    assert hass.states.get(portail).state == "on"

    panne = AsyncMock(side_effect=_erreur_dns())
    caplog.clear()
    await refresh(hass, mock_entry, panne)
    assert hass.states.get(jour).state == valeur
    etat = hass.states.get(portail)
    assert etat.state == "off"
    assert "introuvable (DNS)" in etat.attributes["erreur"]
    assert etat.attributes["echecs_consecutifs"] == 1
    assert coordinator.update_interval == timedelta(minutes=10)
    assert "nouvel essai dans 10 min" in caplog.text
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
    assert METERING_POINT not in caplog.text

    await refresh(hass, mock_entry, panne)
    assert hass.states.get(jour).state == valeur
    assert coordinator.update_interval == timedelta(minutes=30)

    # Troisième échec : l'erreur remonte, les capteurs de données deviennent indisponibles,
    # le capteur de joignabilité reste lisible.
    await refresh(hass, mock_entry, panne)
    assert hass.states.get(jour).state == "unavailable"
    assert hass.states.get(portail).state == "off"
    assert coordinator.update_interval == timedelta(hours=1)

    await refresh(hass, mock_entry, fake_portal())
    assert hass.states.get(jour).state == valeur
    etat = hass.states.get(portail)
    assert etat.state == "on"
    assert etat.attributes["erreur"] is None
    assert etat.attributes["echecs_consecutifs"] == 0
    assert etat.attributes["derniere_reussite"] is not None
    assert coordinator.update_interval == timedelta(hours=6)


async def test_intervalle_plafonne(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Après de nombreux échecs, l'intervalle ne dépasse pas l'intervalle normal."""
    await setup(hass, mock_entry, fake_portal())
    panne = AsyncMock(side_effect=SinergyError("Erreur API HTTP 503 (x)"))
    for _ in range(6):
        await refresh(hass, mock_entry, panne)
    coordinator = mock_entry.runtime_data
    assert coordinator.update_interval == timedelta(hours=2)
    assert (
        "HTTP 503"
        in hass.states.get("binary_sensor.sinergy_portail_joignable").attributes["erreur"]
    )


async def test_horodatage_en_debut_de_quart_d_heure(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Le portail horodate le DÉBUT du quart d'heure (vu le 11.12.2026 : une recharge
    de 11 kW démarrée à 20:16 était rangée dès 20:00 quand on lisait une fin)."""
    zurich = NOW.tzinfo
    debut_charge = datetime(2026, 12, 7, 20, 15, tzinfo=zurich)
    fin_charge = datetime(2026, 12, 8, 0, 15, tzinfo=zurich)

    async def _get(metering_point, subject_id, day_from: date, day_to: date, role="1"):
        points = []
        day = day_from
        while day <= day_to:
            for t, _ in energy_points(day):
                points.append((t, 2.75 if debut_charge <= t < fin_charge else 0.0))
            day += timedelta(days=1)
        return points

    await setup(hass, mock_entry, AsyncMock(side_effect=_get))
    stat_id = f"{DOMAIN}:{METERING_POINT.lower()}"
    heures = await hass.async_add_executor_job(
        lambda: statistics_during_period(
            hass,
            dt_util.as_utc(datetime(2026, 12, 7, 19, tzinfo=zurich)),
            dt_util.as_utc(datetime(2026, 12, 8, 2, tzinfo=zurich)),
            {stat_id},
            "hour",
            None,
            {"change"},
        )[stat_id]
    )
    par_heure = {
        dt_util.as_local(dt_util.utc_from_timestamp(h["start"])).hour: round(h["change"], 2)
        for h in heures
    }
    # 20:15-21:00 = 3 quarts ; 00:00-00:15 du 8 = 1 quart, venu de la réponse du 7 (« 24:00 »).
    assert par_heure == {19: 0.0, 20: 8.25, 21: 11.0, 22: 11.0, 23: 11.0, 0: 2.75, 1: 0.0}


async def test_avertissement_consommation_a_zero(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Le portail remplace les mesures non reçues par 0 (vu le 11.12.2026) : au-delà de
    6 h de zéros en fin de données, réparation et capteur de problème ; levés au retour."""
    from homeassistant.helpers import issue_registry as ir

    zurich = NOW.tzinfo
    coupure = datetime(2026, 12, 8, 5, 45, tzinfo=zurich)

    async def _get(metering_point, subject_id, day_from: date, day_to: date, role="1"):
        points = []
        day = day_from
        while day <= day_to:
            points += [(t, 0.0 if t >= coupure else 0.1) for t, _ in energy_points(day)]
            day += timedelta(days=1)
        return points

    await setup(hass, mock_entry, AsyncMock(side_effect=_get))
    issue_id = f"donnees_a_zero_{mock_entry.entry_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["depuis"] == "08.12.2026 05:45"
    assert issue.translation_placeholders["heures"] == "18"
    state = hass.states.get("binary_sensor.sinergy_donnees_manquantes")
    assert state.state == "on"
    assert state.attributes["heures"] == 18.25

    # Le lendemain, les vraies valeurs reviennent : tout est levé.
    await refresh_next_day(hass, mock_entry, freezer, fake_portal(0.1))
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert hass.states.get("binary_sensor.sinergy_donnees_manquantes").state == "off"


async def test_pas_d_avertissement_pour_quelques_heures_a_zero(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Moins de 6 h à 0 kWh en fin de données : pas d'avertissement."""
    from homeassistant.helpers import issue_registry as ir

    zurich = NOW.tzinfo
    coupure = datetime(2026, 12, 8, 20, 0, tzinfo=zurich)

    async def _get(metering_point, subject_id, day_from: date, day_to: date, role="1"):
        points = []
        day = day_from
        while day <= day_to:
            points += [(t, 0.0 if t >= coupure else 0.1) for t, _ in energy_points(day)]
            day += timedelta(days=1)
        return points

    await setup(hass, mock_entry, AsyncMock(side_effect=_get))
    issue_id = f"donnees_a_zero_{mock_entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert hass.states.get("binary_sensor.sinergy_donnees_manquantes").state == "off"
