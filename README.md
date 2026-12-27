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

46 virtuels : lumières (salle à manger, toilettes, canapé, jardin, éclairages
salon/salle de jeu, prise terrasse, salle de bain enfants état seulement),
TV/consoles (Elisa, Xiaomi cuisine/salon, projecteurs, TV étage état seulement
jamais coupée, TV chambre parentale, Salon TV, Xbox salon/jeu),
**MS Chaudiere** + consigne 21, robots Roberta/Luna/couloir, sonnette et caméra
devant en ligne, enceinte salle de bain en ligne, **seuils thermomètres**
Alexetseb/couloir (sup19/20/21/22) et Viktor (sup17/18/19/20/21),
**MS Prise Viktor état seulement**, alarme/enfants/maison/mode nuit/sonnette/IA.
MS Cuisine sans miroir (nom réel ambigu). Aucune enceinte/caméra chambre Viktor,
aucune enceinte salle de bain enfant, aucun WC, aucune annonce.

## 1. Héberger le endpoint HTTPS

Google exige une URL HTTPS publique. Déployer ce dossier (Dockerfile fourni) sur
Render gratuit : `render.yaml` utilise le plan `free`, sans disque persistant. L'état est écrit dans `/tmp/data.json` et peut disparaître lors d'un redéploiement, redémarrage ou réveil du service ; il faudra alors relier le compte Google Home. Pour un usage durable, utiliser un volume persistant et pointer `MAISONSCOPE_DATA_FILE` dessus.
Variables d'environnement (voir `.env.example`, valeurs inventées localement, jamais commitées) :

- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` : inventés, recopiés dans la console Google.
- `MAISONSCOPE_LINK_PASSWORD` : mot de passe demandé à la liaison du compte.
- `MAISONSCOPE_API_TOKEN` : jeton PC ↔ cloud.
- `GOOGLE_SERVICE_ACCOUNT_JSON` : clé service account (étape 3), requise pour Report State.

Vérifier : `https://<domaine>/health` → `ok:true`, 46 appareils.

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
   Les 46 `MS …` apparaissent : les mettre dans une pièce **MaisonScope**.

## 3. Report State (MaisonScope → Google)

Sans lui, Google ne voit les changements MaisonScope qu'au prochain QUERY : les routines
miroir MS→réel ne partiraient pas toutes seules. Donc requis en pratique :

1. Google Cloud Console, même projet : activer **HomeGraph API**.
2. IAM → Service account → créer une clé JSON.
3. Mettre son contenu dans `GOOGLE_SERVICE_ACCOUNT_JSON` de l'hébergeur (jamais dans le chat/fichier partagé).
4. Redéployer, vérifier `/health` → `reportStateConfigured:true`, puis relier/resynchroniser
   l'intégration dans Google Home pour que `willReportState` passe à vrai.

## 4. Routines miroir

Coller les 4 scripts dans l'éditeur de script Google Home, un par un,
Valider (avertissements jaunes OnOff normaux), Enregistrer, Activer :
`routines-miroir-google.yaml` (21, lumières + chaudière + prise Viktor état),
`routines-miroir-tv.yaml` (18), `routines-miroir-robots-sonnette.yaml` (12,
robots en marche + en ligne), `routines-miroir-temperatures.yaml` (28, seuils
thermomètres + consigne chaudière). Total 79 routines d’apprentissage
**réel → MS seulement**. Aucune routine MS → réel, aucune annonce, aucune
décision pendant 1 mois (jusqu’au 26/01/2027 12:36). Si Google refuse un
appareil dans un script, les autres scripts restent valables : isoler la
routine fautive, ne pas renommer les appareils de la maison.

## 5. Agent PC

Sur le PC, variables `MAISONSCOPE_CLOUD_URL=https://<domaine>` et `MAISONSCOPE_API_TOKEN`
(même jeton, PC uniquement), puis :

```
python agent_pc.py etat
python agent_pc.py poll
```

`poll` écrit `etat-cloud-google.json` pour l'IA habitudes / Centre. Aucun port entrant,
aucun PowerShell visible : lancer caché sous le superviseur comme les autres modules.

## Test de bout en bout à faire après liaison

1. Allumer toilettes en réel → `MS Toilettes` suit → `agent_pc.py etat` le montre source `google`.
2. Chauffage actif/inactif → `MS Chaudiere` suit ; température franchissant
   20 °C → `MS Temp Alexetseb sup20` suit ; prise Viktor → `MS Prise Viktor`
   suit en état seulement, sans jamais commander chaudière ni prise.
3. Vérifier journal PC : transitions seulement, `commandesEnvoyees: 0`.

## Limites honnêtes

- Pas encore déployé ni lié : il faut un hébergement HTTPS + le projet console Google du propriétaire.
- Latence routines Google en secondes, pas pour l'alarme 1 s (chemin local caméras inchangé).
- Cuisine réelle ambiguë : `MS Cuisine` sans miroir, lumière cuisine pilotée en local MaisonScope.
- Chaudière : état `activeThermostatMode` seulement pendant l’apprentissage, aucune consigne envoyée.
- Thermomètres : Google routines ne transfèrent pas un nombre, donc seuils
  OnOff par degré (bande de température pour l'IA, pas la valeur exacte).
- Sonnette EP3x : DoorbellPress/PersonDetection incompatibles chez Google pour
  `Porte d'entrée` ; seul l'état en ligne est miroitée, pas l'appui sonnette.
- État cloud = interrupteurs virtuels seulement, aucune donnée caméra/enfant.
- Render gratuit sans disque : `/tmp/data.json` est éphémère ; sa perte impose de relier le compte.

## Tests locaux

`python3 -m unittest discover -s tests -v` — OAuth code/token/refresh, SYNC 46 appareils,
EXECUTE, API MaisonScope, changement d'état. Prouvé le 27/12/2026.
