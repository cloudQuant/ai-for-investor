"""A transparent, versioned 3-class Softmax heuristic baseline for stock signals."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from app.services.stock_signal.features import FEATURE_VERSION, calculate_features
from app.services.stock_signal.quality import DataQualityGate
from app.services.stock_signal.types import (
    DataQualityAssessment,
    SignalAction,
    SignalDecision,
    SignalFeatures,
)


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def _softmax3(
    logit_buy: float, logit_sell: float, logit_watch: float
) -> tuple[float, float, float]:
    """Numerically stable 3-class Softmax guaranteed to sum to 1 within IEEE-754 precision."""
    bounded = (
        max(-30.0, min(30.0, logit_buy)),
        max(-30.0, min(30.0, logit_sell)),
        max(-30.0, min(30.0, logit_watch)),
    )
    shift = max(bounded)
    exp_buy = math.exp(bounded[0] - shift)
    exp_sell = math.exp(bounded[1] - shift)
    exp_watch = math.exp(bounded[2] - shift)
    denom = exp_buy + exp_sell + exp_watch
    return exp_buy / denom, exp_sell / denom, exp_watch / denom


def _or_zero(value: float | None) -> float:
    return value if value is not None else 0.0


class SignalPolicy:
    """Policy authority for `BUY`, `SELL`, and `WATCH` labels.

    Outputs normalized 3-class Softmax ``uncalibrated_action_scores`` over
    ``(BUY, SELL, WATCH)``.  These scores are explicitly labeled uncalibrated
    heuristic action weights until an outcome-calibrated model scope is promoted.
    """

    decision_policy_version = "stock-softmax-heuristic-v2"
    model_version = "deterministic-shadow-v2"

    def __init__(
        self,
        *,
        round_trip_cost_bps: float = 20.0,
        buy_success_threshold_bps: float = 30.0,
        sell_success_threshold_bps: float = 30.0,
    ) -> None:
        self.round_trip_cost_bps = round_trip_cost_bps
        self.buy_success_threshold_bps = buy_success_threshold_bps
        self.sell_success_threshold_bps = sell_success_threshold_bps

    def snapshot(
        self,
        *,
        uncalibrated_action_scores: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "round_trip_cost_bps": self.round_trip_cost_bps,
            "buy_success_threshold_bps": self.buy_success_threshold_bps,
            "sell_success_threshold_bps": self.sell_success_threshold_bps,
            "buy_action_score_threshold": 0.55,
            "sell_action_score_threshold": 0.55,
            "max_buy_risk_score": 0.65,
            "forced_sell_risk_score": 0.78,
            "score_semantics": "uncalibrated_action_scores",
            "probability_calibrated": False,
        }
        if uncalibrated_action_scores is not None:
            payload["uncalibrated_action_scores"] = dict(uncalibrated_action_scores)
        return payload

    def decide(
        self,
        *,
        features: SignalFeatures,
        quality: DataQualityAssessment,
    ) -> SignalDecision:
        if quality.status != "eligible":
            reason = "数据质量未达可交易信号门槛，输出观望。"
            return SignalDecision(
                action="WATCH",
                confidence_score=0.5,
                buy_probability=None,
                sell_probability=None,
                watch_probability=1.0,
                expected_excess_return=None,
                risk_score=1.0 if quality.status == "rejected" else 0.7,
                eligibility_status=quality.status,
                quality_reasons=quality.reasons,
                feature_version=FEATURE_VERSION,
                decision_policy_version=self.decision_policy_version,
                model_version=self.model_version,
                policy_snapshot=self.snapshot(),
                reasoning=reason,
                uncalibrated_action_scores=None,
            )

        trend = (
            0.38 * _clamp(_or_zero(features.return_20) / 0.12, -1.0, 1.0)
            + 0.22 * _clamp(_or_zero(features.ma20_gap) / 0.06, -1.0, 1.0)
            + 0.16 * _clamp(_or_zero(features.return_5) / 0.05, -1.0, 1.0)
            + 0.12 * _clamp((_or_zero(features.rsi14) - 50.0) / 30.0, -1.0, 1.0)
            + 0.12 * _clamp(_or_zero(features.volume_zscore20) / 2.0, -1.0, 1.0)
        )
        volatility = _or_zero(features.volatility20)
        atr = _or_zero(features.atr14_ratio)
        overbought = _clamp((_or_zero(features.rsi14) - 70.0) / 30.0)
        risk_score = _clamp(0.28 + volatility * 7.0 + atr * 5.0 + overbought * 0.15)

        logit_buy = 2.7 * trend - 2.0 * max(0.0, risk_score - 0.45)
        logit_sell = -2.7 * trend + 2.5 * max(0.0, risk_score - 0.55)
        logit_watch = 0.35 - 1.4 * abs(trend) + 0.6 * max(0.0, risk_score - 0.50)
        buy_score, sell_score, watch_score = _softmax3(logit_buy, logit_sell, logit_watch)

        action_scores = {
            "BUY": buy_score,
            "SELL": sell_score,
            "WATCH": watch_score,
        }
        expected_excess_return = trend * 0.04 - risk_score * 0.01

        action: SignalAction = "WATCH"
        if risk_score >= 0.78 or sell_score >= 0.55:
            action = "SELL"
        elif buy_score >= 0.55 and risk_score <= 0.65:
            action = "BUY"

        confidence = _clamp(max(buy_score, sell_score, watch_score))
        direction = {
            "BUY": "趋势和量价特征偏强",
            "SELL": "风险或趋势特征偏弱",
            "WATCH": "方向证据不足",
        }[action]
        return SignalDecision(
            action=action,
            confidence_score=confidence,
            buy_probability=buy_score,
            sell_probability=sell_score,
            watch_probability=watch_score,
            expected_excess_return=expected_excess_return,
            risk_score=risk_score,
            eligibility_status="eligible",
            quality_reasons=(),
            feature_version=FEATURE_VERSION,
            decision_policy_version=self.decision_policy_version,
            model_version=self.model_version,
            policy_snapshot=self.snapshot(uncalibrated_action_scores=action_scores),
            reasoning=f"{direction}；未校准动作分由 {self.decision_policy_version} 三分类 Softmax 规则生成。",
            uncalibrated_action_scores=action_scores,
        )


def decide_snapshot(
    snapshot: dict[str, Any],
    *,
    as_of_date: date,
    policy: SignalPolicy | None = None,
    quality_gate: DataQualityGate | None = None,
) -> tuple[SignalDecision, SignalFeatures, DataQualityAssessment]:
    """Evaluate a snapshot without persistence for reports and test fixtures."""
    rows = (snapshot.get("history") or {}).get("rows") or []
    features = calculate_features(rows if isinstance(rows, list) else [])
    gate = quality_gate or DataQualityGate()
    quality = gate.assess(snapshot=snapshot, features=features, as_of_date=as_of_date)
    decision = (policy or SignalPolicy()).decide(features=features, quality=quality)
    return decision, features, quality
