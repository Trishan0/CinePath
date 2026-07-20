from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.models import (
    AgentRequest,
    AgentResponse,
    Constraints,
    Movie,
    Recommendation,
    ScorePart,
    Source,
    TraceStep,
)


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class ResearchedRecommendation(BaseModel):
    title: str = Field(description="Official title of the movie or series")
    year: int | None = Field(description="Release year if verified")
    content_type: str = Field(description="Film or Series")
    episode_count: int | None = Field(description="Episode count for a series when verified")
    runtime_minutes: int | None = Field(description="Film runtime or approximate episode runtime")
    language: str = Field(description="Primary language")
    genres: list[str] = Field(description="One to three genres")
    synopsis: str = Field(description="A concise factual premise without spoilers")
    fit_score: int = Field(ge=0, le=100, description="How well it fits the user's request")
    reasons: list[str] = Field(description="Two or three request-specific reasons")
    tradeoff: str | None = Field(description="One meaningful caveat, or null")
    streaming_services: list[str] = Field(
        description="Only services verified for the requested country; empty if not verified"
    )


class ResearchedResult(BaseModel):
    summary: str = Field(description="One sentence naming the best match and why")
    country: str = Field(description="Country used for availability research")
    viewer_count: int | None = None
    max_runtime: int | None = None
    excluded_genres: list[str] = Field(default_factory=list)
    reference_titles: list[str] = Field(default_factory=list)
    preference_tags: list[str] = Field(default_factory=list)
    recommendations: list[ResearchedRecommendation] = Field(min_length=1, max_length=3)


