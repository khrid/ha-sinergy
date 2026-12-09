"""Tarifs officiels de l'électricité publiés par l'ElCom (Commission fédérale de l'électricité).

Données publiques (LINDAS, données liées de l'administration fédérale) : aucun identifiant,
aucune donnée personnelle envoyée. Prix en centimes (Rp) par kWh, hors TVA.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
import json
import logging
from typing import Any

import aiohttp

from .const import MAX_RESPONSE_BYTES, REQUEST_TIMEOUT

_LOGGER = logging.getLogger(__name__)

LINDAS_URL = "https://lindas.admin.ch/query"
GRAPH = "https://lindas.admin.ch/elcom/electricityprice"
BASE = "https://energy.ld.admin.ch/elcom/electricityprice"

# Catégories de consommation des ménages (profils types de l'ElCom).
CATEGORIES = {
    "H1": "1 600 kWh/an : 2 pièces, cuisinière électrique",
    "H2": "2 500 kWh/an : 4 pièces, cuisinière électrique",
    "H3": "4 500 kWh/an : 4 pièces, cuisinière et chauffe-eau électriques",
    "H4": "4 500 kWh/an : 5 pièces, cuisinière électrique et sèche-linge",
    "H5": "7 500 kWh/an : maison 5 pièces, cuisinière, chauffe-eau, sèche-linge",
    "H6": "25 000 kWh/an : maison 5 pièces, chauffage électrique direct",
    "H7": "13 000 kWh/an : maison 5 pièces, pompe à chaleur 5 kW",
    "H8": "7 500 kWh/an : grand appartement très électrifié",
}

# Taux normal de TVA suisse (%), par année.
_TVA = [(2024, 8.1), (2018, 7.7), (2011, 8.0), (0, 7.6)]


def taux_tva(annee: int) -> float:
    """Taux normal de TVA (%) en vigueur l'année donnée."""
    return next(taux for debut, taux in _TVA if annee >= debut)


class ElcomError(Exception):
    """Données ElCom indisponibles ou illisibles."""


@dataclass(frozen=True)
class TarifAnnuel:
    """Tarif d'une année (Rp/kWh hors TVA, sauf mention)."""

    annee: int
    energie: float
    reseau: float
    redevance: float  # supplément réseau (énergies renouvelables, art. 35 LEne)
    taxes: float  # redevances et prestations aux collectivités
    fixe_chf_an: float
    comptage_chf_an: float | None

    @property
    def variable(self) -> float:
        """Prix variable par kWh (Rp, hors TVA) : ce que coûte un kWh de plus."""
        return round(self.energie + self.reseau + self.redevance + self.taxes, 4)

    def prix_chf_kwh(self, tva: bool) -> float:
        """Prix variable en CHF/kWh, TVA comprise ou non."""
        prix = self.variable / 100
        if tva:
            prix *= 1 + taux_tva(self.annee) / 100
        return round(prix, 5)


async def _query(session: aiohttp.ClientSession, sparql: str) -> list[dict[str, Any]]:
    try:
        async with session.post(
            LINDAS_URL,
            data={"query": sparql},
            headers={"Accept": "application/sparql-results+json"},
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        ) as resp:
            if resp.status != 200:
                raise ElcomError(f"ElCom indisponible (HTTP {resp.status})")
            taille = 0
            morceaux = []
            async for morceau in resp.content.iter_chunked(64 * 1024):
                taille += len(morceau)
                if taille > MAX_RESPONSE_BYTES:
                    raise ElcomError("Réponse ElCom trop volumineuse")
                morceaux.append(morceau)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise ElcomError(f"ElCom injoignable ({type(err).__name__})") from None
    try:
        return json.loads(b"".join(morceaux))["results"]["bindings"]
    except (ValueError, KeyError, TypeError) as err:
        raise ElcomError("Réponse ElCom illisible") from err


async def async_get_operators(session: aiohttp.ClientSession) -> dict[int, str]:
    """Tous les gestionnaires de réseau : {numéro ElCom: nom}."""
    lignes = await _query(
        session,
        f"""PREFIX schema: <http://schema.org/>
SELECT DISTINCT ?op ?name WHERE {{ GRAPH <{GRAPH}> {{
  ?op a schema:Organization ; schema:name ?name .
  FILTER(STRSTARTS(STR(?op), "{BASE}/operator/"))
}} }}""",
    )
    operateurs: dict[int, str] = {}
    for ligne in lignes:
        try:
            numero = int(ligne["op"]["value"].rsplit("/", 1)[1])
        except (KeyError, ValueError, IndexError):
            continue
        operateurs[numero] = ligne.get("name", {}).get("value", str(numero))
    return operateurs


