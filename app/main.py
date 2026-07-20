from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent import movie_night_agent
from app.models import AgentRequest, AgentResponse, WatchlistRequest, WatchlistResponse


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="CinePath", version="0.1.0",
              description="A movie discovery and group decision agent.")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/recommend", response_model=AgentResponse)
async def recommend(request: AgentRequest) -> AgentResponse:
    try:
        return await movie_night_agent.run(request)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Live recommendation failed: {exc}") from exc


@app.post("/api/watchlist", response_model=WatchlistResponse)
async def save_to_watchlist(request: WatchlistRequest) -> WatchlistResponse:
    return WatchlistResponse(saved=True, movie_id=request.movie_id,
                             message=f"{request.title} is saved for movie night.")
