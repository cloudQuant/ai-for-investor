"""Typed evaluation receipt and trial-ledger schemas for promotion governance."""

from __future__ import annotations

from pydantic import Field

from app.schemas.asset_research_parts.common import StrictModel


class TrialAttemptSchema(StrictModel):
    """One recorded modeling/hyperparameter attempt in an evaluation family."""

    trial_id: str = Field(min_length=1, max_length=128)
    params_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    oos_brier_score: float = Field(ge=0.0)
    oos_sharpe: float | None = None


class TrialManifestSchema(StrictModel):
    """Complete ledger of countable trials submitted to multiple-testing control."""

    experiment_id: str = Field(min_length=1, max_length=128)
    attempts: list[TrialAttemptSchema] = Field(min_length=1)
    fdr_method: str | None = Field(default=None, max_length=64)
    fdr_alpha: float | None = Field(default=None, gt=0.0, le=0.25)


class WalkForwardAuditSummarySchema(StrictModel):
    """Audited temporal leakage and overlap flags computed from real fold indices."""

    fold_count: int = Field(ge=0)
    walk_forward_train_before_test: bool
    overlap_purged: bool
    embargo_applied: bool
    vintage_data_enforced: bool
    block_length_covers_max_overlap: bool