def search_operators(operateurs: dict[int, str], texte: str) -> list[tuple[int, str]]:
    """Recherche par nom (insensible à la casse), faite localement : aucun texte saisi
    n'est envoyé dans une requête."""
    texte = texte.strip().lower()
    return sorted(
        ((num, nom) for num, nom in operateurs.items() if texte and texte in nom.lower()),
        key=lambda x: x[1],
    )


async def async_get_communes(session: aiohttp.ClientSession, operateur: int) -> dict[int, str]:
    """Communes desservies par un gestionnaire : {numéro OFS: nom}."""
    lignes = await _query(
        session,
        f"""PREFIX schema: <http://schema.org/>
PREFIX d: <{BASE}/dimension/>
SELECT DISTINCT ?m ?name WHERE {{
  GRAPH <{GRAPH}> {{ ?obs d:operator <{BASE}/operator/{int(operateur)}> ; d:municipality ?m . }}
  OPTIONAL {{ ?m schema:name ?name }}
}}""",
    )
    communes: dict[int, str] = {}
    for ligne in lignes:
        try:
            numero = int(ligne["m"]["value"].rsplit("/", 1)[1])
        except (KeyError, ValueError, IndexError):
            continue
        communes[numero] = ligne.get("name", {}).get("value", str(numero))
    return communes


async def async_get_tarifs(
    session: aiohttp.ClientSession, operateur: int, categorie: str, commune: int | None = None
) -> dict[int, TarifAnnuel]:
    """Tarifs « standard » d'un gestionnaire pour une catégorie, par année.

    Les taxes communales varient d'une commune à l'autre : indiquer la commune. Sans
    commune, on retient le prix variable le plus fréquent de l'année.
    """
    if categorie not in CATEGORIES:
        raise ElcomError(f"Catégorie inconnue {categorie}")
    filtre_commune = (
        f"d:municipality <https://ld.admin.ch/municipality/{int(commune)}> ;" if commune else ""
    )
    lignes = await _query(
        session,
        f"""PREFIX d: <{BASE}/dimension/>
SELECT ?period ?energy ?grid ?ew ?gw ?aid ?charge ?fix ?meter WHERE {{ GRAPH <{GRAPH}> {{
  ?obs d:operator <{BASE}/operator/{int(operateur)}> ;
       d:category <{BASE}/category/{categorie}> ;
       d:product <{BASE}/product/standard> ; {filtre_commune}
       d:period ?period ; d:energy ?energy ; d:gridusage ?grid ;
       d:aidfee ?aid ; d:charge ?charge ; d:fixcosts ?fix .
  OPTIONAL {{ ?obs d:energyworkingprice ?ew }}
  OPTIONAL {{ ?obs d:gridworkingprice ?gw }}
  OPTIONAL {{ ?obs d:annualmeteringcost ?meter }}
}} }}""",
    )

    def nombre(ligne: dict, cle: str) -> float | None:
        valeur = ligne.get(cle, {}).get("value", "")
        try:
            return float(valeur) if valeur != "" else None
        except ValueError:
            return None

    par_annee: dict[int, list[TarifAnnuel]] = {}
    for ligne in lignes:
        try:
            annee = int(ligne["period"]["value"])
        except (KeyError, ValueError):
            continue
        # Prix « de travail » (par kWh) quand ils sont publiés ; sinon le prix moyen,
        # qui inclut une part de frais fixes répartie sur la consommation type.
        energie = nombre(ligne, "ew") or nombre(ligne, "energy")
        reseau = nombre(ligne, "gw") or nombre(ligne, "grid")
        redevance, taxes = nombre(ligne, "aid"), nombre(ligne, "charge")
        if None in (energie, reseau, redevance, taxes):
            continue
        par_annee.setdefault(annee, []).append(
            TarifAnnuel(
                annee=annee,
                energie=energie,  # type: ignore[arg-type]
                reseau=reseau,  # type: ignore[arg-type]
                redevance=redevance,  # type: ignore[arg-type]
                taxes=taxes,  # type: ignore[arg-type]
                fixe_chf_an=nombre(ligne, "fix") or 0.0,
                comptage_chf_an=nombre(ligne, "meter"),
            )
        )
    tarifs: dict[int, TarifAnnuel] = {}
    for annee, candidats in par_annee.items():
        frequent = Counter(t.variable for t in candidats).most_common(1)[0][0]
        tarifs[annee] = next(t for t in candidats if t.variable == frequent)
    if not tarifs:
        raise ElcomError("Aucun tarif publié pour ce gestionnaire et cette catégorie")
    return tarifs


def tarif_pour(tarifs: dict[int, TarifAnnuel], jour: date) -> TarifAnnuel | None:
    """Tarif applicable à une date (année civile)."""
    return tarifs.get(jour.year)
