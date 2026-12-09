"""Client du portail : connexion, sécurité, découverte et lecture des courbes de charge."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import json
import re
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.sinergy.api import (
    SinergyAuthError,
    SinergyClient,
    SinergyError,
    _read_json,
    parse_meterdata,
    require_https,
)

from .common import (
    API,
    LOGIN_PAGE,
    METERING_POINT,
    METERING_POINT_2,
    OBJET_ID,
    PORTAL,
    PORTAL_CONFIG,
    SUBJECT_ID,
    ZURICH,
    make_jwt,
    meterdata,
    quarter_hours,
    token_response,
)

CONFIG_URL = re.compile(r"^https://portail\.example\.ch/ebpapi/ebp/config/by-origin/")
AUTH_URL = re.compile(r"^https://login\.example\.ch/auth/realms/demo/protocol/openid-connect/auth")
FORM_URL = re.compile(r"^https://login\.example\.ch/auth/realms/demo/login-actions/authenticate")
TOKEN_URL = re.compile(
    r"^https://login\.example\.ch/auth/realms/demo/protocol/openid-connect/token"
)


class Mocked:
    """Petite surcouche du simulateur HTTP de Home Assistant (réponses fixes ou calculées)."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.mocker = mocker

    def _add(self, method, url, payload=None, body=None, status=200, headers=None, callback=None):
        if callback is not None:

            async def side_effect(meth, request_url, data):
                status_, kwargs = callback(request_url, data)
                return AiohttpClientMockResponse(meth, request_url, status=status_, **kwargs)

            self.mocker.request(method, url, side_effect=side_effect)
        else:
            self.mocker.request(
                method, url, json=payload, text=body, status=status, headers=headers
            )

    def get(self, url, **kwargs) -> None:
        self._add("get", url, **kwargs)

    def post(self, url, **kwargs) -> None:
        self._add("post", url, **kwargs)

    def calls(self, method: str, fragment: str = "") -> list:
        return [
            c for c in self.mocker.mock_calls if c[0].lower() == method and fragment in str(c[1])
        ]


class Portal:
    """Simule le portail : mémorise le « state » envoyé et le renvoie dans la redirection."""

    def __init__(self, mocked: Mocked) -> None:
        self.mocked = mocked
        self.state: str | None = None
        self.form_posts: list[dict] = []
        self.token_posts: list[dict] = []
        self.token_status = 200
        self.refresh_refused = False

    def _auth(self, url, data):
        self.state = url.query["state"]
        return 200, {"text": LOGIN_PAGE}

    def _form(self, url, data):
        self.form_posts.append(dict(data))
        if data["password"] != "bon-mot-de-passe":
            return 200, {"text": LOGIN_PAGE}
        location = f"{PORTAL}/?kcCallback=1#state={self.state}&session_state=s&code=CODE"
        return 302, {"headers": {"Location": location}}

    def _token(self, url, data):
        data = dict(data)
        self.token_posts.append(data)
        if self.token_status != 200:
            return self.token_status, {"json": {"error": "x"}}
        if data["grant_type"] == "refresh_token" and self.refresh_refused:
            return 400, {"json": {"error": "invalid_grant"}}
        return 200, {"json": token_response()}

    def login(self) -> None:
        self.mocked.get(CONFIG_URL, payload=PORTAL_CONFIG)
        self.mocked.get(AUTH_URL, callback=self._auth)
        self.mocked.post(FORM_URL, callback=self._form)
        self.mocked.post(TOKEN_URL, callback=self._token)


@pytest.fixture
def mocked(aioclient_mock: AiohttpClientMocker) -> Mocked:
    return Mocked(aioclient_mock)


@pytest.fixture
async def session(aioclient_mock: AiohttpClientMocker):
    sess = aioclient_mock.create_session(asyncio.get_running_loop())
    yield sess
    await sess.close()


def client(session, password: str = "bon-mot-de-passe", portal: str = PORTAL) -> SinergyClient:
    return SinergyClient(session, "client@example.ch", password, portal)


# --- Sécurité ---------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["http://portail.example.ch", "ftp://portail.example.ch", "portail.example.ch", "https://"],
)
def test_require_https_refuse(url: str) -> None:
    with pytest.raises(SinergyError):
        require_https(url)


def test_require_https_accepte() -> None:
    assert require_https(PORTAL) == PORTAL


