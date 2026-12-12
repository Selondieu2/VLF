import logging
from playwright.async_api import BrowserContext

from app.config import VOE_LINK_WAIT_SECONDS
from app.coflix import extract_voe_code_from_html, parse_series_episodes

logger = logging.getLogger(__name__)


class CoflixScraper:
    def __init__(self, context: BrowserContext) -> None:
        self.context = context

    async def get_voe_code(self, content_url: str) -> tuple[str, str] | None:
        page = await self.context.new_page()
        try:
            logger.info("DEBUG | VOE_PAGE_REQUEST | URL=%s", content_url)
            response = await page.goto(content_url, wait_until="load", timeout=60_000)
            status = response.status if response is not None else "aucune réponse"
            logger.info("DEBUG | VOE_PAGE_RESPONSE | URL=%s | STATUS=%s", content_url, status)
            if response is None or not response.ok:
                status = response.status if response is not None else "aucune réponse"
                logger.warning("Page Coflix inaccessible (%s) : %s", status, content_url)
                return None

            await page.wait_for_timeout(VOE_LINK_WAIT_SECONDS * 1000)
            html = await page.content()
            logger.info(
                "DEBUG | VOE_PAGE_HTML | URL=%s | SIZE=%s | PREVIEW=%r",
                content_url, len(html), html[:300],
            )
            result = extract_voe_code_from_html(html)
            if result is None:
                logger.warning("Lien VOE introuvable dans « Autres liens » : %s", content_url)
                logger.warning("DEBUG | VOE_LINK_MISSING | PAGE=%s", content_url)
            else:
                voe_url, file_code = result
                logger.info(
                    "DEBUG | VOE_LINK_FOUND | PAGE=%s | LINK=%s | FILE_CODE=%s",
                    content_url, voe_url, file_code,
                )
            return result
        finally:
            await page.close()
    async def get_series_episodes(self, series_url: str):
        """Ouvre une page série/anime et extrait les URL des épisodes sans délai de 3 s."""
        page = await self.context.new_page()
        try:
            logger.info("DEBUG | SERIES_PAGE_REQUEST | URL=%s", series_url)
            response = await page.goto(series_url, wait_until="load", timeout=60_000)
            status = response.status if response is not None else "aucune réponse"
            logger.info("DEBUG | SERIES_PAGE_RESPONSE | URL=%s | STATUS=%s", series_url, status)
            if response is None or not response.ok:
                status = response.status if response is not None else "aucune réponse"
                logger.warning("Page série/anime inaccessible (%s) : %s", status, series_url)
                return []

            html = await page.content()
            logger.info(
                "DEBUG | SERIES_PAGE_HTML | URL=%s | SIZE=%s | PREVIEW=%r",
                series_url, len(html), html[:300],
            )
            episodes = parse_series_episodes(html, series_url)
            logger.info(
                "DEBUG | SERIES_PAGE_PARSED | URL=%s | EPISODES=%s",
                series_url, len(episodes),
            )
            return episodes
        finally:
            await page.close()

