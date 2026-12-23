# #0007 Frontend refresh and practice preview wiring need type-check before UI integration

- 2026-12-22T18:53:32Z `issue`: Frontend refresh and practice preview wiring need type-check before UI integration [frontend/src/App.tsx]
- 2026-12-22T18:56:28Z `attempt`: Root-level npm install left frontend dependencies absent; frontend build cannot find tsc. [frontend/package.json] (failed)
- 2026-12-22T18:58:51Z `attempt`: Frontend typecheck found missing initialConcept prop and incomplete setup-profile fallback shape. [frontend/src/App.tsx] (failed)
- 2026-12-22T18:59:34Z `attempt`: Fixed missing prop and profile shape; frontend typecheck and production build pass with Vite chunk-size warning. [frontend/src/App.tsx; frontend/package.json] (partial)
- 2026-12-22T19:05:46Z `attempt`: Frontend props, feedback action, target selection, and preview wiring compile; production build succeeds. [frontend/src/App.tsx; frontend/src/api.ts] (worked)
