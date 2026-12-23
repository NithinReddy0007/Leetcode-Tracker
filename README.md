# LeetCode practice logbook

A private, local tracker for one LeetCode account. The backend stores profile
history in SQLite, labels patterns from an editable taxonomy, and selects
recommendations from unsolved problems using OR-Tools CP-SAT.

## Run on Windows

1. Copy `.env.example` to `.env`.
2. Set `LEETCODE_SESSION` and `LEETCODE_CSRF` in `.env` for full history sync.
   Never paste cookie values into the web app or commit `.env`.
3. From the repository root, run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run.ps1
   ```

The script installs missing dependencies, builds the frontend, then starts
FastAPI on `127.0.0.1:8000`. Open <http://127.0.0.1:8000>. Stop with Ctrl+C.
The SQLite database lives at `backend/data/leetcode.db` and is not reset when
the app starts.

Enter your LeetCode username in Settings. Cookies stay in the backend process.
The account start date is optional; the oldest imported or synced submission
is used and labelled as a fallback when no date is entered.

## Import fallback

Settings accepts JSON and CSV files. JSON uses this shape:

```json
{
  "history_complete": true,
  "problems": [
    {
      "slug": "example-problem",
      "title": "Example Problem",
      "difficulty": "Medium",
      "is_premium": false,
      "topicTags": [{ "slug": "array", "name": "Array" }]
    }
  ],
  "submissions": [
    {
      "id": "123456",
      "titleSlug": "example-problem",
      "statusDisplay": "Accepted",
      "timestamp": 1735689600,
      "lang": "python3"
    }
  ]
}
```

Timestamps may be UTC epoch seconds or ISO datetimes with a timezone. CSV needs
`id`, `titleSlug`, `statusDisplay`, and `timestamp` columns. Unknown problems
need title, difficulty, and premium status in JSON metadata. Mark an import as
complete only when it contains your full submission history. Duplicate
submission IDs are ignored.

## Recommendation rules

Scoring weights, 45-day pattern half-life, candidate pool, CP-SAT time limit,
and feedback adjustments live in
[`backend/app/recommendation_config.json`](backend/app/recommendation_config.json).
The editable pattern taxonomy lives in
[`backend/app/pattern_taxonomy.json`](backend/app/pattern_taxonomy.json).

Recommendations use real solved history, only unsolved problems with selected
concepts, and exclude premium problems by default. Exact difficulty counts are
hard constraints. The solver balances total concept assignments, then
difficulty assignments, score, and known near-duplicate links/topic overlap.
If the candidate pool cannot satisfy counts, the app reports the shortage and
does not relax constraints. Statement text is reduced to cached term counts;
raw statements and accepted source code are not stored.

## Development and tests

```powershell
python -m pytest -v
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

For frontend development, start the API with
`python -m uvicorn backend.app.api:app --host 127.0.0.1 --port 8000`, then run
`npm --prefix frontend run dev`. Vite proxies `/api` to the local backend.

## Deployment limitation

GitHub Pages hosts static files only. It cannot run FastAPI, SQLite, cookies,
or background sync. The deployed page is therefore not a functioning backend
copy of this application. Public hosting requires a separately deployed
FastAPI service and a persistent database, plus a frontend API base URL;
cookies and credentials must stay on that backend host. The GitHub Pages
workflow intentionally publishes static frontend assets only for local-only use.
