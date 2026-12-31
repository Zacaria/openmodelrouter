# OMR Desktop — déclinaison de la direction fournie

## Direction actuelle — refonte du 6 novembre 2026

Cette révision remplace la palette citron de la direction historique ci-dessous : papier `#f7f6f2`, panneau `#fdfcf9`, encre `#202b25`, forêt `#245642`, sélection `#e8eee7`. Le sombre utilise des surfaces vert-noir et un accent sauge accessible. Un titre serif local contraste avec les contrôles sans-serif et les métadonnées monospace. Aucun changement de logo ou d’icône native.

Composition : navigation calme, fil de contexte compact, résumé de service horizontal, action Chat visible, topologie sans grille décorative, activité et connexions.

Les sections suivantes décrivent la provenance et les contraintes de la direction antérieure ; la palette et composition présentes ici les remplacent. Les frontières natives, de consentement, de secrets et de release restent identiques.

## Source

Le logo produit est `design/originals/upload_3smffdyj.png`. Aucun chiffre, fournisseur, score ou test simulé d’une maquette ne devient une donnée produit.

## Langage visuel

| Rôle               | Sombre    | Clair     |
| ------------------ | --------- | --------- |
| Fond               | `#090d0f` | `#f0f3ea` |
| Fond secondaire    | `#0f1516` | `#e8ede3` |
| Panneau            | `#131a1b` | `#fafcf6` |
| Surface secondaire | `#192122` | `#e4ebdf` |
| Texte              | `#f0f3ea` | `#17251e` |
| Texte secondaire   | `#a3afa8` | `#536458` |
| Action citron      | `#cff66a` | `#cff66a` |
| Survol citron      | `#ddff84` | `#ddff84` |
| Sélection texte    | `#cff66a` | `#38551b` |

Le gris secondaire est éclairci par rapport au token landing `#8f9a95` pour les petites légendes desktop. Les contrôles ont des bordures distinctes, un focus visible et des libellés ; couleur seule et animation ne portent aucune information. Sans nouveaux fichiers de fontes licenciés disponibles, utiliser les fontes locales : titres/sans `Segoe UI`, `SF Pro Display`, système ; métadonnées `SFMono-Regular`, `Cascadia Code`, `Consolas`, monospace. Aucune requête de fonte externe.

Navigation latérale, contexte en en-tête, cartes de résumé, topologie et activité/politique reprennent la composition de la référence. Fournisseurs/modèles, profils, consommation, inspection, réglages, boîtes de dialogue, états vide/chargement/erreur partagent les mêmes tokens. Le thème suit le système ; le choix clair/sombre dans Réglages est temporaire jusqu’au prochain lancement et ne persiste aucune donnée web.

## Topologie et inspection

La topologie représente le catalogue local actif : trois profils, leur disponibilité liée au décideur consenti et le nombre de modèles directs autorisés. La dernière route n’est surlignée que depuis un reçu réellement observé ; elle est explicitement historique, jamais une requête animée en cours. Sans reçu, afficher « Aucune route observée ». La révision et les règles sont celles de la configuration active, pas du brouillon non enregistré.

L’activité ouvre les reçus réels dans un inspecteur lisible : route, modèle confirmé ou inconnu, usage, motif structuré, contraintes et métadonnées complètes dépliables. Les valeurs manquantes restent non mesurées ; aucun prompt ni réponse n’est introduit. Tous les contrôles existants et commandes IPC restent raccordés.

## Adaptations natives et marque

Les décorations de fenêtre restent fournies par l’OS. Aucun feu macOS, faux titre système, sélecteur d’OS ou chrome web n’est ajouté. Le minimum existant reste 800 × 640 ; les colonnes se replient sans masquer les actions et les tableaux peuvent défiler dans leur propre zone.

Les PNG desktop, ICO Windows et ICNS macOS sont dérivés du logo fourni, proportions conservées. Une extraction du signe de routage avec son entrée et ses trois destinations sert au template monochrome macOS ; le tray Windows/Linux emploie un dérivé compact du même signe, citron sur plaque sombre. Aucun symbole redessiné. Génération reproductible et provenance : `scripts/build_brand.py` et `design/BRAND.md`. Pas de formats mobile/Store.

Menus, tray, fermeture, arrêt confirmé, coffre OS, consentement aux générations et à l’envoi de contexte restent inchangés. La barre de menus macOS utilise le template natif ; Windows/Linux gardent l’icône contrastée. Les nouveaux réglages d’apparence ne déclenchent aucune commande moteur.

## Vérification

Tests frontend de la topologie et des reçus sans valeurs inventées ; contrôles de provenance, de formats et de contraste. Rejouer les parcours natifs Linux sur un profil isolé avec une API synthétique locale, puis parcourir tous les écrans en clair, en sombre et à la taille minimale de fenêtre. Comparer les icônes à 16/24/32/64 px sur les deux fonds. Une capture WebKit Linux ne qualifie ni macOS ni Windows.
