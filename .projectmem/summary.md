# projectmem - leetcode

_Last updated: 2026-12-23_

## Project purpose
A private, local tracker for one LeetCode account. The backend stores profile history in SQLite, labels patterns from an editable taxonomy, and selects recommendations from unsolved problems using OR-Tools CP-SAT.

## Recent issues
- [OPEN] #0007 Frontend refresh and practice preview wiring need type-check before UI integration [frontend/src/App.tsx] (open)
  - Failed attempt: Root-level npm install left frontend dependencies absent; frontend build cannot find tsc. [frontend/package.json]
  - Failed attempt: Frontend typecheck found missing initialConcept prop and incomplete setup-profile fallback shape. [frontend/src/App.tsx]
  - Partial attempt: Fixed missing prop and profile shape; frontend typecheck and production build pass with Vite chunk-size warning. [frontend/src/App.tsx; frontend/package.json]
- [OPEN] #0005 Recommendation and API integration still has unverified scoring and pattern-stat aggregation [backend/app/recommendation_service.py; backend/app/api.py] (open)
  - Partial attempt: Corrected preview to avoid statement fetches and fixed pattern aggregation; compile and existing eight tests pass, but endpoint coverage is not added yet. [backend/app/api.py; backend/app/recommendation_service.py]
  - Partial attempt: Added CP-SAT total and per-difficulty balance objectives, shortage and overlap tests, plus API routes; backend tests and imports pass, integration remains. [backend/app/recommendation_service.py; backend/app/api.py; backend/tests/test_recommendation_service.py]
- [OPEN] #0002 LeetCode public profile API does not expose an account creation date [backend/check_leetcode_endpoints.py:42] (open)
  - Partial attempt: Probed matchedUser.profile.createdAt; live GraphQL rejects the field. Calendar only exposes active years, not registration date. [backend/check_leetcode_endpoints.py:42]
- [DONE] #0016 Second-pass review identified stale timeline responses and sync polling timeout UI state as potential genuine bugs [frontend/src/App.tsx] -> Timeline stale responses, sync timeout UI, incremental one-pass pagination, and target/replace external-failure handling now have verified fixes. [frontend/src/App.tsx;backend/app/api.py;backend/app/sync_service.py] (fixed)
- [DONE] #0015 Repository audit found sync exception/concurrency/restart, import, frontend polling/race, cache, workflow, and deployment risks [backend/app/api.py; backend/app/sync_service.py; frontend/src/App.tsx] -> Fixed Vite asset base mismatch: local build uses root assets, GitHub Pages build uses /Leetcode-Tracker/ subpath. [frontend/vite.config.ts;.github/workflows/deploy.yml] (fixed)
  - Partial attempt: Added sync exception/concurrency/restart handling, robust incremental scans, stricter imports, cache cleanup, workflow tests, and frontend response/polling guards. [backend/app/api.py;backend/app/sync_service.py;frontend/src/api.ts]
  - Partial attempt: Made Vite base configurable; local builds use root assets and GitHub Pages build uses repository subpath. [frontend/vite.config.ts;.github/workflows/deploy.yml]
- [DONE] #0014 Practice preview reports zero candidates despite nonzero unsolved concept counts in the live database [frontend/src/App.tsx] -> Uppercase Easy/Medium/Hard catalog values now normalize to UI/API names and live SQLite startup backfills legacy rows. [backend/app/difficulty.py;backend/app/database.py] (fixed)
  - Failed attempt: Added uppercase GraphQL difficulty regressions; tests reproduce zero previews, shortages, rejected imports, and missing chart counts. [backend/app/recommendation_service.py]
- [DONE] #0013 React effects triggered set-state-in-effect lint warnings in timeline and initial data loading [frontend/src/App.tsx] -> Frontend lint now passes after removing synchronous effect updates; targeted tests and typecheck pass. [frontend/src/App.tsx] (fixed)
- [DONE] #0012 LeetCode 4xx parse failures can lose HTTP status and prevent expired-cookie classification [backend/app/leetcode_client.py:query] -> LeetCode 4xx errors now preserve status so API marks rejected cookies as auth_error. [backend/app/leetcode_client.py; backend/tests/test_leetcode_client.py] (fixed)
- [DONE] #0011 Replacement refresh may return stale ORM rows from request session identity map [backend/app/api.py:replace_recommendation] -> Replacement route expires stale ORM state before serializing refreshed target. [backend/app/api.py; backend/tests/test_api.py] (fixed)
  - Failed attempt: Initial patch context did not match; no source changes made. [backend/app/api.py:replace_recommendation]
- [DONE] #0010 Recommendation scoring references PatternLabel without importing it [backend/app/recommendation_service.py:_fetch_profile_data] -> Imported PatternLabel used during recommendation scoring; all six recommendation tests pass. [backend/app/recommendation_service.py] (fixed)
- [DONE] #0009 API integration test uses separate SQLite in-memory connections across TestClient threads [backend/tests/test_api.py:TestClient SQLite fixture] -> API import integration test uses file-backed SQLite; JSON and CSV duplicate-id behavior passes. [backend/tests/test_api.py] (fixed)
- [DONE] #0008 Recommendation shortlist can grow by candidates per concept and make CP-SAT pair modeling quadratic [backend/app/recommendation_service.py:shortlist construction] -> Capped shortlist size by difficulty and verified 200 eligible candidates produce 120 scored candidates. [backend/app/recommendation_service.py; backend/tests/test_recommendation_service.py] (fixed)
  - Partial attempt: Shortlist now caps candidates per difficulty and spreads ranks across concepts; full backend suite passes, no large-catalog timing test yet. [backend/app/recommendation_service.py]
  - Failed attempt: Shortlist-cap test fixture inserted ProblemTopic rows before referenced Problem records; FK rejected fixture data. [backend/tests/test_recommendation_service.py]
  - Failed attempt: Corrected test fixture foreign-key ordering; the scoring test then exposed missing PatternLabel import. [backend/tests/test_recommendation_service.py; backend/app/recommendation_service.py]
- [DONE] #0006 SyncState does not persist sync_status, but API reads and writes it during sync [backend/app/database.py:SyncState] -> Added sync_status column with safe legacy migration; test confirms prior sync username remains intact. [backend/app/database.py; backend/tests/test_sync_service.py] (fixed)
  - Partial attempt: Added persisted sync_status column and safe migration; fresh-schema tests pass, legacy-schema migration still needs a focused test. [backend/app/database.py]
  - Failed attempt: Initial migration-test patch missed the existing test tail context; no files changed. [backend/tests/test_sync_service.py]
- ...and 3 older fixed issues not shown (`pjm search`, or `get_issue(issue_id)` via MCP)

## Decisions
- Build the LeetCode tracker as a local single-user React/Vite UI over FastAPI, with SQLite/SQLAlchemy, isolated backend-only LeetCode client, resumable sync, and CP-SAT recommendations; gate implementation by user approval after each phase. [project architecture]

## Notes
- gotcha: recentAcSubmissionList returned 0 unauthenticated but 5 with cookies; empty public result does not mean no solves. [backend/check_leetcode_endpoints.py]
- Merge: Set base path for Vite configuration

## Key files
- `backend.app`
- `matchedUser.profile.createdAt`
- `2.1`
- `1.4`
- `1.4.54`

## Open questions
- None logged yet.
