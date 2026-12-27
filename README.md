# MaisonScope Cloud-to-cloud Google — sans hub

Prototype déployable : intégration Google virtuelle `MS …`, routines miroir réel↔virtuel,
OAuth authorization-code + refresh, fulfillment SYNC/QUERY/EXECUTE/DISCONNECT,
Report State HomeGraph, agent PC sans port entrant. Aucun QR Smart Life, aucun hub Matter.

## Principe

```
Réel ON/OFF --routine Google--> MS virtuel --EXECUTE--> cloud MaisonScope
cloud --/api/etat (poll PC)--> MaisonScope/IA lit l'état réel
MaisonScope/IA --POST /api/etat--> cloud --Report State--> MS virtuel
MS virtuel ON/OFF --routine Google--> réel ON/OFF
Anti-boucle : état idempotent, source google/maisonscope + version journalisées.
```

14 virtuels : MS Cuisine (sans miroir, nom réel ambigu), salle à manger, toilettes,
canapé, jardin, Elisa tv, Xbox salon/jeu, alarme armée, enfants présents,
maison occupée, mode nuit, sonnette, IA apprentissage.
Aucun Viktor, salle de bain enfant, WC. TV étage jamais coupée.

## 1. Héberger le endpoint HTTPS

Google exige une URL HTTPS publique. Déployer ce dossier (Dockerfile fourni) sur
Render gratuit : `render.yaml` utilise le plan `free`, sans disque persistant. L'état est écrit dans `/tmp/data.json` et peut disparaître lors d'un redéploiement, redémarrage ou réveil du service ; il faudra alors relier le compte Google Home. Pour un usage durable, utiliser un volume persistant et pointer `MAISONSCOPE_DATA_FILE` dessus.
Variables d'environnement (voir `.env.example`, valeurs inventées localement, jamais commitées) :

- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` : inventés, recopiés dans la console Google.
- `MAISONSCOPE_LINK_PASSWORD` : mot de passe demandé à la liaison du compte.
- `MAISONSCOPE_API_TOKEN` : jeton PC ↔ cloud.
- `GOOGLE_SERVICE_ACCOUNT_JSON` : clé service account (étape 3), requise pour Report State.

Vérifier : `https://<domaine>/health` → `ok:true`, 14 appareils.

## 2. Projet Google Home Developer Console

console.home.google.com, même compte Google que la maison :

1. Créer un projet, ajouter une intégration **Cloud-to-cloud**.
2. Cloud fulfillment URL : `https://<domaine>/fulfillment`
3. Account linking : OAuth, Authorization code.
   - Client ID / secret : les mêmes que les variables d'environnement.
   - Authorization URL : `https://<domaine>/oauth/authorize`
   - Token URL : `https://<domaine>/oauth/token`
4. Nom d'affichage : `MaisonScope`. Laisser en mode **Test** (usage maison, pas de certification).
5. Google Home app → + → Fonctionne avec Google → `[test] MaisonScope` → mot de passe de liaison.
   Les 14 `MS …` apparaissent : les mettre dans une pièce **MaisonScope**.

## 3. Report State (MaisonScope → Google)

Sans lui, Google ne voit les changements MaisonScope qu'au prochain QUERY : les routines
miroir MS→réel ne partiraient pas toutes seules. Donc requis en pratique :

1. Google Cloud Console, même projet : activer **HomeGraph API**.
2. IAM → Service account → créer une clé JSON.
3. Mettre son contenu dans `GOOGLE_SERVICE_ACCOUNT_JSON` de l'hébergeur (jamais dans le chat/fichier partagé).
4. Redéployer, vérifier `/health` → `reportStateConfigured:true`, puis relier/resynchroniser
   l'intégration dans Google Home pour que `willReportState` passe à vrai.

## 4. Routines miroir

Coller `routines-miroir-google.yaml` dans l'éditeur de script Google Home,
Valider (avertissements jaunes OnOff normaux), Enregistrer, Activer.
28 miroirs réel↔MS + alarme armée → lumières coupées + mode nuit → coupures (pas TV étage).

## 5. Agent PC

Sur le PC, variables `MAISONSCOPE_CLOUD_URL=https://<domaine>` et `MAISONSCOPE_API_TOKEN`
(même jeton, PC uniquement), puis :

```
python agent_pc.py etat
python agent_pc.py set ms-toilettes off
python agent_pc.py poll 5
```

`poll` écrit `etat-cloud-google.json` pour l'IA habitudes / Centre. Aucun port entrant,
aucun PowerShell visible : lancer caché sous le superviseur comme les autres modules.

## Test de bout en bout à faire après liaison

1. Allumer toilettes en réel → `MS Toilettes` suit → `agent_pc.py etat` le montre source `google`.
2. `agent_pc.py set ms-toilettes off` → Report State → routine → toilettes s'éteint.
3. Poser `ms-alarme-armee on` → lumières salle à manger/toilettes/canape/jardin coupées par Google.

## Limites honnêtes

- Pas encore déployé ni lié : il faut un hébergement HTTPS + le projet console Google du propriétaire.
- Latence routines Google en secondes, pas pour l'alarme 1 s (chemin local caméras inchangé).
- Cuisine réelle ambiguë : `MS Cuisine` sans miroir, lumière cuisine pilotée en local MaisonScope.
- Thermostat/thermomètres/sonnette EP3x : pas de miroir OnOff (sonnette incompatible DoorbellPress chez Google).
- État cloud = interrupteurs virtuels seulement, aucune donnée caméra/enfant.
- Render gratuit sans disque : `/tmp/data.json` est éphémère ; sa perte impose de relier le compte.

## Tests locaux

`python3 -m unittest discover -s tests -v` — OAuth code/token/refresh, SYNC 14 appareils,
EXECUTE, API MaisonScope, changement d'état. Prouvé le 27/12/2026.
