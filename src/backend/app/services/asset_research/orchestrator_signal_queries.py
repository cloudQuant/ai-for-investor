"""Read-only signal history, summary scorecard, evidence, and outcome queries."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset_research import (
    AssetModelRegistry,
    AssetSignalOutcome,
    AssetSignalPrediction,
    AssetSourceSnapshot,
)
from app.schemas.asset_research import (
    AssetModelCardResponse,
    AssetReferenceSeriesResponse,
    AssetSignalHistoryItem,
    AssetSignalHistoryResponse,
    AssetSignalOutcomeResponse,
    PublicTermForecastResponse,
    SignalSummaryResponse,
)
from app.services.asset_research.compliance import AssetResearchCompliancePolicy
from app.services.asset_research.orchestrator_payload import AssetResearchOrchestrationError
from app.services.asset_research.term_forecast_service import (
    load_public_reference_series,
    load_public_term_forecasts,
)
from app.services.asset_research.types import AssetResearchPluginRegistry


class _AssetResearchSignalQueryMixin:
    """Read-only signal scorecard and audit query helpers for AssetResearchOrchestrator."""

    db: AsyncSession
    registry: AssetResearchPluginRegistry
    compliance_policy: AssetResearchCompliancePolicy

    async def _owned_prediction(
        self, *, user_id: str, prediction_id: str
    ) -> AssetSignalPrediction | None:
        raise NotImplementedError

    async def _visible_prediction(
        self, *, user_id: str, prediction_id: str
    ) -> AssetSignalPrediction | None:
        raise NotImplementedError

    @staticmethod
    def _public_prediction_payload(prediction: AssetSignalPrediction) -> AssetSignalHistoryItem:
        raise NotImplementedError

    async def get_signal_history(
        self,
        *,
        user_id: str,
        asset_type: str,
        canonical_id: str,
        limit: int = 30,
    ) -> AssetSignalHistoryResponse:
        """Read published predictions only; candidates remain a restricted audit field."""
        records = list(
            (
                await self.db.execute(
                    select(AssetSignalPrediction)
                    .where(
                        AssetSignalPrediction.asset_type == asset_type,
                        AssetSignalPrediction.canonical_id == canonical_id,
                        or_(
                            and_(
                                AssetSignalPrediction.owner_scope == "USER",
                                AssetSignalPrediction.user_id == user_id,
                            ),
                            and_(
                                AssetSignalPrediction.owner_scope == "PUBLIC_SHADOW",
                                AssetSignalPrediction.user_id.is_(None),
                            ),
                        ),
                    )
                    .order_by(desc(AssetSignalPrediction.as_of_at), desc(AssetSignalPrediction.id))
                    .limit(max(1, min(limit, 100)))
                )
            ).scalars()
        )
        return AssetSignalHistoryResponse(
            items=[self._public_prediction_payload(record) for record in records],
            next_cursor=None,
        )

    async def get_signal_summary(
        self,
        *,
        user_id: str,
        asset_type: str,
        canonical_id: str,
        head_spec_hash: str | None = None,
    ) -> SignalSummaryResponse:
        """Compute one versioned scorecard cohort without mixing target definitions."""
        predictions = list(
            (
                await self.db.execute(
                    select(AssetSignalPrediction)
                    .where(
                        AssetSignalPrediction.owner_scope == "USER",
                        AssetSignalPrediction.user_id == user_id,
                        AssetSignalPrediction.asset_type == asset_type,
                        AssetSignalPrediction.canonical_id == canonical_id,
                    )
                    .order_by(desc(AssetSignalPrediction.as_of_at), desc(AssetSignalPrediction.id))
                )
            ).scalars()
        )
        prediction_ids = [prediction.id for prediction in predictions]
        outcomes = (
            list(
                (
                    await self.db.execute(
                        select(AssetSignalOutcome).where(
                            AssetSignalOutcome.prediction_id.in_(prediction_ids)
                        )
                    )
                ).scalars()
            )
            if prediction_ids
            else []
        )
        outcomes_by_prediction: dict[str, list[AssetSignalOutcome]] = {}
        for outcome in outcomes:
            outcomes_by_prediction.setdefault(outcome.prediction_id, []).append(outcome)

        # Candidate direction is intentionally consumed only inside this
        # aggregate.  It is necessary for empirical validation while SHADOW is
        # active, but no individual candidate action/probability escapes this
        # service through a public response.
        primary_outcomes: dict[str, AssetSignalOutcome] = {}
        candidate_by_prediction: dict[str, dict[str, Any]] = {}
        head_by_prediction: dict[str, dict[str, Any]] = {}
        for prediction in predictions:
            candidate = dict(prediction.candidate_decision_json or {})
            candidate_by_prediction[prediction.id] = candidate
            primary_code = str(candidate.get("primary_head_code") or "")
            head = next(
                (
                    item
                    for item in candidate.get("prediction_heads") or []
                    if isinstance(item, dict) and item.get("head_code") == primary_code
                ),
                {},
            )
            if isinstance(head, dict):
                head_by_prediction[prediction.id] = head
            primary = next(
                (
                    outcome
                    for outcome in outcomes_by_prediction.get(prediction.id, [])
                    if outcome.status == "SCORED"
                    and outcome.outcome_kind == primary_code
                    and (not head or outcome.head_spec_hash == head.get("head_spec_hash"))
                ),
                None,
            )
            if primary is not None:
                primary_outcomes[prediction.id] = primary

        available_head_spec_hashes: list[str] = []
        for prediction in predictions:
            head_hash = head_by_prediction.get(prediction.id, {}).get("head_spec_hash")
            if (
                isinstance(head_hash, str)
                and len(head_hash) == 64
                and head_hash not in available_head_spec_hashes
            ):
                available_head_spec_hashes.append(head_hash)
        if head_spec_hash is not None and head_spec_hash not in available_head_spec_hashes:
            raise AssetResearchOrchestrationError("SCORECARD_COHORT_NOT_FOUND")
        cohort_selection_required = head_spec_hash is None and len(available_head_spec_hashes) > 1
        selected_head_spec_hash = (
            head_spec_hash
            if head_spec_hash is not None
            else (available_head_spec_hashes[0] if len(available_head_spec_hashes) == 1 else None)
        )
        cohort_predictions = [
            prediction
            for prediction in predictions
            if selected_head_spec_hash is not None
            and head_by_prediction.get(prediction.id, {}).get("head_spec_hash")
            == selected_head_spec_hash
        ]

        actioned: list[AssetSignalPrediction] = []
        breakdown: dict[str, dict[str, int]] = {}
        for prediction in cohort_predictions:
            published = prediction.published_decision_json or {}
            recommendation = str(published.get("recommendation") or "HOLD")
            bucket = breakdown.setdefault(
                recommendation, {"generated_count": 0, "scorable_count": 0}
            )
            bucket["generated_count"] += 1
            if prediction.id in primary_outcomes:
                bucket["scorable_count"] += 1
            candidate_direction = str(
                candidate_by_prediction[prediction.id].get("normalized_direction")
                or "INDETERMINATE"
            )
            if candidate_direction in {"LONG", "SHORT"}:
                actioned.append(prediction)

        actioned_scorable = [
            prediction for prediction in actioned if prediction.id in primary_outcomes
        ]
        actioned_success = sum(
            primary_outcomes[prediction.id].success_label is True
            for prediction in actioned_scorable
        )
        scored_primary = [
            primary_outcomes[prediction.id]
            for prediction in cohort_predictions
            if prediction.id in primary_outcomes
        ]

        brier_values: list[float] = []
        baseline_brier_values: list[float] = []
        calibration: dict[int, dict[str, float]] = {}
        for prediction in actioned_scorable:
            outcome = primary_outcomes[prediction.id]
            metrics = dict(outcome.metrics_json or {})
            probabilities = metrics.get("probabilities")
            observed_label = metrics.get("observed_label")
            head = head_by_prediction.get(prediction.id, {})
            labels = head.get("labels") if isinstance(head, dict) else None
            if not isinstance(probabilities, dict) or not isinstance(observed_label, str):
                continue
            if not isinstance(labels, list) or not labels:
                labels = list(probabilities)
            if not labels or not all(isinstance(label, str) for label in labels):
                continue
            label_names = [label for label in labels if isinstance(label, str)]
            if any(label not in probabilities for label in label_names):
                continue
            numeric_probabilities: dict[str, float] = {}
            invalid_probability = False
            for label in label_names:
                raw_probability = probabilities[label]
                if isinstance(raw_probability, bool):
                    invalid_probability = True
                    break
                try:
                    probability = float(raw_probability)
                except (TypeError, ValueError):
                    invalid_probability = True
                    break
                if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
                    invalid_probability = True
                    break
                numeric_probabilities[label] = probability
            if invalid_probability or not numeric_probabilities:
                continue
            brier_values.append(
                sum(
                    (numeric_probabilities[label] - float(label == observed_label)) ** 2
                    for label in label_names
                )
                / len(label_names)
            )
            baseline_probability = 1.0 / len(label_names)
            baseline_brier_values.append(
                sum(
                    (baseline_probability - float(label == observed_label)) ** 2
                    for label in label_names
                )
                / len(label_names)
            )
            predicted_label = max(
                numeric_probabilities, key=lambda label: numeric_probabilities[label]
            )
            confidence = numeric_probabilities[predicted_label]
            bucket_index = min(int(confidence * 5), 4)
            calibration_bucket = calibration.setdefault(
                bucket_index, {"count": 0.0, "confidence": 0.0, "correct": 0.0}
            )
            calibration_bucket["count"] += 1.0
            calibration_bucket["confidence"] += confidence
            calibration_bucket["correct"] += float(predicted_label == observed_label)

        action_returns: list[float] = []
        for prediction in actioned_scorable:
            net_return = primary_outcomes[prediction.id].net_return
            if net_return is not None:
                action_returns.append(float(net_return))
        wealth = 1.0
        peak = 1.0
        max_drawdown = 0.0
        for prediction in sorted(actioned_scorable, key=lambda item: item.as_of_at):
            net_return = primary_outcomes[prediction.id].net_return
            if net_return is None:
                continue
            wealth *= 1.0 + float(net_return)
            peak = max(peak, wealth)
            max_drawdown = min(max_drawdown, wealth / peak - 1.0)

        generated_count = len(cohort_predictions)
        scorable_count = len(scored_primary)
        mean_brier = sum(brier_values) / len(brier_values) if brier_values else None
        mean_baseline_brier = (
            sum(baseline_brier_values) / len(baseline_brier_values)
            if baseline_brier_values
            else None
        )
        return SignalSummaryResponse(
            asset_type=asset_type,
            canonical_id=canonical_id,
            head_spec_hash=selected_head_spec_hash,
            available_head_spec_hashes=available_head_spec_hashes,
            cohort_selection_required=cohort_selection_required,
            total_generated_count=len(predictions),
            excluded_prediction_count=len(predictions) - generated_count,
            generated_count=generated_count,
            scorable_count=scorable_count,
            actioned_generated_count=len(actioned),
            actioned_scorable_count=len(actioned_scorable),
            actioned_success_count=actioned_success,
            actioned_success_rate=(
                actioned_success / len(actioned_scorable) if actioned_scorable else None
            ),
            coverage_rate=len(actioned) / generated_count if generated_count else None,
            maturity_rate=scorable_count / generated_count if generated_count else None,
            brier_score=mean_brier,
            brier_skill_score=(
                1.0 - mean_brier / mean_baseline_brier
                if mean_brier is not None
                and mean_baseline_brier is not None
                and mean_baseline_brier != 0.0
                else None
            ),
            average_net_return=(
                sum(action_returns) / len(action_returns) if action_returns else None
            ),
            max_drawdown=max_drawdown if action_returns else None,
            calibration_bins=[
                {
                    "lower_bound": index / 5,
                    "upper_bound": (index + 1) / 5,
                    "sample_count": int(values["count"]),
                    "mean_confidence": values["confidence"] / values["count"],
                    "observed_frequency": values["correct"] / values["count"],
                }
                for index, values in sorted(calibration.items())
                if values["count"]
            ],
            action_breakdown=[
                {"recommendation": recommendation, **counts}
                for recommendation, counts in sorted(breakdown.items())
            ],
        )

    async def get_signal_evidence(
        self, *, user_id: str, prediction_id: str
    ) -> dict[str, Any] | None:
        """Return a safe evidence manifest, never raw provider payloads or candidates."""
        prediction = await self._owned_prediction(user_id=user_id, prediction_id=prediction_id)
        if prediction is None:
            return None
        snapshot = await self.db.get(AssetSourceSnapshot, prediction.snapshot_id)
        manifest = dict(snapshot.source_manifest_json or {}) if snapshot is not None else {}
        decision = prediction.published_decision_json or {}
        allowed_source_fields = {
            key: manifest.get(key)
            for key in (
                "source_id",
                "provider",
                "license_status",
                "source_registry_status",
                "observed_at",
                "available_at",
                "retrieved_at",
                "capabilities",
                "allowed_uses",
            )
            if manifest.get(key) is not None
        }
        return {
            "prediction_id": prediction.id,
            "canonical_id": prediction.canonical_id,
            "asset_type": prediction.asset_type,
            "source": allowed_source_fields,
            "source_snapshot_hash": snapshot.content_hash if snapshot is not None else None,
            "license_tags": list(snapshot.license_tags_json or []) if snapshot is not None else [],
            "versions": {
                "feature_version": prediction.feature_version,
                "policy_version": prediction.policy_version,
                "model_version": prediction.model_version,
                "calibration_version": prediction.calibration_version,
                "capability_version": prediction.capability_version,
                "compliance_policy_version": prediction.compliance_policy_version,
                "cutoff_policy_version": prediction.cutoff_policy_version,
                "head_spec_set_hash": prediction.head_spec_set_hash,
            },
            "reason_codes": list(decision.get("reason_codes") or []),
        }

    async def get_signal_outcomes(
        self, *, user_id: str, prediction_id: str
    ) -> list[AssetSignalOutcomeResponse] | None:
        """Read all outcome heads for an owned prediction without re-evaluating it."""
        prediction = await self._owned_prediction(user_id=user_id, prediction_id=prediction_id)
        if prediction is None:
            return None
        outcomes = list(
            (
                await self.db.execute(
                    select(AssetSignalOutcome)
                    .where(AssetSignalOutcome.prediction_id == prediction.id)
                    .order_by(AssetSignalOutcome.outcome_kind, AssetSignalOutcome.evaluator_version)
                )
            ).scalars()
        )
        return [
            AssetSignalOutcomeResponse(
                outcome_id=outcome.id,
                prediction_id=outcome.prediction_id,
                outcome_kind=outcome.outcome_kind,
                head_spec_hash=outcome.head_spec_hash,
                horizon_code=outcome.horizon_code,
                evaluator_version=outcome.evaluator_version,
                status=outcome.status,
                maturity_reason=outcome.maturity_reason,
                maturity_at=outcome.maturity_at,
                gross_return=outcome.gross_return,
                net_return=outcome.net_return,
                benchmark_return=outcome.benchmark_return,
                success_label=outcome.success_label,
                reason_codes=list(outcome.reason_codes_json or []),
                metrics=outcome.metrics_json or {},
                scored_at=outcome.scored_at,
            )
            for outcome in outcomes
        ]

    async def get_prediction_model_cards(
        self, *, user_id: str, prediction_id: str
    ) -> list[AssetModelCardResponse] | None:
        """Return redacted model cards only after enforcing tenant visibility on prediction_id."""
        prediction = await self._visible_prediction(
            user_id=user_id,
            prediction_id=prediction_id,
        )
        if prediction is None:
            return None

        head_hashes: list[str] = []
        candidate = prediction.candidate_decision_json
        if isinstance(candidate, dict):
            for head in candidate.get("prediction_heads") or []:
                if isinstance(head, dict):
                    raw_hash = head.get("head_spec_hash")
                    if (
                        isinstance(raw_hash, str)
                        and len(raw_hash) == 64
                        and raw_hash not in head_hashes
                    ):
                        head_hashes.append(raw_hash)
        outcome_hashes = list(
            (
                await self.db.execute(
                    select(AssetSignalOutcome.head_spec_hash).where(
                        AssetSignalOutcome.prediction_id == prediction.id
                    )
                )
            ).scalars()
        )
        for raw_hash in outcome_hashes:
            if isinstance(raw_hash, str) and len(raw_hash) == 64 and raw_hash not in head_hashes:
                head_hashes.append(raw_hash)

        query = select(AssetModelRegistry).where(
            AssetModelRegistry.asset_type == prediction.asset_type
        )
        if head_hashes:
            query = query.where(AssetModelRegistry.head_spec_hash.in_(head_hashes))
        records = list(
            (
                await self.db.execute(
                    query.order_by(
                        desc(AssetModelRegistry.created_at),
                        desc(AssetModelRegistry.id),
                    ).limit(20)
                )
            ).scalars()
        )
        cards: list[AssetModelCardResponse] = []
        for record in records:
            metrics = record.metrics_json if isinstance(record.metrics_json, dict) else {}
            approvals = (
                record.approval_set_json if isinstance(record.approval_set_json, dict) else {}
            )
            quality_approval = approvals.get("model_quality")
            owner = "unassigned"
            if isinstance(quality_approval, dict):
                owner = str(quality_approval.get("owner") or owner)
            cards.append(
                AssetModelCardResponse(
                    registry_id=record.id,
                    model_name=record.model_version,
                    head_spec_hash=record.head_spec_hash,
                    owner=owner,
                    evaluation_manifest_hash=str(
                        metrics.get("all_attempts_manifest_hash") or "0" * 64
                    ),
                    model_card_hash=str(metrics.get("model_card_hash") or "0" * 64),
                    limitations=[
                        str(item)
                        for item in metrics.get("limitations") or []
                        if isinstance(item, str)
                    ],
                    failure_modes=[
                        str(item)
                        for item in metrics.get("failure_modes") or []
                        if isinstance(item, str)
                    ],
                )
            )
        return cards

    async def get_prediction_term_forecasts(
        self, *, user_id: str, prediction_id: str
    ) -> list[PublicTermForecastResponse] | None:
        """Return 6-horizon term forecasts after tenant ACL and jurisdiction compliance checks."""
        prediction = await self._visible_prediction(
            user_id=user_id,
            prediction_id=prediction_id,
        )
        if prediction is None:
            return None
        return await load_public_term_forecasts(
            self.db,
            prediction=prediction,
            compliance_policy=self.compliance_policy,
        )

    async def get_prediction_reference_series(
        self,
        *,
        user_id: str,
        prediction_id: str,
        cutoff_at: datetime | None = None,
        limit: int = 365,
    ) -> AssetReferenceSeriesResponse | None:
        """Return strictly PIT-truncated historical reference series for a visible prediction."""
        prediction = await self._visible_prediction(
            user_id=user_id,
            prediction_id=prediction_id,
        )
        if prediction is None:
            return None
        return await load_public_reference_series(
            self.db,
            prediction=prediction,
            registry=self.registry,
            cutoff_at=cutoff_at,
            limit=limit,
        )
