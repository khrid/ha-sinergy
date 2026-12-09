# Revue de sécurité / Security review

| | |
|---|---|
| Version revue | 0.5.0 (revue initiale : 0.3.0) |
| Date | 2026-12-09 |
| Périmètre | Tout `custom_components/sinergy/` (connexion, client API, formulaire, import, action, capteurs, diagnostics) |
| Méthode | Relecture manuelle ligne à ligne, analyse statique (Ruff règles `S` / Bandit, CodeQL `security-extended`), tests automatisés des propriétés de sécurité |
| Réalisée par | Claude (IA d'Anthropic) à la demande du mainteneur |

> Il s'agit d'une revue de code documentée, **pas d'un audit indépendant certifié**.
> This is a documented code review, **not a certified independent audit**.

## Résultats / Findings

| # | Gravité | Constat | Statut | Test |
|---|---|---|---|---|
| 1 | Moyenne | L'adresse du portail saisie n'était pas contrôlée : le mot de passe pouvait partir en HTTP non chiffré. | Corrigé : HTTPS obligatoire (formulaire et client). | `test_portail_non_https_refuse`, `test_require_https_*` |
| 2 | Moyenne | La configuration publique du portail (adresse de l'API et du serveur de connexion) était acceptée sans contrôle. | Corrigé : HTTPS obligatoire pour chaque adresse annoncée. | `test_configuration_portail_non_https_refusee` |
| 3 | Moyenne | L'adresse d'envoi du formulaire de connexion était lue dans la page HTML sans contrôle : une page altérée pouvait faire envoyer le mot de passe à un autre serveur. | Corrigé : même serveur que celui de connexion, en HTTPS ; sinon rien n'est envoyé. | `test_formulaire_sur_autre_serveur_refuse` |
| 4 | Faible | Aucun délai maximal par requête (5 minutes par défaut). | Corrigé : 60 secondes. | — |
| 5 | Faible | L'action `sinergy.simulation` renvoyait la consommation à tout utilisateur, or la consommation révèle les présences au domicile. | Corrigé : réservée aux administrateurs. | `test_simulation_reservee_aux_administrateurs` |
| 6 | Faible | Session HTTP du formulaire fermée de façon incorrecte, session de l'entrée jamais fermée au rechargement. | Corrigé : sessions dédiées, fermées au déchargement. | `test_dechargement_ferme_la_session` |
| 7 | Faible | Une réponse du portail mal formée provoquait des erreurs non gérées. | Corrigé : validation et message d'erreur clair. | `test_reponses_invalides` |
| 8 | Info | La signature du jeton d'accès n'est pas vérifiée. | Accepté : seul le numéro client y est lu ; le jeton vient d'être reçu en HTTPS et n'accorde aucun droit local. | `test_numero_client_absent_du_jeton` |
| 9 | Info | Le mot de passe est stocké dans la configuration de Home Assistant (`.storage`), comme pour toute intégration à identifiants : il sert à se reconnecter. | Accepté. Recommandation : chiffrer les sauvegardes de Home Assistant. | — |
| 10 | Info | Risque de fuite via les tickets (fichiers HAR contenant des jetons). | Corrigé : diagnostics avec identifiant, mot de passe, numéro client, point de mesure et adresse masqués. | `test_diagnostics_masques` |
| 12 | Moyenne | Mise à jour et simulation pouvaient se connecter en même temps et effacer mutuellement leurs cookies de connexion (échec, voire demande de reconnexion injustifiée). | Corrigé en 0.4.0 : une seule connexion à la fois. | `test_une_seule_connexion_a_la_fois` |
| 13 | Faible | Taille des réponses du portail non limitée (saturation mémoire possible sur une petite machine). | Corrigé en 0.4.0 : 20 Mo au maximum, annoncés ou reçus. | `test_reponse_trop_volumineuse*` |
| 14 | Faible | Les erreurs réseau journalisaient l'adresse appelée, qui contient le point de mesure (donnée personnelle). | Corrigé en 0.4.0 : seul le type d'erreur est journalisé. | `test_erreur_reseau_sans_adresse_dans_les_journaux` |
| 15 | Faible | Réponse de jeton incomplète non contrôlée. | Corrigé en 0.4.0. | `test_reponse_de_jeton_incomplete` |
| 11 | Fonctionnel | Deux compteurs auraient écrit dans la même statistique. | Corrigé : une statistique par compteur (l'ancienne est conservée pour les installations existantes). | `test_identifiant_historique_conserve` |

| 16 | Fonctionnel | Les valeurs estimées puis corrigées par le portail n'étaient jamais reprises. | Corrigé en 0.4.0 : réimport des 3 derniers jours, totaux recalculés. | `test_corrections_du_portail_reprises` |

## Ajout 0.5.0 : tarifs ElCom

- Nouvelle connexion sortante vers `lindas.admin.ch` (données publiques de la Confédération), en HTTPS, sans identifiant. Contenu des requêtes : numéro du gestionnaire de réseau, commune et profil de consommation, aucune donnée de compte ni de consommation.
- Pas d'injection possible dans les requêtes SPARQL : la recherche par nom se fait localement ; seuls des nombres validés (`int`) et une catégorie prise dans une liste fermée sont insérés. Test : `test_recherche_locale_sans_injection`, `test_categorie_inconnue`.
- Même plafond de taille (20 Mo) et même délai (60 s) que pour le portail ; une panne de l'ElCom n'interrompt pas l'import (`test_elcom_indisponible_n_empeche_pas_l_import`).
- Diagnostics : commune masquée.

## Points ouverts / Open items

- Le mot de passe est conservé pour pouvoir se reconnecter (constat 9). Piste étudiée : un jeton de longue durée (« accès hors ligne ») à la place, si le portail l'autorise.

## Points vérifiés sans constat / Checked, no finding

- Protection PKCE (S256) et contrôle du paramètre `state` (CSRF) à la connexion.
- Redirection de connexion acceptée uniquement vers l'adresse du portail.
- Cookies de connexion isolés par compteur, jamais partagés avec Home Assistant.
- Aucun jeton, mot de passe ni identifiant dans les journaux.
- Aucune exécution de code, commande système, désérialisation risquée ni écriture de fichier.
- Aucune dépendance Python externe ; actions GitHub surveillées par Dependabot.
- Rythme d'accès au portail limité : toutes les 6 heures, tranches de 14 jours, pause entre les appels.

## Contrôles continus / Continuous checks

Chaque modification passe automatiquement : tests, couverture, Ruff (dont règles de sécurité), Bandit, CodeQL, hassfest et validation HACS.
