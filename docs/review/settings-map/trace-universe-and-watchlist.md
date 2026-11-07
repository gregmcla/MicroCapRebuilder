# Group B: discovery, universe, metadata settings (48 settings)

Code read: main at 1472cad5a (read-only). Live values come from the scratchpad configs. Counts below come from the stale Mac copy of `data/` (as of 2026-10-08). The Mac has no data dirs for agenteconomy, paperworkarbitrage or durablevalue, so their counts are estimates from code, not measurements. I did not check server environment variables. `MCR_DETERMINISTIC_RESOLUTION`, `MCR_WATCHLIST_STAGE3`, `MCR_METADATA_HYDRATE_ALL`, `MCR_COVERAGE_CAPTURE` and `MCR_NEWS_HEADLINES` all override config, and none of them is set in `deploy/` templates. PROJECT_STATE.md:692 says headlines are off for every desk.

Desk shorthand: MAX, MAX2, ACH (asymmetric-catalyst-hunters), AE (agenteconomy), PWA (paperworkarbitrage), DV (durablevalue), UMCC (unloved-microcap-cash-cows, paused).

Path facts that decide status:
- **Score-all vs specialized.** Every desk except MAX2 runs score-all. `run_all_scans` returns early at stock_discovery.py:1957-1959, so nothing below that line runs for those 6 desks: `scan_types`, `max_candidates`, `ranking`, bucketed selection.
- **Stage 3 on** (`stage3_enabled=true`): MAX, MAX2, ACH, UMCC. It is off (missing) on AE, PWA and DV. The same four desks have `deterministic_resolution=true` and the `metadata.*` keys.
- **Bucketed mode** is off for every desk because no desk has `discovery.watchlist.sector_weights`.

## Settings table

