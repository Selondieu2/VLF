import os

CHECK_INTERVAL_SECONDS = 3600
VOE_LINK_WAIT_SECONDS = 10

COFLIX_BASE_URL = os.getenv("COFLIX_BASE_URL", "https://coflix.red").rstrip("/")
VOE_API_KEY = os.getenv("VOE_API_KEY", "").strip()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 12; Mobile) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

SOURCE_URLS = {
    "episodes": COFLIX_BASE_URL,
    "movies": f"{COFLIX_BASE_URL}/feed/?post_type=movies",
    "series": f"{COFLIX_BASE_URL}/feed/?post_type=series",
    "animes": f"{COFLIX_BASE_URL}/feed/?post_type=animes",
}
