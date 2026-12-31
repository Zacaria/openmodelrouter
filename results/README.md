# Résultats des essais OMR

Chaque essai mesuré depuis le 18/11/2026 : une ligne par essai, mêmes champs partout. Les essais ratés et les essais écartés y sont aussi, avec leur raison.

- Format et sens des champs : [`docs/results-format.md`](../docs/results-format.md)
- Analyse : [`docs/savings.md`](../docs/savings.md)
- Guide en anglais pour choisir les jeux, contrôler et proposer une mesure : [`docs/testing-a-router.md`](../docs/testing-a-router.md)
- Contrôle du format et des totaux publiés : `python3 -B tools/results.py check`

Avant de citer un chiffre, lire `limits` et `missing` dans le `campaign.json` de la campagne.

## Comparer deux bras

Sur les essais que les deux bras ont en commun (même tâche, même série) :

```sh
python3 -B tools/results.py compare terminal-bench/2026-12-21__long-fusion omr-harness sol
```

```text
Matched task/series: 20
Measure         omr-harness     sol
solved          9               14
usd             1.5101          5.2806
usd_per_solved  0.1678          0.3772
requests        510             711
seconds_median  269.5           399.0
…
```

`--json` donne la même chose pour un script, `--view first` ignore les rejeux après panne.

Toutes campagnes confondues, le coût et la réussite par modèle quand un seul modèle a fait l'essai :

```sh
python3 -B - <<'EOF'
from collections import defaultdict
from pathlib import Path
from tools import results

totals = defaultdict(lambda: [0, 0, 0.0])
for path in Path('results').glob('*/*/trials.jsonl'):
    for trial in results.counted(results.load(path.parent)[1]):
        models = {m['model'] for m in trial['models'] or [] if m['model']}
        if len(models) == 1 and trial['solved'] is not None and trial['usd'] is not None:
            row = totals[path.parts[1], models.pop()]
            row[0] += 1; row[1] += trial['solved']; row[2] += trial['usd']
for (benchmark, model), (trials, solved, usd) in sorted(totals.items()):
    print(f'{benchmark:16} {model:28} {solved:4}/{trials:<4} {usd:8.2f} $')
EOF
```

Les tâches changent d'une campagne à l'autre : ce tableau décrit les données, il ne classe pas les modèles.

## Campagnes

### Vraies demandes de développement

| Campagne                                           | Ce qui est comparé                                              | Bras            | Essais (comptés) |
| -------------------------------------------------- | --------------------------------------------------------------- | --------------- | ---------------: |
| [2026-11-18 · mac](real-requests/2026-11-18__mac/) | 11 demandes réelles sur Mac : gpt-6.1-sol seul ou l’échelle OMR | `sol`, `ladder` |          44 (44) |

### Cartes builder Hermes rejouées

| Campagne                                                              | Ce qui est comparé                                        | Bras            | Essais (comptés) |
| --------------------------------------------------------------------- | --------------------------------------------------------- | --------------- | ---------------: |
| [2026-12-21 · opus-vs-omr](hermes-cards/2026-12-21__opus-vs-omr/)     | Dix petites cartes builder : OMR ou Opus seul             | `opus`, `omr`   |          20 (20) |
| [2026-12-23 · claude-vs-omr](hermes-cards/2026-12-23__claude-vs-omr/) | Cartes builder faciles et moyennes : OMR ou Claude direct | `direct`, `omr` |          24 (20) |

### Vraies tâches passées, anonymisées

| Campagne                                                                        | Ce qui est comparé                                                  | Bras                                                                   | Essais (comptés) |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ---------------------------------------------------------------------- | ---------------: |
| [2026-12-24 · opus-sonnet-effort](model-choice/2026-12-24__opus-sonnet-effort/) | Opus ou Sonnet, et à quel niveau de réflexion, sur 20 vraies tâches | `opus-low`, `opus-medium`, `opus-high`, `sonnet-medium`, `sonnet-high` |        222 (200) |

### Discussions Hermes (agrégats seulement)

