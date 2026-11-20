#!/usr/bin/env python3
"""Pure, typed validation for model-authored mandate-evidence claims.

The allocator currently asks a model to quote the mandate and name evidence
fields.  Field presence is not proof: a derived momentum score is not a raw
business fact, a stale value is not current evidence, and an exact citation
still does not establish that the cited fact satisfies arbitrary mandate prose.

This module deliberately owns no portfolio configuration, prompting, market
data, or persistence.  Callers supply:

* system-authored :class:`EvidenceFact` objects;
* the model's exact :class:`EvidenceCitation` objects; and
* optional, trusted :class:`MandateRequirement` objects.

The requirements are an adapter contract, not an inference engine.  They must
come from an explicit product/configuration decision outside this module.  With
no matching trusted requirement, authentic citations return
``CITED_NOT_PROVEN`` rather than being promoted into a fact about mandate fit.
Model confidence is retained only for audit and never affects the result.

Future allocator adapter contract
---------------------------------
Candidate construction should turn each prompt-visible value into an
``EvidenceFact``.  Raw fundamentals/classifications use ``RAW_VALUE``;
composite and factor scores use ``DERIVED_SCORE``.  Model output should cite
``field``, the exact prompt-visible ``value``, ``kind``, and the semantic role
it claims that evidence serves.  The validator must run on those same typed
facts before a proposal can be described as mechanically verified.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Iterable, Mapping, TypeAlias


EvidenceValue: TypeAlias = str | int | float | bool | None
_AGE_TOLERANCE_DAYS = 1.0 / 24.0  # one hour; timestamps are not always exact


class EvidenceKind(str, Enum):
    RAW_VALUE = "RAW_VALUE"
    DERIVED_SCORE = "DERIVED_SCORE"


class EvidenceStatus(str, Enum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class EvidenceSemantic(str, Enum):
    BUSINESS_IDENTITY = "BUSINESS_IDENTITY"
    INDUSTRY_CLASSIFICATION = "INDUSTRY_CLASSIFICATION"
    SECTOR_CLASSIFICATION = "SECTOR_CLASSIFICATION"
    GROWTH = "GROWTH"
    PROFITABILITY = "PROFITABILITY"
    VALUATION = "VALUATION"
    BALANCE_SHEET = "BALANCE_SHEET"
    MARKET_BEHAVIOR = "MARKET_BEHAVIOR"
    DERIVED_RANKING = "DERIVED_RANKING"
    # Who follows the stock (sell-side analyst coverage), not how it trades.
    ANALYST_COVERAGE = "ANALYST_COVERAGE"


class Comparison(str, Enum):
    PRESENT = "PRESENT"
    EQUAL = "EQUAL"
    GREATER_THAN_OR_EQUAL = "GREATER_THAN_OR_EQUAL"
    LESS_THAN_OR_EQUAL = "LESS_THAN_OR_EQUAL"
    CONTAINS = "CONTAINS"


class MandateEvidenceStatus(str, Enum):
    VERIFIED = "VERIFIED"
    CITED_NOT_PROVEN = "CITED_NOT_PROVEN"
    REJECTED = "REJECTED"


class ReasonCode(str, Enum):
    SUBMISSION_MALFORMED = "SUBMISSION_MALFORMED"
    DNA_QUOTE_MISSING = "DNA_QUOTE_MISSING"
    DNA_QUOTE_NOT_FOUND = "DNA_QUOTE_NOT_FOUND"
    CITATIONS_MISSING = "CITATIONS_MISSING"
    CURRENT_PROVENANCED_CITATION_MISSING = "CURRENT_PROVENANCED_CITATION_MISSING"
    EVIDENCE_FIELD_MISSING = "EVIDENCE_FIELD_MISSING"
    CITED_VALUE_MISMATCH = "CITED_VALUE_MISMATCH"
    EVIDENCE_KIND_MISMATCH = "EVIDENCE_KIND_MISMATCH"
    EVIDENCE_STALE = "EVIDENCE_STALE"
    EVIDENCE_STATUS_UNKNOWN = "EVIDENCE_STATUS_UNKNOWN"
    EVIDENCE_SOURCE_MISSING = "EVIDENCE_SOURCE_MISSING"
    EVIDENCE_AS_OF_MISSING = "EVIDENCE_AS_OF_MISSING"
    EVIDENCE_AGE_MISSING = "EVIDENCE_AGE_MISSING"
    EVIDENCE_AGE_MISMATCH = "EVIDENCE_AGE_MISMATCH"
    EVIDENCE_FROM_FUTURE = "EVIDENCE_FROM_FUTURE"
    SEMANTIC_MISMATCH = "SEMANTIC_MISMATCH"
    TRUSTED_REQUIREMENT_MISSING = "TRUSTED_REQUIREMENT_MISSING"
    REQUIREMENT_NOT_SATISFIED = "REQUIREMENT_NOT_SATISFIED"


@dataclass(frozen=True)
class EvidenceFact:
    """One system-supplied value exactly as exposed to the model."""

    field: str
    value: EvidenceValue
    kind: EvidenceKind
    semantics: frozenset[EvidenceSemantic]
    source: str
    as_of: datetime | None
    age_days: float | None
    status: EvidenceStatus

    def __post_init__(self) -> None:
        if not self.field.strip():
            raise ValueError("evidence field is required")
        if not isinstance(self.kind, EvidenceKind):
            raise ValueError("evidence kind must be an EvidenceKind")
        if not isinstance(self.status, EvidenceStatus):
            raise ValueError("evidence status must be an EvidenceStatus")
        if not isinstance(self.semantics, frozenset) or any(
            not isinstance(item, EvidenceSemantic) for item in self.semantics
        ):
            raise ValueError("evidence semantics must be EvidenceSemantic values")
        _validate_value(self.value, "evidence value")
        if self.as_of is not None and self.as_of.tzinfo is None:
            raise ValueError("evidence as_of must be timezone-aware")
        if self.age_days is not None and (
            isinstance(self.age_days, bool)
            or not isinstance(self.age_days, (int, float))
            or not math.isfinite(float(self.age_days))
            or self.age_days < 0
        ):
            raise ValueError("evidence age_days must be finite and non-negative")


@dataclass(frozen=True)
class EvidenceCitation:
    """The model's exact, checkable representation of one cited fact."""

    field: str
    value: EvidenceValue
    kind: EvidenceKind
    semantic: EvidenceSemantic | None

    def __post_init__(self) -> None:
        if not self.field.strip():
            raise ValueError("citation field is required")
        if not isinstance(self.kind, EvidenceKind):
            raise ValueError("citation kind must be an EvidenceKind")
        if self.semantic is not None and not isinstance(
            self.semantic, EvidenceSemantic
        ):
            raise ValueError("citation semantic must be an EvidenceSemantic")
        _validate_value(self.value, "citation value")


