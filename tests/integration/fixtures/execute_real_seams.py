"""The real session rules, captured at import.

The integration conftest pins ``data_freshness.market_status`` to OPEN for every
test. The characterization harness wants the real rules driven by its frozen
clock, so it keeps a reference taken before any fixture runs.
"""
import data_freshness

REAL_MARKET_STATUS = data_freshness.market_status
REAL_EXECUTION_WINDOW = data_freshness.execution_window
