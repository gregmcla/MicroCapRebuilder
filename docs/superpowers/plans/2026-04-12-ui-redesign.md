# GScott UI Redesign — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Apply a cohesive design system across the entire GScott dashboard — new typography, color palette, spacing, component treatments — while preserving all functionality. One structural change: default center panel switches from treemap to clean detail view, with treemap preserved under "Grid" tab.

**Architecture:** CSS-first, component-by-component restyling. Replace `index.css` with new design system custom properties, then update each component's inline styles to reference tokens. No logic, state, or data flow changes. Work in an isolated git worktree.

**Tech Stack:** React 19, Vite 7, Tailwind v4, TypeScript. New fonts: Inter + Fira Code (replacing DM Sans + JetBrains Mono). New palette: Slate-based financial dashboard.

**Spec:** `docs/superpowers/specs/2026-04-12-ui-redesign-design.md`

**Reference mockups** (open in browser during implementation):
- Portfolio default: `.superpowers/brainstorm/18474-1776014145/content/v2-portfolio-1-everything.html`
- Portfolio grid tab: `.superpowers/brainstorm/18474-1776014145/content/v3-matrixgrid-restyled.html`
- Overview: `.superpowers/brainstorm/18474-1776014145/content/overview-option-a-v2.html`

**Testing approach:** This is a visual restyling project — no unit tests. Verification is: dev server starts, pages render without errors, all buttons/modals/shortcuts work, visual output matches mockups.

**CRITICAL:** Read each file fully before making changes. The current codebase uses heavy inline `style={}` objects — most changes are replacing hardcoded hex colors, font families, and spacing values with CSS custom property references. Preserve all conditional logic, event handlers, and data bindings.

---

## Phase 1: Foundation

### Task 1: Design System — Rewrite `index.css`

**Files:**
- Modify: `dashboard/src/index.css`
- Modify: `dashboard/index.html` (font imports)

- [ ] **Step 1: Read current `index.css`**

Read `dashboard/src/index.css` (270 lines) to understand all existing custom properties, `@theme` block, `:root` vars, `[data-theme="light"]` overrides, keyframe animations, and utility classes.

- [ ] **Step 2: Update Google Fonts import in `index.html`**

In `dashboard/index.html`, replace the existing Google Fonts `<link>` tags with:
```html
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=Fira+Code:wght@400;500;600&display=swap" rel="stylesheet">
```
Remove any existing DM Sans, JetBrains Mono, or Azeret Mono imports.

- [ ] **Step 3: Rewrite `:root` custom properties**

