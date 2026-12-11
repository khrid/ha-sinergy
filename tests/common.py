"""Données de test anonymisées (aucune donnée réelle de client)."""

from __future__ import annotations

import base64
from datetime import UTC, date, datetime, timedelta
import json
from zoneinfo import ZoneInfo

PORTAL = "https://portail.example.ch"
ISSUER = "https://login.example.ch/auth/realms/demo"
API = "https://portail.example.ch/ebpapi"
CLIENT_ID = "ebp-pkce"
SUBJECT_ID = "123456"
OBJET_ID = 98765
METERING_POINT = "CH1000000000000000000000000000001"
METERING_POINT_2 = "CH1000000000000000000000000000002"
ZURICH = ZoneInfo("Europe/Zurich")

PORTAL_CONFIG = {
    "origin": PORTAL,
    "client": "demo",
    "apiUrl": API,
    "auth": {"issuer": ISSUER, "clientId": CLIENT_ID},
}

LOGIN_PAGE = (
    '<html><body><form id="kc-form-login" onsubmit="return true;" '
    f'action="{ISSUER}/login-actions/authenticate?session_code=abc&amp;execution=x&amp;tab_id=t" '
    'method="post"><input name="username"/><input name="password" type="password"/>'
    "</form></body></html>"
)


def make_jwt(claims: dict) -> str:
    """Jeton au format JWT (signature factice : le client ne la vérifie pas)."""

    def b64(data: dict) -> str:
        raw = json.dumps(data).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{b64({'alg': 'RS256', 'typ': 'JWT'})}.{b64(claims)}.c2lnbmF0dXJl"


def token_response(subject_id: str | None = SUBJECT_ID, expires_in: int = 300) -> dict:
    claims = {"sub": "user", "is-e": {"ID_Subjekt": subject_id}} if subject_id else {"sub": "u"}
    return {
        "access_token": make_jwt(claims),
        "refresh_token": "refresh-token",
        "expires_in": expires_in,
        "token_type": "Bearer",
    }


def quarter_hours(day: date, kwh: float = 0.1) -> list[dict]:
    """Quarts d'heure d'une journée locale (92 ou 100 lors des changements d'heure),
    comme les renvoie le portail : de 00:15 à 24:00, avec le décalage horaire local.
    Chaque horodatage est le DÉBUT du quart d'heure ; « 24:00 » est donc le quart
    00:00-00:15 du lendemain, et celui de 00:00 arrive avec la veille."""
    start = datetime(day.year, day.month, day.day, tzinfo=ZURICH).astimezone(UTC)
    nxt = day + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=ZURICH).astimezone(UTC)
    points = []
    t = start
    while t < end:
        t += timedelta(minutes=15)
        points.append({"x": t.astimezone(ZURICH).isoformat(), "y": kwh})
    return points


def meterdata(points: list[dict], unit: str = "kWh", **extra) -> dict:
    serie = {
        "obis": "1-1:1.29.0",
        "internal_name": "consumption",
        "unit": unit,
        "direction": "in",
        "is_previous_year": False,
        "data": points,
    }
    serie.update(extra)
    return {"timeseries": [serie]}


def energy_points(day: date, kwh: float = 0.1) -> list[tuple[datetime, float]]:
    """Ce que renvoie SinergyClient.async_get_quarter_hours pour une journée."""
    return [(datetime.fromisoformat(p["x"]), p["y"]) for p in quarter_hours(day, kwh)]
