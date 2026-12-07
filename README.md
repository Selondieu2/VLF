# VOE Finder – Playwright / Render

API FastAPI qui ouvre une page Coflix avec Chromium, attend le chargement JavaScript et recherche les URL VOE présentes dans la page rendue.

## Déploiement sur Render

1. Décompresse ce projet dans le dossier de ton dépôt GitHub existant.
2. Conserve le dossier `.git` de ton dépôt.
3. Envoie les modifications sur GitHub :

```bash
git add -A
git commit -m "Use Playwright with browser headers"
git push origin main
```

4. Render doit reconstruire le service Docker automatiquement si le dépôt est connecté et l'auto-déploiement activé.

Aucune variable d'environnement ni clé API n'est nécessaire. Le port est fourni automatiquement par Render.

## Tester l'API

Vérifier le service :

```bash
curl https://TON-SERVICE.onrender.com/
```

Extraire les liens :

```bash
curl -X POST https://TON-SERVICE.onrender.com/extract \
  -H "Content-Type: application/json" \
  -d '{"url":"https://coflix.red/film/todo-lo-que-nunca-fuimos/","wait_seconds":3}'
```

La réponse contient `http_status`, `page_title`, `count`, `links` et `warning`.

## Important

Les en-têtes HTTP du navigateur reprennent ceux du script Requests : `User-Agent`, `Accept`, `Accept-Language`, `Accept-Encoding` et `Upgrade-Insecure-Requests`. Chromium gère lui-même certains en-têtes de transport comme `Connection`.

Le délai de 3 secondes laisse au JavaScript le temps d'ajouter les serveurs au DOM. Si Coflix répond HTTP 403 depuis Render, l'API le signalera : les en-têtes ne garantissent pas qu'un site autorise l'accès depuis chaque serveur ou réseau.
