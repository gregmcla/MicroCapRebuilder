def _stamp_proposal_ids(allocation_data: dict) -> None:
    """Assign immutable IDs to every parsed proposal, BEFORE validation.

    Stamping after validation (the old behaviour) meant rejected proposals had
    no identity at all — the decision trace recorded `proposal_id: None` for
    every drop, so a rejected sell could not be reconciled or tracked across
    cycles. Full uuid4 hex, not truncated: these are the reconciliation keys
    for money movements and must not collide.
    """
    for key in ("allocation_plan", "sells", "trims"):
        for item in (allocation_data.get(key) or []):
            if isinstance(item, dict):
                # Never trust or preserve an identity emitted by the model.
                # Proposal IDs authorize individual trades downstream, so the
                # application—not untrusted model output—must mint them.
                item["_proposal_id"] = _uuid.uuid4().hex
