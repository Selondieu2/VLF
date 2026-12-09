import asyncio
import time


class SharedState:
    """État volatile partagé par tous les pipelines et tous les cycles."""

    def __init__(self) -> None:
        self.cloned_file_codes: set[str] = set()
        self.in_progress: set[str] = set()
        self._lock = asyncio.Lock()

    async def begin_content(self, content_url: str) -> bool:
        async with self._lock:
            if content_url in self.in_progress:
                return False
            self.in_progress.add(content_url)
            return True

    async def finish_content(self, content_url: str) -> None:
        async with self._lock:
            self.in_progress.discard(content_url)

    async def was_cloned(self, file_code: str) -> bool:
        async with self._lock:
            return file_code in self.cloned_file_codes

    async def mark_cloned(self, file_code: str) -> None:
        async with self._lock:
            self.cloned_file_codes.add(file_code)


class VoeRateLimiter:
    """Sérialise les appels API VOE à environ trois requêtes par seconde."""

    def __init__(self, minimum_interval: float = 0.34) -> None:
        self.minimum_interval = minimum_interval
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    async def wait_turn(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self.minimum_interval - (now - self._last_request)
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_request = time.monotonic()
