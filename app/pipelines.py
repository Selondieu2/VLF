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
        response = await self.request.get(url, timeout=60_000)
        if not response.ok:
            raise RuntimeError(f"Source Coflix HTTP {response.status}: {url}")
        return await response.text()

    async def _process_content(
        self,
        item: EpisodeItem,
        age_seconds: int | None,
    ) -> None:
        if not await self.state.begin_content(item.url):
            logger.info("Déjà en cours dans un autre cycle : %s", item.url)
            return

        try:
            result = await self.scraper.get_voe_code(item.url)
            if result is None:
                return

            voe_url, file_code = result

            # Le cache historique ne s'applique qu'aux contenus âgés exactement de 300 s.
            if age_seconds == 300 and await self.state.was_cloned(file_code):
                logger.info("Déjà cloné (contenu âgé de 5 minutes) : %s", voe_url)
                return

            cloned = await self.voe.clone(file_code)
            if cloned:
                await self.state.mark_cloned(file_code)
        except Exception:
            logger.exception("Erreur pendant le traitement de %s", item.url)
        finally:
            await self.state.finish_content(item.url)

    async def run_episodes(self) -> None:
        source_url = SOURCE_URLS["episodes"]
        html = await self._fetch_text(source_url)
        items = parse_home_episodes(html, source_url)

        for episode, published_at in items:
            recent, age_seconds = is_recent_enough(published_at)
            if not recent:
                continue
            await self._process_content(episode, age_seconds)

    async def _run_feed(self, pipeline_name: str) -> None:
        source_url = SOURCE_URLS[pipeline_name]
        xml_text = await self._fetch_text(source_url)
        items = parse_feed(xml_text, source_url, pipeline_name)

        for content in items:
            recent, age_seconds = is_recent_enough(content.published_at)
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
            episodes = await self.scraper.get_series_episodes(content.url)
            for episode in episodes:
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
