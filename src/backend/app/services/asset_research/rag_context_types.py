"""Immutable data contracts and pure helpers for PIT KB snapshots and isolated outcome scorecards (IT209-17)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from app.models.knowledge_base import KnowledgeBase
from app.schemas.asset_research import EvidenceFactRecord
from app.services.asset_research.evidence_registry import content_addressed_evidence_id

DEFAULT_SYSTEM_PUBLIC_OWNER_IDS: frozenset[str] = frozenset({"system", "PUBLIC_SYSTEM"})
_WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-:]{2,}")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def sha256_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def estimate_tokens(text: str) -> int:
    s = text.strip()
    return max(1, len(s) // 4) if s else 0


def split_fallback_chunks(content: str, *, max_chars: int = 600) -> list[str]:
    out: list[str] = []
    for para in (p.strip() for p in re.split(r"\n{2,}", content.strip()) if p.strip()):
        for i in range(0, len(para), max_chars):
            if piece := para[i : i + max_chars].strip():
                out.append(piece)
    return out


def extract_query_terms(query: str) -> tuple[str, ...]:
    cleaned = query.strip().lower()
    if not cleaned:
        return ()
    terms = [m.group(0) for m in _WORD_TOKEN_RE.finditer(cleaned)]
    cjk = _CJK_CHAR_RE.findall(cleaned)
    terms.extend(cjk if len(cjk) == 1 else [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)])
    return tuple(dict.fromkeys(terms))


def score_chunk_relevance(text: str, title: str, terms: Sequence[str]) -> float:
    if not terms:
        return 1.0
    hay = f"{title}\n{text}".lower()
    return sum(1 for term in terms if term in hay) / len(terms)


def is_kb_readable(kb: KnowledgeBase, user_id: str | None, sys_owners: frozenset[str]) -> bool:
    if user_id is not None and kb.owner_id == user_id:
        return True
    return bool(kb.is_public) and kb.owner_id in sys_owners


class RagContextIsolationError(ValueError):
    """Raised on tenant boundary violations or strict historical cutoff rejections."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail or code
        super().__init__(f"{code}: {self.detail}" if detail else code)


@dataclass(frozen=True, slots=True)
class FrozenKBChunkItem:
    snapshot_id: str
    knowledge_base_id: str
    document_id: str
    document_title: str
    document_content_sha256: str
    chunk_index: int
    chunk_sha256: str
    content: str
    token_count: int
    indexed_at: datetime
    relevance_score: float


@dataclass(frozen=True, slots=True)
class RejectedKBDocumentRecord:
    document_id: str
    knowledge_base_id: str
    reason_code: str


@dataclass(frozen=True, slots=True)
class PitRagRetrievalResult:
    cutoff_at: datetime
    chunks: tuple[FrozenKBChunkItem, ...]
    rejected_documents: tuple[RejectedKBDocumentRecord, ...]


@dataclass(frozen=True, slots=True)
class OutcomeCohortSummary:
    cohort_code: str
    sample_count: int
    hit_count: int
    hit_rate_ratio: float | None
    mean_net_return_ratio: float | None
    horizons_covered: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cohort_code": self.cohort_code,
            "sample_count": self.sample_count,
            "hit_count": self.hit_count,
            "hit_rate_ratio": self.hit_rate_ratio,
            "mean_net_return_ratio": self.mean_net_return_ratio,
            "horizons_covered": list(self.horizons_covered),
        }


@dataclass(frozen=True, slots=True)
class IsolatedOutcomeScorecard:
    canonical_id: str
    cutoff_at: datetime
    system_schedule: OutcomeCohortSummary
    personal_research: OutcomeCohortSummary

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_id": self.canonical_id,
            "cutoff_at": self.cutoff_at.isoformat(),
            "system_schedule": self.system_schedule.to_dict(),
            "personal_research": self.personal_research.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class RagAndScorecardContext:
    rag: PitRagRetrievalResult
    scorecard: IsolatedOutcomeScorecard

    def to_prompt_context(self) -> dict[str, Any]:
        chunks_out = [
            {
                "snapshot_id": ch.snapshot_id,
                "document_id": ch.document_id,
                "document_title": ch.document_title,
                "chunk_index": ch.chunk_index,
                "chunk_sha256": ch.chunk_sha256,
                "indexed_at": ch.indexed_at.isoformat(),
                "excerpt": ch.content[:400],
            }
            for ch in self.rag.chunks
        ]
        return {"kb_chunks": chunks_out, "historical_scorecard": self.scorecard.to_dict()}

    def to_evidence_facts(
        self, *, snapshot_content_hash: str, canonical_id: str
    ) -> list[EvidenceFactRecord]:
        facts: list[EvidenceFactRecord] = []
        for ch in self.rag.chunks:
            chunk_key: dict[str, Any] = {
                "snapshot_id": ch.snapshot_id,
                "chunk_sha256": ch.chunk_sha256,
            }
            ev_id = content_addressed_evidence_id(
                "kb_chunk_snapshot", snapshot_content_hash, chunk_key
            )
            facts.append(
                EvidenceFactRecord(
                    evidence_id=ev_id,
                    evidence_kind="kb_chunk_snapshot",
                    canonical_id=canonical_id,
                    as_of_at=ch.indexed_at,
                    text_value=f"{ch.document_title}#{ch.chunk_index}:{ch.chunk_sha256[:12]}",
                    source_snapshot_hash=snapshot_content_hash,
                )
            )
        for bucket in (self.scorecard.system_schedule, self.scorecard.personal_research):
            metrics: list[tuple[str, float, str]] = [
                ("sample_count", float(bucket.sample_count), "count")
            ]
            if bucket.hit_rate_ratio is not None:
                metrics.append(("hit_rate_ratio", round(bucket.hit_rate_ratio, 10), "ratio"))
            for metric_name, metric_val, metric_unit in metrics:
                sc_key: dict[str, Any] = {
                    "cohort": bucket.cohort_code,
                    "metric": metric_name,
                    "value": metric_val,
                }
                ev_id = content_addressed_evidence_id(
                    "historical_scorecard", snapshot_content_hash, sc_key
                )
                facts.append(
                    EvidenceFactRecord(
                        evidence_id=ev_id,
                        evidence_kind="historical_scorecard",
                        canonical_id=canonical_id,
                        as_of_at=self.scorecard.cutoff_at,
                        metric_code=f"scorecard.{bucket.cohort_code}.{metric_name}",
                        numeric_value=metric_val,
                        unit=metric_unit,
                        source_snapshot_hash=snapshot_content_hash,
                    )
                )
        return facts
