"""Diagnostics : à joindre aux tickets à la place d'un fichier HAR.

Identifiants, numéro client, point de mesure et adresse sont masqués ; aucun jeton
n'est inclus."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import (
    CONF_METERING_POINT,
    CONF_STATISTIC_ID,
    CONF_SUBJECT_ID,
    OPT_COMMUNE,
    OPT_COMMUNE_NOM,
)

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_METERING_POINT,
    CONF_SUBJECT_ID,
    CONF_STATISTIC_ID,
    OPT_COMMUNE,
    OPT_COMMUNE_NOM,
    "title",
    "unique_id",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Diagnostics de l'entrée, données personnelles masquées."""
    coordinator = getattr(entry, "runtime_data", None)
    data = coordinator.data if coordinator else None
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator": {
            "last_update_success": coordinator.last_update_success if coordinator else None,
            "echecs_consecutifs": coordinator.echecs if coordinator else None,
            "derniere_erreur": coordinator.derniere_erreur if coordinator else None,
            "role": coordinator.role if coordinator else None,
            "history_days": coordinator.history_days if coordinator else None,
            "cout_actif": coordinator.cout_actif if coordinator else None,
            "tarifs_annees": sorted(coordinator.tarifs) if coordinator else None,
        },
        "data": {
            "derniere_journee": data.derniere_journee.isoformat()
            if data and data.derniere_journee
            else None,
            "derniere_journee_kwh": data.derniere_journee_kwh if data else None,
            "derniere_heure_importee": data.derniere_heure_importee.isoformat()
            if data and data.derniere_heure_importee
            else None,
            "heures_importees": data.heures_importees if data else None,
        },
    }
