from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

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

KNOWN_GENRES = {
    "action", "adventure", "comedy", "crime", "drama", "family", "fantasy", "history",
    "horror", "mystery", "romance", "sci-fi", "science fiction", "thriller", "war",
    "western", "animation", "musical", "documentary", "biography", "sports",
}
INDUSTRY_ALIASES = {"bollywood": "Bollywood", "hollywood": "Hollywood", "kollywood": "Kollywood"}


class QueryIntent(BaseModel):
    desired_count: int = Field(default=3, ge=1, le=10)
    country: str = "Sri Lanka"
    content_types: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    include_genres: list[str] = Field(default_factory=list)
    exclude_genres: list[str] = Field(default_factory=list)
    max_runtime: int | None = None
    strict_similarity: bool = False
    reference_titles: list[str] = Field(default_factory=list)
    preference_tags: list[str] = Field(default_factory=list)
    availability_requested: bool = False


class ResearchedRecommendation(BaseModel):
    title: str = Field(description="Official title of the movie or series")
    year: int | None = Field(description="Release year if verified")
    content_type: str = Field(description="Film or Series")
    industry: str | None = Field(default=None, description="Hollywood, Bollywood, Kollywood, or closest fit")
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
    source_confidence: int | None = Field(default=None, ge=0, le=100)