@dataclass(frozen=True)
class RequirementClause:
    """A trusted mechanical condition attached to mandate prose.

    ``field=None`` allows any fact with the required kind and semantic.  The
    caller—not this module—chooses the operator and target.
    """

    semantic: EvidenceSemantic
    kind: EvidenceKind = EvidenceKind.RAW_VALUE
    field: str | None = None
    comparison: Comparison = Comparison.PRESENT
    target: EvidenceValue = None
    max_age_days: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.semantic, EvidenceSemantic):
            raise ValueError("requirement semantic must be an EvidenceSemantic")
        if not isinstance(self.kind, EvidenceKind):
            raise ValueError("requirement kind must be an EvidenceKind")
        if self.field is not None and not self.field.strip():
            raise ValueError("requirement field cannot be blank")
        if not isinstance(self.comparison, Comparison):
            raise ValueError("comparison must be a Comparison")
        _validate_value(self.target, "requirement target")
        if self.comparison is not Comparison.PRESENT and self.target is None:
            raise ValueError("non-PRESENT requirements need a target")
        if self.max_age_days is not None and (
            isinstance(self.max_age_days, bool)
            or not isinstance(self.max_age_days, (int, float))
            or not math.isfinite(float(self.max_age_days))
            or self.max_age_days < 0
        ):
            raise ValueError("max_age_days must be finite and non-negative")


@dataclass(frozen=True)
class MandateRequirement:
    """Trusted interpretation supplied by a caller, never inferred here."""

    dna_quote: str
    clauses: tuple[RequirementClause, ...]

    def __post_init__(self) -> None:
        if not self.dna_quote.strip():
            raise ValueError("requirement dna_quote is required")
        if not self.clauses:
            raise ValueError("requirement needs at least one clause")
        if any(not isinstance(clause, RequirementClause) for clause in self.clauses):
            raise ValueError("requirement clauses must be RequirementClause values")


@dataclass(frozen=True)
class MandateEvidenceSubmission:
    dna_quote: str
    citations: tuple[EvidenceCitation, ...]
    reasoning: str = ""
    model_confidence: object | None = None

    def __post_init__(self) -> None:
        if any(not isinstance(item, EvidenceCitation) for item in self.citations):
            raise ValueError("submission citations must be EvidenceCitation values")


