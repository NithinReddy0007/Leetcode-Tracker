# #0015 Repository audit found sync exception/concurrency/restart, import, frontend polling/race, cache, workflow, and deployment risks

- 2026-12-23T14:10:39Z `issue`: Repository audit found sync exception/concurrency/restart, import, frontend polling/race, cache, workflow, and deployment risks [backend/app/api.py; backend/app/sync_service.py; frontend/src/App.tsx]
- 2026-12-23T14:19:32Z `attempt`: Added sync exception/concurrency/restart handling, robust incremental scans, stricter imports, cache cleanup, workflow tests, and frontend response/polling guards. [backend/app/api.py;backend/app/sync_service.py;frontend/src/api.ts] (partial)
- 2026-12-23T14:26:17Z `fix`: Added tested sync lifecycle/concurrency/restart guards, unordered incremental scanning, strict imports, frontend polling/race guards, cache cleanup, and workflow/deployment fixes. [backend/app/api.py;backend/app/sync_service.py;frontend/src/api.ts;frontend/src/App.tsx]
- 2026-12-23T14:29:58Z `attempt`: Made Vite base configurable; local builds use root assets and GitHub Pages build uses repository subpath. [frontend/vite.config.ts;.github/workflows/deploy.yml] (partial)
- 2026-12-23T14:32:02Z `attempt`: Verified Pages subpath build and local root asset build; local asset now returns 200 text/javascript. [frontend/vite.config.ts;.github/workflows/deploy.yml] (worked)
- 2026-12-23T14:32:15Z `fix`: Fixed Vite asset base mismatch: local build uses root assets, GitHub Pages build uses /Leetcode-Tracker/ subpath. [frontend/vite.config.ts;.github/workflows/deploy.yml]