async def test_portail_http_refuse(session) -> None:
    with pytest.raises(SinergyError):
        client(session, portal="http://portail.example.ch")


async def test_configuration_portail_non_https_refusee(session, mocked) -> None:
    """Un portail qui annoncerait une API ou un serveur de connexion en HTTP est refusé."""
    mocked.get(CONFIG_URL, payload={**PORTAL_CONFIG, "apiUrl": "http://portail.example.ch/api"})
    with pytest.raises(SinergyError):
        await client(session).async_test_login()


async def test_formulaire_sur_autre_serveur_refuse(session, mocked) -> None:
    """Le mot de passe n'est jamais envoyé à un autre serveur que celui de connexion."""
    mocked.get(CONFIG_URL, payload=PORTAL_CONFIG)
    page = LOGIN_PAGE.replace("https://login.example.ch", "https://pirate.example.net")
    mocked.get(AUTH_URL, body=page)
    with pytest.raises(SinergyError):
        await client(session).async_test_login()
    assert mocked.calls("post") == []


async def test_redirection_vers_autre_site_refusee(session, mocked) -> None:
    mocked.get(CONFIG_URL, payload=PORTAL_CONFIG)
    mocked.get(AUTH_URL, body=LOGIN_PAGE)
    mocked.post(FORM_URL, status=302, headers={"Location": "https://pirate.example.net/?code=x"})
    with pytest.raises(SinergyAuthError):
        await client(session).async_test_login()


async def test_state_different_refuse(session, mocked) -> None:
    """Protection CSRF : la réponse doit porter le « state » envoyé."""
    mocked.get(CONFIG_URL, payload=PORTAL_CONFIG)
    mocked.get(AUTH_URL, body=LOGIN_PAGE)
    mocked.post(
        FORM_URL, status=302, headers={"Location": f"{PORTAL}/?kcCallback=1#state=autre&code=x"}
    )
    with pytest.raises(SinergyError):
        await client(session).async_test_login()


# --- Connexion --------------------------------------------------------------


async def test_connexion_pkce(session, mocked) -> None:
    portal = Portal(mocked)
    portal.login()
    sinergy = client(session)
    await sinergy.async_test_login()

    assert sinergy.subject_id == SUBJECT_ID
    assert portal.form_posts[0]["username"] == "client@example.ch"
    token = portal.token_posts[0]
    assert token["grant_type"] == "authorization_code"
    assert token["code"] == "CODE"
    assert token["client_id"] == "ebp-pkce"
    assert len(token["code_verifier"]) >= 43  # PKCE (RFC 7636)
    auth_url = mocked.calls("get", "openid-connect/auth")[0][1]
    assert auth_url.query["code_challenge_method"] == "S256"
    assert auth_url.query["client_id"] == "ebp-pkce"


async def test_mauvais_mot_de_passe(session, mocked) -> None:
    Portal(mocked).login()
    with pytest.raises(SinergyAuthError):
        await client(session, password="faux").async_test_login()


async def test_formulaire_introuvable(session, mocked) -> None:
    mocked.get(CONFIG_URL, payload=PORTAL_CONFIG)
    mocked.get(AUTH_URL, body="<html>maintenance</html>")
    with pytest.raises(SinergyError):
        await client(session).async_test_login()


async def test_portail_introuvable(session, mocked) -> None:
    mocked.get(CONFIG_URL, status=404)
    with pytest.raises(SinergyError):
        await client(session).async_test_login()


async def test_configuration_incomplete(session, mocked) -> None:
    mocked.get(CONFIG_URL, payload={"apiUrl": API})
    with pytest.raises(SinergyError):
        await client(session).async_test_login()


@pytest.mark.parametrize(("status", "erreur"), [(400, SinergyAuthError), (500, SinergyError)])
async def test_jeton_refuse(session, mocked, status, erreur) -> None:
    portal = Portal(mocked)
    portal.token_status = status
    portal.login()
    with pytest.raises(erreur):
        await client(session).async_test_login()


def test_numero_client_absent_du_jeton() -> None:
    assert SinergyClient._subject_from_token(make_jwt({"sub": "x"})) is None
    assert SinergyClient._subject_from_token("pas-un-jeton") is None


