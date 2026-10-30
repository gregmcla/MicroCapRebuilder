"""The mandate-evidence validator authenticates facts; it never invents fit."""

from datetime import datetime, timedelta, timezone

import pytest

from mandate_evidence import (
    Comparison,
    EvidenceCitation,
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    MandateEvidenceStatus,
    MandateEvidenceSubmission,
    MandateRequirement,
    ReasonCode,
    RequirementClause,
    evidence_submission_from_dict,
    validate_mandate_evidence,
)


NOW = datetime(2026, 7, 29, 16, 0, tzinfo=timezone.utc)
MANDATE = "Own mission-critical businesses with revenue growth above 15%."


def _fact(**overrides) -> EvidenceFact:
    values = {
        "field": "revenue_growth",
        "value": 0.20,
        "kind": EvidenceKind.RAW_VALUE,
        "semantics": frozenset({EvidenceSemantic.GROWTH}),
        "source": "yfinance.info",
        "as_of": NOW - timedelta(days=2),
        "age_days": 2.0,
        "status": EvidenceStatus.CURRENT,
    }
    values.update(overrides)
    return EvidenceFact(**values)


def _citation(**overrides) -> EvidenceCitation:
    values = {
        "field": "revenue_growth",
        "value": 0.20,
        "kind": EvidenceKind.RAW_VALUE,
        "semantic": EvidenceSemantic.GROWTH,
    }
    values.update(overrides)
    return EvidenceCitation(**values)


def _submission(**overrides) -> MandateEvidenceSubmission:
    values = {
        "dna_quote": "revenue growth above 15%",
        "citations": (_citation(),),
        "reasoning": "The current raw growth value clears the mandate threshold.",
        "model_confidence": 0.99,
    }
    values.update(overrides)
    return MandateEvidenceSubmission(**values)


def _requirement(**overrides) -> MandateRequirement:
    clause = RequirementClause(
        field="revenue_growth",
        semantic=EvidenceSemantic.GROWTH,
        kind=EvidenceKind.RAW_VALUE,
        comparison=Comparison.GREATER_THAN_OR_EQUAL,
        target=0.15,
        max_age_days=90,
    )
    values = {
        "dna_quote": "revenue growth above 15%",
        "clauses": (clause,),
    }
    values.update(overrides)
    return MandateRequirement(**values)


def _validate(*, submission=None, evidence=None, requirements=None):
    return validate_mandate_evidence(
        mandate_text=MANDATE,
        submission=submission or _submission(),
        evidence=evidence if evidence is not None else (_fact(),),
        requirements=requirements if requirements is not None else (_requirement(),),
        evaluated_at=NOW,
    )


def test_current_exact_raw_citation_satisfying_trusted_rule_is_verified():
    result = _validate()
    assert result.status is MandateEvidenceStatus.VERIFIED
    assert result.reason_codes == ()
    assert result.citations[0].effective_age_days == pytest.approx(2.0)


def test_exact_citation_without_trusted_requirement_is_not_called_proof():
    result = _validate(requirements=())
    assert result.status is MandateEvidenceStatus.CITED_NOT_PROVEN
    assert result.reason_codes == (ReasonCode.TRUSTED_REQUIREMENT_MISSING,)


@pytest.mark.parametrize(
    "submission, reason",
    [
        (_submission(dna_quote=""), ReasonCode.DNA_QUOTE_MISSING),
        (_submission(dna_quote="a phrase the mandate never said"), ReasonCode.DNA_QUOTE_NOT_FOUND),
        (_submission(citations=()), ReasonCode.CITATIONS_MISSING),
    ],
)
def test_quote_and_citations_are_required(submission, reason):
    result = _validate(submission=submission)
    assert result.status is MandateEvidenceStatus.REJECTED
    assert reason in result.reason_codes


def test_missing_evidence_field_is_rejected():
    result = _validate(evidence=())
    assert result.status is MandateEvidenceStatus.REJECTED
    assert result.citations[0].reason_codes == (ReasonCode.EVIDENCE_FIELD_MISSING,)


def test_cited_value_must_equal_the_value_the_system_supplied():
    result = _validate(submission=_submission(citations=(_citation(value=0.30),)))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.CITED_VALUE_MISMATCH in result.citations[0].reason_codes


