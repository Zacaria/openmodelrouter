# Format des résultats

Toutes les mesures d'OMR vivent dans `results/`, une ligne par essai, avec les mêmes champs partout. Index des campagnes : [`results/README.md`](../results/README.md). Analyse : [`docs/savings.md`](savings.md).

```
results/<benchmark>/<date>__<campagne>/
  campaign.json   ce qu'on a cherché, comment, et ce qu'il faut savoir avant de lire les chiffres
  trials.jsonl    une ligne JSON par essai (absent si la campagne n'existe qu'en agrégats)
```

`<date>` est le jour du premier essai compté, en UTC ; pour une campagne en agrégats, le jour de la mesure.

Contrôle, lancé aussi dans la CI : `python3 -B tools/results.py check`.

## Trois règles

1. **Une valeur inconnue vaut `null`**, jamais 0 ni une estimation. 0 veut dire « mesuré, et nul ».
2. **Aucun essai ne disparaît.** Un essai raté compte. Un essai hors comparaison reste, avec sa raison dans `excluded`.
3. **Rien de privé.** Ni texte de conversation, ni sortie d'outil, ni chemin de machine, ni identifiant de session ou de carte, ni nom de client. Les traces brutes restent hors de Git.

## `trials.jsonl`

Chaque ligne porte tous ces champs, dans cet ordre.

| Champ        | Type                   | Sens                                                                                                     |
| ------------ | ---------------------- | -------------------------------------------------------------------------------------------------------- |
| `id`         | texte                  | Unique dans la campagne : `<arm>/<task>/<series>`, suivi de `/<n>` pour un autre passage de la même case |
| `task`       | texte                  | Nom de la tâche dans le benchmark. Demandes privées : identifiant neutre (`r01`)                         |
| `group`      | texte ou `null`        | Difficulté ou type de la tâche                                                                           |
| `client`     | texte                  | Agent qui a fait le travail : `codex`, `claude-code`, `hermes`, `opencode`, `goose`, `aider`             |
| `arm`        | texte                  | Bras comparé ; décrit dans `campaign.json`                                                               |
| `series`     | entier                 | Numéro de la répétition, à partir de 1                                                                   |
| `started_at` | ISO 8601 UTC ou `null` | Début de l'essai                                                                                         |
| `solved`     | booléen ou `null`      | Verdict du vérificateur. `null` : jamais jugé                                                            |
| `error`      | texte ou `null`        | Exception ou panne pendant l'essai. Un essai peut être réussi et porter une erreur                       |
| `excluded`   | texte ou `null`        | Pourquoi l'essai ne compte dans aucun total                                                              |
| `replays`    | `id` ou `null`         | Essai que celui-ci rejoue après une panne                                                                |
| `duration_s` | nombre ou `null`       | Durée de l'agent, hors installation et hors vérification finale                                          |
| `requests`   | entier ou `null`       | Requêtes envoyées aux modèles, sans celles des entrées `reviewer`                                        |
| `usd`        | nombre ou `null`       | Coût publié de l'essai au tarif API, relecteurs compris                                                  |
| `models`     | liste ou `null`        | Une entrée par trio rôle, modèle et effort (ci-dessous). `[]` : aucune requête n'est partie              |
| `details`    | objet                  | Mesures propres à la campagne, décrites dans `details_fields` de `campaign.json`                         |

Entrée de `models` :

| Champ                    | Sens                                                                                                                                   |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------- |
| `role`                   | `agent` : le modèle qui mène la tâche. `subagent` : un sous-agent. `reviewer` : un relecteur ou un juge que le banc appelle hors d'OMR |
| `model`                  | Modèle servi, nom exact. `null` si la requête a échoué avant qu'un modèle réponde                                                      |
| `effort`                 | Niveau de réflexion reçu par le fournisseur. `null` : aucun niveau relevé                                                              |
| `requests`               | Requêtes de ce modèle à cet effort                                                                                                     |
| `input_tokens`           | Tokens d'entrée **hors cache**                                                                                                         |
| `cache_read_tokens`      | Tokens relus dans le cache                                                                                                             |
| `cache_write_tokens`     | Tokens écrits dans le cache. `null` chez les fournisseurs qui ne le comptent pas à part                                                |
| `output_tokens`          | Tokens de sortie, réflexion comprise                                                                                                   |
| `usd`                    | Coût de ces tokens au tarif de `campaign.json`                                                                                         |
| `requests_without_usage` | Requêtes revenues sans compteur de tokens : elles manquent dans les tokens et dans le coût                                             |

