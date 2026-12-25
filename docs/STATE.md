# OMR — état au 22/12/2026

## 1. Objectif
Un point d'entrée local qui choisit, pour chaque requête, le bon modèle parmi ceux de l'utilisateur (abonnements, API, modèles locaux) et montre ce qui a été exécuté et ce que ça a coûté en $. Livré en application Desktop (Mac, Windows, Linux) avec la passerelle `omr.py` embarquée.

## 2. Ce qui marche aujourd'hui
- **Passerelle** (`python3 omr.py serve`, loopback, `/v1/chat/completions`, `/v1/responses`, `/v1/messages`) : protocole et limites dans `GATEWAY-SPEC.md`. Les en-têtes des réponses réussies montrent le modèle sélectionné et l'effort transmis ; le reçu distingue le modèle observé. Une requête n'est coupée que si l'amont ne renvoie rien pendant 300 s (`timeout_seconds`) ; le reçu porte alors `upstream_timeout`.
- **Décision seule** (`POST /v1/decide`, routes sans `url`) : le client demande quel modèle utiliser, puis appelle le fournisseur lui-même. Le plugin Hermes `integrations/hermes-omr-decide` s'en sert pour choisir le modèle Claude et l'effort une fois par tour ; si OMR ne répond pas, le tour garde le modèle de la session et le log le dit. Quand le plugin Routage a écrit sa grille (`~/.hermes/routing-grid.json`), les chats suivent ses modèles : OMR ne choisit que le niveau, et un niveau peut passer par un autre fournisseur, avec réponse affichée d'un bloc et Claude en relais.
- **Desktop 0.3.6 (Mac, Windows, Linux)** sur https://open-model-router.vercel.app/ : trois modes `omr/economy|balanced|quality`, connexions abonnement, API et modèles locaux, reçus et coûts dans l'Inspecteur. Mac Apple Silicon signé Developer ID et notarisé ; Linux `.deb`/AppImage et Windows `.exe` non signés. Pas de paquet Mac Intel.
- **Niveau de réflexion réglable** : `harness` transmet l'effort de l'agent ; `decider` laisse s1d1 choisir par requête selon son score (`desktop_managed.EFFORT_TIERS`). Les reçus indiquent la source et le score.
- **Routage mixte abonnement + local** : avec `omr/economy`, le décideur s1d1 envoie les messages simples au modèle local et les difficiles à l'abonnement, dans la même session Codex ; les appels d'outil restent sur leur modèle (`docs/codex-desktop.md`).
- **Agents vérifiés** : Codex, Claude Code, Hermes, OpenCode et Goose passent les trois modes dans Harbor (`docs/harbor.md`). Aider ne résout pas la tâche d'essai ; gemini-cli n'est pas supporté (API Google seulement).
- **Hermes** : les trois modes dans son sélecteur de modèles, vérifiables avec `python3 -B tools/hermes_omr.py check` (`USE-WITH-HERMES.md`).
- **Prototype OMR v2 pour Hermes** (`omr_v2/` + plugin natif `integrations/hermes-omr-v2/`, `docs/omr-v2-hermes.md`) : tampon pré-injection SQLite FTS5 (`transform_tool_result` + outil `omr_buffer_query`) et `DelegationProvider` natif (`delegation.backend: omr_v2`) sans casser le cache du modèle frontier.
- **Miroir Docker Hermes** (`bench/hermes-mirror/`, `results/hermes-mirror/`) : sur 3 conversations longues de 12 tours (`colis`, Opus 5.6 effort `medium`), `baseline` réussit 3/3 (36/36 tours) pour 2,3525 $ (pic 93 358 tokens) ; OMR v2 garde 3/3 pour 1,1328 $ (-51,8 %, pic 30 011 tokens) en mode `balanced` et 1,0682 $ (-54,6 %, pic 31 167 tokens, 7 requêtes Haiku) en mode `proactive` (`docs/omr-v2-hermes.md`).
- **Page OMR dans Hermes** : le plugin `integrations/hermes-omr-decide` ajoute une page au dashboard et à l'app Desktop (demandes, coût face à Opus, latence, erreurs, décisions) et règle les modèles, les efforts et les seuils, avec annulation. Sources et API : `integrations/hermes-omr-decide/PANEL.md`.
- **Site** : la section benchmarks de https://open-model-router.vercel.app/ montre Terminal-Bench (GPT), puis les mesures Claude du 22/12 (SWE-bench) et du 23/12 (Claude direct contre OMR).
- **Coût en $** : `omr_langfuse.py` exporte les reçus vers Langfuse et compare au prix d'un modèle de référence (`LANGFUSE.md`).
- **Cache Codex via le moteur** : la session du client est relayée jusqu'au backend Codex ; médiane 97 % du contexte relu en cache par tour, comme en direct (`docs/native-codex-responses.md`). Le pont pi-ai ne transmet pas l'en-tête `version` Codex figé du SDK ; cela ne vérifie ni l'accès du compte ni la disponibilité d'un modèle.

