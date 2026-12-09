# Security policy / Politique de sécurité

## Signaler une vulnérabilité / Reporting a vulnerability

**Ne publie pas de ticket public.** Utilise le signalement privé de GitHub :
onglet **Security > Report a vulnerability** de ce dépôt.

**Do not open a public issue.** Use GitHub private vulnerability reporting:
**Security > Report a vulnerability** tab of this repository.

Réponse sous 7 jours / Answer within 7 days.

## Versions prises en charge / Supported versions

Seule la dernière version publiée reçoit les correctifs.
Only the latest release receives fixes.

## Principes / Design principles

- Identifiants saisis uniquement dans l'interface de Home Assistant, jamais dans des fichiers YAML.
- Tout le trafic en **HTTPS** ; le mot de passe n'est envoyé qu'au serveur de connexion déclaré par le portail.
- Jetons d'accès gardés **en mémoire** uniquement, jamais journalisés.
- Aucune dépendance Python externe.
- Diagnostics téléchargeables avec données personnelles masquées : à joindre aux tickets **à la place** d'un fichier HAR.

Rapport de revue : [docs/security-audit.md](docs/security-audit.md).
