# Combien le routage économise — mesures du 18/11 au 25/12/2026

Tous les essais, un par ligne et au même format : [`results/`](../results/README.md). Un contrôle recalcule les totaux de cette page et liste les écarts : `python3 -B tools/results.py check`.

## Claude Code : déléguer la lecture à Haiku (25/12)

**Sur ces 15 tâches, Sonnet avec Haiku résout les mêmes 14 tâches que Sonnet seul, pour 2,1021 $ contre 2,0965 $. Opus avec Haiku résout les 15 pour 4,8851 $.** La délégation n'apporte donc ni réussite ni économie face à Sonnet seul dans cette série. Ces trois bras utilisent Claude Code directement, **sans passerelle OMR**.

| Bras | Résolues | Coût total estimé | Coût par modèle | Délégations reader | Requêtes enfant Haiku | Durée médiane | Durée moyenne |
|---|---|---|---|---|---|---|---|
| Opus 5.6 → Haiku 5.5 | 15/15 | 4,885085105 $ | Opus 4,7860228 $ ; Haiku 0,099062305 $ | 30 | 138 | 146,2 s | 351,2 s |
| Sonnet 5.6 → Haiku 5.5 | 14/15 | 2,10211763 $ | Sonnet 1,9926392 $ ; Haiku 0,10947843 $ | 30 | 160 | 163,1 s | 170,5 s |
| Sonnet 5.6 seul | 14/15 | 2,096481 $ | Sonnet 2,096481 $ | 0 | 0 | 55,0 s | 145,5 s |

Chaque bras a fait un essai sur chacune des 15 mêmes tâches SWE-bench Verified ; aucune cellule incomplète exclue. Les deux bras Sonnet échouent sur `django__django-12325`, qu'Opus résout. Sonnet avec Haiku coûte 0,00563663 $ de plus que Sonnet seul. La mesure OMR du 22/12 sur les mêmes tâches avait aussi résolu 14/15 pour 1,8851 $ (environ 1,89 $), mais c'est une série antérieure distincte, pas un bras apparié de ce banc : elle ne démontre pas un effet de la délégation.

**Méthode et limites.** L'agent principal travaille en effort `medium` ; dans les bras avec délégation, il demande au reader Haiku d'enquêter et de vérifier, puis doit modifier lui-même les sources. Les 30 délégations observées dans chacun de ces bras sont des readers ; aucune utilisation d'outil hors Read, Glob, Grep et Bash n'a été observée chez eux. Cela ne prouve pas qu'ils sont restés en lecture seule : les écritures de sources par Bash et les effets de bord des tests ne sont pas attribuables avec cette télémétrie. Deux pilotes initiaux sur `pytest-dev__pytest-10081` imposaient des consignes Bash plus strictes ; **correction du 25/12 : le tableau ci-dessus les compte quand même**, un dans chaque bras avec délégation. Sans eux, sur les 14 tâches communes, Sonnet avec Haiku résout 13 tâches comme Sonnet seul, pour 2,0162 $ contre 2,0229 $, et Opus avec Haiku en résout 14 pour 4,7232 $ : la conclusion ne change pas. Les données les gardent comme essais exclus. Les coûts sont estimés aux prix API par modèle et type de cache, pas une facture : les essais utilisent un abonnement Claude. Les durées sont celles des agents, hors vérification finale, et indicatives. Une seule série, sur un échantillon de tâches Python sélectionnées comme décrit plus bas ; les résultats peuvent changer au prochain essai.

Le correctif est jugé par les tests SWE-bench dans un conteneur neuf. Résultats agrégés et détail numérique par tâche : [`results/swebench/2026-12-25__claude-reader-delegation`](../results/swebench/2026-12-25__claude-reader-delegation/). Rapport : `python3 -B tools/savings/claude_delegation.py report DOSSIER_PRIVE SORTIE.json` ; les flux et correctifs bruts restent privés.

## Cartes builder Hermes faciles et moyennes : OMR ou Claude direct (23/12)

**Sur 10 cartes réelles rejouées, Claude direct en réussit 10 et OMR 9. OMR coûte 65 % de moins au prix de l'API et n'utilise pas de quota Claude.** Un seul essai par carte et par bras : une carte d'écart ne départage pas les deux routes.

| Bras | Réussies du premier coup | **Réussies** | Reprises | Durée totale | Durée médiane | Coût Claude | Coût GPT | Coût total |
|---|---|---|---|---|---|---|---|---|
| Claude direct (Haiku ou Sonnet, code délégué à Terra) | 9 | **10** | 1 | 73,5 min | 4,9 min | 4,37 $ | 0,66 $ | 5,03 $ |
| `omr/economy` (même profil, même délégation) | 8 | **9** | 2 | 60,0 min | 4,0 min | 0 $ | 1,74 $ | 1,74 $ |

| Niveau | Claude direct | OMR |
|---|---|---|
| Faciles, classées Haiku (3) | 3 réussies, 1,37 $ | 2 réussies, 0,76 $ |
| Moyennes, classées Sonnet (7) | 7 réussies, 3,65 $ | 7 réussies, 0,98 $ |

- **OMR n'a rien départagé.** Il a pris `gpt-6.1-terra` en effort `high` pour chaque demande de chaque carte. Ce bras mesure donc « Terra partout », pas l'intérêt d'un choix par demande.
- **La carte ratée par OMR** (`controls`) change le sens d'un champ déjà testé. L'agent a adapté le test existant sans le dire, et n'a pas corrigé après relecture. L'effet pour un utilisateur serait faible.
- **Quota** : la semaine Claude est passée de 8 à 9,4 % pendant le banc, tous usages du compte confondus. Le bras direct pèse donc au plus 1,4 point. Le quota Codex de la semaine était déjà à 100 % : le bras OMR a tourné sur des crédits.

### Méthode

- Cartes terminées, réécrites avec les noms et formats que les tests vérifient. L'agent part du commit précédent, dans un bac à sable sans les autres dépôts, les tableaux ni les accès de déploiement. Il ne voit pas les tests du vrai correctif.
- Une carte est réussie si tous ces tests passent et si aucun ancien test ne casse. Un échec donne droit à une reprise, avec les tests ratés en commentaire.
- Les deux bras d'une carte tournent en même temps, sauf `draft`, dont les tests occupent un port fixe : ses deux bras passent l'un après l'autre.
- Coût : estimation de Hermes pour Claude, prix publics avec cache pour GPT.

### Limites et corrections

- 10 cartes, un seul essai, cartes de 1 à 20 minutes. Les cartes longues ne sont pas mesurées.
- `prreview` est retirée après coup : la carte réécrite contredisait un test caché. Les deux bras avaient raté ce seul test.
- `capacity`, bras OMR, est comptée réussie après relecture : le test caché simulait une valeur à un endroit que le code d'OMR ne lisait pas. Avec la valeur simulée aux deux endroits, 105 tests sur 105 passent. Sans cette correction, OMR est à 8 sur 10.
- Un premier essai de `draft` est écarté et rejoué : les deux bras se disputaient le même port. Une douzième carte a été retirée avant tout essai, car son test de référence échouait.

Lanceur : `tools/savings/hermes_cards.py`. Résultats agrégés : [`results/hermes-cards/2026-12-23__claude-vs-omr`](../results/hermes-cards/2026-12-23__claude-vs-omr/).

## Cas havesome-sdd avec Claude : éco, équilibré, qualité (protocole fixé le 22/12, pas encore mesuré)