## 3. Ce que disent les mesures (`docs/savings.md`)
- Tous les essais sont dans `results/`, une ligne par essai (`results/README.md`, format dans `docs/results-format.md`). La CI valide le format et recalcule les totaux publiés.
- 11 vraies demandes de développement, 2 séries : `gpt-6.1-sol` seul 2,57 $ par série, OMR 0,54 $, même qualité mesurée.
- Conversations de 7 messages sur SWE-bench (16 tâches × 2) : Sol partout 31/32 pour 8,78 $, OMR 27/32 pour 1,79 $, Terra partout 26/32 pour 2,90 $.
- Modèles Claude (20 tâches courtes × 2, Claude Code) : Opus partout 2,42 $ par série, OMR 1,19 $, tout résolu. OMR a toujours pris Sonnet ; Haiku partout résout aussi tout, pour 0,08 $.
- Modèles Claude sur 15 tâches SWE-bench, faciles et difficiles (1 série) : Haiku partout 10/15 pour 0,13 $, OMR 14/15 pour 1,89 $, Opus partout 14/15 pour 3,70 $. OMR a encore toujours pris Sonnet ; Haiku puis Opus en cas d'échec ferait 15/15 pour 1,50 $ (calculé, pas lancé).
- Terminal-Bench 2.0 (30 tâches) : OMR ne fait pas mieux que Terra fixe.
- Longues tâches Terminal-Bench (10 × 2) : défaut 9/20 pour 1,51 $, Fusion Standard 6/20 pour 1,75 $, High 15/20 pour 5,67 $ (1 essai Single, 2 Cascade, 17 Critique), Max 16/20 pour 10,45 $, Sol seul 14/20 pour 5,28 $, Terra seul 8/20 pour 1,37 $. Pour ce type de tâche, choisir Sol directement.
- Niveau de réflexion choisi à chaque message dans les discussions (`docs/effort-par-message.md`) : ne pas activer. La réflexion pèse 2,3 % du coût et changer de niveau fait réécrire l'historique en cache.
- Mesurés puis laissés désactivés, parce qu'aucun ne bat le défaut : délégation des tours d'outil (`tool_delegation`), routage sur la conversation (`conversation_messages`), niveaux Fusion (`effort_tier`), coupe des anciens résultats d'outils (`OMR_TRIM_TOOL_OUTPUTS`), cascade avec juge (banc seulement).

## 4. Reste à faire
1. Tester la clé API Anthropic comme fournisseur dans Desktop. Aujourd'hui, les modèles Claude ne répondent que par la passerelle (`docs/claude-code.md`).
2. Rejouer le routage mixte abonnement + local dans l'app Mac (vérifié sur Linux).
3. Rendre OMR meilleur qu'un modèle intermédiaire fixe sur les tâches difficiles.
4. Avec Claude Code, noter la demande sans les `<system-reminder>` que le client ajoute au premier message : ils poussent les tâches faciles de Haiku vers Sonnet.
5. Mesurer les cas havesome-sdd avec Claude en éco, équilibré et qualité : protocole dans `docs/savings.md`, lanceur `tools/savings/sdd_bench.py`.

## 5. Règles gardées
Boucle locale uniquement, aucun prompt ni identifiant dans les reçus, identifiants non relayés par défaut, refus explicite plutôt que bascule silencieuse.
