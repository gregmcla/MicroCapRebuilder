# Fleet Home + Briefing Workspace — Design QA

## Comparison Target

- Source visual truth: `/Users/gregmclaughlin/.codex/generated_images/019fb059-a4bf-70b0-ba00-18952611ce9d/exec-2be006ac-4b12-4a5b-87a2-584b2059e5c8.png`
- Rendered implementation: `/tmp/mcr-home-build-qa-20260731/implementation-verified.png`
- Full-view comparison: `/tmp/mcr-home-build-qa-20260731/full-comparison-verified.png`
- Focused hero comparison: `/tmp/mcr-home-build-qa-20260731/hero-comparison-verified.png`
- Focused ledger comparison: `/tmp/mcr-home-build-qa-20260731/ledger-comparison-verified.png`
- Route/state: `/?ui=control#/fleet`, Fleet Summary, 3M range, live portfolio data, Decision Dock collapsed.
- Annotation-state captures: `/tmp/mcr-annotation-audit-20260731/01-fleet-home.png` and `/tmp/mcr-annotation-audit-20260731/02-performance-drawer.png`.
- Updated summary: `/tmp/mcr-annotation-audit-20260731/03-fleet-summary-after.png`.
- Updated full-width views: `/tmp/mcr-annotation-audit-20260731/08-performance-clean.png`, `/tmp/mcr-annotation-audit-20260731/05-exposure-after.png`, and `/tmp/mcr-annotation-audit-20260731/07-learning-fixed.png`.
- Annotation comparisons: `/tmp/mcr-annotation-audit-20260731/fleet-comparison.png` and `/tmp/mcr-annotation-audit-20260731/performance-comparison.png`.

## Viewport And Normalization

- Intended CSS viewport: `797 x 746`.
- Source pixels: `1296 x 1214`.
- Implementation pixels: `797 x 747` from the in-app browser.
- Density normalization: the source was resampled to `797 x 747` solely for comparison; its aspect ratio matches the implementation within rounding tolerance. The implementation was captured at the browser's normal viewport with no viewport override.
- Responsive check: a temporary wider-browser check produced a `1234 x 857` CSS viewport capture at `/tmp/mcr-home-build-qa-20260731/implementation-wide-settled.png`; the viewport override was reset afterward.
- Annotation pass wide check: browser chrome produced a `1306 x 690` image from the requested `1371 x 724` viewport override. A second `900 x 724` check produced an `857px` CSS viewport with `scrollWidth === clientWidth`; no horizontal overflow was present.

## Findings

- No actionable P0, P1, or P2 differences remain.
- Fonts and typography: Geist Sans now owns navigation, headings, labels, buttons, names, and explanatory text. Monaspace Neon owns the existing monospace roles for equity, percentages, timestamps, tickers, IDs, statuses, and chart labels. Both families are self-hosted from bundled font packages. Computed-style checks confirmed `Geist Variable` on the Briefing heading and `Monaspace Neon` on chart and ledger values.
- Spacing and layout rhythm: the Briefing is now the dominant home surface, six book facts remain on one line, the chart receives the main visual area, and all eight portfolio rows fit above the persistent bottom strip. Borders and row separators match the selected direction. No page-level horizontal overflow is present.
- Briefing navigation: Performance, Exposure, and Learning replace the Summary canvas in place at full width. They no longer open in a side drawer, retain normal page scrolling, and keep the book facts and section tabs as stable context. The Portfolio Ledger appears only on Summary.
- Ledger emphasis: the Portfolio Ledger is a visibly lighter unified table band with stronger separators, brighter equity/name hierarchy, and a clearer hover state. It remains a disciplined two-column ledger rather than becoming eight independent cards.
- Colors and visual tokens: the implementation uses the existing Control Room charcoal, ink, amber, green, red, and blue tokens. The book/benchmark lines and semantic P&L colors match the reference.
- Image quality and asset fidelity: the selected screen contains no raster imagery or decorative art. Its charts are live app-native SVG data visualizations using verified data; no placeholder assets, CSS drawings, emoji icons, or approximate illustrations were introduced.
- Copy and content: existing product terminology is preserved. The narrow-layout ledger intentionally combines deployment and the highest-priority warning under `Status` to prevent the clipping and overflow present in the earlier portfolio cards. The sparkline column remains labeled `30D`, matching the existing product's source window rather than the generated mock's inaccurate `3M` label.
- Interaction and accessibility: range buttons expose pressed state; Briefing section links, portfolio rows, and Decision Dock controls remain keyboard-focusable and labelled. Focus styles remain inherited from the Control Room system.

