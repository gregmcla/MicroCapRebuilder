# Market regime: how MCR decides it, how good it is, and what to change

*Written 2026-11-03. This is analysis and a proposal only. No code was changed. Implementation waits until review phase 6 has landed, because phase 6 is editing the same files.*

## The short version

1. **The label is a simple moving-average rule, and its middle bucket is a catch-all.** "BULL" means the index has closed above both its 50-day and 200-day average for 3 days running. "BEAR" means it has closed below both. Everything else is "SIDEWAYS", and SIDEWAYS is always printed as "weak". Today the S&P 500 is 3.7% *above* its 200-day average and 1.4% below its 50-day. That's an ordinary pullback in an uptrend, but MCR calls it "SIDEWAYS (weak)", which is why recent PM theses keep saying "sideways and weak".
2. **The label doesn't predict which way the market goes next.** Over the last 5 years the S&P rose more in the 20 days after a BEAR day (+3.0% on average) than after a BULL day (+0.9%). Since 1996 the three labels lead to almost the same 20-day returns (+0.6% to +0.9%).
3. **It does predict how rough the ride will be.** After BULL days the next month's swings were about half as big as after BEAR days. A 7% drop within 20 days happened after 5% of BULL days and after 22% of BEAR days. The VIX "fear index" predicts this about as well.
4. **The stops lean the wrong way.** The regime stop is 8% below entry in BULL, 7% in SIDEWAYS and 6% in BEAR. That makes stops tightest exactly when the market swings hardest, and on index data about 4 in 10 of those extra stop-outs were back above the entry price within 60 days.
5. **That stop is in charge of most of the book today.** On the live server, 42 of 55 holdings have the regime stop as their operative stop, including all 14 at MAX. On those holdings it overrides the PM's own stop, which is usually 9–13% below entry. 39 holdings would get a different stop if the label changed.
6. **Several things that look as if they react to the label don't.** The BEAR buy-block function is never called. The position-size multiplier is 1.0 for every label. The scorer ignores its per-regime weights by design. So the label really drives two things: **the stops**, and **what the PM is told about the market**.

