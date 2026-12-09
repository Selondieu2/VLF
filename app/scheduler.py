import asyncio
import logging
import time

from app.config import CHECK_INTERVAL_SECONDS
from app.pipelines import PipelineRunner, launch_cycle

logger = logging.getLogger(__name__)


async def run_scheduler(
    runner: PipelineRunner,
    active_tasks: set[asyncio.Task],
) -> None:
    """Lance 4 tâches à chaque échéance fixe sans attendre les cycles précédents."""
    cycle_number = 0
    next_deadline = time.monotonic()

    while True:
        cycle_number += 1
        tasks = await launch_cycle(runner, cycle_number)

        for task in tasks:
            active_tasks.add(task)
            task.add_done_callback(active_tasks.discard)

        next_deadline += CHECK_INTERVAL_SECONDS
        delay = max(0.0, next_deadline - time.monotonic())
        await asyncio.sleep(delay)
