# Changelog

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
