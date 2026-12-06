# VOE Link Finder — Render

Petit service FastAPI + Playwright/Chromium. Il reçoit une URL de page Coflix autorisée, observe les requêtes, navigations de frames et réponses textuelles, puis renvoie les URLs `voe.sx` ou `voe.to` trouvées.

## Fichiers

- `app.py` : API HTTP et inspection réseau
- `Dockerfile` : image Playwright officielle avec Chromium
- `requirements.txt` : dépendances Python
- `render.yaml` : configuration Render Blueprint
- `.gitignore` : fichiers à ne pas envoyer sur GitHub

## Déploiement Render gratuit

1. Créer un dépôt GitHub et y envoyer tous les fichiers de ce dossier.
2. Dans Render, choisir **New → Blueprint** et connecter le dépôt, ou créer un **Web Service** Docker.
3. Choisir le forfait **Free**.
4. Vérifier les variables :
   - `API_KEY` : clé secrète générée par Render (ne pas la publier).
   - `ALLOWED_DOMAINS` : `coflix.red` par défaut. Modifier si ton domaine Coflix est différent.
5. Déployer et attendre que le health check `/` réponde `{"status":"ok",...}`.

L'image Playwright contient Chromium et ses dépendances. La version Python Playwright est alignée sur la version de l'image Docker.

## Utilisation

L'URL du service sera par exemple `https://voe-finder.onrender.com`.

Envoyer une requête POST sur `/extract` avec l'en-tête `X-API-Key` et un JSON :

```bash
curl -X POST "https://voe-finder.onrender.com/extract" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: TA_CLE_API" \
  -d '{"url":"https://coflix.red/URL-DE-LA-PAGE","wait_seconds":20}'
```

Réponse possible :

```json
{
  "success": true,
  "source_url": "https://coflix.red/URL-DE-LA-PAGE",
  "count": 1,
  "voe_links": ["https://voe.sx/..."],
  "note": "...",
  "warning": null
}
```

Tu peux aussi ouvrir `/docs` dans ton navigateur pour utiliser l'interface Swagger. Dans `/docs`, clique sur `POST /extract`, puis **Try it out**. Pour envoyer la clé, clique sur le cadenas **Authorize** si disponible, ou utilise plutôt `curl` pour ajouter l'en-tête `X-API-Key`.

## Limites importantes

- Le service ne détecte que les liens exposés dans les requêtes, navigations et réponses réseau observées pendant le délai indiqué.
- Il ne clique pas automatiquement sur le lecteur. Si le lien n'est généré qu'après un clic ou une interaction utilisateur, cette version peut ne rien trouver. Il faudra alors adapter l'interaction à la structure réelle de la page, sans contourner les protections d'accès.
- Il ne contourne pas les DRM, captchas, authentifications ou contrôles d'accès.
- Le domaine cible est limité par défaut à `coflix.red`. Pour autoriser un autre domaine que tu contrôles ou que tu es autorisé à analyser, change `ALLOWED_DOMAINS` dans les variables Render.
- Render Free met les services en veille après 15 minutes sans requête entrante. Le premier appel suivant peut prendre environ une minute.
- Le système de fichiers du service gratuit est éphémère. Les résultats sont renvoyés dans la réponse HTTP et ne sont pas conservés sur le disque.
- Une requête d'extraction peut prendre jusqu'à environ 60 secondes de chargement plus le délai d'observation.

## Test de santé

`GET /` doit renvoyer :

```json
{"status":"ok","service":"VOE Link Finder"}
```
