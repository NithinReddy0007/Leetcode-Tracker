# #0018 GitHub Pages frontend needs deployed FastAPI backend, CORS, persistent SQLite, and configurable API URL

- 2026-12-23T16:09:49Z `issue`: GitHub Pages frontend needs deployed FastAPI backend, CORS, persistent SQLite, and configurable API URL [frontend/src/api.ts;backend/app/api.py;backend/app/database.py;.github/workflows/deploy.yml]
- 2026-12-23T16:13:39Z `attempt`: Added Railway-compatible Docker deployment, mounted SQLite path, CORS env, frontend API origin env, and GitHub Actions build variable support. [backend/app/api.py;backend/app/database.py;frontend/src/api.ts;.github/workflows/deploy.yml] (worked)
- 2026-12-23T16:14:16Z `fix`: Added Railway backend deployment config, persistent SQLite path, hosted CORS, frontend API origin build variable, and exact setup instructions. [backend/app/api.py;backend/app/database.py;frontend/src/api.ts;.github/workflows/deploy.yml]
