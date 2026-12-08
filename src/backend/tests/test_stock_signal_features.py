"""Focused acceptance tests for feature, quality, Softmax policy, and reference-price contracts."""

from __future__ import annotations

from datetime import date, timedelta

from app.services.stock_analysis.pipeline import StockAnalysisPipeline
from app.services.stock_analysis.signal import StockSignalExtractor
from app.services.stock_signal.decision_policy import SignalPolicy, _softmax3, decide_snapshot
from app.services.stock_signal.features import calculate_features
from app.services.stock_signal.quality import DataQualityGate
from app.services.stock_signal.types import DataQualityAssessment, SignalFeatures


def _rows(*, count: int = 70, start: float = 10.0) -> list[dict[str, float | str]]:
    first_day = date(2026, 1, 1)
    rows: list[dict[str, float | str]] = []
    for index in range(count):
        close = start + index * 0.08
        rows.append(
            {
                "date": (first_day + timedelta(days=index)).isoformat(),
                "open": close - 0.03,
                "high": close + 0.12,
                "low": close - 0.15,
                "close": close,
                "volume": 1000 + index * 10,
            }
        )
    return rows


def _snapshot(rows: list[dict[str, float | str]]) -> dict:
    latest = str(rows[-1]["date"])
    return {
        "quote": {"price": float(rows[-1]["close"])},
        "history": {"rows": rows},
        "financials": {"annual": [{"report_date": "2025-12-31", "roe": 12.0}]},
        "news": {"items": [{"published_at": latest, "headline": "测试新闻"}]},
    }


def test_features_are_calculated_from_real_ohlcv_rows() -> None:
    features = calculate_features(_rows())

    assert features.bar_count == 70
    assert features.return_20 is not None and features.return_20 > 0
    assert features.ma20_gap is not None and features.ma20_gap > 0
    assert features.rsi14 is not None and features.rsi14 > 50
    assert features.volatility20 is not None
    assert features.atr14_ratio is not None
    assert "missing_ohlc_for_atr" not in features.reasons


def test_quality_gate_rejects_stale_or_short_prices_instead_of_imputing_zero() -> None:
    rows = _rows(count=1)
    features = calculate_features(rows)
    assessment = DataQualityGate().assess(
        snapshot=_snapshot(rows),
        features=features,
        as_of_date=date(2026, 3, 11),
    )

    assert assessment.status == "rejected"
    assert "stale_or_missing_market_close" in assessment.reasons
    assert "insufficient_history_bars" in assessment.reasons


def test_missing_news_degrades_to_watch_not_a_neutral_direction() -> None:
    rows = _rows()
    snapshot = _snapshot(rows)
    snapshot["news"] = {"items": []}
    decision, _, quality = decide_snapshot(
        snapshot,
        as_of_date=date.fromisoformat(str(rows[-1]["date"])),
    )

    assert quality.status == "degraded"
    assert "news_unavailable" in quality.reasons
    assert decision.action == "WATCH"
    assert decision.buy_probability is None
    assert decision.sell_probability is None
    assert decision.uncalibrated_action_scores is None


def test_policy_emits_direction_only_when_eligible_with_versioned_softmax_scores() -> None:
    quality = DataQualityAssessment("eligible", (), {})
    bullish = SignalFeatures(
        as_of_date=date(2026, 3, 11),
        latest_close=15.0,
        latest_open=14.9,
        return_1=0.02,
        return_5=0.06,
        return_20=0.16,
        return_60=0.3,
        ma5_gap=0.03,
        ma20_gap=0.08,
        rsi14=64.0,
        atr14_ratio=0.01,
        volatility20=0.01,
        volume_zscore20=1.0,
        range_position20=0.9,
        bar_count=70,
    )
    bearish = SignalFeatures(
        **{
            **bullish.__dict__,
            "return_1": -0.03,
            "return_5": -0.08,
            "return_20": -0.2,
            "ma5_gap": -0.05,
            "ma20_gap": -0.1,
            "rsi14": 30.0,
            "volume_zscore20": -1.0,
        }
    )

    policy = SignalPolicy()
    bull_decision = policy.decide(features=bullish, quality=quality)
    bear_decision = policy.decide(features=bearish, quality=quality)

    assert bull_decision.action == "BUY"
    assert bull_decision.decision_policy_version == "stock-softmax-heuristic-v2"
    assert bull_decision.uncalibrated_action_scores is not None
    assert abs(sum(bull_decision.uncalibrated_action_scores.values()) - 1.0) <= 1e-6
    assert bull_decision.policy_snapshot["probability_calibrated"] is False
    assert bear_decision.action == "SELL"
    assert bear_decision.uncalibrated_action_scores is not None
    assert abs(sum(bear_decision.uncalibrated_action_scores.values()) - 1.0) <= 1e-6


def test_softmax_20301_grid_points_sum_to_one_within_1e_minus_6() -> None:
    # 101 trend steps in [-1.5, 1.5] x 201 risk steps in [0.0, 1.0] = 20,301 grid points
    count = 0
    max_abs_err = 0.0
    for t_idx in range(101):
        trend = -1.5 + 3.0 * (t_idx / 100.0)
        for r_idx in range(201):
            risk = r_idx / 200.0
            z_buy = 2.7 * trend - 2.0 * max(0.0, risk - 0.45)
            z_sell = -2.7 * trend + 2.5 * max(0.0, risk - 0.55)
            z_watch = 0.35 - 1.4 * abs(trend) + 0.6 * max(0.0, risk - 0.50)
            p_buy, p_sell, p_watch = _softmax3(z_buy, z_sell, z_watch)
            assert 0.0 <= p_buy <= 1.0
            assert 0.0 <= p_sell <= 1.0
            assert 0.0 <= p_watch <= 1.0
            err = abs((p_buy + p_sell + p_watch) - 1.0)
            if err > max_abs_err:
                max_abs_err = err
            count += 1

    assert count == 20_301
    assert max_abs_err <= 1e-6


def test_stock_signal_extractor_never_scrapes_free_text_prices_and_anchors_reference_price() -> (
    None
):
    extractor = StockSignalExtractor()
    narrative = "公司营收达到 580 亿元，最终交易建议：买入，目标价位：99.88 元，置信度：0.82，风险评分：0.31。"

    without_ref = extractor.extract(narrative, symbol="000001.SZ")
    assert without_ref["action"] == "买入"
    assert without_ref["reference_price"] is None
    assert without_ref["target_price"] is None

    with_ref = extractor.extract(narrative, symbol="000001.SZ", reference_price=11.61)
    assert with_ref["reference_price"] == 11.61
    assert with_ref["target_price"] == 11.61

    pipeline = StockAnalysisPipeline()
    snapshot = _snapshot(_rows(start=10.0))
    snapshot["analysis_date"] = str(snapshot["history"]["rows"][-1]["date"])
    profile = pipeline._decision_profile(snapshot)
    expected_ref = round(float(snapshot["quote"]["price"]), 2)
    assert profile["reference_price"] == expected_ref
    assert profile["target_price"] == expected_ref
