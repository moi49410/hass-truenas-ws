<img src="docs/icon.svg" width="96" align="right" alt="">

# TrueNAS SCALE (WebSocket) pour Home Assistant

Intégration Home Assistant pour **TrueNAS SCALE 25.04 et plus récent** (testée pour 25.10),
qui utilise uniquement l'**API JSON-RPC 2.0 sur WebSocket**, la seule conservée par
TrueNAS 26 (l'ancienne API REST y est supprimée).

Elle reprend le schéma de noms d'entités de l'ancienne intégration communautaire
`truenas` : elle peut la remplacer **sans toucher aux automatisations ni aux tableaux de bord**.

> ⚠️ Version 0.1 : premiers tests. Les retours (journaux, diagnostics) sont les bienvenus
> dans les *issues*.

## Fonctions

| Catégorie | Entités | Exemple d'entity_id |
|---|---|---|
| Système | disponibilité depuis (uptime), température CPU, charge 1/5/15 min, CPU %, mémoire %, taille ARC | `sensor.truenas_system_temperature` |
| Pools | espace libre (GiB) + attributs (scrub, état…), santé | `sensor.truenas_system_tank_free`, `binary_sensor.truenas_system_tank_healthy` |
| Réseau | débit RX / TX par interface physique | `sensor.truenas_system_eth0_rx` |
| Datasets | espace utilisé (GiB) + propriétés ZFS | `sensor.truenas_datasets_tank_media` |
| Disques | température (°C) + modèle, série, taille… | `sensor.truenas_disks_sda` |
| Services | en marche / arrêté | `binary_sensor.truenas_services_cifs` |
| Apps | en marche / arrêtée, interrupteur pour démarrer / arrêter, mise à jour installable | `binary_sensor.truenas_apps_my_app`, `switch.truenas_apps_my_app`, `update.truenas_apps_my_app` |
| Réplications | état de la dernière exécution (`SUCCESS`, `FAILED`, `RUNNING`…) | `sensor.truenas_replication_my_task` |
| Synchro cloud | état de la dernière exécution | `sensor.truenas_cloudsync_my_task` |
| Snapshots périodiques | état de la tâche | `sensor.truenas_snapshot_tasks_tank` |
| Système | mise à jour de TrueNAS installable (le NAS redémarre) | `update.truenas_system` |
| Système | boutons redémarrer / éteindre le NAS | `button.truenas_system_reboot`, `button.truenas_system_shutdown` |
| Système | allumer le NAS (Wake-on-LAN, fonctionne NAS éteint) | `button.truenas_system_power_on`, action `truenas_ws.wake` |
| Système | vérifie qu'un script de démarrage active le Wake-on-LAN (`ethtool -s <interface> wol g` en Post Init) | `binary_sensor.truenas_system_wake_on_lan_at_boot` |
| Alertes | alertes TrueNAS actives en direct (nombre + texte), problème si niveau ≥ WARNING, événement `truenas_ws_alert` à chaque nouvelle alerte | `sensor.truenas_system_alerts`, `binary_sensor.truenas_system_alert` |
| Pools | organisation (data, special, log, cache…) dans l'attribut `Topology`, état du scrub et bouton pour en lancer un | `sensor.truenas_system_tank_scrub`, `button.truenas_system_tank_start_scrub` |
| Disques | santé : rôle dans le pool, erreurs ZFS lecture/écriture/checksum, alertes TrueNAS qui citent le disque (SMART, température) | `binary_sensor.truenas_disks_sda_health` |
| Disques | lancer un test SMART court ou long | `button.truenas_system_smart_short_test` |
| Tâches | progression en % des réplications et synchros cloud en cours | `sensor.truenas_replication_my_task_progress` |
| Apps | CPU et mémoire de chaque app | `sensor.truenas_apps_my_app_cpu`, `sensor.truenas_apps_my_app_memory` |
| Partages | activer / couper chaque partage SMB | `switch.truenas_shares_public` |
| Configuration | sauvegarde de la configuration TrueNAS dans `<config>/truenas_backups` (10 gardées) | `button.truenas_system_config_backup`, action `truenas_ws.config_backup` |
| Pools | remplissage en % | `sensor.truenas_system_tank_usage` |
| Pools | branché / débranché : reste disponible quand le pool est exporté (disque de sauvegarde externe), au lieu de passer « indisponible » | `binary_sensor.truenas_system_externe_connected` |
| Tâches | date de la dernière réussite de chaque réplication et synchro cloud, gardée après un échec, un redémarrage de Home Assistant ou l'export du pool cible | `sensor.truenas_replication_my_task_last_success`, `sensor.truenas_cloudsync_my_task_last_success` |

Les statistiques en direct (CPU, mémoire, ARC, réseau) arrivent par l'événement
`reporting.realtime`. Le reste est lu toutes les 30 s (réglable), les températures de
disque toutes les 5 min (TrueNAS ne les rafraîchit pas plus souvent) et les mises à jour
toutes les 30 min.

Les nouveaux éléments apparaissent sans redémarrage : pool importé, disque branché, app
installée, nouvelle tâche…

### Réglages modifiables depuis Home Assistant (0.8.0)

Actions qui changent des réglages sans jamais rien supprimer :

| Action | Effet |
|---|---|
| `truenas_ws.task_update` | activer/désactiver une réplication, une tâche d'instantanés ou une synchro cloud, changer son horaire (champs cron) |
| `truenas_ws.share_update` | activer/désactiver un partage SMB ou NFS, lecture seule, description |
| `truenas_ws.dataset_update` | quota, refquota, commentaire d'un dataset |
| `truenas_ws.dataset_lock` / `dataset_unlock` | verrouiller un dataset chiffré par phrase secrète / déverrouiller un dataset chiffré par clé avec la clé gardée à l'export |
| `truenas_ws.user_create` / `user_update` | créer un compte, changer nom, mot de passe, groupes, verrouillage, accès SMB (comptes intégrés refusés) |

Supprimer une tâche, un partage, un dataset, un pool ou un compte reste réservé à l'interface TrueNAS.

**Verrou des réglages.** Dans les options de l'intégration, choisis un code (4 caractères minimum ; seule une empreinte salée est gardée).
Les actions ci-dessus, ainsi que le redémarrage et l'arrêt du NAS, sont alors refusées tant que l'entité
`lock.truenas_system_settings_lock` n'a pas été déverrouillée avec ce code ; elle se reverrouille seule après 15 minutes
et à chaque redémarrage de Home Assistant. Après 5 codes faux, les essais sont bloqués 15 minutes.
L'import/export de pool, les réplications et les autres lectures ne sont pas concernés, pour que les sauvegardes automatiques continuent.
Le mot de passe passé à `user_create`/`user_update` apparaît dans les traces d'une automatisation : appelle ces actions depuis l'outil Actions.

### Disque de sauvegarde externe chiffré

TrueNAS efface de sa base la clé d'un pool chiffré quand on l'exporte : au branchement suivant, le pool reste verrouillé.
Depuis la 0.7.0, `truenas_ws.pool_export` garde d'abord dans Home Assistant la clé de chaque dataset chiffré **par clé**
(pas par phrase secrète), et `truenas_ws.pool_import` s'en sert pour déverrouiller le pool juste après l'import
(`unlocked_with_saved_keys` dans la réponse). Si une clé ne peut pas être gardée, l'export est annulé.
La clé est stockée dans l'entrée de configuration de l'intégration (et donc dans les sauvegardes de Home Assistant) :
garde aussi une copie exportée depuis TrueNAS ailleurs que sur le NAS.

Exemple : être prévenu quand la sauvegarde externe a plus de 15 jours.

```yaml
triggers:
  - trigger: template
    value_template: >
      {{ now() - states('sensor.truenas_replication_copie_vers_disque_externe_last_success')
         | as_datetime > timedelta(days=15) }}
actions:
  - action: notify.notify
    data:
      message: "Sauvegarde externe de plus de 15 jours : branche le disque."
```

### Actions

`truenas_ws.service_start` / `service_stop` / `service_restart`,
`truenas_ws.app_start` / `app_stop` / `app_restart`,
`truenas_ws.cloudsync_run`, `truenas_ws.replication_run`,
`truenas_ws.dataset_snapshot_create`, `truenas_ws.system_reboot`, `truenas_ws.system_shutdown`,
`truenas_ws.pool_import` / `pool_export` (disque de sauvegarde externe par exemple).
`truenas_ws.replication_run` accepte `wait: true` pour attendre la fin et renvoyer le résultat.

```yaml
action: truenas_ws.replication_run
data:
  name: "Replicate tank"
```

## Installation

1. HACS → menu ⋮ → **Dépôts personnalisés** → URL de ce dépôt, catégorie **Intégration**.
2. Installer **TrueNAS SCALE (WebSocket)**, puis redémarrer Home Assistant.
3. Dans TrueNAS : menu utilisateur (en haut à droite) → **API Keys** → **Add**.
   Une clé liée à un utilisateur en lecture seule suffit pour la surveillance ; les
   actions et mises à jour demandent un utilisateur administrateur.
4. Home Assistant → Paramètres → Appareils et services → **Ajouter une intégration** →
   *TrueNAS SCALE (WebSocket)* → adresse du NAS et clé API.

La connexion se fait **toujours en HTTPS** (`wss://<hôte>/api/current`) : TrueNAS révoque
automatiquement une clé API utilisée en HTTP simple. Avec le certificat auto-signé
d'origine, laissez « Vérifier le certificat SSL » désactivé.

## Remplacer l'ancienne intégration `truenas` en gardant les mêmes entités

Les entity_id sont construits comme avant : `<plateforme>.truenas_<catégorie>_<élément>`.
Pour qu'ils soient repris à l'identique, il faut que les anciens soient libérés **avant**
d'ajouter la nouvelle intégration :

1. Paramètres → Appareils et services → **TrueNAS** (l'ancienne) → ⋮ → **Supprimer**.
   Ses entités disparaissent du registre, l'historique (lié à l'entity_id) est conservé.
2. HACS → ancienne intégration TrueNAS → **Supprimer**, puis redémarrer Home Assistant.
3. Ajouter *TrueNAS SCALE (WebSocket)* comme ci-dessus.
4. Vérifier dans Paramètres → Entités (recherche `truenas_`) qu'aucune entité ne finit
   par `_2` : si c'est le cas, une ancienne entité n'a pas été supprimée ; supprimez-la
   puis renommez la nouvelle.

Différences à connaître :

- Les tailles (pools, datasets, ARC) sont en **GiB** (l'ancienne intégration affichait
  « GB » pour des valeurs en GiB) : les nombres sont identiques, mais Home Assistant peut
  signaler un changement d'unité des statistiques (Outils de développement →
  Statistiques → corriger) : choisir de mettre à jour l'unité **sans convertir**.