| Campagne                                                                        | Ce qui est comparé                                                 | Bras                                                                                                                 | Essais (comptés) |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | ---------------: |
| [2026-12-25 · cache-rewrites](hermes-chats/2026-12-25__cache-rewrites/)         | Pourquoi les discussions réécrivent autant leur cache              | `pause`, `compaction`, `elagage`, `changement-modele`, `premiere-requete`, `redemarrage`, `gros-ajout`, `inexplique` |         agrégats |
| [2026-12-25 · effort-per-message](hermes-chats/2026-12-25__effort-per-message/) | Choisir le niveau de réflexion à chaque message : essai hors ligne | `observe`, `trois-niveaux`, `low-seulement`                                                                          |         agrégats |

### Miroir Docker Hermes (conversations longues)

| Campagne                                                                     | Ce qui est comparé                                                                            | Bras                        | Essais (comptés) |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- | --------------------------- | ---------------: |
| [2026-12-25 · baseline](hermes-mirror/2026-12-25__baseline/)                 | 3 conversations longues synthétiques de 12 tours : bras témoin Opus seul                      | `baseline`                  |            3 (3) |
| [2026-12-25 · omr-v2](hermes-mirror/2026-12-25__omr-v2/)                     | OMR v2 natif Hermes (tampon pré-injection + délégation Haiku) sur les 3 conversations longues | `omr-v2`, `omr-v2-delegate` |            6 (6) |
| [2026-12-28 · buffer-confirm](hermes-mirror/2026-12-28__buffer-confirm/)     | Mise de côté OMR v2 0.2.1 : 3 séries, 3 conversations inventées et 1 sur un vrai dépôt        | `baseline`, `buffer-only`   |          26 (24) |
| [2026-12-31 · buffer-threshold](hermes-mirror/2026-12-31__buffer-threshold/) | Seuil de mise de côté : 2 500 ou 5 000 caractères, sur deux vrais dépôts                      | `buffer2500`, `buffer5000`  |          12 (12) |

### SWE-bench en conversation de 7 messages

| Campagne                                                                             | Ce qui est comparé                                                 | Bras                                           | Essais (comptés) |
| ------------------------------------------------------------------------------------ | ------------------------------------------------------------------ | ---------------------------------------------- | ---------------: |
| [2026-11-26 · sol-omr-terra](swebench-chat/2026-11-26__sol-omr-terra/)               | Conversation SWE-bench en 7 messages : Sol, OMR et Terra           | `sol`, `omr-harness`, `terra-harness`          |          99 (96) |
| [2026-12-20 · cascade](swebench-chat/2026-12-20__cascade/)                           | Un juge qui renvoie le correctif raté à Sol                        | `omr-cascade`                                  |          36 (32) |
| [2026-12-20 · context-trim](swebench-chat/2026-12-20__context-trim/)                 | Alléger les anciens résultats d'outils : coupe OMR ou context-mode | `omr-trim`, `omr-ctxmode`                      |          16 (16) |
| [2026-12-20 · conversation-routing](swebench-chat/2026-12-20__conversation-routing/) | Router sur la conversation, avec s1d1 ou Jev                       | `omr-conv`, `omr-jev-conv`                     |          66 (64) |
| [2026-12-20 · fusion](swebench-chat/2026-12-20__fusion/)                             | Niveaux d'effort façon Fusion : Standard, High, Max                | `fusion-standard`, `fusion-high`, `fusion-max` |         106 (96) |

### SWE-bench Verified

| Campagne                                                                                | Ce qui est comparé                                                          | Bras                            | Essais (comptés) |
| --------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- | ------------------------------- | ---------------: |
| [2026-11-23 · tiers](swebench/2026-11-23__tiers/)                                       | SWE-bench Verified par niveau de difficulté : Luna, Terra, Sol              | `luna`, `terra`, `sol`          |        486 (450) |
| [2026-11-25 · sol-terra-delegation](swebench/2026-11-25__sol-terra-delegation/)         | SWE-bench Verified : Sol délègue ses tours d’outil à Terra                  | `sol-terra`                     |          16 (16) |
| [2026-12-22 · claude-hard](swebench/2026-12-22__claude-hard/)                           | Modèles Claude sur 15 tâches SWE-bench : Haiku partout, Opus partout ou OMR | `haiku`, `opus`, `omr`          |          45 (45) |
| [2026-12-25 · claude-reader-delegation](swebench/2026-12-25__claude-reader-delegation/) | Claude Code : déléguer la lecture à un reader Haiku                         | `opus`, `sonnet`, `sonnet-solo` |          45 (45) |
| [2026-12-26 · codex-reader-delegation](swebench/2026-12-26__codex-reader-delegation/)   | Codex : Sol seul ou avec un reader Luna                                     | `sol`, `sol-luna`               |          30 (30) |

