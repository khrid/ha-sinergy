"""Intégration Sinergy : importe la courbe de charge officielle (quart d'heure) du portail
client dans les statistiques long terme de Home Assistant (statistique externe
« sinergy:consommation », en kWh par heure, utilisable dans le tableau Énergie)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging

import aiohttp
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform, UnitOfEnergy
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .api import SinergyAuthError, SinergyClient, SinergyError
from .const import (
    CHUNK_DAYS,
    CONF_HISTORY_DAYS,
    CONF_METERING_POINT,
    CONF_PORTAL,
    CONF_ROLE,
    CONF_STATISTIC_ID,
    CONF_SUBJECT_ID,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_PORTAL,
    DEFAULT_ROLE,
    DOMAIN,
    LEGACY_STATISTIC_ID,
    PAUSE_SECONDS,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]


@dataclass
class SinergyData:
    """Résultat d'une mise à jour."""

    derniere_journee: date | None = None
    derniere_journee_kwh: float | None = None
    derniere_heure_importee: datetime | None = None
    heures_importees: int = 0
    jours: dict[date, float] = field(default_factory=dict)


def statistic_id_for(entry: ConfigEntry) -> str:
    """Statistique de l'entrée (l'ancienne, unique, pour les installations d'avant 0.3)."""
    return entry.data.get(CONF_STATISTIC_ID, LEGACY_STATISTIC_ID)


def _metadata(statistic_id: str, name: str) -> StatisticMetaData:
    meta: dict = {
        "has_sum": True,
        "name": name,
        "source": DOMAIN,
        "statistic_id": statistic_id,
        "unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
        "unit_class": "energy",
    }
    try:  # HA 2025.4+ : mean_type remplace has_mean
        from homeassistant.components.recorder.models import StatisticMeanType

        meta["mean_type"] = StatisticMeanType.NONE
    except ImportError:
        meta["has_mean"] = False
    return meta  # type: ignore[return-value]


