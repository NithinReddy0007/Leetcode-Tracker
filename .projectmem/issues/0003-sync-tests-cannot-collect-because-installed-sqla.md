# #0003 Sync tests cannot collect because installed SQLAlchemy lacks SQLAlchemy 2 DeclarativeBase

- 2026-12-22T18:21:35Z `issue`: Sync tests cannot collect because installed SQLAlchemy lacks SQLAlchemy 2 DeclarativeBase [backend/app/database.py:8]
- 2026-12-22T18:22:22Z `attempt`: Installed declared SQLAlchemy 2 dependency; collection blocker removed, pending suite verification. [backend/requirements.txt] (worked)
- 2026-12-22T18:22:37Z `fix`: Installed SQLAlchemy 2.1 to satisfy DeclarativeBase import; all 8 tests now pass. [backend/requirements.txt]
