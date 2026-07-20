import json
from unittest import TestCase

from app.agent import GroundedMovieAgent, ResearchedResult


class GroundedMovieAgentTests(TestCase):
    def setUp(self):
        self.payload = {
            "summary": "A current grounded match.",
            "country": "Sri Lanka",
            "viewer_count": None,
            "max_runtime": None,
            "excluded_genres": [],
            "reference_titles": ["Business Proposal"],
            "preference_tags": ["workplace romance"],
            "recommendations": [{
                "title": "A Researched Series", "year": 2025, "content_type": "Series",
                "episode_count": 12, "runtime_minutes": 60, "language": "Korean",
                "genres": ["Romance", "Comedy"], "synopsis": "A verified premise.",
                "fit_score": 91, "reasons": ["Matches the requested workplace romance."],
                "tradeoff": "Subtitles required", "streaming_services": ["Netflix"],
            }],
        }

    def test_parses_schema_valid_grounded_json(self):
        result = GroundedMovieAgent._parse_grounded_result(json.dumps(self.payload))
        self.assertIsInstance(result, ResearchedResult)
        self.assertEqual(result.recommendations[0].title, "A Researched Series")

    def test_accepts_json_fence_but_rejects_unstructured_text(self):
        result = GroundedMovieAgent._parse_grounded_result(
            "```json\n" + json.dumps(self.payload) + "\n```"
        )
        self.assertEqual(result.country, "Sri Lanka")
        with self.assertRaises(RuntimeError):
            GroundedMovieAgent._parse_grounded_result("Here are some random movies")

    def test_converts_dynamic_result_without_catalog_lookup(self):
        researched = ResearchedResult.model_validate(self.payload)
        recommendation = GroundedMovieAgent._to_recommendation(researched.recommendations[0])
        self.assertEqual(recommendation.movie.title, "A Researched Series")
        self.assertEqual(recommendation.movie.id, "a-researched-series")
        self.assertEqual(recommendation.available_on, ["Netflix"])

    def test_can_hide_unrequested_availability(self):
        researched = ResearchedResult.model_validate(self.payload)
        recommendation = GroundedMovieAgent._to_recommendation(
            researched.recommendations[0], include_availability=False
        )
        self.assertEqual(recommendation.available_on, [])
