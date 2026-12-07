"""API FastAPI qui charge une page Coflix avec Chromium et cherche les liens VOE."""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    async_playwright,
)

ALLOWED_HOSTS = {"coflix.red", "www.coflix.red"}
URL_PATTERN = re.compile(r"""https?://[^\s"'<>]+""", re.IGNORECASE)
VOE_HOSTS = {"voe.sx", "voe.to"}

# Ces en-têtes reprennent ceux du script Requests qui fonctionne chez toi.
# Chromium gère lui-même certains en-têtes de transport, notamment Connection.
BROWSER_HEADERS = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "Upgrade-Insecure-Requests": "1",
}
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 12; Mobile) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Mobile Safari/537.36"
)


class ExtractRequest(BaseModel):
    """Paramètres de la page à analyser."""

    url: str = Field(..., description="URL d'une page film ou série Coflix")
    wait_seconds: int = Field(default=3, ge=1, le=15)


class BrowserManager:
    """Gère une instance Chromium réutilisable."""

    def __init__(self) -> None:
        self.playwright: Any | None = None
        self.browser: Browser | None = None

    async def start(self) -> None:
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)

    async def stop(self) -> None:
        if self.browser is not None:
            await self.browser.close()
            self.browser = None
        if self.playwright is not None:
            await self.playwright.stop()
            self.playwright = None

    async def new_context(self) -> BrowserContext:
        if self.browser is None:
            raise RuntimeError("Chromium n'est pas démarré.")
        return await self.browser.new_context(
            user_agent=USER_AGENT,
            extra_http_headers=BROWSER_HEADERS,
            locale="fr-FR",
            viewport={"width": 412, "height": 915},
            is_mobile=True,
            has_touch=True,
        )


browser_manager = BrowserManager()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await browser_manager.start()
    try:
        yield
    finally:
        await browser_manager.stop()


app = FastAPI(
    title="VOE Finder",
    description="Recherche les liens VOE présents dans une page Coflix rendue par Chromium.",
    version="1.0.0",
    lifespan=lifespan,
)


def validate_coflix_url(url: str) -> str:
    """Refuse les URL qui ne pointent pas vers le domaine Coflix autorisé."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in ALLOWED_HOSTS:
        raise HTTPException(
            status_code=400,
            detail="Seules les URL de coflix.red sont autorisées.",
        )
    return url


def unique(values: list[str]) -> list[str]:
    """Conserve l'ordre et supprime les doublons."""
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


async def collect_page_data(page: Page) -> tuple[list[str], list[str]]:
    """Récupère les liens des ancres, iframes et ressources des frames."""
    hrefs: list[str] = []
    frame_urls: list[str] = []

    for frame in page.frames:
        if frame.url and frame.url != "about:blank":
            frame_urls.append(frame.url)
        try:
            values = await frame.locator("a[href], iframe[src], source[src]").evaluate_all(
                "elements => elements.map(element => element.href || element.src).filter(Boolean)"
            )
            hrefs.extend(str(value) for value in values)
        except PlaywrightError:
            # Une frame peut disparaître pendant le chargement.
            continue

    return unique(hrefs), unique(frame_urls)


async def collect_voe_download_links(page: Page) -> list[str]:
    """Récupère les liens VOE de la section de téléchargement Coflix."""
    selector = (
        "a.cfp-dl-chip[href], "
        "a[href*='voe.sx'], "
        "a[href*='voe.to']"
    )
    try:
        elements = await page.locator(selector).evaluate_all(
            """items => items.map(item => ({
                href: item.href || item.getAttribute("href") || "",
                text: (item.innerText || item.textContent || "").trim(),
                class_name: item.className || ""
            }))"""
        )
    except PlaywrightError:
        return []

    links: list[str] = []
    for element in elements:
        href = str(element.get("href", "")).strip()
        if not href:
            continue

        hostname = (urlparse(href).hostname or "").lower()
        is_voe_host = any(
            hostname == host or hostname.endswith(f".{host}")
            for host in VOE_HOSTS
        )
        is_voe_chip = (
            "cfp-dl-chip" in str(element.get("class_name", "")).split()
            and re.search(r"\bvoe\b", str(element.get("text", "")), re.IGNORECASE)
        )
        if is_voe_host or is_voe_chip:
            links.append(href)

    return unique(links)


