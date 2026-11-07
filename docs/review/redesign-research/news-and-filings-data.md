# Research 2: news, earnings dates, estimates and filings for MCR

Researched 2026-11-07. This is web research plus live read-only probes run from the Mac on 2026-11-07, a Saturday, so the market was closed. The Mac checkout pins `yfinance==0.2.65` (requirements.txt:92). I did not check the server venv. No repo files were changed.

Each claim below is tagged:
**[tested]** means I ran it today and saw the result.
**[doc]** means it comes from the provider's own page.
**[3rd]** means it comes from a third-party page or from memory of provider docs that I could not render. Verify these before relying on them.

---

## 1. Why yfinance `.news` broke, and what fixes it

**Cause [doc].** Yahoo retired the internal endpoint that `Ticker.news` / `get_news()` called, `https://finance.yahoo.com/xhr/ncp?queryRef=...&serviceKey=ncp_fin`. It now answers 404.
- At first the 404 body was valid JSON (`{"message":"Not Found"}`), so yfinance found no `data.tickerStream.stream` and silently returned `[]`. This fits MCR's "since about 2026-10-01".
- Around 2026-11-03 the 404 body changed to an HTML page saying "Will be right back". yfinance now matches that text and raises `*** YAHOO! FINANCE IS CURRENTLY DOWN! ***`, even though Yahoo is up. Every failing call also cycles cookie strategies and retries, which adds Yahoo traffic on the same IP as the price fetches.
- Sources: yfinance issue [#3004](https://github.com/ranaroussi/yfinance/issues/3004) (opened 2026-10-19, closed 2026-11-03) and a [Qiita write-up, Nov 2026](https://qiita.com/sakutto-panda/items/020070eb8131fd2a7368). Other projects hit the same break from 2026-10-02, for example [nuri-quant #1921](https://github.com/researcherhojin/nuri-quant/issues/1921) and [trading_skills #146](https://github.com/staskh/trading_skills/issues/146).

**Current behaviour on 0.2.65 [tested].** `yf.Ticker("JAKK").news` and `yf.Ticker("NVRI").news` both raise `RuntimeError: *** YAHOO! FINANCE IS CURRENTLY DOWN! ***`. They no longer return `[]`. `scripts/macro_context.py` catches per-ticker exceptions, so this stays silent. The notes in that file ("0.2.65 Ticker.news gives []") are now out of date.

**Upstream fix [doc].** PR #3018 moved `get_news()` to Yahoo's news GraphQL query, the same request the quote page uses. It shipped in **yfinance 1.8.0 on 2026-11-03** ([PyPI](https://pypi.org/project/yfinance/#history)). Known limits:
- It returns English only. A non-en-US locale silently returns zero.
- Some items are loosely related to the ticker.
- Results are not strictly newest-first, so sort by `pubDate`.
- The response uses the nested `content` shape. MCR's parser already handles that shape.
- The "Will be right back" outage check is still in the code, so false outage errors can come back.

Upgrading from 0.2.65 to 1.8.0 is a major-version jump that also touches the price and `.info` paths. Do not treat it as a drop-in change. It would need its own staged release with a parity check.

**Alternatives that work today with no upgrade.**

| Endpoint | Result [tested 2026-11-07] | Notes |
|---|---|---|
| `yf.Search(sym, news_count=10).news` on 0.2.65 (calls `query2.finance.yahoo.com/v1/finance/search?q=SYM&newsCount=N`) | 10 items each for JAKK and NVRI, all dated 10-26 to 11-06, each with `relatedTickers` | Tags are a bit noisy: an NVRI item was also tagged NVDA. Filter on `sym in relatedTickers`. |
| Yahoo per-ticker RSS: `https://feeds.finance.yahoo.com/rss/2.0/headline?s=SYM&region=US&lang=en-US` | HTTP 200. AAPL 16 items, JAKK 19, NVRI 20. Newest item 11-06 or 11-07. NVRI's feed included "Enviri Corporation Reports Third Quarter 2026 Results". | No ticker tags (one feed per symbol). A comma list such as `s=JAKK,NVRI,AAPL` returns only 16 items for all three, so call one symbol at a time. Yahoo's general RSS index feeds are reported dead since early Oct ([Feeder](https://feeder.co/knowledge-base/rss-content/yahoo-news-rss-feeds/)). |

Both alternatives are unofficial Yahoo surfaces. They come with no SLA, and Yahoo's terms limit them to personal, non-commercial use. They also share Yahoo's throttling budget with MCR's price and `.info` fetches. MCR's memory already records that throttling compounds, so keep this volume low.

---

## 2. News APIs for this use

The target is about 100–300 names. The system is personal and non-commercial, and it feeds headlines to an LLM PM on a private, Tailscale-only dashboard.

| Provider | Cost | Rate limit | History | Ticker tagging | Licence (storing / LLM) |
|---|---|---|---|---|---|
| **SEC EDGAR** (8-K etc.) | Free | 10 req/s per user, all machines combined. Above that the IP is limited until the rate stays under the cap for 10 min [doc](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) | All filings. Full-text search from 2001 | Exact: by CIK, and 8-K item codes are structured fields [tested] | US government data. No licence restriction on storing it or feeding it to an LLM. Only the fair-access rules apply. |
| **Yahoo RSS / Search** (unofficial) | Free | Undocumented. Shares the yfinance throttle | About 10–20 recent items per ticker | Search has `relatedTickers` (noisy). RSS is one feed per symbol | Yahoo ToS, personal use. Headline and summary only. |
| **Massive (formerly Polygon) `/v2/reference/news`** | **Free on Stocks Basic.** Paid plans from $29/mo | Basic: 5 calls/min [3rd]. Paid: unlimited | Basic: 2 years. Paid: from 2016 [doc](https://massive.com/docs/rest/stocks/news) | Good. A `tickers[]` array plus per-ticker `insights` (sentiment and a reason). One call can return up to 1,000 articles across all tickers, filtered by `published_utc.gt`. | Individual plans are for "individual use only" [doc](https://massive.com/pricing). The terms page does not cover AI use. Personal internal use fits. Benzinga's news dataset is a separate $99/mo add-on. |
| **Finnhub** | Free tier. Paid plans for estimates and transcripts | 60 calls/min [3rd]. One CLI wrapper says 30/min, so verify | Company news: 1 year on free [3rd] | Good, per-symbol query. North American companies only on free [3rd] | "Strictly for personal use". Must not "redistribute or share... derived results". Delete data when the subscription ends [doc](https://finnhub.io/terms-of-service). Private LLM use looks fine. Publishing outputs does not. |
| **Alpha Vantage `NEWS_SENTIMENT`** | Now marked **Premium** in the docs [doc]. Paid from $49.99/mo (75 req/min) [doc](https://www.alphavantage.co/premium/) | Free: 25 req/day | Long history | Good: multiple tickers per call, plus per-ticker relevance and sentiment | Personal-use terms. Not worth paying for here. |
| **Tiingo News** | Probably not on free Starter. Power is $30/mo individual, $50 internal commercial [doc](https://www.tiingo.com/about/pricing). Whether news is included on Power was not confirmed. | Power: 10k req/hr | 3 months queryable, plus new data | Tagged | "Internal use only", meaning personal and not shown to others. |
| **Marketaux** | Free 100 req/day, but only **3 articles per request**. Basic $29/mo: 2,500 req/day, 20 articles [doc](https://www.marketaux.com/pricing) | as stated | Not stated | Entity-tagged, with sentiment | ToS not reviewed. The free tier is too thin. |
| **NewsAPI.org** | Free Developer plan: 100 req/day, 24-hour delay, 1 month of history, **development use only, no production even internally**. Business plan $449/mo [doc](https://newsapi.org/pricing) | — | — | No ticker tagging, keyword search only | **Ruled out.** |
| **Benzinga** | Basic News API through AWS Marketplace, listed as no-fee: headline, teaser, link [3rd](https://aws.amazon.com/marketplace/pp/prodview-xwgvhwowjmw3g). Through Massive: $99/mo | — | — | Good | Gives headlines only. Signup is through AWS. Worth a look later, not needed now. |
| **FMP** | Free 250 calls/day. Paid tiers about $22, $59 and $149/mo billed annually [3rd](https://multiples.vc/compare/fmp-api-alternatives). The pricing page returned 403 to my fetch. | Free: 250/day | Free: limited | Tagged | Free tier is for individual, non-commercial use [3rd]. Which tiers include news and calendars was not confirmed. |
| **GDELT DOC 2.0** | Free | About 1 request per 5 s. Blocks are per IP and can outlast the violation [3rd](https://blog.gdeltproject.org/?p=15416) | From 2017. Article lists cover only the last 3 months of the window | **None.** Keyword search by company name. Very noisy for microcaps. | Open. **Ruled out**: poor precision for this universe. |
| **Press-release wires (RSS)** | Free | — | Latest items only | Ticker only as text in the body, e.g. "(NASDAQ: TENX)" | PR Newswire `https://www.prnewswire.com/rss/news-releases-list.rss` returns 200, but only the **20 most recent** releases [tested]. You would have to poll every few minutes and regex out tickers. GlobeNewswire RSS returned 403 to curl [tested]. The Business Wire home RSS says the channel was "deactivated by the administrator" [tested]. **Not worth it**: the material releases also reach Yahoo RSS, Massive and EDGAR 8-K Ex-99.1. |

**On LLM use.** Stick to the headline, summary, timestamp, source and link that the APIs return. Do not scrape article bodies, because those carry the publisher's copyright and are not covered by the API licence. SEC filings are public, so the full text of an 8-K or press-release exhibit can go into the prompt. Every provider above prohibits redistribution. That matters only if MCR outputs are ever published, for example in the article asset packs.

---

## 3. Earnings dates, estimates and guidance

### Earnings dates

| Source | Result [tested 2026-11-07] | Verdict |
|---|---|---|
| yfinance 0.2.65 `Ticker.calendar` (quoteSummary `calendarEvents`) | JAKK shows `Earnings Date: 2026-10-22`. NVRI shows `2026-11-05`. Both dates are already past: after a report, the field keeps the last date until Yahoo rolls it forward. It also returns current-quarter EPS and revenue high, low and average. | Use only for future dates. If the date is earlier than today, treat it as unknown, not as next. |
| yfinance 0.2.65 `get_earnings_dates()` (scrapes the HTML calendar) | **Stale.** The newest row is 2025-04-29 for JAKK and 2025-05-01 for NVRI, missing about six quarters. | **Do not use** on 0.2.65. |
| Nasdaq unofficial JSON: `https://api.nasdaq.com/api/calendar/earnings?date=YYYY-MM-DD` (browser User-Agent) | HTTP 200. 177 rows for 2026-11-10, with EPS forecast, number of estimates, time (before market, after hours, not supplied), and last year's date. 10-22 included JAKK with actual EPS and surprise. | Good free cross-check. One call per calendar day covers every company, so about 65 calls fill a 90-day window. Unofficial: no SLA, terms unclear. |
| Alpha Vantage `EARNINGS_CALENDAR&horizon=3month` | One call returns a CSV of every scheduled US report (1,877 rows), with estimate and pre- or post-market time. It worked even with the `demo` key [tested]. | **Best primary source.** One call per day sits inside the free 25/day. Documented API. |
| Finnhub `/calendar/earnings` | Not tested (needs a key). The free tier reportedly covers about one month [3rd](https://nexusfi.com/d/data-providers/finnhub/). | Optional third source. |
| EDGAR patterns | JAKK 8-K Items `2.02,8.01,9.01` filed 2026-10-23, 10-Q filed 10-27. NVRI 8-K `2.02,9.01` and 10-Q both filed 11-05 [tested]. | An 8-K with Item 2.02 **confirms** results came out, usually within an hour. Two ways to bound the next date: the same quarter's 8-K 2.02 date last year, give or take a week, and the 10-Q deadline (40 days after quarter end for accelerated filers, 45 for others; an NT 10-Q is a red flag). |

### Estimate revisions and guidance

- **yfinance `eps_trend` / `eps_revisions` / `earnings_estimate` / `revenue_estimate` work on 0.2.65 [tested].** NVRI shows a sharp cut: current-year EPS went from -0.39 seven days ago to -1.80 now, with 3 downward revisions in the last 7 days. JAKK shows 2 upward revisions. These come from the same quoteSummary family as `.info`. That gives free estimate-revision data for the 100–300 names: one call each per day, on the existing Yahoo budget. Coverage is thin for microcaps (JAKK has 2 estimates). An empty or NaN value means no coverage, not zero revisions.
- Alpha Vantage `EARNINGS_ESTIMATES` adds revision history [doc]. The free 25/day can't cover 300 names, and paid starts at $49.99/mo. Finnhub's estimates are paid. FMP's are unconfirmed.
- **Guidance changes.** No free structured guidance feed exists. The cheap route:
  1. When an 8-K with Item 2.02 or 7.01 arrives for a watched name, fetch its Exhibit 99.1, the press release.
  2. Have the cheap-tier model pull out any guidance range.
  3. Compare it with the range stored from the last release.

  That is about 1–3 documents per name per quarter.

---

## 4. SEC EDGAR in practice

- **Headers [doc].** Send a User-Agent of the form `"<App or company name> <admin email>"` on every request. Requests with no or a generic User-Agent get 403. Use gzip (`--compressed`). Stay at or under **10 req/s for the whole fleet**. When over the limit, the IP is throttled until the rate has stayed under the cap for 10 minutes. Responses also return 429. `data.sec.gov` needs no API key and does not support CORS ([APIs page](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)).
- **Ticker to CIK.** `https://www.sec.gov/files/company_tickers.json` [tested]. Refresh it daily. NVRI now maps to new CIK 2104052 after the June spin and sale, and a "NVRI WI" when-issued line appeared. A stale map would miss the new entity's filings.
- **Submissions JSON.** `https://data.sec.gov/submissions/CIK##########.json` [tested].
  - The `filings.recent` arrays (`form`, `filingDate`, `acceptanceDateTime`, **`items`**, `primaryDocument`, `accessionNumber`) cover at least the last year or 1,000 filings.
  - The SEC says updates usually land in under a second.
  - `items` already holds the 8-K item codes, for example AAPL 2026-11-02 `"2.02,9.01"`. You don't need to parse the document to classify the event.
  - The nightly `submissions.zip` and `companyfacts.zip` are rebuilt around 03:00 ET.
- **Firehose for low volume.** `https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=100&output=atom` is the latest 8-Ks across all filers [tested, 40 entries at count=40]. Poll it every 5–10 minutes, check filer CIKs against the watch set, then pull submissions only for matches. That is one request per poll instead of 300.
  - There is also a per-company Atom feed (`action=getcompany&CIK=...&type=8-K&output=atom`), which includes `<items-desc>` [tested].
  - The daily index (`/Archives/edgar/daily-index/2026/QTR4/form.YYYYMMDD.idx`) is the end-of-day reconciliation [tested].
- **Full-text search.** `https://efts.sec.gov/LATEST/search-index?q="phrase"&forms=8-K&dateRange=custom&startdt=...&enddt=...` [tested]. It returns JSON hits with `display_names` (including ticker), `form`, `items` and `file_date`. "guidance" in 8-Ks filed 11-05 to 11-06 gave 560 hits. Coverage starts in 2001. Path casing matters (`LATEST`). There is a deep-paging cap of 1,000–10,000 results [3rd](https://orthogonal.info/sec-edgar-full-text-search-api-efts-python/). This is an undocumented backend of the official search page, so treat it as best-effort. Use it for event sweeps such as "going concern", "reverse split" or "strategic alternatives", not as the main path.
- **companyfacts XBRL.** `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` [tested, JAKK 233 KB, 552 us-gaap concepts]. Every fact carries `filed`, `form` and `accn`, so it is **point-in-time by construction**, which guards against the look-ahead bug fixed in v26. Uses for the PM:
  - `dei:EntityCommonStockSharesOutstanding` across 10-Qs gives dilution tracking (JAKK went from 11.44M to 11.52M shares).
  - It can stand in for parts of `.info` (revenue, cash, debt) where `.info` is thin.
  - `frames` returns one concept across all companies in a single call.
- **8-K item codes as structured events.** These come from the `items` field, with no NLP needed.

  | Item | Meaning | PM use |
  |---|---|---|
  | 1.01 / 1.02 | Material agreement entered / terminated | thesis review |
  | 1.03 | Bankruptcy / receivership | hard alert |
  | 1.05 | Material cybersecurity incident | alert |
  | 2.01 | Acquisition or disposition completed | corporate action |
  | **2.02** | Results of operations | earnings happened: trigger thesis review, fetch Ex-99.1 |
  | 2.03 / 2.04 | New debt obligation / acceleration event | balance-sheet risk |
  | 2.05 / 2.06 | Exit costs / material impairment | negative event |
  | **3.01** | Delisting or listing-standard notice | hard alert (microcap critical) |
  | 3.02 / 3.03 | Unregistered equity sale / change to holders' rights | dilution, reverse split |
  | 4.01 / **4.02** | Auditor change / prior financials non-reliance (restatement) | hard alert |
  | 5.01 | Change in control | corporate action |
  | **5.02** | Officer or director departure or appointment | thesis review |
  | 5.03 / 5.07 | Bylaws or fiscal year change / shareholder vote | info |
  | 7.01 / 8.01 | Reg FD (often guidance or presentations) / other events | read Ex-99.1 |
  | 9.01 | Exhibits | ignore alone |

  Other forms worth flagging for microcaps:
  - Dilution: `S-1`, `S-3`, `424B*`
  - Late filing: `NT 10-Q`, `NT 10-K`
  - Delisting or deregistration: `25-NSE`, `15-12G`
  - Merger or spin: `425`, `DEFM14A`, `10-12B`
  - Insider buys and sells: `4` (cheap to parse)
  - Activist and holder stakes: `SC 13D/G`

  **NVRI's 2026-06-01 8-K carried Items `1.01,2.03,3.03,5.01,5.02,5.03,5.05,7.01,9.01`** [tested]. This is the sale-plus-spinoff that MCR bought into on a stale price. An item-code screen (5.01 or 3.03 in the last 30 days, so hold buys) would have caught it with no NLP.

---

## 5. Volume and cost estimate (watch set of about 300 names)

| Job | Requests/day | Cost |
|---|---|---|
| EDGAR 8-K Atom poll every 5 min, 06:00–20:00 ET | ~170 | $0 |
| EDGAR submissions JSON for matched filers, plus a nightly sweep of all 300 (at 5 req/s, about 60 s) | ~300–350 | $0 |
| EDGAR Ex-99.1 / primary document fetches (8-K 2.02 / 7.01 for watched names) | ~5–30 (peaks in earnings season) | $0 |
| EDGAR companyfacts after each new 10-Q/10-K for watched names | ~0–20 | $0 |
| `company_tickers.json` refresh | 1 | $0 |
| Massive news firehose (`published_utc.gt=<last>`, `limit=1000`) every 10 min, 24h | ~150 (well under 5/min) | $0 |
| Yahoo `Search` news, holdings only (~60 names), twice daily plus before Analyze | ~120–200 | $0 |
| Alpha Vantage `EARNINGS_CALENDAR` 3-month | 1 | $0 |
| Nasdaq earnings calendar cross-check, next 14 days | ~14 | $0 |
| yfinance `eps_trend` + `eps_revisions` for 300 names (one quoteSummary call each) | ~300 | $0 |
| Cheap-tier model to pull guidance from Ex-99.1 | ~5–30 docs/day × ~3–8k tokens | cents/day on the existing API account |

**Total:** about 1,300–1,600 requests/day. Peak EDGAR traffic is well under 1 req/s. Yahoo gets about 500 extra calls/day, mostly bunched. Cash cost: **$0/mo**, or **$29/mo** if Massive's Starter is wanted for unlimited calls and full history.

---

## Recommended data stack

1. **Filings and events: SEC EDGAR (free, authoritative, no licence limits).**
   - Daily `company_tickers.json` maps ticker to CIK.
   - An 8-K Atom poll every 5 minutes is checked against watched CIKs, followed by submissions JSON reads.
   - The `items` field turns 8-Ks into structured events: 2.02 means earnings happened (a thesis-review trigger), and 5.02, 1.01, 3.01, 4.02, 5.01/2.01/3.03 drive corporate-action and hard-alert flags.
   - Form-type flags cover S-1/S-3/424B, NT 10-Q and 25-NSE.
   - companyfacts gives point-in-time shares outstanding and core financials.
   - The required User-Agent carries Greg's real contact email, and a single shared limiter caps the fleet at 5 req/s.
   - This one source also delivers the "stale-bar / corporate-action guard" left open in the NVRI memory.
2. **Headlines: Massive free `/v2/reference/news` as primary, Yahoo as fallback.**
   - Massive: one firehose call every 10 minutes, filtered locally to the watch set. You get ticker tags and per-ticker sentiment, with 2 years of backfill on the free tier.
   - Yahoo fallback: `yf.Search(...).news` filtered on `relatedTickers`, or per-ticker RSS. Holdings only, low frequency.
   - Microcap coverage on Massive is **not yet verified**, because it needs a free key. Test it on 20 current holdings before committing. If coverage is thin, Finnhub free `company-news` (60/min, personal-use terms) is the second option.
   - Do not upgrade yfinance just for news. 1.8.0 is a separate, staged release decision.
3. **Earnings dates:**
   - Primary: Alpha Vantage `EARNINGS_CALENDAR` (one free call per day, all US names).
   - Cross-check: Nasdaq calendar JSON.
   - Confirmation: an EDGAR 8-K 2.02 confirms the event happened. Drop yfinance `calendar` dates that are already in the past, and do not use `get_earnings_dates` on 0.2.65.
4. **Estimates and guidance:**
   - Estimates: yfinance `eps_trend` / `eps_revisions`, one call per name per day, already working. Treat NaN as no coverage.
   - Guidance: the cheap model reads the 8-K Ex-99.1 and compares the new range with the stored one.
   - Skip paid estimate feeds.
5. **Health rules from MCR's own failure history.**
   - Each source records items fetched per run. Zero headlines for the watch set across two runs alerts the operator; that alert is telemetry, not PM-prompt text. Never cache an empty result. This is the gap that let news stay dark for a month.
   - Show the PM labelled facts: date, source, form or item code. Pass headlines and summaries only, never scraped article bodies.
   - Keep everything private, because every commercial feed above prohibits redistribution.

**Monthly cost: $0** (or $29 for Massive Starter). **Volume: about 1.5k requests/day.**
