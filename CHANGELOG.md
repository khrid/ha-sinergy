# Changelog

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
