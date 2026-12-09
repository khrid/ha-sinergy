"""Formulaire de configuration : identifiants saisis par l'utilisateur dans l'interface,
points de mesure détectés automatiquement."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import selector
import voluptuous as vol

from .api import MeteringPoint, SinergyAuthError, SinergyClient, SinergyError, require_https
from .const import (
    CONF_HISTORY_DAYS,
    CONF_METERING_POINT,
    CONF_PORTAL,
    CONF_ROLE,
    CONF_STATISTIC_ID,
    CONF_SUBJECT_ID,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_PORTAL,
    DOMAIN,
)

PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class SinergyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout de l'intégration."""

    VERSION = 1

    def __init__(self) -> None:
        self._input: dict[str, Any] = {}
        self._points: list[MeteringPoint] = []

    async def _run(self, portal: str, username: str, password: str, discover: bool) -> str | None:
        # Session courte, propre au formulaire : cookies de connexion isolés et fermée à la fin.
        # (Une session créée par Home Assistant ne doit pas être fermée par l'intégration.)
        try:
            async with aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(), timeout=aiohttp.ClientTimeout(total=120)
            ) as session:
                client = SinergyClient(session, username, password, portal)
                if discover:
                    self._points = await client.async_discover()
                else:
                    await client.async_test_login()
        except SinergyAuthError:
            return "invalid_auth"
        except (SinergyError, aiohttp.ClientError, TimeoutError):
            return "cannot_connect"
        if discover and not self._points:
            return "no_meter"
        return None

    async def _create(self, point: MeteringPoint) -> ConfigFlowResult:
        await self.async_set_unique_id(point.metering_point)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=point.adresse or point.metering_point,
            data={
                **self._input,
                CONF_METERING_POINT: point.metering_point,
                CONF_SUBJECT_ID: point.subject_id,
                CONF_ROLE: point.role,
                CONF_STATISTIC_ID: f"{DOMAIN}:{point.metering_point.lower()}",
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_PORTAL] = user_input[CONF_PORTAL].strip().rstrip("/")
            try:
                require_https(user_input[CONF_PORTAL])
            except SinergyError:
                error: str | None = "invalid_portal"
            else:
                error = await self._run(
                    user_input[CONF_PORTAL],
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    True,
                )
            if not error:
                self._input = user_input
                if len(self._points) == 1:
                    return await self._create(self._points[0])
                return await self.async_step_compteur()
            errors["base"] = error

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                vol.Required(CONF_PORTAL, default=DEFAULT_PORTAL): str,
                vol.Optional(CONF_HISTORY_DAYS, default=DEFAULT_HISTORY_DAYS): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=3650)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_compteur(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Plusieurs points de mesure sur le compte : l'utilisateur choisit."""
        if user_input is not None:
            point = next(
                p for p in self._points if p.metering_point == user_input[CONF_METERING_POINT]
            )
            return await self._create(point)
        options = [
            selector.SelectOptionDict(
                value=p.metering_point,
                label=f"{p.adresse} ({p.metering_point[-8:]})" if p.adresse else p.metering_point,
            )
            for p in self._points
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_METERING_POINT): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=options)
                )
            }
        )
        return self.async_show_form(step_id="compteur", data_schema=schema)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            error = await self._run(
                entry.data.get(CONF_PORTAL, DEFAULT_PORTAL),
                entry.data[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                False,
            )
            if not error:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
            errors["base"] = error
        schema = vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR})
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors)
