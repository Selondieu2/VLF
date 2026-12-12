import asyncio
import logging
from datetime import datetime, timezone

from playwright.async_api import APIRequestContext, BrowserContext

from app.coflix import (
    is_recent_enough,
    parse_feed,
    parse_home_episodes,
)
from app.config import SOURCE_URLS
from app.models import ContentItem, EpisodeItem
from app.scraper import CoflixScraper
from app.state import SharedState
from app.voe import VoeClient

logger = logging.getLogger(__name__)


class PipelineRunner:
    def __init__(
        self,
        request: APIRequestContext,
        browser_context: BrowserContext,
        voe: VoeClient,
        state: SharedState,
    ) -> None:
        self.request = request
        self.scraper = CoflixScraper(browser_context)
        self.voe = voe
        self.state = state

    async def _fetch_text(self, url: str) -> str:
        logger.info("DEBUG | COFLIX_REQUEST | URL=%s", url)
        response = await self.request.get(url, timeout=60_000)
        content_type = response.headers.get("content-type", "inconnu")
        logger.info(
            "DEBUG | COFLIX_RESPONSE | URL=%s | STATUS=%s | CONTENT_TYPE=%s",
            url, response.status, content_type,
        )
        body = await response.text()
        logger.info(
            "DEBUG | COFLIX_BODY | URL=%s | SIZE=%s | PREVIEW=%r",
            url, len(body), body[:300],
        )
        if not response.ok:
            raise RuntimeError(f"Source Coflix HTTP {response.status}: {url}")
        return body

    async def _process_content(
        self,
        item: EpisodeItem,
        age_seconds: int | None,
    ) -> None:
        if not await self.state.begin_content(item.url):
            logger.info("Déjà en cours dans un autre cycle : %s", item.url)
            return

        try:
            logger.info(
                "DEBUG | CONTENT_PROCESS_START | TITLE=%s | URL=%s | AGE_SECONDS=%s",
                item.title, item.url, age_seconds,
            )
            result = await self.scraper.get_voe_code(item.url)
            if result is None:
                logger.warning(
                    "DEBUG | CONTENT_STOPPED_NO_VOE | TITLE=%s | URL=%s",
                    item.title, item.url,
                )
                return

            voe_url, file_code = result
            logger.info(
                "DEBUG | VOE_LINK_READY | TITLE=%s | FILE_CODE=%s | URL=%s",
                item.title, file_code, voe_url,
            )

            # Le cache historique ne s'applique qu'aux contenus âgés exactement de 300 s.
            if age_seconds == 300 and await self.state.was_cloned(file_code):
                logger.info("Déjà cloné (contenu âgé de 5 minutes) : %s", voe_url)
                logger.info("DEBUG | CLONE_SKIPPED_CACHE | FILE_CODE=%s", file_code)
                return

            logger.info("DEBUG | CLONE_CALL | FILE_CODE=%s", file_code)
            cloned = await self.voe.clone(file_code)
            logger.info(
                "DEBUG | CLONE_RETURNED | FILE_CODE=%s | SUCCESS=%s",
                file_code, cloned,
            )
            if cloned:
                await self.state.mark_cloned(file_code)
        except Exception:
            logger.exception("Erreur pendant le traitement de %s", item.url)
        finally:
            await self.state.finish_content(item.url)

    async def run_episodes(self) -> None:
        source_url = SOURCE_URLS["episodes"]
        html = await self._fetch_text(source_url)
        logger.info("DEBUG | EPISODES_HTML_RECEIVED | SIZE=%s", len(html))
        items = parse_home_episodes(html, source_url)
        logger.info("DEBUG | EPISODES_DETECTED | COUNT=%s", len(items))

        for episode, published_at in items:
            recent, age_seconds = is_recent_enough(published_at)
            action = "PROCESS" if recent else "IGNORE"
            logger.info(
                "DEBUG | EPISODE_ITEM | TITLE=%s | URL=%s | PUBLISHED=%s | AGE_SECONDS=%s | ACTION=%s",
                episode.title, episode.url, published_at, age_seconds, action,
            )
            if not recent:
                continue
            await self._process_content(episode, age_seconds)

    async def _run_feed(self, pipeline_name: str) -> None:
        source_url = SOURCE_URLS[pipeline_name]
        xml_text = await self._fetch_text(source_url)
        logger.info(
            "DEBUG | XML_RECEIVED | TYPE=%s | SIZE=%s",
            pipeline_name, len(xml_text),
        )
        items = parse_feed(xml_text, source_url, pipeline_name)
        logger.info(
            "DEBUG | XML_PARSED | TYPE=%s | ITEMS_FOUND=%s",
            pipeline_name, len(items),
        )

        for content in items:
            recent, age_seconds = is_recent_enough(content.published_at)
            action = "PROCESS" if recent else "IGNORE"
            logger.info(
                "DEBUG | XML_ITEM | TYPE=%s | TITLE=%s | URL=%s | PUBLISHED=%s | AGE_SECONDS=%s | ACTION=%s",
                pipeline_name, content.title, content.url, content.published_at, age_seconds, action,
            )
            if not recent:
                continue

            if pipeline_name in {"movies"}:
                await self._process_content(
                    EpisodeItem(title=content.title, url=content.url),
                    age_seconds,
                )
                continue

            await self._process_series(content, age_seconds)

    async def _process_series(self, content: ContentItem, age_seconds: int | None) -> None:
        if not await self.state.begin_content(content.url):
            logger.info("Série déjà en cours dans un autre cycle : %s", content.url)
            return

        try:
            logger.info(
                "DEBUG | SERIES_PAGE_PROCESS | TYPE=%s | TITLE=%s | URL=%s",
                content.source_type, content.title, content.url,
            )
            episodes = await self.scraper.get_series_episodes(content.url)
            logger.info(
                "DEBUG | SERIES_EPISODES_EXTRACTED | TITLE=%s | COUNT=%s",
                content.title, len(episodes),
            )
            for episode in episodes:
                logger.info(
                    "DEBUG | SERIES_EPISODE_ITEM | TITLE=%s | URL=%s",
                    episode.title, episode.url,
                )
                await self._process_content(episode, age_seconds)
        except Exception:
            logger.exception("Erreur pendant la série %s", content.url)
        finally:
            await self.state.finish_content(content.url)

    async def run_pipeline(self, pipeline_name: str) -> None:
        logger.info("Début du pipeline %s", pipeline_name)
        try:
            if pipeline_name == "episodes":
                await self.run_episodes()
            else:
                await self._run_feed(pipeline_name)
        except Exception:
            logger.exception("Erreur dans le pipeline %s", pipeline_name)
        finally:
            logger.info("Fin du pipeline %s", pipeline_name)


async def launch_cycle(runner: PipelineRunner, cycle_number: int) -> list[asyncio.Task]:
    names = ("episodes", "movies", "series", "animes")
    tasks = []
    for name in names:
        task = asyncio.create_task(
            runner.run_pipeline(name),
            name=f"cycle-{cycle_number}-{name}",
        )
        tasks.append(task)
    logger.info("Cycle %s lancé : 4 pipelines", cycle_number)
    return tasks
