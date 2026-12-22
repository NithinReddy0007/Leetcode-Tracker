# #0004 SQLAlchemy 2 install conflicts with globally installed dataset package requiring SQLAlchemy below 2

- 2026-12-22T18:25:40Z `issue`: SQLAlchemy 2 install conflicts with globally installed dataset package requiring SQLAlchemy below 2 [backend/requirements.txt]
- 2026-12-22T18:26:36Z `attempt`: Switched ORM declarations to SQLAlchemy 1.4-compatible mappings and lowered project minimum to 1.4.54. [backend/app/database.py] (partial)
- 2026-12-22T18:27:33Z `attempt`: Installed SQLAlchemy 1.4.54 and all 8 tests pass with compatible ORM declarations. [backend/app/database.py] (worked)
- 2026-12-22T18:27:42Z `fix`: Set project to SQLAlchemy 1.4-compatible ORM and restored SQLAlchemy 1.4.54, avoiding dataset version conflict. [backend/requirements.txt]