class ResearchedResult(BaseModel):
    summary: str = Field(description="One sentence naming the best match and why")
    country: str = Field(description="Country used for availability research")
    viewer_count: int | None = None
    max_runtime: int | None = None
    excluded_genres: list[str] = Field(default_factory=list)
    reference_titles: list[str] = Field(default_factory=list)
    preference_tags: list[str] = Field(default_factory=list)
    recommendations: list[ResearchedRecommendation] = Field(min_length=1, max_length=15)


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
        intent = self._understand_query(request)
        trace = [TraceStep(
            tool="understand_goal",
            label="Converted request into hard filters",
            detail=(
                f"Targeting {intent.desired_count} title(s) with strict filters for type, genre, industry, runtime, "
                "and similarity where requested."
            ),
        )]

        candidate_target = min(max(intent.desired_count * 2, 6), 15)
        grounded_response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=self._research_prompt(request, intent, candidate_target),
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
                max_output_tokens=3200,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        if not grounded_response.text:
            raise RuntimeError("Gemini returned no grounded research for this request.")

        sources = self._extract_sources(grounded_response)
        source_mix = self._classify_sources(sources)
        trace.append(TraceStep(
            tool="google_search",
            label="Researched the live web",
            detail=(
                f"Grounded the search with {len(sources)} source(s), including "
                f"{'Reddit/community' if source_mix['community'] else 'no community source'} and "
                f"{'review/editorial' if source_mix['review'] else 'limited review source'} coverage."
            ),
        ))

        structured = self._parse_grounded_result(grounded_response.text)
        trace.append(TraceStep(
            tool="validate_facts",
            label="Validated recommendation details",
            detail="Validated grounded output against CinePath's recommendation schema.",
        ))

        filtered, excluded = self._apply_hard_filters(structured.recommendations, intent)
        filter_notes: list[str] = []
        if excluded:
            filter_notes.append(f"Filtered out {excluded} candidate(s) that violated hard constraints.")
        if len(sources) < 2:
            filter_notes.append("Source coverage is thin for this run; verify availability before subscribing.")
        if not source_mix["community"] or not source_mix["review"]:
            filter_notes.append("Source diversity is partial; results still prioritize verified and high-confidence matches.")
        if not filtered:
            filtered = structured.recommendations
            filter_notes.append("No candidates survived all hard filters, so closest verified matches are shown.")

        ranked = self._rerank(filtered, intent)
        shortlisted = ranked[: intent.desired_count]
        if len(shortlisted) < intent.desired_count:
            filter_notes.append(
                f"Only {len(shortlisted)} title(s) met quality and filter rules for the requested scope."
            )

        recommendations = [
            self._to_recommendation(
                item,
                include_availability=intent.availability_requested,
                matched_filters=self._matched_filters(item, intent),
            )
            for item in shortlisted
        ]
        trace.append(TraceStep(
            tool="rank_matches",
            label="Ranked and filtered candidates",
            detail=(
                "Applied hard filters first, then reranked remaining candidates by fit score, "
                "strict similarity, and filter adherence."
            ),
        ))

        constraints = Constraints(
            country=intent.country or structured.country,
            max_runtime=intent.max_runtime or structured.max_runtime,
            excluded_genres=sorted(set(intent.exclude_genres) | set(structured.excluded_genres)),
            included_genres=intent.include_genres,
            reference_movies=list(dict.fromkeys(intent.reference_titles + structured.reference_titles)),
            desired_tags=list(dict.fromkeys(intent.preference_tags + structured.preference_tags)),
            industries=intent.industries,
            content_types=intent.content_types,
            strict_similarity=intent.strict_similarity,
            requested_count=intent.desired_count,
            returned_count=len(recommendations),
            subtitle_preference=request.subtitle_preference or "unclear",
            viewer_count=structured.viewer_count,
        )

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
            filter_notes=filter_notes,
        )

    def _research_prompt(self, request: AgentRequest, intent: QueryIntent, candidate_target: int) -> str:
        subtitle_context = (
            f"The user answered the subtitle clarification: {request.subtitle_preference}."
            if request.subtitle_preference else ""
        )
        return f"""
You are CinePath's real-time film and television research agent. Today is {date.today().isoformat()}.

USER REQUEST:
{request.message}

STRUCTURED CONSTRAINTS:
{intent.model_dump_json()}

{subtitle_context}

Use Google Search extensively and return {candidate_target} strong candidates to allow downstream filtering.
Support films and TV series, including Bollywood, Hollywood, and Kollywood options when requested.

Rules:
- Treat runtime, exclusions, content type, and industry constraints as hard constraints.
- Prioritize exactly similar titles when strict similarity is true.
- Include both community signals (for example Reddit) and review/editorial sources when possible.
- Never invent streaming availability; leave streaming_services empty when unverified.
- source_confidence should reflect evidence quality and cross-source agreement.

Return ONLY a valid JSON object matching this JSON Schema. Do not use Markdown fences, citation
markers, commentary, or fields that are not in the schema. Facts must come from Google Search;
the application reads source attribution from grounding metadata.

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
        return found[:12]

    @staticmethod
    def _classify_sources(sources: list[Source]) -> dict[str, bool]:
        review_domains = ("imdb.com", "rottentomatoes.com", "metacritic.com", "letterboxd.com")

        def hostname(url: str) -> str:
            return (urlparse(url).hostname or "").lower()

        def matches_domain(host: str, domain: str) -> bool:
            return host == domain or host.endswith(f".{domain}")

        community = any(matches_domain(hostname(item.url), "reddit.com") for item in sources)
        review = any(
            any(matches_domain(hostname(item.url), domain) for domain in review_domains)
            for item in sources
        )
        return {"community": community, "review": review}

    def _understand_query(self, request: AgentRequest) -> QueryIntent:
        lowered = request.message.lower()
        desired_count = request.desired_count or 3
        if request.desired_count is None:
            explicit_count = re.search(
                r"\b(\d{1,2})\b(?:\s+\w+){0,4}\s+(?:movie|movies|film|films|series|shows|titles|suggestions?)\b",
                lowered,
            )
            if explicit_count:
                desired_count = max(1, min(10, int(explicit_count.group(1))))
            elif "more suggestions" in lowered or "more recommendations" in lowered:
                desired_count = 6

        content_types: list[str] = list(request.content_types)
        if not content_types:
            if re.search(r"\b(series|tv|show|shows)\b", lowered):
                content_types.append("Series")
            if re.search(r"\b(movie|movies|film|films)\b", lowered):
                content_types.append("Film")

        industries = list(request.industries)
        if not industries:
            industries = [
                canonical for alias, canonical in INDUSTRY_ALIASES.items()
                if re.search(rf"\b{alias}\b", lowered)
            ]

        include_genres = self._genres_from_text(lowered, request.include_genres)
        exclude_genres = self._excluded_genres_from_text(lowered, request.exclude_genres)
        max_runtime = self._runtime_from_text(lowered)
        strict_similarity = request.strict_similarity or bool(
            re.search(r"\b(exact(?:ly)? similar|very similar|closest match|same vibe)\b", lowered)
        )
        reference_titles = self._reference_titles_from_text(request.message)
        availability_requested = bool(re.search(
            r"\b(?:where (?:can|to) (?:i |we )?watch|available|availability|stream(?:ing)?|netflix|prime|hulu|disney\+)\b",
            lowered,
            re.IGNORECASE,
        ))
        return QueryIntent(
            desired_count=desired_count,
            content_types=content_types,
            industries=industries,
            include_genres=include_genres,
            exclude_genres=exclude_genres,
            max_runtime=max_runtime,
            strict_similarity=strict_similarity,
            reference_titles=reference_titles,
            availability_requested=availability_requested,
        )

    @staticmethod
    def _genres_from_text(lowered: str, explicit: list[str]) -> list[str]:
        found = {genre for genre in KNOWN_GENRES if re.search(rf"\b{re.escape(genre)}\b", lowered)}
        merged = [g.strip() for g in explicit if g.strip()]
        merged.extend(sorted(found))
        unique: list[str] = []
        for genre in merged:
            if genre.lower() not in {item.lower() for item in unique}:
                unique.append(genre)
        return unique[:6]

    @staticmethod
    def _excluded_genres_from_text(lowered: str, explicit: list[str]) -> list[str]:
        excluded = [g.strip() for g in explicit if g.strip()]
        for match in re.finditer(r"\b(?:no|without|exclude)\s+([a-z\-/ ]{3,25})\b", lowered):
            candidate = match.group(1).strip()
            if candidate in KNOWN_GENRES and candidate not in excluded:
                excluded.append(candidate)
        return excluded[:6]

    @staticmethod
    def _runtime_from_text(lowered: str) -> int | None:
        minute_match = re.search(r"\bunder\s+(\d{2,3})\s*(?:min|mins|minutes)\b", lowered)
        if minute_match:
            return int(minute_match.group(1))
        hour_match = re.search(r"\bunder\s+(\d(?:\.\d)?)\s*(?:hour|hours|hr|hrs)\b", lowered)
        if hour_match:
            return int(float(hour_match.group(1)) * 60)
        return None

    @staticmethod
    def _reference_titles_from_text(message: str) -> list[str]:
        refs: list[str] = []
        for marker in ("like ", "similar to ", "such as "):
            idx = message.lower().find(marker)
            if idx < 0:
                continue
            tail = message[idx + len(marker):]
            snippet = re.split(r"[.!?;\n]", tail, maxsplit=1)[0]
            refs.extend([part.strip(" \"'") for part in re.split(r",| and ", snippet) if part.strip()])
        deduped: list[str] = []
        for ref in refs:
            if ref and ref.lower() not in {item.lower() for item in deduped}:
                deduped.append(ref)
        return deduped[:6]

    def _apply_hard_filters(
        self,
        recommendations: list[ResearchedRecommendation],
        intent: QueryIntent,
    ) -> tuple[list[ResearchedRecommendation], int]:
        filtered: list[ResearchedRecommendation] = []
        excluded = 0
        wanted_types = {self._normalize_content_type(item) for item in intent.content_types}
        wanted_industries = {item.lower() for item in intent.industries}
        wanted_includes = {item.lower() for item in intent.include_genres}
        wanted_excludes = {item.lower() for item in intent.exclude_genres}

        for item in recommendations:
            normalized_type = self._normalize_content_type(item.content_type)
            item_genres = {genre.lower() for genre in item.genres}
            item_industry = (item.industry or "").lower()

            if wanted_types and normalized_type not in wanted_types:
                excluded += 1
                continue
            if wanted_industries and item_industry not in wanted_industries:
                excluded += 1
                continue
            if intent.max_runtime and item.runtime_minutes and item.runtime_minutes > intent.max_runtime:
                excluded += 1
                continue
            if wanted_excludes and item_genres & wanted_excludes:
                excluded += 1
                continue
            if wanted_includes and not (item_genres & wanted_includes):
                excluded += 1
                continue
            if intent.strict_similarity and item.fit_score < 85:
                excluded += 1
                continue
            filtered.append(item)
        return filtered, excluded

    def _rerank(
        self,
        recommendations: list[ResearchedRecommendation],
        intent: QueryIntent,
    ) -> list[ResearchedRecommendation]:
        wanted_types = {self._normalize_content_type(item) for item in intent.content_types}
        wanted_industries = {item.lower() for item in intent.industries}
        wanted_includes = {item.lower() for item in intent.include_genres}

        def score(item: ResearchedRecommendation) -> int:
            total = item.fit_score
            if wanted_types and self._normalize_content_type(item.content_type) in wanted_types:
                total += 4
            if wanted_industries and (item.industry or "").lower() in wanted_industries:
                total += 4
            if wanted_includes and ({genre.lower() for genre in item.genres} & wanted_includes):
                total += 5
            if intent.strict_similarity and item.fit_score >= 92:
                total += 7
            if item.source_confidence:
                total += item.source_confidence // 20
            return total

        return sorted(recommendations, key=score, reverse=True)

    @staticmethod
    def _normalize_content_type(value: str) -> str:
        return "Series" if value.lower() in {"series", "tv series", "television series", "show"} else "Film"

    def _matched_filters(self, item: ResearchedRecommendation, intent: QueryIntent) -> list[str]:
        matched: list[str] = []
        if intent.industries and item.industry in intent.industries:
            matched.append(item.industry)
        item_genres = {genre.lower() for genre in item.genres}
        for genre in intent.include_genres:
            if genre.lower() in item_genres:
                matched.append(f"{genre} genre")
        if intent.strict_similarity and item.fit_score >= 85:
            matched.append("strict similarity")
        if intent.max_runtime and item.runtime_minutes and item.runtime_minutes <= intent.max_runtime:
            matched.append(f"under {intent.max_runtime} min")
        return matched[:4]

    @staticmethod
    def _to_recommendation(
        item: ResearchedRecommendation,
        include_availability: bool = True,
        matched_filters: list[str] | None = None,
    ) -> Recommendation:
        slug = re.sub(r"[^a-z0-9]+", "-", item.title.lower()).strip("-")
        digest = hashlib.sha256(item.title.encode()).hexdigest()
        hue = int(digest[:4], 16) % 360
        content_type = "Series" if item.content_type.lower() in {"series", "tv series", "television series"} else "Film"
        tags = [item.industry] if item.industry else []
        movie = Movie(
            id=slug,
            title=item.title,
            year=item.year,
            runtime=item.runtime_minutes,
            language=item.language,
            genres=item.genres,
            tags=tags,
            synopsis=item.synopsis,
            services={},
            color=f"hsl({hue} 38% 42%)",
            content_type=content_type,
            episode_count=item.episode_count,
        )
        score_parts = [ScorePart(label="Request fit", value=item.fit_score, maximum=100)]
        if item.source_confidence is not None:
            score_parts.append(ScorePart(label="Source confidence", value=item.source_confidence, maximum=100))
        return Recommendation(
            movie=movie,
            score=item.fit_score,
            score_parts=score_parts,
            reasons=item.reasons[:3],
            tradeoff=item.tradeoff,
            available_on=item.streaming_services if include_availability else [],
            source_confidence=item.source_confidence,
            matched_filters=matched_filters or [],
        )


movie_night_agent = GroundedMovieAgent()
