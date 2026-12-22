# Codex CLI via OMR Desktop

Codex parle à OMR Desktop en Responses ; Desktop relaie vers l'abonnement ChatGPT connecté dans **Fournisseurs** (« Codex · abonnement ChatGPT »). Codex n'a besoin d'aucune connexion ChatGPT de son côté : seule la clé locale de Desktop sert.

## Brancher

1. Dans Desktop, **État → Brancher un client API** : noter l'URL de base (`http://127.0.0.1:<port>/v1`), puis « Afficher la clé locale ». Le port et la clé changent à chaque lancement.
2. Choisir le modèle : un identifiant `direct/<connexion>/<modèle>` dont le protocole inclut Responses (`GET /v1/models` avec la clé les liste). Un modèle ajouté depuis le catalogue de la connexion Codex est déclaré Responses avec outils ; un modèle ajouté avant cette version l'était en Chat seulement (c'était le cas de `gpt-6.1-sol` sur le Mac) : cocher **Responses** et **Outils compatibles** sur sa fiche.
3. Ajouter un profil Codex, par exemple dans `~/.codex/config.toml` :

```toml
[profiles.omr]
model = "direct/<connexion>/<modèle>"
model_provider = "omr_desktop"

[model_providers.omr_desktop]
name = "OMR Desktop"
base_url = "http://127.0.0.1:<port>/v1"
wire_api = "responses"
env_key = "OMR_DESKTOP_KEY"
request_max_retries = 0
stream_max_retries = 0
supports_websockets = false
```

4. `OMR_DESKTOP_KEY=<clé> codex --profile omr`.

Chaque requête apparaît dans **Activité** avec le modèle choisi, l'état et les tokens. Un refus (route absente, option non supportée) y est expliqué ; Desktop ne bascule jamais en silence vers un autre modèle.

## Laisser OMR choisir entre l'abonnement et un modèle local

Avec `model = "omr/economy"` (ou `omr/balanced`, `omr/quality`), le décideur s1d1 classe chaque nouveau message et envoie la requête au modèle le moins cher qui atteint le niveau demandé :

1. Dans **Fournisseurs**, garder la connexion « Codex · abonnement ChatGPT » et ajouter le serveur local (Ollama, LM Studio…). Cocher **Responses** et **Outils compatibles** sur les deux modèles.
2. Qualité déclarée : `1 · simple` pour le petit modèle local, `3 · complexe` pour le modèle de l'abonnement.
3. Prix : `0` pour le local. Pour l'abonnement, saisir son prix API équivalent (par exemple 1,25 / 10 USD par million de tokens) : c'est ce prix qui renvoie un message simple vers le local après un passage par l'abonnement.
4. Dans **Décideur**, activer le décideur intégré s1d1.

Les appels d'outil restent sur le modèle qui les a lancés (sauf délégation, ci-dessous) ; OMR suit la session grâce à l'en-tête que Codex envoie déjà. Le message suivant est réévalué. Dans **Activité**, chaque reçu montre le modèle choisi, le motif et le niveau requis.

Sans modèle local, la même méthode descend dans l'abonnement : déclarer plusieurs modèles de la connexion Codex avec leur qualité, leur prix et un effort, par exemple `gpt-6-luna` (`1 · simple`, effort `low`), `gpt-6.1-terra` (`2`, `medium`), `gpt-6.1-sol` (`3 · complexe`, effort par défaut). Mesure : `docs/savings.md`.

### Voir dans Codex le modèle choisi

Le hook `integrations/codex-model-label` affiche sous la réponse le modèle et l'effort retenus par OMR, par exemple `Hook · gpt-6.1-terra · high`. Il parle au premier tour d'une session, puis seulement quand le modèle ou l'effort change.

1. Copier `omr_model_label.py` dans `~/.codex/`.
2. Copier `hooks.json` dans `~/.codex/`. S'il en existe déjà un, ajouter l'entrée `Stop` à celui-ci.
3. Relancer Codex et accepter le hook sur l'écran « Hooks need review ».

Le hook lit les reçus de Desktop sur le disque, sans réseau. Si OMR est éteint ou si le reçu manque, il n'affiche rien et Codex continue ; il attend au plus une seconde. Quand un tour utilise plusieurs modèles, il montre le dernier. Il ignore les sessions dont le modèle ne commence pas par `omr/`.

