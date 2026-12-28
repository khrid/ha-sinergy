<p align="center"><img src="custom_components/sinergy/brand/icon@2x.png" width="128" alt=""></p>

# Sinergy / EBP customer portal for Home Assistant

<p align="center">
  <a href="https://github.com/khrid/ha-sinergy/releases"><img alt="Release" src="https://img.shields.io/github/v/release/khrid/ha-sinergy?sort=semver"></a>
  <a href="https://hacs.xyz"><img alt="HACS / Marketplace" src="https://img.shields.io/badge/Marketplace-custom-41BDF5"></a>
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-2025.4%2B-41BDF5?logo=homeassistant&logoColor=white">
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/github/license/khrid/ha-sinergy"></a>
  <br>
  <a href="https://github.com/khrid/ha-sinergy/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/khrid/ha-sinergy/badges/tests.json"></a>
  <a href="https://github.com/khrid/ha-sinergy/actions/workflows/tests.yml"><img alt="Coverage" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/khrid/ha-sinergy/badges/coverage.json"></a>
  <a href="https://github.com/khrid/ha-sinergy/actions/workflows/validate.yml"><img alt="hassfest + HACS" src="https://github.com/khrid/ha-sinergy/actions/workflows/validate.yml/badge.svg"></a>
  <a href="https://github.com/khrid/ha-sinergy/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/khrid/ha-sinergy/actions/workflows/codeql.yml/badge.svg"></a>
  <a href="docs/security-audit.md"><img alt="Security review" src="https://img.shields.io/badge/security%20review-2026--12-success?logo=shieldsdotio"></a>
  <img alt="Ruff" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json">
</p>

> **Non officiel.** Cette intégration n'est ni développée ni soutenue par Sinergy ou par l'éditeur du portail EBP. Elle lit les données de **ton propre compte**, comme le fait ton navigateur.
>
> **Unofficial.** Not affiliated with or endorsed by Sinergy or the EBP portal vendor. It reads data from **your own account**, the same way your browser does.

