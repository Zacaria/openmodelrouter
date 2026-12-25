# Choisir le niveau de réflexion à chaque message : essai hors ligne (25/12/2026)

**Verdict : ne pas activer.** La réflexion pèse 2,3 % du coût des discussions, et changer de niveau fait réécrire l'historique en cache.

## Données

- Discussions Hermes du 4 au 25/12 (hors cartes et tâches planifiées) : 1 040 messages auxquels Claude a répondu, 9 363 appels, 1 387 $ au tarif API (abonnement : rien n'est facturé à ce prix). Les appels annexes (titres, compression, relecture de fond) sont exclus.
- Les tokens de réflexion sont enregistrés par appel. Le niveau ne l'est pas : le réglage par défaut est `medium`.

| Poste | Part du coût |
|---|---|
| Écriture du contexte en cache | 74,7 % |
| Relecture du cache | 16,4 % |
| Réponse | 6,6 % |
| Réflexion | 2,3 % |

## Niveaux choisis

Claude Haiku 5.5, avec le titre de la discussion, l'échange précédent et le message. Échantillon : les 100 messages les plus récents, 5 au plus par discussion (27 discussions).

| Niveau | 100 messages | Messages courts lançant au moins 10 appels (15, dont 8 ajoutés) |
|---|---|---|
| `low` | 27 | 5 |
| `medium` | 44 | 4 |
| `high` | 29 | 6 |

Relecture à la main des `low` (par un modèle Claude, pas par l'utilisateur) : **10 sur 27 trop bas**, 3 à la limite. Parmi les 3 `low` des messages ajoutés, 1 trop bas. Les erreurs typiques : un « oui » ou le choix d'une option qui lance un gros travail, et une question courte qui demande de lire du code.

## Économie estimée

L'effet d'un niveau sur les tokens n'est pas mesuré ici. Trois hypothèses, appliquées en retrait sur les `low` et en ajout sur les `high` :

| Hypothèse (réflexion / réponse / contexte) | Gain des `low` | Surcoût des `high` | Net |
|---|---|---|---|
| 100 % / 0 / 0 | 0,3 % | 2,1 % | −1,8 % |
| 50 % / 10 % / 10 % | 2,4 % | 5,4 % | −3,0 % |
| 100 % / 30 % / 30 % | 6,9 % | 15,1 % | −8,2 % |

Perte due au cache en plus (voir ci-dessous) : 13,2 % avec les trois niveaux, 6,4 % si l'on ne fait que baisser à `low`. Hypothèses : environ 60 000 tokens de consignes restent en cache, rien n'est perdu après plus d'une heure de pause, et le retour à un niveau déjà utilisé n'est pas compté comme une relecture.

- Trois niveaux : **perte de 15 à 21 %**.
- `low` seulement : **entre −6 % et +0,5 %**, avec un tiers des `low` trop bas.

## Cache

Conversation inventée, abonnement Claude via Hermes ; un greffon de test change le niveau par requête, Hermes le passe à Claude Code (`--effort`). Tokens en Opus 5.6 (Sonnet 5.6 se comporte de même) :

| Tour | Niveau | Lu en cache | Écrit |
|---|---|---|---|
| 3 | `medium`, inchangé | 81 320 | 17 |
| 4 | passage à `low` | 52 182 | 29 172 |
| 5 | `low`, inchangé | 81 354 | 17 |
| 7 | passage à `high` | 52 182 | 59 182 |
| 9 | `medium`, inchangé | 111 382 | 18 |

Au changement, seul le début (consignes et premier message) est relu. Anthropic documente un [effort par message](https://platform.claude.com/docs/en/build-with-claude/effort-per-message) qui garde le cache ; le chemin testé ne l'obtient pas. À revoir seulement s'il est pris en charge, et même alors le gain resterait celui du premier tableau d'économie.

Conséquence pour OMR : un choix de modèle ou de niveau qui change d'un message à l'autre paie cette réécriture.