async def test_jeton_renouvele_puis_reconnexion(session, mocked) -> None:
    """Jeton expiré : renouvellement par refresh_token, sinon nouvelle connexion complète."""
    portal = Portal(mocked)
    portal.login()
    sinergy = client(session)
    await sinergy.async_test_login()

    sinergy._expires_at = 0
    await sinergy._ensure_token()
    assert portal.token_posts[-1]["grant_type"] == "refresh_token"
    assert len(portal.form_posts) == 1

    portal.refresh_refused = True
    sinergy._expires_at = 0
    await sinergy._ensure_token()
    assert len(portal.form_posts) == 2
    assert portal.token_posts[-1]["grant_type"] == "authorization_code"


async def test_jeton_valide_reutilise(session, mocked) -> None:
    portal = Portal(mocked)
    portal.login()
    sinergy = client(session)
    await sinergy.async_test_login()
    token = await sinergy._ensure_token()
    assert token == await sinergy._ensure_token()
    assert len(portal.token_posts) == 1


# --- API --------------------------------------------------------------------


async def logged_in(session, mocked) -> SinergyClient:
    Portal(mocked).login()
    sinergy = client(session)
    await sinergy.async_test_login()
    return sinergy


async def test_decouverte_des_points_de_mesure(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(
        re.compile(r"^https://portail\.example\.ch/ebpapi/ebp/objects.*$"),
        payload=[
            {"ID_Objekt": OBJET_ID, "Aktiv": True, "Rolle": 1, "Objektstandort": "Rue d'Exemple 1"},
            {"ID_Objekt": 1, "Aktiv": False, "Rolle": 1},
        ],
    )
    mocked.get(
        re.compile(rf"^https://portail\.example\.ch/ebpapi/ebp/meteringpoints/{OBJET_ID}.*$"),
        payload=[{"meteringpoints": [{"id": METERING_POINT}, {"id": METERING_POINT_2}]}],
    )
    points = await sinergy.async_discover()
    assert [p.metering_point for p in points] == [METERING_POINT, METERING_POINT_2]
    assert points[0].subject_id == SUBJECT_ID
    assert points[0].adresse == "Rue d'Exemple 1"


async def test_lecture_quarts_d_heure(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    day = date(2026, 12, 7)
    url = re.compile(
        rf"^https://portail\.example\.ch/ebpapi/ebp/meterdatavalues/{METERING_POINT}.*$"
    )
    mocked.get(url, payload=meterdata(quarter_hours(day, 0.25)))
    points = await sinergy.async_get_quarter_hours(METERING_POINT, SUBJECT_ID, day, day)
    assert len(points) == 96
    assert round(sum(v for _, v in points), 3) == 24.0

    _, url_called, _, headers = mocked.calls("get", "meterdatavalues")[0]
    assert headers["Authorization"].startswith("Bearer ")
    query = url_called.query
    assert query["date_from"] == "2026-12-07T00:00:00"
    assert query["date_to"] == "2026-12-07T23:59:59"
    assert query["aggregation"] == "8"


async def test_api_401(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"^.*meterdatavalues.*$"), status=401)
    with pytest.raises(SinergyAuthError):
        await sinergy.async_get_quarter_hours(
            METERING_POINT, SUBJECT_ID, date.today(), date.today()
        )


async def test_api_204_sans_donnees(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"^.*meterdatavalues.*$"), status=204)
    assert (
        await sinergy.async_get_quarter_hours(
            METERING_POINT, SUBJECT_ID, date.today(), date.today()
        )
        == []
    )


async def test_api_erreur_serveur(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"^.*meterdatavalues.*$"), status=503)
    with pytest.raises(SinergyError):
        await sinergy.async_get_quarter_hours(
            METERING_POINT, SUBJECT_ID, date.today(), date.today()
        )


# --- Lecture des séries -----------------------------------------------------


def test_kwh_par_intervalle() -> None:
    points = parse_meterdata(meterdata(quarter_hours(date(2026, 12, 7), 0.1)))
    assert len(points) == 96
    assert points[0][0] == datetime(2026, 12, 7, 0, 15, tzinfo=ZURICH)
    assert round(sum(v for _, v in points), 3) == 9.6


def test_kw_converti_en_kwh() -> None:
    """Puissance moyenne de 4 kW sur un quart d'heure = 1 kWh."""
    points = parse_meterdata(meterdata(quarter_hours(date(2026, 12, 7), 4.0), unit="kW"))
    assert all(abs(v - 1.0) < 1e-9 for _, v in points)


