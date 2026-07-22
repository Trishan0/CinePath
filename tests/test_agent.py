import json
from unittest import TestCase

from app.agent import GroundedMovieAgent, QueryIntent, ResearchedRecommendation, ResearchedResult
from app.models import AgentRequest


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

    def test_understand_query_extracts_controls(self):
        request = AgentRequest(
            message="Need 5 Bollywood thriller movies like Drishyam. No horror, under 130 minutes with exact similar vibe.",
            strict_similarity=True,
        )
        intent = GroundedMovieAgent()._understand_query(request)
        self.assertEqual(intent.desired_count, 5)
        self.assertIn("Bollywood", intent.industries)
        self.assertIn("thriller", [item.lower() for item in intent.include_genres])
        self.assertIn("horror", [item.lower() for item in intent.exclude_genres])
        self.assertEqual(intent.max_runtime, 130)
        self.assertTrue(intent.strict_similarity)

    def test_applies_hard_filters(self):
        agent = GroundedMovieAgent()
        intent = QueryIntent(
            content_types=["Film"],
            industries=["Bollywood"],
            include_genres=["thriller"],
            exclude_genres=["horror"],
            strict_similarity=True,
            max_runtime=140,
        )
        candidates = [
            ResearchedRecommendation(
                title="Fit Title", year=2024, content_type="Film", industry="Bollywood",
                episode_count=None, runtime_minutes=130, language="Hindi", genres=["Thriller"],
                synopsis="s", fit_score=90, reasons=["r1"], tradeoff=None, streaming_services=[],
            ),
            ResearchedRecommendation(
                title="Wrong Type", year=2024, content_type="Series", industry="Bollywood",
                episode_count=8, runtime_minutes=40, language="Hindi", genres=["Thriller"],
                synopsis="s", fit_score=95, reasons=["r1"], tradeoff=None, streaming_services=[],
            ),
            ResearchedRecommendation(
                title="Too Weak", year=2024, content_type="Film", industry="Bollywood",
                episode_count=None, runtime_minutes=120, language="Hindi", genres=["Thriller"],
                synopsis="s", fit_score=70, reasons=["r1"], tradeoff=None, streaming_services=[],
            ),
        ]
        filtered, excluded = agent._apply_hard_filters(candidates, intent)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].title, "Fit Title")
        self.assertEqual(excluded, 2)
