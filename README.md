# Coflix → VOE Cloner

Service Python destiné à Render. Il surveille quatre sources Coflix et clone les fichiers VOE autorisés à l'aide de `file_code`.

## Choix d'architecture

- Playwright exclusivement pour les communications HTTP et le navigateur.
- Aucun `requests`, `httpx` ou `aiohttp`.
- Un navigateur Chromium partagé et plusieurs pages indépendantes.
- Quatre pipelines : épisodes, films, séries et animes.
- Chaque pipeline interroge sa propre source, détecte, scrape puis clone.
- Les contenus d'un même pipeline sont traités séquentiellement.
- Le scraping d'un contenu précède toujours son clonage.
- Toutes les 300 secondes, quatre nouvelles tâches sont lancées sans attendre les tâches des cycles précédents.
- Cache et protection des contenus en cours uniquement en RAM.

## Variables Render

- `VOE_API_KEY` : clé API VOE.
- `COFLIX_BASE_URL` : URL de base Coflix, normalement `https://coflix.red`.

## Déploiement

1. Envoyer ce dossier sur GitHub.
2. Créer un Web Service Render depuis le dépôt.
3. Choisir le runtime Docker.
4. Ajouter les deux variables d'environnement.
5. Déployer.
6. Configurer UptimeRobot sur `https://VOTRE-SERVICE.onrender.com/health`.

## Point important sur le clonage VOE

La documentation VOE fournie montre l'exemple `file_code=...` dans l'URL de clonage, mais son tableau de paramètres décrit `url`. Ce projet suit la demande d'utiliser `file_code`. Il faut valider ce paramètre avec un code dont le propriétaire autorise explicitement le clonage.

## Ancienneté

Les flux XML utilisent `PubDate`. La page d'accueil utilise les libellés relatifs `md-ep-time`. Les dates sont comparées à la seconde : moins de 300 secondes = traitement direct, exactement 300 secondes = consultation du cache des codes clonés, plus de 300 secondes = contenu ignoré. Le cache des liens clonés ne sert qu'à la branche de 300 secondes exactement.

Le cache est volontairement volatile : un redémarrage le vide.

## Limites opérationnelles

Le nombre de cycles actifs peut augmenter si un traitement dépasse durablement l'intervalle de cinq minutes. C'est la conséquence du comportement demandé : les cycles ne sont ni retardés ni annulés pour attendre les précédents. Sur Render gratuit, surveiller la mémoire et les logs.

Le site Coflix peut refuser ou modifier ses réponses (notamment via Cloudflare). Les headers navigateur ne garantissent pas à eux seuls l'accès.
