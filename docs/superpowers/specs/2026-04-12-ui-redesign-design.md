# GScott UI Redesign — Design Spec

## Summary

Visual/UX overhaul of the entire GScott dashboard. New design system, better visual hierarchy, consistent spacing/typography/color, professional polish. No features removed. One structural change: the default center panel view switches from the MatrixGrid treemap to a clean position detail view, with the treemap preserved under the "Grid" tab.

## Motivation

The app was built feature-first over many iterations. Each feature works, but the cumulative result is a UI where everything is at the same visual volume — dense without direction. The goal is to apply a cohesive design system so the app looks intentional rather than accumulated.

## Scope

### What Changes

- **Design system**: New CSS custom properties replacing current ad-hoc styling
- **Typography**: Inter (body) + Fira Code (data/mono) replacing DM Sans + JetBrains Mono
- **Color palette**: Financial Dashboard palette (slate-900 surfaces, proper WCAG AA contrast)
- **Spacing**: Consistent 8px grid system
- **Borders/surfaces**: Proper elevation hierarchy (void → surface → elevated → hover)
- **Component treatments**: Cards, buttons, badges, inputs — all get consistent styling
- **Hover/focus/transition states**: 150ms ease, proper focus rings, cursor-pointer on all clickables
- **Text hierarchy**: 5-level text opacity scale (primary → secondary → muted → dim + semantic colors)

### What Does NOT Change

- 3-column layout (positions left, detail center, focus pane right)
- TopBar with all buttons (Update, Scan, +Buy, Analyze, Execute, Close All, mode toggle, theme toggle)
- PositionPulse health strip
- MatrixGrid tabs (Grid, Actions, Watchlist, Activity, Logs, History)
- FocusPane tabs (Actions, Risk, Performance, Report)
- All modals (Buy, Sell, CreatePortfolio, PortfolioSettings, CompanyInfo)
- Intelligence Brief full-screen modal with all 4 tabs
- ActivityFeed slide-over
- ConstellationMap and PerformanceChart on Overview
- All keyboard shortcuts
- All API integrations
- All data flows and state management

## Design System

### Colors (CSS Custom Properties)

```css
:root {
  /* Backgrounds — elevation hierarchy */
  --bg-void: #020617;        /* deepest background */
  --bg-surface: #0F172A;     /* cards, panels */
  --bg-elevated: #1E293B;    /* hover states, inputs, nested cards */
  --bg-hover: #334155;       /* active hover */

  /* Borders */
  --border: rgba(148,163,184,0.08);       /* default */
  --border-hover: rgba(148,163,184,0.15); /* hover/focus */

  /* Text — 5-level hierarchy */
  --text-primary: #F8FAFC;     /* headings, tickers, key values */
  --text-secondary: #94A3B8;   /* body text, descriptions */
  --text-muted: #64748B;       /* secondary labels, metadata */
  --text-dim: #475569;         /* disabled, hints, timestamps */

  /* Semantic */
  --accent: #8B5CF6;                        /* primary interactive */
  --accent-dim: rgba(139,92,246,0.1);       /* accent backgrounds */
  --green: #22C55E;                         /* profit, positive, success */
  --green-dim: rgba(34,197,94,0.08);        /* green backgrounds */
  --red: #EF4444;                           /* loss, negative, danger */
  --red-dim: rgba(239,68,68,0.06);          /* red backgrounds */
  --amber: #F59E0B;                         /* warning, VIX, caution */
  --amber-dim: rgba(245,158,11,0.08);       /* amber backgrounds */
  --blue: #3B82F6;                          /* info, update actions */

  /* Radii */
  --radius: 8px;
  --radius-lg: 12px;

  /* Transitions */
  --transition: 150ms ease;
}
```

### Typography

| Element | Font | Size | Weight | Color |
|---------|------|------|--------|-------|
| Tickers, prices, P&L, scores | Fira Code | 12-16px | 600 | --text-primary or semantic |
| Page headings | Inter | 22-28px | 700 | --text-primary |
| Section labels | Inter | 11-12px | 600 | --text-dim, uppercase, 0.06em spacing |
| Body text | Inter | 13px | 400 | --text-secondary |
| Sub-labels, metadata | Inter | 10-11px | 500 | --text-dim |
| Badges, status | Inter/Fira Code | 9-10px | 600-700 | semantic color |

Google Fonts import:
```
Inter:wght@300;400;500;600;700
Fira+Code:wght@400;500;600
```

### Component Patterns

**Buttons (TopBar actions)**:
- Height: 30px, padding: 0 12px, radius: 6px
- Font: 11px, weight 600
- Each action has its own color: Update=blue, Scan=amber, Buy=green, Analyze/Execute=accent
- Hover: `filter: brightness(1.15)`
- Background: semantic-color at 0.08-0.1 opacity
- Border: semantic-color at 0.15-0.2 opacity

**Cards/Panels**:
- Background: --bg-surface
- Border: 1px solid --border
- Radius: --radius or --radius-lg
- Hover: border-color → --border-hover
- Nested cards use --bg-void background

**Score pills**:
- Inline-flex, padding 2-3px 6-8px, radius 4px
- High (≥75): --green-dim bg, --green text
- Medium (40-74): --amber-dim bg, --amber text
- Low (<40): --red-dim bg, --red text

