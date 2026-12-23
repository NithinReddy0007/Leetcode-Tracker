# #0011 Replacement refresh may return stale ORM rows from request session identity map

- 2026-12-22T19:09:40Z `issue`: Replacement refresh may return stale ORM rows from request session identity map [backend/app/api.py:replace_recommendation]
- 2026-12-22T19:09:46Z `attempt`: Initial patch context did not match; no source changes made. [backend/app/api.py:replace_recommendation] (failed)
- 2026-12-22T19:10:45Z `attempt`: Expires request-session identity map after replacement and verifies response reports the persisted replaced status. [backend/app/api.py; backend/tests/test_api.py] (worked)
- 2026-12-22T19:10:51Z `fix`: Replacement route expires stale ORM state before serializing refreshed target. [backend/app/api.py; backend/tests/test_api.py]