Replace the existing `:root` and `@theme` blocks with the new design system variables from the spec. Keep all existing variable NAMES that are referenced by Tailwind (add new ones, don't remove old ones yet — components still reference them). Map old names to new values:

```css
:root {
  /* NEW — primary design tokens */
  --bg-void: #020617;
  --bg-surface: #0F172A;
  --bg-elevated: #1E293B;
  --bg-hover: #334155;
  --border: rgba(148,163,184,0.08);
  --border-hover: rgba(148,163,184,0.15);
  --text-primary: #F8FAFC;
  --text-secondary: #94A3B8;
  --text-muted: #64748B;
  --text-dim: #475569;
  --accent: #8B5CF6;
  --accent-dim: rgba(139,92,246,0.1);
  --green: #22C55E;
  --green-dim: rgba(34,197,94,0.08);
  --red: #EF4444;
  --red-dim: rgba(239,68,68,0.06);
  --amber: #F59E0B;
  --amber-dim: rgba(245,158,11,0.08);
  --blue: #3B82F6;
  --radius: 8px;
  --radius-lg: 12px;
  --transition: 150ms ease;
  --font-sans: 'Inter', system-ui, -apple-system, sans-serif;
  --font-mono: 'Fira Code', monospace;

  /* COMPAT — old names mapped to new values (remove as components migrate) */
  --color-bg-primary: var(--bg-void);
  --color-surface-0: var(--bg-void);
  --color-surface-1: var(--bg-surface);
  --color-surface-2: var(--bg-elevated);
  --color-accent: var(--accent);
  --color-accent-dim: var(--accent-dim);
  --color-profit: var(--green);
  --color-loss: var(--red);
  --color-warning: var(--amber);
  --color-text-primary: var(--text-primary);
  --color-text-secondary: var(--text-secondary);
  --color-border: var(--border);
}
```

- [ ] **Step 4: Update base `html, body` styles**

```css
html, body {
  font-family: var(--font-sans);
  font-size: 13px;
  background: var(--bg-void);
  color: var(--text-primary);
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}
```

- [ ] **Step 5: Preserve all keyframe animations**

Keep existing `@keyframes` blocks (pulse-slow, pulse-fast, fadeUp, fadeIn, slideDown, livePulse, matrixTermLine, matrixBlink, matrixSlideUp, etc.) — these are used by MatrixGrid and other components. Only change color values inside them if they reference old hex codes.

- [ ] **Step 6: Update scrollbar and utility styles**

Update scrollbar thumb colors to use new palette. Keep all existing `.anim`, `.d1`-`.d10`, `.card-hover`, `.animate-*` utility classes — update their colors to new tokens.

- [ ] **Step 6b: Preserve `[data-theme="light"]` overrides**

Keep the existing light mode override block. Update its values to invert the new palette (swap `--bg-void` to light, `--text-primary` to dark, etc.). Light mode is out of scope for perfection but must not break — the theme toggle should still produce a usable (if imperfect) light mode.

- [ ] **Step 7: Start dev server and verify**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder/dashboard && npm run dev
```

Open in browser. Verify: page loads without console errors. Colors will look different (expected). Layout should not break.

- [ ] **Step 8: Commit**

```bash
git add dashboard/src/index.css dashboard/index.html
git commit -m "feat(ui): replace design system foundation — new palette, typography, custom properties"
```

---

## Phase 2: Shell & Navigation

### Task 2: TopBar Restyling

**Files:**
- Modify: `dashboard/src/components/TopBar.tsx`

- [ ] **Step 1: Read `TopBar.tsx`**

Read the full file (~22KB). Identify all inline `style={}` objects. Note: this file contains sub-components (UpdateButton, ScanButton, AnalyzeExecute, BuyButton, EmergencyClose, ModeToggle, MarketIndices, PortfolioStats, FreshnessIndicator). Each has its own inline styles.

- [ ] **Step 2: Update the main topbar container**

Replace the topbar's background, border, height, and font references:
- Background: `var(--bg-surface)`
- Border-bottom: `1px solid var(--border)`
- Height: `48px`
- All `fontFamily` references: replace with `var(--font-mono)` for data, `var(--font-sans)` for labels

- [ ] **Step 3: Restyle all action buttons**

Each button type gets its own semantic color from the spec:
- UPDATE → `var(--blue)` with `rgba(59,130,246,0.1)` bg
- SCAN → `var(--amber)` with `var(--amber-dim)` bg
- + BUY → `var(--green)` with `var(--green-dim)` bg
- ANALYZE → `var(--accent)` with `var(--accent-dim)` bg
- EXECUTE → `#C4B5FD` with `rgba(139,92,246,0.2)` bg
- CLOSE ALL → `var(--red)` at 0.6 opacity with `var(--red-dim)` bg

Common button style: `height: 30px, padding: '0 12px', borderRadius: 6, fontSize: 11, fontWeight: 600, border: '1px solid', transition: 'all 150ms ease'`

- [ ] **Step 4: Restyle market indices pills**

Replace current styling with: `fontSize: 10, color: 'var(--text-dim)', padding: '4px 8px', background: 'rgba(148,163,184,0.04)', borderRadius: 6`. Values use `var(--font-mono)`. VIX color remains amber, SPY/RUT green/red based on direction.

- [ ] **Step 5: Restyle portfolio stats, dividers, and icon buttons**

- Stats: `var(--font-mono)` for values, `var(--text-dim)` for labels
- Dividers: `background: var(--border)`, height 24px
- Icon buttons (◈, ⚙): `width: 30, height: 30, borderRadius: 6, background: 'rgba(148,163,184,0.04)', border: '1px solid var(--border)'`
- Brief button: accent-colored border `rgba(139,92,246,0.15)`
- Live badge: `var(--green-dim)` bg, `var(--green)` text
- Status dot: `var(--green)` with box-shadow glow

- [ ] **Step 6: Update FreshnessIndicator colors**

Replace current color scheme with: fresh=`var(--green)`, stale=`var(--amber)`, critical=`var(--red)`.

- [ ] **Step 7: Verify in browser**

Check: all TopBar buttons render correctly, market indices show, portfolio switcher works, all buttons are clickable and trigger their actions.

- [ ] **Step 8: Commit**

```bash
git add dashboard/src/components/TopBar.tsx
git commit -m "feat(ui): restyle TopBar — new button colors, typography, spacing"
```

### Task 3: App Shell

**Files:**
- Modify: `dashboard/src/App.tsx`

- [ ] **Step 1: Read `App.tsx`**

Understand the shell layout: error boundary, theme sync, 3-column resizable layout, conditional routing (overview/logs/portfolio).

- [ ] **Step 2: Update shell background and panel styling**

- Body/main background: `var(--bg-void)`
- Panel dividers/separators: `var(--border)` color
- Error boundary fallback: update colors to new palette

- [ ] **Step 3: Verify layout is intact**

All three views (overview, logs, portfolio) should render. Resizable panels should still drag. Error boundary still catches crashes.

- [ ] **Step 4: Commit**

```bash
git add dashboard/src/App.tsx
git commit -m "feat(ui): restyle App shell — new backgrounds, panel dividers"
```

---

## Phase 3: Left Panel

### Task 4: PositionsPanel Restyling

**Files:**
- Modify: `dashboard/src/components/PositionsPanel.tsx`
- Modify: `dashboard/src/components/PositionRowSparkline.tsx`

- [ ] **Step 1: Read both files**

PositionsPanel (~8.5KB): position list with sort dropdown, position rows with ticker/price/P&L/range bar.
PositionRowSparkline (~3.5KB): tiny sparkline SVG per position.

- [ ] **Step 2: Restyle panel header**

- Background: `var(--bg-surface)` with slight transparency for left panel
- "Positions (N)" label: `fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-dim)', fontWeight: 600`
- Sort dropdown: `fontSize: 10, color: 'var(--text-dim)'`
- Border-bottom: `1px solid var(--border)`

- [ ] **Step 3: Restyle position rows**

Per the mockup spec:
- Grid layout: ticker (52px) | price (58px) | P&L (flex)
- Left border: `3px solid transparent` default, `var(--accent)` selected, `var(--red)` flagged
- Hover: `rgba(148,163,184,0.04)` background
- Selected: `var(--accent-dim)` background
- Ticker: `var(--font-mono)`, 12px, weight 600, `var(--text-primary)`
- Price: `var(--font-mono)`, 11px, `var(--text-muted)`, right-aligned
- P&L %: `var(--font-mono)`, 12px, weight 600, green/red semantic
- P&L $: 10px, `var(--text-dim)`

- [ ] **Step 4: Update sparkline colors**

Replace `#4ade80`/`#f87171` references with `var(--green)`/`var(--red)`.

- [ ] **Step 5: Verify**

Click through positions. Selected state highlights correctly. Flagged positions show red left border. Sparklines render.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/PositionsPanel.tsx dashboard/src/components/PositionRowSparkline.tsx
git commit -m "feat(ui): restyle PositionsPanel — new row layout, selection states, typography"
```

---

## Phase 4: Center Panel

### Task 5: MatrixGrid — Tabs, Default View, Sort Bar

**Files:**
- Modify: `dashboard/src/components/MatrixGrid/MatrixGrid.tsx`
- Modify: `dashboard/src/components/MatrixGrid/constants.ts`

- [ ] **Step 1: Read MatrixGrid.tsx**

This is a 63KB file. Focus on: tab bar rendering (lines ~524-587), sort bar rendering (lines ~394-497), the main container styling, and the `activeTab` state logic.

- [ ] **Step 2: Change default active tab**

Find where `activeTab` state is initialized (likely `useState('grid')` or similar). Change default to `'detail'` (or add a new tab value). When `activeTab === 'detail'`, render the PositionDetail component in the center instead of the treemap.

Note: This is the one structural change in the entire redesign. The treemap content still renders when user clicks "GRID" tab.

- [ ] **Step 3: Restyle tab bar**

Replace current tab styling with:
- Container: `height: 34px, padding: '0 12px', background: 'var(--bg-surface)', borderBottom: '1px solid var(--border)'`
- Tab items: `padding: '5px 12px', fontFamily: 'var(--font-mono)', fontSize: 9, fontWeight: 500, letterSpacing: '0.08em', color: 'var(--text-dim)'`
- Active tab: `color` matches tab theme color, `borderBottom: '2px solid'` in same color
- GRID → green, ACTIONS → accent, WATCHLIST → amber, ACTIVITY → accent, LOGS → muted, HISTORY → cyan

- [ ] **Step 4: Restyle sort bar**

- Container: `height: 36px, padding: '0 12px', background: 'var(--bg-surface)', borderBottom: '1px solid var(--border)'`
- Sort buttons: `fontFamily: 'var(--font-mono)', fontSize: 9, fontWeight: 500, letterSpacing: '0.06em'`
- Active sort: `color: 'var(--green)', background: 'var(--green-dim)', border: '1px solid rgba(34,197,94,0.12)'`
- Stats inline: `fontSize: 10, color: 'var(--text-dim)'`, values in `var(--text-secondary)`

- [ ] **Step 5: Update constants.ts**

Replace `MATRIX_FONT` value with `'Fira Code', monospace`. Update any hardcoded color values (green `#4ade80`, red `#f87171`, etc.) with the new palette equivalents. Note: The treemap cell `pbg()` and `pc()` functions use hardcoded gradients — update these to use the new, slightly bluer dark greens and reds from the mockup.

- [ ] **Step 6: Verify**

Tabs switch correctly. Default view is detail (not treemap). Click "GRID" → treemap appears. Sort buttons work. Stats display correctly.

- [ ] **Step 7: Commit**

```bash
git add dashboard/src/components/MatrixGrid/MatrixGrid.tsx dashboard/src/components/MatrixGrid/constants.ts
git commit -m "feat(ui): restyle MatrixGrid tabs, sort bar, default to detail view"
```

### Task 6: MatrixGrid Subcomponents

**Files:**
- Modify: `dashboard/src/components/MatrixGrid/PositionPulse.tsx`
- Modify: `dashboard/src/components/MatrixGrid/DetailCard.tsx`
- Modify: `dashboard/src/components/MatrixGrid/BottomPanel.tsx`
- Modify: `dashboard/src/components/MatrixGrid/BackgroundCanvas.tsx`
- Modify: `dashboard/src/components/MatrixGrid/TickerTape.tsx`
- Modify: `dashboard/src/components/MatrixGrid/EKGStrip.tsx`
- Modify: `dashboard/src/components/MatrixGrid/InteractiveSparkline.tsx`
- Modify: `dashboard/src/components/MatrixGrid/Sparkline.tsx`
- Modify: `dashboard/src/components/MatrixGrid/Waveform.tsx`
- Modify: `dashboard/src/components/MatrixGrid/AllocRing.tsx`
- Modify: `dashboard/src/components/MatrixGrid/Reticle.tsx`
- Modify: `dashboard/src/components/MatrixGrid/PortfolioStrip.tsx`
- Modify: `dashboard/src/components/MatrixGrid/TradeThesis.tsx`

- [ ] **Step 1: Restyle PositionPulse.tsx**

Read the file (~15KB). Update:
- Container: `height: 34px, background: 'rgba(2,6,23,0.8)', borderBottom: '1px solid rgba(34,197,94,0.04)'`
- All font references: `var(--font-mono)`
- Zone labels: `fontSize: 8, textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--text-dim)'`
- P&L/Vol/Beat values: `fontSize: 11, fontWeight: 600`, colored semantically
- Glyph cells: `fontSize: 9` for ticker and pct, `var(--text-secondary)` for ticker
- Clock: `fontSize: 10, color: 'var(--text-dim)'`
- Flagged glyph: `background: 'var(--red-dim)'`

- [ ] **Step 2: Restyle DetailCard.tsx**

Read (~17KB). Update:
- Card container: `background: 'var(--bg-surface)', border: '1px solid var(--border)', borderRadius: 'var(--radius-lg)'`
- Ticker: `fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700`
- P&L values: semantic colors using new tokens
- Company info text: `var(--text-muted)` and `var(--text-dim)`
- Stats grid: `background: 'var(--bg-void)', border: '1px solid var(--border)'`
- Signal bars: green/red from new palette

- [ ] **Step 3: Restyle BottomPanel.tsx**

Read (~21KB). Update:
- Container: `background: 'rgba(2,6,23,0.98)', borderTop: '1px solid var(--border)'`
- Ticker text: `var(--font-mono)`, 28px → 26px
- All section text: new palette colors
- Stats grid: new background/border tokens
- Sell button: `var(--red-dim)` bg, `var(--red)` text
- Trade thesis box: `rgba(139,92,246,0.03)` bg, `rgba(139,92,246,0.08)` border

- [ ] **Step 4: Restyle remaining subcomponents**

For each of: BackgroundCanvas, TickerTape, EKGStrip, InteractiveSparkline, Sparkline, Waveform, AllocRing, Reticle, PortfolioStrip, TradeThesis — read the file and replace:
- All `#4ade80` → `var(--green)` or `#22C55E` (canvas contexts can't use CSS vars, use hex directly)
- All `#f87171` → `var(--red)` or `#EF4444`
- All `#7c5cfc`/`#917aff` → `var(--accent)` or `#8B5CF6`
- Font references → `var(--font-mono)` or `'Fira Code', monospace`
- Background colors → new palette values

Note: Canvas drawing contexts (BackgroundCanvas, EKGStrip) must use hex values, not CSS custom properties. Use the hex equivalents from the spec.

- [ ] **Step 5: Verify**

Switch to Grid tab. Treemap renders with new colors. Click a position — DetailCard opens with new styling. BottomPanel slides up. PositionPulse strip shows correct data. BackgroundCanvas particles render.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/MatrixGrid/
git commit -m "feat(ui): restyle all MatrixGrid subcomponents — new palette, typography"
```

### Task 7: PositionDetail (New Default Center View)

**Files:**
- Modify: `dashboard/src/components/PositionDetail.tsx`
- Modify: `dashboard/src/components/CandlestickChart.tsx`

- [ ] **Step 1: Read both files**

PositionDetail (~13KB): exports `PositionDetailChart` (right pane) and `PositionDetailInfo` (left pane below positions). CandlestickChart (~5KB): OHLCV chart via lightweight-charts.

- [ ] **Step 2: Restyle PositionDetailChart**

This component renders in the center panel when a position is selected (new default behavior). Update:
- Container: clean background, no competing chrome
- Metrics cards (6-grid): `background: 'var(--bg-surface)', border: '1px solid var(--border)', borderRadius: 'var(--radius)', padding: '12px 14px'`
- Labels: `fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-dim)', fontWeight: 500`
- Values: `fontFamily: 'var(--font-mono)', fontSize: 16, fontWeight: 600`
- Chart range selector tabs: `background: 'var(--bg-elevated)'` active, `var(--text-dim)` inactive
- Progress bar (stop→target): `var(--bg-elevated)` track, gradient fill, `var(--accent)` marker
- Sell button: `var(--red-dim)` bg, `var(--red)` text

- [ ] **Step 3: Restyle PositionDetailInfo**

The compact version in the left pane:
- Same token updates as above but smaller sizes
- Progress visualization uses new palette
- Detail grid uses new card styling

- [ ] **Step 4: Update CandlestickChart colors**

lightweight-charts config: update background, grid lines, text colors, up/down candle colors to match new palette.

- [ ] **Step 5: Verify**

Select a position. Detail view renders in center with new styling. Chart loads. Range selector works. Sell button opens SellModal. Progress bar renders correctly.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/PositionDetail.tsx dashboard/src/components/CandlestickChart.tsx
git commit -m "feat(ui): restyle PositionDetail and CandlestickChart"
```

---

## Phase 5: Right Panel

### Task 8: FocusPane + All Tab Components

**Files:**
- Modify: `dashboard/src/components/FocusPane.tsx`
- Modify: `dashboard/src/components/ActionsTab.tsx`
- Modify: `dashboard/src/components/RiskTab.tsx`
- Modify: `dashboard/src/components/PerformanceTab.tsx`
- Modify: `dashboard/src/components/ReportTab.tsx`

- [ ] **Step 1: Restyle FocusPane.tsx**

Read (~2KB). Update tab bar:
- Container: `borderBottom: '1px solid var(--border)', height: 38`
- Tabs: `padding: '6px 12px', borderRadius: 6, fontSize: 11, fontWeight: 500, color: 'var(--text-muted)'`
- Active tab: `color: 'var(--text-primary)', background: 'var(--accent-dim)'`

- [ ] **Step 2: Restyle RiskTab.tsx**

Read (~8.5KB). Update:
- Risk score ring: SVG track `var(--bg-elevated)`, fill stroke color based on score (green/amber/red)
- Score value: `fontFamily: 'var(--font-mono)', fontSize: 22, fontWeight: 700`
- Component bars: track `var(--bg-elevated)`, fill with semantic color
- Component names: `fontSize: 11, color: 'var(--text-muted)'`
- Status badges: OK=`var(--green-dim)`/`var(--green)`, WARN=`var(--amber-dim)`/`var(--amber)`, DANGER=`var(--red-dim)`/`var(--red)`
- Warning cards: `var(--red-dim)` bg for critical, `var(--amber-dim)` bg for medium, `border: '1px solid'`

- [ ] **Step 3: Restyle ActionsTab.tsx**

Read (~24KB, largest tab). Update:
- Action cards: `background: 'var(--bg-surface)', border: '1px solid var(--border)', borderRadius: 'var(--radius-lg)'`
- BUY/SELL badges: semantic colors
- Confidence dots: green/amber/red
- APPROVE/MODIFY/VETO labels: semantic colors
- AI reasoning text: `fontSize: 12, color: 'var(--text-secondary)', fontStyle: 'italic'`
- Quant score bars: new palette

- [ ] **Step 4: Restyle PerformanceTab.tsx**

Read (~13KB). Update:
- Grade ring: same approach as risk ring
- Metrics grid: `var(--bg-surface)` cards, `var(--font-mono)` values
- Factor bars: semantic colors
- Attribution: new card styling
- All typography: new font families and sizes

- [ ] **Step 5: Restyle ReportTab.tsx**

Read (~2.3KB). Update:
- Narrative text: `fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.6`
- Regenerate button: `var(--accent-dim)` bg, `var(--accent)` text
- Timestamp: `var(--text-dim)`

- [ ] **Step 6: Verify**

Click through all 4 tabs. Risk ring renders. Warning cards display. Actions list shows (run ANALYZE if needed to generate data). Performance metrics render. Report text displays.

- [ ] **Step 7: Commit**

```bash
git add dashboard/src/components/FocusPane.tsx dashboard/src/components/ActionsTab.tsx dashboard/src/components/RiskTab.tsx dashboard/src/components/PerformanceTab.tsx dashboard/src/components/ReportTab.tsx
git commit -m "feat(ui): restyle FocusPane and all tab components"
```

---

## Phase 6: Overview Page

### Task 9: Overview — Morning Briefing Redesign

**Files:**
- Modify: `dashboard/src/components/OverviewPage.tsx`
- Modify: `dashboard/src/components/PortfolioSummary.tsx`
- Modify: `dashboard/src/components/PerformanceChart.tsx`
- Modify: `dashboard/src/components/ConstellationMap.tsx`

- [ ] **Step 1: Read OverviewPage.tsx**

This is a 47KB file. Understand the current layout: PortfolioSummary cards, ConstellationMap, PerformanceChart, aggregate stats.

- [ ] **Step 2: Restructure OverviewPage to Morning Briefing layout**

This is the most significant visual change. The Overview page gets the narrative-first layout from the mockup:

1. **Narrative headline section** (top): Use the existing `/api/system/narrative` endpoint data (or construct from portfolio state) to render a summary sentence: "Your portfolios are up $X today. [TICKER] is your best performer at +Y%. N positions need attention."
2. **Action cards**: Surface flagged positions and scan results as clickable cards (similar to current early warnings, but promoted to top-level)
3. **Stats row**: 4 cards — Total Equity, Today's P&L, Win Rate, Total Positions
4. **Equity curve**: Use existing PerformanceChart data but render as a simpler combined curve
5. **Portfolio grid**: 2-column grid of portfolio cards (name, return %, positions count, equity)

Apply new design system throughout. The ConstellationMap and full PerformanceChart can remain as optional views accessible via a toggle or tab, but the default landing is the Morning Briefing.

- [ ] **Step 3: Restyle PortfolioSummary.tsx**

Read (~8.5KB). Update to render as the portfolio card grid:
- Cards: `background: 'var(--bg-surface)', border: '1px solid var(--border)', borderRadius: 'var(--radius-lg)', padding: '18px 20px'`
- Portfolio name: `fontSize: 14, fontWeight: 500, color: 'var(--text-primary)'` (was --text-secondary or similar)
- Return value: `var(--font-mono)`, semantic green/red
- Hover: `translateY(-1px)`, `borderColor: 'var(--border-hover)'`

- [ ] **Step 4: Update PerformanceChart canvas colors**

Read (~37KB). This renders on a canvas — must use hex values, not CSS vars. Replace:
- All `#4ade80` → `#22C55E`
- All `#f87171` → `#EF4444`
- All `#7c5cfc`/`#917aff` → `#8B5CF6`
- Grid lines → `rgba(148,163,184,0.03)`
- Background → `#020617`
- Text labels → `#94A3B8`
- Vignette overlay colors → new palette

- [ ] **Step 5: Update ConstellationMap canvas colors**

Read (~34KB). Same hex replacement approach as PerformanceChart. Update node glow colors, ring colors, label colors, background, grid lines.

- [ ] **Step 6: Verify**

Navigate to Overview. Morning Briefing narrative renders. Portfolio cards display. PerformanceChart and ConstellationMap render with new colors (test via any remaining toggle/view switch).

- [ ] **Step 7: Commit**

```bash
git add dashboard/src/components/OverviewPage.tsx dashboard/src/components/PortfolioSummary.tsx dashboard/src/components/PerformanceChart.tsx dashboard/src/components/ConstellationMap.tsx
git commit -m "feat(ui): redesign Overview as Morning Briefing, restyle canvas charts"
```

---

## Phase 7: Modals

### Task 10: Trade Modals (Buy + Sell)

**Files:**
- Modify: `dashboard/src/components/BuyModal.tsx`
- Modify: `dashboard/src/components/SellModal.tsx`

- [ ] **Step 1: Read both files**

BuyModal (~15KB): 2-step flow (ticker input → quote + order). SellModal (~11KB): single-step with share presets.

- [ ] **Step 2: Restyle modal overlays and containers (both files)**

Consistent modal pattern:
- Overlay: `background: 'rgba(2,6,23,0.6)', backdropFilter: 'blur(8px)'`
- Modal card: `background: 'var(--bg-surface)', border: '1px solid var(--border-hover)', borderRadius: 'var(--radius-lg)', boxShadow: '0 24px 48px rgba(0,0,0,0.5)'`
- Close button: `var(--text-dim)`, hover → `var(--text-secondary)`
- Title: `fontFamily: 'var(--font-sans)', fontSize: 18, fontWeight: 600`

- [ ] **Step 3: Restyle BuyModal internals**

- Ticker input: `background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 6, fontFamily: 'var(--font-mono)'`, focus → `borderColor: 'var(--accent)'`
- Quote card: `var(--bg-void)` bg, `var(--border)` border
- Share count input: same as ticker input
- Preset buttons (25/50/75/100%): `var(--bg-elevated)` bg, `var(--border)` border, active → `var(--accent-dim)` bg
- BUY button: `var(--green-dim)` bg, `var(--green)` text, `border: '1px solid rgba(34,197,94,0.2)'`
- Disabled state: `opacity: 0.4`
- Preview values: `var(--font-mono)`, semantic colors

- [ ] **Step 4: Restyle SellModal internals**

- Position header: ticker in `var(--font-mono)`, P&L in semantic color
- Share input + preset buttons: same pattern as BuyModal
- Trade preview: `var(--bg-void)` bg card, `var(--font-mono)` values
- SELL button: `var(--red-dim)` bg, `var(--red)` text, `border: '1px solid rgba(239,68,68,0.2)'`

- [ ] **Step 5: Verify**

Click "+ Buy" → BuyModal opens with new styling. Enter ticker, get quote, fields render correctly. Close. Click "Sell" on a position → SellModal opens. Preset buttons work. Close.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/BuyModal.tsx dashboard/src/components/SellModal.tsx
git commit -m "feat(ui): restyle Buy and Sell modals"
```

### Task 11: Config Modals

**Files:**
- Modify: `dashboard/src/components/CreatePortfolioModal.tsx`
- Modify: `dashboard/src/components/PortfolioSettingsModal.tsx`
- Modify: `dashboard/src/components/CompanyInfoModal.tsx`

- [ ] **Step 1: Read all three files**

CreatePortfolioModal (~31KB): 2-step wizard with DNA builder. PortfolioSettingsModal (~7KB): DNA textarea editor. CompanyInfoModal (~8KB): glassmorphic company profile.

- [ ] **Step 2: Restyle CreatePortfolioModal**

- Same overlay/container pattern as trade modals
- Step indicators: `var(--accent)` for active, `var(--text-dim)` for inactive
- Name/capital inputs: `var(--bg-elevated)` bg, focus → accent border
- Universe preset selector: card-style buttons with `var(--border)`, selected → `var(--accent-dim)` bg
- DNA builder sections (style, aggression, cap range, etc.): `var(--bg-void)` bg cards
- Sector checkboxes: `var(--accent)` when checked
- Generate button: `var(--accent-dim)` bg, `var(--accent)` text

- [ ] **Step 3: Restyle PortfolioSettingsModal**

- DNA textarea: `var(--bg-elevated)` bg, `var(--font-mono)`, `var(--border)` border, focus → accent
- Save button: `var(--green-dim)` bg, `var(--green)` text

- [ ] **Step 4: Restyle CompanyInfoModal**

- Glassmorphic overlay: keep the blur effect, update colors
- Header: ticker in `var(--font-mono)`, 24px bold
- Company name: `var(--font-sans)`, 16px, `var(--text-primary)`
- Sector/industry badges: `var(--bg-elevated)` bg, `var(--text-secondary)` text
- Stats grid: `var(--bg-void)` bg cells, `var(--font-mono)` values
- Analyst rating badge: green/amber/red based on rating

- [ ] **Step 5: Verify**

Open each modal. CreatePortfolioModal wizard steps work. PortfolioSettingsModal saves. CompanyInfoModal displays company data.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/CreatePortfolioModal.tsx dashboard/src/components/PortfolioSettingsModal.tsx dashboard/src/components/CompanyInfoModal.tsx
git commit -m "feat(ui): restyle config and company info modals"
```

---

## Phase 8: Intelligence Brief

### Task 12: Intelligence Brief — All Components

**Files:**
- Modify: `dashboard/src/components/IntelligenceBrief/index.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/HeroRow.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/DnaCard.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/CompositionPanel.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/RiskPulse.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/FactorIntelligence.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/TradeIntelligence.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/TradesTab.tsx`
- Modify: `dashboard/src/components/IntelligenceBrief/AuditChat.tsx`

- [ ] **Step 1: Restyle index.tsx (main modal shell)**

Read (~30KB). Update:
- Full-screen overlay: `background: 'var(--bg-void)'`
- Tab bar: same pattern as FocusPane tabs
- Header section: `var(--font-mono)` for portfolio name, `var(--text-dim)` for metadata
- Footer: `var(--text-dim)` for timestamps
- Scrollable content area: proper `var(--bg-void)` background

- [ ] **Step 2: Restyle HeroRow, DnaCard, CompositionPanel**

- HeroRow: equity in `var(--font-mono)`, 28px bold. Return % in semantic color. Regime label in `var(--amber)`.
- DnaCard: `var(--bg-surface)` bg, `var(--border)` border. DNA text in `var(--font-mono)`, `var(--text-secondary)`.
- CompositionPanel: sector table with `var(--bg-surface)` rows, `var(--font-mono)` values. Pie chart colors from new palette.

- [ ] **Step 3: Restyle RiskPulse, FactorIntelligence**

- RiskPulse: same ring pattern as RiskTab. Component bars with new palette.
- FactorIntelligence: factor table with `var(--bg-surface)` rows, trend arrows in semantic colors. Weight suggestion bars with accent coloring.

- [ ] **Step 4: Restyle TradeIntelligence, TradesTab, AuditChat**

- TradeIntelligence: trade rows with `var(--bg-surface)` bg. P&L in semantic colors. Exit reason badges.
- TradesTab: expandable trade detail rows. Same card/color patterns.
- AuditChat: message bubbles — user messages in `var(--bg-elevated)`, assistant in `var(--bg-surface)` with accent left border. Input field: `var(--bg-elevated)` bg, accent border on focus. Send button: `var(--accent-dim)` bg.

- [ ] **Step 5: Verify**

Click ◈ button. Intelligence Brief opens. Navigate all 4 tabs (Summary, Performance, Trades, Audit). Each section renders with new styling. Chat input works. Close modal.

- [ ] **Step 6: Commit**

```bash
git add dashboard/src/components/IntelligenceBrief/
git commit -m "feat(ui): restyle Intelligence Brief — all tabs and sub-components"
```

---

## Phase 9: Remaining Components

### Task 13: ActivityFeed, LogsPage, Remaining

**Files:**
- Modify: `dashboard/src/components/ActivityFeed.tsx`
- Modify: `dashboard/src/components/LogsPage.tsx`
- Modify: `dashboard/src/components/GScottLogo.tsx`
- Modify: `dashboard/src/components/GScottAvatar.tsx`
- Modify: `dashboard/src/components/Sidebar.tsx`
- Modify: `dashboard/src/components/PortfolioSwitcher.tsx`
- Modify: `dashboard/src/components/FreshnessIndicator.tsx`
- Modify: `dashboard/src/components/MarketTickerBanner.tsx`

- [ ] **Step 1: Restyle ActivityFeed.tsx**

Read (~9.5KB). Update:
- Slide-over panel: `var(--bg-surface)` bg, `var(--border)` border
- Overlay backdrop: `rgba(2,6,23,0.4)`
- Date group headers: `var(--text-dim)`, uppercase, small
- Transaction rows: `var(--bg-void)` bg on hover
- Action badges: BUY=`var(--accent-dim)`/accent, SELL=`var(--amber-dim)`/amber
- Reason badges: STOP=`var(--red-dim)`, TARGET=`var(--green-dim)`, AI=`var(--accent-dim)`
- P&L values: `var(--font-mono)`, semantic colors

- [ ] **Step 2: Restyle LogsPage.tsx**

Read (~9.5KB). Update:
- Pipeline health grid: `var(--bg-surface)` cards, semantic status colors
- Activity feed: same token updates
- Section headers: new typography

- [ ] **Step 3: Restyle remaining components**

- GScottLogo: update SVG colors to use new accent (`#8B5CF6`), update glow filter
- GScottAvatar: update colors
- Sidebar: update background, border, text colors
- PortfolioSwitcher: dropdown `var(--bg-surface)` bg, `var(--border)` border, items hover with `var(--bg-elevated)`
- FreshnessIndicator: fresh=`var(--green)`, stale=`var(--amber)`, critical=`var(--red)`
- MarketTickerBanner: `var(--font-mono)` values, semantic colors

- [ ] **Step 4: Verify**

- Press F → ActivityFeed slides in with new styling
- Navigate to Logs → pipeline grid renders
- PortfolioSwitcher dropdown works
- GScottLogo renders in TopBar

- [ ] **Step 5: Commit**

```bash
git add dashboard/src/components/ActivityFeed.tsx dashboard/src/components/LogsPage.tsx dashboard/src/components/GScottLogo.tsx dashboard/src/components/GScottAvatar.tsx dashboard/src/components/Sidebar.tsx dashboard/src/components/PortfolioSwitcher.tsx dashboard/src/components/FreshnessIndicator.tsx dashboard/src/components/MarketTickerBanner.tsx
git commit -m "feat(ui): restyle ActivityFeed, LogsPage, and remaining components"
```

---

## Phase 10: Final Verification

### Task 14: Full Visual + Functional Walkthrough

- [ ] **Step 1: Overview page verification**

Navigate to Overview. Verify:
- Morning Briefing narrative displays
- Portfolio cards render with correct data
- Equity curve renders
- Clicking a portfolio card navigates to portfolio view

- [ ] **Step 2: Portfolio view verification**

Select a portfolio. Verify:
- Default center view is Detail (not treemap)
- Left panel positions list renders, click-to-select works
- PositionPulse strip shows all positions
- Center detail view shows metrics, chart, thesis when position selected
- Click "GRID" tab → treemap renders with new styling
- All other center tabs (Actions, Watchlist, Activity, Logs, History) render
- Right panel tabs (Actions, Risk, Perf, Report) all render

- [ ] **Step 3: Button/action verification**

Test each TopBar button:
- UPDATE → prices refresh
- SCAN → scan triggers
- + BUY → BuyModal opens
- ANALYZE → analysis runs
- EXECUTE → executes (if approved actions exist)
- CLOSE ALL → confirmation modal opens
- Mode toggle → paper/live switches
- ◈ → Intelligence Brief opens (check all 4 tabs)
- ⚙ → PortfolioSettingsModal opens

- [ ] **Step 4: Keyboard shortcuts**

Test: A=analyze, E=execute, R=refresh, 1-4=switch right tabs, F=toggle activity feed, Escape=close detail/modals

- [ ] **Step 5: Modal verification**

Open and close each modal: BuyModal, SellModal, CreatePortfolioModal, PortfolioSettingsModal, CompanyInfoModal, IntelligenceBrief. All styled consistently, all functional.

- [ ] **Step 6: Logs page verification**

Navigate to Logs. Pipeline health grid renders. Activity feed displays.

- [ ] **Step 7: Final commit**

If any small fixes were needed during verification:
```bash
git add -A
git commit -m "fix(ui): final polish from visual walkthrough"
```

---

## File Summary

| Phase | Files Modified | Description |
|-------|---------------|-------------|
| 1 | 2 | index.css + index.html (foundation) |
| 2 | 2 | TopBar + App shell |
| 3 | 2 | PositionsPanel + sparkline |
| 4 | 16 | MatrixGrid (main + 13 subcomponents) + PositionDetail + CandlestickChart |
| 5 | 5 | FocusPane + 4 tab components |
| 6 | 4 | OverviewPage + PortfolioSummary + 2 canvas charts |
| 7 | 5 | BuyModal + SellModal + CreatePortfolioModal + PortfolioSettingsModal + CompanyInfoModal |
| 8 | 9 | Intelligence Brief (all files) |
| 9 | 8 | ActivityFeed + LogsPage + 6 remaining components |
| 10 | 0 | Verification only |
| **Total** | **53 files** | |