Pour un autre dossier de données (profil privé, moteur sans interface), ajouter le chemin entre guillemets à la commande : `python3 ~/.codex/omr_model_label.py "<dossier>/receipts.jsonl"`. Il garde le dernier choix affiché dans `~/.codex/omr-model-label.json`. Pour le désactiver, retirer l'entrée `Stop`. Vérifié avec Codex CLI 0.167.0 sous Linux ; Windows n'est pas pris en charge.

### Réglages Fusion

`effort_tier` vaut `null` par défaut (désactivé), ou `standard`, `high`, `max` : la table versionnée ajuste le niveau de qualité issu du score. Les reçus des décisions activées ajoutent `effort_tier`, `fusion_policy` et `fusion_rule`, sans prompt. `cascade_accept` est une note entière de 1 à 5 (3 par défaut). Ces valeurs sont des choix de l'agent : la table décrit Standard = Single + Cascade, High/Max ajoutant Critique, mais le moteur n'exécute pas encore Cascade ni Critique ; la note est réservée à une future cascade. Le plancher de conversation et le profil de routage restent applicables.

### Déléguer les tours d'outil routiniers

Désactivé par défaut et absent de l'interface : sur une tâche courte que seul Sol résout, le modèle délégué conclut trop tôt (mesure plus bas). Réglage `tool_delegation` (`null`, `2` ou `1`) du fichier de configuration (`providers.json`). Quand une session tourne sur un modèle de qualité supérieure à ce niveau (Sol, `3`), ses tours d'outil vont au modèle le moins cher qui atteint ce niveau (Terra pour `2`, Luna pour `1`), avec l'effort déclaré sur ce modèle :

- le premier tour de chaque message reste décidé comme d'habitude (Sol si le décideur l'a choisi) ;
- un tour qui suit un appel d'outil réussi part au modèle délégué, reçu `reason: tool_delegation` ;
- un tour qui suit un appel d'outil en échec (code de sortie ≠ 0 dans le `function_call_output`, `is_error` côté Anthropic) revient au modèle de la session, reçu `reason: tool_failure` ;
- la session garde son modèle : le message suivant repart de Sol, pas du modèle délégué.

Codex accepte ces bascules dans un même fil (spike du 23/11 : raisonnements chiffrés d'un autre modèle acceptés, pas de `previous_response_id`, outils intacts). Chaque reçu, et chaque génération Langfuse, porte le modèle servi et le motif. Mesure (`docs/savings.md`, « Délégation des tours d'outil ») : Sol→Terra coûte deux fois moins sur une tâche longue, au même score, mais ne résout qu'une fois sur six une tâche courte que Sol seul résout six fois sur six ; Sol→Luna ne résout rien. Sur les 8 tâches SWE-bench Verified que seul Sol résout, Sol→Terra résout 4 essais sur 16, Sol seul 16 sur 16.

Le modèle local reçoit tout l'historique de la session, y compris ce que l'abonnement a produit : prévoir un contexte d'au moins 8k tokens. Les instructions de Codex en prennent déjà environ 5k.

## Vérifié

Mac Apple Silicon, Codex CLI 0.166.0, Desktop construit depuis les sources : session de trois tours avec appels shell (lecture d'un fichier, écriture d'un fichier, rappel du contexte), cinq requêtes `completed` sur `gpt-6-luna` dans les reçus.

Routage mixte (moteur Desktop sans interface sur la VM Linux, Codex CLI 0.167.0, `omr/economy`, 18/11/2026) : une session Codex de trois messages. « Lis note.txt » → `omr-hermes-qwen3-4b` (niveau 1, deux requêtes dont l'appel d'outil) ; « Conçois une file lock-free et écris queue.hpp » → `gpt-6-luna` sur l'abonnement (niveau 3, sept requêtes avec compilation et test) ; « Combien font 2+2 ? » → retour sur `omr-hermes-qwen3-4b`. Les dix reçus sont dans Langfuse (environnement `omr-desktop`).

## Limites

- Codex signale « Model metadata … not found » : le catalogue Desktop ne suit pas le format de modèles propre à Codex. Codex utilise ses valeurs par défaut et fonctionne.