class SinergyCoordinator(DataUpdateCoordinator[SinergyData]):
    """Télécharge les jours manquants (jusqu'à hier) et les ajoute aux statistiques."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SinergyClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(hours=6),
        )
        self.client = client
        self.metering_point: str = entry.data[CONF_METERING_POINT]
        self.subject_id: str = str(entry.data[CONF_SUBJECT_ID])
        self.role: str = str(entry.data.get(CONF_ROLE, DEFAULT_ROLE))
        self.history_days: int = int(entry.data.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
        self.statistic_id: str = statistic_id_for(entry)
        self.statistic_name = f"{entry.title} consommation (officielle)"

    async def _async_update_data(self) -> SinergyData:
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, self.statistic_id, True, {"sum"}
        )
        today = dt_util.now().date()
        hier = today - timedelta(days=1)
        if last.get(self.statistic_id):
            row = last[self.statistic_id][0]
            last_start = dt_util.utc_from_timestamp(row["start"])
            running_sum = float(row["sum"] or 0)
            debut = dt_util.as_local(last_start + timedelta(hours=1)).date()
        else:
            last_start = None
            running_sum = 0.0
            debut = today - timedelta(days=self.history_days)

        data = SinergyData(derniere_heure_importee=last_start)
        if self.data:
            data.derniere_journee = self.data.derniere_journee
            data.derniere_journee_kwh = self.data.derniere_journee_kwh

        jour = debut
        while jour <= hier:
            fin = min(jour + timedelta(days=CHUNK_DAYS - 1), hier)
            try:
                points = await self.client.async_get_quarter_hours(
                    self.metering_point, self.subject_id, jour, fin, self.role
                )
            except SinergyAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (TimeoutError, SinergyError, aiohttp.ClientError) as err:
                raise UpdateFailed(f"Portail Sinergy : {err}") from err

            # Quart d'heure horodaté en fin d'intervalle : 00:15 = 00:00-00:15.
            heures: dict[datetime, float] = defaultdict(float)
            for fin_intervalle, kwh_q in points:
                debut_intervalle = fin_intervalle - timedelta(minutes=15)
                if dt_util.as_local(debut_intervalle).date() > fin:
                    continue
                heure = dt_util.as_utc(debut_intervalle).replace(minute=0, second=0, microsecond=0)
                if last_start is not None and heure <= last_start:
                    continue
                heures[heure] += kwh_q

            stats: list[StatisticData] = []
            for heure in sorted(heures):
                kwh = round(heures[heure], 4)
                running_sum = round(running_sum + kwh, 4)
                stats.append({"start": heure, "state": kwh, "sum": running_sum})
                j = dt_util.as_local(heure).date()
                data.jours[j] = round(data.jours.get(j, 0) + kwh, 3)
            if stats:
                async_add_external_statistics(
                    self.hass, _metadata(self.statistic_id, self.statistic_name), stats
                )
                last_start = stats[-1]["start"]
                data.derniere_heure_importee = last_start
                data.heures_importees += len(stats)

            jour = fin + timedelta(days=1)
            if jour <= hier:
                await asyncio.sleep(PAUSE_SECONDS)

        if data.jours:
            derniere = max(data.jours)
            data.derniere_journee = derniere
            data.derniere_journee_kwh = data.jours[derniere]
        if data.heures_importees:
            _LOGGER.info("Sinergy : %s heures importées", data.heures_importees)
        return data


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SERVICE_SIMULATION = "simulation"
SIMULATION_SCHEMA = vol.Schema(
    {
        vol.Optional("config_entry_id"): cv.string,
        vol.Required("date_debut"): cv.date,
        vol.Optional("date_fin"): cv.date,
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Enregistre l'action de simulation (dry run)."""

    async def simulation(call: ServiceCall) -> ServiceResponse:
        """Récupère une période sur le portail et renvoie le résultat SANS rien importer."""
        # Données de consommation : réservé aux administrateurs.
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=call.context)
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if entry_id := call.data.get("config_entry_id"):
            entries = [e for e in entries if e.entry_id == entry_id]
        if not entries:
            raise ServiceValidationError("Intégration Sinergy non chargée")
        if len(entries) > 1:
            raise ServiceValidationError("Plusieurs compteurs : précise config_entry_id")
        coordinator: SinergyCoordinator = entries[0].runtime_data
        debut: date = call.data["date_debut"]
        fin: date = call.data.get("date_fin", debut)
        if fin < debut or (fin - debut).days > 30:
            raise ServiceValidationError("Période invalide (31 jours au maximum)")
        try:
            points = await coordinator.client.async_get_quarter_hours(
                coordinator.metering_point, coordinator.subject_id, debut, fin, coordinator.role
            )
        except (TimeoutError, SinergyAuthError, SinergyError, aiohttp.ClientError) as err:
            raise HomeAssistantError(f"Portail Sinergy : {err}") from err
        jours: dict[str, float] = defaultdict(float)
        heures: set[datetime] = set()
        for fin_intervalle, kwh_q in points:
            debut_intervalle = fin_intervalle - timedelta(minutes=15)
            jours[dt_util.as_local(debut_intervalle).date().isoformat()] += kwh_q
            heures.add(dt_util.as_utc(debut_intervalle).replace(minute=0, second=0, microsecond=0))
        return {
            "import": False,
            "periode": f"{debut.isoformat()} → {fin.isoformat()}",
            "intervalles": len(points),
            "heures": len(heures),
            "premier": points[0][0].isoformat() if points else None,
            "dernier": points[-1][0].isoformat() if points else None,
            "kwh_par_jour": {j: round(v, 3) for j, v in sorted(jours.items())},
            "kwh_total": round(sum(jours.values()), 3),
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SIMULATION,
        simulation,
        schema=SIMULATION_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Configure l'intégration à partir de l'entrée de configuration."""
    # Session propre à l'entrée (cookies de connexion isolés), fermée au déchargement.
    session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
    entry.async_on_unload(session.close)
    client = SinergyClient(
        session,
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        entry.data.get(CONF_PORTAL, DEFAULT_PORTAL),
    )
    coordinator = SinergyCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Décharge l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
