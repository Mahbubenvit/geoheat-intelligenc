# GeoHeat frontend

React 19 · TypeScript · Vite · Tailwind CSS 4 · MapLibre GL · Recharts · Lucide · TanStack Query

```bash
npm install
npm run dev        # http://localhost:5173 – needs the API on :8000 (proxied via /api)
npm test           # Vitest + Testing Library
npm run typecheck  # tsc (strict)
npm run build      # production bundle in dist/
npm run gen:api    # regenerate src/api/schema.ts from http://localhost:8000/openapi.json
```

Settings are listed in `.env.example`. Copy it to `.env.local` to change the proxy target or the base map.
Only `VITE_*` variables reach the browser, so never put secrets in them.

**Deploying (e.g. Vercel):**
1. Run `npm run build`.
2. Set `VITE_API_URL=https://your-api.example.org`.
3. Add that frontend origin to the backend's `GEOHEAT_CORS_ORIGINS`.