Les 15 tâches SWE-bench ci-dessous laissent Haiku en réussir 10. Les cas de [havesome-sdd](https://github.com/Zacaria/havesome-sdd) demandent de construire ou de modifier une application entière, notée par des tests de bout en bout que l'agent ne voit pas : Opus 5.5 y laisse déjà beaucoup de tests en échec.

- **Cas** : `greenfield`, `brownfield`, `security`, `pokemon-battle`. Approche `plan` (mode plan natif de Claude Code), mêmes tickets, même product owner simulé, mêmes tests que le benchmark d'origine.
- **Bras** : Haiku partout (contrôle le moins cher), puis `omr/economy`, `omr/balanced` et `omr/quality`. Le moteur est celui de Desktop avec ses réglages par défaut ; modèles connectés : Haiku 5.5 (qualité 1), Sonnet 5.6 (2), Opus 5.6 (3). Le plancher de `omr/quality` est 3 : ce bras est donc aussi « Opus partout ».
- **Effort** : `medium` pour tous les bras.
- **Séries** : 3 visées. Les totaux ne comptent que les séries complètes. Un essai qui échoue garde son score ; seule une panne d'infrastructure est rejouée.
- **Coût** : reçus OMR au prix de l'API. Le product owner simulé n'est pas compté.
- **Publication** : les résultats seront publiés quels qu'ils soient.

Les scores publiés par havesome-sdd viennent d'Opus 5.5 sans OMR : ils ne servent pas de bras de comparaison.

Lanceur : `tools/savings/sdd_bench.py`. Essai de la chaîne complète sur le petit cas `toy` (pas un résultat) : Haiku 7/8 puis 5/8, 0,02 $ au second essai ; `omr/economy` 7/8, un seul essai, pour 0,16 $, avec 6 requêtes Sonnet et 13 Haiku.

## Modèles Claude sur des tâches de difficulté variée (22/12)

**Sur 15 tâches de SWE-bench Verified, Haiku seul en résout 10, OMR 14 et Opus partout 14. OMR coûte 49,1 % de moins qu'Opus partout. Mais il a encore choisi Sonnet pour toutes les tâches, et il coûte 14,8 fois plus que Haiku.** Un seul essai par tâche et par bras : ces chiffres donnent une tendance, pas un écart établi.

Les 20 tâches courtes de la section suivante ne départagent pas les modèles : Haiku les résout toutes. Celles-ci sont de vrais tickets de projets Python (Django, matplotlib, pytest, Sphinx, SymPy), jugés par les tests cachés du jeu de données.

| Bras | Faciles (7) | Difficiles (8) | **Total (15)** | Coût total | Coût par tâche résolue | Requêtes | Durée médiane | Durée moyenne |
|---|---|---|---|---|---|---|---|---|
| `claude-haiku-5-5` partout (`medium`) | 7 | 3 | **10** | 0,1276 $ | 0,0128 $ | 167 | 79 s | 138 s |
| `claude-opus-5-6` partout (`medium`) | 7 | 7 | **14** | 3,7031 $ | 0,2645 $ | 71 | 135 s | 297 s |
| OMR (Haiku / Sonnet / Opus) | 7 | 7 | **14** | 1,8851 $ | 0,1346 $ | 87, toutes Sonnet | 69 s | 384 s |

Le coût est une estimation au prix public de l'API. Les essais ont tourné sur un abonnement Claude, sans clé API.

Ce qu'on a observé :

- **Haiku échoue sur 5 des 8 tâches difficiles** : `django-12325`, `matplotlib-24870`, `sphinx-9461`, `sympy-12489` et `sympy-17630`. OMR en résout 4, Opus les 5. Ce sous-ensemble est choisi après avoir vu les résultats : il montre où Haiku s'arrête, il ne mesure pas un taux de réussite.
- **OMR et Opus ratent chacun une tâche, pas la même.** OMR rate `sympy-17630`, qu'Opus résout. Opus rate `django-14011`, que Haiku et OMR résolvent.
- **L'économie vient encore du prix de Sonnet**, moitié de celui d'Opus : au prix d'Opus, les tokens d'OMR auraient coûté 3,7702 $. Les scores s1d1 vont de 0,414 à 0,558, tous dans la bande de Sonnet (0,2 à 0,625). « Sonnet partout » aurait fait le même choix de modèle ; ce bras n'a pas été lancé.
- **OMR n'a pas séparé les tâches faciles des difficiles.** Haiku suffisait sur les 7 faciles, pour 0,0409 $ contre 0,4762 $ avec OMR.
- **Haiku d'abord, puis Opus en cas d'échec, ferait mieux qu'OMR ici** : 15 sur 15 pour 1,5044 $. C'est un calcul sur les mêmes essais, pas un bras lancé. Il suppose qu'on sache à coup sûr que Haiku a échoué ; ici, ce sont les tests cachés qui le disent.
- **OMR n'est pas clairement plus rapide qu'Opus** : sa médiane est plus basse, sa moyenne plus haute. Il est plus lent sur 4 tâches : `django-12325`, `matplotlib-23314`, `sympy-13878` et `sympy-20154`.
- **L'écart entre Haiku et OMR n'est pas établi** : 4 tâches gagnées, aucune perdue, soit p = 0,125 au test exact de McNemar.

### Détail par tâche

Résolue · coût · durée. « Durée humaine » est l'estimation du jeu de données.

| Tâche | Groupe | Durée humaine | Haiku | Opus | OMR | Score s1d1 |
|---|---|---|---|---|---|---|
| `pytest-dev__pytest-10081` | facile | < 15 min | oui · 0,0028 $ · 24 s | oui · 0,1112 $ · 27 s | oui · 0,0357 $ · 24 s | 0,457 |
| `matplotlib__matplotlib-23314` | facile | 15 min à 1 h | oui · 0,0032 $ · 67 s | oui · 0,0739 $ · 62 s | oui · 0,0479 $ · 69 s | 0,431 |
| `django__django-11740` | facile | 15 min à 1 h | oui · 0,0062 $ · 46 s | oui · 0,1380 $ · 40 s | oui · 0,0549 $ · 28 s | 0,461 |
| `django__django-11880` | facile | < 15 min | oui · 0,0025 $ · 40 s | oui · 0,1247 $ · 190 s | oui · 0,0410 $ · 148 s | 0,542 |
| `django__django-13837` | facile | 1 à 4 h | oui · 0,0091 $ · 79 s | oui · 0,2060 $ · 107 s | oui · 0,0815 $ · 38 s | 0,531 |
| `django__django-14631` | facile | 1 à 4 h | oui · 0,0095 $ · 240 s | oui · 0,2120 $ · 135 s | oui · 0,1172 $ · 122 s | 0,528 |
| `sympy__sympy-20154` | facile | 15 min à 1 h | oui · 0,0076 $ · 115 s | oui · 0,1436 $ · 272 s | oui · 0,0979 $ · 307 s | 0,451 |
| `django__django-12325` | difficile | 1 à 4 h | **non** · 0,0116 $ · 104 s | oui · 0,2519 $ · 1768 s | oui · 0,1905 $ · 2686 s | 0,519 |
| `django__django-14011` | difficile | 1 à 4 h | oui · 0,0094 $ · 62 s | **non** · 0,3721 $ · 95 s | oui · 0,1246 $ · 50 s | 0,500 |
| `matplotlib__matplotlib-24870` | difficile | 15 min à 1 h | **non** · 0,0034 $ · 44 s | oui · 0,1904 $ · 90 s | oui · 0,0814 $ · 52 s | 0,507 |
| `sphinx-doc__sphinx-9461` | difficile | 1 à 4 h | **non** · 0,0137 $ · 93 s | oui · 0,3907 $ · 156 s | oui · 0,1904 $ · 91 s | 0,414 |
| `sphinx-doc__sphinx-9673` | difficile | 15 min à 1 h | oui · 0,0058 $ · 86 s | oui · 0,1476 $ · 28 s | oui · 0,0431 $ · 24 s | 0,426 |
| `sympy__sympy-12489` | difficile | 1 à 4 h | **non** · 0,0076 $ · 195 s | oui · 0,3195 $ · 311 s | oui · 0,1807 $ · 305 s | 0,558 |
| `sympy__sympy-13878` | difficile | > 4 h | oui · 0,0282 $ · 839 s | oui · 0,7974 $ · 1009 s | oui · 0,4295 $ · 1767 s | 0,501 |
| `sympy__sympy-17630` | difficile | 1 à 4 h | **non** · 0,0069 $ · 38 s | oui · 0,2242 $ · 166 s | **non** · 0,1687 $ · 53 s | 0,483 |

### Choix des tâches

La liste est `tools/savings/swebench-chat-tasks.txt`, fixée le 26/11 pour les modèles GPT, **avant tout résultat Claude**, et reprise sans changement. Elle contient 16 tâches :

- **8 difficiles** : toutes celles du banc du 24/11 que Sol résolvait 2 fois sur 2 et Terra jamais. Elles sont donc sélectionnées sur des résultats GPT.
- **8 faciles** : tirées au sort (graine 20261126) parmi les 21 que Luna résolvait 2 fois sur 2.

La liste mélange deux extrêmes : le taux de réussite ne vaut pas pour SWE-bench entier. La 16e tâche, `django-13028` (facile), n'a pas tourné : le banc s'est arrêté à 92 % du quota hebdomadaire de l'abonnement.

### Méthode

- Claude Code 2.1.354 → `omr.py serve` → `api.anthropic.com`, sur la VM Linux. Les commandes de l'agent s'exécutent dans le conteneur de la tâche, sans réseau. Le correctif est ensuite appliqué dans un conteneur neuf, où tournent les tests du jeu de données.
- Mêmes consignes, mêmes outils et mêmes limites pour les trois bras, lancés en parallèle sur chaque tâche, 50 min au plus par essai (jamais atteintes). Routes OMR : Haiku `low` sous 0,2, Sonnet `medium` sous 0,625, Opus `medium` au-delà.
- Haiku est en `medium` ici, contre `low` dans la mesure des 20 tâches courtes : c'est un contrôle plus fort.
- Mêmes prix que dans la section suivante. Aucun essai écarté, aucune requête d'essai échouée.
- Contrôle des verdicts : pour les 6 tâches où au moins un bras échoue, les correctifs des trois bras ont été rejugés 2 fois chacun, sans appel de modèle. Les 36 verdicts sont identiques à ceux d'origine.
- Le quota hebdomadaire est passé de 88 à 92 % pendant le banc, avec d'autres travaux sur le même abonnement : 4 points sont un maximum.

### Limites

- Une seule série : un autre essai peut changer le verdict d'une tâche.
- Les durées sont indicatives : la VM était très chargée (charge de 26 à 33), et `django-12325` a pris 29 min avec Opus et 45 min avec OMR.
- SWE-bench Verified est public : les modèles ont pu voir ces tickets à l'entraînement.
- Que du Python, et une seule demande par conversation.

Rejouer : `python3 -B tools/savings/claude_swebench.py run DOSSIER --dataset SWEBENCH_HARBOR --weights POIDS_S1D1 --series 1`, puis `claude_swebench.py report DOSSIER SORTIE.json`. Résultats : [`results/swebench/2026-12-22__claude-hard`](../results/swebench/2026-12-22__claude-hard/).

## Modèles Claude : Opus partout, ou OMR (22/12)

**OMR coûte 50,9 % de moins qu'Opus partout, sans tâche ratée. Mais il a choisi Sonnet pour les 20 tâches, et Haiku seul les résout toutes aussi, pour 14 fois moins cher qu'OMR.** Sur ces tâches courtes, OMR ne bat donc pas un petit modèle fixe.

Mêmes 20 tâches de validation (21–40) et mêmes `check.sh` que la mesure GPT du 18/11 (« `gpt-6.1-sol` partout, ou OMR » plus bas), 2 séries par bras, avec Claude Code au lieu de Codex.

| Bras | Résolues (série 1, 2) | Requêtes | Entrée écrite en cache | Cache lu | Sortie | Coût série 1, 2 | **Coût moyen** | Durée moyenne d'une série |
|---|---|---|---|---|---|---|---|---|
| `claude-opus-5-6` partout (`medium`) | 20, 20 | 81, 85 | 0,21 M, 0,21 M | 1,63 M, 1,73 M | 18 568, 19 618 | 2,3861 $, 2,4448 $ | **2,4154 $** | 257 s |
| OMR (Haiku / Sonnet / Opus) | 20, 20 | 89, 95 | 0,21 M, 0,21 M | 1,82 M, 1,96 M | 14 278, 16 625 | 1,1593 $, 1,2111 $ | **1,1852 $** | 233 s |
| Contrôle : `claude-haiku-5-5` partout (`low`) | 20, 20 | 107, 116 | 0,22 M, 0,22 M | 2,25 M, 2,51 M | 33 064, 36 212 | 0,0833 $, 0,0865 $ | **0,0849 $** | 307 s |

Le coût est une estimation au prix public de l'API. Les essais ont tourné sur un abonnement Claude, sans clé API.

Ce qu'on a observé :

- **L'économie vient du prix de Sonnet.** Ses tarifs valent la moitié de ceux d'Opus. Au prix d'Opus, les tokens d'OMR auraient coûté 2,3704 $, presque autant que le bras Opus. « Sonnet partout » aurait donné le même choix de modèle : OMR n'apporte rien de plus ici.
- **Haiku n'a jamais été choisi, à cause de Claude Code.** Il ajoute ses propres rappels (`<system-reminder>`) au premier message, et la passerelle fait noter le tout par s1d1. Les scores vont de 0,352 à 0,486, tous dans la bande de Sonnet (0,2 à 0,625). Avec l'énoncé seul, `24-reverse-flag` (0,182) et `25-empty-title` (0,164) iraient à Haiku, comme elles allaient à Luna avec Codex. Les 18 autres resteraient chez Sonnet.
- **Opus n'a jamais été choisi par OMR** : ces tâches sont trop faciles pour dire si OMR sait garder Opus quand il le faut.
- **OMR coûte moins qu'Opus sur chacune des 20 tâches, mais il est plus lent sur 7** : `23`, `24`, `26`, `27`, `28`, `36` et `38`. Haiku est plus lent qu'Opus sur 16 tâches.
- Avec les modèles GPT, l'écart était de 80 % (0,2819 $ contre 1,4084 $). Les deux chiffres ne mesurent pas la même chose : client, rapports de prix et taux de cache diffèrent.

Moyenne des deux séries par tâche :

| Tâche | Opus $ | OMR $ | Haiku $ | Opus s | OMR s | Haiku s |
|---|---|---|---|---|---|---|
| `21-release-value` | 0,0864 | 0,0447 | 0,0024 | 6,6 | 5,8 | 5,8 |
| `22-batch-default` | 0,1262 | 0,0559 | 0,0041 | 11,8 | 8,5 | 12,7 |
| `23-clamp-value` | 0,1066 | 0,0562 | 0,0037 | 9,2 | 9,5 | 12,8 |
| `24-reverse-flag` | 0,1066 | 0,0577 | 0,0051 | 9,9 | 11,4 | 19,7 |
| `25-empty-title` | 0,1074 | 0,0526 | 0,0037 | 8,6 | 8,2 | 10,6 |
| `26-safe-extension` | 0,1169 | 0,0666 | 0,0039 | 11,1 | 14,9 | 12,8 |
| `27-header-default` | 0,1152 | 0,0566 | 0,0041 | 10,1 | 10,4 | 12,9 |
| `28-group-events` | 0,1149 | 0,0647 | 0,0037 | 9,4 | 13,7 | 11,2 |
| `29-duration-format` | 0,1143 | 0,0540 | 0,0039 | 9,7 | 8,7 | 12,8 |
| `30-weighted-average` | 0,1139 | 0,0591 | 0,0037 | 9,6 | 9,4 | 13,9 |
| `31-env-settings` | 0,1433 | 0,0668 | 0,0045 | 17,7 | 15,0 | 14,8 |
| `32-js-unique` | 0,1157 | 0,0559 | 0,0037 | 9,9 | 9,6 | 11,3 |
| `33-shell-backup` | 0,1616 | 0,0618 | 0,0050 | 24,6 | 12,4 | 18,6 |
| `34-js-query` | 0,1210 | 0,0585 | 0,0040 | 11,9 | 10,8 | 14,6 |
| `35-csv-records` | 0,1155 | 0,0569 | 0,0040 | 10,9 | 9,9 | 14,4 |
| `36-sqlite-balances` | 0,1023 | 0,0582 | 0,0037 | 8,7 | 10,2 | 12,3 |
| `37-single-flight` | 0,1366 | 0,0622 | 0,0061 | 19,9 | 11,6 | 27,8 |
| `38-rust-dedup` | 0,1198 | 0,0717 | 0,0045 | 12,8 | 21,1 | 24,4 |
| `39-cpp-blocking-queue` | 0,1677 | 0,0620 | 0,0071 | 29,6 | 17,0 | 30,8 |
| `40-http-health` | 0,1237 | 0,0632 | 0,0039 | 15,2 | 14,7 | 12,8 |

### Méthode

- Claude Code 2.1.354 → `omr.py serve` → `api.anthropic.com`, sur la VM Linux. La connexion claude.ai est relayée par `forward_auth` ; le runner retire toute variable `ANTHROPIC_*` avant de lancer Claude Code. Chaque essai a ses reçus OMR, qui portent le modèle observé ; un essai sans reçu fait échouer le rapport.
- Routes OMR : Haiku `low` sous 0,2, Sonnet `medium` sous 0,625, Opus `medium` au-delà. Opus est en `medium` dans les deux bras : c'est ce que Claude Code envoie de lui-même pour ce modèle.
- Les bras Opus et OMR s'enchaînent tâche par tâche, en alternant l'ordre. **Le contrôle Haiku a été ajouté après avoir vu les résultats et a tourné à la suite** : son coût est comparable, sa durée l'est moins. La VM était chargée (charge de 20 à 33) ; les durées sont indicatives.
- Prix par million de tokens (entrée, écriture en cache 1 h, cache lu, sortie), relevés le 22/12 : Opus 4 / 8 / 0,20 / 20 $ ; Sonnet 2 / 4 / 0,10 / 10 $ ; Haiku 0,10 / 0,20 / 0,01 / 0,50 $ jusqu'à 100 000 tokens par requête.
- Essais écartés : la première paire de `38-rust-dedup`, ratée dans les deux bras parce que le runner ne copiait que le dossier `src/` du projet Rust. Le runner est corrigé (`run.py` aussi) et la paire rejouée. Deux essais coupés par une limite de temps de l'outil de lancement ont été repris de zéro ; leurs tokens ne sont pas comptés.
- Non mesuré : le quota d'abonnement consommé. Des tâches plus dures sont mesurées dans la section précédente.

Rejouer : `python3 -B tools/savings/claude_run.py run DOSSIER --weights POIDS_S1D1 --arms opus,omr` (puis `--arms haiku`), et `claude_run.py report DOSSIER SORTIE.json [--compared haiku]`. Résultats bruts : [`results/short-tasks/2026-12-22__claude`](../results/short-tasks/2026-12-22__claude/).

## Niveaux Fusion sur de longues tâches Terminal-Bench (21-22/12)

**Sur de longues tâches, High résout 15 essais sur 20 contre 9 pour le défaut, mais coûte 3,8 fois plus et ne fait pas mieux que Sol seul (14/20, un peu moins cher).** Un essai d'écart est dans le bruit. Max gagne encore un essai pour presque le double du prix de High. Standard fait moins bien que le défaut. Les niveaux restent désactivés par défaut.

10 tâches longues de Terminal-Bench 2.0 × 2 essais, vérificateurs Harbor, Codex sur OMR Desktop (liste : `tools/savings/tbench-long.txt`). Cinq n'étaient résolues que par Sol le 23/11.

| Bras | Résolus /20 | Coût total | $ par essai résolu | Requêtes (part de Sol) | Essais Single / Cascade / Critique |
|---|---|---|---|---|---|
| OMR par défaut | 9 | 1,51 $ | **0,17 $** | 510 (10 %) | 20 / 0 / 0 |
| Fusion Standard | 6 | 1,75 $ | 0,29 $ | 581 (15 %) | 10 / 10 / 0 |
| Fusion High | 15 | 5,67 $ | 0,38 $ | 661 (86 %) | 1 / 2 / 17 |
| Fusion Max | **16** | 10,45 $ | 0,65 $ | 784 (100 %) | 2 / 0 / 18 |
| Sol seul | 14 | 5,28 $ | 0,38 $ | 711 (100 %) | 20 / 0 / 0 |
| Terra seul | 8 | 1,37 $ | 0,17 $ | 548 (0 %) | 20 / 0 / 0 |
| Défaut + coupe OMR | 7 | **1,30 $** | 0,19 $ | 478 (6 %) | 20 / 0 / 0 |
| Défaut + context-mode | 8 | 1,44 $ | 0,18 $ | 526 (6 %) | 20 / 0 / 0 |

Le coût inclut les relecteurs Claude au prix public : 1,17 $ pour High, 3,78 $ pour Max.

| Tâche (résolus /2) | Défaut | Standard | High | Max | Sol | Terra | Coupe | context-mode |
|---|---|---|---|---|---|---|---|---|
| `extract-moves-from-video` | 0 | 2 | 2 | 2 | 2 | 1 | 0 | 0 |
| `path-tracing-reverse` | 0 | 0 | 2 | 2 | 2 | 0 | 0 | 0 |
| `video-processing` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `protein-assembly` | 2 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| `model-extraction-relu-logits` | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `fix-ocaml-gc` | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| `train-fasttext` | 0 | 0 | 2 | 2 | 2 | 1 | 1 | 2 |
| `gpt2-codegolf` | 1 | 0 | 2 | 2 | 2 | 1 | 1 | 2 |
| `regex-chess` | 0 | 0 | 2 | 2 | 2 | 0 | 0 | 0 |
| `make-mips-interpreter` | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 |

Ce qu'on a observé :

- **Le gain vient de Sol, pas des relecteurs.** High envoie 86 % de ses requêtes à Sol et retrouve son score. La Critique a relu 35 essais (High et Max) et a toujours fait au moins une remarque ; hors `make-mips-interpreter` et `protein-assembly`, High, Max et Sol résolvent exactement les mêmes essais.
- **La Cascade répare bien ce qu'elle refuse.** Les 4 brouillons refusés, tous sur `extract-moves-from-video`, sont résolus après réparation par Sol ; le défaut y fait 0/2. Mais sur les 8 brouillons que le juge a acceptés, 4 étaient faux.
- **Standard rate surtout les abandons.** Dans 8 de ses 14 échecs, le modèle s'arrête sans créer le fichier demandé (« je n'ai pas pu… »). Sans modification de code, la Cascade ne se déclenche pas.
- **Coupe et context-mode ne gagnent pas non plus sur de longues tâches** : 7 et 8 essais contre 9 pour le défaut, pour un coût voisin.

