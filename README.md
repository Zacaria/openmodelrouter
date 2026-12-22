# Open Model Router

Un point d'entrée local `open-model-router` pour choisir une route de modèle, conserver ce choix pendant une conversation et mesurer ce qui a réellement été exécuté.

**État : prototype utilisable.** OMR Desktop 0.3.5 est disponible sur la [landing](https://open-model-router.vercel.app/) pour macOS Apple Silicon (signé et notarisé), Windows et Linux. Ce qui marche et ce qui reste à faire : [docs/STATE.md](docs/STATE.md). Ce dépôt est le dépôt de travail du projet ; son origine est décrite dans [PUBLIC-HISTORY.md](PUBLIC-HISTORY.md).

## Lancer la passerelle

Python 3.11+ suffit pour une route fixe ; aucune bibliothèque tierce n'est nécessaire. Le backend doit déjà fonctionner et accepter le protocole choisi. Le routeur ne transfère pas automatiquement un abonnement d'un client à un autre.

1. Préparer votre backend et sa limite de contexte. L'essai Hermes a nécessité 8192 tokens : un backend limité à 4096 refusait sa requête avec outils. Ne réduisez pas les permissions ou outils pour masquer ce problème.
   Pour un Ollama déjà installé et une machine disposant de mémoire suffisante : `ollama pull qwen3:4b-instruct-2507-q4_K_M`, puis `ollama create omr-hermes-qwen3-4b:ctx8192 -f examples/Modelfile`. Cette opération télécharge les poids publics ; elle n'est pas requise si le backend existant convient.
2. Copier `examples/local.json` vers un fichier local et renseigner l'URL, le modèle réellement disponible et le chemin des reçus. L'exemple vise un alias Ollama explicite du modèle Qwen, sans authentification relayée.
3. Démarrer : `python3 omr.py serve --config /chemin/local.json --port 8765`.
4. Dans le client, choisir le modèle virtuel `open-model-router` et l'endpoint loopback. Pour conserver une route entre tours, transmettre le même UUID dans `X-OMR-Session` ; un nouveau UUID représente une nouvelle conversation. Sans cet identifiant, la requête est stateless.

Les points d'entrée sont `/v1/chat/completions`, `/v1/responses` et `/v1/messages`. Le backend doit implémenter lui-même le protocole demandé : aucune traduction ni fausse identité de modèle. Les appels et résultats d'outils sont transmis au client ; le routeur ne les exécute pas à sa place.

## Décider et observer

- `fixed` conserve la route de référence configurée.
- `s1d1` charge des poids vérifiés contre une révision et des empreintes fixes. Installation : `INSTALL-S1D1.md`. Le seuil et les deux routes sont une politique explicite, pas un réglage calibré par l'auteur du classifieur.
- `command` appelle une commande locale de confiance avec le seul premier prompt utilisateur. L'envoi de prompts publics doit être explicitement autorisé ; une commande n'est pas une sandbox. L'intégration Jev utilise la gestion native du secret ou une variable d'environnement, jamais une clé versionnée.

La route est figée pour la durée de vie de la session dans le serveur. Aucun fallback silencieux, aucun retry automatique. Le redémarrage du serveur perd cette affinité en mémoire ; il faut considérer cette limite avant une reprise de conversation. Les sessions sont bornées ; la saturation est un refus explicite.

Les reçus JSONL ne contiennent pas de messages : route, modèle demandé et observé reconnu, effort transmis ou acquitté, catégories de tokens disponibles, décision, durée, erreur et annulation. Un champ absent reste inconnu. Accepter un paramètre d'effort n'établit pas qu'un fournisseur en applique tous les niveaux. Détails et limites : `GATEWAY-SPEC.md`.

## Mesurer le coût en dollars

La mesure retenue est le coût réel en $, pas les tokens bruts : un token n'a pas le même prix d'un modèle à l'autre. `omr_langfuse.py` exporte les reçus JSONL vers votre Langfuse (modèle, tokens par catégorie dont cache, route, décision, durée ; ni prompt ni réponse) et Langfuse calcule le coût depuis le modèle et les tokens. `python3 omr_langfuse.py report` affiche, par période, le coût réel et l'estimation « mêmes tokens au prix du modèle par défaut », qui reste une estimation distincte de ce qui a été exécuté. Procédure, limites et vérifications : `LANGFUSE.md`.

## Mesures

`docs/savings.md` rassemble les mesures de coût et de réussite : Terminal-Bench 2.0, SWE-bench Verified et vraies demandes Codex, avec leurs limites. En résumé : OMR coûte nettement moins cher que le plus gros modèle partout, sans dépasser un bon modèle intermédiaire fixe sur Terminal-Bench. Les scripts et résultats par tâche sont dans `tools/savings/`.

## Utiliser avec un agent

- Codex CLI : `docs/codex-desktop.md`.
- Hermes : `USE-WITH-HERMES.md`, ou `integrations/hermes-omr-decide/` pour demander seulement la décision (`POST /v1/decide`) sans faire passer les requêtes par OMR.
- Claude Code : `docs/claude-code.md`. OpenCode, Goose : `docs/harbor.md` montre chaque agent sur les trois modes.

## Vérifier hors ligne

Dans un environnement Python 3.13 isolé, préparer les dépendances de test avec `python3 -m pip install --require-hashes --only-binary=:all: -r desktop/sidecar-requirements.txt`. Les tests de distribution utilisent PyInstaller et packaging ; cela n'ajoute pas de dépendance à la passerelle à route fixe.

`python3 -B -m unittest discover -v` exécute ensuite les tests racine, dont les transports TCP synthétiques, les bornes, l'annulation et les régressions de revue. `python3 -B tests/test_landing.py` vérifie les liens et la structure de la landing. Ces contrôles ne remplacent pas les parcours réels des clients.

La passerelle écoute uniquement sur loopback. Ne l'exposez pas comme service public. Les identifiants sont supprimés des requêtes amont par défaut ; leur relais exige une route explicitement autorisée et TLS, hors loopback de test.
