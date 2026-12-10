# Changelog

## 0.7.0 — 2026-12-10
### Fiabilité / Reliability
- Après un échec de mise à jour, **nouvel essai dans 10 min**, puis 30 min, 1 h, 2 h, au lieu d'attendre 6 h (il fallait recharger l'intégration à la main). Retry after 10 min, 30 min, 1 h, 2 h instead of waiting 6 h.
- Un échec passager ne rend plus les capteurs indisponibles : valeur gardée pendant 2 échecs, simple avertissement dans le journal (plus d'erreur pour une coupure réseau d'une nuit). Transient failures keep sensor values and log a warning.
- Message d'erreur selon la cause : « Serveur Sinergy introuvable (DNS) », « pas de réponse », « connexion impossible », « connexion coupée ». Clear cause in error messages.
### Ajouts / Added
- Capteur de diagnostic **Portail joignable** (connectivité) avec la cause de l'échec, le nombre d'échecs consécutifs, la dernière réussite et le prochain essai. Portal reachable diagnostic sensor.
- Diagnostics : échecs consécutifs et dernière erreur.

## 0.6.0 — 2026-12-09
### Correction du prix / Price fix
- Le prix du kWh inclut maintenant les éléments Swissgrid facturés par kWh (services système, réserve d'électricité, coûts solidaires), retrouvés dans les données ElCom. Contrôle avec la fiche Sinergy 2026 : 22,23 ct hors TVA (0,73 ct manquaient), 24,03 ct TTC. kWh price now includes Swissgrid per-kWh items.
### Ajouts / Added
- Option : inclure les abonnements (réseau, comptage), répartis sur chaque heure.
- Attributs du capteur de prix : éléments Swissgrid, abonnements inclus ou non.

## 0.5.0 — 2026-12-09
### Ajouts / Added
- Coût d'après les **tarifs officiels de l'ElCom** (données publiques) : options (gestionnaire, commune, profil H1–H8, TVA), statistique de coût en CHF par heure avec le prix de chaque année, capteurs « Prix du kWh » et « Coût dernière journée », coût dans la simulation. Cost from official ElCom tariffs.
- Le coût suit les corrections du portail (fenêtre de 3 jours) et est recalculé sur tout l'historique au chargement.
- Une indisponibilité de l'ElCom n'empêche pas l'import de la consommation.

## 0.4.1 — 2026-12-09
### Correction / Fixed
- 0.4.0 : les réponses volumineuses du portail, reçues en plusieurs paquets, n'étaient lues qu'en partie (« Réponse du portail illisible »). Lecture complète par morceaux, test de régression ajouté. Large portal responses received in several packets were only partly read.

## 0.4.0 — 2026-12-09
### Fiabilité des données / Data reliability
- Les 3 derniers jours sont réimportés à chaque mise à jour : les valeurs estimées puis corrigées par le portail sont reprises, les totaux recalculés. Last 3 days re-imported on each update to pick up portal corrections.
- Une heure déjà importée mais absente d'une réponse ultérieure garde sa valeur.
- Tests des changements d'heure (journées de 23 et 25 heures).
### Sécurité / Security
- Une seule connexion au portail à la fois (verrou) : plus de connexions concurrentes qui s'effacent leurs cookies.
- Taille des réponses du portail plafonnée à 20 Mo.
- Réponse de jeton validée.
- Les erreurs réseau ne journalisent plus l'adresse appelée (qui contient le point de mesure).

## 0.3.0 — 2026-12-09
### Sécurité / Security
- HTTPS obligatoire pour l'adresse du portail et pour les adresses qu'il annonce.
- Le mot de passe n'est envoyé qu'au serveur de connexion déclaré (contrôle du formulaire).
- Délai maximal de 60 s par requête.
- Action `sinergy.simulation` réservée aux administrateurs.
- Validation des réponses du portail.
### Ajouts / Added
- Diagnostics téléchargeables, données personnelles masquées.
- Une statistique par compteur (`sinergy:<point de mesure>`) ; les installations existantes gardent `sinergy:consommation`.
- Paramètre `config_entry_id` pour la simulation avec plusieurs compteurs.
- Tests automatisés, couverture, Ruff, Bandit, CodeQL, Dependabot, rapport de revue de sécurité.
### Corrections / Fixed
- Session HTTP fermée au déchargement de l'intégration.

## 0.2.2 — 2026-12-09
- Correction de l'avertissement de fermeture de session dans le formulaire.

## 0.2.1 — 2026-12-09
- Picto de l'intégration.

## 0.2.0 — 2026-12-09
- Première version publique : connexion, détection automatique, import de l'historique, simulation.
