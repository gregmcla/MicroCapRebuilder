# Fit check test, 2026-11-07

Read-only test of the fit check proposed in [../2026-11-07-redesign-proposal.md](../2026-11-07-redesign-proposal.md), using the AI-beneficiaries DNA. Nothing in MCR changed.

## What ran

- **Universe.** Every company on the server whose Yahoo industry matches the DNA (26 industries, 716 names), cut to $1B and up: 362 companies. Descriptions come from the server's saved Yahoo company records.
- **Raters.** Two AI models rated every company against the [rubric](rubric.md): Haiku (the cheap one) and Sonnet. Each answered five questions: industry fit, AI's role (user, supplier, disrupted or neutral), size of the automatable labor cost, whether it keeps the savings, and whether it's an established business. Code then applied the verdict:
  - **Out** if it's outside the industries, an AI supplier, at risk from AI, little affected by AI, or not established.
  - **In** if it's an AI user with medium or high labor cost that likely keeps the savings.
  - **Unsure** otherwise.
- This test ran through Claude Code helpers, not the paid API, so it cost no API money. The production cost is in [cost-estimate.md](cost-estimate.md).

## Results

| Tier | Companies | Meaning |
|---|---|---|
| Strong fit | 27 | Both raters say in |
| Likely fit | 39 | One says in, the other unsure |
| Unclear | 111 | Both unsure, nearly always on "keeps the savings" |
| Raters split | 10 | One says in, the other out |
| Likely out | 49 | One says out, the other unsure |
| Out | 126 | Both say out |

The two raters reached the same verdict on 73% of companies. On individual questions they agreed 84% on industry fit, 81% on AI's role, 75% on labor cost and 73% on keeping the savings.

Every company with both models' answers and reasons is in [results.csv](results.csv).

## What it shows

- **The strong-fit list reads like the DNA.** Distributors (McKesson, Ferguson, Sysco, US Foods, Watsco, Pool, Core & Main, SiteOne, Applied Industrial), brokers (Aon, Gallagher, Brown & Brown), route-based services (Cintas, Rollins, UniFirst, Vestis), and home care and clinics (Addus, Aveanna, Concentra, Chemed, BrightSpring).
- **The "out" reasons make sense.** Lab instrument makers (Thermo Fisher, Danaher, Agilent, Waters) and HVAC equipment makers (Trane, Carrier) are manufacturers. Veeva is a software supplier. Thomson Reuters is at risk from AI. UPS and FedEx are outside the industries.
- **The splits are real judgement calls.**
  - Berkshire is a conglomerate.
  - Waste haulers aren't named in the DNA.
  - Electronics distributors (Arrow, Avnet) and WESCO ride AI supply demand.
  - TriNet sells payroll work AI could commoditize.
- **Insurers are the open question.** Most P&C and life insurers land in Unclear, because neither model can say whether insurers keep AI savings or compete them away in pricing. That is the thesis's real uncertainty. The fit check can't settle it; your charter can, by saying whether insurers count.
- **Duplicate share classes** (WSO and WSO-B, BRK-A and BRK-B) need merging.

## What it would take to rely on it

- **Labels.** You label about 100 companies, weighted toward Unclear and Likely out, so we can measure misses.
- **Insurers.** Decide whether insurers are in, and the Unclear pile shrinks by about 40.
- **Inputs.** Read the 10-K business section instead of the short Yahoo description for the Unclear names.

## Correction, same day

The first rule also required "likely keeps the savings" before a company counted as in. The DNA doesn't ask for that. It names insurers outright, and whether a company will capture outsized value from AI is the PM's judgement, not the fit check's. With that requirement dropped (in = in the DNA's industries, an established business, an AI user, medium or high labor cost), the two raters agree on 81%:

- **In (both raters):** 161, including 62 insurers.
- **Out (both raters):** 126.
- **Raters disagree or unsure:** 75.

The insurer question above is withdrawn: the DNA answers it.
