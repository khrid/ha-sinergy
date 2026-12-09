"""Capteurs Sinergy : consommation officielle de la dernière journée disponible."""

from __future__ import annotations

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import SinergyCoordinator
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Crée les capteurs."""
    coordinator: SinergyCoordinator = entry.runtime_data
    entites: list[SensorEntity] = [
        SinergyJourSensor(coordinator),
        SinergyDerniereDonneeSensor(coordinator),
    ]
    if coordinator.cout_actif:
        entites += [SinergyPrixSensor(coordinator), SinergyCoutJourSensor(coordinator)]
    async_add_entities(entites)


class _Base(CoordinatorEntity[SinergyCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SinergyCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.metering_point}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.metering_point)},
            name="Sinergy",
            manufacturer="Sinergy",
            model="Point de mesure",
        )


class SinergyJourSensor(_Base, RestoreSensor):
    """kWh de la dernière journée complète publiée par le portail."""

    _attr_name = "Consommation dernière journée"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_icon = "mdi:transmission-tower-import"

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "derniere_journee")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None and (
            self.coordinator.data is None or self.coordinator.data.derniere_journee_kwh is None
        ):
            self._attr_native_value = last.native_value
            if (state := await self.async_get_last_state()) is not None:
                self._attr_extra_state_attributes = {"jour": state.attributes.get("jour")}
        self._update_from_data()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_from_data()
        super()._handle_coordinator_update()

    def _update_from_data(self) -> None:
        data = self.coordinator.data
        if data and data.derniere_journee_kwh is not None:
            self._attr_native_value = data.derniere_journee_kwh
            self._attr_extra_state_attributes = {"jour": data.derniere_journee.isoformat()}


class SinergyDerniereDonneeSensor(_Base, SensorEntity):
    """Heure de la dernière donnée importée dans les statistiques."""

    _attr_name = "Dernière donnée importée"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:database-clock"

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "derniere_donnee")

    @property
    def native_value(self):
        data = self.coordinator.data
        return data.derniere_heure_importee if data else None


class SinergyPrixSensor(_Base, SensorEntity):
    """Prix variable du kWh cette année, d'après les tarifs officiels de l'ElCom.

    Utilisable comme « prix actuel » dans le tableau Énergie : il change seul au 1er janvier.
    """

    _attr_name = "Prix du kWh"
    _attr_native_unit_of_measurement = "CHF/kWh"
    _attr_icon = "mdi:cash"
    _attr_suggested_display_precision = 4

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "prix_kwh")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.prix_chf_kwh(dt_util.now().date())

    @property
    def extra_state_attributes(self) -> dict:
        coordinateur = self.coordinator
        annee = dt_util.now().year
        tarif = coordinateur.tarifs.get(annee)
        if tarif is None:
            return {}
        suivant = coordinateur.tarifs.get(annee + 1)
        return {
            "annee": annee,
            "energie_ct_kwh": tarif.energie,
            "reseau_ct_kwh": tarif.reseau,
            "swissgrid_ct_kwh": tarif.swissgrid,
            "supplement_reseau_ct_kwh": tarif.redevance,
            "taxes_ct_kwh": tarif.taxes,
            "tva_incluse": coordinateur.tva,
            "frais_fixes_chf_an": tarif.fixe_chf_an,
            "frais_comptage_chf_an": tarif.comptage_chf_an,
            "abonnements_inclus_dans_le_cout": coordinateur.abonnements,
            "prix_annee_suivante": suivant.prix_chf_kwh(coordinateur.tva) if suivant else None,
            "categorie": coordinateur.categorie,
            "source": "ElCom (tarifs officiels publiés)",
        }


class SinergyCoutJourSensor(_Base, SensorEntity):
    """Coût de la dernière journée complète (énergie × prix variable)."""

    _attr_name = "Coût dernière journée"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "CHF"
    _attr_icon = "mdi:cash-clock"

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "cout_derniere_journee")

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        return data.derniere_journee_chf if data else None

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if not data or not data.derniere_journee:
            return {}
        return {"jour": data.derniere_journee.isoformat()}