class GroundedMovieAgent:
    """Real-world movie discovery using Gemini and Google Search grounding."""

    model = "gemini-2.5-flash"

    def __init__(self) -> None:
        self._client: genai.Client | None = None

    @property
    def client(self) -> genai.Client:
        if self._client is None:
            if not (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):
                raise RuntimeError("GOOGLE_API_KEY is not configured. Add it to .env and restart CinePath.")
            self._client = genai.Client()
        return self._client

    async def run(self, request: AgentRequest) -> AgentResponse:
        trace = [TraceStep(
            tool="understand_goal",
            label="Understood the viewing request",
            detail="Identified the titles, format, mood, and constraints expressed in natural language.",
        )]

        grounded_response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=self._research_prompt(request),
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
                max_output_tokens=2400,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        if not grounded_response.text:
            raise RuntimeError("Gemini returned no grounded research for this request.")

        sources = self._extract_sources(grounded_response)
        trace.append(TraceStep(
            tool="google_search",
            label="Researched the live web",
            detail=f"Grounded the search with {len(sources)} current web source{'s' if len(sources) != 1 else ''}.",
        ))

        structured = self._parse_grounded_result(grounded_response.text)
        trace.append(TraceStep(
            tool="validate_facts",
            label="Validated recommendation details",
            detail="Validated the grounded output against CinePath's strict recommendation schema.",
        ))
        trace.append(TraceStep(
            tool="rank_matches",
            label="Ranked the strongest matches",
            detail="Balanced similarity, stated constraints, availability evidence, and meaningful trade-offs.",
        ))

        constraints = Constraints(
            country=structured.country,
            max_runtime=structured.max_runtime,
            excluded_genres=structured.excluded_genres,
            reference_movies=structured.reference_titles,
            desired_tags=structured.preference_tags,
            subtitle_preference=request.subtitle_preference or "unclear",
            viewer_count=structured.viewer_count,
        )
        wants_availability = bool(re.search(
            r"\b(?:where (?:can|to) (?:i |we )?watch|available|availability|stream(?:ing)?|netflix|prime|hulu|disney\+)\b",
            request.message,
            re.IGNORECASE,
        ))
        recommendations = [
            self._to_recommendation(item, include_availability=wants_availability)
            for item in structured.recommendations
        ]
        return AgentResponse(
            status="complete",
            summary=structured.summary,
            constraints=constraints,
            trace=trace,
            recommendations=recommendations,
            sources=sources,
            live=True,
            data_notice=(
                "Live recommendations are grounded with Google Search. Streaming catalogs change; "
                "confirm availability in the service before subscribing."
            ),
        )

    def _research_prompt(self, request: AgentRequest) -> str:
        subtitle_context = (
            f"The user answered the subtitle clarification: {request.subtitle_preference}."
            if request.subtitle_preference else ""
        )
        return f"""
You are CinePath's real-time film and television research agent. Today is {date.today().isoformat()}.

USER REQUEST:
{request.message}

{subtitle_context}

Use Google Search extensively. Recommend the three strongest real movies, television series,
K-dramas, anime, documentaries, or other screen works that actually match the request. This must
work for arbitrary natural-language discovery requests, not a predefined catalog.

Research and report:
- official title, release year, format, primary language, genres, runtime or episode runtime;
- why each candidate specifically matches the user's references, mood, and constraints;
- current streaming availability in the requested country, citing current sources;
- a meaningful trade-off for each candidate.

If no country is given, use Sri Lanka as the availability context and state that assumption.
Treat explicit exclusions and runtime limits as hard constraints. Do not recommend a title that
violates them. Never invent a streaming service: if regional availability cannot be verified,
say it is unverified. Prefer authoritative sources and established entertainment databases.
Return three candidates when enough verified matches exist.

Return ONLY a valid JSON object matching this JSON Schema. Do not use Markdown fences, citation
markers, commentary, or fields that are not in the schema. Facts must still come from Google Search;
the application separately reads source attribution from grounding metadata.

JSON SCHEMA:
{json.dumps(ResearchedResult.model_json_schema(), separators=(',', ':'))}
""".strip()

    @staticmethod
    def _parse_grounded_result(text: str) -> ResearchedResult:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return ResearchedResult.model_validate_json(cleaned)
        except Exception as first_error:
            start, end = cleaned.find("{"), cleaned.rfind("}")
            if start >= 0 and end > start:
                try:
                    return ResearchedResult.model_validate_json(cleaned[start:end + 1])
                except Exception:
                    pass
            raise RuntimeError("Gemini's grounded result did not match the recommendation schema.") from first_error

    @staticmethod
    def _extract_sources(response) -> list[Source]:
        metadata = response.candidates[0].grounding_metadata if response.candidates else None
        chunks = metadata.grounding_chunks if metadata else None
        found: list[Source] = []
        seen: set[str] = set()
        for chunk in chunks or []:
            web = getattr(chunk, "web", None)
            if not web or not web.uri or web.uri in seen:
                continue
            seen.add(web.uri)
            found.append(Source(title=web.title or "Web source", url=web.uri))
        return found[:8]

    @staticmethod
    def _to_recommendation(item: ResearchedRecommendation,
                           include_availability: bool = True) -> Recommendation:
        slug = re.sub(r"[^a-z0-9]+", "-", item.title.lower()).strip("-")
        digest = hashlib.sha256(item.title.encode()).hexdigest()
        hue = int(digest[:4], 16) % 360
        content_type = "Series" if item.content_type.lower() in {"series", "tv series", "television series"} else "Film"
        movie = Movie(
            id=slug,
            title=item.title,
            year=item.year,
            runtime=item.runtime_minutes,
            language=item.language,
            genres=item.genres,
            tags=[],
            synopsis=item.synopsis,
            services={},
            color=f"hsl({hue} 38% 42%)",
            content_type=content_type,
            episode_count=item.episode_count,
        )
        return Recommendation(
            movie=movie,
            score=item.fit_score,
            score_parts=[ScorePart(label="Request fit", value=item.fit_score, maximum=100)],
            reasons=item.reasons[:3],
            tradeoff=item.tradeoff,
            available_on=item.streaming_services if include_availability else [],
        )


movie_night_agent = GroundedMovieAgent()
