"""Docker Desktop networking to Telegram is flaky: prefer IPv4 and retry failed connects."""
import asyncio
import logging
import socket

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError

logger = logging.getLogger(__name__)

ATTEMPTS = 4
PAUSE_SECONDS = 1


async def retry_connect(make_request, bot, method):
    """Retry only when no connection was made, so a message is never delivered twice."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return await make_request(bot, method)
        except TelegramNetworkError as error:
            if attempt == ATTEMPTS or "ClientConnectorError" not in str(error):
                raise
            logger.warning("Cannot connect to Telegram, attempt %s of %s", attempt, ATTEMPTS)
            await asyncio.sleep(PAUSE_SECONDS)


def make_session():
    session = AiohttpSession()
    # aiogram has no public option for the address family.
    session._connector_init["family"] = socket.AF_INET
    session.middleware(retry_connect)
    return session