## Comparison History

1. Initial build — `/tmp/mcr-home-build-qa-20260731/implementation-01.png`
   - [P2] Ledger rows were too tall for the target viewport, leaving the fourth row below the persistent bottom strip.
   - Fix: reduced narrow-layout row height, removed the redundant ledger eyebrow, and tightened section spacing.
   - Post-fix evidence: `/tmp/mcr-home-build-qa-20260731/implementation-02.png`.

2. Narrow-ledger refinement — `/tmp/mcr-home-build-qa-20260731/implementation-02.png`
   - [P2] `Deployed` and `Alerts` headers collided and long warning text clipped at `797px`.
   - Fix: introduced a responsive `Status` column that pairs deployment with the single priority alert; portfolio names gained a two-line layout and all eight rows became visible.
   - Post-fix evidence: `/tmp/mcr-home-build-qa-20260731/implementation-03.png`.

3. Fidelity refinement — `/tmp/mcr-home-build-qa-20260731/implementation-final.png`
   - [P2] The chart lacked the selected visual's percentage and date axes, weakening the briefing hierarchy.
   - Fix: added live-data-scaled percentage ticks and range-aware date labels without changing the underlying series or scale.
   - Post-fix evidence: `/tmp/mcr-home-build-qa-20260731/implementation-verified.png` and the final comparison files listed above.

4. Annotation pass — `/tmp/mcr-annotation-audit-20260731/fleet-comparison.png`
   - [P2] The ledger receded into the surrounding near-black canvas and portfolio rows lacked enough surface separation.
   - Fix: raised the ledger band and row luminance, strengthened structural borders, brightened portfolio names/equity, and preserved the table form.
   - Post-fix evidence: `/tmp/mcr-annotation-audit-20260731/03-fleet-summary-after.png`.

5. Briefing workspace pass — `/tmp/mcr-annotation-audit-20260731/performance-comparison.png`
   - [P2] Performance, Exposure, and Learning were constrained to a drawer that obscured the Fleet canvas and reduced high-value visualizations.
   - Fix: moved those sections into the full-width Fleet canvas with route-backed tabs and normal scrolling. A Learning DNA-label collision discovered during QA was resolved with bounded, collision-aware label placement.
   - Post-fix evidence: `/tmp/mcr-annotation-audit-20260731/08-performance-clean.png`, `/tmp/mcr-annotation-audit-20260731/05-exposure-after.png`, and `/tmp/mcr-annotation-audit-20260731/07-learning-fixed.png`.

## Primary Interactions Tested

- Selected `1M`; verified `aria-pressed="true"`; returned to `3M`.
- Opened Performance, Exposure, and Learning from the embedded Briefing tabs; verified their hash routes, full-width rendering, normal Fleet scrolling, and the absence of any `.contextdrawer`.
- Selected `1M` in Performance and verified the chart legend updated to `1M · 30 SESSIONS`.
- Selected `Measured` in Learning and verified `aria-pressed="true"`; selected Buy attribution and verified Sell changed to `false`.
- Returned to Summary and verified eight ledger rows, the collapsed Decision Dock, and the absence of any drawer.
- Opened MAX from its ledger row; verified `#/portfolio/max`.
- Expanded and collapsed Decision Dock.
- Checked the browser console after the final render: no warnings or errors.

## Verification

- `npm run build`: passed.
- `npm run test`: passed, 77 tests across 15 files.
- Targeted ESLint for modified TSX files: passed.
- Final browser console: no warnings or errors beyond Vite development connection/hot-reload messages and the React DevTools informational notice.
- Narrow browser check: no document-level horizontal overflow.

final result: passed
