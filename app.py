import asyncio
import ipaddress
import os
import re
import socket
from urllib.parse import urlparse

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

app = FastAPI(
    title="VOE Link Finder",
    version="1.0.0",
    description="Inspecte les requêtes publiques d'une page autorisée et renvoie les URLs VOE détectées.",
)

API_KEY = os.environ.get("API_KEY", "").strip()
ALLOWED_DOMAINS = {
    domain.strip().lower()
    for domain in os.environ.get("ALLOWED_DOMAINS", "coflix.red").split(",")
    if domain.strip()
}
VOE_PATTERN = re.compile(
    r"https?://(?:www\.)?voe\.(?:sx|to)/[^\s\"'<>]+",
    re.IGNORECASE,
)
MAX_RESPONSE_BYTES = 2_000_000


class ExtractRequest(BaseModel):
    url: HttpUrl
    wait_seconds: int = Field(default=20, ge=3, le=45)


def is_allowed_target(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    hostname = parsed.hostname.lower().rstrip(".")
    return any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in ALLOWED_DOMAINS
    )


def is_private_host(hostname: str) -> bool:
    lowered = hostname.lower().rstrip(".")
    if lowered in {"localhost", "localhost.localdomain"} or lowered.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(lowered)
        return not address.is_global
    except ValueError:
        return False


def clean_link(link: str) -> str:
    return link.rstrip("),.;]}")


def find_links(text: str, found: set[str]) -> None:
    if not text:
        return
    for match in VOE_PATTERN.findall(text):
        found.add(clean_link(match))


@app.get("/")
async def health():
    return {"status": "ok", "service": "VOE Link Finder"}


@app.post("/extract")
async def extract(payload: ExtractRequest, x_api_key: str | None = Header(default=None)):
    if not API_KEY:
        raise HTTPException(status_code=503, detail="La variable API_KEY n'est pas configurée sur Render.")
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Clé API invalide.")
    target_url = str(payload.url)
    if not is_allowed_target(target_url):
        raise HTTPException(
            status_code=400,
            detail=f"Domaine non autorisé. Domaines autorisés : {', '.join(sorted(ALLOWED_DOMAINS))}",
        )

    found: set[str] = set()
    pending_tasks: set[asyncio.Task] = set()
    browser_error = None

    async def inspect_response(response):
        try:
            content_type = response.headers.get("content-type", "").lower()
            if not any(kind in content_type for kind in ("json", "text", "javascript", "html")):
                return
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > MAX_RESPONSE_BYTES:
                return
            body = await response.body()
            if len(body) <= MAX_RESPONSE_BYTES:
                find_links(body.decode("utf-8", errors="ignore"), found)
        except Exception:
            # Certaines réponses réseau sont annulées ou illisibles : on les ignore.
            return

    async def guard_request(route):
        request_url = route.request.url
        hostname = urlparse(request_url).hostname or ""
        if is_private_host(hostname):
            await route.abort()
        else:
            await route.continue_()

    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            )
            await context.route("**/*", guard_request)
            page = await context.new_page()

            page.on("request", lambda request: find_links(request.url, found))
            page.on("framenavigated", lambda frame: find_links(frame.url, found))

            def on_response(response):
                task = asyncio.create_task(inspect_response(response))
                pending_tasks.add(task)
                task.add_done_callback(pending_tasks.discard)

            page.on("response", on_response)

            try:
                await page.goto(
                    target_url,
                    wait_until="domcontentloaded",
                    timeout=60_000,
                )
                await page.wait_for_timeout(payload.wait_seconds * 1000)
            except PlaywrightTimeoutError:
                browser_error = "La page a dépassé le délai de chargement."
            except Exception as error:
                browser_error = str(error)

            if pending_tasks:
                await asyncio.gather(*list(pending_tasks), return_exceptions=True)

            await context.close()
            await browser.close()

    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Erreur Playwright/Chromium : {error}") from error

    return {
        "success": True,
        "source_url": target_url,
        "count": len(found),
        "voe_links": sorted(found),
        "note": (
            "Seuls les liens visibles dans les requêtes, navigations et réponses inspectées sont détectés. "
            "Aucun DRM, captcha, authentification ou contrôle d'accès n'est contourné."
        ),
        "warning": browser_error,
    }