def test_boolean_is_not_accepted_as_the_numeric_one():
    fact = _fact(value=1)
    citation = _citation(value=True)
    result = _validate(evidence=(fact,), submission=_submission(citations=(citation,)))
    assert ReasonCode.CITED_VALUE_MISMATCH in result.citations[0].reason_codes


def test_raw_and_derived_values_are_distinct_even_when_numbers_match():
    score = _fact(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.DERIVED_SCORE,
        semantics=frozenset({EvidenceSemantic.DERIVED_RANKING}),
    )
    citation = _citation(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.RAW_VALUE,
        semantic=EvidenceSemantic.DERIVED_RANKING,
    )
    result = _validate(evidence=(score,), submission=_submission(citations=(citation,)))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.EVIDENCE_KIND_MISMATCH in result.citations[0].reason_codes


def test_a_derived_score_cannot_prove_a_raw_growth_requirement():
    score = _fact(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.DERIVED_SCORE,
        semantics=frozenset({EvidenceSemantic.DERIVED_RANKING}),
    )
    citation = _citation(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.DERIVED_SCORE,
        semantic=EvidenceSemantic.DERIVED_RANKING,
    )
    result = _validate(evidence=(score,), submission=_submission(citations=(citation,)))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.SEMANTIC_MISMATCH in result.reason_codes


def test_derived_evidence_can_be_verified_only_by_an_explicit_derived_rule():
    score = _fact(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.DERIVED_SCORE,
        semantics=frozenset({EvidenceSemantic.DERIVED_RANKING}),
    )
    citation = _citation(
        field="price_momentum",
        value=80.0,
        kind=EvidenceKind.DERIVED_SCORE,
        semantic=EvidenceSemantic.DERIVED_RANKING,
    )
    submission = MandateEvidenceSubmission(
        dna_quote="momentum score above 70",
        citations=(citation,),
    )
    requirement = MandateRequirement(
        dna_quote="momentum score above 70",
        clauses=(RequirementClause(
            field="price_momentum",
            semantic=EvidenceSemantic.DERIVED_RANKING,
            kind=EvidenceKind.DERIVED_SCORE,
            comparison=Comparison.GREATER_THAN_OR_EQUAL,
            target=70.0,
            max_age_days=5,
        ),),
    )
    result = validate_mandate_evidence(
        mandate_text="Select names with momentum score above 70.",
        submission=submission,
        evidence=(score,),
        requirements=(requirement,),
        evaluated_at=NOW,
    )
    assert result.status is MandateEvidenceStatus.VERIFIED


def test_semantic_mismatch_is_rejected_even_when_field_and_value_are_exact():
    citation = _citation(semantic=EvidenceSemantic.BUSINESS_IDENTITY)
    result = _validate(submission=_submission(citations=(citation,)))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.SEMANTIC_MISMATCH in result.citations[0].reason_codes


def test_omitted_semantic_is_honestly_cited_not_proven():
    result = _validate(submission=_submission(citations=(_citation(semantic=None),)))
    assert result.status is MandateEvidenceStatus.CITED_NOT_PROVEN
    assert ReasonCode.SEMANTIC_MISMATCH in result.citations[0].reason_codes


def test_explicitly_stale_evidence_is_rejected():
    result = _validate(evidence=(_fact(status=EvidenceStatus.STALE),))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.EVIDENCE_STALE in result.citations[0].reason_codes


def test_current_label_does_not_override_an_expired_requirement_window():
    old = _fact(as_of=NOW - timedelta(days=120), age_days=120.0)
    result = _validate(evidence=(old,))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.REQUIREMENT_NOT_SATISFIED in result.reason_codes


@pytest.mark.parametrize(
    "fact, reason",
    [
        (_fact(status=EvidenceStatus.UNKNOWN), ReasonCode.EVIDENCE_STATUS_UNKNOWN),
        (_fact(source=""), ReasonCode.EVIDENCE_SOURCE_MISSING),
        (_fact(as_of=None), ReasonCode.EVIDENCE_AS_OF_MISSING),
        (_fact(age_days=None), ReasonCode.EVIDENCE_AGE_MISSING),
    ],
)
def test_incomplete_provenance_is_cited_but_not_verified(fact, reason):
    result = _validate(evidence=(fact,))
    assert result.status is MandateEvidenceStatus.CITED_NOT_PROVEN
    assert reason in result.citations[0].reason_codes