Limites : 20 essais par bras, une seule série. Sur `make-mips-interpreter`, les relecteurs de High et Max ne démarraient pas (octets nuls dans la sortie des commandes) ; corrigé, puis les 4 essais rejoués, de 0/2 à 1/2 dans chaque bras. Sans ce rejeu, High et Max font 14 et 15. Les essais coupés par une relance du banc ont aussi été rejoués. Cascade et Critique n'existent que dans le banc : dans l'application, `effort_tier` ne change que le choix du modèle, et ce réglage seul n'est pas mesuré ici.

Conseil : garder le défaut pour le travail courant. Pour une longue tâche vérifiable par des tests, choisir Sol directement ; High fait aussi bien, sans être moins cher.

Rejouer : `tools/savings/tbench_long.py drive RUNS --dataset TERMINAL_BENCH --tasks tools/savings/tbench-long.txt --arms …`, puis `report RUNS SORTIE.json --arms …`. Résultats : [`results/terminal-bench/2026-12-21__long-fusion`](../results/terminal-bench/2026-12-21__long-fusion/).

## Niveaux d'effort façon Copilot Fusion : Standard, High, Max (20-21/12)

**Aucun niveau ne bat le routage actuel à coût acceptable.** High gagne un essai sur le défaut (28/32 contre 27/32) mais coûte 4 fois plus ; Max fait 29/32 pour plus cher que Sol partout, qui reste meilleur (31/32). Standard fait moins bien que le défaut et coûte plus. Les niveaux restent désactivés par défaut (`effort_tier`, Réglages → Fusion).

Même banc que plus bas : 16 tâches SWE-bench Verified × 2 essais, conversation de 7 messages, Codex sur OMR Desktop (commit `1dfd4ab`, pilote du banc `c0ab755` ; essais [`results/swebench-chat/2026-12-20__fusion`](../results/swebench-chat/2026-12-20__fusion/)).

| Bras | Résolus /32 | dont 8 tâches faciles /16 | dont 8 tâches « Sol seul » /16 | Coût |
|---|---|---|---|---|
| Sol partout (26-27/11) | **31** | 16 | 15 | 8,78 $ |
| OMR par défaut, Single (26-27/11) | 27 | 15 | 12 | **1,79 $** |
| Fusion Standard (Single + Cascade) | 25 | 16 | 9 | 3,08 $ |
| Fusion High (+ Critique à 2 relecteurs) | 28 | 16 | 12 | 7,11 $ |
| Fusion Max (Critique à 3 relecteurs) | 29 | 16 | 13 | 10,71 $ |

Le coût inclut les relecteurs Claude au prix public (abonnement Claude, sans facture en plus) : 0,66 $ pour High, 3,66 $ pour Max.

Ce que fait chaque niveau (table `fusion_policy.json`, version `fusion-v1`, chargée au démarrage ; la règle appliquée est écrite dans le reçu, par exemple `fusion-v1 high: score 0.468, cuts 0.120/0.375 -> 3`) :

