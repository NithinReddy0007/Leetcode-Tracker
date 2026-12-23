# #0008 Recommendation shortlist can grow by candidates per concept and make CP-SAT pair modeling quadratic

- 2026-12-22T19:00:05Z `issue`: Recommendation shortlist can grow by candidates per concept and make CP-SAT pair modeling quadratic [backend/app/recommendation_service.py:shortlist construction]
- 2026-12-22T19:05:46Z `attempt`: Shortlist now caps candidates per difficulty and spreads ranks across concepts; full backend suite passes, no large-catalog timing test yet. [backend/app/recommendation_service.py] (partial)
- 2026-12-22T19:07:13Z `attempt`: Shortlist-cap test fixture inserted ProblemTopic rows before referenced Problem records; FK rejected fixture data. [backend/tests/test_recommendation_service.py] (failed)
- 2026-12-22T19:07:57Z `attempt`: Corrected test fixture foreign-key ordering; the scoring test then exposed missing PatternLabel import. [backend/tests/test_recommendation_service.py; backend/app/recommendation_service.py] (failed)
- 2026-12-22T19:08:30Z `attempt`: Fixed pool-size calculation and verified 200 eligible problems yield the configured 120-candidate shortlist. [backend/app/recommendation_service.py; backend/tests/test_recommendation_service.py] (worked)
- 2026-12-22T19:08:30Z `fix`: Capped shortlist size by difficulty and verified 200 eligible candidates produce 120 scored candidates. [backend/app/recommendation_service.py; backend/tests/test_recommendation_service.py]