- Les températures de disque viennent de `disk.temperatures` (lecture SMART faite par
  TrueNAS) et non plus des graphiques de reporting.
- Une entité de disque est liée au disque (identifiant TrueNAS), pas à sa lettre `sdX`.
- Ne sont pas gérés (pour l'instant) : machines virtuelles, conteneurs, jails (CORE).
- Depuis TrueNAS 25.10, l'API ne donne plus les résultats des tests SMART : TrueNAS surveille SMART lui-même (toutes les 90 min) et lève une alerte en cas de problème, que l'intégration rattache au disque concerné.
- Option « Ignorer les fausses lectures à 84 °C » (activée par défaut) : certains SSD Samsung 980 renvoient par moments exactement 84 °C (défaut de firmware). La valeur brute reste visible dans l'attribut `Raw temperature`.
- La sauvegarde de configuration **avec secrets** contient les clés de chiffrement des pools : garde-la privée (attention aux sauvegardes Home Assistant envoyées dans le cloud).
- L'entité de mise à jour HACS de l'intégration elle-même change de nom avec le dépôt.

## Icône

L'icône et le logo (dossier `custom_components/truenas_ws/brand/`) sont une création originale du projet, sans lien avec les marques d'iXsystems. Home Assistant 2026.3 et plus récent les affiche automatiquement.

## Dépannage

Journaux détaillés :

```yaml
logger:
  logs:
    custom_components.truenas_ws: debug
```

Paramètres → Appareils et services → TrueNAS SCALE (WebSocket) → ⋮ →
**Télécharger les diagnostics** : contenu lu sur le NAS, clé, adresse, numéros de série et
adresses MAC masqués.

## Licence

MIT
