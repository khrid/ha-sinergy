"""Capteur de joignabilité du portail Sinergy."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SinergyCoordinator
from .entity import SinergyEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Crée le capteur de joignabilité."""
    async_add_entities([SinergyPortailSensor(entry.runtime_data)])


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