[Français](#français) · [English](#english)

---

## Français

Importe dans Home Assistant la consommation électrique **au quart d'heure** publiée sur le portail client Sinergy (Martigny), ou sur tout autre portail client « EBP » (`…/ebpapi/…`).

> **État du portail Sinergy (28.12.2026).** Le nouveau portail client est encore en construction ; Sinergy annonce son lancement officiel courant janvier 2027. D'ici là, des données peuvent manquer, être à 0 kWh ou disparaître temporairement (vu fin décembre 2026 : réponses vides pour toutes les périodes testées). Ce n'est pas une panne de l'intégration, et l'historique déjà importé dans Home Assistant est conservé. **Ne supprime pas la statistique pour la réimporter tant que le portail est vide :** tu perdrais l'historique.

### Ce que ça fait
- **Connexion** avec ton e-mail et ton mot de passe du portail (pas de double authentification).
- **Détection automatique** du numéro client et des points de mesure. S'il y en a plusieurs, tu choisis dans une liste.
- **Historique :** importe jusqu'à 365 jours (réglable) dans une statistique externe (kWh, par heure), utilisable dans le **tableau Énergie** et les cartes de statistiques.
- **Mise à jour toutes les 6 heures** : nouvelles heures, et reprise des **3 derniers jours** pour intégrer les corrections du portail (valeurs estimées puis réelles).
- **Deux capteurs :** consommation de la dernière journée complète, date de la dernière donnée importée.
- **Portail injoignable ?** Le capteur de diagnostic **Portail joignable** passe à « Déconnecté » avec la cause (DNS, pas de réponse, connexion impossible, erreur HTTP du portail) et l'heure du prochain essai. Après un échec, nouvel essai dans 10 min, puis 30 min, 1 h, 2 h. Les capteurs gardent leur valeur pendant les 2 premiers échecs ; ils deviennent indisponibles au 3e.
- **Action `sinergy.simulation` (dry run) :** récupère une période (31 jours au maximum) et affiche les kWh par jour **sans rien importer** (réservée aux administrateurs).
- **Coût (option)** d'après les **tarifs officiels de l'ElCom** : statistique de coût en CHF par heure (prix de chaque année, TVA comprise ou non), capteur **Prix du kWh** (change seul au 1er janvier, utilisable dans le tableau Énergie) et **Coût dernière journée**. Fonctionne pour tout gestionnaire de réseau suisse.
- **Plusieurs compteurs :** ajoute l'intégration une fois par compteur ; chacun a sa propre statistique `sinergy:<point de mesure>`.
- **Diagnostics** téléchargeables, données personnelles masquées.

### À savoir
- **Les données ne sont pas en direct.** Le portail publie la journée en général le lendemain. Pour du temps réel, utilise un lecteur sur l'interface client du compteur (par ex. whatwatt Go) ; cette intégration sert alors de référence officielle et d'historique.
- **Ne mets pas deux sources pour le même compteur** dans le tableau Énergie : la consommation serait comptée deux fois.
- Au-delà des 3 derniers jours, les heures ne sont plus modifiées. Pour réimporter une période plus ancienne, supprime la statistique (Outils de développement > Statistiques) puis recharge l'intégration.

### Installation
1. **Paramètres > Marketplace** (ou HACS avant 2026.11) > menu ⋮ > **Dépôts personnalisés** > ajoute `https://github.com/khrid/ha-sinergy`, catégorie **Intégration**.
2. Installe **Sinergy / EBP customer portal**, puis redémarre Home Assistant.
3. **Paramètres > Appareils et services > Ajouter une intégration > Sinergy**.
4. Saisis ton e-mail et ton mot de passe. Pour un autre fournisseur EBP, remplace l'adresse du portail.

Installation manuelle : copie `custom_components/sinergy` dans le dossier `custom_components` de ta configuration.

### Coût de l'électricité (tarifs ElCom)
Page de l'intégration > **Configurer** : coche « Calculer le coût », indique ton gestionnaire de réseau (il figure sur ta facture), ta commune (les taxes communales varient) et ton profil de consommation ElCom (H1 à H8).

- Prix retenu : **prix du kWh** = énergie + utilisation du réseau + éléments Swissgrid (services système, réserve d'électricité, coûts solidaires) + supplément réseau (art. 35 LEne) + taxes communales, pour l'année de chaque heure, **TVA comprise** si l'option est cochée (taux de l'année : 8,1 % depuis 2024).
- **Abonnements** (réseau et comptage, en CHF par mois) : option pour les répartir sur chaque heure, afin que le coût du mois corresponde à la facture.
- Contrôlé avec la fiche tarifaire officielle Sinergy 2026 : 22,23 ct/kWh hors TVA, soit 24,03 ct TTC.
- Source : [ElCom](https://www.elcom.admin.ch/), données publiques de la Confédération (LINDAS). Aucun identifiant n'est envoyé ; seuls le numéro du gestionnaire, la commune et le profil figurent dans la requête.
- Limites : tarifs « standard » à prix unique. Pour les années à double tarif (heures pleines / creuses, par exemple Sinergy jusqu'en 2025), le prix est la moyenne pondérée publiée par l'ElCom pour le profil choisi.

### Dépannage
```yaml
logger:
  logs:
    custom_components.sinergy: debug
```
Lance ensuite `sinergy.simulation` sur un jour et joins à ton ticket son résultat et les **diagnostics** (page de l'intégration > ⋮ > Télécharger les diagnostics). **Ne publie jamais** de fichier HAR, de jeton ni de mot de passe.

---

## English

Imports **15-minute** electricity consumption from the Sinergy (Martigny, Switzerland) customer portal, or any other “EBP” customer portal (`…/ebpapi/…`), into Home Assistant.

> **Sinergy portal status (28 Dec 2026).** The new customer portal is still under construction; Sinergy expects to launch it officially during January 2027. Until then, data may be missing, read 0 kWh or disappear temporarily (seen in late December 2026: empty responses for every period tested). This is not a fault in the integration, and history already imported into Home Assistant is kept. **Don't delete the statistic to re-import it while the portal is empty:** you would lose that history.

### Features
- **Sign-in** with your portal e-mail and password (no two-factor authentication).
- **Automatic discovery** of the customer number and metering points; pick one from a list if there are several.
- **History:** imports up to 365 days (configurable) into an external statistic (kWh, hourly), usable in the **Energy dashboard** and statistics cards.
- **Updates every 6 hours**: new hours, plus the **last 3 days** again to pick up portal corrections (estimated then actual values).
- **Two sensors:** last full day's consumption, timestamp of the latest imported data.
- **Portal unreachable?** The **Portal reachable** diagnostic sensor turns off with the cause (DNS, no response, connection refused, portal HTTP error) and the next retry time. After a failure, retries in 10 min, then 30 min, 1 h, 2 h. Sensors keep their value for the first 2 failures and become unavailable on the 3rd.
- **`sinergy.simulation` action (dry run):** fetches a period (31 days max) and returns kWh per day **without importing anything** (admins only).
- **Cost (option)** from the **official ElCom tariffs**: hourly CHF cost statistic (each year's price, VAT included or not), **kWh price** sensor (changes by itself on 1 January, usable in the Energy dashboard) and **Last day cost**. Works for any Swiss grid operator.
- **Several meters:** add the integration once per meter; each gets its own `sinergy:<metering point>` statistic.
- Downloadable **diagnostics** with personal data redacted.

### Good to know
- **Data is not real-time.** The portal usually publishes a day on the next day. For live data use a reader on the meter's customer interface; this integration then serves as the official reference and history.
- **Don't add two sources for the same meter** in the Energy dashboard, or consumption is counted twice.
- Hours older than 3 days are no longer changed. To re-import an older period, delete the statistic (Developer tools > Statistics) and reload the integration.

### Installation
1. **Settings > Marketplace** (or HACS before 2026.11) > ⋮ menu > **Custom repositories** > add `https://github.com/khrid/ha-sinergy`, category **Integration**.
2. Install **Sinergy / EBP customer portal** and restart Home Assistant.
3. **Settings > Devices & services > Add integration > Sinergy**.
4. Enter your e-mail and password. For another EBP utility, change the portal address.

### Electricity cost (ElCom tariffs)
Integration page > **Configure**: tick “Compute cost”, enter your grid operator (on your bill), your municipality (municipal levies differ) and your ElCom consumption profile (H1 to H8). Variable kWh price = energy + grid usage + grid surcharge + levies, per year; annual fixed charges are not included (shown as price sensor attributes). Source: ElCom federal open data (LINDAS), no credentials sent. Single-rate “standard” tariffs only for now.

### Troubleshooting
Enable debug logging (see the YAML above), run `sinergy.simulation` for one day and attach its result and the **diagnostics** (integration page > ⋮ > Download diagnostics) to your issue. **Never post** HAR files, tokens or passwords.

## Qualité et sécurité / Quality and security

- **Tests automatisés** à chaque modification : connexion (PKCE, contrôle `state`), refus des adresses non HTTPS et des formulaires hébergés ailleurs, lecture des séries kW / kWh / index cumulé, formulaire de configuration, import sans doublon, reprise des corrections, changements d'heure, connexions simultanées, réponses trop volumineuses, simulation, diagnostics masqués. Automated tests run on every change.
- **Analyse statique :** Ruff (dont règles de sécurité), Bandit, CodeQL. **Static analysis:** Ruff (incl. security rules), Bandit, CodeQL.
- **Revue de sécurité** documentée : [docs/security-audit.md](docs/security-audit.md). Signalement de vulnérabilités : [SECURITY.md](SECURITY.md).
- Aucune dépendance Python externe. No third-party Python dependencies.

### Développement / Development
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt pytest-cov ruff
pytest --cov
ruff check . && ruff format --check .
```

## Licence / License
MIT
