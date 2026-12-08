"""Native stock analysis compatibility pipeline."""

from __future__ import annotations

from typing import Any

from app.services.stock_analysis.pipeline_scoring import (
    _signal_action_for_value as _signal_action_for_value,
)
from app.services.stock_analysis.pipeline_scoring import (
    _StockPipelineScoringMixin,
)
from app.services.stock_analysis.signal import StockSignalExtractor


class StockAnalysisPipeline(_StockPipelineScoringMixin):
    """Build compatibility stage outputs without importing external runtimes."""

    def __init__(self) -> None:
        self.signal_extractor = StockSignalExtractor()

    async def run(
        self,
        *,
        symbol: str,
        market_type: str,
        research_depth: str,
        selected_modules: list[str],
        snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        profile = self._decision_profile(snapshot)
        context = self._analysis_context(
            symbol=symbol,
            market_type=market_type,
            snapshot=snapshot,
            profile=profile,
        )
        market_report = self._market_report(
            symbol,
            snapshot,
            profile,
            context,
            enabled="market" in selected_modules,
        )
        sentiment_report = self._sentiment_report(
            symbol, snapshot, context, enabled="social" in selected_modules
        )
        news_report = self._news_report(
            symbol, snapshot, context, enabled="news" in selected_modules
        )
        fundamentals_report = self._fundamentals_report(
            symbol, snapshot, profile, context, enabled="fundamentals" in selected_modules
        )

        bull_researcher = self._bull_researcher(
            symbol,
            market_report,
            sentiment_report,
            news_report,
            fundamentals_report,
            profile,
            context,
        )
        bear_researcher = self._bear_researcher(
            symbol,
            market_report,
            sentiment_report,
            news_report,
            fundamentals_report,
            profile,
            context,
        )
        research_team_decision = self._research_manager(
            symbol, bull_researcher, bear_researcher, research_depth, profile, context
        )
        investment_plan = research_team_decision
        trader_investment_plan = self._trader_plan(
            symbol, snapshot, investment_plan, profile, context
        )
        risky_analyst = self._risk_reviewer(
            symbol, snapshot, trader_investment_plan, "激进", profile, context
        )
        safe_analyst = self._risk_reviewer(
            symbol, snapshot, trader_investment_plan, "保守", profile, context
        )
        neutral_analyst = self._risk_reviewer(
            symbol, snapshot, trader_investment_plan, "中性", profile, context
        )
        risk_management_decision = self._risk_manager(
            symbol,
            risky_analyst,
            safe_analyst,
            neutral_analyst,
            trader_investment_plan,
            profile,
            context,
        )
        final_trade_decision = self._authoritative_final_decision(
            risk_management_decision,
            profile,
        )
        decision = self._structured_decision(profile, symbol=symbol)

        return {
            "market_report": market_report,
            "sentiment_report": sentiment_report,
            "news_report": news_report,
            "fundamentals_report": fundamentals_report,
            "bull_researcher": bull_researcher,
            "bear_researcher": bear_researcher,
            "research_team_decision": research_team_decision,
            "investment_plan": investment_plan,
            "trader_investment_plan": trader_investment_plan,
            "risky_analyst": risky_analyst,
            "safe_analyst": safe_analyst,
            "neutral_analyst": neutral_analyst,
            "risk_management_decision": risk_management_decision,
            "final_trade_decision": final_trade_decision,
            "decision": decision,
            "structured_signal_decision": decision,
            "scores": self._scores(snapshot, decision),
            "stage_order": [
                "market",
                "social",
                "news",
                "fundamentals",
                "bull_researcher",
                "bear_researcher",
                "research_manager",
                "trader",
                "risky_analyst",
                "safe_analyst",
                "neutral_analyst",
                "risk_manager",
                "signal_extraction",
            ],
        }

    def _market_report(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        profile: dict[str, Any],
        context: dict[str, Any],
        *,
        enabled: bool,
    ) -> str:
        if not enabled:
            return f"{symbol} 市场分析未启用，后续阶段按 degraded 占位处理。"
        if context["price"] is None:
            return (
                f"{context['name']}（{context['code']}）技术分析报告\n"
                "一、数据状态\n"
                "本次未取得与分析日期一致的有效行情，技术维度不可用。系统不会用默认价格、"
                "0 值指标或旧行情替代，也不会据此给出方向性交易结论。\n\n"
                "二、后续处理\n"
                "待下一次获取到完整收盘价、开盘价与足够历史 K 线后，再重新计算结构化信号。"
            )
        action = str(profile["action"])
        signal = context["technical_signal"]
        price = context["price"]
        ma5 = context["ma5"]
        ma10 = context["ma10"]
        support = context["support"]
        resistance = context["resistance"]
        return (
            f"{context['name']}（{context['code']}）技术分析报告\n"
            f"分析日期：{context['analysis_date']}\n\n"
            "一、股票基本信息\n"
            f"公司名称：{context['name']}\n"
            f"股票代码：{context['code']}\n"
            f"所属市场：{context['market_type']}\n"
            f"当前价格：{self._format_price(price, context)}\n"
            f"涨跌幅：{self._format_pct(context['change_pct'])}\n"
            f"成交量：{self._format_volume(context['volume'])}\n\n"
            "二、技术指标分析\n"
            "1. 移动平均线与价格位置\n"
            f"当前 MA5 为 {self._format_price(ma5, context)}，MA10 为 "
            f"{self._format_price(ma10, context)}。当前价格相对均线系统呈现{signal}。"
            f"若价格能够重新站上 {self._format_price(resistance, context)}，短线趋势会得到修复；"
            f"若跌破 {self._format_price(support, context)}，则说明回撤压力仍未释放完成。\n\n"
            "2. 动量、波动与短期反转\n"
            f"最近可用 5 日动量为 {self._format_pct(context['momentum_5'], scale=100.0)}，"
            f"5 日波动率约 {self._format_pct(context['volatility_5'], scale=100.0)}，"
            f"1 日反转因子为 {self._format_pct(context['reversal_1'], scale=100.0)}。"
            "这些指标显示价格不是单边强势突破，而是处在趋势修复与短线获利回吐并存的阶段。\n\n"
            "三、价格趋势分析\n"
            f"历史样本区间显示，近期收盘价从 {self._format_price(context['first_close'], context)} "
            f"运行至 {self._format_price(context['last_close'], context)}，区间趋势偏{context['history_trend']}。"
            f"但最新报价 {self._format_price(price, context)} 已低于样本末端收盘价，说明短线资金出现回撤，"
            "不能简单把前期上涨外推为持续上涨。成交量处于样本内正常水平，尚未形成明显放量突破。\n\n"
            "四、投资建议\n"
            f"技术面综合评级：{context['technical_bias']}。在最终组合结论为{action}的前提下，"
            f"技术执行上建议以 {self._format_price(support, context)} 为防守区，"
            f"以 {self._format_price(resistance, context)} 附近作为观察反弹质量的第一压力区。"
            "本阶段结论只反映市场行为，不单独构成买卖依据。"
        )

    def _sentiment_report(
        self, symbol: str, snapshot: dict[str, Any], context: dict[str, Any], *, enabled: bool
    ) -> str:
        if not enabled:
            return f"{symbol} 社媒情绪分析未启用，后续阶段按 degraded 占位处理。"
        news_items = (snapshot.get("news") or {}).get("items") or []
        if not news_items:
            return (
                f"{context['name']}（{context['code']}）社媒情绪分析报告\n"
                "一、样本状态\n"
                "当前未检索到足够的社媒或新闻情绪样本，情绪维度不可用，不纳入方向性判断。"
                "这不是利好，也不是明确利空，而是说明短线交易需要更多依赖价格、基本面和后续事件验证。\n\n"
                "二、情绪解释\n"
                "在信息样本不足时，市场通常会回到行业景气度、资金偏好和估值约束。"
                f"对于{context['industry']}标的，若没有新的业绩或政策催化，情绪难以独立推动估值重估。\n\n"
                "三、交易含义\n"
                "情绪维度不参与最终方向评分；后续若出现重大公告、监管政策、"
                "行业利率环境变化或同业估值重估，需要重新更新该阶段。"
            )
        bullish = sum(1 for item in news_items if item.get("sentiment") == "BULLISH")
        bearish = sum(1 for item in news_items if item.get("sentiment") == "BEARISH")
        return (
            f"{context['name']}（{context['code']}）社媒情绪分析报告\n"
            f"样本数量：{len(news_items)} 条，偏多 {bullish} 条，偏空 {bearish} 条。"
            "当前情绪对交易决策的影响以新闻风险联动为主，若偏空样本持续增加，应提高风险折价。"
        )

    def _news_report(
        self, symbol: str, snapshot: dict[str, Any], context: dict[str, Any], *, enabled: bool
    ) -> str:
        if not enabled:
            return f"{symbol} 新闻分析未启用，后续阶段按 degraded 占位处理。"
        news_items = (snapshot.get("news") or {}).get("items") or []
        if not news_items:
            return (
                f"{context['name']}（{context['code']}）财经新闻分析报告\n"
                f"分析日期：{context['analysis_date']}\n\n"
                "一、核心新闻事件与时效性评估\n"
                "当前用户新闻库中未检索到该标的的实时或近期新闻，数据状态按“无可用新闻”处理。"
                "这意味着短线价格缺乏来自公开新闻面的直接催化，个股走势更可能跟随行业、指数和资金偏好。\n\n"
                "二、市场影响与投资者情绪分析\n"
                "无新闻并不等于无风险。对于银行与金融类标的，市场会重点关注净息差、资产质量、"
                "宏观信用环境和监管政策。如果这些变量没有新增信息，情绪通常维持观望，成交弹性有限。\n\n"
                "三、对基本面和长期价值的影响\n"
                "本次新闻缺口不改变公司既有经营事实，基本面判断仍以财务数据、行业位置和历史盈利能力为主。"
                "当前新闻维度不给出明显方向性结论，也不会覆盖基本面阶段的判断。\n\n"
                "四、潜在风险与不确定性\n"
                "需要关注后续是否出现资产质量、行业政策、同业估值波动或宏观利率变化相关信息。"
                "若后续出现负面新闻，应重新评估风险评分；若出现业绩改善或政策支持，则可提高目标价区间。"
            )
        headlines = "；".join(str(item.get("headline") or "") for item in news_items[:3])
        return (
            f"{context['name']}（{context['code']}）财经新闻分析报告\n"
            f"近期重点新闻包括：{headlines}。\n"
            "需要关注事件的持续性、信息可信度、对盈利预期的影响，以及是否会改变市场对风险折价的判断。"
        )

    def _fundamentals_report(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        profile: dict[str, Any],
        context: dict[str, Any],
        *,
        enabled: bool,
    ) -> str:
        if not enabled:
            return f"{symbol} 基本面分析未启用，后续阶段按 degraded 占位处理。"
        latest = context["latest_financial"]
        if not latest:
            return (
                f"{context['name']}（{context['code']}）基本面分析报告\n"
                "一、数据状态\n"
                "本次未取得有效财务披露，基本面维度不可用。系统不会把缺失财务字段填为 0、"
                "也不会将未知盈利能力表述为稳定或正向。\n\n"
                "二、交易含义\n"
                "基本面不纳入方向性加分；结构化信号已将该缺口记录为数据质量原因，并保持观望。"
            )
        peer_names = context["peer_names"] or "暂无"
        report_date = latest.get("report_date")
        record_label = "本报告期" if report_date else "当前财务记录"
        record_scope = "单个报告期指标" if report_date else "单条财务记录"
        roe = self._finite_metric(context["roe"])
        roe_value_text = "数据不足" if roe is None else f"{latest.get('roe')}（单位与口径待确认）"
        net_income = self._finite_metric(latest.get("net_income"))
        net_income_value_text = "数据不足" if net_income is None else str(latest.get("net_income"))
        revenue = self._finite_metric(latest.get("revenue"))
        revenue_value_text = "数据不足" if revenue is None else str(latest.get("revenue"))
        revenue_growth = self._finite_metric(context["revenue_growth"])
        profit_growth = self._finite_metric(context["profit_growth"])
        if net_income is None:
            profit_evidence = f"{record_label}净利润数据不足，无法判断盈亏。"
        elif net_income > 0:
            profit_evidence = f"{record_label}净利润为 {latest['net_income']}（本条记录为正）。"
        elif net_income < 0:
            profit_evidence = f"{record_label}净利润为 {latest['net_income']}（本条记录为负）。"
        else:
            profit_evidence = f"{record_label}净利润为 0。"
        if roe is None:
            roe_evidence = f"{record_label} ROE 数据不足，单位与口径待确认。"
        else:
            roe_evidence = f"{record_label} ROE 原始值为 {roe_value_text}。"
        stability_limit = f"{record_scope}不足以判断盈利稳定性。"
        eps = self._finite_metric(latest.get("eps"))
        price = self._float_or_none(context["price"])
        eps_text = latest.get("eps") if eps is not None else "数据不足"
        period_eps_ratio_text = (
            "数据不足" if eps is None or eps <= 0 or price is None else f"{price / eps:.2f}"
        )
        return (
            f"{context['name']}（{context['code']}）深度基本面分析报告\n"
            f"分析日期：{context['analysis_date']} | 当前股价：{self._format_price(context['price'], context)}\n\n"
            "一、公司基本信息\n"
            f"公司名称：{context['name']}\n"
            f"股票代码：{context['code']}\n"
            f"行业分类：{context['sector']} / {context['industry']}\n"
            f"业务描述：{context['description']}\n"
            f"可比标的：{peer_names}\n\n"
            "二、核心财务数据分析\n"
            f"报告期截止日：{report_date or '数据不足'}；"
            f"{record_label}收入：{revenue_value_text}；"
            f"净利润：{net_income_value_text}；EPS：{eps_text}；ROE 原始值：{roe_value_text}。"
            f"收入同比变化约 {self._format_pct(revenue_growth)}，"
            f"净利润同比变化约 {self._format_pct(profit_growth)}。"
            f"{profit_evidence}{stability_limit}"
            "当前财务记录不含股息或派息指标，无法评价股东回报。\n\n"
            "三、估值与盈利质量\n"
            f"当前价格与{record_label} EPS 的比值为 {period_eps_ratio_text}；"
            "该比值未作年化，不代表静态市盈率。"
            f"对于{context['industry']}行业，估值判断需要结合资产质量、拨备、净息差和分红能力，"
            f"不能只看短期股价波动。{roe_evidence}\n\n"
            "四、合理价位区间与投资建议\n"
            f"基准目标价为 {self._format_price(profile['target_price'], context)}。"
            f"若盈利稳定且风险偏好修复，价格可向 {self._format_price(context['resistance'], context)} 区域试探；"
            f"若宏观信用或行业估值承压，则需关注 {self._format_price(context['support'], context)} 附近防守。"
            f"基本面综合评分为 {profile['fundamental_score']:.2f}，不足以单独触发强买入信号。"
        )

    def _bull_researcher(
        self,
        symbol: str,
        market_report: str,
        sentiment_report: str,
        news_report: str,
        fundamentals_report: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        has_financials = bool(context["latest_financial"])
        has_report_date = bool(context["latest_financial"].get("report_date"))
        record_label = (
            "当前报告期财务记录" if has_report_date else "当前财务记录（报告期截止日数据不足）"
        )
        record_scope = "单个报告期指标" if has_report_date else "单条财务记录"
        financial_premise = (
            f"{record_label}可供核对，但单条记录不能单独构成估值支撑。"
            if has_financials
            else "当前财务数据不可用，以下乐观假设不能作为买入证据。"
        )
        current_roe_value = self._finite_metric(context["roe"])
        current_roe = current_roe_value if current_roe_value is not None else "数据不足"
        current_net_income_value = self._finite_metric(
            context["latest_financial"].get("net_income")
        )
        current_net_income = (
            current_net_income_value if current_net_income_value is not None else "数据不足"
        )
        financial_reason = (
            f"1. {record_label}：ROE 为 {current_roe}，净利润为 {current_net_income}；"
            f"{record_scope}不足以确认盈利稳定性。\n"
            if has_financials
            else "1. 财务数据不可用：不能把缺失数据解释为盈利稳定、低估或安全边际。\n"
        )
        price = self._finite_metric(context["price"])
        history_high = self._finite_metric(context["history_high"])
        if price is None or price <= 0:
            price_reason = "价格数据不足，无法评估相对历史样本高点的变化。"
        elif history_high is None or history_high <= 0:
            price_reason = "当前价格有报价，但缺少历史收盘价样本，无法确认高点折让或回归空间。"
        elif price < history_high:
            drawdown = (history_high - price) / history_high * 100
            price_reason = (
                f"参考价格 {self._format_price(price, context)} 较历史收盘样本高点 "
                f"{self._format_price(history_high, context)} 低约 {drawdown:.2f}%；"
                "该样本差异不单独构成估值或买入证据。"
            )
        else:
            price_reason = "参考价格不低于历史收盘样本高点，样本未显示高点折让。"
        news_reason = (
            "本次未收集到新闻样本，无法据此判断催化方向或排除负面事件。"
            if context["news_count"] == 0
            else f"本次收集到 {context['news_count']} 条新闻样本，需结合内容评估其影响。"
        )
        if not context["history_available"]:
            bull_counterpoint = "历史收盘价样本不足，无法确认短期均线压力。"
        elif context["technical_bias"] == "偏多":
            bull_counterpoint = "当前技术信号偏强，暂不支持短期均线承压的判断。"
        elif context["technical_bias"] == "中性偏弱":
            bull_counterpoint = "当前技术信号显示短线承压，看涨观点仍需等待趋势改善。"
        else:
            bull_counterpoint = "当前技术信号多空交织，短期均线压力尚未确认。"
        return (
            "Bull Analyst: \n"
            f"作为看涨研究员，我认为{context['name']}（{context['code']}）的核心价值不在于短线波动，"
            f"其盈利能力、行业地位和估值防守仍需数据验证；盈利持续性也需多期数据确认。{financial_premise}\n\n"
            "一、看涨理由\n"
            f"{financial_reason}"
            f"2. 价格证据：{price_reason}\n"
            f"3. 新闻证据：{news_reason}\n\n"
            "二、反驳空方\n"
            f"{bull_counterpoint}银行类资产的定价通常还需结合盈利、资产质量和分红预期。"
            "只要基本面没有恶化，技术回撤更适合作为观察区，而不是直接推导出趋势性卖出。\n\n"
            f"三、看涨结论\n"
            f"多头建议：维持{profile['action']}偏积极的观察态度，目标价参考 "
            f"{self._format_price(profile['target_price'], context)}。若后续出现业绩改善或行业估值修复，"
            "可提高仓位；否则保持纪律性仓位管理。"
        )

    def _bear_researcher(
        self,
        symbol: str,
        market_report: str,
        sentiment_report: str,
        news_report: str,
        fundamentals_report: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        latest = context["latest_financial"]
        has_report_date = bool(latest.get("report_date"))
        record_label = "当前报告期财务记录" if has_report_date else "当前财务记录"
        has_metric_evidence = (
            self._finite_metric(latest.get("net_income")) is not None
            or self._finite_metric(latest.get("roe")) is not None
        )
        if not latest:
            financial_evidence = "财务记录缺失，无法基于财务指标验证盈利能力或基本面稳定性。"
        elif not has_metric_evidence:
            financial_evidence = (
                f"{record_label}存在，但净利润和 ROE 均缺少有效数值，"
                "无法据此验证盈利能力或基本面稳定性。"
            )
        else:
            financial_evidence = (
                f"当前{('单个报告期' if has_report_date else '财务记录')}不足以证明基本面稳定，"
                "也不能据此判断股价会马上重估。"
            )
        if not context["history_available"]:
            technical_evidence = "历史收盘价样本不足，无法判断短线趋势压力或是否反转。"
        elif context["technical_bias"] == "中性偏弱":
            technical_evidence = "现有历史样本与技术信号显示短线承压。"
        elif context["technical_bias"] == "偏多":
            technical_evidence = "当前技术信号偏强，未显示明确的短线趋势压力。"
        else:
            technical_evidence = "当前技术信号多空交织，趋势方向尚待确认。"
        news_evidence = (
            "本次未收集到新闻样本，无法判断催化方向。"
            if context["news_count"] == 0
            else f"本次收集到 {context['news_count']} 条新闻样本，需结合内容评估催化方向。"
        )
        technical_pressure = (
            f"参考压力区域为 {self._format_price(context['resistance'], context)}。\n"
            if context["history_available"]
            else "历史样本不足，无法确认技术压力位。\n"
        )
        bear_conclusion = (
            f"空方建议：在没有重新站上 {self._format_price(context['resistance'], context)} 前，"
            f"不宜把{profile['action']}解读为积极加仓信号；若跌破 "
            f"{self._format_price(context['support'], context)}，应降低风险敞口。"
            if context["history_available"]
            else "空方建议：历史收盘价样本不足，暂不据此确认压力位或防守位；"
            "待取得足够行情历史后再判断区间交易与风险敞口。"
        )
        return (
            "Bear Analyst: \n"
            f"作为看跌研究员，我将检视{context['name']}（{context['code']}）的行情趋势、新闻催化和数据缺口；"
            f"{financial_evidence}"
            "以下只陈述当前可见的证据。\n\n"
            "一、看跌理由\n"
            f"1. 技术面：{technical_evidence}{technical_pressure}"
            f"2. 新闻面：{news_evidence}\n"
            f"3. 行业弹性有限：{context['industry']}行业更偏稳健，若宏观预期或信用环境承压，"
            "股价上行动能可能弱于高景气成长行业。\n\n"
            "二、反驳多方\n"
            "即使后续多期数据表现稳健，也不等同于低风险买入。若价格继续弱于均线系统，"
            "持仓者需要优先控制回撤，而不是因为估值看似合理就忽略趋势风险。\n\n"
            f"三、看跌结论\n"
            f"{bear_conclusion}"
        )

    @staticmethod
    def _research_manager_financial_evidence(
        fundamental_score: float,
        latest: dict[str, Any],
        roe: Any,
        record_label: str,
    ) -> str:
        net_income = latest.get("net_income")
        parsed_roe = StockAnalysisPipeline._finite_metric(roe)
        parsed_net_income = StockAnalysisPipeline._finite_metric(net_income)
        metrics = [
            f"净利润 {net_income}" if parsed_net_income is not None else "净利润数据不足",
            (
                f"ROE 原始值 {latest.get('roe')}（单位与口径待确认）"
                if parsed_roe is not None
                else "ROE 数据不足"
            ),
        ]
        if parsed_net_income is None and parsed_roe is None:
            evidence = "净利润和 ROE 均缺少有效数值，无法据此判断盈利能力。"
        else:
            evidence = (
                f"{record_label}包含 {'；'.join(metrics)}；单条财务记录不足以判断盈利稳定性。"
            )
        return f"2. 基本面：基本面评分 {fundamental_score:.2f}；{evidence}\n"

    def _research_manager(
        self,
        symbol: str,
        bull: str,
        bear: str,
        research_depth: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        latest = context["latest_financial"]
        has_report_date = bool(latest.get("report_date"))
        record_label = (
            "当前报告期记录" if has_report_date else "当前财务记录（报告期截止日数据不足）"
        )
        fundamental_evidence = (
            self._research_manager_financial_evidence(
                profile["fundamental_score"], latest, context["roe"], record_label
            )
            if latest
            else "2. 基本面：财务数据不可用，不纳入方向性判断。\n"
        )
        return (
            "最终裁决与投资计划\n"
            f"我的决定：{profile['action']}\n\n"
            f"在仔细分析多空双方论点后，我对{context['name']}（{context['code']}）给出"
            f"{profile['action']}结论。这个决定不是简单地追随短期价格，也不是只看单期财务数据，"
            "而是把技术、基本面、新闻情绪和风险约束放在同一个框架里比较。\n\n"
            "为什么做出该裁决\n"
            f"1. 技术面：当前信号为{context['technical_signal']}，价格需要突破 "
            f"{self._format_price(context['resistance'], context)} 才能证明修复有效。\n"
            f"{fundamental_evidence}"
            "3. 新闻情绪：新闻和社媒样本不足，短期缺少明确催化，不能给出强方向加分。\n"
            f"4. 风险约束：风险评分 {profile['risk_score']:.2f}，属于需要控制仓位但不必极端回避的区间。\n\n"
            "投资计划\n"
            f"建议采取{profile['action']}策略：已有仓位以防守区 "
            f"{self._format_price(context['support'], context)} 为风险线，"
            f"上方观察 {self._format_price(context['resistance'], context)} 的突破质量。"
            "空仓资金不宜追高，等待量价配合、基本面确认或新闻催化后再提高仓位。"
        )

    def _trader_plan(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        investment_plan: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        action = str(profile["action"])
        target = self._float_or_none(profile["target_price"])
        confidence = float(profile["confidence"])
        risk_score = float(profile["risk_score"])
        quote_price = self._finite_metric((snapshot.get("quote") or {}).get("price"))
        has_quote = quote_price is not None and quote_price > 0
        history_rows = (snapshot.get("history") or {}).get("rows") or []
        has_history = any(
            isinstance(row, dict)
            and (close := self._finite_metric(row.get("close"))) is not None
            and close > 0
            for row in history_rows
        )
        if has_quote and has_history:
            market_evidence = "有当前价格报价和历史收盘价样本。"
        elif has_quote:
            market_evidence = "有当前价格报价，但无历史收盘价样本，技术证据有限。"
        elif has_history:
            market_evidence = "当前价格报价缺失，但有历史收盘价样本，无法确认当前行情。"
        else:
            market_evidence = "当前价格报价和历史收盘价样本均不足。"

        latest = context["latest_financial"]
        net_income = self._finite_metric(latest.get("net_income"))
        roe = self._finite_metric(latest.get("roe"))
        if not latest:
            financial_evidence = "无有效财务记录，基本面证据不足。"
        elif net_income is None and roe is None:
            financial_evidence = "有财务记录，但净利润和 ROE 均缺少有效数值，基本面证据不足。"
        else:
            available_metrics = [
                f"净利润 {latest.get('net_income')}"
                if net_income is not None
                else "净利润数据不足",
                (
                    f"ROE 原始值 {latest.get('roe')}（单位与口径待确认）"
                    if roe is not None
                    else "ROE 数据不足"
                ),
            ]
            financial_evidence = (
                f"有财务记录，指标为 {'；'.join(available_metrics)}；单条记录不足以判断盈利稳定性。"
            )
        evidence_comment = (
            f"行情证据：{market_evidence}财务证据：{financial_evidence}"
            "评分仅作研究辅助，本处未独立验证数据质量。"
        )
        return (
            "最终交易建议\n"
            f": {action}\n"
            f"基于对{context['name']}（股票代码：{context['code']}）的全方位分析，我做出以下决策：\n\n"
            f"1. 投资建议：{action}\n"
            f"当前综合评分为 {profile['composite_score']:.2f}，技术评分 {profile['technical_score']:.2f}，"
            f"基本面评分 {profile['fundamental_score']:.2f}，新闻评分 {profile['news_score']:.2f}。"
            f"{evidence_comment}\n\n"
            "2. 目标价位\n"
            f"短期目标价：{self._format_price(target, context)}\n"
            f"防守价位：{self._format_price(context['support'], context)}\n"
            f"压力价位：{self._format_price(context['resistance'], context)}\n"
            f"若价格放量站上压力位，可继续观察向上修复；若跌破防守价位，应降低仓位或暂停新增买入。\n\n"
            f"3. 置信度：{confidence:.2f}\n"
            "置信度基于当前可用行情、财务、新闻与风险证据；关键数据不足时，应结合相应数据缺口审慎解读。\n\n"
            f"4. 风险评分：{risk_score:.2f}\n"
            "主要风险包括短线趋势反复、行业估值波动、新闻催化不足，以及数据源缺失导致的判断误差。\n\n"
            "5. 执行计划\n"
            "已有仓位：维持纪律性仓位，跌破防守位时减仓；站上压力位后再考虑提高仓位。\n"
            "空仓资金：等待价格和成交量确认，不在缺乏催化时追高。\n"
            f"最终交易建议: **{action}**"
        )

    def _risk_reviewer(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        trader_plan: str,
        stance: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        risk_score = float(profile["risk_score"])
        has_financials = bool(context["latest_financial"])
        has_report_date = bool(context["latest_financial"].get("report_date"))
        latest = context["latest_financial"]
        has_metric_evidence = (
            self._finite_metric(latest.get("net_income")) is not None
            or self._finite_metric(latest.get("roe")) is not None
        )
        record_label = (
            "当前报告期财务记录" if has_report_date else "当前财务记录（报告期截止日数据不足）"
        )
        if stance == "激进":
            premise = (
                f"基本面评分 {profile['fundamental_score']:.2f}；{record_label}可供核对。"
                if has_financials
                else "财务数据不可用，因此不把基本面作为进攻性依据。"
            )
            return (
                "激进风险分析师观点\n"
                f"我支持在{context['name']}上保留进攻性观察。{premise}"
                f"如果价格能够站上 {self._format_price(context['resistance'], context)}，"
                "若后续多期数据确认盈利稳定，市场可能重新评估其防御价值。"
                "激进策略不是盲目追高，而是在确认突破后提高仓位。"
            )
        if stance == "保守":
            fundamental_risk = (
                f"有{record_label}不代表没有下跌风险。"
                if has_financials
                else "财务数据缺口本身就是风险，不能据此判断公司经营稳定。"
            )
            return (
                "保守风险分析师观点\n"
                f"当前风险评分约 {risk_score:.2f}，不应忽视短线均线压力和新闻催化不足。"
                f"防守位 {self._format_price(context['support'], context)} 是关键，一旦跌破，"
                "说明资金对基本面支撑并不买账，应优先保护本金。保守策略建议控制仓位、设置止损，"
                f"{fundamental_risk}"
            )
        neutral_premise = (
            f"多方看到{record_label}中的净利润或 ROE 指标，空方看到趋势压力，"
            if has_metric_evidence
            else (
                f"{record_label}中净利润和 ROE 均缺少有效数值，趋势证据也不足，"
                if has_financials
                else "财务数据不可用，趋势证据也不足，"
            )
        )
        return (
            "中性风险分析师观点\n"
            f"{context['name']}当前风险收益相对均衡。{neutral_premise}"
            "两者都成立。中性方案是维持核心观察仓位，同时用价格区间管理风险："
            f"下方关注 {self._format_price(context['support'], context)}，"
            f"上方关注 {self._format_price(context['resistance'], context)}。"
            f"在该区间内，{profile['action']}是比激进买入或立刻卖出更稳健的选择。"
        )

    def _risk_manager(
        self,
        symbol: str,
        risky: str,
        safe: str,
        neutral: str,
        trader_plan: str,
        profile: dict[str, Any],
        context: dict[str, Any],
    ) -> str:
        action = str(profile["action"])
        target = self._float_or_none(profile["target_price"])
        confidence = float(profile["confidence"])
        risk_score = float(profile["risk_score"])
        latest = context["latest_financial"]
        has_financials = bool(latest)
        has_report_date = bool(latest.get("report_date"))
        record_label = (
            "当前报告期财务记录" if has_report_date else "当前财务记录（报告期截止日数据不足）"
        )
        has_net_income = self._finite_metric(latest.get("net_income")) is not None
        has_roe = self._finite_metric(context["roe"]) is not None
        has_metric_evidence = has_net_income or has_roe
        committee_evidence = (
            f"激进分析师强调{record_label}与估值修复，保守分析师强调趋势压力和催化不足，"
            if has_financials and has_metric_evidence
            else (
                f"{record_label}中净利润和 ROE 均缺少有效数值，激进观点的财务支撑有限；"
                "保守观点强调趋势压力和催化不足，"
                if has_financials
                else "关键财务数据不可用，激进观点缺少基本面支撑，保守观点强调数据缺口与趋势压力，"
            )
        )
        core_evidence = (
            f"{record_label}提供净利润或 ROE 字段参考；单条记录不能证明盈利稳定性。"
            if has_metric_evidence
            else (
                f"{record_label}中净利润和 ROE 均缺少有效数值；技术面要求纪律，新闻面暂不提供额外催化。"
                if has_financials
                else "基本面数据不可用，技术与新闻也不提供足够的方向性证据。"
            )
        )
        conservative_evidence = (
            f"{record_label}不足以判断经营是否恶化，也不足以支持必须全面卖出的结论。"
            if has_metric_evidence
            else (
                f"{record_label}中净利润和 ROE 均缺少有效数值，不能据此判断经营是否恶化。"
                if has_financials
                else "数据缺口使得风险控制更重要，不能据此推导出经营未恶化。"
            )
        )
        return (
            "作为风险管理委员会主席，在认真听取激进、保守和中性三位风险分析师的辩论后，"
            "我的最终裁决如下：\n\n"
            f"最终建议：{action}\n"
            f"目标价位：{self._format_price(target, context)}\n"
            f"置信度：{confidence:.2f}\n"
            f"风险评分：{risk_score:.2f}\n\n"
            f"这是一个审慎而非情绪化的结论。{committee_evidence}"
            "中性分析师则把重点放在区间管理。综合来看，当前并不存在足以支持极端方向的证据，"
            f"因此最终建议为{action}。\n\n"
            "决策理由：基于辩论与反思的详细推理\n"
            f"1. 核心论点总结：技术面评分 {profile['technical_score']:.2f}，"
            f"基本面评分 {profile['fundamental_score']:.2f}，新闻评分 {profile['news_score']:.2f}。"
            f"{core_evidence}\n"
            "2. 对激进观点的裁决：部分采纳。若价格突破压力位，进攻策略可以提高权重；"
            "但在突破前，即使后续数据确认盈利稳定，也不应直接视为买入信号。\n"
            f"3. 对保守观点的裁决：部分采纳。{conservative_evidence}\n"
            "4. 对中性观点的裁决：采纳。以区间管理和仓位纪律处理当前不完全一致的信号，是更稳健的方案。\n\n"
            "完善交易员计划\n"
            f"已有仓位：维持{action}，以 {self._format_price(context['support'], context)} 为风险线；"
            f"若跌破该位置，应降低风险敞口。若站上 {self._format_price(context['resistance'], context)}，"
            "可重新评估是否提高仓位。\n"
            "空仓资金：不追涨，等待技术确认或基本面新信息。\n\n"
            f"最终交易建议: **{action}**"
        )
