# Ritma

Personal fitness and workout-consistency tracker. Mobile-first, dark by default, PWA-ready.

**Status: Phase 1** — foundation and dashboard UI on mock data. No authentication, persistence, or calculations yet.

## Scripts

- `npm run dev` — start the dev server
- `npm run typecheck` — generate route types, then run `tsc`
- `npm run lint` — ESLint
- `npm run build` / `npm start` — production build and server

## Notes

- Design tokens live in `src/app/globals.css` (`@theme`).
- Mock data is isolated in `src/lib/mock/`.
- Planned training (`types/programme.ts`) and completed training (`types/session.ts`) are deliberately separate.
- The frontend is independent of any backend for now. It will talk to a FastAPI service over REST in a later phase; no API client or backend config exists yet.
- Mock data (`buildMockDashboard`) is generated relative to the current date and is clearly labelled in the UI.