**Recommendation:** split the one label into two plain dials that the PM sees: **Trend** (up or down, with a buffer so it stops flip-flopping) and **Risk weather** (calm, normal or stormy, from VIX and the index's own swings). Stop linking the stop to the trend label. Offer every change as a per-desk switch, off by default, with a few weeks of shadow running first. Details are in [Recommendation](#recommendation).

---

## 1. How the label is calculated today

File: `scripts/market_regime.py`, function `analyze_regime` (lines 77–156).

- Each desk's benchmark is set in its config (`benchmark_symbol`). On the live server, MAX, MAX2, AgentEconomy, PaperworkArbitrage and DurableValue use the **S&P 500 (^GSPC)**. Asymmetric Catalyst Hunters and Unloved Microcap Cash Cows use the **Russell 2000 (^RUT)**. *Source: live `config.json` files, read 2026-11-03.*
- It downloads one year of daily closes, then works out the 50-day and 200-day averages.
- **BULL** means the last 3 closes are all above both averages. **BEAR** means they are all below both. **SIDEWAYS** is everything else (lines 122–135).
- "Strength" is "strong" when the price is more than 5% from both averages, otherwise "weak". **SIDEWAYS is always "weak"** (line 134), however strong the underlying trend is.
- The PM also gets the raw numbers: the price, both averages, the % gap to the 200-day and the 20-day return.

## 2. Everything that uses the label

The label is cached per benchmark for an hour (`portfolio_state.py:215`) and carried around as `state.regime`. Every place that reads it falls into one of three groups.

### A. Changes decisions today

| Where | What changes with the label | Effect today |
|---|---|---|
| **Regime stop**: `risk_layer.py:249` `_calculate_regime_stop` | Stop = entry −8% (BULL), −7% (SIDEWAYS), −6% (BEAR). Each desk can override this with `enhanced_trading.layer1.regime_stops`. | **Big.** It is one of four stop candidates (the PM's fixed stop, trailing, volatility and regime), and the **tightest** of the four wins (`risk_layer.py:162`). It is the winner on 42 of 55 live holdings ([section 4](#4-what-the-label-does-to-live-stops)). A breach creates an EMERGENCY stop-loss sell proposal (`risk_layer.py:505`). MAX2 already sets 5/5/5, so the label has no effect on its stops. |
| **PM prompt**: `ai_allocator.py:1412` | The "MARKET REGIME" block shows the label, its strength and the numbers. It says the label is "context for your judgment — not a mechanical constraint". | **Soft but real.** It frames how the PM reads the whole market, and theses echo "sideways and weak". The prompt also labels each holding's stop kind ("regime"), at `ai_allocator.py:1187`. |
| **Reflection lessons**: `reflection.py:140–155` | Lessons the PM wrote itself are shown only when tagged with the current label (or "ALL"). Lessons backed by the trade ledger are always shown. | **Moderate.** A label flip changes which of the desk's own lessons the PM sees. With 16 flips a year, that set reshuffles often. |

### B. Looks as if it reacts, but doesn't

| Where | Why it's inert |
|---|---|
| `market_regime.should_buy_new_positions` (BEAR buy-block) | **Nothing calls it.** It shows up in a search of `scripts/` and `api/` only where it's defined. There is no BEAR buy-block. |
| `market_regime.get_position_size_multiplier` | Returns **1.0 for every label** (lines 223–228). It is only printed and stamped on the decision trace. |
| `stock_scorer.py:129` regime weights | Ignored by design: the scorer reads `default_weights` only. |
| `min_score_threshold` per regime (e.g. `{BULL:40, SIDEWAYS:50, BEAR:60}`) | The scorer takes the **lowest** value whatever the label (`stock_scorer.py:204`). The label only stamps the trace (`unified_analysis.py:645`). |
| `capital_preservation` "auto-enable in BEAR" | Turned off (`capital_preservation.py:145`). The key is listed as never-read (`config_keys.py:60`). |
| `bayesian_weights.py` per-regime weights | Learned and stored, but nothing that makes decisions reads them. They are a learning record. |

### C. Reporting and learning only

- **Recorded on every trade:** `regime_at_entry` on buys, and `regime_at_exit` in post-mortems. These feed `factor_learning` (win rate by label, used in weight *suggestions* in reports and the API), `attribution`, `post_mortem` (the "regime changed during hold" tag), `pattern_detector` and the Trade Review explainer prompt (`api/routes/trade_reviews.py:192`).
- **Dashboard and diagnostics:** `api/routes/state.py` (desk header), `api/routes/decisions.py` (trace diff), `strategy_health`, `early_warning`, `risk_scoreboard` ("optimal exposure" of 80/60/30%), `digest_service` and `explainability`.
- **Wrong benchmark in some reports:** `strategy_health.py:100`, `risk_scoreboard.py` and `digest_service.py:243` call the regime with **no benchmark**, so they show the fleet default rather than the desk's own. They are reports only, but a ^RUT desk's health page can describe the S&P's regime.

**What this means:** improving the label changes **stops** and the **PM's market view**, plus which lessons the PM sees. Nothing else in the trading path would move.

## 3. How accurate is it? A replay of the rule over history

**Method.** I downloaded daily closes for ^GSPC, ^RUT, ^VIX and IWC (the iShares micro-cap ETF) from Yahoo on 2026-11-03 and kept them in the session scratchpad. Nothing was written under `data/`. I applied an exact copy of the rule (3-day confirmation included) to every trading day, then measured what the index did next. "5 years" means 2021-11-03 to 2026-11-03, which is 1,255 trading days. The 1996+ figures are a longer cross-check that takes in 2000–02, 2008 and 2020. The 2026-11-03 bar was downloaded during the session and may be intraday. The scripts and full output are in the shared notes folder ([Sources](#sources)).

### 3.1 How often each label occurs, and how long it lasts

| | S&P 500, 5y | Russell 2000, 5y |
|---|---|---|
| BULL | 56% of days | 41% |
| SIDEWAYS | 30% | 34% |
| BEAR | 14% | 25% |
| Label changes per year | **15.8** | **13.8** |
| Typical (median) SIDEWAYS stretch | 7 trading days | 8 |
| SIDEWAYS stretches of 5 days or less | 17 of 40 | 15 of 35 |

Since 1996 the label has changed about 16 times a year on both indexes. That's more than once a month, and many SIDEWAYS spells last about a week. Each change can move a stop by a whole percentage point.

### 3.2 Does the label predict what the market does next?

Average change in the index after a day with each label:

| | next 5 days | next 20 days | % of 20-day periods that rose | next 60 days |
|---|---|---|---|---|
| **S&P, 5y**: BULL | +0.2% | +0.9% | 67% | +2.7% |
| SIDEWAYS | +0.1% | −0.1% | 54% | +2.1% |
| BEAR | +0.6% | **+3.0%** | 66% | **+4.5%** |
| *all days* | +0.2% | +0.9% | 63% | +2.8% |
| **S&P, since 1996**: BULL / SIDEWAYS / BEAR | | +0.6% / +0.9% / +0.9% | 65 / 65 / 57% | +2.2% / +2.6% / +1.7% |
| **Russell 2000, 5y**: BULL / SIDEWAYS / BEAR | | −0.2% / +0.7% / +1.2% | 51 / 57 / 55% | 0.0% / +2.3% / +3.8% |

**No.** The order isn't BULL > SIDEWAYS > BEAR in any window. Markets tend to bounce after falls, so BEAR days are often followed by gains. The label shouldn't be treated as a forecast of direction.

### 3.3 Does the label predict risk?

| | Swings over the next 20 days (annualised volatility) | Chance of a ≥7% drop within 20 days |
|---|---|---|
| **S&P, 5y**: BULL | 11.7% | 5.0% |
| SIDEWAYS | 16.1% | 15.6% |
| BEAR | 24.5% | 21.6% |
| **S&P, 5y, by VIX level**: VIX < 15 | 10.4% | 2.9% |
| VIX 15–20 | 13.0% | 8.7% |
| VIX 20–25 | 17.0% | 19.1% |
| VIX 25–35 | 24.2% | 17.2% |
| **Russell 2000, 5y**: BULL / SIDEWAYS / BEAR | 19.2 / 20.3 / 26.3% | 16.0 / 16.8 / 25.2% |

**Yes, for risk.** Rough markets tend to stay rough for a while, so the label is a fair "weather report". The VIX does the job about as well. On the Russell, BULL and SIDEWAYS are almost the same, so only BEAR stands out.

### 3.4 What is "SIDEWAYS" really?

I split each SIDEWAYS day by where the close sat:

| Share of SIDEWAYS days | S&P 5y | S&P since 1996 | Russell 5y |
|---|---|---|---|
| **Pullback in an uptrend** (above 200-day, below 50-day) | **49%** | 49% | 45% |
| **Rally in a downtrend** (below 200-day, above 50-day) | 21% | 23% | 31% |
| **Crossing noise** (price just crossed an average, not yet 3 days on one side) | 30% | 28% | 23% |

**About half of all "SIDEWAYS" days are ordinary pullbacks in an uptrend.** For the S&P the two main kinds behave very differently. Over the next 60 days, pullbacks averaged **+4.4% (76% rose)** and downtrend rallies **−2.3% (39% rose)**. Since 1996 the figures are +3.9% and +0.3%. Lumping them together hides the most useful thing a regime label can say. **On the Russell 2000 the difference doesn't show up** (5y: +2.4% vs +2.4%; since 1996: +2.0% vs +3.0%), so small caps don't reward this split.

### 3.5 Which benchmark you pick matters

- The S&P and the Russell gave the **same label on only 67% of days** over the 5 years. On 48 days the S&P read BULL while the Russell read BEAR.
- The Russell and IWC (micro-caps) agree on 92% of days, and **today is one of the disagreements**. The Russell is SIDEWAYS (0.8% above its 200-day, after a BEAR spell around 2026-10-14 to 10-23). IWC is **BEAR** (1.9% below its 200-day and 4.3% below its 50-day).
- MAX is benchmarked to the S&P but holds many mid- and small-caps (AGYS, AVPT, SLDE, HURN, PCTY). Its stops therefore follow the large-cap market's label.

### 3.6 Today's readings, for reference

| | vs 50-day | vs 200-day | 20-day change | Current rule | Buffered trend (proposal) |
|---|---|---|---|---|---|
| S&P 500 | −1.4% | +3.7% | −3.0% | SIDEWAYS (weak) | **Uptrend, pulling back** |
| Russell 2000 | −0.8% | +0.8% | 0.0% | SIDEWAYS (weak) | **Downtrend**, still testing its 200-day after an October break |
| IWC micro-caps | −4.3% | −1.9% | n/a | BEAR | Downtrend |

## 4. What the label does to live stops

**Source:** live server, read-only (`sudo -n cat /var/lib/mcr/data/portfolios/<desk>/positions.csv` and `config.json`), read on 2026-11-03 in the afternoon. The `effective_stop` and `effective_stop_type` columns hold the operative stop as of each desk's last update, computed while both benchmarks read SIDEWAYS. My recalculation reproduced all 55 stored stops exactly.

- **58 holdings** across 7 desks. 55 have an operative stop computed; 3 new Unloved Microcap buys (INVA, AMAL, KRP) don't have one yet.
- **Which stop is in charge:** regime **42**, volatility 10, the PM's fixed stop 2, trailing 1.
- **By desk:** MAX 14 of 14; PaperworkArbitrage 8 of 10; Asymmetric 4 of 4; Unloved Microcap 4 of 5; DurableValue 6 of 11; AgentEconomy 2 of 6; MAX2 4 of 5 (its 5/5/5 setting makes the label irrelevant there).
- **It overrides the PM.** On holdings where the regime stop wins, the PM's own stop is mostly **9–13% below entry**. The regime stop pulls it up to 7%.

What the same holdings would look like under each label (nothing else changed):

| If the label were… | Stop on regime-driven holdings | Holdings whose stop changes vs today | Distance from price to stop (median) | Holdings within 5% of their stop | Total that would be given up before every stop fired |
|---|---|---|---|---|---|
| BULL | entry −8% | 39 of 55 move looser | 8.1% | 4 | $692K |
| **SIDEWAYS (today)** | entry −7% | (today) | 7.7% | 9 | $638K |
| BEAR | entry −6% | 39 of 55 move tighter | 6.7% | **12** | $582K |

*Holdings are worth $9.40M at today's prices. "Given up" = (price − stop) × shares, summed.*

**The tighter BEAR stop costs more than it saves.** These tests use indexes, which swing less than single stocks, so real stop-out rates are higher still. Buying the index on each day and holding up to 60 days:

| Index, 2006–2026 | Stop hit on BEAR days with today's −6% | with a flat −8% | Share of those hits back above entry 60 days later |
|---|---|---|---|
| IWC micro-caps | 55% | 45% | 38% |
| Russell 2000 | 50% | 40% | 46% |
| S&P 500 | 50% | 41% | 39% |

The BEAR schedule adds about 10 extra stop-outs per 100 entries, at the moment swings are widest. Roughly 4 in 10 of those stop-outs would have recovered within 60 days, and the average return after BEAR days was positive (section 3.2). The data gives no support for *tightening* stops when the label turns bearish.

## 5. Alternatives considered

Each one is judged on **accuracy** (does it say something true and useful?), **stability** (does it flip-flop?), **simplicity** (code and config) and **PM clarity** (can the PM understand and use it?).

### Option A: Richer trend labels with a buffer

There are four states: **Uptrend**, **Uptrend, pulling back**, **Downtrend, rallying** and **Downtrend**. Up or down comes from which side of the 200-day the index is on. The buffer means the trend flips only after the close moves **2% past** the 200-day. The "pulling back" or "rallying" part comes from the 50-day and is described, not used as a switch.

- **Accuracy:** good. It separates the S&P pullback from the downtrend rally, which is the distinction that mattered in 3.4.
- **Stability:** the buffered trend flips **1.8–2.8 times a year** (S&P 5y 2.8, Russell 5y 1.8, IWC 1.8; 1.8–3.0 since 1996), against about 16 for today's rule. *Without* a buffer, a 6-state version flipped about 22 times a year, worse than today. The buffer is what makes it work.
- **Simplicity:** high. It uses the same data and similar arithmetic.
- **PM clarity:** high. "Uptrend, pulling back 1.4% under its 50-day" means what it says.

### Option B: Add a "risk weather" dial (VIX, plus the benchmark's own swings)

The dial reads **Calm**, **Normal** or **Stormy**, from the VIX level and the index's last-20-day volatility, with buffered thresholds.

- **Accuracy:** the best of all the options at predicting the next month's swings (3.3). It is the honest answer to "how careful should we be right now?"
- **Stability:** moderate. VIX moves daily, so it needs a buffer.
- **Simplicity:** high. It is one more download (^VIX), plus the benchmark data already fetched.
- **PM clarity:** high.
- **Not tested: breadth** (the % of stocks above their 200-day). MCR has no breadth history, and building one needs prices for every member of the index. It could come later from the scan's bar store.

### Option C: A single trend-strength score (e.g. −100 to +100)

- **Accuracy:** weak. Split into fifths by distance from the 200-day, it shows no steady link to future returns. The S&P 5y 20-day averages ran +1.5%, +0.4%, +1.3%, +1.0%, +0.4% from the lowest fifth to the highest.
- **Stability:** smooth, with no edges to flip on.
- **PM clarity:** low. "Score 37" invites over-reading, so this is better kept as an internal number than shown to the PM.

### Option D: Each desk uses its own universe's benchmark

For example, IWC (or an equal-weight basket of the desk's watchlist) for micro-cap desks.

- **Accuracy:** sensible, since the label should describe the market the desk actually trades. The Russell-to-IWC gain is small on average (92% agreement), but the S&P-to-small-cap gap is large (67%).
- **Simplicity:** `benchmark_symbol` is already per desk, but it **also drives performance comparison** (`portfolio_state.py:1131`). It would need its own key (for example `regime_benchmark`) so the benchmark charts don't move.
- This works as an add-on to A or B, not a replacement.

### Option E: Separate what the PM sees from what drives the stops

This is a principle rather than a standalone option. The PM needs a rich, honest description. A stop rule needs something stable and mechanical, or nothing at all. Today one coarse label does both jobs.

## Recommendation

**Combine A + B + E, with D as an optional per-desk extra.**

### What the PM sees

The block would replace "Regime: SIDEWAYS (weak)" with something like:

```
MARKET (^GSPC):
  Trend: UP — 3.7% above a rising 200-day average (trend has held since <date>)
  Right now: pulling back — 1.4% below the 50-day, −3.0% over 20 days
  Risk weather: NORMAL — VIX 20.4; index swings near their 1-year median
```

- The word "weak" goes, along with the catch-all bucket.
- Following the operator-veto lesson, the block states facts and doesn't argue for a direction.
- Self-written reflection lessons are filtered by **trend** (UP or DOWN) instead of the old 3-way label. With about 2 trend flips a year instead of 16, the PM's lessons stop reshuffling.

### What drives the stops

The stop no longer depends on the trend label. Two choices, both per desk:

1. **Flat regime stop (no new code; it works today through config).** Set `enhanced_trading.layer1.regime_stops` to one value for all three labels, as MAX2 already does with 5/5/5. **Flat 7% changes nothing today**, because every label currently reads SIDEWAYS. It only stops a BEAR flip from tightening 39 holdings to −6%. That makes it the safest first step, and it is Greg's call per desk. Any change to MAX's config still needs his OK.
2. **Later, optionally:** link that component to **risk weather**, but in the direction the data supports: a little **wider** when it's stormy, not tighter. This needs its own shadow test against the stop counterfactuals before anyone relies on it.

Whether the regime stop should keep overruling the PM's own 9–13% stops at all is a separate question for Greg. It's a deliberate risk-policy decision, not a fix for the label.

### Guard against bad input

The new classifier should report its own health: how many bars it used, the date of the last bar, and which symbol it fell back to. If the data is short or stale it should say **"UNKNOWN — benchmark data stale"** instead of producing a confident label. Today, with fewer than 200 bars the "200-day" average quietly uses whatever is available (`market_regime.py:111`). If the primary benchmark fails, it quietly switches to IWM or SPY.

### Housekeeping (separate, and small)

- Delete or wire up `should_buy_new_positions`, and the all-1.0 `get_position_size_multiplier`, so nobody thinks a BEAR buy-block or BEAR sizing exists.
- Make `strategy_health`, `risk_scoreboard` and `digest_service` use the desk's own benchmark.

## Rollout

This follows Greg's standing rule: new behaviour is opt-in per desk, off by default, and new desks opt in when they're created. It starts **after phase 6 has landed**.

1. **Build the new classifier as a stand-alone, read-only function**, plus a replay test that reproduces this document's history tables. It changes nothing.
2. **Shadow period, about 4–6 weeks, all desks.** Every analyse cycle records the old label next to the new Trend, Phase and Risk weather, plus a *counterfactual* stop for each holding. Nothing changes for the PM or for the stops. Weekly comparison:
   - How often old and new disagree.
   - Which holdings would have had a different stop, and whether any stop-out would have differed.
   - Whether the new trend held through pullbacks, with flips staying around 2–3 a year.
3. **Two independent switches per desk, both off by default**, each listed in the config-key registry and shown in Desk Settings:
   - `regime.pm_view`: `classic` | `trend_weather`. Changes the PM's market block and the reflection-lesson filter.
   - `regime.stop_mode`: `by_label` | `flat`. `flat` keeps one percentage, defaulting to today's 7%.
   - Optional: `regime.benchmark` (Option D), so the regime benchmark can be moved without moving the performance benchmark.
4. **First desk.** I suggest **PaperworkArbitrage**: 8 of its 10 holdings are on the regime stop, it's an S&P desk where the pullback distinction matters most, and it isn't MAX. Turn on `pm_view` first and `stop_mode` a cycle later, so any change in behaviour can be pinned to one switch.
5. **Judge it after 4 weeks live:**
   - Theses no longer call an S&P uptrend pullback "sideways and weak".
   - No unexplained change in the number of stop-outs.
   - No increase in vetoed trades.

   Then Greg decides whether to extend it to other desks.

## Open questions for Greg

1. Should the regime stop keep overruling the PM's own wider stops, or should the PM's stop stand when it's wider? This is risk policy, not a fix for the label.
2. For the micro-cap desks, should the regime follow IWC instead of the Russell 2000? Today that would change their label from SIDEWAYS to BEAR, which shows how much the choice matters.
3. Not verified: during market hours, the regime may be computed on the current day's *partial* bar. One-hour caching makes that plausible. Worth checking when this is built.

## Decisions (2026-11-03)

Greg's direction: "no i dont want to run trials to figure this out. i want you to choose for me." So there is no shadow period, and the choices below are Claude's, made on his instruction. Where this section and the Rollout section differ, this section wins.

Timing is also Greg's call: regime work starts after the review's remaining phases are finished. Nothing here is built yet.

- **What the PM sees:** the Trend and Risk-weather view, on every desk.
- **Regime stop:** a flat 7% on every desk except MAX2, which keeps 5/5/5. The PM's wider stops do not take precedence.
- **Micro-cap desks:** keep ^RUT as their regime benchmark.
- **Input:** completed daily bars only. The label is UNKNOWN when data is stale or too short.
- **Housekeeping:** delete `should_buy_new_positions` and the all-1.0 multiplier. Use each desk's own benchmark in `strategy_health`, `risk_scoreboard` and the digest.
- **Switches:** per desk, defaulting ON.

## Built (2026-11-17)

The Decisions above are built: `scripts/market_trend.py` (classifier), `regime.pm_view`
and `regime.stop_mode` (both on by default), the housekeeping deletions, and the replay
test `scripts/tests/test_market_trend.py` on recorded history in
`tests/fixtures/market_history.csv.gz`. See "Market regime redesign" in
`PROJECT_STATE.md`. Corrections found while building:

- The 2026-11-03 bars in section 3.6 were intraday. On final closes the S&P was 1.6%
  below its 50-day and 3.5% above its 200-day (the doc says 1.4% and 3.7%), and the
  Russell was 0.2% above its 200-day (the doc says 0.8%). The labels and the buffered
  trends are unchanged.
- `risk_scoreboard` already used each desk's own benchmark (`state.regime` comes from
  the desk's config); only `strategy_health` and the digest called with no benchmark.
- No desk-config key fed `should_buy_new_positions` or the size multiplier, so no key
  was removed with them.

## On/off switch (2026-11-06)

Greg asked to be able to turn the regime off per desk and see how a desk runs without it, ahead of the redesign above. Added as `regime.enabled` in Desk Settings, on by default, so no desk changes until someone flips it. See "Market regime switch" in `PROJECT_STATE.md` for exactly what off does. The Trend and Risk-weather work above is still to do.

Live reading, 2026-11-06 (read-only, 76 holdings on 7 desks): the regime stop is the operative stop on 57. Of 781 sales in the ledgers, 7 name a regime stop in their stated reason (4 in July, 3 in November), which is too few to say whether it has helped or hurt. Older sales recorded as `STOP_LOSS` don't name which stop fired.

## Sources

- **Code:** `scripts/market_regime.py`, `risk_layer.py`, `ai_allocator.py`, `reflection.py`, `stock_scorer.py`, `unified_analysis.py`, `portfolio_state.py`, `capital_preservation.py`, `config_keys.py`, `strategy_health.py`, `risk_scoreboard.py`, `digest_service.py`, `bayesian_weights.py`, `factor_learning.py`, `post_mortem.py` and `api/routes/*`. Line numbers are as of commit `b313c4a9a`.
- **Market data:** Yahoo daily closes for ^GSPC, ^RUT, ^VIX and IWC from 1995 (IWC from 2005) to 2026-11-03, downloaded 2026-11-03.
- **Live books:** `/var/lib/mcr/data/portfolios/*/positions.csv` and `config.json` on the server, read-only, 2026-11-03.
- **Replay scripts and full output:** shared side-session notes folder `regime-audit-2026-11-03/`, outside the repo:
  - `regime_bt.py` and `bt_out.txt`: sections 3.1–3.5 and Options A and C.
  - `extra.py` and `extra_out.txt`: the stop hit rates and buffered-trend stability.
  - `live_positions_summary.csv`: section 4.