Entrée totale = `input_tokens` + `cache_read_tokens` + `cache_write_tokens`.

### Quels essais compter

- **Vue finale**, par défaut : les essais sans `excluded` et qu'aucun rejeu compté ne remplace.
- **Premier passage** (`--view first`) : les essais sans `excluded` qui ne sont pas des rejeux.

## `campaign.json`

| Champ                           | Sens                                                                                  |
| ------------------------------- | ------------------------------------------------------------------------------------- |
| `schema`                        | `1`                                                                                   |
| `benchmark`, `campaign`, `date` | Comme dans le chemin                                                                  |
| `title`                         | Titre court                                                                           |
| `question`, `verdict`           | Une phrase chacun                                                                     |
| `method`                        | Comment les essais ont tourné et ont été jugés                                        |
| `limits`                        | Liste : ce que les chiffres ne disent pas                                             |
| `missing`                       | Liste : ce qui est irrécupérable. `[]` si rien ne manque                              |
| `task_set`                      | `count`, `source`, `selection`                                                        |
| `arms`                          | Pour chaque bras : une phrase                                                         |
| `versions`                      | Client, passerelle, harnais, décideur. `null` si inconnu                              |
| `prices_usd_per_million`        | Par modèle : `input`, `cache_read`, `cache_write`, `output`, plus `note` au besoin    |
| `cost_source`                   | D'où vient `usd`                                                                      |
| `quota`                         | `provider`, `before_percent`, `after_percent`, `window`, `note`. `null` si non mesuré |
| `details_fields`                | Sens de chaque champ de `details`                                                     |
| `published`                     | Totaux publiés que le contrôle recalcule (ci-dessous)                                 |
| `aggregates`                    | Seulement pour une campagne sans `trials.jsonl`                                       |

### Totaux publiés

Chaque entrée de `published` relie un passage de la documentation aux essais :

```json
{
  "doc": "docs/savings.md",
  "text": "| Fusion High | 15 | 5,67 $ |",
  "where": { "arm": "fusion-high" },
  "view": "final",
  "values": { "solved": "15", "usd": "5.67" }
}
```

Le contrôle vérifie que `text` est toujours dans la page, que chaque valeur y est écrite, puis la recalcule depuis `trials.jsonl` avec la même précision. `where` filtre sur n'importe quel champ d'un essai.

Si le recalcul ne retombe pas sur le chiffre publié, l'écart s'écrit au lieu d'être caché : `"gap": {"usd": {"computed": "5.69", "why": "…"}}`. Un écart non déclaré fait échouer la CI. Un écart déclaré qui n'existe plus aussi.

Mesures disponibles : `trials`, `solved`, `requests`, `usd`, `usd_median`, `usd_per_series`, `usd_per_trial`, `usd_per_solved`, `usd:<modèle>`, `requests:<modèle>`, `seconds`, `seconds_median`, `seconds_mean`, `minutes`, `minutes_median`. Sans suffixe, `seconds` et `minutes` sont des totaux. Une seule valeur `null` rend la mesure `null`.

## Ajouter une campagne

1. Lancer le banc et son rapport (`tools/savings/`), comme avant. Garder les traces hors de Git.
2. `python3 -B tools/savings/publish.py FORME RAPPORT.json DOSSIER_TRACES results/<benchmark>/<date>__<campagne>` écrit `trials.jsonl`. `FORME` dépend du banc : `python3 -B tools/savings/publish.py -h` les liste.
3. Écrire `campaign.json`, puis la ligne de la campagne dans `results/README.md`.
4. `python3 -B tools/results.py check`.
