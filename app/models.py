from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Movie(BaseModel):
    id: str
    title: str
    year: int | None = None
    runtime: int | None = None
    language: str
    genres: list[str]
    tags: list[str]
    synopsis: str
    services: dict[str, list[str]]
    color: str
    content_type: Literal["Film", "Series"] = "Film"
    episode_count: int | None = None


class Constraints(BaseModel):
    country: str = "Sri Lanka"
    max_runtime: int | None = None
    excluded_genres: list[str] = Field(default_factory=list)
    included_genres: list[str] = Field(default_factory=list)
    reference_movies: list[str] = Field(default_factory=list)
    desired_tags: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    content_types: list[str] = Field(default_factory=list)
    strict_similarity: bool = False
    requested_count: int = 3
    returned_count: int = 0
    subtitle_preference: Literal["yes", "no", "unclear"] = "unclear"
    viewer_count: int | None = None


class TraceStep(BaseModel):
    tool: str
    label: str
    detail: str
    status: Literal["complete", "attention"] = "complete"


class ScorePart(BaseModel):
    label: str
    value: int
    maximum: int


class Recommendation(BaseModel):
    movie: Movie
    score: int
    score_parts: list[ScorePart]
    reasons: list[str]
    tradeoff: str | None = None
    available_on: list[str]
    source_confidence: int | None = None
    matched_filters: list[str] = Field(default_factory=list)


class AgentRequest(BaseModel):
    message: str = Field(min_length=3, max_length=1000)
    subtitle_preference: Literal["yes", "no"] | None = None
    desired_count: int | None = Field(default=None, ge=1, le=10)
    content_types: list[Literal["Film", "Series"]] = Field(default_factory=list)
    industries: list[Literal["Bollywood", "Hollywood", "Kollywood"]] = Field(default_factory=list)
    strict_similarity: bool = False
    include_genres: list[str] = Field(default_factory=list)
    exclude_genres: list[str] = Field(default_factory=list)


class AgentResponse(BaseModel):
    status: Literal["complete", "needs_clarification"]
    summary: str
    constraints: Constraints
    trace: list[TraceStep]
    recommendations: list[Recommendation] = Field(default_factory=list)
    clarification_question: str | None = None
    clarification_reason: str | None = None
    sources: list["Source"] = Field(default_factory=list)
    live: bool = False
    data_notice: str
    filter_notes: list[str] = Field(default_factory=list)


class Source(BaseModel):
    title: str
    url: str


class WatchlistRequest(BaseModel):
    movie_id: str
    title: str


class WatchlistResponse(BaseModel):
    saved: bool
    movie_id: str
    message: str
