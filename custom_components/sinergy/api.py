"""Client des portails clients EBP (Sinergy et autres) : connexion Keycloak (PKCE),
découverte des points de mesure et lecture des courbes de charge."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import html
from itertools import pairwise
import json
import logging
import re
import secrets
import socket
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from .const import AGGREGATION_15MIN, INVOICE_TYPE_CATEGORY, MAX_RESPONSE_BYTES, REQUEST_TIMEOUT

_LOGGER = logging.getLogger(__name__)

_FORM_RE = re.compile(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', re.S)
_FORM_RE_ALT = re.compile(r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', re.S)
# Numéro de point de mesure suisse : « CH » + 31 caractères
_MPID_RE = re.compile(r"\bCH[0-9A-Z]{31}\b")


class SinergyError(Exception):
    """Erreur de communication avec le portail."""


def require_https(url: str) -> str:
    """Refuse toute adresse non chiffrée : identifiants et jetons ne circulent qu'en HTTPS."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise SinergyError("Adresse non sécurisée (HTTPS obligatoire)")
    return url


def message_injoignable(err: BaseException) -> str:
    """Message lisible pour une erreur réseau, sans l'adresse appelée (point de mesure)."""
    dns = getattr(aiohttp, "ClientConnectorDNSError", None)
    if (dns is not None and isinstance(err, dns)) or isinstance(
        getattr(err, "os_error", None), socket.gaierror
    ):
        return "Serveur Sinergy introuvable (DNS) : vérifier la connexion internet"
    if isinstance(err, (TimeoutError, aiohttp.ServerTimeoutError)):
        return "Serveur Sinergy injoignable : pas de réponse (délai dépassé)"
    if isinstance(err, aiohttp.ClientConnectorError):
        return "Serveur Sinergy injoignable : connexion impossible"
    if isinstance(err, aiohttp.ServerDisconnectedError):
        return "Serveur Sinergy injoignable : connexion coupée par le serveur"
    return f"Serveur Sinergy injoignable ({type(err).__name__})"


class SinergyAuthError(Exception):
    """Identifiant ou mot de passe refusé."""


_TIMEOUT = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)


async def _read(resp: aiohttp.ClientResponse) -> bytes:
    """Corps de la réponse, plafonné : une réponse anormale ne peut pas saturer la mémoire."""
    length = resp.headers.get("Content-Length")
    if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
        raise SinergyError("Réponse du portail trop volumineuse")
    # Lecture par morceaux jusqu'à la fin : sur le réseau, une réponse arrive en plusieurs
    # paquets (un seul read() n'en renverrait que le début).
    morceaux: list[bytes] = []
    taille = 0
    async for morceau in resp.content.iter_chunked(64 * 1024):
        taille += len(morceau)
        if taille > MAX_RESPONSE_BYTES:
            raise SinergyError("Réponse du portail trop volumineuse")
        morceaux.append(morceau)
    return b"".join(morceaux)


async def _read_json(resp: aiohttp.ClientResponse) -> Any:
    try:
        return json.loads(await _read(resp))
    except ValueError as err:
        raise SinergyError("Réponse du portail illisible") from err


async def _read_text(resp: aiohttp.ClientResponse) -> str:
    return (await _read(resp)).decode(resp.charset or "utf-8", errors="replace")


@dataclass
class MeteringPoint:
    """Point de mesure trouvé sur le compte."""

    metering_point: str
    subject_id: str
    role: str
    adresse: str


