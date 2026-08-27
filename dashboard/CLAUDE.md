# Dashboard — invariants

- **Never remove the render-crash ErrorBoundary** — it catches render crashes instead of blanking the page. It is `CrErrorBoundary` in `src/control-room/index.tsx`; the legacy `App.tsx` that used to hold it has been deleted.
- Duplicate tickers across portfolios are real (e.g. APA in 3) — node/position identity is **`ticker:portfolioId`**, never ticker alone.
- `react-resizable-panels` v4 uses `Group`/`Panel`/`Separator` (not `PanelGroup`/`PanelResizeHandle`).
- **Vite must bind 127.0.0.1** — set in `vite.config.ts` (`server.host`). A `server.host: true` re-exposes every unauthenticated API money route to the LAN through the `/api` proxy.
- TypeScript for all dashboard code.