def test_index_cumule_converti_en_differences() -> None:
    series = quarter_hours(date(2026, 12, 7))[:4]
    for i, item in enumerate(series):
        item["y"] = 12000.0 + i * 0.5
    points = parse_meterdata(meterdata(series))
    assert [v for _, v in points] == [0.5, 0.5, 0.5]


def test_series_ignorees() -> None:
    day = quarter_hours(date(2026, 12, 7))
    body = {
        "timeseries": [
            meterdata(day, direction="out")["timeseries"][0],
            meterdata(day, is_previous_year=True)["timeseries"][0],
            meterdata(day, unit="m3")["timeseries"][0],
            meterdata([{"x": day[0]["x"], "y": None}])["timeseries"][0],
        ]
    }
    assert parse_meterdata(body) == []


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"timeseries": "x"},
        meterdata([{"x": "pas une date", "y": 1}]),
        meterdata([{"y": 1}]),
        meterdata([{"x": "2026-12-07T00:15:00", "y": 1}]),  # sans fuseau horaire
    ],
)
def test_reponses_invalides(body) -> None:
    with pytest.raises(SinergyError):
        parse_meterdata(body)


def test_reponse_vide() -> None:
    assert parse_meterdata({}) == []


async def test_une_seule_connexion_a_la_fois(session, mocked) -> None:
    """Deux appels simultanés sans jeton : une seule connexion au portail."""
    portal = Portal(mocked)
    portal.login()
    sinergy = client(session)
    await asyncio.gather(sinergy._ensure_token(), sinergy._ensure_token(), sinergy._ensure_token())
    assert len(portal.form_posts) == 1


async def test_reponse_trop_volumineuse(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"meterdatavalues"), body="[" + "1," * 200 + "1]")
    with patch("custom_components.sinergy.api.MAX_RESPONSE_BYTES", 100):
        with pytest.raises(SinergyError, match="volumineuse"):
            await sinergy.async_get_quarter_hours(
                METERING_POINT, SUBJECT_ID, date.today(), date.today()
            )


async def test_reponse_trop_volumineuse_annoncee(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"meterdatavalues"), body="[]", headers={"Content-Length": "999999999"})
    with pytest.raises(SinergyError, match="volumineuse"):
        await sinergy.async_get_quarter_hours(
            METERING_POINT, SUBJECT_ID, date.today(), date.today()
        )


async def test_reponse_json_illisible(session, mocked) -> None:
    sinergy = await logged_in(session, mocked)
    mocked.get(re.compile(r"meterdatavalues"), body="<html>erreur</html>")
    with pytest.raises(SinergyError, match="illisible"):
        await sinergy.async_get_quarter_hours(
            METERING_POINT, SUBJECT_ID, date.today(), date.today()
        )


async def test_reponse_de_jeton_incomplete(session, mocked) -> None:
    portal = Portal(mocked)
    portal._token = lambda url, data: (200, {"json": {"token_type": "Bearer"}})
    portal.login()
    with pytest.raises(SinergyError, match="jeton"):
        await client(session).async_test_login()


class _ReseauLent:
    """Réponse qui arrive en petits paquets, comme sur un vrai réseau."""

    def __init__(self, body: bytes, paquet: int = 7) -> None:
        self.headers: dict = {}
        self.charset = "utf-8"
        self._body = body
        self._paquet = paquet

        class _Content:
            async def read(inner, n: int = -1) -> bytes:
                return self._body[: self._paquet]  # un read() ne renvoie qu'un paquet

            async def iter_chunked(inner, n: int):
                for i in range(0, len(self._body), self._paquet):
                    yield self._body[i : i + self._paquet]

        self.content = _Content()


async def test_reponse_recue_en_plusieurs_paquets() -> None:
    """Régression 0.4.0 : seule la première partie d'une grosse réponse était lue."""
    body = json.dumps(meterdata(quarter_hours(date(2026, 12, 7)))).encode()
    resultat = await _read_json(_ReseauLent(body))
    assert len(parse_meterdata(resultat)) == 96


async def test_reponse_en_paquets_trop_volumineuse() -> None:
    with patch("custom_components.sinergy.api.MAX_RESPONSE_BYTES", 20):
        with pytest.raises(SinergyError, match="volumineuse"):
            await _read_json(_ReseauLent(b"[" + b"1," * 50 + b"1]"))
