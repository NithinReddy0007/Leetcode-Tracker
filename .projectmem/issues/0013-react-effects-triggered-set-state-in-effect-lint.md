# #0013 React effects triggered set-state-in-effect lint warnings in timeline and initial data loading

- 2026-12-22T19:18:52Z `issue`: React effects triggered set-state-in-effect lint warnings in timeline and initial data loading [frontend/src/App.tsx]
- 2026-12-22T19:19:05Z `attempt`: Moved timeline and initial data effects to async promise handlers; npm run lint is clean. [frontend/src/App.tsx] (worked)
- 2026-12-22T19:19:27Z `fix`: Frontend lint now passes after removing synchronous effect updates; targeted tests and typecheck pass. [frontend/src/App.tsx]
