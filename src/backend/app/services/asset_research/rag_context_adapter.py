"""Immutable KB chunk snapshot retrieval, post-cutoff edit rejection, and tenant-isolated outcome scorecard (IT209-17).

Never modifies ``app/services/rag_service.py``; enforces ``kb.owner_id`` tenant joins, pre-cutoff SHA-256 verification,
and strict separation of ``system_schedule`` (``PUBLIC_SHADOW``) vs ``personal_research`` (``USER``) scorecards.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_forecast import KBChunkSnapshot
from app.models.asset_research import AssetSignalOutcome, AssetSignalPrediction
from app.models.knowledge_base import DocumentChunk, KBDocument, KnowledgeBase
from app.services.asset_research.rag_context_types import (
    DEFAULT_SYSTEM_PUBLIC_OWNER_IDS,
    FrozenKBChunkItem,
    IsolatedOutcomeScorecard,
    OutcomeCohortSummary,
    PitRagRetrievalResult,
    RagAndScorecardContext,
    RagContextIsolationError,
    RejectedKBDocumentRecord,
    as_utc,
    estimate_tokens,
    extract_query_terms,
    is_kb_readable,
    score_chunk_relevance,
    sha256_text,
    split_fallback_chunks,
)

__all__ = [
    "DEFAULT_SYSTEM_PUBLIC_OWNER_IDS",
    "FrozenKBChunkItem",
    "IsolatedOutcomeScorecard",
    "OutcomeCohortSummary",
    "PitRagRetrievalResult",
    "RagAndScorecardContext",
    "RagContextIsolationError",
    "RejectedKBDocumentRecord",
    "build_isolated_outcome_scorecard",
    "build_rag_and_scorecard_context",
    "freeze_document_chunk_snapshots",
    "retrieve_pit_rag_context",
]


async def freeze_document_chunk_snapshots(
    db: AsyncSession,
    *,
    document_id: str,
    current_user_id: str,
    indexed_at: datetime | None = None,
    chunk_texts: Sequence[str] | None = None,
    system_public_owner_ids: frozenset[str] = DEFAULT_SYSTEM_PUBLIC_OWNER_IDS,
) -> list[KBChunkSnapshot]:
    """Freeze immutable SHA-256 chunk snapshots for a user-owned KBDocument at index time."""
    q = select(KBDocument, KnowledgeBase).join(
        KnowledgeBase, KnowledgeBase.id == KBDocument.knowledge_base_id
    )
    row = (await db.execute(q.where(KBDocument.id == document_id))).first()
    if row is None:
        raise RagContextIsolationError("RAG.NO_TRUSTED_HISTORICAL_VERSION", document_id)
    doc, kb = row
    if kb.owner_id != current_user_id and current_user_id not in system_public_owner_ids:
        raise RagContextIsolationError("RAG.TENANT_ACCESS_DENIED", kb.id)

    frozen_at = as_utc(indexed_at) if indexed_at is not None else datetime.now(UTC)
    raw_content = str(doc.content or "")
    doc_sha = sha256_text(raw_content)
    snap_q = (
        select(KBChunkSnapshot)
        .where(
            KBChunkSnapshot.document_id == doc.id,
            KBChunkSnapshot.document_content_sha256 == doc_sha,
        )
        .order_by(KBChunkSnapshot.chunk_index.asc())
    )
    if existing := list((await db.execute(snap_q)).scalars()):
        return existing

    src: list[tuple[str | None, int, str, int]]
    if chunk_texts is not None:
        src = [(None, i, t, estimate_tokens(t)) for i, t in enumerate(chunk_texts)]
    else:
        ch_q = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == doc.id)
            .order_by(DocumentChunk.chunk_index.asc())
        )
        if db_chunks := list((await db.execute(ch_q)).scalars()):
            src = [
                (
                    c.id,
                    int(c.chunk_index),
                    str(c.content or ""),
                    int(c.token_count or estimate_tokens(str(c.content or ""))),
                )
                for c in db_chunks
            ]
        else:
            src = [
                (None, i, p, estimate_tokens(p))
                for i, p in enumerate(split_fallback_chunks(raw_content))
            ]

    created = [
        KBChunkSnapshot(
            knowledge_base_id=kb.id,
            document_id=doc.id,
            source_chunk_id=src_id,
            document_title=str(doc.title or doc.id),
            document_content_sha256=doc_sha,
            chunk_index=idx,
            chunk_sha256=sha256_text(body),
            content=body,
            token_count=max(0, tok),
            indexed_at=frozen_at,
            metadata_json={"owner_id": kb.owner_id},
        )
        for src_id, idx, body, tok in src
    ]
    db.add_all(created)
    await db.flush()

    meta = dict(doc.metadata_json or {}) if isinstance(doc.metadata_json, Mapping) else {}
    meta["content_sha256"] = doc_sha
    next_idx = (
        frozen_at.replace(tzinfo=None)
        if doc.indexed_at is None or as_utc(doc.indexed_at) < frozen_at
        else doc.indexed_at
    )
    await db.execute(
        update(KBDocument)
        .where(KBDocument.id == doc.id)
        .values(metadata_json=meta, indexed_at=next_idx, updated_at=doc.updated_at)
    )
    await db.refresh(doc)
    return created


async def _verify_explicit_targets(
    db: AsyncSession,
    current_user_id: str | None,
    kb_ids: Sequence[str] | None,
    doc_ids: Sequence[str] | None,
    sys_owners: frozenset[str],
) -> None:
    if kb_ids:
        kbs = (
            await db.execute(select(KnowledgeBase).where(KnowledgeBase.id.in_(list(kb_ids))))
        ).scalars()
        found = {kb.id: kb for kb in kbs}
        for req_id in kb_ids:
            if req_id not in found or not is_kb_readable(
                found[req_id], current_user_id, sys_owners
            ):
                raise RagContextIsolationError("RAG.TENANT_ACCESS_DENIED", req_id)
    if doc_ids:
        q = select(KBDocument, KnowledgeBase).join(
            KnowledgeBase, KnowledgeBase.id == KBDocument.knowledge_base_id
        )
        found_docs = {
            d.id: kb
            for d, kb in (await db.execute(q.where(KBDocument.id.in_(list(doc_ids))))).all()
        }
        for req_doc in doc_ids:
            kb = found_docs.get(req_doc)
            if kb is None or not is_kb_readable(kb, current_user_id, sys_owners):
                raise RagContextIsolationError("RAG.TENANT_ACCESS_DENIED", kb.id if kb else req_doc)


async def retrieve_pit_rag_context(
    db: AsyncSession,
    *,
    current_user_id: str | None,
    cutoff_at: datetime,
    query: str = "",
    knowledge_base_ids: Sequence[str] | None = None,
    document_ids: Sequence[str] | None = None,
    top_k: int = 5,
    strict: bool = False,
    pinned_document_sha256: Mapping[str, str] | None = None,
    system_public_owner_ids: frozenset[str] = DEFAULT_SYSTEM_PUBLIC_OWNER_IDS,
) -> PitRagRetrievalResult:
    """Retrieve pre-cutoff immutable KB chunk snapshots with strict tenant and post-cutoff edit rejection."""
    cutoff_utc = as_utc(cutoff_at)
    await _verify_explicit_targets(
        db, current_user_id, knowledge_base_ids, document_ids, system_public_owner_ids
    )
    sys_c = and_(
        KnowledgeBase.is_public.is_(True),
        KnowledgeBase.owner_id.in_(list(system_public_owner_ids)),
    )
    tenant_c = (
        or_(KnowledgeBase.owner_id == current_user_id, sys_c)
        if current_user_id is not None
        else sys_c
    )
    stmt = (
        select(KBDocument, KnowledgeBase)
        .join(KnowledgeBase, KnowledgeBase.id == KBDocument.knowledge_base_id)
        .where(tenant_c, KBDocument.is_folder.is_(False))
    )
    if knowledge_base_ids:
        stmt = stmt.where(KBDocument.knowledge_base_id.in_(list(knowledge_base_ids)))
    if document_ids:
        stmt = stmt.where(KBDocument.id.in_(list(document_ids)))

    explicit_mode, terms = bool(document_ids) or strict, extract_query_terms(query)
    accepted: list[FrozenKBChunkItem] = []
    rejected: list[RejectedKBDocumentRecord] = []

    def _reject(doc_id: str, kb_id: str, code: str) -> None:
        if explicit_mode:
            raise RagContextIsolationError(code, doc_id)
        rejected.append(RejectedKBDocumentRecord(doc_id, kb_id, code))

    for doc, kb in (await db.execute(stmt)).all():
        created_at = as_utc(doc.created_at) if doc.created_at is not None else None
        updated_at = as_utc(doc.updated_at) if doc.updated_at is not None else None
        indexed_at = as_utc(doc.indexed_at) if doc.indexed_at is not None else None
        if created_at is None or created_at > cutoff_utc:
            _reject(doc.id, kb.id, "RAG.NO_TRUSTED_HISTORICAL_VERSION")
            continue
        sq = (
            select(KBChunkSnapshot)
            .where(KBChunkSnapshot.document_id == doc.id)
            .order_by(KBChunkSnapshot.indexed_at.desc(), KBChunkSnapshot.chunk_index.asc())
        )
        eligible = [
            s for s in (await db.execute(sq)).scalars() if as_utc(s.indexed_at) <= cutoff_utc
        ]
        pinned_sha = (pinned_document_sha256 or {}).get(doc.id)
        if pinned_sha is None:
            live_sha = sha256_text(str(doc.content or ""))
            meta = doc.metadata_json if isinstance(doc.metadata_json, Mapping) else {}
            meta_sha = str(meta["content_sha256"]) if meta.get("content_sha256") else None
            mc = (
                await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc.id))
            ).scalars()
            chunk_edited = any(
                c.created_at is not None and as_utc(c.created_at) > cutoff_utc for c in mc
            )
            latest_sha = eligible[0].document_content_sha256 if eligible else None
            if (
                (updated_at is not None and updated_at > cutoff_utc)
                or chunk_edited
                or (latest_sha is not None and latest_sha != live_sha)
                or (meta_sha is not None and meta_sha != live_sha)
            ):
                _reject(doc.id, kb.id, "RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF")
                continue
            if indexed_at is None or indexed_at > cutoff_utc or not eligible:
                _reject(doc.id, kb.id, "RAG.NO_TRUSTED_HISTORICAL_VERSION")
                continue
            target_sha = live_sha
        else:
            target_sha = pinned_sha

        matching = [s for s in eligible if s.document_content_sha256 == target_sha]
        if not matching:
            _reject(doc.id, kb.id, "RAG.NO_TRUSTED_HISTORICAL_VERSION")
            continue
        if any(sha256_text(s.content) != s.chunk_sha256 for s in matching):
            _reject(doc.id, kb.id, "RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF")
            continue
        for s in sorted(matching, key=lambda item: item.chunk_index):
            score = score_chunk_relevance(s.content, s.document_title, terms)
            if terms and score <= 0.0:
                continue
            accepted.append(
                FrozenKBChunkItem(
                    s.id,
                    s.knowledge_base_id,
                    s.document_id,
                    s.document_title,
                    s.document_content_sha256,
                    s.chunk_index,
                    s.chunk_sha256,
                    s.content,
                    s.token_count,
                    as_utc(s.indexed_at),
                    round(score, 6),
                )
            )

    accepted.sort(key=lambda i: (-i.relevance_score, -i.indexed_at.timestamp(), i.chunk_index))
    return PitRagRetrievalResult(cutoff_utc, tuple(accepted[: max(0, int(top_k))]), tuple(rejected))


def _summarize_cohort(
    code: str, rows: Sequence[tuple[AssetSignalOutcome, AssetSignalPrediction]]
) -> OutcomeCohortSummary:
    if not rows:
        return OutcomeCohortSummary(code, 0, 0, None, None, ())
    hits, net_returns, horizons = 0, [], set()
    for out, _pred in rows:
        horizons.add(str(out.horizon_code))
        nv = float(out.net_return) if out.net_return is not None else None
        if nv is not None:
            net_returns.append(nv)
        if out.success_label is True or (out.success_label is None and nv is not None and nv > 0.0):
            hits += 1
    mean_ret = round(sum(net_returns) / len(net_returns), 6) if net_returns else None
    return OutcomeCohortSummary(
        code, len(rows), hits, round(hits / len(rows), 6), mean_ret, tuple(sorted(horizons))
    )


async def build_isolated_outcome_scorecard(
    db: AsyncSession, *, canonical_id: str, current_user_id: str | None, cutoff_at: datetime
) -> IsolatedOutcomeScorecard:
    """Aggregate pre-cutoff matured outcomes into isolated SYSTEM_SCHEDULE and personal buckets."""
    cutoff_utc = as_utc(cutoff_at)
    sys_s = and_(
        AssetSignalPrediction.owner_scope == "PUBLIC_SHADOW",
        AssetSignalPrediction.user_id.is_(None),
    )
    usr_s = and_(
        AssetSignalPrediction.owner_scope == "USER",
        AssetSignalPrediction.user_id == current_user_id,
    )
    owner_f = or_(sys_s, usr_s) if current_user_id is not None else sys_s
    q = (
        select(AssetSignalOutcome, AssetSignalPrediction)
        .join(AssetSignalPrediction, AssetSignalPrediction.id == AssetSignalOutcome.prediction_id)
        .where(
            AssetSignalPrediction.canonical_id == canonical_id,
            AssetSignalPrediction.as_of_at <= cutoff_utc,
            AssetSignalOutcome.status == "SCORED",
            AssetSignalOutcome.exit_at.is_not(None),
            AssetSignalOutcome.exit_at <= cutoff_utc,
            AssetSignalOutcome.scored_at.is_not(None),
            AssetSignalOutcome.scored_at <= cutoff_utc,
            owner_f,
        )
    )
    sys_rows, usr_rows = [], []
    for out, pred in (await db.execute(q)).all():
        if (
            (pred.as_of_at and as_utc(pred.as_of_at) > cutoff_utc)
            or not out.exit_at
            or as_utc(out.exit_at) > cutoff_utc
            or not out.scored_at
            or as_utc(out.scored_at) > cutoff_utc
        ):
            continue
        if pred.owner_scope == "PUBLIC_SHADOW" and pred.user_id is None:
            sys_rows.append((out, pred))
        elif (
            current_user_id is not None
            and pred.owner_scope == "USER"
            and pred.user_id == current_user_id
        ):
            usr_rows.append((out, pred))
    return IsolatedOutcomeScorecard(
        canonical_id,
        cutoff_utc,
        _summarize_cohort("system_schedule", sys_rows),
        _summarize_cohort("personal_research", usr_rows),
    )


async def build_rag_and_scorecard_context(
    db: AsyncSession,
    *,
    canonical_id: str,
    current_user_id: str | None,
    cutoff_at: datetime,
    query: str = "",
    knowledge_base_ids: Sequence[str] | None = None,
    document_ids: Sequence[str] | None = None,
    top_k: int = 5,
    strict: bool = False,
) -> RagAndScorecardContext:
    """Build combined PIT-safe KB chunk context and tenant-isolated matured outcome scorecard."""
    rag = await retrieve_pit_rag_context(
        db,
        current_user_id=current_user_id,
        cutoff_at=cutoff_at,
        query=query,
        knowledge_base_ids=knowledge_base_ids,
        document_ids=document_ids,
        top_k=top_k,
        strict=strict,
    )
    card = await build_isolated_outcome_scorecard(
        db, canonical_id=canonical_id, current_user_id=current_user_id, cutoff_at=cutoff_at
    )
    return RagAndScorecardContext(rag=rag, scorecard=card)
