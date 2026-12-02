"""Keep model inference and PDF rendering from overlapping on a 512 MB instance."""
import asyncio
from collections.abc import AsyncIterator

from fastapi import Request


async def processing_slot(request: Request) -> AsyncIterator[None]:
    limiter = getattr(request.app.state, 'processing_limiter', None)
    if limiter is None:
        limiter = request.app.state.processing_limiter = asyncio.Semaphore(1)
    async with limiter:
        yield
