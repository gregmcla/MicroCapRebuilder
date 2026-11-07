# Fit check rubric (test run, 2026-11-07)

The desk's DNA:
"Invest with a 3–5 year horizon in established insurers, home services and skilled trades, healthcare providers, distributors, and professional services businesses that stand to capture disproportionate economic value from AI adoption. Seek companies whose future AI-driven profitability is not yet fully reflected in their valuations. Favor beneficiaries of AI over suppliers of AI, rather than treating AI exposure itself as the investment objective."

Judge each company ONLY from its description and the header line. Don't count AI buzzwords in the description as evidence. Don't use what you remember about the stock price. Valuation is not judged here; the PM does that later.

Answer five questions per company:

1. industry_match — is the company's core business one of: insurer or insurance broker; home services or skilled trades (HVAC, plumbing, electrical, roofing, pest control, landscaping, repair, home building trades); healthcare provider (hospitals, clinics, care facilities, home health, labs and diagnostics that serve patients); distributor (industrial, medical, food, electronics, building products); professional services (consulting, staffing, outsourcing, engineering services, business services)?
   Values: "yes", "partly" (a material part of the business, but not the core), "no".
2. ai_role — what AI is to this company:
   "user" — AI can make its own operations cheaper or better (claims, underwriting, scheduling, dispatch, billing, coding, admin, customer service, procurement, routing);
   "supplier" — it mainly sells AI, compute, chips, data centers, or the power and construction for them;
   "disrupted" — AI threatens the core revenue, because what it sells is work AI could do for its clients (e.g. labor-hours billed, simple advice, routine processing);
   "neutral" — little AI relevance either way.
3. labor_pool — how much of its cost base is labor or routine knowledge work that AI could plausibly reduce: "high", "medium", "low".
4. keeps_savings — if it cuts costs with AI, is it likely to keep the savings rather than pass them to customers? (pricing power, local density, fragmented customers, contracted or regulated pricing that lags, scale advantages): "likely", "unclear", "unlikely".
5. established — a mature operating business, not a start-up, shell, SPAC, clinical-stage or pre-revenue company: "yes", "no".

Also give:
- evidence: up to 15 words quoted from the description that most support your ai_role answer;
- reason: one plain sentence, under 25 words.

Output one JSON object per company, one per line (JSON Lines), in this exact shape and nothing else:
{"ticker":"ABC","industry_match":"yes","ai_role":"user","labor_pool":"high","keeps_savings":"likely","established":"yes","evidence":"...","reason":"..."}

The verdict is NOT yours to give; code applies it from your answers.
