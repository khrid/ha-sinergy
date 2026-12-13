"""Intégration Sinergy : importe la courbe de charge officielle (quart d'heure) du portail
client dans les statistiques long terme de Home Assistant (kWh par heure, utilisable dans
le tableau Énergie) et, en option, son coût d'après les tarifs officiels de l'ElCom."""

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
    statistics_during_period,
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
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .api import SinergyAuthError, SinergyClient, SinergyError, message_injoignable
from .const import (
    ZEROS_ALERTE_HEURES,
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
    FAILURES_BEFORE_UNAVAILABLE,
    LEGACY_STATISTIC_ID,
    OPT_ABONNEMENTS,
    OPT_CATEGORIE,
    OPT_COMMUNE,
    OPT_COUT,
    OPT_OPERATEUR,
    OPT_TVA,
    PAUSE_SECONDS,
    REIMPORT_DAYS,
    RETRY_MINUTES,
    TARIFS_MAX_AGE_HOURS,
    UPDATE_INTERVAL_HOURS,
)
from .elcom import ElcomError, TarifAnnuel, async_get_tarifs

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
UPDATE_INTERVAL = timedelta(hours=UPDATE_INTERVAL_HOURS)


@dataclass
class SinergyData:
    """Résultat d'une mise à jour."""

    derniere_journee: date | None = None
    derniere_journee_kwh: float | None = None
    derniere_heure_importee: datetime | None = None
    heures_importees: int = 0
    heures_corrigees: int = 0
    jours: dict[date, float] = field(default_factory=dict)
    derniere_journee_chf: float | None = None
    # Début de la suite de quarts d'heure à 0 kWh en fin de données (None = pas d'anomalie).
    zeros_depuis: datetime | None = None
    zeros_heures: float = 0.0


def statistic_id_for(entry: ConfigEntry) -> str:
    """Statistique de l'entrée (l'ancienne, unique, pour les installations d'avant 0.3)."""
    return entry.data.get(CONF_STATISTIC_ID, LEGACY_STATISTIC_ID)


def cost_statistic_id(statistic_id: str) -> str:
    """Statistique de coût associée (CHF par heure)."""
    return f"{statistic_id}_cout"


