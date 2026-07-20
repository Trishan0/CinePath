from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import AgentResponse, Constraints


class ApiTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_health(self):
        response = await self.client.get("/health")
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_recommendation_endpoint(self):
        result = AgentResponse(status="complete", summary="Grounded result",
                               constraints=Constraints(), trace=[], recommendations=[],
                               sources=[], live=True, data_notice="Live")
        with patch("app.main.movie_night_agent.run", new=AsyncMock(return_value=result)):
            response = await self.client.post("/api/recommend", json={
                "message": "Recommend a current Korean drama.",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "complete")
        self.assertTrue(response.json()["live"])

    async def test_watchlist_accepts_a_dynamic_title(self):
        response = await self.client.post("/api/watchlist", json={
            "movie_id": "dynamic-title", "title": "Dynamic Title"
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["movie_id"], "dynamic-title")