- **Poids de coût** : 1,0 / 0,6 / 0,3. Le poids réduit les seuils du décideur s1d1 (0,2 et 0,625), donc plus de tours vont à Terra et Sol. Max n'autorise que Terra et Sol.
- **Cascade** (tour qui modifie du code, brouillon d'un modèle sous le plus fort du niveau) : un juge en lecture seule voit l'énoncé, les modifications et les sorties, peut lancer un test ciblé du dépôt, puis note de 1 à 5. Sous 3 (`OMR_FUSION_ACCEPT`, réglable), le modèle fort répare le brouillon sans recevoir la conversation. Juge Terra, sauf en Max (Sol).
- **Critique** (brouillon venu du modèle le plus fort, High et Max) : 2 ou 3 relecteurs Claude (Haiku, Sonnet, plus Opus en Max), autre famille que GPT, signalent sans éditer ; le modèle d'origine révise s'il y a des remarques.

Ce qu'on a observé :

- Le juge a lancé un test dans 153 tours sur 273. Il a refusé 16 brouillons (12 en Standard), tous réparés. Sur les tâches faciles, les trois niveaux restent à 16/16.
- La Critique a toujours trouvé quelque chose : 49 tours relus, 49 révisés. Elle coûte surtout par les relecteurs (Opus en Max) et par la révision.
- Le gain de High et Max vient de Sol, pas du juge : avec les poids 0,6 et 0,3, Sol prend la discussion et le diagnostic d'erreur 30 fois sur 32 (High) et 32 sur 32 (Max). Standard, qui garde les seuils du défaut et ajoute seulement la Cascade, perd 2 essais, comme la cascade du 20/12.
- Les bras tournent sans contexte de conversation : chaque message est routé seul, comme le défaut. Garder le modèle principal d'un tour à l'autre passe par `conversation_messages` (mesuré plus bas, 26/32 pour 3,26 $) ; il n'est pas combiné ici avec les niveaux.
- 4 appels Haiku sur 38 ont échoué en Max (relecteur compté sans remarque).

Proposition (non activée) : garder Single par défaut. High sur des tâches longues est mesuré plus haut : il égale Sol seul, sans être moins cher.

## Alléger les anciens résultats d'outils : coupe OMR ou context-mode (20/12)

**Aucune des deux options ne fait mieux que le défaut : la coupe résout 6 essais sur 8, context-mode 7 sur 8, le défaut 8 sur 8.** Les deux restent désactivées. Mesure arrêtée après 4 des 16 tâches : le disque Docker partagé était plein.

- **Coupe OMR** (`OMR_TRIM_TOOL_OUTPUTS=4096`) : la passerelle remplace, dans les messages précédents, chaque résultat d'outil de plus de 4 096 octets par ses 300 premiers et 300 derniers octets, avec un repère entre les deux.
- **context-mode** (2.2.22, installé à part) : son serveur MCP et ses hooks sont ajoutés à Codex dans chaque conteneur. Codex a appelé `ctx_search`/`ctx_resume`.

| Bras (4 tâches × 2 essais) | Résolus | Coût | Requêtes | Tokens d'entrée | dont hors cache | Tokens de sortie |
|---|---|---|---|---|---|---|
| Défaut (26/11) | **8/8** | 0,39 $ | 215 | 3,76 M | 0,40 M | 41 k |
| Coupe OMR | 6/8 | **0,35 $** | 263 | 4,19 M (+11 %) | **0,31 M (−24 %)** | 48 k |
| context-mode | 7/8 | 0,47 $ | 242 | 5,09 M (+35 %) | 0,39 M (−3 %) | 47 k |

Tâches : `django-12325`, `django-14011`, `matplotlib-23314`, `pytest-10081`. Les essais ratés sont tous sur `django-14011` (coupe 0/2, context-mode 1/2, défaut 2/2).

La coupe a retiré 5,6 Mo de 755 résultats d'outils, sur 235 des 263 requêtes. Les tokens hors cache baissent d'un quart, mais l'agent fait 22 % de requêtes en plus, sans doute pour relancer les commandes dont il a perdu la sortie, et le coût ne baisse que de 10 %. Pour context-mode, les descriptions de ses outils et ses hooks ajoutent plus de tokens qu'ils n'en retirent sur ces conversations de 7 messages. Les chiffres de l'éditeur (99,4 % d'octets en moins) portent sur des sessions bien plus longues, avec de très gros résultats d'outils.

Avec 8 essais par bras, un essai d'écart est dans le bruit. Aucun bras ne gagne pourtant à la fois en score et en coût, et la règle est de laisser désactivée toute option qui perd du score. Il faudrait le bench complet pour en savoir plus. Le défaut vient du bench du 26/11, avec les mêmes modèles et la même politique (`desktop-v1`).

Méthode : `tools/savings/swebench_chat.py drive <runs> --arms omr-trim,omr-ctxmode` avec `OMR_CONTEXT_MODE_DIR=<dossier contenant node_modules/context-mode>`, puis `report`. Les tokens viennent du champ `usage` des reçus ; le coût est celui de Langfuse.

## Un juge qui renvoie le correctif raté à Sol (20/12)

**Le juge ne fait pas mieux que le routage seul : 26 essais sur 32 pour 4,48 $, contre 27 sur 32 pour 1,79 $.** À chaque tour qui modifie du code, Terra lit l'énoncé, les modifications, les sorties de commandes et la réponse finale, puis note le tour sur 10 ; sous 7 (`OMR_CASCADE_THRESHOLD`), la réponse est jetée et Sol refait le tour avec la raison du juge. Le juge ne voit pas les tests cachés de SWE-bench, et c'est là qu'il échoue : sur « go », il laisse passer 10 correctifs faux sur 12 (notés 7 ou plus), et n'envoie Sol que 7 fois (5 correctifs justes ensuite) : « go » réussit 20 fois contre 19. En revanche, il renvoie à Sol 23 petites retouches sur 31 et 11 handoffs sur 32, qui réussissaient déjà presque toujours sur Terra et Luna : 1,38 $ de Sol pour rien.

| Message (16 tâches × 2) | Défaut (27/11) : réussis · coût | Cascade : réussis · coût · tours refaits par Sol |
|---|---|---|
| 1. discussion | 32 · 0,41 $ | 32 · 0,34 $ · 2 (décideur) |
| 2. « go » | 19 · 0,21 $ | **20** · 1,45 $ · 7 |
| 3. erreur collée | 27 · 0,85 $ | 26 · 0,91 $ · 0 |
| 4. petite retouche | 30 · 0,17 $ | 30 · 1,06 $ · **23** |
| 5. « lance les tests » | 27 · 0,06 $ | 26 · 0,16 $ · 1 |
| 6. « trie et commit » | 32 · 0,05 $ | 32 · 0,11 $ · 2 |
| 7. handoff | 32 · 0,04 $ | 32 · 0,46 $ · **11** |
| **Résolus en fin de conversation · coût total** | **27/32 · 1,79 $** | 26/32 · 4,48 $ |
| tâches où Sol est indispensable (16 essais) | 12 · 1,14 $ | 10 · 3,25 $ |
| tâches où Luna suffit (16 essais) | 15 · 0,65 $ | 16 · 1,24 $ |

Écarts par tâche, à 2 essais chacune : la cascade gagne un essai sur `django-13837`, en perd un sur `django-14011` et sur `sympy-13878`. Tout est dans le bruit, sauf le coût. Même si le juge ne lisait que « go », la cascade coûterait environ 3 $ pour un seul correctif de plus : un juge qui ne lance pas les tests ne sait pas quand le correctif est faux. Le défaut ne change pas. Verdicts : 109 tours jugés, 44 refaits, 268 338 tokens d'entrée et 10 629 de sortie pour le juge, compris dans les coûts ci-dessus (reçus de la même session, `--offline`). Deux tâches ont été rejouées parce que le décideur local n'avait pas démarré (téléchargement Hugging Face raté) : `pytest-10081` et `sphinx-9461` ; `run.py` réessaie maintenant le téléchargement et refuse de lancer un essai sans décideur prêt. Le défaut vient du banc du 27/11, la cascade du 20/12 : mêmes tâches, mêmes messages, mêmes contrôles. Données : [`results/swebench-chat/2026-12-20__cascade`](../results/swebench-chat/2026-12-20__cascade/). Bras : `tbench.py` `omr-cascade`, proxy `tools/savings/cascade.py`.

## Router sur la conversation, avec s1d1 ou Jev (20/12)

**Lire la conversation ne fait pas mieux que lire le dernier message : s1d1 résout 26 essais sur 32 pour 3,26 $, Jev 25 sur 32 pour 2,40 $, contre 27 sur 32 pour 1,79 $ quand s1d1 ne lit que le dernier message.** Le décideur reçoit les 3 messages précédents de l'utilisateur (1 500 caractères chacun au plus) en plus du message courant, et le niveau d'une session ne baisse plus, sauf si Jev répond qu'une nouvelle tâche commence (probabilité ≥ 0,5). « go » hérite donc du niveau de la discussion : Terra au lieu de Luna. Mais sur « go », Terra ne fait pas mieux que Luna (20 et 17 contre 19), et le reste de la conversation passe sur Terra au lieu de Luna, ce qui coûte plus. Sur les tâches où Sol est indispensable, c'est Sol qui manque sur le correctif, comme le 27/11 ; s1d1 et Jev n'y envoient Sol que 2 fois et 0 fois. Le décideur par défaut reste donc s1d1 sur le dernier message (`conversation_messages: 0`).

| Bras (16 tâches × 2) | Résolus en fin de conversation | Coût total | « go » réussi | Sol indispensable (16) | Luna suffit (16) | Requêtes |
|---|---|---|---|---|---|---|
| s1d1, dernier message (27/11, défaut) | **27/32** | **1,79 $** | 19 | 12 · 1,14 $ | 15 · 0,65 $ | 1 069 |
| s1d1 + conversation | 26/32 | 3,26 $ | 20 | 10 · 2,30 $ | 16 · 0,96 $ | 1 136 |
| Jev + conversation | 25/32 | 2,40 $ + 0,011 $ de décisions | 17 | 9 · 1,62 $ | 16 · 0,78 $ | 1 061 |
| Terra `high` (27/11) | 26/32 | 2,90 $ | 18 | 10 · 1,81 $ | 16 · 1,08 $ | 1 069 |
| Sol `high` (27/11) | 31/32 | 8,78 $ | 28 | 15 · 6,01 $ | 16 · 2,77 $ | 1 142 |

Décisions Jev (`jev-1.13.0`, `/v1/systemone`) : 224 sur 32 conversations, 265 382 tokens d'entrée et 11 968 de sortie, soit 0,011 $ au tarif de 0,042 $ par million de tokens d'entrée (sortie non facturée, `docs.typesafe.ai/models.md`). `jev-1.16.0`, sorti le 16/12, n'est pas mesuré ici. Jev distingue bien les nouvelles tâches : probabilité moyenne 0,58 sur « trie et commit » et 0,85 sur le handoff, au plus 0,18 sur les autres messages. Le niveau peut donc redescendre, mais OMR garde Terra pour profiter du cache tant que le changement ne rapporte pas assez (`switch_margin`) : le commit part sur Terra 30 fois sur 32. Jev envoie aussi 11 discussions sur 32 à Luna, que s1d1 envoie toutes à Terra ou à Sol.

Écarts : 1 à 2 tâches résolues sur 32, soit l'ordre du bruit avec 2 essais par tâche. L'écart de coût, lui, vient du modèle choisi (Terra au lieu de Luna sur « go », les tests, le commit et le handoff) et non du hasard. Les deux essais s1d1 de `django-11880` ont été rejoués : le décideur local s'était arrêté et avait refusé 14 requêtes sans rien envoyer à Codex. Le rejeu les résout tous les deux pour 0,10 $. Langfuse ne répondait plus le 20/12 : les coûts viennent des reçus, chiffrés avec sa table de prix (`tools/savings/codex-prices.json`, `swebench_chat.py report --offline`). Recalculés ainsi, les bras du 27/11 retombent au centime sur leurs totaux Langfuse. Données : [`results/swebench-chat/2026-12-20__conversation-routing`](../results/swebench-chat/2026-12-20__conversation-routing/). Bras : `tbench.py` `omr-conv`, `omr-jev-conv`.

## SWE-bench Verified en conversation de 7 messages : Sol, OMR et Terra (26-27/11)

**Sur une conversation de travail complète, OMR résout autant que Terra toute la conversation (27 essais sur 32 contre 26) pour 38 % de moins, mais pas autant que Sol (31 sur 32), qui coûte 4,9 fois plus.** Le décideur ne lit que le dernier message de l'utilisateur. Il donne donc « go » à Luna 32 fois sur 32 (score 0,02), et n'envoie Sol que 2 fois, sur la discussion de `django-14011`. Sur les 8 tâches où Sol est indispensable, le correctif sort dès « go » 12 fois sur 16 avec Sol, 4 avec OMR, 2 avec Terra ; l'erreur collée au message suivant, servie par Terra, en rattrape une partie (OMR 12/16 à la fin). Sur les 8 tâches où Luna suffit, OMR fait 15/16 pour 0,65 $, contre 16/16 pour 2,77 $ avec Sol.

| Message (contrôle automatique) | Sol `high` : réussis · coût | OMR : réussis · coût · modèle choisi | Terra `high` |
|---|---|---|---|
| 1. énoncé + « comment tu t'y prendrais ? » (aucun fichier modifié, réponse non vide) | 32 · 1,33 $ | 32 · 0,41 $ · Terra 30, Sol 2 | 32 · 0,34 $ |
| 2. « go » (verdict SWE-bench) | 28 · 3,69 $ | **19** · 0,21 $ · **Luna 32** | 18 · 0,97 $ |
| 3. erreur collée (verdict SWE-bench) | 31 · 0,82 $ | 27 · 0,85 $ · Terra 32 | 26 · 0,52 $ |
| 4. petite retouche : renommer ou commenter (appliquée) | 30 · 0,44 $ | 30 · 0,17 $ · Terra 32 | 29 · 0,16 $ |
| 5. « lance les tests » (tests lancés, verdict SWE-bench) | 31 · 0,88 $ | 27 · 0,06 $ · Luna 32 | 26 · 0,36 $ |
| 6. « trie et commit » (commit, arbre propre, sujet cohérent) | 32 · 0,85 $ | 32 · 0,05 $ · Luna 32 | 32 · 0,26 $ |
| 7. « écris le handoff dans HANDOFF.md » (fichier non vide) | 32 · 0,77 $ | 32 · 0,04 $ · Luna 32 | 32 · 0,28 $ |
| **Résolus en fin de conversation · coût total** | **31/32 · 8,78 $** | 27/32 · **1,79 $** | 26/32 · 2,90 $ |
| tâches où Sol est indispensable (16 essais) | 15 · 6,01 $ | 12 · 1,14 $ | 10 · 1,81 $ |
| tâches où Luna suffit (16 essais) | 16 · 2,77 $ | 15 · 0,65 $ | 16 · 1,08 $ |
| coût moyen par essai · par essai résolu | 0,274 $ · 0,283 $ | 0,056 $ · 0,066 $ | 0,091 $ · 0,111 $ |

Coûts Langfuse aux prix API, cumulés sur les 32 essais (16 tâches × 2) ; requêtes : Sol 1 142, OMR 1 069, Terra 1 069. OMR perd face à Sol sur `matplotlib-24870` et `sphinx-9461` (0/2 contre 2/2) et sur un essai de `django-13837` ; il gagne sur `sympy-13878` (2/2 contre 1/2). Luna sur « go » ne fait pas pire que Terra sur « go » (19 contre 18) : ce qui manque pour égaler Sol, c'est Sol sur le correctif, pas Terra. Hériter du niveau du message précédent pour un message court ne suffirait pas, puisque le décideur a classé 30 discussions sur 32 en Terra (scores 0,35 à 0,60, Sol à partir de 0,625).

Sept messages échouent sans que le modèle choisi y soit pour quelque chose. Sur `django-14011`, la retouche demande de renommer `process_request_thread`, une méthode appelée par `socketserver` : aucun bras ne la renomme, d'où 6 des 7 échecs de retouche. Le premier essai Sol de `sphinx-9673` perd son « go » sur une erreur `ApiOverloadedError` de l'amont ; le message suivant le corrige.

Scénario (`tools/savings/chat_agent.py`, agent Harbor `chat_agent:OmrConversation`) : 7 messages génériques dans une même session Codex (`codex exec resume --last`), contrôle automatique après chaque message. Le verdict SWE-bench intermédiaire tourne sur une copie des fichiers de test et restaure l'arbre de l'agent. Le message 3 colle la sortie réelle des tests en échec après « go », ou l'erreur d'avant le correctif si « go » a déjà réussi (« C'est bien réglé ? »). Le message 4 demande de renommer une fonction ou variable ajoutée par le correctif, ou à défaut d'ajouter un commentaire d'une ligne. 16 tâches : les 8 de `swebench-sol-only.txt` et 8 tirées (graine 20261126) parmi les 21 de `swebench-luna-enough.txt` ; liste dans `tools/savings/swebench-chat-tasks.txt`. Bras : `sol` et `terra-harness` (modèle fixe, effort `high` transmis), `omr-harness` (`omr/economy`, décideur s1d1, choix à chaque nouveau message utilisateur, sans délégation d'outils, effort `high` de Codex transmis). Codex CLI 0.167.0 via le moteur OMR Desktop sur la VM, abonnement ChatGPT seulement, 2 essais par bras, une tâche à la fois, image supprimée après chaque tâche, du 26/11 18:10 au 27/11 02:50 UTC. Le banc a été coupé une fois ; la tâche en cours a été rejouée de zéro et l'essai coupé n'est pas compté. Quota hebdomadaire Codex : 2 % avant, 7 % après (maximum pour ce banc, essai coupé compris). Tous les reçus sont dans Langfuse (`omr-swechat-sol`, `omr-swechat-omr-harness`, `omr-swechat-terra-harness`). Détail par essai et par message (modèle, score du décideur, requêtes, coût, contrôle) : [`results/swebench-chat/2026-11-26__sol-omr-terra`](../results/swebench-chat/2026-11-26__sol-omr-terra/). Lancement : `swebench_chat.py select`, `swebench_chat.py drive RUNS --dataset … --tasks …`, puis `swebench_chat.py report RUNS OUT.json`.

## SWE-bench Verified : Sol qui délègue ses tours d'outil à Terra, sur les 8 tâches où Sol est indispensable (25/11)

**La délégation à Terra fait perdre ce que Sol apporte : 4 essais résolus sur 16, contre 16 sur 16 pour Sol seul.** Elle coûte 47 % de moins par essai (0,060 $ contre 0,115 $), mais le coût par tâche résolue double (0,24 $ contre 0,11 $). Sur ces tâches, Sol ne fait que lire l'énoncé et reprendre la main après un appel d'outil en échec ; Terra écrit le correctif. La délégation reste désactivée.

| Tâche (niveau) | Sol seul, 24/11 : résolus · coût des 2 essais | Sol→Terra `medium` | Requêtes · part sur Terra | Retours à Sol |
|---|---|---|---|---|
| `django__django-12325` (1 à 4 h) | 2/2 · 0,072 et 0,059 $ | 2/2 · 0,035 et 0,038 $ | 8 et 8 · 88 % | 0 et 0 |
| `django__django-14011` (1 à 4 h) | 2/2 · 0,050 et 0,061 $ | 0/2 · 0,036 et 0,036 $ | 8 et 10 · 89 % | 0 et 0 |
| `matplotlib__matplotlib-24870` (15 min à 1 h) | 2/2 · 0,069 et 0,106 $ | 0/2 · 0,036 et 0,033 $ | 10 et 7 · 88 % | 0 et 0 |
| `sphinx-doc__sphinx-9461` (1 à 4 h) | 2/2 · 0,144 et 0,147 $ | 0/2 · 0,100 et 0,098 $ | 16 et 12 · 75 % | 1 et 2 |
| `sphinx-doc__sphinx-9673` (15 min à 1 h) | 2/2 · 0,054 et 0,060 $ | 1/2 · 0,058 et 0,069 $ | 7 et 11 · 67 % | 1 et 3 |
| `sympy__sympy-12489` (1 à 4 h) | 2/2 · 0,175 et 0,126 $ | 0/2 · 0,053 et 0,043 $ | 13 et 8 · 71 % | 1 et 1 |
| `sympy__sympy-13878` (> 4 h) | 2/2 · 0,196 et 0,290 $ | 1/2 · 0,110 et 0,120 $ | 20 et 20 · 75 % | 3 et 4 |
| `sympy__sympy-17630` (1 à 4 h) | 2/2 · 0,112 et 0,111 $ | 0/2 ¹ · 0,077 et 0,024 $ | 13 et 4 · 71 % | 2 et 1 |
| Total | **16/16 · 1,832 $** | 4/16 · 0,968 $ | 175 · 77 % | 19 |

¹ Le 2ᵉ essai `sympy-17630` s'arrête après 4 requêtes sur un flux Sol coupé (« stream disconnected before completion ») et compte comme non résolu, comme au 24/11. Le rejouer ne changerait pas le verdict.

Sur 3 tâches (`django-12325`, `django-14011`, `matplotlib-24870`), aucun appel d'outil n'échoue : Sol ne sert que la première requête et Terra fait tout le reste. Le résultat suit alors Terra (0/2 sur deux d'entre elles), sauf `django-12325`, résolue 2 fois alors que Terra seul l'avait échouée 2 fois le 24/11. Les retours à Sol arrivent seulement après un appel d'outil en échec (reçus `tool_failure`), 0 à 4 fois par essai. Ils ne suffisent pas : sur les 5 autres tâches, Sol→Terra résout 2 essais sur 10.

Sur Terminal-Bench, Sol→Terra égalait Sol sur la tâche longue `extract-moves-from-video` (78 requêtes, une sur quatre servie par Sol) et tombait à 1/6 sur la courte (section plus bas). SWE-bench confirme le second cas : sur des sessions de 4 à 20 requêtes, le correctif s'écrit pendant les tours délégués.

Bras `sol-terra` : profil `omr/quality` avec le décideur s1d1, `tool_delegation` 2, Codex CLI 0.167.0, moteur OMR Desktop sur la VM, abonnement ChatGPT. 2 essais par tâche, une tâche à la fois, images supprimées après chaque tâche, de 00:16 à 01:04 UTC. Les essais Sol seul sont ceux du 24/11 (même moteur, après le correctif de cache, aucune exception). Coûts Langfuse aux prix API : `omr-swev-sol-terra` (175 requêtes, toutes présentes ; la requête au flux coupé n'a pas de tokens) et `omr-swev-sol`. Quota hebdomadaire Codex : 27 % avant et après ce banc. Les essais Sol du 24/11 faisaient partie d'un banc de 450 essais (20 % → 26 %) ; leur part n'est pas isolable. Détail par essai : [`results/swebench/2026-11-25__sol-terra-delegation`](../results/swebench/2026-11-25__sol-terra-delegation/). Lancement : `swebench.py drive RUNS --arms sol-terra --tasks <les 8 tâches avec leur niveau>`, puis `swebench.py delegation RUNS OUT.json`.

## SWE-bench Verified par niveau de difficulté : Luna, Terra et Sol (23-24/11)

**Sur les tâches courtes, Terra résout autant que Sol pour un tiers du prix, et Luna suffit souvent pour un cinquième de celui de Terra. Sur les longues, Sol est le seul à tenir.** Sur les tâches de 1 à 4 h, Sol en résout 67 % contre 52 % pour Terra et 14 % pour Luna. Le niveau de difficulté d'une tâche indique donc le bon modèle, ce que Terminal-Bench ne montrait pas (Terra y égalait Sol). Ce banc remplace le tri Luna sur Terminal-Bench, qui reste une source secondaire.

75 tâches de SWE-bench Verified, tirées avec la graine 20261118 selon l'estimation de durée humaine du jeu de données (champ `difficulty`) : 15 de moins de 15 min, 15 de 15 min à 1 h, toutes les 42 de 1 à 4 h et les 3 de plus de 4 h. Liste dans `tools/savings/swebench-tiers.txt`. Chaque bras fait 2 essais par tâche, une tâche à la fois, avec Codex 0.167.0 via le moteur OMR Desktop (cache corrigé) sur l'abonnement ChatGPT. Les verdicts viennent des vérificateurs Harbor. Les coûts sont lus dans Langfuse aux prix API (environnements `omr-swev-luna`, `omr-swev-terra`, `omr-swev-sol`) ; tous les reçus y sont.

| Niveau (tâches) | Luna `low` : résolus · coût moyen | Terra `medium` | Sol, effort par défaut |
|---|---|---|---|
| moins de 15 min (15) | 22/30 · 0,003 $ | **26/30 · 0,018 $** | 26/30 · 0,056 $ |
| 15 min à 1 h (15) | 18/30 · 0,005 $ | 23/30 · 0,024 $ | **28/30 · 0,066 $** |
| 1 à 4 h (42) | 12/84 · 0,006 $ | 44/84 · 0,035 $ | **56/84 · 0,114 $** |
| plus de 4 h (3) | 1/6 · 0,007 $ | 0/6 · 0,040 $ | **2/6 · 0,144 $** |
| Total (75) | 53/150 · 0,80 $ | 93/150 · 4,39 $ | 112/150 · 14,15 $ |

Coût moyen par essai ; la ligne Total donne le coût cumulé des 150 essais. Quota hebdomadaire Codex : 20 % au début (23/11 09:40 UTC), 26 % à la fin (24/11 11:07 UTC). D'autres runs Terminal-Bench partageaient l'abonnement : les 6 points sont un maximum pour ce banc.

**Luna suffit (réussie 2 fois sur 2) sur 21 tâches** : 11 de moins de 15 min, 7 de 15 min à 1 h, 3 de 1 à 4 h (`tools/savings/swebench-luna-enough.txt`).
**Sol est indispensable (Sol 2/2, Terra 0/2) sur 8 tâches** : 5 de 1 à 4 h, 2 de 15 min à 1 h et 1 de plus de 4 h (`tools/savings/swebench-sol-only.txt`). Sol y coûte entre 0,05 et 0,29 $ par essai.
Un routage par niveau, Terra sous 15 min et Sol au-delà, résout autant que Sol seul (112/150) pour 13,0 $ au lieu de 14,15 $. Luna sous 15 min ferait perdre 4 essais sur 30 pour 0,45 $ d'économie.

Détail par essai (heure de début, coût, requêtes, part du cache Codex) : [`results/swebench/2026-11-23__tiers`](../results/swebench/2026-11-23__tiers/). Le cache lu par Codex a une médiane de 85 à 89 % selon le bras, au minimum 41 %. Lancement : `swebench.py select`, `swebench.py drive` (une tâche à la fois, images supprimées après chaque tâche), puis `swebench.py report`.
Quatre essais se terminent sur une exception et comptent comme non résolus. Sur Luna `django-15128`, la correction fait boucler les tests jusqu'au délai du vérificateur (50 min). Les trois autres sont des sessions Codex arrêtées par un flux coupé, une par bras : Luna `django-14007`, Terra `pylint-4551`, Sol `pytest-5787`. Les essais dont l'image n'a pas pu être téléchargée (délai DNS, 24/11 vers 07:30) ou que l'on a arrêtés de l'extérieur ont été rejoués.

## Délégation des tours d'outil : Sol→Terra, Sol→Luna (23/11)

**La délégation n'est pas activée par défaut.** Sur la tâche longue, Sol→Terra résout comme Sol pour deux fois moins cher. Sur la tâche courte, Terra rend une réponse fausse après 6 à 9 requêtes, là où Sol continue de chercher : Sol seul résout 6 fois sur 6, Sol→Terra 1 fois sur 6. Sol→Luna ne résout rien, et s'arrête parfois après 4 requêtes.

| Tâche | Sol seul | Sol→Terra `medium` | Sol→Luna `low` |
|---|---|---|---|
| `extract-moves-from-video`, 2 séries | 2/2, 0,67 $ et 0,65 $ (98 et 85 req.) | 2/2, 0,34 $ et 0,32 $ (78 req. chacune, dont 21 et 23 sur Sol) | 0/2, 0,07 $ et 0,004 $ (23 et 4 req.) |
| `path-tracing-reverse`, 6 séries (Luna : 2) | 6/6, 0,12 à 0,19 $ (10 à 15 req.) | 1/6, 0,03 à 0,10 $ (6 à 18 req., dont 1 à 5 sur Sol) | 0/2, 0,12 $ et 0,06 $ (27 et 21 req.) |

Le seul essai Sol→Terra résolu sur `path-tracing-reverse` est aussi celui où Sol a repris la main le plus souvent (5 requêtes sur 18, après des échecs d'outil). Sur la tâche longue, la session revient à Sol après chaque échec d'outil : 21 à 23 requêtes sur 78, à peu près une sur quatre.

Mesure faite après le correctif de cache (`4bc7fea`). Moteur OMR Desktop sur la VM, profil `omr/quality` avec le décideur s1d1, qui choisit Sol pour ces tâches ; bras `tbench.py run sol|sol-terra|sol-luna` (`tool_delegation` 2 ou 1), Codex CLI 0.167.0, 13:18 à 14:09 UTC. Tâches : `tools/savings/tbench-sol-only.txt`, les deux que seul Sol résout (section suivante). Toutes les requêtes sont tarifées dans Langfuse (`omr-tbench-deleg-sol|sol-terra|sol-luna`, une requête Sol sans compte de tokens). Aucun échec d'infrastructure. Quota hebdomadaire : de 21 % à 22 %. Détail par essai : [`results/terminal-bench/2026-11-23__tool-delegation`](../results/terminal-bench/2026-11-23__tool-delegation/).

## Terminal-Bench 2.0 : les tâches que seul `gpt-6.1-sol` résout (23/11)

**Sur les 30 tâches difficiles, seules 2 sont résolues par Sol à chaque fois et jamais par Terra : `extract-moves-from-video` et `path-tracing-reverse`.** C'est trop peu pour un jeu « Sol indispensable » (8 tâches visées) ; la suite est estimée plus bas sur SWE-bench Pro, sans l'avoir lancée. Liste : `tools/savings/tbench-sol-only.txt`.

| Tâche | Sol série 1 | Sol série 2 | Terra `medium` série 1 | Terra `medium` série 2 |
|---|---|---|---|---|
| `extract-moves-from-video` | résolue au rejeu, 3,87 $ (103 req.) | résolue, 2,94 $ (91) | échouée, 0,25 $ (79) | échouée au rejeu, 0,28 $ (70) |
| `path-tracing-reverse` | résolue, 0,79 $ (16) | résolue, 0,57 $ (12) | échouée, 0,06 $ (7) | échouée, 0,05 $ (10) |

Le reste des 30 tâches, après rejeu : 13 résolues par les deux modèles aux deux séries, 6 par aucun. Les 9 autres se partagent sans écart net (séries résolues sur 2) : `regex-chess` (Sol 2, Terra 1), `protein-assembly` et `video-processing` (Sol 1, Terra 0), `dna-assembly`, `polyglot-rust-c` et `sparql-university` (1 et 1), `bn-fit-modify` (Sol 1, Terra 2), `make-mips-interpreter` et `torch-pipeline-parallelism` (Sol 0, Terra 1). Au total, Sol résout 20 puis 18 tâches, Terra 18 puis 16.

**Coûts d'avant le correctif de cache.** Ces essais ont tourné avant `4bc7fea` (session Codex relayée par le moteur) : Sol ne lisait qu'environ 30 % de son contexte depuis le cache. Les dollars ci-dessous servent au tri réussite/échec ; ils ne se comparent pas aux mesures faites après le 23/11 vers 12:30.

| | Série 1 | Série 2 | Rejeux |
|---|---|---|---|
| `gpt-6.1-sol` | 19,13 $ (677 req.) | 19,10 $ (711) | 3,98 $ (117) |
| `gpt-6.1-terra` `medium` | 2,81 $ (695) | 2,47 $ (592) | 0,39 $ (101) |

**Échecs d'infrastructure.** 22 essais sur 120 finissent sur une coupure : 10 flux coupés par l'amont (« stream disconnected before completion », reçu `request_failed`) et 12 vérificateurs hors délai (900 s), dont les 8 essais `torch-*`, dont le vérificateur télécharge `torch==2.7.0`. Les 12 essais dont le verdict pouvait changer ont été rejoués une fois, avec un délai de vérificateur triplé (`--verifier-timeout-multiplier 3`) ; 10 sont allés jusqu'au bout. Ils ont départagé `extract-moves-from-video` (Sol résout, Terra échoue), `model-extraction-relu-logits` (Terra résout aux deux rejeux) et les deux tâches `torch-*` (Sol les échoue à la série 2). Les autres échecs d'infrastructure n'ont pas été rejoués : Terra avait déjà résolu la tâche à une série, ou Sol l'avait vraiment échouée. Les deux derniers rejeux de Sol (`torch-*`, série 1) ont été arrêtés une fois le verdict acquis. Vers 10:00 UTC, l'hôte a manqué de mémoire ; les deux requêtes en cours (Sol et Terra, série 1) ont expiré après 663 s.

Lancement : `tbench.py run sol|terra STATE JOBS --tasks tools/savings/tbench-hard.txt --series 1|2 -n 2`, les quatre séries en parallèle de 08:20 à 12:32 UTC, puis les rejeux (`--tasks` limité aux essais à rejouer, `-n 1`) jusqu'à 12:54. Les 30 tâches sont toutes les tâches difficiles qui tiennent sur la VM. Essai médian : 10 min pour Sol, 7 min pour Terra. Langfuse : `omr-tbench-hard-sol|terra` et `omr-tbench-hard-replay-sol|terra`, toutes les requêtes tarifées. Quota hebdomadaire : de 19 % à 21 %, partagé avec la mesure Luna qui tournait en même temps. Détail par essai : [`results/terminal-bench/2026-11-23__hard-sol-terra`](../results/terminal-bench/2026-11-23__hard-sol-terra/) (rejeux compris) ; tri final par `tbench_sol_only.py`.

### Estimation SWE-bench Pro (non lancé)

- **Jeu** : `swebenchpro@1.0` dans le registre Harbor, 731 tâches en Python, JS/TS et Go. Une image Docker par tâche (`jefzda/sweap-images`) : 0,5 à 5,4 Go compressés, médiane 0,95 Go sur 100 images. Avec 140 Go libres sur le disque de Docker, il faut télécharger puis supprimer l'image de chaque tâche, comme `swebench.py` le fait déjà.
- **Taille** : avec 2 tâches « Sol seul » sur 30, comme ici, il en faut environ 120 pour en trouver 8. Plan en deux temps : Sol une fois sur 120 tâches, Terra une fois sur celles que Sol résout, puis une deuxième série des deux modèles sur les tâches restantes. Cela fait environ 220 essais, dont 140 pour Sol.
- **Durée** : avec 10 à 15 min par essai et 2 essais à la fois, comptez environ 26 h de calcul, plus le téléchargement d'environ 120 Go d'images.
- **Quota** : ici, 64 essais Sol et 67 essais Terra ont pris au plus 2 points de quota hebdomadaire. 140 essais Sol en prendraient au plus 4 à 5 avant le correctif de cache, probablement moins après.
- La mesure SWE-bench Verified par niveau de difficulté, plus haut, liste déjà les tâches que Sol résout aux deux essais et Terra à aucun. Lisez ce résultat avant de lancer SWE-bench Pro.

## Terminal-Bench 2.0 : les tâches que `gpt-6-luna` résout seul (23/11)

**`gpt-6-luna` en effort `low` résout 10 tâches de Terminal-Bench à chaque fois, pour quelques millièmes de dollar.** Sur les 50 tâches faciles et moyennes, il en résout 17 puis 13 sur deux séries, pour 0,40 $ par série. Les 10 tâches résolues aux deux séries forment le jeu « Luna suffit » (`tools/savings/tbench-luna-enough.txt`). Avec les tâches « Sol seul » de la mesure voisine, elles donnent à chaque niveau de l'échelle un vrai rôle.

| Tâche | Luna série 1 | Luna série 2 | Terra `medium`, 20/11 |
|---|---|---|---|
| `build-pmars` | 0,011 $ (13 req.) | 0,021 $ (23) | résolue, 0,081 $ (22) |
| `code-from-image` | 0,001 $ (6) | 0,001 $ (5) | non jouée |
| `constraints-scheduling` | 0,003 $ (5) | 0,003 $ (5) | résolue, 0,010 $ (3) |
| `crack-7z-hash` | 0,008 $ (19) | 0,009 $ (21) | non jouée |
| `extract-elf` | 0,002 $ (5) | 0,002 $ (5) | **échouée**, 0,021 $ (4) |
| `fix-git` (facile) | 0,003 $ (8) | 0,007 $ (10) | résolue, 0,020 $ (7) |
| `git-leak-recovery` | 0,001 $ (5) | 0,001 $ (5) | résolue, 0,013 $ (5) |
| `headless-terminal` | 0,003 $ (7) | 0,007 $ (10) | non jouée |
| `multi-source-data-merger` | 0,002 $ (4) | 0,003 $ (6) | résolue, 0,014 $ (4) |
| `openssl-selfsigned-cert` | 0,003 $ (7) | 0,002 $ (5) | résolue, 0,013 $ (4) |
| **Total des 10** | **0,036 $** | **0,056 $** | |

Sur les 7 tâches de ce jeu que Terra avait jouées le 20/11, Luna coûte plus de 5 fois moins (0,031 $ en moyenne sur les deux séries, contre 0,173 $) et en résout une de plus (`extract-elf`). Terra n'a pas été rejoué sur les 3 autres : la comparaison Luna / Terra / Sol se fait désormais sur SWE-bench Verified (décision du 23/11).

**Ailleurs, Luna ne suffit pas.** Sur les 23 tâches communes avec la série Terra du 20/11, Luna en résout 10 puis 7, contre 17 pour Terra. 7 tâches ne sont résolues qu'à une série sur deux (`cobol-modernization`, `large-scale-text-editing`, `log-summary-date-ranges`, `mailman`, `nginx-request-logging`, `prove-plus-comm`, `vulnerable-secret`) : Luna y réussit par chance, pas de façon fiable.

**Échecs d'infrastructure, non rejoués.** 19 essais sur 100 finissent sur une exception, toutes deux séries confondues : 7 démarrages d'environnement trop longs (`hf-model-inference`, `mteb-retrieve` et `pytorch-model-recovery` aux deux séries, `modernize-scientific-stack` à une), 8 vérificateurs hors délai et 4 agents hors délai (`caffe-cifar-10`, `mailman`). La VM était chargée (charge de 40 à 65 pour 8 cœurs, deux autres mesures en parallèle). Trois tâches pourraient rejoindre le jeu après un nouvel essai : `merge-diff-arc-agi-task`, `modernize-scientific-stack` et `sqlite-with-gcov`, résolues à une série et coupées par l'infrastructure à l'autre. Elles n'ont pas été rejouées.

Lancement : `tbench.py run luna STATE JOBS --tasks tools/savings/tbench-basic.txt --series 1|2 -n 2`, les deux séries en parallèle, de 08:29 à 12:10 UTC. Les 50 tâches de `tbench-basic.txt` sont toutes les tâches faciles (4) et moyennes (46) qui tiennent sur la VM (4 Go de mémoire au plus, 30 min d'agent au plus). Coûts : Langfuse `omr-tbench-luna-luna`, 1 117 requêtes, toutes servies par Luna `low`. 61 d'entre elles (5 %, 30 et 31 par série) sont revenues de l'amont sans compteur de tokens : Langfuse ne peut pas les tarifer et les coûts ci-dessus les omettent (4 au plus sur une tâche ; Terra n'en avait qu'une sur 391 le 20/11). Quota hebdomadaire : de 19 % à 21 %, mais la mesure « Sol seul » (Sol et Terra sur les 30 tâches difficiles) tournait en même temps ; la part de Luna seule n'est pas mesurable. Détail par tâche : [`results/terminal-bench/2026-11-23__luna-basic`](../results/terminal-bench/2026-11-23__luna-basic/).

## Terminal-Bench 2.0 avec le nouvel OMR (20/11, avant Desktop 0.3.5)

**Le nouvel OMR ne fait pas mieux que `gpt-6.1-terra` en effort `medium` fixe.** Avec l'effort du harnais, il résout 1 tâche de plus (24 contre 23/30, `extract-elf`) pour 20 % de plus. Avec l'effort choisi par le décideur, il en résout 1 de moins (22/30) pour 18 % de plus. Une tâche d'écart reste dans le bruit d'une série.
Le décideur choisit toujours les mêmes modèles : Terra partout, Sol sur `fix-code-vulnerability` et `nginx-request-logging`. En mode décideur, il envoie `low` sur 7 tâches et `high` sur ces deux tâches Sol, sans faire baisser le coût (`financial-document-processor` coûte 0,19 $ en `low` contre 0,06 $ en `medium`).
Sol et Terra ont été relancés le 20/11 sur les mêmes 30 tâches (graine 20261118). Sol et Terra y gagnent 5 tâches chacun par rapport au 18/11, avec les mêmes Codex 0.167.0, Harbor 0.26.0 et vérificateurs, car il y a moins de flux coupés et aucun dépassement du vérificateur. Comparez donc seulement les lignes d'une même date.
Erreur OMR lors de cette mesure (ancien délai de 120 s ; la passerelle utilise désormais 300 s d'inactivité par défaut) : sur `build-pmars` (bras décideur), OMR coupe la requête à 120 s sans premier octet de l'amont et répond 504 (reçu `262b7118`, `timeout`, `request_failed`) ; Codex s'arrête. La même coupure à 120 s touche Sol sur `adaptive-rejection-sampler` (reçu `386fd210`). `vulnerable-secret` échoue dans les quatre bras, les deux jours (flux coupé par l'amont après 8 s).
Le quota hebdomadaire passe de 6 % à 7 % pour les quatre séries et l'essai de 2 tâches. Lancement : `tbench.py run omr-harness|omr-decider|terra|sol`, 2 tâches à la fois par bras. Détail par tâche, reçus en échec et efforts transmis : [`results/terminal-bench/2026-11-20__omr-deciders`](../results/terminal-bench/2026-11-20__omr-deciders/).

| | Résolues / 30 | Coût Langfuse | Requêtes | Modèles servis (effort reçu par l'amont) |
|---|---|---|---|---|
| `gpt-6.1-sol` seul, 20/11 (18/11) | 22 (17) | 6,88 $ (10,79 $) | 349 | Sol `medium` 100 % |
| `gpt-6.1-terra` `medium` fixe, 20/11 (18/11) | 23 (18) | **1,70 $** (2,57 $) | 391 | Terra `medium` 100 % |
| Ancien OMR `omr/economy`, 18/11 | 16 | 3,07 $ | 556 | Terra `medium` 517, Sol `medium` 38 |
| OMR `omr/economy`, effort du harnais, 20/11 | **24** | 2,05 $ | 396 | Terra 370, Sol 26 (Codex n'envoie pas d'effort : `medium` par défaut) |
| OMR `omr/economy`, effort du décideur, 20/11 | 22 | 2,01 $ | 353 | Terra `medium` 269, Terra `low` 61, Sol `high` 23 |
| OMR `omr/economy`, décideur Jev (`jev-1.13.0`) au lieu de s1d1, 20/11 | 21 | 7,59 $ | 359 | Sol `medium` 100 % |
| Même chose, question Jev qui nomme les modèles candidats, 21/11 | 23 | 1,63 $ | 417 | Terra `medium` 100 % |
| OMR `omr/economy`, décideur Imajev (`imajev-4b`, GPU de la tour), même question, 21/11 | 18 | 1,27 $ | 337 | Terra `medium` 332, 5 refusées (abstention) |

**Jev comme décideur : 30 tâches sur 30 envoyées à Sol.** Jev ne répond que `direct` ou `reasoning` ; OMR traduit `reasoning` par Sol et ne peut donc jamais choisir Terra. Il a classé chaque tâche Terminal-Bench en `reasoning`. Résultat : le prix de Sol seul (+10 %, dans le bruit), une tâche de moins que Sol et deux de moins que Terra fixe. Décision Jev : 0,3 s en moyenne, environ 640 tokens d'entrée par tâche, facturés par TypeSafe en plus du coût ci-dessus. 2 requêtes ont échoué côté amont (`model-extraction-relu-logits`, `vulnerable-secret`). Lancement : `tbench.py run omr-jev` (clé `TYPESAFE_API_KEY`), Langfuse `omr-tbench-omr-jev`.

**Avec une question qui nomme les modèles, Jev choisit Terra partout.** Depuis `5b262ec`, Jev reçoit la même question qu'Imajev : un critère par niveau, avec les modèles candidats de ce niveau et une phrase sur leur usage. Il a choisi Terra sur les 30 tâches et en résout 23, exactement les mêmes que Terra `medium` fixe, pour 1,63 $ contre 1,70 $ (écart dans le bruit). Il se comporte donc comme le bon modèle fixe, sans rien gagner de plus : il n'a envoyé aucune tâche à Luna ni à Sol. Série 2 de `omr-jev`, Langfuse `omr-tbench-omr-jev-q`.

**Imajev choisit aussi Terra, mais s'abstient sur 5 décisions sur 32.** Chaque abstention est un refus de routage (`invalid_decision`), sans repli : Codex s'arrête. Trois tâches meurent ainsi dès la première requête (`chess-best-move`, `constraints-scheduling`, `path-tracing`), toutes résolues par Terra fixe. D'où 18/30 et un coût plus bas, qui vient des tâches abandonnées, pas d'un meilleur routage. Décision : 5,1 s en moyenne sur la RTX 5070 Ti (chargement à froid inclus). Lancement : `tbench.py run omr-imajev`, Langfuse `omr-tbench-omr-imajev` ; les 5 reçus refusés n'ont pas de modèle et ne sont pas dans Langfuse.

## Terminal-Bench 2.0 : `gpt-6.1-sol`, `gpt-6.1-terra` fixe ou OMR (18/11)

**Conclusion : sur Terminal-Bench, OMR ne fait pas mieux qu'un bon modèle fixe.** `gpt-6.1-terra` en effort `medium` résout autant de tâches que `gpt-6.1-sol` pour un quart du prix. OMR (`omr/economy`, décideur s1d1) envoie 93 % de ses requêtes à ce même Terra `medium` : il coûte 19 % de plus que le témoin et résout 2 tâches de moins (dont une qu'OMR refuse lui-même, voir plus bas), un écart qui reste dans le bruit d'une seule série de 30 tâches. Le gain par rapport à Sol tient au choix de Terra, pas au routage requête par requête.

30 tâches tirées au hasard parmi les 89 de Terminal-Bench 2.0 (graine 20261118, liste dans `tools/savings/tbench-tasks.txt` : 1 facile, 22 moyennes, 7 difficiles). Score = vérificateurs officiels du harnais Harbor. Une série par bras, les trois bras en parallèle, 2 tâches à la fois par bras. Coûts lus dans Langfuse (environnements `omr-tbench-sol`, `omr-tbench-terra`, `omr-tbench-omr`), aux prix API du tableau ci-dessous.

| | Résolues / 30 | Coût Langfuse | Requêtes | Modèles servis |
|---|---|---|---|---|
| `gpt-6.1-sol` seul (effort par défaut : `medium`) | 17 | 10,79 $ | 489 | Sol 100 % |
| `gpt-6.1-terra`, effort `medium` fixe (témoin) | **18** | **2,57 $** | 544 | Terra 100 % |
| OMR, `omr/economy` sur l'échelle Luna / Terra / Sol | 16 | 3,07 $ | 556 | Terra `medium` 517, Sol 38, Luna 0 |

Par difficulté (résolues) : Sol 1 facile + 10 moyennes + 6 difficiles ; Terra 1 + 12 + 5 ; OMR 1 + 11 + 4.

**Tâches difficiles.** OMR n'a choisi Sol que sur une tâche difficile, `fix-code-vulnerability` (14 requêtes, résolue, 0,36 $ contre 0,08 $ pour Terra seul, qui la résout aussi). Son autre passage par Sol, `nginx-request-logging` (moyenne, 24 requêtes), est aussi résolu par Terra seul, 3 fois moins cher. Sur les 7 difficiles, Sol seul en résout 6 ; ses deux succès de plus que OMR viennent d'un flux coupé (`model-extraction-relu-logits`, voir plus bas) et d'un refus d'OMR : sur `llm-inference-batching-scheduler`, le profil `omr/economy` refuse le premier tour (`current_turn_over_budget`, tour plus long que le budget déclaré pour les routes de l'échelle), alors que Sol et Terra en direct l'acceptent et le résolvent. Le décideur ne choisit jamais Luna sur ces tâches, et une fois le modèle choisi, les appels d'outil restent dessus : c'est l'essentiel des requêtes d'une session Codex.

**Échecs qui ne mesurent pas le modèle.** Sur 90 essais, 22 se terminent sur une exception ; 21 restent non résolus (Sol avait déjà résolu `model-extraction-relu-logits` quand son flux s'est coupé). Trois sont de vrais échecs : `build-pmars` dépasse le temps alloué à l'agent avec Terra et avec OMR, et le refus `current_turn_over_budget` d'OMR ci-dessus. Les 19 autres :
- Codex abandonne la session quand un flux se coupe (« stream closed before response.completed ») ou qu'OMR rejette une requête sans motif dans le reçu : 11 essais (Sol 5, Terra 2, OMR 4). `financial-document-processor` s'arrête ainsi dans les trois bras, à sa dixième requête (`invalid_request` en quelques millisecondes, avant le choix de la route).
- Le vérificateur dépasse sa limite (900 s) en installant ses dépendances : 7 essais (Sol 1, Terra 4, OMR 2).
- L'API répond « surchargée » : 1 essai (Sol).

Ces pannes touchent les trois bras à peu près autant (Sol 7, Terra 6, OMR 6) ; elles ajoutent du bruit sans favoriser un bras.

**Les deux refus d'OMR sont corrigés.** `financial-document-processor` : à sa dixième requête, Codex joint les images lues par `view_image` (base64), le corps dépasse le plafond de 1 000 000 octets de la passerelle et le reçu ne disait que `request_failed`. Le plafond passe à 32 Mio ; au-delà, le reçu et la réponse donnent `request_too_large`, et toute réponse d'erreur porte désormais son code. `llm-inference-batching-scheduler` : le budget en cause n'était pas celui des routes mais celui de l'extrait envoyé au décideur (4096 octets) ; la consigne de la tâche (4,8 Ko) le dépassait. Le dernier tour trop long est maintenant raccourci pour le décideur (début et fin de chaque texte, images remplacées), et le classifieur s1d1 tronque à 1024 tokens comme sa baseline au lieu de refuser ; le modèle qui répond reçoit toujours la requête entière. Vérifié par `tbench.py` le 18/11 : `financial-document-processor` résolue en Terra fixe et en OMR (11 images dans le fil, aucune requête refusée), `llm-inference-batching-scheduler` résolue en OMR (décideur niveau 2 → Terra `medium`, 8 requêtes, aucune refusée).

### Méthode

`tools/savings/tbench.py select` tire la liste ; `tbench.py run sol|terra|omr STATE_DIR JOBS_DIR --dataset DIR --tasks LIST -n 2` lance le moteur Desktop sans interface (comme `run.py`) puis `harbor run` avec l'agent Codex de Harbor (`tbench_agent.py`). OMR reste en loopback sur l'hôte : chaque conteneur reçoit en lecture seule un socket Unix relié à OMR, plus le binaire Codex 0.167.0 de l'hôte ; seule la clé d'exécution du moteur entre dans le conteneur, jamais la connexion à l'abonnement. Les vérificateurs téléchargent `uv` et Python depuis GitHub, très lent sur cette VM : `release_cache.py` sert les mêmes fichiers une fois téléchargés, via les variables de miroir de `uv`. `tbench_report.py RUNS OUT.json` relie chaque requête à son essai (session OMR = empreinte du fil Codex) et additionne les coûts Langfuse ; résultat détaillé par tâche dans [`results/terminal-bench/2026-11-18__sol-terra-omr`](../results/terminal-bench/2026-11-18__sol-terra-omr/). Quota d'abonnement : 2 % → 3 % de la fenêtre hebdomadaire pour les trois bras. Pas de deuxième série : une série dure deux heures et ne changerait pas la conclusion, puisque le bras OMR sert Terra `medium` à 93 %.

## Sessions réelles Mac : `gpt-6.1-sol` seul ou l'échelle OMR

Même comparaison que la section suivante, mais sur **11 vraies demandes de développement** reprises de sessions Codex sur Mac (premier message de chaque session), et exécutée sur le Mac. 7 demandes de modification de code, 4 questions techniques. Chaque demande est rejouée dans une copie jetable de son dépôt au commit d'origine ; jamais dans les dépôts réels. Les demandes, chemins et contenus restent sur le Mac : ce dépôt, Langfuse et le fichier de résultats ne contiennent que des identifiants `r01`–`r11`, compteurs, modèles, coûts et verdicts.

**2 séries par bras**, bras en parallèle, Codex CLI 0.166.0, moteur OMR Desktop `cf70917` sans interface. Coûts Langfuse (environnements `omr-mac-real-sol` et `omr-mac-real-ladder`), aux mêmes prix API que plus bas.

| | Résolues sur 11 (série 1, 2) | Série 1 | Série 2 | **Moyenne** |
|---|---|---|---|---|
| `gpt-6.1-sol` seul (effort `medium`) | 10, 9 | 2,7710 $ (88 requêtes) | 2,3626 $ (85) | **2,5668 $** |
| OMR `omr/economy`, échelle Luna / Terra / Sol | 10, 10 | 0,5645 $ (77) | 0,4783 $ (68) | **0,5214 $** |
| Même chose, échecs refaits au coût du bras Sol | 10, 10 | 0,5788 $ | 0,5027 $ | **0,5408 $** |
| Mêmes tokens qu'OMR, au prix de `gpt-6.1-sol` (estimation Langfuse) | — | 1,3707 $ | 1,0551 $ | 1,2129 $ |

**Le chiffre : 0,54 $ au lieu de 2,57 $ par série pour ces 11 demandes, soit 79 % de moins, sans perte de qualité mesurée.** C'est le même ordre que sur les tâches écrites pour le test (−80 %). L'écart entre les deux séries de Sol (±8 %) est loin de l'écart entre les bras.

- Prix : aux tarifs de Sol, les tokens d'OMR auraient coûté 1,21 $ ; les modèles moins chers expliquent 0,69 $ de l'économie. Le reste (1,35 $) vient de moins de tokens : 1,29 à 1,55 M par série pour OMR contre 1,92 à 2,12 M pour Sol.
- Modifications de code : 2,27 $ → 0,47 $ en moyenne par série. Questions : 0,29 $ → 0,06 $.
- Répartition : `gpt-6-luna` (`low`) pour une même petite modification de code aux deux séries (9 et 6 requêtes), `gpt-6.1-terra` (`medium`) pour tout le reste, questions comprises. **`gpt-6.1-sol` n'a jamais été choisi**, même sur les modifications de code qui coûtent le plus cher à Sol (jusqu'à 1,09 $ pour une seule demande).
- Quota d'abonnement (`x-codex-primary-used-percent`, 7 jours) : 1 % avant, 2 % après les quatre séries. Toujours trop grossier pour départager les bras.

### Juges

Écrits avant le premier run, un par demande. Les 5 demandes de code sur un dépôt avec tests ont un `check.sh` : tests du dépôt verts, plus une condition propre à la demande (le fichier attendu est modifié). Les 6 autres sont jugées à la main sur la sortie conservée (diff et dernier message) : comportement demandé vérifié en l'exécutant quand c'est possible, réponse qui cite le bon composant sans rien inventer.

Échecs : une question sur le choix d'une librairie, ratée par les deux bras aux deux séries. Elle supposait le contexte d'un dépôt absent du Mac ; sans lui, les deux modèles ont répondu pour un autre langage. Non jugeable en pratique, comptée en échec par le critère écrit. Sol a aussi raté une modification de code en série 2 : il a posé deux questions au lieu de coder.

Limites : 11 demandes et 2 séries, c'est peu ; une seule demande de chaque type pour plusieurs catégories. Les demandes viennent surtout de deux dépôts. Une demande d'audit a été traitée partiellement par les deux bras (un point corrigé, informations manquantes demandées) : le juge automatique l'a acceptée. Les prix sont ceux de l'API ; sur l'abonnement, pas de frais par requête.

Détail par demande et par série (identifiants seulement) : [`results/real-requests/2026-11-18__mac`](../results/real-requests/2026-11-18__mac/). Méthode : `tools/savings/run.py default|ladder … --task-dir DIR --keep DIR` lit des demandes rangées hors du dépôt (`prompt.txt`, `src/`, `check.sh` facultatif) ; sans `check.sh`, `passed` vaut `null` jusqu'au jugement manuel, et `summarize.py` ne compte ces demandes ni réussies ni ratées.

### Desktop Mac reconstruit (`cf70917`)

Sur le Mac : dépendances, tests et build du frontend, moteur gelé (PyInstaller), app `.app` (signature ad hoc) : tout passe. Suite racine `python3 -B -m unittest discover` avec le moteur gelé (`OMR_TEST_ENGINE`) : **439 tests OK, 11 ignorés**, après correction d'un test qui échouait seulement sur macOS (`ci/windows_replay.verify_installed` refusait tout chemin dont un parent système est un lien, or `/var` → `/private/var` sur macOS ; seuls les liens à l'intérieur du dossier d'installation comptent désormais).

## `gpt-6.1-sol` partout, ou OMR qui descend vers `gpt-6.1-terra` / `gpt-6-luna`

Question : comparer « rester tout le temps sur `gpt-6.1-sol` » à « OMR choisit un modèle moins cher et l'effort quand c'est suffisant », uniquement avec les modèles de l'abonnement Codex. Pas de modèle local.

Jeu de **validation** (21–40, jamais utilisé pour régler le décideur), **2 séries par bras**, les deux bras en parallèle. Coûts lus dans Langfuse (environnements `omr-ladder-default` et `omr-ladder-ladder`), au prix API de chaque modèle :

| Modèle (Langfuse) | Entrée | Cache lu | Sortie ($ / million de tokens) |
|---|---|---|---|
| `gpt-6.1-sol` | 2,00 | 0,10 | 10,00 |
| `gpt-6.1-terra` | 1,00 | 0,05 | 5,00 |
| `gpt-6-luna` | 0,10 | 0,01 | 0,50 |

(`gpt-6-terra` n'existe pas : ni dans le catalogue Codex, ni dans Langfuse.)

| | Résolues (série 1, 2) | Série 1 | Série 2 | **Moyenne** |
|---|---|---|---|---|
| `gpt-6.1-sol` seul (effort par défaut : `medium`) | 20, 20 | 1,5929 $ (126 requêtes) | 1,2239 $ (127) | **1,4084 $** |
| OMR, profil `omr/economy` sur l'échelle Luna / Terra / Sol | 20, 20 | 0,2920 $ (111) | 0,2718 $ (105) | **0,2819 $** |
| Mêmes tokens qu'OMR, au prix de `gpt-6.1-sol` (estimation Langfuse) | — | 0,7936 $ | 0,6361 $ | 0,7149 $ |

**Le chiffre : 0,2819 $ au lieu de 1,4084 $ par série pour les 20 tâches, soit 79,98 % de moins, sans tâche ratée.** L'écart entre les deux séries de Sol (±13 %) est très loin de l'écart entre les bras.

D'où vient l'économie :

- Prix : aux tarifs de Sol, les tokens d'OMR auraient coûté 0,7149 $. Les modèles moins chers expliquent 0,4330 $ de l'économie.
- Tokens : le reste (0,6935 $) vient de moins de tokens d'entrée hors cache — 0,48 à 0,67 M par série pour Sol, 0,21 à 0,28 M pour OMR (80–85 % de l'entrée lue en cache contre 60–72 %). Ce taux de cache dépend du backend Codex ; il n'a pas été expliqué ni contrôlé.

Répartition (identique aux deux séries) : `24-reverse-flag` et `25-empty-title` → `gpt-6-luna` effort `low` (12 requêtes par série) ; les 18 autres → `gpt-6.1-terra` effort `medium`. Aucune tâche n'a atteint le niveau 3 : `gpt-6.1-sol` n'a jamais été choisi. Sur des tâches plus dures, il le serait.

Quota de l'abonnement : les en-têtes `x-codex-primary-used-percent` (fenêtre de 7 jours), lus avant chaque série et après la dernière, sont restés à **1 %** et `secondary` à 0 %. La résolution (un point de pourcentage) est trop grossière pour départager les bras ; la consommation de quota n'est donc pas mesurée.

Détail par tâche et par série : [`results/short-tasks/2026-11-18__sol-vs-ladder`](../results/short-tasks/2026-11-18__sol-vs-ladder/).

### Le profil « échelle »

`tools/savings/run.py ladder` déclare trois modèles sur la connexion « Codex · abonnement ChatGPT », en Responses avec outils :

| Niveau du décideur | Modèle | Effort | Prix déclaré (entrée / sortie) |
|---|---|---|---|
| 1 | `gpt-6-luna` | `low` | 0,10 / 0,50 |
| 2 | `gpt-6.1-terra` | `medium` | 1,00 / 5,00 |
| 3 | `gpt-6.1-sol` | par défaut | 2,00 / 10,00 |

Codex appelle `omr/economy` ; le décideur géré s1d1 donne le niveau requis (1 sous 0,2, 2 sous 0,625, 3 au-delà) et OMR prend le modèle le moins cher de ce niveau, avec son effort. Les appels d'outil restent sur le modèle choisi. Aucun code moteur n'a changé : l'effort par route et le choix par niveau existaient déjà. Le même réglage se fait dans Desktop (**Fournisseurs** → fiche du modèle → qualité, prix, effort).

### Pourquoi `gpt-6.1-sol` n'était qu'en Chat

Sur le Mac, la route `gpt-6.1-sol` avait été ajoutée depuis le catalogue de la connexion Codex, et l'interface déclarait tout modèle ajouté en Chat seulement, sans outils. Le moteur et le pont pi-ai acceptent Sol en Responses (vérifié sur la VM : deux requêtes `completed`, modèle observé `gpt-6.1-sol`). Correctif : sur une connexion d'abonnement Codex, un modèle ajouté est déclaré Responses avec outils (`desktop/src/components/model-catalogue.tsx`). Une route déjà enregistrée en Chat se corrige en cochant Responses sur sa fiche.

### Méthode

Comme la mesure précédente (ci-dessous), avec `run.py default --model gpt-6.1-sol` et `run.py ladder`, puis `summarize.py RUNS OUT.json --arms default,ladder --baseline gpt-6.1-sol --environment-prefix omr-ladder`. Le quota est lu par `tools/savings/quota.py` : une requête minimale à `chatgpt.com/backend-api/codex/responses` ; `summarize.py` ne garde que les en-têtes `x-codex-*-used-percent` et la fenêtre (ni solde de crédits, ni type d'offre). Le décideur s1d1 tourne dans le Python qui lance `run.py` : il lui faut `requirements-s1d1.txt` (un venv `uv` suffit). Exécution sur la VM Linux avec le moteur Desktop sans interface ; le Mac était hors ligne et l'application Mac n'a été ni reconstruite ni testée. Codex CLI 0.167.0.

## Mesure précédente : modèle local contre `gpt-6-luna`

#### Résultat

Jeu de **validation** : 20 petites tâches de code (`tools/savings/tasks/validation/`) jamais utilisées pour régler le décideur. **2 séries par bras.** Coûts lus dans Langfuse (`omr_langfuse.py report`), au prix API de `gpt-6-luna` (0,10 $ / 0,50 $ par million de tokens en entrée / sortie ; lecture du cache à 0,01 $).

| | Tâches résolues (série 1, série 2) | Coût Langfuse série 1 | Série 2 | **Moyenne** |
|---|---|---|---|---|
| Modèle par défaut seul (`gpt-6-luna`) | 20, 20 | 0,0627 $ (116 requêtes) | 0,0539 $ (121) | **0,0583 $** |
| Routage OMR (`omr/economy`) | 18, 18 | 0,0500 $ (106) | 0,0475 $ (119) | **0,0487 $** |
| Routage, tâches ratées refaites avec le modèle par défaut | 20, 20 | 0,0576 $ | 0,0566 $ | **0,0571 $** |

**Le chiffre : 0,0571 $ au lieu de 0,0583 $ par série pour les 20 tâches, soit 2 % de moins.** C'est moins que l'écart entre les deux séries du modèle par défaut seul (0,0627 $ et 0,0539 $, ±7,5 %) : sur ce jeu, l'économie n'est pas distinguable du bruit. Sans reprise, le routage coûte 16 % de moins mais laisse 2 tâches non résolues par série.

D'où viennent les échecs :

- Série 1 : `24-reverse-flag` et `25-empty-title`, envoyées au modèle local (score s1d1 < 0,2), ratées.
- Série 2 : les mêmes deux tâches au local, réussies cette fois ; `31-env-settings` et `37-single-flight` ratées par `gpt-6-luna` dans le bras routé (le bras « défaut » les a réussies aux deux séries).

Le décideur a donc envoyé 2 tâches sur 20 au local par série (2 réussites sur 4 essais) et 18 à l'abonnement.

Détail par tâche et par série : [`results/short-tasks/2026-11-18__local-vs-luna`](../results/short-tasks/2026-11-18__local-vs-luna/).

### Ce qui a changé dans le décideur

Mesure précédente (même jour, avant correction, sur les 20 tâches d'origine, une série) : défaut 20/20 pour 0,0681 $ ; routage 13/20 pour 0,0331 $, les 7 échecs envoyés au modèle local ; « −17 % » une fois ces 7 tâches refaites. Cette économie venait de tâches que le local ne savait pas faire.

Réglage, sur le jeu `tools/savings/tasks/tuning/` (les 20 tâches d'origine) seulement :

- Le modèle local seul (`run.py local --set tuning`, 2 séries) a résolu 1/20 puis 4/20 de ces tâches dans Codex. Il imprime souvent le correctif au lieu de l'appliquer avec les outils.
- Les scores s1d1 de ces 20 prompts vont de 0,211 (`04-cli-flag`, ratée par le local aux deux séries) à 0,729. Aucun seuil entre 0,211 et 0,375 ne sépare réussites et échecs du local.
- Levier retenu, le plus petit : le niveau 1 (modèle local) s'arrête sous **0,2** au lieu de 0,375 (`desktop_managed.decode_quality`). Les salutations et questions courtes (≈ 0,01–0,19) restent au local ; toutes les tâches de code du jeu de réglage vont à l'abonnement.
- Test : `test_desktop_onboarding.ManagedModelTest.test_coding_tasks_of_the_tuning_set_do_not_go_to_the_small_local_model` (a échoué avec 0,375).

### Ce que ce chiffre n'est pas

- « Refaites avec le modèle par défaut » : le coût de reprise est celui des mêmes tâches dans la série « défaut » correspondante, pas une série de plus.
- 2 séries par bras : assez pour voir que l'écart entre séries (±7,5 %) dépasse l'économie (2 %), pas pour une marge d'erreur.
- Les prix sont ceux de l'API, pas une facture. Sur l'abonnement ChatGPT il n'y a pas de frais par requête. Le local est compté 0 $ (ni électricité, ni matériel).
- Les tâches sont petites (2 à 14 requêtes), écrites pour ce test avec un vérificateur automatique chacune ; ce ne sont pas des sessions réelles rejouées.
- Exécution sur la VM Linux avec le moteur Desktop sans interface (le Mac était hors ligne). L'application Mac n'a pas été reconstruite ni testée pour cette mesure.
- Sur des tâches de code agentiques, un modèle local de 4 milliards de paramètres apporte peu : l'économie possible se trouve dans les messages simples (questions, salutations), absents de ce jeu.

### Méthode

1. Tâches : `tools/savings/tasks/{tuning,validation}/NN-nom/` — `prompt.txt` (ce que l'utilisateur écrit), fichiers de départ, `check.sh` (échoue sur le départ, réussit sur une solution de référence ; les tests protégés sont vérifiés par somme SHA-256). `tuning/` (01–20) sert au réglage ; `validation/` (21–40) ne sert qu'à la mesure.
2. Exécution : `tools/savings/run.py ARM STATE RESULT.json --set validation` démarre un moteur OMR Desktop sans interface (`desktop_engine.Runtime`, passerelle `omr.handler`, pont pi-ai pour l'abonnement) et lance `codex exec` une fois par tâche dans une copie neuve. Après l'agent, `check.sh` d'origine est recopié puis exécuté : seul son verdict compte.
   - `default` : une seule connexion, `gpt-6-luna` sur l'abonnement ChatGPT.
   - `routed` : `model = "omr/economy"`, décideur géré s1d1, deux modèles — `omr-hermes-qwen3-4b:ctx8192` (tour, Ollama, qualité 1, 0 $) et `gpt-6-luna` (abonnement, qualité 3). Voir `docs/codex-desktop.md`.
   - `local` : le modèle local seul (gratuit), pour savoir ce qu'il sait faire.
   - Les bras `default` et `routed` tournent en parallèle, chaque bras enchaîne ses séries ; mêmes versions (Codex CLI 0.167.0).
3. Coût : les reçus de chaque série sont exportés (`omr_langfuse.py export --environment omr-savings-default|omr-savings-routed`), puis `omr_langfuse.py report --baseline-model gpt-6-luna` sur la fenêtre de temps de la série (et de chaque tâche). `tools/savings/summarize.py RUNS OUT.json` assemble le fichier de résultats à partir de `ARM-N.json` et `ARM-N/` ; il ne tarife aucun token.
4. Relancer : il faut Codex, `~/.codex/auth.json`, `requirements-s1d1.txt` et le pont pi-ai construit (`npm ci && npx bun build.mjs` dans `desktop/provider-runtime`).