| setting | readers | status | stage | what it does | recommend | why |
|---|---|---|---|---|---|---|
| discovery.deterministic_resolution | scan_resolution.py:69-87 (`deterministic_enabled`); used at stock_discovery.py:1459-1467 (`_prewarm_info_cache` → `_deterministic_prewarm` 1370-1436) and watchlist_manager.py:871-888, 1281-1284, 1315-1318, 1521-1562 | LIVE on MAX, MAX2, ACH, UMCC (missing = off on AE, PWA, DV) | scan/scoring + watchlist guard | Fundamentals come from the local cache only, with at most 8 `.info` refreshes per scan. Names without usable fundamentals are excluded. Arms a fail-closed write guard that can keep the old board. Poor-performer removal is deferred until after the guard. | one fixed rule (on for all) | Correctness guard, not strategy. Three desks currently run without it. |
| discovery.filters.allowed_security_types | stock_discovery.py:632-638 → security_type.py:150-178 | LIVE on MAX2 only | scan/scoring | When non-empty, rejects any quoteType other than EQUITY (and ETF only if listed). In practice it is stricter than the legacy fund check. The `etf` allowance does nothing: exchange listings drop ETFs (exchange_universe_provider.py:100, 119), the screener drops fund-like rows (screener_provider.py:279-291), and allcap desks load no curated file. | one fixed rule (common stock only); delete the key | ETFs never reach MAX2's universe, so the per-desk list only looks like a choice. |
| discovery.filters.max_market_cap_m | stock_discovery.py:584-587 (`_passes_filters`, called from `_score_one` 1679 and `_analyze_stock` 709) | LIVE | scan/scoring | Rejects names above this cap. Applied only when `marketCap` is known; unknown caps pass unless `require_metadata`. **AE and PWA use 999999 ($999.999B), so any company over about $1T is rejected (NVDA, MSFT, AAPL and others) on an "AI economy" desk.** MAX2 caps at $3T. | follow the DNA | Cap range is thesis. Fix the stale "999999 = no limit" sentinel (use null). |
| discovery.filters.max_price | stock_discovery.py:537-540 | LIVE | scan/scoring | Price ceiling in the bars-only prefilter; null means no ceiling. | one fixed rule (null), or delete | No desk's DNA is about share price. The 500/3000/5000 values are preset fossils. |
| discovery.filters.min_avg_dollar_volume | stock_discovery.py:558-562 (prefilter); stock_discovery.py:1891 (MAX2 ranking liquidity points, default 25,000,000) | LIVE on MAX2 only | scan/scoring | Rejects names whose 20-day average price × volume is below this. MAX2's ranking also gives up to 10 points relative to this floor. | one fixed rule, as the fleet liquidity floor, scaled to book size | Dollar volume measures tradability; share volume does not. |
| discovery.filters.min_avg_volume | stock_discovery.py:546-556 | LIVE | scan/scoring | Minimum 20-day average share volume. If not strict, a name still passes when its 5-day average is at least 2× the floor (a hidden momentum escape hatch). | one fixed rule (replace with dollar volume) | Liquidity is an execution constraint, and the values (20k to 500k) do not follow any DNA. |
| discovery.filters.min_market_cap_m | stock_discovery.py:582-587 | LIVE | scan/scoring | Market-cap floor (skipped when the cap is unknown). For PWA and DV, this 10,000 is the binding floor, not the screener's 2B/5B. | follow the DNA | Cap range is thesis. Keep one source of truth with the screener cap. |
| discovery.filters.min_price | stock_discovery.py:536-540 | LIVE | scan/scoring | Price floor in the prefilter. Uses `or 5.0`, so 0 or null silently becomes $5. | one fixed rule (penny-stock floor), unless the DNA says otherwise | ACH's 0.1 versus PWA's 20.0 is a preset artifact, not DNA. |
| discovery.filters.require_metadata | stock_discovery.py:579-580 | LIVE on MAX2 | scan/scoring | Rejects a name whose `.info` has no marketCap. | one fixed rule; delete | Overlaps with deterministic resolution, which already excludes names without fundamentals. |
| discovery.filters.strict_min_avg_volume | stock_discovery.py:548-549 | LIVE on MAX2 | scan/scoring | Turns off the 5-day "2× floor" escape hatch. | one fixed rule (pick strict or not for the fleet) | The escape hatch is an undocumented momentum bias on 6 desks. |
| discovery.filters.word_boundary_name_match | name_screen.py:84-100; stock_discovery.py:613-621 | LIVE on MAX, MAX2, ACH, UMCC (missing = legacy substring match on AE, PWA, DV) | scan/scoring | Blank-check/SPAC name screen. Legacy substring matching wrongly rejects names containing "spac", such as "aero**spac**e". | one fixed rule (on); delete the key | Bug fix. AE, PWA and DV still reject real aerospace names. |
| discovery.max_candidates | stock_discovery.py:1840 (MAX2 shortlist), 2096-2098 (cap, specialized path only); ai_allocator.py:1716-1718 (headline ticker count, default 100) | LIVE on MAX2 (caps the scan to 100). The allocator read does nothing because headlines are off. | scan/scoring | Caps specialized-scan output and the MAX2 re-rank shortlist. | follow the DNA (MAX2 only) | Only meaningful on the scan-led path. |
| discovery.ranking.model | stock_discovery.py:1836-1838 | LIVE on MAX2 | scan/scoring | `"max2_two_day_expected_return"` re-scores candidates on momentum, RVOL, breakout, news, ADV and ATR points (1855-1910). | follow the DNA | This is MAX2's thesis expressed in code. |
| discovery.ranking.news_max_age_days | stock_discovery.py:1842-1851, 1883-1887 | DEAD in effect: read, but `get_position_headlines` returns `{}` unless `MCR_NEWS_HEADLINES=1` (macro_context.py:156-176), so `news_points` is always 0 | scan/scoring | Freshness window for the "catalyst" headline points in MAX2's ranking. | delete (or revisit if news returns) | Silently inert, and yfinance `.news` has been empty since about 2026-10-01 anyway. |
| discovery.scan_types.momentum_breakouts | stock_discovery.py:1921-1927, 2031 | LIVE on MAX2 only; DEAD on 6 score-all desks | scan/scoring | Enables the momentum-breakout scan. | follow the DNA (scan-led desks only); delete from score-all desks | Dead on score-all desks. |
| discovery.scan_types.oversold_bounces | stock_discovery.py:2039 | LIVE on MAX2 (false turns it off); DEAD elsewhere | scan/scoring | Enables the oversold scan. | same as above | same |
| discovery.scan_types.relative_volume_surge | stock_discovery.py:2063 (default True if missing) | LIVE on MAX2; DEAD elsewhere | scan/scoring | Enables the relative-volume-surge scan (RVOL ≥ 4, move ≥ 2%, hidden thresholds). | same as above | same |
| discovery.scan_types.sector_leaders | stock_discovery.py:2047 | LIVE on MAX2; DEAD elsewhere | scan/scoring | Enables the sector-leaders scan. | same as above | same |
| discovery.scan_types.volume_anomalies | stock_discovery.py:2055 | LIVE on MAX2; DEAD elsewhere | scan/scoring | Enables the volume-anomaly scan. | same as above | same |
| discovery.score_all_enabled | stock_discovery.py:1957; watchlist_manager.py:1202-1213, 1449-1451 | LIVE (MAX2=false; missing = true) | scan/scoring + watchlist | Chooses between scoring the whole universe with the 6-factor scorer (writes ScoreStore) and running specialized scans. False also makes live scan results replace ScoreStore rows in the board pool. | follow the DNA | Scan-led versus score-all is a strategy choice. |
| discovery.watchlist.max_sector_pct | watchlist_manager.py:1926-1929 (null disables, either path), 2005-2015 (Stage 3 reads the value) | LIVE: MAX and MAX2 null = no cap; ACH and UMCC 25 → 37 names per sector (25% of max_tickers). **On AE, PWA and DV (legacy path) only the null check reads it; the value is ignored and hardcoded 25.0 is used (1937)**, computed on the current active count, with "Unknown" counted as a sector. | watchlist | Removes the lowest-scoring non-CORE names above the per-sector cap. Removed names are not refilled, so the board ends up below max_tickers. **This works directly against sector-focused DNA:** AE's screener is essentially Technology, so at most ~37 Tech names survive and the rest of its board comes from ETF-sourced names outside the mandate. | follow the DNA (null for sector-focused desks) | A 25% cap contradicts a single-theme mandate. Concentration is the PM's or risk layer's job. |
| discovery.watchlist.max_tickers | watchlist_manager.py:187 → 463-487, 776-792, 1035-1049, 1374-1376 (ScoreStore fetch 2×), 1515-1518, 1619; Stage 3 balancer 2023; stock_discovery.py:2091 (bucketed only, dead) | LIVE | watchlist | Board size: CORE plus the top N candidates by blended rank. It also sets the ScoreStore pool size (2N), the guard's minimum, and the Stage 3 sector cap. | one fixed rule (around 100-150) | The PM sees only the top 50 (ai_allocator.py:94, 253), so 500 versus 150 is bench size, not DNA. |
| discovery.watchlist.stage3_enabled | watchlist_manager.py:63-80, 1271, 1497, 1931 | LIVE on MAX, MAX2, ACH, UMCC (missing = off) | watchlist guard | Turns on the metadata-coverage gate, the write barrier, deferred poor-performer removal, and the target-based sector balancer. | one fixed rule (on for all) | Lifecycle correctness, not strategy. |
| discovery.watchlist.stale_days_threshold | watchlist_manager.py:188 → 401 (`mark_stale_tickers`) | DEAD: `mark_stale_tickers` / `remove_stale_tickers` have no caller in scripts/ or api/ | watchlist | Would mark non-refreshed names STALE. The daily rebuild replaces this. | delete | Never runs. |
| discovery.watchlist.total_watchlist_slots | watchlist_manager.py:190-192 → 2147; stock_discovery.py:2089-2093 | DEAD: read only in bucketed mode, which needs `sector_weights` (absent on all desks) | watchlist | Would be the bucket slot total. | delete | Never read. Values (500 vs max_tickers 150) also disagree. |
| metadata.sector_coverage_abs_floor | metadata_coverage.py:216-227, 323-330, 363-366 (via watchlist_manager.py:1074-1146, Stage 3 only); coverage_capture.py:220 (telemetry, capture off) | LIVE on Stage 3 desks (0.9) | watchlist guard | Blocks the rebuild if fewer than 90% of the prospective board have a known sector. Enforcement without a floor is a config error that also blocks. | one fixed rule | Data-quality gate. |
| metadata.sector_coverage_enforce | metadata_coverage.py:230-243; watchlist_manager.py:1095 | LIVE on Stage 3 desks (true). Missing on AE, PWA and DV, but Stage 3 is off there, so it is never read. | watchlist guard | Turns the coverage measurement into a blocking gate (fail-closed). | one fixed rule | same |
| universe.enabled | universe_provider.py:97, 383-385 | LIVE but always true: false would swap in a hardcoded 66-ticker legacy list (406-416) | universe | Kill switch to a fossil list. | delete | No real use. |
| universe.filters.min_market_cap_m | etf_holdings_provider.py:126, 323 (`get_filtered_holdings`, **no callers**); Settings UI settingsGroups.ts:152; api/routes/portfolios.py:438-463 (copies edits into discovery.filters and screener caps); dna_change.py:30, 36, 116-140 (alignment report) | DISPLAY-ONLY | display | The value the dashboard shows and edits. The scan reads discovery.filters instead. **MAX shows 100, but the scan uses 50.** | delete (point Settings at discovery.filters) | The duplicate drifts. The DNA alignment check reads this stale copy too. |
| universe.filters.max_market_cap_m | same, :160 / :324 | DISPLAY-ONLY | display | same | delete | same |
| universe.filters.min_avg_volume | same, :168 / :325 | DISPLAY-ONLY | display | **Shown values are wrong on three desks:** MAX shows 500 (scan uses 100,000), ACH shows 1,000 (scan uses 100,000), MAX2 shows 100,000 (scan uses 20,000 strict). | delete | same |
| universe.filters.min_price | same, :176 / :326 | DISPLAY-ONLY | display | MAX shows 5 (scan uses 2), MAX2 shows 2 (scan uses 5). | delete | same |
| universe.filters.max_price | same, :184 / :327 | DISPLAY-ONLY | display | MAX2 shows 5000 (scan uses 3000). | delete | same |
| universe.sources.ai_refinement.enabled | universe_provider.py:232-235; screener_provider.py:460 | LIVE on UMCC only (paused) | universe | When the screener returns 50 or more names, sends the ticker list to Claude (`claude-sonnet-4-6`, screener_provider.py:20) to filter. Cached 7 days, keyed on prompt plus upstream set, so any change in the screener result triggers a new call. | follow the DNA, or delete | The model gets ticker symbols only and is asked about FCF, insider buying and short interest, so it can only answer from memory. Unsure of its value. |
| universe.sources.ai_refinement.prompt | screener_provider.py:467-509 | LIVE on UMCC | universe | Free-text filter criteria for the step above. Effectively a second copy of the DNA. | follow the DNA (derive it from the DNA, or drop it) | It does not update when the DNA changes. |
| universe.sources.curated.enabled | universe_provider.py:103, 119-120, 140-176 | LIVE (all true) | universe | Loads `portfolios/<id>/curated_universe.json` (interview seeds) if present. Otherwise microcap/smallcap desks (ACH, UMCC) get the global 387-name `data/curated_universe.json` (65 core + 322 extended, all sectors), and allcap/largecap desks get nothing. | one fixed rule (on) | The seeds themselves are the DNA part. Note that ACH and UMCC pull 387 sector-agnostic global names. |
| universe.sources.etf_holdings.enabled | universe_provider.py:104, 122-124, 191-209 | LIVE (AE, PWA, DV, UMCC true; MAX, MAX2, ACH false) | universe | Adds ETF top holdings to the extended tier, with **no sector filter**. These names bypass the DNA screener. Local cache: AE about 549 names, PWA/DV 80, UMCC 137. | delete (off) for screener desks | The screener's own docstring calls the ETF source broken (top-10 truncation). It brings in names outside the mandate (AE gets XLE, XLV, XLF, XLU holdings). |
| universe.sources.etf_holdings.etfs | etf_holdings_provider.py:128-145 | LIVE on AE, PWA, DV, UMCC; DEAD on MAX, MAX2, ACH (source off) | universe | ETF list. **AE's `[]` is falsy, so it falls back to all 34 DEFAULT_ETFS (line 132-136)**, not "none". | delete with the source | Empty means everything, which is the opposite of what it looks like. |
| universe.sources.exchange_listings.enabled | universe_provider.py:105, 127-128, 211-223 → exchange_universe_provider.py | LIVE (MAX, MAX2 true) | universe | Adds every NASDAQ and other-listed common symbol (5,545 cached) to the extended tier, with no cap filter. On MAX and MAX2 it dilutes the screener: about 5.6k names compete for 3,000 random extended slots. | one fixed rule (off) | The screener with no sectors already returns the full US universe above the cap (2,071 names, well under its 5,000 page limit). The listings add mostly sub-cap or no-metadata names. |
| universe.sources.screener.enabled | universe_provider.py:106, 131-132, 225-243 | LIVE (all true) | universe | Runs the Yahoo screener. Its results become CORE-tier universe names. | one fixed rule (on) | This is the primary universe source. |
| universe.sources.screener.industries | screener_provider.py:88, 148-150 | LIVE on AE, PWA, UMCC (DV `[]`) | universe | Industry OR-filter. **yfscreen groups filters by field and ANDs the groups** (yfscreen screen.py:331-367, 223-241), so with both lists set, results are (sector in S) AND (industry in I). Name mismatches against yfscreen's vocabulary: AE "Logistics"; PWA "Payroll & HR Services", "Business Services", "Multi-location Services", "Electrical Equipment", "Power Infrastructure"; UMCC "Drug Manufacturers—Specialty & Generic" (em dash; Yahoo uses " - "). These match nothing. | follow the DNA, with validation against Yahoo's list | This is the only place the DNA reaches the universe, and half of PWA's entries are invalid. |
| universe.sources.screener.market_cap_max | screener_provider.py:90, 153-159 | LIVE | universe | Yahoo `intradaymarketcap` upper bound (and part of the cache key). | follow the DNA (one source with discovery.filters) | Today it duplicates discovery.filters and can disagree with it. |
| universe.sources.screener.market_cap_min | screener_provider.py:89, 152-159 | LIVE (binding for AE at $300M; not binding for PWA and DV, where discovery's $10B binds) | universe | Lower bound. | follow the DNA (one source) | same |
| universe.sources.screener.region | screener_provider.py:91, 141-142 | LIVE, but always "us" | universe | Region filter. | one fixed rule; delete the key | Constant. |
| universe.sources.screener.sectors | screener_provider.py:87, 144-146; universe_provider.py:107 | LIVE on AE, PWA, DV, UMCC (missing on MAX, MAX2, ACH = whole market) | universe | Sector OR-filter, ANDed with industries. **Invalid Yahoo sector names:** AE "Consumer Discretionary" and "Consumer Staples" (Yahoo uses "Consumer Cyclical" and "Consumer Defensive"); PWA "Financials" (Yahoo uses "Financial Services"). Combined with the AND: AE's "Internet Retail" and "Specialty Retail" (Consumer Cyclical) are excluded, and PWA's "Insurance Brokers" (Financial Services) is excluded. **PWA's effective screen is roughly "Industrial Distribution, $2B-$500B" only.** AE's is Tech software, semis and consumer electronics. (Code-derived; I could not verify the server screener cache.) | follow the DNA, with validation | This is the main DNA lever, and it is silently mis-specified on 2 of 4 desks. |
| universe.tiers.core.max_tickers | universe_provider.py:98, 290-310 | LIVE; binding only on MAX and MAX2 | universe | CORE tier cap. Curated tier-1 names come first, then screener names sorted by market cap DESC (screener_provider.py:246-247). Overflow moves to extended. With `scan_frequency=daily` on every desk, core versus extended matters only when the extended cap bites. | one fixed rule; delete | On MAX and MAX2 this guarantees the 100 largest US companies are scanned. It has no other effect. |
| universe.tiers.extended.max_tickers | universe_provider.py:99, 316-323 | LIVE; binding on MAX and MAX2 (about 5.6k → 3,000, with a weekly random seed) | universe | Extended tier cap applied after a weekly shuffle. | one fixed rule (fleet scan budget) | This is a compute budget, not thesis. |
| universe.tiers.extended.scan_frequency | universe_provider.py:390-394 | LIVE (all "daily") | universe | "daily" scans the whole extended tier. Anything else scans a third per day (395, 359-374). | one fixed rule (daily); delete | The factory already forces "daily" (portfolio_factory.py:317-323). |

**Status counts (48 settings):**

| Status | Count | Notes |
|---|---|---|
| LIVE on at least one live desk | 40 | 9 of these are MAX2-only: allowed_security_types, min_avg_dollar_volume, require_metadata, strict_min_avg_volume, ranking.model, and the 5 scan_types counted as 4 live plus 1 in the dead-elsewhere sense. 2 are live only on paused UMCC: ai_refinement.* |
| DEAD | 3 | stale_days_threshold, total_watchlist_slots, ranking.news_max_age_days (inert while headlines are off) |
| DISPLAY-ONLY | 5 | universe.filters.* |
| BOOKKEEPING | 0 | |

Partially dead:
- The 5 `scan_types.*` keys are dead on 6 of 7 desks.
- `etf_holdings.etfs` is dead on 3 desks.
- `max_sector_pct` has its value ignored on the 3 non-Stage-3 desks.
- `universe.enabled`, `screener.region` and `scan_frequency` are live but constant.

## Hidden settings (read with a default, absent from every live config)

| key | default | where read | effect |
|---|---|---|---|
| discovery.sector_filter | None | stock_discovery.py:590-594 | The only scan-time sector restriction (fuzzy match on `.info` sector). Unset on all desks, so ETF and curated names from any sector pass. Written only by the wizard path (portfolio_registry.py:722, 737, 766, 773). |
| discovery.watchlist.sector_weights | {} | watchlist_manager.py:189, 2137-2172; stock_discovery.py:2087 | Bucketed mode (per-sector slot quotas). Off. |
| discovery.max_scan_tickers | 3000 | stock_discovery.py:1946-1951 | Caps the scan universe after a weekly-seeded shuffle of core + extended. On MAX and MAX2 (3,100 names) it drops about 100 random names, possibly including core. |
| discovery.min_discovery_score | 30 | stock_discovery.py:1666, 1698 | Score-all "candidate" threshold. Does not gate the board, because ScoreStore keeps all scores. |
| discovery.store_coverage_floor | 0.5 (`_STORE_UNIVERSE_COVERAGE_FLOOR`, stock_discovery.py:64) | stock_discovery.py:1297-1303 | Minimum local bar-store coverage before falling back to a network prewarm. |
| discovery.scan_thresholds.{momentum_breakouts, oversold_bounces, sector_leaders, volume_anomalies, relative_volume_surge}.* | 10 / 10 / 1.3; RSI 35 / 1.3; 5; 2.0; RVOL 4.0 / 2.0% | stock_discovery.py:853-856, 907-940, 967-968, 1041-1042, 1101-1103 | Specialized scan thresholds (MAX2 only). |
| discovery.watchlist.coverage_capture | False | coverage_capture.py:98, 104-124 | Stage 4 telemetry. Off, so its reads of stage3, enforce and floor are inert. |
| universe.allow_funds | [] | stock_discovery.py:630 | Per-ticker exemption from the fund/instrument filter. |
| metadata.hydrate_all | False (env `MCR_METADATA_HYDRATE_ALL` overrides) | metadata_cache.py:143-150 | Local-only `.info` metadata (Stage 1/2). Off on all desks, so the legacy network sector backfill runs (watchlist_manager.py:564-618). |
| metadata.sector_coverage_rel_factor | 0.60 | metadata_coverage.py:62-69, 180-184, 345 | Relative coverage floor versus the desk median (Stage 3 desks). |
| metadata.sector_coverage_history_window | 5 | metadata_coverage.py:333-337 | Same as above. |
| metadata.sector_coverage_min_observations | 3 | metadata_coverage.py:339-342 | Same as above. |
| scan_contract.board_delta_max | 0.25 (scan_health.py:57) | watchlist_manager.py:1040-1049 | Deterministic guard: a rebuild may not shrink the board by more than 25%. |
| scan_contract.min_healthy_board | min(30, max(10, 2 × max_positions)), else 30 | scan_health.py:64-79; watchlist_manager.py:99-101, 1035-1036 | Thin-board threshold. |
| universe.tiers.core.max_tickers / extended.max_tickers / extended.scan_frequency | 100 / 300 / "rotating_3day" | universe_provider.py:98-99, 390 | Defaults if keys are removed. All desks set them explicitly. |
| universe.sources.{curated, etf_holdings, exchange_listings, screener}.enabled | True / True / False / False | universe_provider.py:103-106 | Note: if screener.enabled were removed, the screener would turn **off**. |
| discovery.ranking.news_max_age_days | 2 | stock_discovery.py:1842 | (MAX2 has it explicitly.) |
| discovery.filters.min_avg_dollar_volume (ranking only) | 25,000,000 | stock_discovery.py:1891 | Liquidity-points denominator if the filter is absent. |
| (hardcoded, not config) | delta_weight 0.3; ScoreStore recency 7 days (score_store.py:34); keep_days 30; poor performer = ≥3 sells with >75% STOP_LOSS; legacy sector cap 25.0 | watchlist_manager.py:1374-1377, 1370, 1808-1860, 1937 | The config keys for poor-performer removal are already listed as ignored (config_keys.py:49-51). |

## How a ticker gets from "the whole market" onto a desk's watchlist

1. **Trigger.** The cron, API or `mcr` scan calls `WatchlistManager.update_watchlist` (watchlist_manager.py:1215). That calls `discover_stocks` (stock_discovery.py:2146), which builds `StockDiscovery` (267), which builds `UniverseProvider(portfolio_id)` (universe_provider.py:90). The universe is rebuilt from scratch on every scan.
2. **Sources, in this order** (universe_provider.py:116-138):
   - (a) **Curated** (140-176). Uses `portfolios/<id>/curated_universe.json` (the 5-15 interview seeds written by `portfolio_registry._save_curated_universe` at :566). If that file is absent, microcap/smallcap registry desks get the global `data/curated_universe.json` (387 names), and others get nothing. Tier-1 names go to CORE, tier-2 to EXTENDED.
   - (b) **ETF top holdings** (191-209), into EXTENDED. Unfiltered and sector-blind. About 80-549 names per desk from the shared cache. An empty `etfs` list means all 34 defaults.
   - (c) **Exchange listings** (211-223, MAX and MAX2 only), into EXTENDED. 5,545 common-stock symbols; ETFs, test issues, warrants, rights, units and fund names are dropped (exchange_universe_provider.py:89-136).
   - (d) **Yahoo screener** (225-243, every desk), into CORE. `region=us` AND (sector OR …) AND (industry OR …) AND market cap in range (screener_provider.py:126-161; yfscreen ANDs field groups). Sorted by market cap descending, up to 20 × 250 rows. Fund-like rows are dropped. Dotted and 5-character F/Y symbols are dropped (164-179). Cached 24h per filter signature, with a fallback to the last non-empty cache. UMCC then filters through Claude (448-548).
3. **Tiers** (universe_provider.py:276-327). Duplicates keep the higher tier. CORE is capped at `tiers.core.max_tickers`=100 (first in insertion order: curated, then the largest screener names); overflow moves to EXTENDED. EXTENDED is shuffled with a weekly seed and cut to `tiers.extended.max_tickers`=3000. `scan_frequency=daily` takes all of EXTENDED (390-404).
   - Measured on 2026-10-08: MAX had 2,071 screener + 5,545 exchange names, giving 100 + 3,000. ACH had 2,060 screener + 387 global curated names, giving 2,204 total.
4. **Scan cap** (stock_discovery.py:1939-1951). The whole list is re-shuffled with a weekly seed and cut to hidden `max_scan_tickers`=3000. MAX and MAX2 each scanned 3,000.
5. **Bars** come from the local Parquet store when it is warm and covers at least 50% of the desk's universe; otherwise from a network prewarm (1229-1327, 1591-1611, 1967-1968).
6. **Price/volume prefilter, bars only** (523-564): `min_price` (or $5), `max_price`, 20-day `min_avg_volume` (with the 5-day 2× escape unless strict), `min_avg_dollar_volume`.
   - Measured: MAX 3,000 → 1,936; MAX2 3,000 → 1,505; ACH 2,204 → 2,006.
7. **Fundamentals.** `.info` is prewarmed for survivors (1459-1523). On deterministic desks it comes from the cache only (8 refreshes at most), and names without usable fundamentals are excluded as DEGRADED (1370-1436).
8. **Per-name filters** (`_passes_filters` 566-648):
   - market cap in [min, max], skipped if unknown unless `require_metadata`
   - `discovery.sector_filter` (unset everywhere)
   - gross margin ≥ 0
   - revenue growth ≥ -15%
   - SPAC/blank-check name screen
   - fund/instrument screen (`allowed_security_types`, `allow_funds`)
9. **Rank.**
   - **Score-all desks** (1547-1825): the 6-factor `StockScorer` scores every survivor, and all scores go to ScoreStore. Measured: MAX scored 1,717 (1,688 at ≥30); ACH scored 1,945.
   - **MAX2** (1961-2143): 5 specialized scans, deduplicated, then `max2_two_day_expected_return` re-rank on a top-`max_candidates` shortlist, cut to 100.
10. **Board pool** (watchlist_manager.py:1363-1458).
    - Takes ScoreStore `get_top_by_blended(n = 2 × max_tickers, delta_weight=0.3)`, using only scores from the last 7 days.
    - A fossil guard drops pool names this scan did not see, unless the scan was degraded.
    - Live discoveries are merged in: for score-all desks only new names, for MAX2 all of them (they replace the score rows).
    - Note: the pool keeps dict insertion order, not a re-sort.
11. **Guards, Stage 3 / deterministic desks only.**
    - Metadata coverage gate: at least 90% of the prospective board must have a known sector, and coverage must not fall far below the desk's median (1497-1504).
    - Fail-closed resolution write guard: balanced reconciliation, no unresolved names on the board, a minimum board size, and at most a 25% shrink (1506-1562).
    - Either guard blocking keeps the old board untouched.
    - Poor-performer removal (more than 75% STOP_LOSS exits over 3 or more sells) runs before step 2 on legacy desks and after the guards on gated desks (1315-1318, 1565-1581).
12. **Rebuild** (1583-1652). CORE names from `core_watchlist.jsonl` and CORE-sourced entries are always kept (none found locally). Then the top non-CORE names fill up to `max_tickers`. Sectors and market caps are backfilled (1654-1674).
13. **Removals after the rebuild** (1676-1680).
    - Sector balance: Stage 3 caps each classified sector at `max_sector_pct` × max_tickers. Legacy caps at a hardcoded 25% × current board (Unknown counts as a sector). Null disables it.
    - Removed names are not refilled.
    - `enforce_max_size` trims the lowest scores if the board is over `max_tickers`.
    - Social sentiment is attached (1682-1700).
    - Measured boards: MAX 500, MAX2 100, ACH 150.
14. **To the PM.** Analyze loads ACTIVE watchlist names minus held names (unified_analysis.py:463-476), rescores and gates them, and the PM prompt shows only the top 50 unless `full_watchlist_prompt` is set (ai_allocator.py:94, 253).

**Where the DNA text has influence:** I confirmed that no scan, universe or watchlist module reads `strategy_dna`. Its influence is limited to the following:
- **At birth**, through `portfolio_factory.interview_mandate` (portfolio_factory.py:110-183) into `birth` (268-287):
  - The universe preset (microcap … allcap) sets `discovery.filters`, `universe.filters`, the ETF list and the benchmark (portfolio_registry.py:649-684). The preset also decides whether the global 387-name curated list is used.
  - `screener.sectors`, `industries` and caps are written only if the interview returned non-empty sectors or industries (portfolio_factory.py:269). Nothing validates them against Yahoo's vocabulary, which is the likely origin of the invalid names above.
  - The 5-15 curated seeds go to `curated_universe.json`. They get no score boost.
- **When the DNA is edited**: `dna_change.build_proposal` re-runs the interview and proposes only the min/max market cap as `universe.filters` changes (dna_change.py:28-36). Once approved, the API copies them to `discovery.filters` and the screener caps (api/routes/portfolios.py:438-463). It never proposes sectors or industries, so **editing the DNA never changes the screener's sector/industry filter**.
- **UMCC's `ai_refinement.prompt`** is a separate hand-written thesis text used at universe time.
- **MAX, MAX2 and ACH** have no sectors or industries, so their universe is DNA-blind apart from the cap range.

## Surprises worth acting on
1. **PWA's and AE's screeners are mis-specified.**
   - Yahoo sector names are invalid: "Financials", "Consumer Discretionary", "Consumer Staples".
   - 5 of PWA's 7 industries are invalid.
   - The sector AND industry combination removes PWA's Insurance Brokers and AE's retail industries.
   - PWA's DNA universe probably collapses to "Industrial Distribution ≥$2B", plus 80 S&P top holdings from ETFs.
   - UMCC's em-dash Drug Manufacturers entry matches nothing.
   - Unsure whether Yahoo returns empty or an error for unknown values. An error would push the screen onto the stale-cache fallback. Check `screener_cache.*.json` counts on the server.
2. **AE and PWA reject companies over about $1T**, because `max_market_cap_m` is 999999 ($999.999B). On an AI-economy desk that excludes NVDA, MSFT and similar. MAX2 rejects companies over $3T.
3. **The dashboard's Discovery settings show `universe.filters`, which the scan never reads.** On MAX, MAX2 and ACH the shown liquidity and price floors differ from what the scan uses. `dna_change.alignment` also reads the stale copy.
4. **The 25% sector cap fights sector-themed DNA.** On AE, PWA and DV the configured value is ignored (hardcoded 25). Removed names are not refilled, so those boards fill with off-mandate names from ETF holdings and the global curated list.
5. **`etfs: []` means all 34 default ETFs, not none** (AE).
6. **On MAX and MAX2, exchange listings dilute the screener.** About 5.6k names compete for 3,000 random weekly slots, and only the top 100 by market cap are guaranteed a scan.
7. **Dead settings:** `stale_days_threshold`, `total_watchlist_slots`, `news_max_age_days`, and `scan_types` on score-all desks. None of them are on the `config_keys.IGNORED_KEYS` list yet.
