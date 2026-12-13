"""Capteurs de diagnostic : portail joignable, données manquantes."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SinergyCoordinator
from .entity import SinergyEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Crée le capteur de joignabilité."""
    async_add_entities(
        [SinergyPortailSensor(entry.runtime_data), SinergyZerosSensor(entry.runtime_data)]
    )


class SinergyPortailSensor(SinergyEntity, BinarySensorEntity):
    """Le portail a-t-il répondu à la dernière mise à jour ?

    Toujours disponible : c'est lui qui dit pourquoi les données ne sont pas à jour.
    """

    _attr_name = "Portail joignable"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "portail")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.derniere_erreur is None

    @property
    def icon(self) -> str:
        return "mdi:cloud-check-outline" if self.is_on else "mdi:cloud-off-outline"

    @property
    def extra_state_attributes(self) -> dict:
        c = self.coordinator
        return {
            "erreur": c.derniere_erreur,
            "echecs_consecutifs": c.echecs,
            "derniere_reussite": c.derniere_reussite.isoformat() if c.derniere_reussite else None,
            "prochain_essai": c.prochain_essai.isoformat() if c.prochain_essai else None,
        }


class SinergyZerosSensor(SinergyEntity, BinarySensorEntity):
    """Le portail renvoie-t-il 0 kWh depuis des heures (mesures non reçues du compteur) ?"""

    _attr_name = "Données manquantes"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:database-alert-outline"

    def __init__(self, coordinator: SinergyCoordinator) -> None:
        super().__init__(coordinator, "donnees_manquantes")

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return bool(data and data.zeros_depuis)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        depuis = data.zeros_depuis if data else None
        return {
            "zeros_depuis": dt_util.as_local(depuis).isoformat() if depuis else None,
            "heures": data.zeros_heures if data and depuis else 0,
        }
