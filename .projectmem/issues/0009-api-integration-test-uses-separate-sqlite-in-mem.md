# #0009 API integration test uses separate SQLite in-memory connections across TestClient threads

- 2026-12-22T19:03:47Z `issue`: API integration test uses separate SQLite in-memory connections across TestClient threads [backend/tests/test_api.py:TestClient SQLite fixture]
- 2026-12-22T19:04:21Z `attempt`: Switched API integration fixture to a temporary SQLite file so TestClient threads share test state. [backend/tests/test_api.py] (worked)
- 2026-12-22T19:04:36Z `fix`: API import integration test uses file-backed SQLite; JSON and CSV duplicate-id behavior passes. [backend/tests/test_api.py]
