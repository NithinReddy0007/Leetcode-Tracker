# #0014 Practice preview reports zero candidates despite nonzero unsolved concept counts in the live database

- 2026-12-22T19:27:58Z `issue`: Practice preview reports zero candidates despite nonzero unsolved concept counts in the live database [frontend/src/App.tsx]
- 2026-12-22T19:34:10Z `attempt`: Added uppercase GraphQL difficulty regressions; tests reproduce zero previews, shortages, rejected imports, and missing chart counts. [backend/app/recommendation_service.py] (failed)
- 2026-12-23T13:02:13Z `fix`: Uppercase Easy/Medium/Hard catalog values now normalize to UI/API names and live SQLite startup backfills legacy rows. [backend/app/difficulty.py;backend/app/database.py]
- 2026-12-23T13:02:13Z `attempt`: Normalized uppercase GraphQL difficulties at sync, API, and startup migration; 20 backend tests pass. [backend/app/difficulty.py;backend/app/database.py] (worked)