**Position rows (left panel)**:
- Grid layout: ticker (52px) | price (58px) | P&L (flex)
- 3px left border: transparent default, --accent when selected, --red when flagged
- Hover: rgba(148,163,184,0.04) background
- Selected: --accent-dim background

**Warning cards**:
- Critical: --red-dim bg, red border at 0.12
- Medium: --amber-dim bg, amber border at 0.1
- Title: 12px weight 500
- Description: 11px --text-muted

### Pages Affected

#### 1. Overview Page (Morning Briefing redesign)
- Narrative headline at top (AI-generated summary of portfolio state)
- Action cards for flagged items and scan results
- Stat cards row (equity, P&L, win rate, positions)
- Equity curve (combined 30-day)
- Portfolio grid (2-column cards with name, return, positions, equity)
- Apply new design system colors, typography, spacing

#### 2. Portfolio View (3-column with treemap tab)
- **TopBar**: All existing buttons restyled with new design system
- **PositionPulse**: Health strip with new typography and colors
- **Left panel**: Position list with new row styling, selected/flagged states
- **Center — Default (Detail tab)**: Clean position detail view with metrics grid, chart area, progress bar, AI thesis (new layout from Option 1 mockup). When no position is selected, shows a summary state: portfolio equity curve + key stats (similar to PerformanceTab content but inline). This replaces the current behavior where the treemap is always visible.
- **Center — Grid tab**: MatrixGrid treemap visualization — restyled with new design system (P&L gradient cells, sparklines, sort bar) but same squarified treemap layout and all existing sub-components (DetailCard, BackgroundCanvas, TickerTape, Reticle, EKGStrip, etc.)
- **Center — Other tabs**: Actions/Watchlist/Activity/Logs/History — all restyled
- **Right panel (FocusPane)**: Actions/Risk/Performance/Report tabs
- **Risk tab**: Score ring, component bars, warning cards
- All modals restyled

**Key structural change:** The center panel default is now a clean Detail view (positions table-like detail when a position is selected). The MatrixGrid treemap moves from being the primary view to being the "Grid" tab — still fully functional, just not the landing view.

#### 3. Logs Page
- Apply new design system to pipeline health grid and activity feed

#### 4. All Modals
- BuyModal, SellModal, CreatePortfolioModal, PortfolioSettingsModal, CompanyInfoModal
- IntelligenceBrief (full-screen, all 4 tabs + sub-components)
- Consistent modal overlay (rgba(2,6,23,0.6) + backdrop-filter blur(8px))
- Consistent modal card styling (--bg-surface, --border, --radius-lg)

## Implementation Strategy

### Approach: CSS-first, component-by-component

1. **Replace `index.css`** with new design system (custom properties, base styles, animations)
2. **Update components one by one** — replace inline styles and ad-hoc classes with new design tokens
3. **No structural changes** to component hierarchy, props, state, or data flow
4. **Preserve all functionality** — every button, modal, interaction, keyboard shortcut must continue working

### Key Files to Modify

- `dashboard/src/index.css` — Complete rewrite with new design system
- `dashboard/src/App.tsx` — Shell styling
- `dashboard/src/components/TopBar.tsx` — Button and layout restyling
- `dashboard/src/components/MatrixGrid/` — All 17 files in this directory
- `dashboard/src/components/PositionsPanel.tsx`
- `dashboard/src/components/PositionDetail.tsx`
- `dashboard/src/components/FocusPane.tsx` and tab components
- `dashboard/src/components/OverviewPage.tsx`
- `dashboard/src/components/PerformanceChart.tsx` — Canvas colors
- `dashboard/src/components/ConstellationMap.tsx` — Canvas colors
- `dashboard/src/components/BuyModal.tsx`
- `dashboard/src/components/SellModal.tsx`
- `dashboard/src/components/CreatePortfolioModal.tsx`
- `dashboard/src/components/PortfolioSettingsModal.tsx`
- `dashboard/src/components/CompanyInfoModal.tsx`
- `dashboard/src/components/IntelligenceBrief/` — All 11 files
- `dashboard/src/components/ActivityFeed.tsx`
- `dashboard/src/components/GScottLogo.tsx`

### Testing

- Visual regression: compare before/after screenshots of all views
- Functional: all buttons trigger correct actions, all modals open/close, all data displays correctly
- Keyboard shortcuts: A, E, R, 1-4, F, Escape all work
- Theme toggle: dark mode applies correctly (light mode can be deferred)
- Responsive: desktop layout maintains 3-column structure

## Reference Mockups

The approved mockups are saved in `.superpowers/brainstorm/18474-1776014145/content/`:

| View | File | Description |
|------|------|-------------|
| Portfolio — Default (Detail) | `v2-portfolio-1-everything.html` | 3-column layout with positions list, detail center, FocusPane right |
| Portfolio — Grid tab | `v3-matrixgrid-restyled.html` | Treemap visualization restyled with new design system |
| Overview | `overview-option-a-v2.html` | Morning Briefing narrative layout |

These files can be opened in a browser as static references during implementation.

## Out of Scope

- Light mode redesign (existing partial implementation stays as-is)
- New features or functionality
- Mobile responsive redesign
- Structural layout changes beyond the approved default-tab switch (no moving panels, no removing columns)
- Backend/API changes
- State management changes
