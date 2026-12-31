# Landing OMR Desktop

Site statique EN/FR servi sur https://open-model-router.vercel.app/. `src/templates/en.html` et `fr.html` sont les gabarits éditables, `src/ready.css` le style, `src/ready.mjs` (publié sous `landing.mjs`) les téléchargements, le menu et la copie du checksum, `language-routing.js` la préférence de langue. `scripts/render-ready.ts` injecte les métadonnées des paquets. Le routage automatique est expérimental : les mesures ne montrent pas encore de gain fiable face à un modèle intermédiaire fixe bien choisi. Les problèmes ouverts et le guide `../docs/testing-a-router.md` sont liés depuis les deux pages. Aucun framework client, backend, compte, analytics ni police distante. Seuls liens externes : le dépôt GitHub public.

Palette sombre, Space Grotesk, DM Sans et IBM Plex Mono servies localement (`THIRD-PARTY-NOTICES.md`). Les captures `assets/app/*.webp` montrent le frontend Desktop réel construit depuis les sources de Desktop 0.3.6, avec des données synthétiques injectées par un banc local ; elles ne montrent ni compte ni conversation réels. `status` montre État, `effort` Profils & règles, `inspector` et `receipt` l'Inspecteur. Les comparatifs lisent les trois fichiers JSON dans `assets/savings/` : Terminal-Bench, SWE-bench Claude et Claude direct contre OMR.

## Vérifier localement

Depuis `site/`, Node 24 et npm :

```sh
npm ci
npm run check
npm run format:check
npm run build        # sans manifeste : aucun téléchargement proposé
npm test
npm run test:browser
npm run test:staging
```

`test:browser` utilise Brave via Playwright (`BROWSER_PATH`, défaut `/usr/bin/brave-browser`) ; EN/FR à 320, 390, 768, 1280 et 1534 px. `python3 -B tests/test_landing.py` depuis la racine vérifie les liens et la structure.

## Téléchargements

Un paquet n'apparaît que s'il est décrit par un manifeste et présent à côté de lui avec la bonne taille et le bon SHA-256. Manifeste de la version en ligne : `releases/0.3.6/catalog.json`. Champs exigés : `version`, `os`, `arch`, `file`, `bytes`, `sha256`, `sourceCommit`, `prerelease`, `releaseApproved`, `native`, `generation`, `trust` (validation dans `scripts/downloads.ts`). Un champ manquant rend le paquet indisponible, jamais deviné. `sourceCommit` des versions jusqu'à 0.3.5 désigne l'historique d'avant ce dépôt (`../PUBLIC-HISTORY.md`).

## Déployer

Les paquets ne sont pas dans Git. Les télécharger depuis le site en ligne à côté du manifeste, avec le complément source `assets/materials/0.3.2/rebuild.tar`, puis :

```sh
OMR_DOWNLOADS_MANIFEST=/chemin/0.3.6/catalog.json OMR_R15_SOURCE_DELTA=/chemin/rebuild.tar npm run build
```

Un déploiement remplace tous les fichiers : vérifier que `dist/downloads/` contient chaque paquet du manifeste avant de publier `dist/` avec `vercel deploy --prod` (dossier racine du projet Vercel : `site`).
