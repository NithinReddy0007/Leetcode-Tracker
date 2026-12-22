# #0001 Backend client tests cannot import backend package from pytest root

- 2026-12-22T17:40:39Z `issue`: Backend client tests cannot import backend package from pytest root [backend/tests/test_leetcode_client.py]
- 2026-12-22T17:41:24Z `attempt`: Added backend package marker so pytest can import backend.app modules. [backend/__init__.py] (worked)
- 2026-12-22T17:42:48Z `attempt`: Package marker alone did not resolve pytest import collection; investigate runner path behavior. [backend/__init__.py] (failed)
- 2026-12-22T17:54:13Z `attempt`: Updated test import to backend.app package; python -m pytest -v collected and passed all 3 tests. [backend/tests/test_leetcode_client.py:4] (worked)
- 2026-12-22T17:54:19Z `fix`: Use backend.app import from repository root; python -m pytest -v passes all client tests. [backend/tests/test_leetcode_client.py:4]
