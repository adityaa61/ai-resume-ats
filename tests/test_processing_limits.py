"""Verify heavy requests serialize while health checks remain responsive."""
import asyncio
import unittest

from fastapi import Depends, FastAPI, HTTPException
import httpx

from backend.core.limits import processing_slot


class ProcessingLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_heavy_work_serializes_without_blocking_health(self):
        app = FastAPI()
        entered = asyncio.Event()
        release = asyncio.Event()
        active = 0
        peak = 0

        @app.get('/work', dependencies=[Depends(processing_slot)])
        async def work():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            entered.set()
            try:
                await release.wait()
            finally:
                active -= 1
            return {'done': True}

        @app.get('/health')
        async def health():
            return {'healthy': True}

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as client:
            first = asyncio.create_task(client.get('/work'))
            second = None
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                second = asyncio.create_task(client.get('/work'))
                response = await asyncio.wait_for(client.get('/health'), timeout=5)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(second.done())
                release.set()
                responses = await asyncio.wait_for(asyncio.gather(first, second), timeout=5)
                self.assertTrue(all(item.status_code == 200 for item in responses))
                self.assertEqual(peak, 1)
            finally:
                release.set()
                await asyncio.gather(*(task for task in (first, second) if task), return_exceptions=True)

    async def test_failed_request_releases_processing_slot(self):
        app = FastAPI()

        @app.get('/work', dependencies=[Depends(processing_slot)])
        async def work(fail: bool = False):
            if fail:
                raise HTTPException(422, 'Invalid document')
            return {'done': True}

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as client:
            self.assertEqual((await client.get('/work?fail=true')).status_code, 422)
            response = await asyncio.wait_for(client.get('/work'), timeout=5)
            self.assertEqual(response.status_code, 200)


if __name__ == '__main__':
    unittest.main()
