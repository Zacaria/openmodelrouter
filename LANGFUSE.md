# Coût en dollars dans Langfuse

OMR se mesure en dollars, pas en tokens bruts. Un token n'a ni le même prix ni la même valeur d'un modèle à l'autre.

- **Coût réel** : calculé par Langfuse depuis le modèle observé et les tokens par catégorie (entrée non cachée, cache lu, cache écrit, sortie). C'est le bras exécuté.
- **Estimation « mêmes tokens au prix du modèle par défaut »** : les mêmes catégories de tokens, repricées au tarif d'un modèle de référence. C'est une estimation. Elle ne dit rien de la qualité ni du nombre de tokens que ce modèle aurait réellement consommé.

## Ce qui part dans Langfuse

`omr_langfuse.py` (bibliothèque standard, aucun changement du chemin de requête) lit les reçus JSONL et envoie une génération OTLP par reçu à l'environnement Langfuse `omr` : modèle observé, tokens par catégorie, route, statut, durée, effort, décision, session. Aucun prompt, aucune réponse : le reçu n'en contient pas et l'export copie une liste fixe de champs ; une chaîne qui sort du jeu de caractères sûr est écartée (le modèle alors non attribué n'est pas tarifé).

Tokens répartis sans double compte : le format chat/responses inclut le cache dans l'entrée (on le soustrait), le format Anthropic le compte à part.

Identifiants : lus à l'exécution dans `~/.hermes/.env` (`HERMES_LANGFUSE_BASE_URL`, `_PUBLIC_KEY`, `_SECRET_KEY`) ou l'environnement du processus. Rien n'est copié.

## Commandes

```sh
python3 -B omr_langfuse.py prices --config ~/.local/share/omr/hermes.json   # déclare les prix manquants
python3 -B omr_langfuse.py export --receipts ~/.local/share/omr/omr-receipts.jsonl [--dry-run]
python3 -B omr_langfuse.py report --baseline-model gpt-5.6-sol --since 2026-11-18T00:00:00Z [--by hour|day|month|all] [--json]
```

- `prices` crée seulement les modèles que Langfuse ne sait pas résoudre, depuis `langfuse-prices.json` (modèles locaux à 0 $), et liste les modèles de route restés sans prix. Il ne modifie jamais un modèle existant. Un modèle de route absent du catalogue Langfuse doit y être ajouté, sinon son coût reste vide et la colonne « sans prix » du rapport le signale.
- `export` reprend à l'offset enregistré dans `<reçus>.langfuse-offset` ; une ligne incomplète attend le passage suivant ; un span refusé fait échouer l'export sans avancer l'offset. Un échec après envoi partiel peut republier des spans : les ids sont déterministes et le rapport garde une observation par id.
- `report` interroge l'API observations v2 : par période, appels, tokens, coût réel, coût estimé au modèle de référence, écart, appels avec tokens mais sans prix (le coût réel est alors un plancher).

### Export continu sous Linux (facultatif)

L'installateur de la passerelle copie aussi `omr_langfuse.py` et
`langfuse-prices.json` dans `~/.local/share/omr/`, sans activer l'export.
Une fois les identifiants Langfuse configurés, depuis la racine du dépôt :

```sh
sh deploy/install-user-service.sh install
mkdir -p ~/.config/systemd/user
install -m 0644 examples/systemd/omr-langfuse-export.service ~/.config/systemd/user/
install -m 0644 examples/systemd/omr-langfuse-export.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now omr-langfuse-export.timer
```

Le timer lance l'export toutes les 5 minutes. Pour arrêter cet export
(y compris avant de désinstaller la passerelle), exécuter
`systemctl --user disable --now omr-langfuse-export.timer`.

## Limites

- Les reçus antérieurs au champ `ts` n'ont pas d'horodatage : ils sont comptés comme `no_timestamp` et non exportés. Les reçus sans route (requêtes refusées avant routage) sont comptés `no_route`. Un reçu dont la route n'est pas un nom sûr (lettres, chiffres, `_.:/@+-`, 120 caractères au plus) est compté `malformed`, ignoré, et n'empêche pas la lecture des reçus suivants.
- Le coût d'un appel local est 0 $ par déclaration ; il ne compte ni l'électricité ni le matériel.
- Ce Langfuse tourne en v4 `events_only` : l'API traces est absente et l'ingestion passe par OTLP.
- Les tokens de raisonnement sont inclus dans la sortie quand le fournisseur les facture ainsi ; ils sont reportés en métadonnée, jamais ajoutés.
- Tests : `python3 -B -m unittest test_omr_langfuse` (Langfuse synthétique en loopback).
