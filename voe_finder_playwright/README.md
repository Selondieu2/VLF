# VOE Finder — Playwright

Service web FastAPI qui ouvre une page Coflix dans Chromium avec Playwright,
attend l'exécution du JavaScript, puis cherche les liens VOE présents dans le
DOM rendu et dans les réponses texte/JSON observées.

## Déploiement sur Render

1. Décompresse l'archive.
2. Envoie tous les fichiers du dossier du projet dans un dépôt GitHub.
3. Sur Render, crée un **New Web Service** et connecte le dépôt GitHub.
4. Render doit détecter le `Dockerfile` (runtime Docker).
5. Choisis le plan Free et lance le déploiement.
6. Attends que le service soit `Live`.

Aucune variable API_KEY n'est nécessaire.

## Tester

Vérifier l'état :

```bash
curl https://TON-SERVICE.onrender.com/
```

Extraire les liens :

```bash
curl -X POST "https://TON-SERVICE.onrender.com/extract" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://coflix.red/film/todo-lo-que-nunca-fuimos/",
    "wait_seconds": 5
  }'
```

Réponse indicative :

```json
{
  "success": true,
  "count": 1,
  "links": [
    "https://voe.sx/..."
  ],
  "warning": null
}
```

Les résultats dépendent du contenu réellement renvoyé par le site au moment
de la requête. Un lien peut être temporaire ou ne pas être disponible.

## Depuis Python

```python
import requests

api_url = "https://TON-SERVICE.onrender.com/extract"

response = requests.post(
    api_url,
    json={
        "url": "https://coflix.red/film/todo-lo-que-nunca-fuimos/",
        "wait_seconds": 5,
    },
    timeout=120,
)

response.raise_for_status()
print(response.json())
```

## Notes importantes

- Playwright et Chromium tournent sur Render, pas dans Termux.
- Le premier appel après une période d'inactivité peut être lent avec le plan
  gratuit de Render.
- `wait_seconds` règle l'attente supplémentaire après le chargement initial.
- Si le site répond HTTP 403, le service le signale. Playwright ne garantit
  pas l'accès lorsqu'un serveur refuse la requête.
- Le service accepte uniquement les URL HTTPS de `coflix.red` et `www.coflix.red`.
- Le service n'est pas protégé par une clé API : toute personne connaissant
  l'adresse du service peut appeler `/extract`. Évite d'y placer des données
  privées et désactive le service si tu ne l'utilises plus.