@dataclass(frozen=True)
class CitationResult:
    citation: EvidenceCitation
    status: MandateEvidenceStatus
    reason_codes: tuple[ReasonCode, ...]
    effective_age_days: float | None = None


@dataclass(frozen=True)
class MandateEvidenceResult:
    status: MandateEvidenceStatus
    reason_codes: tuple[ReasonCode, ...]
    citations: tuple[CitationResult, ...]
    matched_requirement: MandateRequirement | None


def evidence_fact_to_dict(fact: EvidenceFact) -> dict:
    """JSON-safe representation shared by candidate construction and traces."""
    if not isinstance(fact, EvidenceFact):
        raise ValueError("fact must be an EvidenceFact")
    return {
        "field": fact.field,
        "value": fact.value,
        "kind": fact.kind.value,
        "semantics": sorted(item.value for item in fact.semantics),
        "source": fact.source,
        "as_of": fact.as_of.isoformat() if fact.as_of is not None else None,
        "age_days": fact.age_days,
        "status": fact.status.value,
    }


def evidence_fact_from_dict(payload: dict) -> EvidenceFact:
    """Strictly reconstruct a system-authored fact from its JSON payload."""
    if not isinstance(payload, dict):
        raise ValueError("evidence fact must be an object")
    raw_as_of = payload.get("as_of")
    try:
        as_of = datetime.fromisoformat(str(raw_as_of)) if raw_as_of else None
        return EvidenceFact(
            field=str(payload["field"]),
            value=payload.get("value"),
            kind=EvidenceKind(payload["kind"]),
            semantics=frozenset(EvidenceSemantic(item) for item in payload["semantics"]),
            source=str(payload.get("source") or ""),
            as_of=as_of,
            age_days=payload.get("age_days"),
            status=EvidenceStatus(payload["status"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"malformed evidence fact: {exc}") from exc


def evidence_submission_from_dict(
    payload: dict,
    known_kinds: Mapping[str, EvidenceKind] | None = None,
) -> MandateEvidenceSubmission:
    """Parse the typed model contract; legacy ``evidence_fields`` fails closed.

    ``kind`` restates what the system already knows about each field. When the
    model writes something that is not a kind at all (2026-10-29: the semantic
    "INDUSTRY_CLASSIFICATION" in the kind slot voided all 10 of a new desk's
    buys), the kind is taken from ``known_kinds`` for that field. Field, value
    and semantic are still checked, and a wrong but valid kind still rejects.
    """
    if not isinstance(payload, dict):
        raise ValueError("mandate_fit must be an object")
    raw_citations = payload.get("citations")
    if not isinstance(raw_citations, list):
        raise ValueError("mandate_fit.citations must be a list")
    citations: list[EvidenceCitation] = []
    try:
        for item in raw_citations:
            if not isinstance(item, dict):
                raise ValueError("citation must be an object")
            field = str(item["field"])
            try:
                kind = EvidenceKind(item["kind"])
            except ValueError:
                if known_kinds is None or field not in known_kinds:
                    raise
                kind = known_kinds[field]
            citations.append(EvidenceCitation(
                field=field,
                value=item.get("value"),
                kind=kind,
                semantic=EvidenceSemantic(item["semantic"]),
            ))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"malformed mandate citation: {exc}") from exc
    return MandateEvidenceSubmission(
        dna_quote=str(payload.get("dna_quote") or ""),
        citations=tuple(citations),
        reasoning=str(payload.get("reasoning") or ""),
        model_confidence=payload.get("model_confidence"),
    )


def mandate_evidence_result_to_dict(result: MandateEvidenceResult) -> dict:
    """Stable audit payload; enum names remain machine-queryable reason codes."""
    return {
        "status": result.status.value,
        "reason_codes": [reason.value for reason in result.reason_codes],
        "citations": [
            {
                "field": item.citation.field,
                "value": item.citation.value,
                "kind": item.citation.kind.value,
                "semantic": (item.citation.semantic.value
                             if item.citation.semantic is not None else None),
                "status": item.status.value,
                "reason_codes": [reason.value for reason in item.reason_codes],
                "effective_age_days": item.effective_age_days,
            }
            for item in result.citations
        ],
        "matched_requirement": result.matched_requirement is not None,
    }


def validate_mandate_evidence(
    *,
    mandate_text: str,
    submission: MandateEvidenceSubmission,
    evidence: Iterable[EvidenceFact],
    requirements: Iterable[MandateRequirement] = (),
    evaluated_at: datetime | None = None,
) -> MandateEvidenceResult:
    """Validate provenance first, then prove an explicitly supplied requirement.

    Hard contradictions (missing values, stale facts, wrong values/kinds, or a
    semantic mismatch) are ``REJECTED``.  Complete, authentic citations without
    a matching trusted requirement are ``CITED_NOT_PROVEN``.  ``VERIFIED`` is
    reserved for citations that satisfy every clause of that requirement.
    """

    now = evaluated_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("evaluated_at must be timezone-aware")
    catalog = _catalog(evidence)
    requirement_list = tuple(requirements)

    top_reasons: list[ReasonCode] = []
    quote = _normalize(submission.dna_quote)
    if not quote:
        top_reasons.append(ReasonCode.DNA_QUOTE_MISSING)
    elif quote not in _normalize(mandate_text):
        top_reasons.append(ReasonCode.DNA_QUOTE_NOT_FOUND)
    if not submission.citations:
        top_reasons.append(ReasonCode.CITATIONS_MISSING)

    citation_results = tuple(
        _validate_citation(citation, catalog.get(citation.field), now)
        for citation in submission.citations
    )
    hard_reasons = {
        reason
        for result in citation_results
        for reason in result.reason_codes
        if result.status is MandateEvidenceStatus.REJECTED
    }
    if top_reasons or hard_reasons:
        return MandateEvidenceResult(
            status=MandateEvidenceStatus.REJECTED,
            reason_codes=_dedupe((*top_reasons, *sorted(hard_reasons, key=str))),
            citations=citation_results,
            matched_requirement=None,
        )

    matched = next(
        (
            requirement
            for requirement in requirement_list
            if _normalize(requirement.dna_quote) == quote
        ),
        None,
    )
    if matched is None:
        return MandateEvidenceResult(
            status=MandateEvidenceStatus.CITED_NOT_PROVEN,
            reason_codes=(ReasonCode.TRUSTED_REQUIREMENT_MISSING,),
            citations=citation_results,
            matched_requirement=None,
        )

    # A requirement cannot repair incomplete provenance or an omitted semantic
    # declaration.  Preserve the honest middle state before trying to evaluate
    # its clauses; otherwise a missing timestamp/semantic is misreported as a
    # contradiction in the mandate rule itself.
    if any(
        result.status is MandateEvidenceStatus.CITED_NOT_PROVEN
        for result in citation_results
    ):
        return MandateEvidenceResult(
            status=MandateEvidenceStatus.CITED_NOT_PROVEN,
            reason_codes=_dedupe(
                reason for result in citation_results for reason in result.reason_codes
            ),
            citations=citation_results,
            matched_requirement=matched,
        )

    clause_reasons: list[ReasonCode] = []
    for clause in matched.clauses:
        candidates = [
            (citation, catalog.get(citation.field))
            for citation in submission.citations
            if _citation_matches_clause_shape(citation, clause)
        ]
        if not candidates:
            # Exact citations exist, but none claim the semantic required by
            # the trusted rule.  That is a semantic mismatch, not weak proof.
            clause_reasons.append(ReasonCode.SEMANTIC_MISMATCH)
            continue
        if not any(
            fact is not None
            and clause.semantic in fact.semantics
            and _satisfies(fact.value, clause)
            and _within_clause_age(fact, clause, now)
            for _, fact in candidates
        ):
            clause_reasons.append(ReasonCode.REQUIREMENT_NOT_SATISFIED)

    if clause_reasons:
        return MandateEvidenceResult(
            status=MandateEvidenceStatus.REJECTED,
            reason_codes=_dedupe(clause_reasons),
            citations=citation_results,
            matched_requirement=matched,
        )

    return MandateEvidenceResult(
        status=MandateEvidenceStatus.VERIFIED,
        reason_codes=(),
        citations=citation_results,
        matched_requirement=matched,
    )


def _validate_citation(
    citation: EvidenceCitation,
    fact: EvidenceFact | None,
    now: datetime,
) -> CitationResult:
    if fact is None:
        return CitationResult(
            citation,
            MandateEvidenceStatus.REJECTED,
            (ReasonCode.EVIDENCE_FIELD_MISSING,),
        )

    rejected: list[ReasonCode] = []
    unproven: list[ReasonCode] = []
    if not _same_value(citation.value, fact.value):
        rejected.append(ReasonCode.CITED_VALUE_MISMATCH)
    if citation.kind is not fact.kind:
        rejected.append(ReasonCode.EVIDENCE_KIND_MISMATCH)
    if citation.semantic is not None and citation.semantic not in fact.semantics:
        rejected.append(ReasonCode.SEMANTIC_MISMATCH)
    elif citation.semantic is None:
        unproven.append(ReasonCode.SEMANTIC_MISMATCH)

    if fact.status is EvidenceStatus.STALE:
        rejected.append(ReasonCode.EVIDENCE_STALE)
    elif fact.status is EvidenceStatus.UNKNOWN:
        unproven.append(ReasonCode.EVIDENCE_STATUS_UNKNOWN)
    if not fact.source.strip():
        unproven.append(ReasonCode.EVIDENCE_SOURCE_MISSING)
    if fact.as_of is None:
        unproven.append(ReasonCode.EVIDENCE_AS_OF_MISSING)
    if fact.age_days is None:
        unproven.append(ReasonCode.EVIDENCE_AGE_MISSING)

    effective_age: float | None = None
    if fact.as_of is not None:
        effective_age = (now - fact.as_of.astimezone(now.tzinfo)).total_seconds() / 86400
        if effective_age < -_AGE_TOLERANCE_DAYS:
            rejected.append(ReasonCode.EVIDENCE_FROM_FUTURE)
        effective_age = max(0.0, effective_age)
        if fact.age_days is not None and abs(float(fact.age_days) - effective_age) > _AGE_TOLERANCE_DAYS:
            rejected.append(ReasonCode.EVIDENCE_AGE_MISMATCH)

    if rejected:
        return CitationResult(
            citation,
            MandateEvidenceStatus.REJECTED,
            _dedupe(rejected),
            effective_age,
        )
    if unproven:
        return CitationResult(
            citation,
            MandateEvidenceStatus.CITED_NOT_PROVEN,
            _dedupe(unproven),
            effective_age,
        )
    return CitationResult(
        citation,
        MandateEvidenceStatus.VERIFIED,
        (),
        effective_age,
    )


def _catalog(evidence: Iterable[EvidenceFact]) -> dict[str, EvidenceFact]:
    out: dict[str, EvidenceFact] = {}
    for fact in evidence:
        if not isinstance(fact, EvidenceFact):
            raise ValueError("evidence must contain EvidenceFact values")
        if fact.field in out:
            raise ValueError(f"duplicate evidence field: {fact.field}")
        out[fact.field] = fact
    return out


def _citation_matches_clause_shape(
    citation: EvidenceCitation,
    clause: RequirementClause,
) -> bool:
    return bool(
        citation.kind is clause.kind
        and citation.semantic is clause.semantic
        and (clause.field is None or citation.field == clause.field)
    )


def _within_clause_age(
    fact: EvidenceFact,
    clause: RequirementClause,
    now: datetime,
) -> bool:
    if clause.max_age_days is None:
        return True
    if fact.as_of is None:
        return False
    age = max(0.0, (now - fact.as_of.astimezone(now.tzinfo)).total_seconds() / 86400)
    return age <= clause.max_age_days + _AGE_TOLERANCE_DAYS


def _satisfies(value: EvidenceValue, clause: RequirementClause) -> bool:
    if clause.comparison is Comparison.PRESENT:
        return value is not None and value != ""
    if clause.comparison is Comparison.EQUAL:
        return _same_value(value, clause.target)
    if clause.comparison is Comparison.CONTAINS:
        return isinstance(value, str) and isinstance(clause.target, str) and clause.target in value
    if clause.comparison in (
        Comparison.GREATER_THAN_OR_EQUAL,
        Comparison.LESS_THAN_OR_EQUAL,
    ):
        if not _numeric(value) or not _numeric(clause.target):
            return False
        if clause.comparison is Comparison.GREATER_THAN_OR_EQUAL:
            return float(value) >= float(clause.target)
        return float(value) <= float(clause.target)
    return False


def _same_value(left: EvidenceValue, right: EvidenceValue) -> bool:
    # Python considers True == 1; evidence citations must not.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if _numeric(left) and _numeric(right):
        return float(left) == float(right)
    return type(left) is type(right) and left == right


def _numeric(value: EvidenceValue) -> bool:
    return bool(
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _validate_value(value: EvidenceValue, label: str) -> None:
    if not isinstance(value, (str, int, float, bool, type(None))):
        raise ValueError(f"{label} must be a JSON scalar")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{label} must be finite")


def _normalize(text: str) -> str:
    return " ".join(str(text or "").casefold().split())


def _dedupe(values: Iterable[ReasonCode]) -> tuple[ReasonCode, ...]:
    return tuple(dict.fromkeys(values))
