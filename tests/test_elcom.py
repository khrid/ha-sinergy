"""Tarifs officiels ElCom (données publiques LINDAS)."""

from __future__ import annotations

import asyncio
from datetime import date
import json

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.sinergy.elcom import (
    LINDAS_URL,
    ElcomError,
    TarifAnnuel,
    async_get_communes,
    async_get_operators,
    async_get_tarifs,
    search_operators,
    tarif_pour,
    taux_tva,
)

BASE = "https://energy.ld.admin.ch/elcom/electricityprice"


def lindas(lignes: list[dict]) -> dict:
    """Réponse SPARQL JSON."""
    return {
        "head": {"vars": []},
        "results": {
            "bindings": [{k: {"value": str(v)} for k, v in ligne.items()} for ligne in lignes]
        },
    }


def tarif(period, energy=11.5, grid=10.5, ew=11.5, gw=6.9, aid=2.3, charge=0.8, **extra):
    ligne = {
        "period": period,
        "energy": energy,
        "grid": grid,
        "aid": aid,
        "charge": charge,
        "fix": 72,
    }
    if ew is not None:
        ligne["ew"] = ew
    if gw is not None:
        ligne["gw"] = gw
    ligne.update(extra)
    return ligne


@pytest.fixture
async def session(aioclient_mock: AiohttpClientMocker):
    sess = aioclient_mock.create_session(asyncio.get_running_loop())
    yield sess
    await sess.close()


async def test_gestionnaires(session, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(
        LINDAS_URL,
        json=lindas(
            [
                {"op": f"{BASE}/operator/798", "name": "Sinergy Infrastructure SA"},
                {"op": f"{BASE}/operator/40", "name": "Commune de Bussigny, Electricité"},
                {"op": "https://autre/chose", "name": "Ignoré"},
            ]
        ),
    )
    operateurs = await async_get_operators(session)
    assert operateurs == {798: "Sinergy Infrastructure SA", 40: "Commune de Bussigny, Electricité"}
    assert search_operators(operateurs, "  SINERGY ") == [(798, "Sinergy Infrastructure SA")]
    assert search_operators(operateurs, "") == []


async def test_recherche_locale_sans_injection(session, aioclient_mock) -> None:
    """Le texte recherché n'est jamais envoyé dans la requête SPARQL."""
    aioclient_mock.post(LINDAS_URL, json=lindas([]))
    await async_get_operators(session)
    search_operators({}, '"} DROP ALL ; {"')
    assert all("DROP" not in str(call[2]) for call in aioclient_mock.mock_calls)


async def test_communes(session, aioclient_mock) -> None:
    aioclient_mock.post(
        LINDAS_URL,
        json=lindas(
            [
                {"m": "https://ld.admin.ch/municipality/6136", "name": "Martigny"},
                {"m": "https://ld.admin.ch/municipality/6137", "name": "Martigny-Combe"},
            ]
        ),
    )
    assert await async_get_communes(session, 798) == {6136: "Martigny", 6137: "Martigny-Combe"}
    requete = aioclient_mock.mock_calls[0][2]["query"]
    assert "operator/798" in requete


async def test_tarifs_par_annee(session, aioclient_mock) -> None:
    aioclient_mock.post(
        LINDAS_URL,
        json=lindas([tarif(2025, ew=13.8, gw=8.37), tarif(2026, meter=81.6), tarif("x")]),
    )
    tarifs = await async_get_tarifs(session, 798, "H2", 6136)
    assert sorted(tarifs) == [2025, 2026]
    # Réseau moyen 10,5 = 6,9 par kWh + 72 CHF / 2 500 kWh (2,88) + Swissgrid 0,72
    assert tarifs[2026].swissgrid == 0.72
    assert tarifs[2026].variable == 22.22
    assert tarifs[2026].comptage_chf_an == 81.6
    assert tarifs[2026].abonnements_chf_an == 153.6
    assert tarifs[2026].prix_chf_kwh(tva=False) == 0.2222
    assert tarifs[2026].prix_chf_kwh(tva=True) == pytest.approx(0.2222 * 1.081, abs=1e-5)
    assert tarif_pour(tarifs, date(2025, 12, 31)).energie == 13.8
    assert tarif_pour(tarifs, date(2027, 1, 1)) is None
    requete = aioclient_mock.mock_calls[0][2]["query"]
    assert "municipality/6136" in requete
    assert "category/H2" in requete


async def test_prix_moyen_si_prix_de_travail_absent(session, aioclient_mock) -> None:
    aioclient_mock.post(
        LINDAS_URL, json=lindas([tarif(2019, energy=7, grid=10.2, ew=None, gw=None)])
    )
    tarifs = await async_get_tarifs(session, 798, "H1")
    assert tarifs[2019].variable == 20.3


async def test_prix_le_plus_frequent_sans_commune(session, aioclient_mock) -> None:
    aioclient_mock.post(
        LINDAS_URL,
        json=lindas([tarif(2026), tarif(2026), tarif(2026, charge=0.0)]),
    )
    tarifs = await async_get_tarifs(session, 798, "H2")
    assert tarifs[2026].variable == 22.22  # la variante à 0,8 ct de taxes est la plus fréquente


async def test_ligne_incomplete_ignoree(session, aioclient_mock) -> None:
    aioclient_mock.post(
        LINDAS_URL, json=lindas([{"period": 2026, "energy": 1}, tarif(2025, ew=13.8, gw=8.37)])
    )
    assert sorted(await async_get_tarifs(session, 798, "H2")) == [2025]


@pytest.mark.parametrize(
    ("reponse", "message"),
    [
        ({"json": lindas([])}, "Aucun tarif"),
        ({"status": 500}, "HTTP 500"),
        ({"text": "pas du json"}, "illisible"),
        ({"exc": TimeoutError()}, "injoignable"),
    ],
)
async def test_erreurs(session, aioclient_mock, reponse, message) -> None:
    aioclient_mock.post(LINDAS_URL, **reponse)
    with pytest.raises(ElcomError, match=message):
        await async_get_tarifs(session, 798, "H2")


async def test_categorie_inconnue(session) -> None:
    with pytest.raises(ElcomError):
        await async_get_tarifs(session, 798, "X9")


@pytest.mark.parametrize(
    ("annee", "taux"), [(2010, 7.6), (2011, 8.0), (2018, 7.7), (2023, 7.7), (2024, 8.1)]
)
def test_tva(annee: int, taux: float) -> None:
    assert taux_tva(annee) == taux


def test_fiche_tarifaire_sinergy_2026() -> None:
    """Contrôle avec la fiche officielle Sinergy 2026 (catégorie I, Martigny) :
    11,50 + 6,90 + 0,27 + 0,41 + 0,05 + 2,30 + 0,80 = 22,23 ct hors TVA, 24,03 ct TTC."""
    t = TarifAnnuel(2026, 11.5, 6.9, 2.3, 0.8, 72, 81.6, swissgrid=0.73)
    assert t.variable == 22.23
    assert t.prix_chf_kwh(True) == 0.24031
    # Abonnements : 6,00 + 6,80 CHF par mois
    assert t.abonnements_chf_an == 153.6
    assert t.abonnements_chf_heure(False) == pytest.approx(153.6 / 8760)
    assert json.dumps(t.prix_chf_kwh(True))


def test_swissgrid_ignore_si_incoherent(session=None) -> None:
    t = TarifAnnuel(2019, 7, 5.7, 2.3, 0.8, 72, None)
    assert t.swissgrid == 0.0
