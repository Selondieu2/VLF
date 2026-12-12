import logging
from playwright.async_api import APIRequestContext

from app.state import VoeRateLimiter

logger = logging.getLogger(__name__)

VOE_CLONE_URL = "https://voe.sx/api/file/clone"


class VoeClient:
    def __init__(
        self,
        request: APIRequestContext,
        api_key: str,
        rate_limiter: VoeRateLimiter,
    ) -> None:
        self.request = request
        self.api_key = api_key
        self.rate_limiter = rate_limiter

    async def clone(self, file_code: str) -> bool:
        await self.rate_limiter.wait_turn()

        response = await self.request.get(
            VOE_CLONE_URL,
            params={
                "key": self.api_key,
                "file_code": file_code,
                "fld_id": "0",
            },
            timeout=30_000,
        )

        body = await response.text()
        try:
            data = await response.json()
        except Exception:
            logger.error("Réponse VOE non JSON (HTTP %s) : %s", response.status, body[:500])
            return False

        success = response.ok and data.get("success") is True
        if success:
            logger.info("Clonage VOE réussi : %s", file_code)
            return True

        logger.warning(
            "Clonage VOE refusé pour %s (HTTP %s) : %s",
            file_code,
            response.status,
            data.get("message") or data.get("msg") or body[:300],
        )
        return False
