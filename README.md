<p align="center"><img src="custom_components/sinergy/brand/icon@2x.png" width="128" alt=""></p>

# Sinergy / EBP customer portal for Home Assistant

> **Non officiel.** Cette intégration n'est ni développée ni soutenue par Sinergy ou par l'éditeur du portail EBP. Elle lit les données de **ton propre compte**, comme le fait ton navigateur.
>
> **Unofficial.** Not affiliated with or endorsed by Sinergy or the EBP portal vendor. It reads data from **your own account**, the same way your browser does.

[Français](#français) · [English](#english)

---

## Français

Importe dans Home Assistant la consommation électrique **au quart d'heure** publiée sur le portail client Sinergy (Martigny), ou sur tout autre portail client « EBP » (`…/ebpapi/…`).

### Ce que ça fait
- **Connexion** avec ton e-mail et ton mot de passe du portail (pas de double authentification).
- **Détection automatique** du numéro client et des points de mesure. S'il y en a plusieurs, tu choisis dans une liste.
- **Historique :** importe jusqu'à 365 jours (réglable) dans une statistique externe `sinergy:consommation` (kWh, par heure), utilisable dans le **tableau Énergie** et les cartes de statistiques.
- **Mise à jour toutes les 6 heures**, en ajoutant uniquement les nouvelles heures.
- **Deux capteurs :** consommation de la dernière journée complète, date de la dernière donnée importée.
- **Action `sinergy.simulation` (dry run) :** récupère une période (31 jours au maximum) et affiche les kWh par jour **sans rien importer**.

### À savoir
- **Les données ne sont pas en direct.** Le portail publie la journée en général le lendemain. Pour du temps réel, utilise un lecteur sur l'interface client du compteur (par ex. whatwatt Go) ; cette intégration sert alors de référence officielle et d'historique.
- **Ne mets pas deux sources pour le même compteur** dans le tableau Énergie : la consommation serait comptée deux fois.
- Les heures sont importées une seule fois. Pour réimporter une période, supprime la statistique (Outils de développement > Statistiques) puis recharge l'intégration.

### Installation
1. HACS > menu ⋮ > **Dépôts personnalisés** > ajoute `https://github.com/khrid/ha-sinergy`, catégorie **Intégration**.
2. Installe **Sinergy / EBP customer portal**, puis redémarre Home Assistant.
3. **Paramètres > Appareils et services > Ajouter une intégration > Sinergy**.
4. Saisis ton e-mail et ton mot de passe. Pour un autre fournisseur EBP, remplace l'adresse du portail.

Installation manuelle : copie `custom_components/sinergy` dans le dossier `custom_components` de ta configuration.

### Dépannage
```yaml
logger:
  logs:
    custom_components.sinergy: debug
```
Lance ensuite `sinergy.simulation` sur un jour et joins le résultat à ton ticket. **Ne publie jamais** de fichier HAR, de jeton ni de mot de passe.

---

## English

Imports **15-minute** electricity consumption from the Sinergy (Martigny, Switzerland) customer portal, or any other “EBP” customer portal (`…/ebpapi/…`), into Home Assistant.

### Features
- **Sign-in** with your portal e-mail and password (no two-factor authentication).
- **Automatic discovery** of the customer number and metering points; pick one from a list if there are several.
- **History:** imports up to 365 days (configurable) into an external statistic `sinergy:consommation` (kWh, hourly), usable in the **Energy dashboard** and statistics cards.
- **Updates every 6 hours**, adding new hours only.
- **Two sensors:** last full day's consumption, timestamp of the latest imported data.
- **`sinergy.simulation` action (dry run):** fetches a period (31 days max) and returns kWh per day **without importing anything**.

### Good to know
- **Data is not real-time.** The portal usually publishes a day on the next day. For live data use a reader on the meter's customer interface; this integration then serves as the official reference and history.
- **Don't add two sources for the same meter** in the Energy dashboard, or consumption is counted twice.
- Hours are imported once. To re-import a period, delete the statistic (Developer tools > Statistics) and reload the integration.

### Installation
1. HACS > ⋮ menu > **Custom repositories** > add `https://github.com/khrid/ha-sinergy`, category **Integration**.
2. Install **Sinergy / EBP customer portal** and restart Home Assistant.
3. **Settings > Devices & services > Add integration > Sinergy**.
4. Enter your e-mail and password. For another EBP utility, change the portal address.

### Troubleshooting
Enable debug logging (see the YAML above), run `sinergy.simulation` for one day and attach the result to your issue. **Never post** HAR files, tokens or passwords.

## License
MIT