### Terminal-Bench 2.0

| Campagne                                                                    | Ce qui est comparé                                                            | Bras                                                                                                     | Essais (comptés) |
| --------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- | ---------------: |
| [2026-11-18 · sol-terra-omr](terminal-bench/2026-11-18__sol-terra-omr/)     | Terminal-Bench 2.0 : gpt-6.1-sol, gpt-6.1-terra fixe ou OMR                   | `sol`, `terra`, `omr`                                                                                    |          90 (90) |
| [2026-11-20 · omr-deciders](terminal-bench/2026-11-20__omr-deciders/)       | Terminal-Bench 2.0 : le nouvel OMR et ses décideurs face à Sol et Terra fixes | `sol`, `terra`, `omr-harness`, `omr-decider`, `omr-jev`, `omr-jev-q`, `omr-imajev`                       |        214 (210) |
| [2026-11-23 · hard-sol-terra](terminal-bench/2026-11-23__hard-sol-terra/)   | Terminal-Bench 2.0 : les tâches difficiles que seul gpt-6.1-sol résout        | `sol`, `terra`                                                                                           |        151 (120) |
| [2026-11-23 · luna-basic](terminal-bench/2026-11-23__luna-basic/)           | Terminal-Bench 2.0 : les tâches que gpt-6-luna résout seul                    | `luna`                                                                                                   |        108 (100) |
| [2026-11-23 · tool-delegation](terminal-bench/2026-11-23__tool-delegation/) | Délégation des tours d’outil : Sol vers Terra ou vers Luna                    | `sol`, `sol-terra`, `sol-luna`                                                                           |          20 (20) |
| [2026-12-21 · long-fusion](terminal-bench/2026-12-21__long-fusion/)         | Niveaux Fusion sur de longues tâches Terminal-Bench                           | `omr-harness`, `fusion-standard`, `fusion-high`, `fusion-max`, `sol`, `terra`, `omr-trim`, `omr-ctxmode` |        172 (160) |

### Tâches courtes écrites pour OMR

| Campagne                                                                   | Ce qui est comparé                                                           | Bras                         | Essais (comptés) |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ---------------------------- | ---------------: |
| [2026-11-18 · local-before-fix](short-tasks/2026-11-18__local-before-fix/) | Tâches courtes : OMR avec un modèle local, avant correction du décideur      | `default`, `routed`          |          40 (40) |
| [2026-11-18 · local-vs-luna](short-tasks/2026-11-18__local-vs-luna/)       | Tâches courtes : gpt-6-luna seul ou OMR avec un modèle local                 | `default`, `routed`, `local` |        120 (120) |
| [2026-11-18 · sol-vs-ladder](short-tasks/2026-11-18__sol-vs-ladder/)       | Tâches courtes : gpt-6.1-sol partout ou OMR sur l’échelle Luna / Terra / Sol | `default`, `ladder`          |          85 (80) |
| [2026-12-22 · claude](short-tasks/2026-12-22__claude/)                     | Modèles Claude sur 20 tâches courtes : Opus partout, OMR ou Haiku            | `opus`, `omr`, `haiku`       |        122 (120) |

### Compatibilité des agents

| Campagne                                                       | Ce qui est comparé                              | Bras                                                                                                                                                 | Essais (comptés) |
| -------------------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------: |
| [2026-11-19 · omr-modes](harbor-agents/2026-11-19__omr-modes/) | Les agents Harbor sur les modes d’OMR (fix-git) | `economy`, `balanced`, `quality`, `economy-harness`, `economy-decider`, `balanced-harness`, `balanced-decider`, `quality-harness`, `quality-decider` |          91 (30) |

### Chaîne havesome-sdd

| Campagne                                          | Ce qui est comparé                             | Bras               | Essais (comptés) |
| ------------------------------------------------- | ---------------------------------------------- | ------------------ | ---------------: |
| [2026-12-22 · toy](havesome-sdd/2026-12-22__toy/) | Essai de la chaîne havesome-sdd sur le cas toy | `haiku`, `economy` |            3 (3) |