def extract_voe_urls_from_text(content: str) -> list[str]:
    """Repère les URL VOE dans le HTML et les réponses réseau."""
    links: list[str] = []
    for match in URL_PATTERN.findall(content):
        url = match.rstrip(".,;:!?)]}")
        hostname = (urlparse(url).hostname or "").lower()
        if any(
            hostname == host or hostname.endswith(f".{host}")
            for host in VOE_HOSTS
        ):
            links.append(url)
    return unique(links)

async def extract_voe_links(url: str, wait_seconds: int) -> dict[str, Any]:
    context = await browser_manager.new_context()
    page = await context.new_page()
    response_status: int | None = None
    final_url = url
    page_title = ""
    response_content: list[str] = []
    response_tasks: set[asyncio.Task[None]] = set()

    async def read_response(response: Any) -> None:
        """Lit les réponses document/XHR/fetch utiles à la recherche des liens."""
        try:
            resource_type = response.request.resource_type
            content_type = response.headers.get("content-type", "").lower()
            if resource_type not in {"document", "xhr", "fetch"}:
                return
            if not any(kind in content_type for kind in ("text", "json", "javascript", "html")):
                return
            body = await response.body()
            if len(body) <= 2_000_000:
                response_content.append(body.decode("utf-8", errors="ignore"))
                response_content.append(response.url)
        except (PlaywrightError, AttributeError):
            return

    def on_response(response: Any) -> None:
        task = asyncio.create_task(read_response(response))
        response_tasks.add(task)
        task.add_done_callback(response_tasks.discard)

    page.on("response", on_response)

    try:
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=45000,
        )
        if response is not None:
            response_status = response.status

        # Laisse le JavaScript de Coflix ajouter les serveurs au DOM.
        await page.wait_for_timeout(wait_seconds * 1000)
        if response_tasks:
            await asyncio.gather(*list(response_tasks), return_exceptions=True)

        final_url = page.url
        try:
            page_title = await page.title()
        except PlaywrightError:
            page_title = ""

        hrefs, frame_urls = await collect_page_data(page)
        candidate_text = "\n".join(hrefs + frame_urls + response_content)

        # Recherche également les URL VOE écrites dans le DOM rendu.
        try:
            rendered_html = await page.content()
            candidate_text += "\n" + rendered_html
        except PlaywrightError:
            rendered_html = ""

        found = URL_PATTERN.findall(candidate_text)
        links = unique(found)

        warning: list[str] = []
        if response_status == 403:
            warning.append(
                "Coflix a répondu HTTP 403 depuis le serveur Render. "
                "Les en-têtes du navigateur ne garantissent pas l'accès à la page."
            )
        if not links:
            warning.append(
                "Aucun lien VOE détecté. Il peut être chargé après une action supplémentaire "
                "ou ne pas être accessible depuis Render."
            )

        return {
            "success": bool(links),
            "requested_url": url,
            "final_url": final_url,
            "http_status": response_status,
            "page_title": page_title,
            "count": len(links),
            "links": links,
            "warning": warning,
        }
    except PlaywrightError as error:
        return {
            "success": False,
            "requested_url": url,
            "final_url": final_url,
            "http_status": response_status,
            "page_title": page_title,
            "count": 0,
            "links": [],
            "warning": [f"Erreur Playwright : {error}"],
        }
    finally:
        await context.close()


@app.get("/")
async def health_check() -> dict[str, str | bool]:
    """Vérifie que l'API et Chromium sont disponibles."""
    return {
        "status": "ok",
        "service": "VOE Finder",
        "browser_ready": browser_manager.browser is not None,
    }


@app.post("/extract")
async def extract(request: ExtractRequest) -> dict[str, Any]:
    """Charge la page Coflix et renvoie les liens VOE détectés."""
    url = validate_coflix_url(request.url)
    return await extract_voe_links(url, request.wait_seconds)
