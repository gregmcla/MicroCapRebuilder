# Dashboard instructions

- Keep the render-crash boundary: `CrErrorBoundary` in
  `src/control-room/index.tsx`. The former `App.tsx` boundary no longer exists.
- Duplicate tickers across portfolios are valid. Use `ticker:portfolioId`, never
  ticker alone, for node and position identity.
- `react-resizable-panels` v4 exports `Group`, `Panel`, and `Separator`; do not
  use the old `PanelGroup` or `PanelResizeHandle` names.
- Keep Vite bound to `127.0.0.1` in `vite.config.ts`. `server.host: true` exposes
  the unauthenticated API through the dashboard proxy.
- Use TypeScript for dashboard code.
