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

from . import SinergyCoordinator
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Crée les capteurs."""
    coordinator: SinergyCoordinator = entry.runtime_data
    async_add_entities([SinergyJourSensor(coordinator), SinergyDerniereDonneeSensor(coordinator)])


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
