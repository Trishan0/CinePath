# CinePath

CinePath is a live movie and series discovery agent. It turns an arbitrary
natural-language viewing request into current, source-backed recommendations.

The production path is intentionally not backed by a fixed title catalog:

1. The user describes any film, series, K-drama, anime, documentary, mood, or constraint.
2. Gemini interprets the viewing goal.
3. Google Search grounding retrieves current public web information.
4. The result is validated against CinePath's strict response schema.
5. The UI shows ranked recommendations, trade-offs, availability evidence, and source links.

## Setup

Create `.env` in the project root:

```env
GOOGLE_API_KEY=your_google_ai_studio_key
```

Install and run:

```bash
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000> and enter any discovery request, for example:

```text
Suggest K-dramas like Business Proposal and tell me where I can watch them in Sri Lanka.
```

## Data and reliability

- Recommendation data comes from live Gemini requests grounded with Google Search.
- CinePath does not silently fall back to a fixed catalog or fabricated result.
- If Gemini, the network, or quota is unavailable, the API returns a visible error.
- Streaming catalogs change frequently, so the interface asks users to confirm before subscribing.
- Source links returned by Google grounding are displayed beneath every shortlist.

## Test

```bash
python -m unittest discover -v
```

Tests validate schema enforcement, dynamic title conversion, and API behavior without
spending API quota. A live request can be verified through the website after configuring
the key.

## Project map

```text
app/
  agent.py       Gemini + Google Search grounded discovery agent
  models.py      validated API and recommendation schemas
  main.py        FastAPI application
static/          responsive product UI and source rendering
tests/           schema and API behavior tests
```

