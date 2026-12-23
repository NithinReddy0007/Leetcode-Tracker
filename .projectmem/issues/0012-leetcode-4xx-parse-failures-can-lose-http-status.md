# #0012 LeetCode 4xx parse failures can lose HTTP status and prevent expired-cookie classification

- 2026-12-22T19:11:08Z `issue`: LeetCode 4xx parse failures can lose HTTP status and prevent expired-cookie classification [backend/app/leetcode_client.py:query]
- 2026-12-22T19:11:50Z `attempt`: Preserved HTTP status for invalid JSON and GraphQL error responses; targeted client tests pass. [backend/app/leetcode_client.py; backend/tests/test_leetcode_client.py] (worked)
- 2026-12-22T19:11:58Z `fix`: LeetCode 4xx errors now preserve status so API marks rejected cookies as auth_error. [backend/app/leetcode_client.py; backend/tests/test_leetcode_client.py]
