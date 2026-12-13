"""Constantes de l'intégration Sinergy / portails clients EBP."""

DOMAIN = "sinergy"

# Portail par défaut. Tout portail « EBP » fonctionne : sa configuration publique
# (/ebpapi/ebp/config/by-origin/) donne l'API, le serveur Keycloak et le client.
DEFAULT_PORTAL = "https://portail-ebp.sinergy.ch"

# aggregation=8 : quarts d'heure
AGGREGATION_15MIN = 8
# Catégorie de facturation « électricité » dans le portail
INVOICE_TYPE_CATEGORY = 1

CONF_PORTAL = "portal"
CONF_METERING_POINT = "metering_point"
CONF_SUBJECT_ID = "subject_id"
CONF_ROLE = "role"
CONF_HISTORY_DAYS = "history_days"
CONF_STATISTIC_ID = "statistic_id"
# Identifiant historique (première version) : conservé pour les installations existantes.
LEGACY_STATISTIC_ID = f"{DOMAIN}:consommation"
DEFAULT_HISTORY_DAYS = 365
DEFAULT_ROLE = "1"

# Taille des tranches de téléchargement (jours) et pause entre deux appels
CHUNK_DAYS = 14
# Délai maximal d'une requête vers le portail (secondes)
REQUEST_TIMEOUT = 60
# Taille maximale d'une réponse du portail (octets)
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
# Jours réimportés à chaque mise à jour pour reprendre les corrections du portail
REIMPORT_DAYS = 3
PAUSE_SECONDS = 2
# Mise à jour normale toutes les 6 h ; après un échec, nouvel essai plus tôt
# (10 min, 30 min, 1 h, 2 h, puis l'intervalle normal).
UPDATE_INTERVAL_HOURS = 6
RETRY_MINUTES = (10, 30, 60, 120)
# Échecs consécutifs tolérés sans rendre les capteurs indisponibles (les données sont
# journalières : une coupure réseau passagère ne doit pas les effacer).
FAILURES_BEFORE_UNAVAILABLE = 3

# Options : coût d'après les tarifs officiels de l'ElCom
OPT_COUT = "cout"
OPT_RECHERCHE = "recherche"
OPT_OPERATEUR = "operateur"
OPT_OPERATEUR_NOM = "operateur_nom"
OPT_COMMUNE = "commune"
OPT_COMMUNE_NOM = "commune_nom"
OPT_CATEGORIE = "categorie"
OPT_TVA = "tva"
OPT_ABONNEMENTS = "abonnements"
DEFAULT_CATEGORIE = "H2"
# Tarifs ElCom relus au plus une fois par jour
TARIFS_MAX_AGE_HOURS = 24

# Avertissement : suite de quarts d'heure à 0 kWh à la fin des données. Le portail
# bouche avec des zéros les mesures qu'il n'a pas reçues du compteur (vu le 11.12.2026 :
# 0 partout dès 05:45 alors que le compteur mesurait). Une maison ne consomme jamais
# 0 pendant des heures : au-delà de ce seuil, réparation + capteur de problème.
ZEROS_ALERTE_HEURES = 6
