# Dashboard (React + TypeScript + Vite)

The web console of the AI Incident Response Engineer. Setup and run instructions: [../MANUAL_RUN_GUIDE.md](../MANUAL_RUN_GUIDE.md); conventions: [../CLAUDE.md](../CLAUDE.md).

```bash
npm install          # dependencies
npm run dev          # http://localhost:5173, proxies /api to the API on :8000
npm run lint         # ESLint
npm run build        # type-check + production build into dist/ (served by the API at /)
```

## Structure

| Path | Purpose |
|---|---|
| `src/main.tsx` | entry: router + `AuthProvider` |
| `src/App.tsx` | routes (`/login` public, everything else behind `RequireAuth`), sidebar with system status and user box |
| `src/api.ts` | the only HTTP client: CSRF header, error messages, 401 → sign-in |
| `src/auth.tsx`, `src/authContext.ts` | session state (`/api/auth/me`), sign-in, sign-out, route guard |
| `src/types.ts` | response types, kept in line with `aiops/api/main.py` |
| `src/pages/` | `Login`, `Incidents`, `IncidentDetail`, `Live`, `Evaluation` |
| `src/components/` | `Badges`, `States` (loading / error / empty / not-found / notice), `ServiceGraph` (Cytoscape), `TimelineChart` (Recharts) |
| `src/index.css` | design tokens (light + dark) and all styles; mobile breakpoint 720 px |
