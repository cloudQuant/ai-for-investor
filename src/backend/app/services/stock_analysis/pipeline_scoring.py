"""Context assembly, structured scoring, and numeric formatting helpers for StockAnalysisPipeline."""

from __future__ import annotations

from datetime import date
from math import isfinite
from typing import Any

from app.services.stock_signal.decision_policy import decide_snapshot
from app.services.stock_signal.types import ACTION_LABELS, SignalAction


def _signal_action_for_value(value: str) -> SignalAction | None:
    """Map only the reviewed signal actions to keys accepted by ACTION_LABELS."""
    if value == "BUY":
        return "BUY"
    if value == "SELL":
        return "SELL"
    if value == "WATCH":
        return "WATCH"
    return None


class _StockPipelineScoringMixin:
    """Deterministic feature/decision profile and formatting helpers for stock reports."""

    def _analysis_context(
        self,
        *,
        symbol: str,
        market_type: str,
        snapshot: dict[str, Any],
        profile: dict[str, Any],
    ) -> dict[str, Any]:
        quote = snapshot.get("quote") or {}
        info = snapshot.get("info") or {}
        history_rows = (snapshot.get("history") or {}).get("rows") or []
        technicals = snapshot.get("technicals") or {}
        factors = technicals.get("factors") or {}
        financials = snapshot.get("financials") or {}
        financial_records = self._financial_records(financials)
        latest = financial_records[-1] if financial_records else {}
        peers = (snapshot.get("peers") or {}).get("items") or []

        closes = [
            value
            for row in history_rows
            if (value := self._float_or_none(row.get("close"))) is not None and value > 0
        ]
        lows = [
            value
            for row in history_rows
            if (value := self._float_or_none(row.get("low"))) is not None and value > 0
        ]
        volumes = [
            value
            for row in history_rows
            if (value := self._float_or_none(row.get("volume"))) is not None and value >= 0
        ]

        quote_price = self._float_or_none(quote.get("price"))
        price = (
            quote_price
            if quote_price is not None and quote_price > 0
            else (closes[-1] if closes else None)
        )
        raw_change_pct = self._float_or_none(quote.get("change_pct"))
        change_pct = (
            self._normalize_change_pct(raw_change_pct) if raw_change_pct is not None else None
        )
        ma5 = self._moving_average(closes[-5:])
        ma10 = self._moving_average(closes[-10:])
        if price is not None:
            ma5 = ma5 or price
            ma10 = ma10 or ma5
            first_close = closes[0] if closes else price
            last_close = closes[-1] if closes else price
            recent_low = min(lows[-5:] or [price])
            support = round(min(recent_low, price * 0.97), 2)
            resistance = round(max(ma5, ma10, price * 1.03), 2)
        else:
            first_close = None
            last_close = None
            support = None
            resistance = None

        if first_close is None or last_close is None:
            history_trend = "数据不足"
        elif last_close > first_close:
            history_trend = "上行"
        elif last_close < first_close:
            history_trend = "下行"
        else:
            history_trend = "震荡"
        if price is None or ma5 is None or ma10 is None:
            technical_signal = "行情数据不足，无法判断趋势"
            technical_bias = "不可用"
        elif price >= ma5 >= ma10:
            technical_signal = "短期偏强，价格位于主要短均线上方"
            technical_bias = "偏多"
        elif price <= ma5 and price <= ma10:
            technical_signal = "短线承压，价格仍受均线系统压制"
            technical_bias = "中性偏弱"
        else:
            technical_signal = "多空交织，趋势尚未完成确认"
            technical_bias = "中性"

        revenue_growth = self._float_or_none(latest.get("revenue_growth"))
        profit_growth = self._float_or_none(latest.get("profit_growth"))
        roe = self._float_or_none(latest.get("roe"))
        volume_value = self._float_or_none(quote.get("volume"))
        volume = (
            int(volume_value)
            if volume_value is not None
            else (int(volumes[-1]) if volumes else None)
        )
        news_items = (snapshot.get("news") or {}).get("items") or []
        peer_names = "、".join(item.get("name") or item.get("symbol") or "" for item in peers[:3])

        return {
            "symbol": symbol,
            "code": self._symbol_code(symbol),
            "name": info.get("name") or quote.get("name") or symbol,
            "market_type": market_type,
            "analysis_date": snapshot.get("analysis_date") or "",
            "currency": quote.get("currency") or info.get("listing_currency") or "CNY",
            "sector": info.get("sector") or "N/A",
            "industry": info.get("industry") or "N/A",
            "description": info.get("description") or "暂无公开业务描述",
            "price": price,
            "change_pct": change_pct,
            "volume": volume,
            "ma5": round(ma5, 2) if ma5 is not None else None,
            "ma10": round(ma10, 2) if ma10 is not None else None,
            "support": support,
            "resistance": resistance,
            "momentum_5": self._signal_feature(
                snapshot,
                "return_5",
                fallback=factors.get("momentum_5"),
            ),
            "volatility_5": self._signal_feature(
                snapshot,
                "volatility20",
                fallback=factors.get("volatility_5"),
            ),
            "reversal_1": self._signal_feature(
                snapshot,
                "return_1",
                fallback=factors.get("reversal_1"),
            ),
            "first_close": first_close,
            "last_close": last_close,
            "history_available": bool(closes),
            "history_high": max(closes) if closes else None,
            "history_trend": history_trend,
            "technical_signal": technical_signal,
            "technical_bias": technical_bias,
            "news_count": len(news_items),
            "latest_financial": latest,
            "roe": roe,
            "revenue_growth": revenue_growth,
            "profit_growth": profit_growth,
            "peer_names": peer_names,
            "profile_action": profile.get("action"),
        }

    @staticmethod
    def _symbol_code(symbol: str) -> str:
        normalized = str(symbol or "").strip().upper()
        if "." in normalized:
            prefix, suffix = normalized.split(".", 1)
            if prefix.isdigit() and len(prefix) == 6 and suffix in {"SZ", "SH"}:
                return prefix
        return normalized

    @staticmethod
    def _moving_average(values: list[float]) -> float | None:
        valid = [value for value in values if value > 0]
        if not valid:
            return None
        return sum(valid) / len(valid)

    @staticmethod
    def _latest_factor(value: Any) -> float | None:
        if isinstance(value, list):
            for item in reversed(value):
                if item is not None:
                    return _StockPipelineScoringMixin._float_or_none(item)
            return None
        return _StockPipelineScoringMixin._float_or_none(value)

    def _signal_feature(self, snapshot: dict[str, Any], key: str, *, fallback: Any) -> float | None:
        features = snapshot.get("signal_features") or {}
        if isinstance(features, dict) and features.get(key) is not None:
            return self._float_or_none(features.get(key))
        return self._latest_factor(fallback)

    @staticmethod
    def _format_pct(value: Any, *, scale: float = 1.0) -> str:
        numeric = _StockPipelineScoringMixin._float_or_none(value)
        return "数据不足" if numeric is None else f"{numeric * scale:.2f}%"

    @staticmethod
    def _format_price(value: Any, context: dict[str, Any]) -> str:
        numeric = _StockPipelineScoringMixin._float_or_none(value)
        if numeric is None:
            return "数据不足"
        currency = str(context.get("currency") or "CNY").upper()
        unit = "¥" if currency in {"CNY", "RMB"} else "$" if currency == "USD" else currency
        return f"{unit}{numeric:.2f}"

    @staticmethod
    def _format_volume(value: Any) -> str:
        numeric = _StockPipelineScoringMixin._float_or_none(value)
        return f"{int(numeric)} 股" if numeric is not None else "数据不足"

    def _scores(self, snapshot: dict[str, Any], decision: dict[str, Any]) -> dict[str, float]:
        profile = self._decision_profile(snapshot)
        risk_score = self._float_or_default(decision.get("risk_score"), profile["risk_score"])
        return {
            "technical_score": round(float(profile["technical_score"]), 2),
            "fundamental_score": round(float(profile["fundamental_score"]), 2),
            "news_score": round(float(profile["news_score"]), 2),
            "risk_score": round(risk_score, 2),
        }

    def _decision_profile(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        stored = snapshot.get("signal_decision") or {}
        stored_features = snapshot.get("signal_features") or {}
        stored_quality = snapshot.get("signal_quality") or {}
        if not isinstance(stored, dict) or not stored.get("action"):
            as_of_date = self._snapshot_date(snapshot)
            generated, features, quality = decide_snapshot(snapshot, as_of_date=as_of_date)
            stored = generated.payload()
            stored_features = features.snapshot()
            stored_quality = {
                "status": quality.status,
                "reasons": list(quality.reasons),
                "freshness": quality.freshness,
            }

        raw_action = str(stored.get("action") or "WATCH")
        signal_action = _signal_action_for_value(raw_action.upper())
        action = ACTION_LABELS[signal_action] if signal_action is not None else None
        if action is None:
            action = (
                raw_action
                if raw_action in set(ACTION_LABELS.values())
                else str(stored.get("label") or "观望")
            )
        if action not in set(ACTION_LABELS.values()):
            action = "观望"
        quote = snapshot.get("quote") or {}
        price = self._float_or_none(quote.get("price"))
        if price is None or price <= 0.0:
            price = self._float_or_none(stored_features.get("latest_close"))
        reference_price = round(price, 2) if (price is not None and price > 0.0) else None
        # Authoritative summary anchors strictly to the structured point-in-time
        # reference price rather than synthetic target-price projections.
        target_price = reference_price
        buy_probability = self._float_or_default(stored.get("buy_probability"), 0.0)
        sell_probability = self._float_or_default(stored.get("sell_probability"), 0.0)
        technical_score = max(0.0, min(100.0, 50.0 + (buy_probability - sell_probability) * 50.0))
        financial_records = self._financial_records(snapshot.get("financials") or {})
        fundamental_score = 60.0 if financial_records else 0.0
        news_items = (snapshot.get("news") or {}).get("items") or []
        news_score = 60.0 if news_items else 0.0
        risk_score = self._float_or_default(stored.get("risk_score"), 1.0)
        confidence = self._float_or_default(
            stored.get("confidence_score", stored.get("confidence")), 0.5
        )
        return {
            "action": action,
            "reference_price": reference_price,
            "target_price": target_price,
            "confidence": round(confidence, 2),
            "risk_score": round(risk_score, 2),
            "technical_score": round(technical_score, 2),
            "fundamental_score": round(fundamental_score, 2),
            "news_score": round(news_score, 2),
            "composite_score": round(technical_score, 2),
            "structured_decision": stored,
            "feature_snapshot": stored_features,
            "quality": stored_quality,
        }

    def _structured_decision(self, profile: dict[str, Any], *, symbol: str) -> dict[str, Any]:
        stored = profile.get("structured_decision") or {}
        action = str(profile.get("action") or "观望")
        signal_action = next(
            (key for key, label in ACTION_LABELS.items() if label == action),
            "WATCH",
        )
        reference_price = profile.get("reference_price")
        return {
            "action": action,
            "reference_price": reference_price,
            "target_price": reference_price,
            "confidence": profile.get("confidence", 0.5),
            "confidence_score": profile.get("confidence", 0.5),
            "risk_score": profile.get("risk_score", 1.0),
            "uncalibrated_action_scores": stored.get("uncalibrated_action_scores"),
            "reasoning": stored.get("reasoning") or f"{symbol} 的结构化信号数据不足，维持观望。",
            "signal_action": signal_action,
            "eligibility_status": stored.get("eligibility_status", "rejected"),
            "quality_reasons": stored.get("quality_reasons") or [],
            "feature_version": stored.get("feature_version"),
            "decision_policy_version": stored.get("decision_policy_version"),
            "model_version": stored.get("model_version"),
        }

    @staticmethod
    def _authoritative_final_decision(narrative: str, profile: dict[str, Any]) -> str:
        decision = profile.get("structured_decision") or {}
        reasons = "、".join(decision.get("quality_reasons") or []) or "无"
        ref_price = profile.get("reference_price")
        ref_text = f"{float(ref_price):.2f}" if ref_price is not None else "数据不足"
        return (
            f"{narrative}\n\n"
            "结构化信号终审（此标签为唯一交易信号权威）\n"
            f"最终交易建议：{profile.get('action', '观望')}\n"
            f"当前参考价：{ref_text}\n"
            f"置信度：{float(profile.get('confidence') or 0.0):.2f}\n"
            f"风险评分：{float(profile.get('risk_score') or 1.0):.2f}\n"
            f"数据资格：{decision.get('eligibility_status', 'rejected')}\n"
            f"质量原因：{reasons}\n"
            f"策略版本：{decision.get('decision_policy_version', 'unknown')}"
        )

    @staticmethod
    def _snapshot_date(snapshot: dict[str, Any]) -> date:
        value = str(snapshot.get("analysis_date") or "")[:10]
        try:
            return date.fromisoformat(value)
        except ValueError:
            return date.today()

    @staticmethod
    def _financial_records(financials: dict[str, Any]) -> list[dict[str, Any]]:
        records = [
            item
            for item in [*(financials.get("annual") or []), *(financials.get("quarterly") or [])]
            if isinstance(item, dict)
        ]
        return sorted(records, key=lambda item: str(item.get("report_date") or ""))

    @staticmethod
    def _float_or_default(value: Any, default: float) -> float:
        numeric = _StockPipelineScoringMixin._float_or_none(value)
        return default if numeric is None else numeric

    @staticmethod
    def _float_or_none(value: Any) -> float | None:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        return numeric if isfinite(numeric) else None

    @staticmethod
    def _finite_metric(value: Any) -> float | None:
        """Return a finite numeric report metric, treating NaN and infinities as missing."""
        numeric = _StockPipelineScoringMixin._float_or_none(value)
        return numeric if numeric is not None and isfinite(numeric) else None

    @staticmethod
    def _normalize_change_pct(value: Any) -> float:
        numeric = _StockPipelineScoringMixin._float_or_default(value, 0.0)
        return numeric * 100 if abs(numeric) <= 1 else numeric