def test_claimed_age_is_checked_against_as_of_instead_of_trusted():
    result = _validate(evidence=(_fact(age_days=1.0),))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.EVIDENCE_AGE_MISMATCH in result.citations[0].reason_codes


def test_future_dated_evidence_is_rejected():
    fact = _fact(as_of=NOW + timedelta(days=1), age_days=0.0)
    result = _validate(evidence=(fact,))
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.EVIDENCE_FROM_FUTURE in result.citations[0].reason_codes


def test_model_confidence_has_no_authority():
    low = _validate(submission=_submission(model_confidence=0.0))
    high = _validate(submission=_submission(model_confidence=1.0))
    absurd = _validate(submission=_submission(model_confidence="guaranteed"))
    assert low.status is high.status is absurd.status is MandateEvidenceStatus.VERIFIED
    assert low.reason_codes == high.reason_codes == absurd.reason_codes == ()


def test_requirement_threshold_must_actually_be_met():
    result = _validate(
        evidence=(_fact(value=0.10),),
        submission=_submission(citations=(_citation(value=0.10),)),
    )
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.REQUIREMENT_NOT_SATISFIED in result.reason_codes


def test_duplicate_system_fields_are_rejected_as_ambiguous_input():
    with pytest.raises(ValueError, match="duplicate evidence field"):
        _validate(evidence=(_fact(), _fact()))


def test_text_requirement_can_be_proven_without_hardcoding_a_desk_rule():
    fact = _fact(
        field="business_summary",
        value="Makes mission-critical industrial controls for utilities.",
        semantics=frozenset({EvidenceSemantic.BUSINESS_IDENTITY}),
    )
    citation = _citation(
        field="business_summary",
        value=fact.value,
        semantic=EvidenceSemantic.BUSINESS_IDENTITY,
    )
    requirement = MandateRequirement(
        dna_quote="mission-critical businesses",
        clauses=(RequirementClause(
            field="business_summary",
            semantic=EvidenceSemantic.BUSINESS_IDENTITY,
            comparison=Comparison.CONTAINS,
            target="mission-critical",
            max_age_days=30,
        ),),
    )
    result = _validate(
        evidence=(fact,),
        submission=_submission(
            dna_quote="mission-critical businesses", citations=(citation,)
        ),
        requirements=(requirement,),
    )
    assert result.status is MandateEvidenceStatus.VERIFIED


def test_fact_values_and_timestamps_are_validated_at_the_typed_boundary():
    with pytest.raises(ValueError, match="finite"):
        _fact(value=float("nan"))
    with pytest.raises(ValueError, match="timezone-aware"):
        _fact(as_of=datetime(2026, 7, 29, 16, 0))


def _payload(kind: str, field: str = "revenue_growth") -> dict:
    return {
        "dna_quote": "revenue growth above 15%",
        "citations": [{"field": field, "value": 0.20, "kind": kind, "semantic": "GROWTH"}],
        "reasoning": "Growth clears the bar.",
    }


def test_a_semantic_written_in_the_kind_slot_takes_the_known_kind():
    # 2026-10-29: kind "INDUSTRY_CLASSIFICATION" voided every buy of a new desk.
    submission = evidence_submission_from_dict(
        _payload("GROWTH"), known_kinds={"revenue_growth": EvidenceKind.RAW_VALUE}
    )
    assert submission.citations[0].kind is EvidenceKind.RAW_VALUE
    result = _validate(submission=submission, requirements=())
    assert result.status is MandateEvidenceStatus.CITED_NOT_PROVEN


@pytest.mark.parametrize("known_kinds", [None, {"roe": EvidenceKind.RAW_VALUE}])
def test_an_invalid_kind_without_a_known_field_is_still_malformed(known_kinds):
    with pytest.raises(ValueError, match="malformed mandate citation"):
        evidence_submission_from_dict(_payload("GROWTH"), known_kinds=known_kinds)


def test_a_valid_but_wrong_kind_is_still_rejected():
    submission = evidence_submission_from_dict(
        _payload("DERIVED_SCORE"), known_kinds={"revenue_growth": EvidenceKind.RAW_VALUE}
    )
    result = _validate(submission=submission)
    assert result.status is MandateEvidenceStatus.REJECTED
    assert ReasonCode.EVIDENCE_KIND_MISMATCH in result.reason_codes
