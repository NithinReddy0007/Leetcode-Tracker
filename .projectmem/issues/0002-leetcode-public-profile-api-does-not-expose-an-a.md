# #0002 LeetCode public profile API does not expose an account creation date

- 2026-12-22T18:05:52Z `issue`: LeetCode public profile API does not expose an account creation date [backend/check_leetcode_endpoints.py:42]
- 2026-12-22T18:05:58Z `attempt`: Probed matchedUser.profile.createdAt; live GraphQL rejects the field. Calendar only exposes active years, not registration date. [backend/check_leetcode_endpoints.py:42] (partial)
