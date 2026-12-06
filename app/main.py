from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Response,
    async_playwright,
)

ALLOWED_HOSTS = {"coflix.red", "www.coflix.red"}
VOE_HOST_PATTERN = re.compile(r"(^|\.)voe\.(sx|to)$", re.IGNORECASE)
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)

browser: Browser | None = None
playwright = None
browser_lock = asyncio.Lock()


class ExtractRequest(BaseModel):
    url: HttpUrl
    wait_seconds: int = Field(default=5, ge=1, le=20)


def validate_target_url(value: str) -> str:
    parsed = urlparse(value)

    if parsed.scheme != "https":
        raise HTTPException(status_code=400, detail="Seules les URL HTTPS sont acceptées.")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise HTTPException(
            status_code=400,
            detail="Domaine non autorisé. Utilise une URL de coflix.red.",
        )

    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise HTTPException(status_code=400, detail="Impossible de résoudre le domaine.")

    for item in addresses:
        ip = ipaddress.ip_address(item[4][0])
        if not ip.is_global:
            raise HTTPException(status_code=400, detail="Adresse réseau non publique refusée.")

    return value


def is_voe_url(value: str) -> bool:
    try:
        host = (urlparse(value).hostname or "").lower()
        return bool(VOE_HOST_PATTERN.search(host))
    except Exception:
        return False


def clean_url(value: str) -> str:
    return value.rstrip(").,;]}")


def add_candidate(collection: list[str], value: str) -> None:
    value = clean_url(value.strip())
    if value.startswith(("http://", "https://")) and is_voe_url(value):
        if value not in collection:
            collection.append(value)


async def collect_page_links(page: Page, found: list[str]) -> None:
    # Lien de téléchargement observé dans le HTML chargé par le navigateur.
    selectors = [
        "a.cfp-dl-chip[href]",
        ".cfp-dl a[href]",
        "a[href*='voe.sx']",
        "a[href*='voe.to']",
    ]

    for selector in selectors:
        try:
            elements = await page.locator(selector).evaluate_all(
                "(els) => els.map(el => el.href).filter(Boolean)"
            )
            for href in elements:
                add_candidate(found, href)
        except Exception:
            continue

    # Recherche complémentaire dans le HTML rendu, après exécution du JavaScript.
    try:
        html = await page.content()
        for match in URL_PATTERN.findall(html):
            add_candidate(found, match)
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    global browser, playwright
    playwright = await async_playwright().start()
    browser = await playwright.chromium.launch(
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    yield
    if browser:
        await browser.close()
    if playwright:
        await playwright.stop()


app = FastAPI(
    title="VOE Finder",
    description="Extraction de liens VOE depuis une page Coflix avec Chromium et Playwright.",
    version="2.0.0",
    lifespan=lifespan,
)


@app.get("/")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "VOE Finder",
        "browser_ready": browser is not None,
    }


@app.post("/extract")
async def extract(request: ExtractRequest) -> dict[str, Any]:
    if browser is None:
        raise HTTPException(status_code=503, detail="Le navigateur n'est pas encore prêt.")

    target_url = validate_target_url(str(request.url))
    found: list[str] = []
    response_status: int | None = None
    page_title: str | None = None
    final_url: str | None = None
    warnings: list[str] = []

    async with browser_lock:
        context: BrowserContext = await browser.new_context(
            viewport={"width": 1365, "height": 900},
            locale="fr-FR",
            java_script_enabled=True,
            accept_downloads=False,
        )
        page = await context.new_page()

        async def on_response(response: Response) -> None:
            # Les réponses HTML/JSON du site peuvent contenir des URL générées.
            try:
                response_url = response.url
                if not response_url.startswith("https://coflix.red/"):
                    return
                content_type = (response.headers.get("content-type") or "").lower()
                if "json" not in content_type and "text" not in content_type:
                    return
                if response.request.resource_type not in {"document", "xhr", "fetch"}:
                    return
                body = await response.text()
                for match in URL_PATTERN.findall(body):
                    add_candidate(found, match)
            except Exception:
                return

        page.on("response", lambda response: asyncio.create_task(on_response(response)))

        try:
            response = await page.goto(
                target_url,
                wait_until="domcontentloaded",
                timeout=60000,
            )
            if response:
                response_status = response.status

            # Laisse le JavaScript de la page charger les serveurs et les liens.
            try:
                await page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass

            await page.wait_for_timeout(request.wait_seconds * 1000)
            await collect_page_links(page, found)

            # Quelques pages remplissent leurs éléments avec un léger délai.
            for _ in range(2):
                await page.wait_for_timeout(1500)
                await collect_page_links(page, found)

            page_title = await page.title()
            final_url = page.url

            if response_status == 403:
                warnings.append(
                    "Coflix a répondu HTTP 403. Playwright n'a pas pu accéder normalement à la page."
                )
            if not found:
                warnings.append(
                    "Aucun lien VOE détecté dans le DOM rendu ni dans les réponses texte/JSON observées."
                )

        except Exception as exc:
            warnings.append(f"Erreur pendant le chargement : {type(exc).__name__}: {exc}")
        finally:
            await context.close()

    return {
        "success": bool(found),
        "requested_url": target_url,
        "final_url": final_url,
        "http_status": response_status,
        "page_title": page_title,
        "count": len(found),
        "links": found,
        "warning": warnings or None,
    }
