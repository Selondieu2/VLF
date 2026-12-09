import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from playwright.async_api import async_playwright

from app.config import HEADERS, VOE_API_KEY
from app.pipelines import PipelineRunner
from app.scheduler import run_scheduler
from app.state import SharedState, VoeRateLimiter
from app.voe import VoeClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not VOE_API_KEY:
        raise RuntimeError("La variable d'environnement VOE_API_KEY est obligatoire.")

    playwright = await async_playwright().start()
    browser = await playwright.chromium.launch(headless=True)
    context = await browser.new_context(
        user_agent=HEADERS["User-Agent"],
        extra_http_headers={
            key: value
            for key, value in HEADERS.items()
            if key.lower() not in {"user-agent", "connection", "accept-encoding"}
        },
    )
    request = await playwright.request.new_context(
        extra_http_headers=HEADERS,
        timeout=60_000,
    )

    state = SharedState()
    rate_limiter = VoeRateLimiter()
    voe = VoeClient(request, VOE_API_KEY, rate_limiter)
    runner = PipelineRunner(request, context, voe, state)

    app.state.runner = runner
    active_cycle_tasks: set[asyncio.Task] = set()
    scheduler_task = asyncio.create_task(
        run_scheduler(runner, active_cycle_tasks),
        name="pipeline-scheduler",
    )

    try:
        yield
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass

        # Les cycles restent indépendants pendant le fonctionnement normal.
        # Ils sont annulés proprement uniquement lors de l'arrêt du service.
        for task in active_cycle_tasks:
            task.cancel()
        if active_cycle_tasks:
            await asyncio.gather(*active_cycle_tasks, return_exceptions=True)

        await request.dispose()
        await context.close()
        await browser.close()
        await playwright.stop()


app = FastAPI(title="Coflix → VOE Cloner", lifespan=lifespan)


@app.api_route("/health", methods=["GET", "HEAD"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
