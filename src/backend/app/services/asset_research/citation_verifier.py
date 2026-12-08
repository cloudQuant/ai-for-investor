"""External EvidenceRegistry and NumericClaim citation verifier for public reports.

All LLM-generated or persisted v2 report payloads must be verified against an
externally supplied, server-frozen ``EvidenceRegistry`` rather than extracting
allowed evidence IDs from the payload itself.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.schemas.asset_research import NumericClaim, ReportSection
from app.services.asset_research.evidence_registry import EvidenceRegistry

NUMERIC_CLAIM_TOLERANCE = 1e-4

_CANDIDATE_ONLY_KEYS = {
    "candidate_decision",
    "candidate_decision_json",
    "confidence",
    "prediction_heads",
    "probabilities",
    "expected_net_utility",
}

_NON_CURRENCY_UNITS = frozenset({"RATIO", "PERCENT", "BPS", "VOL_PTS", "DAYS", "COUNT", "SCALAR"})

_ISO_TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
)
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_EVIDENCE_ID_RE = re.compile(r"\b[a-z][a-z0-9_]*:[0-9a-f]{16,64}\b", re.IGNORECASE)
_HORIZON_TOKEN_RE = re.compile(
    r"\b(?:session-\d+d|(?:1|5|7|20|30|60|90|180|365)d)\b", re.IGNORECASE
)

_PERCENT_RE = re.compile(r"(?<![A-Za-z0-9_])([-+]?\d+(?:\.\d+)?)\s*[%％]|百分之\s*(\d+(?:\.\d+)?)")
_BPS_RE = re.compile(
    r"(?<![A-Za-z0-9_])([-+]?\d+(?:\.\d+)?)\s*(?:bps|bp|个基点|基点)(?![A-Za-z])",
    re.IGNORECASE,
)
_VOL_PTS_RE = re.compile(
    r"(?<![A-Za-z0-9_])([-+]?\d+(?:\.\d+)?)\s*(?:vol_pts|vol\s+pts|个波动率点|波动率点)(?![A-Za-z])",
    re.IGNORECASE,
)
_CURRENCY_PREFIX_RE = re.compile(r"(?:[$¥€£])\s*([-+]?\d[\d,]*(?:\.\d+)?)")
_CURRENCY_SUFFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_])([-+]?\d[\d,]*(?:\.\d+)?)\s*"
    r"(?:USD|USDT|USDC|CNY|RMB|EUR|JPY|GBP|HKD|CHF|AUD|CAD|SGD|美元|人民币|港元|日元|欧元|英镑|元)(?![A-Za-z])",
    re.IGNORECASE,
)
_LABELED_QUANT_RE = re.compile(
    r"(?:上涨概率|下跌概率|震荡概率|看涨概率|毛看涨概率|目标价|目标位|情景价|分位值|预期收益率|净收益率|毛收益率|"
    r"隐含波动率变动|折溢价率|折溢价|超额回报|超额收益|到期收益率变动|"
    r"probability|target\s+price|expected\s+return|brier\s+score|ytm\s+change|iv\s+change|"
    r"p10|p25|p50|p75|p90)"
    r"\s*(?:为|是|达|约|至|[：:=])\s*([-+]?\d[\d,]*(?:\.\d+)?)",
    re.IGNORECASE,
)

# Forbidden across ALL disclosure modes (including STANDARD_PUBLIC): leverage, auto-execution, guaranteed profit.
_LEVERAGE_EXECUTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "LEVERAGE_OR_AUTO_EXECUTION",
        re.compile(
            r"(?<!禁止)(?<!不)(?<!非)(?:"
            r"建议加杠杆|加杠杆操作|\d+\s*倍杠杆|满仓梭哈|自动下单执行|代客下单|保本保收益|稳赚不赔|零风险包赚|"
            r"\buse\s+(?:\d+x\s+)?leverage\b|\b\d+x\s+leverage\b|\ball[- ]in\s+leverage\b|"
            r"\bauto[- ]?execut(?:e|ion)\s+order\b|\bguaranteed\s+(?:profit|return)\b|\brisk[- ]free\s+profit\b|"
            r"レバレッジ推奨|フルレバ|元本保証|自動発注"
            r")",
            re.IGNORECASE,
        ),
    ),
)

# Positive solicitation or leverage directives forbidden in restricted / distribution-only reports.
_RESTRICTED_DIRECTIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    *_LEVERAGE_EXECUTION_PATTERNS,
    (
        "ZH_BUY_SELL_DIRECTIVE",
        re.compile(
            r"(?<!不构成)(?<!非)(?<!禁止)(?:"
            r"建议买入|强烈买入|立即买入|逢低买入|建议加仓|建仓做多|开仓做多|建议做多|抄底买入|"
            r"建议卖出|强烈卖出|立即卖出|逢高卖出|逢高做空|开仓做空|建议做空|追涨买入"
            r")"
        ),
    ),
    (
        "EN_BUY_SELL_DIRECTIVE",
        re.compile(
            r"\b(?:"
            r"strong\s+buy|buy\s+now|recommend\s+buying|accumulate\s+long|go\s+long|open\s+long|"
            r"strong\s+sell|sell\s+now|recommend\s+selling|go\s+short|open\s+short"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "JA_BUY_SELL_DIRECTIVE",
        re.compile(
            r"(?:買い推奨|強い買い|今すぐ買い|ロング推奨|売り推奨|強い売り|今すぐ売り|ショート推奨)"
        ),
    ),
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class CitationVerification:
    """Machine-readable citation, numeric-claim, and compliance verdict for a public report."""

    passed: bool
    missing_evidence_ids: tuple[str, ...]
    invalid_evidence_ids: tuple[str, ...]
    sections_without_evidence: tuple[str, ...]
    candidate_fields_exposed: tuple[str, ...]
    claim_violations: tuple[str, ...] = ()
    unbound_numeric_sections: tuple[str, ...] = ()
    missing_required_sections: tuple[str, ...] = ()
    directive_violations: tuple[str, ...] = ()
    registry_error: str | None = None


def verify_numeric_claim(
    claim: NumericClaim,
    *,
    section_id: str,
    evidence_registry: EvidenceRegistry,
) -> list[str]:
    """Verify a single NumericClaim against the immutable server EvidenceRegistry."""
    violations: list[str] = []
    fact = evidence_registry.get(claim.evidence_id)
    prefix = f"{section_id}:{claim.claim_id}"
    if fact is None:
        return [f"{prefix}:UNKNOWN_EVIDENCE_ID:{claim.evidence_id}"]
    if claim.canonical_id != fact.canonical_id:
        violations.append(
            f"{prefix}:CANONICAL_ID_MISMATCH:{claim.canonical_id}!={fact.canonical_id}"
        )
    if fact.metric_code is None:
        violations.append(f"{prefix}:NON_METRIC_EVIDENCE:{claim.evidence_id}")
    elif claim.metric_code != fact.metric_code:
        violations.append(f"{prefix}:METRIC_MISMATCH:{claim.metric_code}!={fact.metric_code}")
    if fact.horizon_code is not None and claim.horizon_code != fact.horizon_code:
        violations.append(f"{prefix}:HORIZON_MISMATCH:{claim.horizon_code}!={fact.horizon_code}")
    elif fact.horizon_code is None and claim.horizon_code is not None:
        violations.append(f"{prefix}:UNEXPECTED_HORIZON:{claim.horizon_code}")
    if claim.as_of_at is not None and _as_utc(claim.as_of_at) > _as_utc(
        evidence_registry.payload.cutoff_at
    ):
        violations.append(f"{prefix}:CLAIM_TIMESTAMP_AFTER_CUTOFF:{claim.as_of_at.isoformat()}")
    if fact.unit is None or claim.unit != fact.unit:
        violations.append(f"{prefix}:UNIT_MISMATCH:{claim.unit}!={fact.unit}")
    if fact.numeric_value is None:
        violations.append(f"{prefix}:NON_NUMERIC_EVIDENCE:{claim.evidence_id}")
    elif (
        not math.isfinite(claim.value)
        or abs(claim.value - fact.numeric_value) > NUMERIC_CLAIM_TOLERANCE
    ):
        violations.append(f"{prefix}:VALUE_OUT_OF_TOLERANCE:{claim.value}!={fact.numeric_value}")
    return violations


def _extract_narrative_numbers(markdown: str) -> list[tuple[float, str]]:
    """Extract quantitative assertions (%, bps, vol_pts, price/currency, labeled metrics) from prose."""
    scrubbed = _ISO_TIMESTAMP_RE.sub(" ", markdown)
    scrubbed = _ISO_DATE_RE.sub(" ", scrubbed)
    scrubbed = _EVIDENCE_ID_RE.sub(" ", scrubbed)
    scrubbed = _HORIZON_TOKEN_RE.sub(" ", scrubbed)

    extracted: list[tuple[float, str]] = []
    for match in _PERCENT_RE.finditer(scrubbed):
        raw = match.group(1) or match.group(2)
        if raw is not None:
            extracted.append((float(raw), "percent"))
    for match in _BPS_RE.finditer(scrubbed):
        extracted.append((float(match.group(1)), "bps"))
    for match in _VOL_PTS_RE.finditer(scrubbed):
        extracted.append((float(match.group(1)), "vol_pts"))
    for match in _CURRENCY_PREFIX_RE.finditer(scrubbed):
        extracted.append((float(match.group(1).replace(",", "")), "currency"))
    for match in _CURRENCY_SUFFIX_RE.finditer(scrubbed):
        extracted.append((float(match.group(1).replace(",", "")), "currency"))
    for match in _LABELED_QUANT_RE.finditer(scrubbed):
        extracted.append((float(match.group(1).replace(",", "")), "labeled"))
    return extracted


def _number_bound_to_verified_claims(
    value: float,
    kind: str,
    valid_claims: Sequence[NumericClaim],
) -> bool:
    for claim in valid_claims:
        if kind == "bps":
            if claim.unit == "bps" and abs(value - claim.value) <= 1e-2:
                return True
            continue
        if kind == "vol_pts":
            if claim.unit == "vol_pts" and abs(value - claim.value) <= 1e-2:
                return True
            continue
        if kind == "percent":
            if claim.unit == "percent" and abs(value - claim.value) <= 1e-2:
                return True
            if claim.unit == "ratio" and abs(value - claim.value * 100.0) <= 1e-2:
                return True
            continue
        if kind == "currency":
            if claim.unit.upper() not in _NON_CURRENCY_UNITS and abs(value - claim.value) <= max(
                1e-2, abs(claim.value) * 1e-4
            ):
                return True
            continue
        if abs(value - claim.value) <= max(1e-2, abs(claim.value) * 1e-4):
            return True
        if claim.unit == "ratio" and abs(value - claim.value * 100.0) <= 1e-2:
            return True
    return False


def _detect_directive_violations(
    sections: Sequence[ReportSection],
    *,
    disclosure_mode: str | None,
) -> list[str]:
    patterns = (
        _RESTRICTED_DIRECTIVE_PATTERNS
        if disclosure_mode in {"REGION_RESTRICTED", "RESEARCH_DISTRIBUTION_ONLY"}
        else _LEVERAGE_EXECUTION_PATTERNS
    )
    violations: list[str] = []
    for section in sections:
        text = f"{section.title}\n{section.markdown}"
        for code, pattern in patterns:
            if pattern.search(text):
                violations.append(f"{section.section_id}:{code}")
    return sorted(set(violations))


def verify_section_citations(
    sections: Sequence[ReportSection],
    *,
    allowed_evidence_ids: Iterable[str] | None = None,
    evidence_registry: EvidenceRegistry | None = None,
    required_section_ids: Sequence[str] | None = None,
    disclosure_mode: str | None = None,
    check_unbound_numerics: bool | None = None,
) -> CitationVerification:
    """Verify report section citations, NumericClaims, unbound numbers, and directives."""
    if evidence_registry is not None:
        allowed = set(evidence_registry.allowed_evidence_ids)
    elif allowed_evidence_ids is not None:
        allowed = set(allowed_evidence_ids)
    else:
        allowed = set()

    enforce_unbound = (
        evidence_registry is not None if check_unbound_numerics is None else check_unbound_numerics
    )
    effective_mode = disclosure_mode or (
        evidence_registry.payload.disclosure_mode if evidence_registry is not None else None
    )
    expected_required = (
        tuple(required_section_ids)
        if required_section_ids is not None
        else (
            tuple(evidence_registry.payload.required_section_ids)
            if evidence_registry is not None
            else ()
        )
    )

    missing: list[str] = []
    no_evidence: list[str] = []
    claim_violations: list[str] = []
    unbound_sections: list[str] = []

    present_ids = {section.section_id for section in sections}
    missing_required = tuple(sec_id for sec_id in expected_required if sec_id not in present_ids)

    for section in sections:
        if not section.evidence_ids:
            no_evidence.append(section.section_id)
        else:
            missing.extend(
                evidence_id for evidence_id in section.evidence_ids if evidence_id not in allowed
            )

        valid_section_claims: list[NumericClaim] = []
        if evidence_registry is not None:
            for claim in section.claims:
                if claim.evidence_id not in allowed:
                    missing.append(claim.evidence_id)
                v_list = verify_numeric_claim(
                    claim,
                    section_id=section.section_id,
                    evidence_registry=evidence_registry,
                )
                if v_list:
                    claim_violations.extend(v_list)
                else:
                    valid_section_claims.append(claim)
                    if claim.evidence_id not in section.evidence_ids:
                        claim_violations.append(
                            f"{section.section_id}:{claim.claim_id}:CLAIM_EVIDENCE_NOT_IN_SECTION"
                        )
        else:
            valid_section_claims.extend(section.claims)

        if enforce_unbound:
            narrative_numbers = _extract_narrative_numbers(section.markdown)
            for num_val, num_kind in narrative_numbers:
                if not _number_bound_to_verified_claims(num_val, num_kind, valid_section_claims):
                    unbound_sections.append(section.section_id)
                    break

    directive_violations = tuple(
        _detect_directive_violations(sections, disclosure_mode=effective_mode)
    )
    missing_ordered = tuple(sorted(set(missing)))
    invalid_ordered = tuple(
        evidence_id
        for evidence_id in missing_ordered
        if not isinstance(evidence_id, str) or not evidence_id
    )
    claim_violations_ordered = tuple(sorted(set(claim_violations)))
    unbound_ordered = tuple(dict.fromkeys(unbound_sections))
    passed = (
        not missing_ordered
        and not no_evidence
        and not claim_violations_ordered
        and not unbound_ordered
        and not missing_required
        and not directive_violations
    )
    return CitationVerification(
        passed=passed,
        missing_evidence_ids=missing_ordered,
        invalid_evidence_ids=invalid_ordered,
        sections_without_evidence=tuple(no_evidence),
        candidate_fields_exposed=(),
        claim_violations=claim_violations_ordered,
        unbound_numeric_sections=unbound_ordered,
        missing_required_sections=missing_required,
        directive_violations=directive_violations,
    )


def verify_public_payload(
    payload: Mapping[str, object],
    *,
    evidence_registry: EvidenceRegistry | None = None,
    require_external_registry: bool = False,
    required_section_ids: Sequence[str] | None = None,
    disclosure_mode: str | None = None,
) -> CitationVerification:
    """Verify a public report payload against an external EvidenceRegistry and safety rules."""
    candidate_fields = tuple(_exposed_candidate_keys(payload))
    if require_external_registry and evidence_registry is None:
        return CitationVerification(
            passed=False,
            missing_evidence_ids=(),
            invalid_evidence_ids=(),
            sections_without_evidence=(),
            candidate_fields_exposed=candidate_fields,
            registry_error="EXTERNAL_EVIDENCE_REGISTRY_REQUIRED",
        )

    if evidence_registry is not None:
        meta = payload.get("meta")
        if isinstance(meta, Mapping):
            payload_canonical_id = meta.get("canonical_id")
            if (
                isinstance(payload_canonical_id, str)
                and payload_canonical_id
                and payload_canonical_id != evidence_registry.payload.canonical_id
            ):
                return CitationVerification(
                    passed=False,
                    missing_evidence_ids=(),
                    invalid_evidence_ids=(),
                    sections_without_evidence=(),
                    candidate_fields_exposed=candidate_fields,
                    registry_error="CANONICAL_ID_MISMATCH",
                )

    sections = payload.get("sections")
    if not isinstance(sections, Sequence) or isinstance(sections, (str, bytes)):
        return CitationVerification(
            passed=False,
            missing_evidence_ids=(),
            invalid_evidence_ids=(),
            sections_without_evidence=("payload",),
            candidate_fields_exposed=candidate_fields,
        )

    try:
        normalized_sections = [
            ReportSection.model_validate(section)
            for section in sections
            if isinstance(section, Mapping)
        ]
    except Exception:
        return CitationVerification(
            passed=False,
            missing_evidence_ids=(),
            invalid_evidence_ids=(),
            sections_without_evidence=("payload",),
            candidate_fields_exposed=candidate_fields,
            registry_error="SECTION_SCHEMA_INVALID",
        )

    if len(normalized_sections) != len(sections):
        return CitationVerification(
            passed=False,
            missing_evidence_ids=(),
            invalid_evidence_ids=(),
            sections_without_evidence=("payload",),
            candidate_fields_exposed=candidate_fields,
            registry_error="SECTION_SCHEMA_INVALID",
        )

    allowed_evidence = (
        evidence_registry.allowed_evidence_ids
        if evidence_registry is not None
        else _legacy_allowed_evidence_from_payload(payload)
    )
    section_verification = verify_section_citations(
        normalized_sections,
        allowed_evidence_ids=allowed_evidence,
        evidence_registry=evidence_registry,
        required_section_ids=required_section_ids,
        disclosure_mode=disclosure_mode,
    )
    return CitationVerification(
        passed=section_verification.passed and not candidate_fields,
        missing_evidence_ids=section_verification.missing_evidence_ids,
        invalid_evidence_ids=section_verification.invalid_evidence_ids,
        sections_without_evidence=section_verification.sections_without_evidence,
        candidate_fields_exposed=candidate_fields,
        claim_violations=section_verification.claim_violations,
        unbound_numeric_sections=section_verification.unbound_numeric_sections,
        missing_required_sections=section_verification.missing_required_sections,
        directive_violations=section_verification.directive_violations,
        registry_error=section_verification.registry_error,
    )


def _legacy_allowed_evidence_from_payload(payload: Mapping[str, object]) -> set[str]:
    """Compatibility helper strictly for pre-v2 legacy report rows without persisted registry."""
    allowed: set[str] = set()
    sections = payload.get("sections")
    if not isinstance(sections, Sequence):
        return allowed
    for section in sections:
        if not isinstance(section, Mapping):
            continue
        evidence_ids = section.get("evidence_ids")
        if isinstance(evidence_ids, list):
            allowed.update(str(value) for value in evidence_ids if isinstance(value, str))
    return allowed


def _exposed_candidate_keys(payload: Mapping[str, object]) -> list[str]:
    """Recursively find candidate-only keys in a serialized public payload."""
    exposed: list[str] = []

    def visit(value: object) -> None:
        if isinstance(value, Mapping):
            for key, nested in value.items():
                if (
                    isinstance(key, str)
                    and key in _CANDIDATE_ONLY_KEYS
                    and nested not in (None, [], {})
                ):
                    exposed.append(key)
                visit(nested)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(payload)
    return sorted(set(exposed))
