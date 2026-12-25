# Miroir Docker d'Hermes et banc de conversations longues

Environnement isolé pour mesurer Hermes (puis OMR v2) sur des conversations longues multi-tâches, sans modifier le `~/.hermes` hôte et sans embarquer aucun identifiant ni aucune configuration personnelle dans l'image Docker.

## Ce que contient ce dossier

- `Dockerfile` : image officielle `nousresearch/hermes-agent:v1.0.8` (épinglée par digest) + Claude Code CLI et le plugin `claude-subscription-directsdk-experimental`. Aucun secret ni configuration copiés au build.
- `home/` : configuration minimale d'Hermes (`claude-opus-5-6[1m]`, effort `medium`, compression active à 200 000 tokens, `background_review` coupé pour la reproductibilité) et plugin `bench-usage` qui enregistre uniquement les métriques d'usage par appel modèle (jamais les textes).
- `repo/` : petit dépôt Python 100 % bibliothèque standard (`colis`) contenant trois modules métier (`pricing.py`, `routing.py`, `ledger.py`), des règles (`docs/RULES.md`), des tests de base verts et un générateur de traces verbeuses (`colis.diagnostics`, ≥ 20 Ko par sortie).
- `conversations.json` et `checks.py` : 3 scénarios synthétiques de 12 tours chacun (`tarifs`, `routage`, `journal`) mêlant questions simples (`simple`), exploration (`explore`), sorties verbeuses (`verbose`), correctif vérifié par tests cachés (`fix`) et rappel en fin de session.
- `drive.py` et `bench.py` : pilote dans le conteneur (montage `/bench` en lecture seule, exécution sous l'UID non-root de l'hôte, `HERMES_HOME=/tmp/hermes`, jeton passé uniquement par `stdin` puis masqué dans les logs bruts) et lanceur/rapporteur/éditeur `results/` côté hôte.

## Reproduire le banc

1. Construire l'image :

```sh
python3 -B bench/hermes-mirror/bench.py build
```

2. Lancer le bras témoin (modèle frontier seul, sans OMR). Le lanceur lit `CLAUDE_CODE_OAUTH_TOKEN` dans l'environnement ou, par défaut, `~/.claude/.credentials.json` (`claudeAiOauth.accessToken`) au démarrage du conteneur sans rien écrire sur l'hôte :

```sh
python3 -B bench/hermes-mirror/bench.py run /tmp/omr-hermes-mirror --arm baseline
```

Pour tester une variante (par exemple un plugin ou une configuration OMR v2), passer `--overlay CHEMIN_VERS_OVERLAY --arm NOM_BRAS` : le dossier est monté en lecture seule sur `/overlay` et fusionné dans le `HERMES_HOME` jetable du conteneur.

3. Afficher les métriques par conversation et par tour :

```sh
python3 -B bench/hermes-mirror/bench.py report /tmp/omr-hermes-mirror --arm baseline
```

4. Publier les essais dans `results/` puis contrôler le format :

```sh
python3 -B bench/hermes-mirror/bench.py publish /tmp/omr-hermes-mirror results/hermes-mirror/2026-12-25__baseline --arm baseline --effort medium
python3 -B tools/results.py check
```

## Mesure témoin (2026-12-25)

Bras `baseline` : `claude-opus-5-6` (`medium`), sans OMR, 1 série sur les 3 conversations de 12 tours (`results/hermes-mirror/2026-12-25__baseline/`).

| Conversation | Tours réussis | Requêtes | Outils | Entrée hors cache | Cache lu | Cache écrit | Pic contexte | Durée | Coût API estimé |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `tarifs` | 12/12 | 19 | 14 | 412 | 886 619 | 60 901 | 73 138 | 186,6 s | 0,7791 $ |
| `routage` | 12/12 | 20 | 15 | 414 | 1 167 133 | 80 881 | 93 358 | 179,0 s | 0,9790 $ |
| `journal` | 12/12 | 18 | 12 | 410 | 739 357 | 43 537 | 56 327 | 176,8 s | 0,5944 $ |
| **Total (baseline)** | **3/3 (36/36)** | **57** | **41** | **1 236** | **2 793 109** | **185 319** | **93 358** | **542,4 s** | **2,3525 $** |

Le coût provient majoritairement de l'injection brute des sorties verbeuses (20 à 35 Ko) dans le contexte principal : chaque tour verbeux écrit 15 000 à 31 000 tokens en cache 1 h (8 $/M) puis fait relire ce contexte gonflé à tous les tours suivants.
