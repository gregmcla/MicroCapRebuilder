    # Explicit block manifest for the decision trace. The old approach —
    # substring markers sniffed against the assembled prompt — silently
    # underreported: three of eight markers never matched the real headers
    # ("RECENT TRADES" vs "YOUR RECENT TRADE DECISIONS", etc.), so traces
    # claimed the model never saw blocks it demonstrably received.
    blocks_included = [
        name for name, text in (
            ("incubating", _incubation_block),
            ("no_track_record", _no_record_block),
            ("journal", _journal_block),
            ("stale_prices", _stale_block),
            ("freshness", _freshness_block),
            ("performance", _perf_block),
            ("alerts", _alerts_block),
            ("factor_intelligence", _factor_block),
            ("factor_efficacy", _efficacy_block),
            ("operator_vetoes", _veto_block),
            ("recent_trades", _trade_history_block),
            ("clustered_history", _clustered_history_block),
            ("observations", _observations_block),
            ("regime", regime_block),
            ("macro", macro_block),
            ("layer1_sells", l1_block),
            ("reentry_guard", recently_sold_block),
            ("candidates", candidates_block),
            ("sector_overlap", sector_block),
        ) if text and str(text).strip()
    ]

    return prompt, blocks_included
