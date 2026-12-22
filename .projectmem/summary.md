# projectmem - leetcode

_Last updated: 2026-12-22_

## Project purpose
Replace this placeholder with a concise description of what this project does, who it serves, and the main technologies or runtime assumptions.

## Recent issues
- [OPEN] #0007 Frontend refresh and practice preview wiring need type-check before UI integration [frontend/src/App.tsx] (open)
- [OPEN] #0005 Recommendation and API integration still has unverified scoring and pattern-stat aggregation [backend/app/recommendation_service.py; backend/app/api.py] (open)
  - Partial attempt: Corrected preview to avoid statement fetches and fixed pattern aggregation; compile and existing eight tests pass, but endpoint coverage is not added yet. [backend/app/api.py; backend/app/recommendation_service.py]
  - Partial attempt: Added CP-SAT total and per-difficulty balance objectives, shortage and overlap tests, plus API routes; backend tests and imports pass, integration remains. [backend/app/recommendation_service.py; backend/app/api.py; backend/tests/test_recommendation_service.py]
- [OPEN] #0002 LeetCode public profile API does not expose an account creation date [backend/check_leetcode_endpoints.py:42] (open)
  - Partial attempt: Probed matchedUser.profile.createdAt; live GraphQL rejects the field. Calendar only exposes active years, not registration date. [backend/check_leetcode_endpoints.py:42]
- [DONE] #0006 SyncState does not persist sync_status, but API reads and writes it during sync [backend/app/database.py:SyncState] -> Added sync_status column with safe legacy migration; test confirms prior sync username remains intact. [backend/app/database.py; backend/tests/test_sync_service.py] (fixed)
  - Partial attempt: Added persisted sync_status column and safe migration; fresh-schema tests pass, legacy-schema migration still needs a focused test. [backend/app/database.py]
  - Failed attempt: Initial migration-test patch missed the existing test tail context; no files changed. [backend/tests/test_sync_service.py]
- [DONE] #0004 SQLAlchemy 2 install conflicts with globally installed dataset package requiring SQLAlchemy below 2 [backend/requirements.txt] -> Set project to SQLAlchemy 1.4-compatible ORM and restored SQLAlchemy 1.4.54, avoiding dataset version conflict. [backend/requirements.txt] (fixed)
  - Partial attempt: Switched ORM declarations to SQLAlchemy 1.4-compatible mappings and lowered project minimum to 1.4.54. [backend/app/database.py]
- [DONE] #0003 Sync tests cannot collect because installed SQLAlchemy lacks SQLAlchemy 2 DeclarativeBase [backend/app/database.py:8] -> Installed SQLAlchemy 2.1 to satisfy DeclarativeBase import; all 8 tests now pass. [backend/requirements.txt] (fixed)
- [DONE] #0001 Backend client tests cannot import backend package from pytest root [backend/tests/test_leetcode_client.py] -> Use backend.app import from repository root; python -m pytest -v passes all client tests. [backend/tests/test_leetcode_client.py:4] (fixed)
  - Failed attempt: Package marker alone did not resolve pytest import collection; investigate runner path behavior. [backend/__init__.py]

## Decisions
- Build the LeetCode tracker as a local single-user React/Vite UI over FastAPI, with SQLite/SQLAlchemy, isolated backend-only LeetCode client, resumable sync, and CP-SAT recommendations; gate implementation by user approval after each phase. [project architecture]

## Notes
- gotcha: recentAcSubmissionList returned 0 unauthenticated but 5 with cookies; empty public result does not mean no solves. [backend/check_leetcode_endpoints.py]

## Key files
- `backend.app`
- `matchedUser.profile.createdAt`
- `2.1`
- `1.4`
- `1.4.54`

## Open questions
- None logged yet.