def _metadata(statistic_id: str, name: str, cout: bool = False) -> StatisticMetaData:
    meta: dict = {
        "has_sum": True,
        "name": name,
        "source": DOMAIN,
        "statistic_id": statistic_id,
        "unit_of_measurement": "CHF" if cout else UnitOfEnergy.KILO_WATT_HOUR,
        "unit_class": None if cout else "energy",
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
            update_interval=UPDATE_INTERVAL,
        )
        # Joignabilité du portail (capteur « Portail joignable »).
        self.echecs = 0
        self.derniere_erreur: str | None = None
        self.derniere_reussite: datetime | None = None
        self.derniere_tentative: datetime | None = None
        self.client = client
        self.metering_point: str = entry.data[CONF_METERING_POINT]
        self.subject_id: str = str(entry.data[CONF_SUBJECT_ID])
        self.role: str = str(entry.data.get(CONF_ROLE, DEFAULT_ROLE))
        self.history_days: int = int(entry.data.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
        self.statistic_id: str = statistic_id_for(entry)
        self.statistic_name = f"{entry.title} consommation (officielle)"
        # Coût (option) : tarifs officiels ElCom, relus une fois par jour.
        options = entry.options
        self.cout_actif: bool = bool(options.get(OPT_COUT)) and bool(options.get(OPT_OPERATEUR))
        self.operateur: int | None = options.get(OPT_OPERATEUR)
        self.commune: int | None = options.get(OPT_COMMUNE)
        self.categorie: str = options.get(OPT_CATEGORIE, "H2")
        self.tva: bool = bool(options.get(OPT_TVA, True))
        self.abonnements: bool = bool(options.get(OPT_ABONNEMENTS, False))
        self.tarifs: dict[int, TarifAnnuel] = {}
        self._tarifs_lus: datetime | None = None
        # Au chargement, le coût est recalculé sur tout l'historique (tarifs ou options
        # éventuellement modifiés) ; ensuite seulement sur la fenêtre de reprise.
        self._cout_complet = True

    def prix_chf_kwh(self, jour: date) -> float | None:
        """Prix variable du kWh (CHF) à une date, selon les options de TVA."""
        tarif = self.tarifs.get(jour.year)
        return tarif.prix_chf_kwh(self.tva) if tarif else None

    async def _async_update_tarifs(self) -> None:
        maintenant = dt_util.utcnow()
        if self._tarifs_lus and maintenant - self._tarifs_lus < timedelta(
            hours=TARIFS_MAX_AGE_HOURS
        ):
            return
        try:
            self.tarifs = await async_get_tarifs(
                async_get_clientsession(self.hass), self.operateur, self.categorie, self.commune
            )
            self._tarifs_lus = maintenant
        except ElcomError as err:
            # Les tarifs ne doivent pas bloquer l'import de la consommation.
            _LOGGER.warning("Tarifs ElCom indisponibles, coût non mis à jour : %s", err)

    async def _async_lire_cout(
        self, fenetre: datetime | None
    ) -> tuple[datetime | None, float, dict[datetime, float]]:
        """Point de départ du calcul du coût, lu AVANT toute écriture de la mise à jour.

        Renvoie (première heure à calculer, somme du coût juste avant, consommation déjà
        enregistrée à reprendre). Recalcul complet au chargement ou s'il manque des heures.
        """
        recorder = get_instance(self.hass)
        cout_id = cost_statistic_id(self.statistic_id)
        derniere = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, cout_id, True, {"sum"}
        )
        complet = self._cout_complet or fenetre is None or not derniere.get(cout_id)
        if not complet:
            fin_cout = dt_util.utc_from_timestamp(derniere[cout_id][0]["start"])
            complet = fin_cout < fenetre - timedelta(hours=1)
        if complet:
            lignes = await recorder.async_add_executor_job(
                statistics_during_period,
                self.hass,
                dt_util.utc_from_timestamp(0),
                None,
                {self.statistic_id},
                "hour",
                None,
                {"state"},
            )
            historique = {
                dt_util.utc_from_timestamp(ligne["start"]): float(ligne["state"] or 0)
                for ligne in lignes.get(self.statistic_id, [])
            }
            return None, 0.0, historique
        lignes = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            fenetre - timedelta(hours=1),
            fenetre,
            {cout_id},
            "hour",
            None,
            {"sum"},
        )
        avant = lignes.get(cout_id, [])
        return fenetre, float(avant[0]["sum"] or 0) if avant else 0.0, {}

    def _ecrire_cout(
        self, depuis: datetime | None, somme: float, consommation: dict[datetime, float]
    ) -> None:
        """Écrit la statistique de coût (CHF par heure) à partir de la consommation."""
        stats: list[StatisticData] = []
        for heure in sorted(consommation):
            if depuis and heure < depuis:
                continue
            tarif = self.tarifs.get(dt_util.as_local(heure).year)
            if tarif is None:
                continue  # année sans tarif publié
            chf = consommation[heure] * tarif.prix_chf_kwh(self.tva)
            if self.abonnements:
                chf += tarif.abonnements_chf_heure(self.tva)
            chf = round(chf, 5)
            somme = round(somme + chf, 5)
            stats.append({"start": heure, "state": chf, "sum": somme})
        cout_id = cost_statistic_id(self.statistic_id)
        nom = self.statistic_name.replace("consommation", "coût")
        for i in range(0, len(stats), 5000):
            async_add_external_statistics(
                self.hass, _metadata(cout_id, nom, cout=True), stats[i : i + 5000]
            )
        self._cout_complet = False

    async def _async_update_data(self) -> SinergyData:
        """Mise à jour ; en cas d'échec, nouvel essai rapproché.

        Un échec passager (portail ou réseau) ne rend pas les capteurs indisponibles :
        les données précédentes sont gardées et l'échec est signalé par le capteur
        « Portail joignable ». Au-delà de FAILURES_BEFORE_UNAVAILABLE échecs consécutifs,
        l'erreur remonte normalement.
        """
        self.derniere_tentative = dt_util.utcnow()
        try:
            data = await self._async_importer()
        except UpdateFailed as err:
            self.echecs += 1
            self.derniere_erreur = str(err)
            minutes = RETRY_MINUTES[min(self.echecs, len(RETRY_MINUTES)) - 1]
            self.update_interval = min(timedelta(minutes=minutes), UPDATE_INTERVAL)
            message = f"{err} (nouvel essai dans {minutes} min)"
            if self.data is not None and self.echecs < FAILURES_BEFORE_UNAVAILABLE:
                _LOGGER.warning("%s", message)
                return self.data
            raise UpdateFailed(message) from None
        if self.echecs:
            _LOGGER.info("Portail Sinergy de nouveau joignable après %s échec(s)", self.echecs)
        self.echecs = 0
        self.derniere_erreur = None
        self.derniere_reussite = self.derniere_tentative
        self.update_interval = UPDATE_INTERVAL
        return data

    @property
    def prochain_essai(self) -> datetime | None:
        """Heure approximative de la prochaine tentative."""
        if self.derniere_tentative is None or self.update_interval is None:
            return None
        return self.derniere_tentative + self.update_interval

    async def _async_importer(self) -> SinergyData:
        recorder = get_instance(self.hass)
        last = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, self.statistic_id, True, {"sum"}
        )
        today = dt_util.now().date()
        hier = today - timedelta(days=1)
        # Heures déjà importées dans la fenêtre de reprise : le portail peut corriger des
        # valeurs estimées quelques jours plus tard, on réimporte donc les derniers jours.
        existantes: dict[datetime, float] = {}
        running_sum = 0.0
        fenetre: datetime | None = None
        if last.get(self.statistic_id):
            last_start = dt_util.utc_from_timestamp(last[self.statistic_id][0]["start"])
            debut = dt_util.as_local(last_start).date() - timedelta(days=REIMPORT_DAYS - 1)
            fenetre = dt_util.as_utc(dt_util.start_of_local_day(debut))
            lignes = await recorder.async_add_executor_job(
                statistics_during_period,
                self.hass,
                fenetre - timedelta(hours=1),
                None,
                {self.statistic_id},
                "hour",
                None,
                {"state", "sum"},
            )
            for ligne in lignes.get(self.statistic_id, []):
                heure = dt_util.utc_from_timestamp(ligne["start"])
                if heure < fenetre:
                    running_sum = float(ligne["sum"] or 0)
                else:
                    existantes[heure] = float(ligne["state"] or 0)
        else:
            last_start = None
            debut = today - timedelta(days=self.history_days)

        data = SinergyData(derniere_heure_importee=last_start)
        # Coût : point de départ lu avant d'écrire quoi que ce soit.
        base_cout: tuple[datetime | None, float, dict[datetime, float]] | None = None
        if self.cout_actif:
            await self._async_update_tarifs()
            if self.tarifs:
                base_cout = await self._async_lire_cout(fenetre)
        ecrites: dict[datetime, float] = {}
        if self.data:
            data.derniere_journee = self.data.derniere_journee
            data.derniere_journee_kwh = self.data.derniere_journee_kwh

        # Premier, dernier et dernier quart d'heure non nul reçus (UTC).
        premier_point: datetime | None = None
        dernier_point: datetime | None = None
        dernier_non_nul: datetime | None = None

        jour = debut
        while jour <= hier:
            fin = min(jour + timedelta(days=CHUNK_DAYS - 1), hier)
            try:
                # Un jour de plus en amont : le portail range le quart d'heure
                # 00:00-00:15 d'un jour dans la réponse de la veille (horodaté 24:00).
                points = await self.client.async_get_quarter_hours(
                    self.metering_point, self.subject_id, jour - timedelta(days=1), fin, self.role
                )
            except SinergyAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except SinergyError as err:
                raise UpdateFailed(f"Portail Sinergy : {err}") from err
            except (aiohttp.ClientError, TimeoutError) as err:
                # Pas le message d'origine : il peut contenir l'adresse appelée (point de mesure).
                # « from None » : la trace d'origine contiendrait aussi cette adresse.
                raise UpdateFailed(message_injoignable(err)) from None

            # Quart d'heure horodaté en DÉBUT d'intervalle : 20:15 = 20:15-20:30.
            # (Vérifié le 11.12.2026 sur une recharge de 11 kW démarrée à 20:16 :
            # lu comme une fin d'intervalle, tout était avancé de 15 min.)
            debut_tranche = dt_util.as_utc(dt_util.start_of_local_day(jour))
            fin_tranche = dt_util.as_utc(dt_util.start_of_local_day(fin + timedelta(days=1)))
            recues: dict[datetime, float] = defaultdict(float)
            for debut_q, kwh_q in points:
                debut_intervalle = dt_util.as_utc(debut_q)
                if debut_intervalle < debut_tranche or debut_intervalle >= fin_tranche:
                    continue
                heure = debut_intervalle.replace(minute=0, second=0, microsecond=0)
                recues[heure] += kwh_q
                if premier_point is None or debut_intervalle < premier_point:
                    premier_point = debut_intervalle
                if dernier_point is None or debut_intervalle > dernier_point:
                    dernier_point = debut_intervalle
                if kwh_q > 0 and (dernier_non_nul is None or debut_intervalle > dernier_non_nul):
                    dernier_non_nul = debut_intervalle

            # Heures absentes de la réponse mais déjà importées : valeur conservée.
            heures = set(recues) | {h for h in existantes if debut_tranche <= h < fin_tranche}
            stats: list[StatisticData] = []
            for heure in sorted(heures):
                kwh = round(recues[heure] if heure in recues else existantes[heure], 4)
                if heure in existantes and heure in recues and abs(existantes[heure] - kwh) > 5e-4:
                    data.heures_corrigees += 1
                running_sum = round(running_sum + kwh, 4)
                stats.append({"start": heure, "state": kwh, "sum": running_sum})
                ecrites[heure] = kwh
                j = dt_util.as_local(heure).date()
                data.jours[j] = round(data.jours.get(j, 0) + kwh, 3)
                if last_start is None or heure > last_start:
                    data.heures_importees += 1
            if stats:
                async_add_external_statistics(
                    self.hass, _metadata(self.statistic_id, self.statistic_name), stats
                )
                data.derniere_heure_importee = stats[-1]["start"]

            jour = fin + timedelta(days=1)
            if jour <= hier:
                await asyncio.sleep(PAUSE_SECONDS)

        self._verifier_zeros(data, premier_point, dernier_point, dernier_non_nul)
        if data.jours:
            derniere = max(data.jours)
            data.derniere_journee = derniere
            data.derniere_journee_kwh = data.jours[derniere]
        if base_cout is not None:
            depuis, somme_cout, historique = base_cout
            self._ecrire_cout(depuis, somme_cout, {**historique, **ecrites})
            if data.derniere_journee and data.derniere_journee_kwh is not None:
                prix = self.prix_chf_kwh(data.derniere_journee)
                if prix is not None:
                    data.derniere_journee_chf = round(data.derniere_journee_kwh * prix, 2)
        if data.heures_importees or data.heures_corrigees:
            _LOGGER.info(
                "Sinergy : %s heures importées, %s corrigées par le portail",
                data.heures_importees,
                data.heures_corrigees,
            )
        return data


    def _verifier_zeros(
        self,
        data: SinergyData,
        premier: datetime | None,
        dernier: datetime | None,
        dernier_non_nul: datetime | None,
    ) -> None:
        """Avertit si les données se terminent par une longue suite de zéros.

        Le portail ne marque pas les mesures manquantes : il les remplace par 0.
        """
        issue_id = f"donnees_a_zero_{self.config_entry.entry_id}"
        if dernier is None:
            return  # Rien reçu : on ne conclut rien.
        quart = timedelta(minutes=15)
        depuis = dernier_non_nul + quart if dernier_non_nul is not None else premier
        duree_h = (dernier + quart - depuis).total_seconds() / 3600 if depuis else 0.0
        if depuis is None or duree_h < ZEROS_ALERTE_HEURES:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        data.zeros_depuis = depuis
        data.zeros_heures = round(duree_h, 2)
        local = dt_util.as_local(depuis)
        _LOGGER.warning(
            "Sinergy : consommation à 0 kWh depuis le %s (%.0f h) : mesures probablement "
            "manquantes chez le gestionnaire de réseau",
            local.strftime("%d.%m.%Y %H:%M"),
            duree_h,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="donnees_a_zero",
            translation_placeholders={
                "depuis": local.strftime("%d.%m.%Y %H:%M"),
                "heures": f"{duree_h:.0f}",
                "titre": self.config_entry.title,
            },
        )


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
                coordinator.metering_point,
                coordinator.subject_id,
                debut - timedelta(days=1),
                fin,
                coordinator.role,
            )
        except (SinergyAuthError, SinergyError) as err:
            raise HomeAssistantError(f"Portail Sinergy : {err}") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                f"Portail Sinergy injoignable ({type(err).__name__})"
            ) from None
        jours: dict[str, float] = defaultdict(float)
        heures: set[datetime] = set()
        # Horodatage = début du quart d'heure ; on ne garde que la période demandée
        # (la requête commence la veille, voir l'import).
        points = [(t, k) for t, k in points if debut <= dt_util.as_local(t).date() <= fin]
        for debut_intervalle, kwh_q in points:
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
            **_simulation_cout(coordinator, jours),
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SIMULATION,
        simulation,
        schema=SIMULATION_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


def _simulation_cout(coordinator: SinergyCoordinator, jours: dict[str, float]) -> dict:
    """Coût estimé de la période simulée, si l'option coût est active."""
    if not coordinator.tarifs:
        return {}
    chf = {}
    for jour, kwh in sorted(jours.items()):
        prix = coordinator.prix_chf_kwh(date.fromisoformat(jour))
        if prix is not None:
            chf[jour] = round(kwh * prix, 2)
    return {"chf_par_jour": chf, "chf_total": round(sum(chf.values()), 2)}


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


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
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Décharge l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