class SinergyClient:
    """Connexion au portail et lecture des données de comptage."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str, portal: str
    ) -> None:
        # La session doit avoir son propre CookieJar (cookies de connexion Keycloak).
        self._session = session
        self._username = username
        self._password = password
        self._portal = require_https(portal.rstrip("/"))
        self._api: str | None = None
        self._issuer: str | None = None
        self._client_id: str | None = None
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at = 0.0
        # Une seule connexion / un seul renouvellement à la fois (mise à jour et simulation
        # peuvent appeler le portail en même temps et partagent les cookies de connexion).
        self._lock = asyncio.Lock()
        self.subject_id: str | None = None

    @property
    def _redirect_uri(self) -> str:
        return f"{self._portal}/?kcCallback=1"

    async def _load_config(self) -> None:
        """Configuration publique du portail : API, serveur Keycloak, client."""
        if self._api:
            return
        url = f"{self._portal}/ebpapi/ebp/config/by-origin/"
        async with self._session.get(
            url, params={"origin": self._portal}, timeout=_TIMEOUT
        ) as resp:
            if resp.status != 200:
                raise SinergyError(f"Portail EBP introuvable (HTTP {resp.status})")
            conf = await _read_json(resp)
        try:
            api = require_https(conf["apiUrl"].rstrip("/"))
            issuer = require_https(conf["auth"]["issuer"].rstrip("/"))
            client_id = str(conf["auth"]["clientId"])
        except (KeyError, TypeError, AttributeError) as err:
            raise SinergyError("Configuration du portail inattendue") from err
        self._api, self._issuer, self._client_id = api, issuer, client_id

    async def _login(self) -> None:
        """Connexion complète, comme le navigateur : page de login, formulaire, code, jeton."""
        await self._load_config()
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        state = secrets.token_urlsafe(24)
        params = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "scope": "openid profile email",
            "state": state,
            "nonce": secrets.token_urlsafe(24),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "ui_locales": "fr",
        }
        self._session.cookie_jar.clear()
        async with self._session.get(
            f"{self._issuer}/protocol/openid-connect/auth", params=params, timeout=_TIMEOUT
        ) as resp:
            page = await _read_text(resp)
        match = _FORM_RE.search(page) or _FORM_RE_ALT.search(page)
        if not match:
            raise SinergyError("Formulaire de connexion introuvable")
        action = html.unescape(match.group(1))
        # Le mot de passe n'est envoyé qu'au serveur de connexion déclaré par le portail, en HTTPS.
        require_https(action)
        if urlparse(action).hostname != urlparse(self._issuer).hostname:
            raise SinergyError("Formulaire de connexion sur un autre serveur, refusé")

        async with self._session.post(
            action,
            data={"username": self._username, "password": self._password, "credentialId": ""},
            allow_redirects=False,
            timeout=_TIMEOUT,
        ) as resp:
            location = resp.headers.get("Location", "")
            if resp.status not in (301, 302, 303) or not location.startswith(f"{self._portal}/"):
                raise SinergyAuthError("Connexion refusée par le portail")

        parsed = urlparse(location)
        found = parse_qs(parsed.query)
        found.update(parse_qs(parsed.fragment))
        if found.get("state", [""])[0] != state or "code" not in found:
            raise SinergyError("Réponse de connexion inattendue")

        await self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self._client_id,
                "code": found["code"][0],
                "redirect_uri": self._redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def _token_request(self, data: dict[str, str]) -> None:
        async with self._session.post(
            f"{self._issuer}/protocol/openid-connect/token", data=data, timeout=_TIMEOUT
        ) as resp:
            if resp.status in (400, 401):
                raise SinergyAuthError("Jeton refusé")
            if resp.status != 200:
                raise SinergyError(f"Erreur jeton HTTP {resp.status}")
            body = await _read_json(resp)
        try:
            access_token = str(body["access_token"])
            expires_in = int(body.get("expires_in", 60))
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise SinergyError("Réponse de jeton inattendue") from err
        self._access_token = access_token
        self._refresh_token = body.get("refresh_token")
        self._expires_at = time.monotonic() + expires_in - 30
        self.subject_id = self._subject_from_token(self._access_token)

    @staticmethod
    def _subject_from_token(token: str) -> str | None:
        """Le numéro client IS-E est dans le jeton : claim « is-e » → « ID_Subjekt ».

        Lecture seule d'un jeton reçu à l'instant du serveur de connexion (HTTPS) : la
        signature n'est pas vérifiée car le jeton n'accorde ici aucun droit, il est
        seulement renvoyé au portail qui, lui, le vérifie."""
        try:
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            value = (claims.get("is-e") or {}).get("ID_Subjekt")
        except (IndexError, ValueError, AttributeError):
            return None
        return str(value) if value is not None else None

    async def _ensure_token(self) -> str:
        async with self._lock:
            return await self._ensure_token_locked()

    async def _ensure_token_locked(self) -> str:
        if self._access_token and time.monotonic() < self._expires_at:
            return self._access_token
        if self._refresh_token:
            try:
                await self._token_request(
                    {
                        "grant_type": "refresh_token",
                        "client_id": self._client_id or "",
                        "refresh_token": self._refresh_token,
                    }
                )
                return self._access_token  # type: ignore[return-value]
            except (SinergyAuthError, SinergyError):
                _LOGGER.debug("Renouvellement du jeton impossible, nouvelle connexion")
        await self._login()
        return self._access_token  # type: ignore[return-value]

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        token = await self._ensure_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        async with self._session.get(
            f"{self._api}/{path}", params=params, headers=headers, timeout=_TIMEOUT
        ) as resp:
            if resp.status == 401:
                self._access_token = None
                raise SinergyAuthError("Accès refusé à l'API")
            if resp.status == 204:
                return None
            if resp.status != 200:
                raise SinergyError(f"Erreur API HTTP {resp.status} ({path.split('/')[1]})")
            return await _read_json(resp)

    async def async_test_login(self) -> None:
        """Vérifie les identifiants (utilisé par le formulaire de configuration)."""
        async with self._lock:
            await self._login()

    async def async_discover(self) -> list[MeteringPoint]:
        """Points de mesure du compte : objets (adresses) puis points de mesure de chacun."""
        await self._ensure_token()
        if not self.subject_id:
            raise SinergyError("Numéro client absent du jeton")
        objets = await self._get("ebp/objects", {"subject_id": self.subject_id}) or []
        trouves: list[MeteringPoint] = []
        for objet in objets:
            if not objet.get("Aktiv", True) or objet.get("ID_Objekt") is None:
                continue
            role = str(objet.get("Rolle") or 1)
            reponse = await self._get(
                f"ebp/meteringpoints/{objet['ID_Objekt']}",
                {
                    "subject_id": self.subject_id,
                    "role": role,
                    "invoicetypecategory": INVOICE_TYPE_CATEGORY,
                },
            )
            for mpid in sorted(set(_MPID_RE.findall(json.dumps(reponse or "")))):
                trouves.append(
                    MeteringPoint(mpid, self.subject_id, role, objet.get("Objektstandort") or "")
                )
        return trouves

    async def async_get_quarter_hours(
        self, metering_point: str, subject_id: str, day_from: date, day_to: date, role: str = "1"
    ) -> list[tuple[datetime, float]]:
        """Énergie (kWh) par quart d'heure, horodatée en début d'intervalle."""
        body: dict[str, Any] = (
            await self._get(
                f"ebp/meterdatavalues/{metering_point}",
                {
                    "subject_id": subject_id,
                    "role": role,
                    "date_from": f"{day_from.isoformat()}T00:00:00",
                    "date_to": f"{day_to.isoformat()}T23:59:59",
                    "aggregation": str(AGGREGATION_15MIN),
                    "compareActive": "false",
                },
            )
            or {}
        )

        return parse_meterdata(body)


def parse_meterdata(body: dict[str, Any]) -> list[tuple[datetime, float]]:
    """Réponse « meterdatavalues » -> [(début d'intervalle, kWh)], triée.

    Seules les séries de soutirage (direction « in ») de la période demandée sont
    gardées. Unités gérées : kW (puissance moyenne -> énergie selon la durée réelle
    de l'intervalle), kWh par intervalle, et kWh en index cumulé (différences).
    """
    if not isinstance(body, dict) or not isinstance(body.get("timeseries", []), list):
        raise SinergyError("Réponse inattendue du portail")
    energies: list[tuple[datetime, float]] = []
    for serie in body.get("timeseries", []):
        # Soutirage (consommation) uniquement, pas l'année précédente de comparaison.
        if serie.get("direction") != "in" or serie.get("is_previous_year"):
            continue
        try:
            data = sorted(
                (datetime.fromisoformat(item["x"]), float(item["y"]))
                for item in serie.get("data", [])
                if item.get("y") is not None
            )
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise SinergyError("Valeurs de comptage illisibles") from err
        if any(x.tzinfo is None for x, _ in data):
            raise SinergyError("Horodatage sans fuseau horaire")
        unit = serie.get("unit")
        _LOGGER.debug(
            "Série %s (%s) unité %s : %s points",
            serie.get("obis"),
            serie.get("internal_name"),
            unit,
            len(data),
        )
        if not data:
            continue
        if unit == "kW":
            # Puissance moyenne sur l'intervalle (horodaté en début) -> énergie.
            for i, (x, y) in enumerate(data):
                if i + 1 < len(data):
                    duree = data[i + 1][0] - x
                else:
                    duree = (x - data[i - 1][0]) if i else None
                if duree is None or not 0 < duree.total_seconds() <= 3600:
                    duree_h = 0.25
                else:
                    duree_h = duree.total_seconds() / 3600
                energies.append((x, y * duree_h))
        elif unit == "kWh":
            valeurs = [y for _, y in data]
            if len(valeurs) > 2 and min(valeurs) > 100 and valeurs == sorted(valeurs):
                # Index cumulé du compteur -> différences.
                energies.extend((x1, y1 - y0) for (_, y0), (x1, y1) in pairwise(data))
            else:
                energies.extend(data)  # Énergie par intervalle.
        else:
            _LOGGER.warning("Unité inattendue %s, série ignorée", unit)
    energies.sort()
    return energies
