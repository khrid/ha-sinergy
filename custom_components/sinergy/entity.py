"""Entité de base Sinergy (appareil « point de mesure »)."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SinergyCoordinator
from .const import DOMAIN


class SinergyEntity(CoordinatorEntity[SinergyCoordinator]):
    """Base commune : identifiant unique par point de mesure, même appareil."""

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
