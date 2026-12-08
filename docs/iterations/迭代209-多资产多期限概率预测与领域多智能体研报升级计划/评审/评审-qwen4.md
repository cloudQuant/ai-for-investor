# 迭代209 需求评审报告（评审-qwen4）

> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/`（README.md / PLAN.md / TODO.md）
> 评审基线：`dev` @ `fb9ea90af`（与计划声明基线一致，已核对 `git log`）
> 评审日期：2026-12-07
> 评审方式：**独立评审**。仅阅读迭代209计划文档与仓库源代码、配置、门禁脚本及迭代201计划（用于核对工程约束），未阅读任何其他评审报告。
> 评审人：qwen4（AI 独立评审）

---

## 0. 总体结论

**结论：方向正确、问题诊断基本属实，但方案存在多处统计口径缺陷、与既有治理契约的冲突、以及关键范围缺口；建议「有条件通过」——P0 可按修订意见启动，P1/P2 必须先完成本报告 B 类（阻塞级）问题的方案修订再进入开发。**

三句话概括：

1. **P0 的各项问题断言全部经代码核实属实**（Provider 能力枚举错位、PIT 时间戳自锁、cost_snapshot 缺失、ECE 公式错误、股票双 Sigmoid 不归一与硬编码评分、LLM 研报悬空与预算护栏空转、前端持仓上下文必现报错与模型卡空绑定），修复价值高、优先级排序正确。但 P0 的修复清单**低估了实际缺口**（详见 A 类），照单执行后部分资产仍会被质量门控拒绝。
2. **P1/P2 的雄心与工程/统计现实之间有实质落差**：6 期限 × 多头部 × 多资产的样本量放大、既有 T2 晋级门禁与长周期样本量的根本矛盾、`citation_verifier` 现状远弱于计划承诺、受限辖区下影子评估链路断裂等问题在计划中**没有解法**，属于必须先改方案的阻塞项。
3. 计划的量化门禁引用有错误（大文件上限 600 行 vs 实际门禁 1000 行 + 存量棘轮），验证命令硬编码本机路径，i18n 门禁覆盖范围与承诺不符——这些会直接导致执行期返工。

统计概览（本次评审提出意见共 **42 项**）：

| 级别 | 数量 | 定义 |
|---|---|---|
| A（高优先级，P0 范围/正确性缺口） | 9 | 不阻塞立项，但按现计划执行会交付不完整或修不干净 |
| B（阻塞级，P1/P2 方案缺陷） | 12 | 必须先修订方案，否则大概率做出统计上无效或治理上违规的功能 |
| C（中优先级，设计模糊/契约冲突） | 13 | 需在对应 WP 开工前澄清并写入 PLAN |
| D（低优先级，工程规范/文档） | 8 | 执行期修正即可 |

---

## 1. 评审范围与证据方法

- **通读**：迭代209 README/PLAN/TODO 全文。
- **代码核对**（均为只读）：`asset_research` 全部核心模块（providers/akshare.py、plugins/base.py、plugins/asset_quality_checks.py、calendar.py、evaluation.py、outcomes.py、outcome_scheduler.py、orchestrator.py、llm_report_generator.py、llm_guardrails.py、llm_provider.py、citation_verifier.py、reports.py、decision.py、promotion.py、compliance.py、schedule_policy.py、task_runner.py、stock_compat.py、stock_dual_write.py、redaction.py）、`stock_signal/decision_policy.py`、`stock_analysis/pipeline.py`、`stock_analysis/analysis_engine.py`、`stock_analysis/signal.py`、`research/statistics.py`、`asset_spec_service.py`、`settings/asset_research.py`、前端 `AssetAnalysisPage.vue`、`ModelCardPanel.vue`、`api/assetResearch.ts`、i18n registry 与 locale 文件、`config/ai_research_profiles.yaml`、`pyproject.toml`/`requirements.txt`、`scripts/ci/large_file_ratchet.py` 及其 baseline、`scripts/dev/check_i18n_coverage.py`、`data_fetch/providers/binance_vision.py`。
- **数值复现**：对 ECE 错误公式、股票概率不归一、τ_h 口径、FX 日历映射、长周期有效样本量、多智能体 Token 预算、outcome 行数放大做了程序化计算验证（见附录 A，全部数字由脚本产出）。
- 未运行测试套件、未启动服务；本报告所有代码行为断言均以文件行号为证。

---

## 2. 事实核查：计划断言 vs 代码现状

| # | 计划断言（出处） | 核查结果 | 证据 |
|---|---|---|---|
| V1 | Fund/Fx/Option/Crypto Provider capability 枚举与质量门控不对齐 → 100% 硬拒绝（README §1、WP01） | **属实**。fund 声明 `["nav","benchmark","etf_quote"]` vs 要求 `{official_nav,benchmark}`；fx 声明 `["spot","reference_rate","history"]` vs 要求 `{price,calendar,price_convention}`；option 声明 `["spot","contract_list","greeks_approximate"]` vs 要求 `{price,option_chain,contract_terms}`；crypto 声明 `["spot","venue_orderbook"]` vs 要求 `{price,venue}`。四类全部命中 `_missing_capability_reason` 硬拒绝 | `providers/akshare.py:887,1008,1126,1219`；`plugins/base.py:586-595,649-657` |
| V2 | 期权/数字货币采集器 `observed_at` 用 `datetime.now()` 覆盖，微秒级晚于 cutoff 清空全部观测（WP01.3） | **属实**。`_option_quote` 与 `_okx_quote` 均 `observed_at = datetime.now(timezone.utc)`；`_build_observations.add` 对 `observed_at > cutoff_at` 直接丢弃。cutoff 在 collect 前确定，采集耗时必然使 now > cutoff → 观测全空 | `providers/akshare.py:1152,1248,184-185` |
| V3 | 缺失 `cost_snapshot` → 到期评估 `COMMON.OUTCOME_COST_SNAPSHOT_MISSING`（WP01.4） | **属实**。六个 AkShare Provider 均不产出 `cost_snapshot` 字段；`_frozen_cost_snapshot` 对缺失返回 `{}`；`_explicit_cost_rate` 返回 None → UNSCORABLE | `orchestrator.py:2194-2227`；`outcomes.py:409-414,485-490,900-909` |
| V4 | `evaluation.py` ECE 数学错误（WP02.1） | **属实且比计划描述更严重**：只统计真实类概率、acc 恒为 1.0、外层多除一次 N、再对非空箱取 mean。数值复现：完美校准（p=0.7, acc=0.7）算出 ECE≈0.2305（标准公式实测 0.022）；严重过自信（p=0.9, acc=0.5）算出 ≈0.248（标准公式实测 0.366）；均匀校准预测算出 0.667（应为 0）——**该公式不仅数值错，方向也失真，会把校准好的模型判差、把过自信模型判好** | `evaluation.py:249-267`；附录 A.1 |
| V5 | 股票双 Sigmoid 概率和 >1（WP02.2） | **属实**。trend=0、risk=0.3 时 buy=sell=0.5、watch=1.0，三者和=2.0；trend=+0.5 时和=1.412。`watch = 1-|buy-sell|` 与归一化无任何数学关系 | `stock_signal/decision_policy.py:99-101`；附录 A.2 |
| V6 | `pipeline.py` 写死 `60.0/0.0` 评分（WP02.2） | **属实**。`fundamental_score = 60.0 if financial_records else 0.0`，`news_score` 同理 | `stock_analysis/pipeline.py:1027-1029` |
| V7 | `StockSignalExtractor` 正则提取随机金额（WP02.3） | **属实但需修正表述**：兜底正则 `[¥￥$](\d+...)` 与 `(\d+...)\s*(?:元|美元|港元)` 会匹配文本中任意金额。但 `analysis_engine.py:211-220` 已有权威优先逻辑——`structured_signal_decision` 存在时 LLM 提取仅是 fallback。真实风险是**降级路径**下目标价与顶部决策卡冲突，而非主路径 | `stock_analysis/signal.py:66-80`；`analysis_engine.py:211-220` |
| V8 | `llm_report_generator` 未被编排器调用（WP03.1） | **属实**。`orchestrator.py` 中无任何 `generate_llm_report_sections` 引用；全仓只有测试引用该模块 | grep 全仓验证；`llm_report_generator.py:44` |
| V9 | `check_token_budget` 硬编码 `used_tokens=0`（WP03.2） | **属实**。且 `check_cost_budget` 在生产代码中零调用；token 预估 `len(prompt)//4` 对 CJK 严重低估；调用后按预估值而非响应实测记账 | `llm_report_generator.py:59-66,83-88` |
| V10 | 前端非 UNKNOWN 持仓必现 `POSITION_CONTEXT_INVALID`（WP03.3） | **属实**。`submitAnalysis` 只传 `position_context` 不传 `position_context_snapshot_id`；后端 `snapshot_id is None and requested != "UNKNOWN"` 即抛错。且前端 `assetResearch.ts` **根本没有** `createPositionContext` 方法——计划引用的这个 API 函数当前不存在，需新增 | `AssetAnalysisPage.vue:1040-1047`；`orchestrator.py:2870-2873`；`api/assetResearch.ts:232-320` |
| V11 | `:model-card="null"` 硬编码（WP03.3） | **属实**，但见 A6：现有模型卡查询接口是 admin-only，普通用户接不上 | `AssetAnalysisPage.vue:300`；`api/asset_research.py:571-579` |
| V12 | 期货 Provider 仅查中金所（WP01.2） | **属实**。`futures_contract_info_cffex` + `_PRODUCT_NAMES` 仅 IF/IH/IC/IM/TS/TF/T/TL；行情用的 `futures_zh_daily_sina` 虽可查商品期货，但合约规则/日历全按 CFFEX 冻结 | `providers/akshare.py:366-375,402-421` |
| V13 | 纯碱 `sa` 提示词误写"按股票资产处理"（WP01.2） | **属实**。`config/ai_research_profiles.yaml:433`。注意该文件是 AI 策略生成 profile，不是 asset_research 的 prompt 源，修复位置对但影响面与研报无关 | `config/ai_research_profiles.yaml:405-457` |
| V14 | 股票 13 阶段全串行、忽略模块与语种（README §1） | **属实**。`for stage in _STAGES` 串行 await；`selected_modules`/`research_depth` 只拼进 prompt 文本，不裁剪阶段；引擎无 locale 参数 | `analysis_engine.py:37-125,183-209,358-400` |
| V15 | 多资产报告 10 余章节重复占位模板（README §1） | **属实**。除 `public_decision`/`source_quality` 外全部章节共用同一段 `standard_text` | `reports.py:168-188` |
| V16 | `purgedcv.WalkForwardSplit` 可复用（WP10） | **属实**。已是运行时依赖（`pyproject.toml:39`），`evaluation.py:18` 已 import，接口含 `purge_horizon`/`embargo` | `evaluation.py:107-115` |
| V17 | 复用生态公开行情能力（WP08） | **部分属实**。`data_fetch/providers/binance_vision.py` 已有含 archive 批量回填的 Binance 公共客户端（含大陆网络可达性说明）；但 OKX 侧现走 akshare 单 ticker 接口，Coinbase 无现成客户端；多场所深度/funding/OI 均需新建 | `binance_vision.py:1-60`；`providers/akshare.py:1188-1252` |

**核查小结**：17 项断言中 14 项完全属实、3 项需修正表述（V7 主路径已有权威优先、V11 接口权限缺口、V17 生态复用仅部分成立）。计划的代码审计质量总体扎实，这是本评审给出"有条件通过"而非"退回"的基础。

---

## 3. A 类意见：P0 范围与正确性缺口（高优先级，9 项）

### A1.（WP01）能力枚举对齐只是第一层门，字段级质量缺口才是大头——照单修完 fund/fx/option/crypto 仍会被拒

计划把"100% 硬拒绝"归因于 capability 枚举命名不一致，这只对了一小半。逐资产核对 `asset_quality_checks.py` 的**字段级硬拒绝**清单后发现，即使枚举全部对齐：

- **fund**：`check_fund_quality` 硬要求 `fund.official_nav`（Provider 只给 `nav`，字段名不同）、`fee_schedule`（Provider 只给 `management_fee`/`custodian_fee` 两个散值）、`holdings_as_of`（Provider 完全不采集持仓）。三个字段缺失 → `FUND.OFFICIAL_NAV_MISSING` + `FUND.FEE_SCHEDULE_MISSING` + `FUND.HOLDINGS_AS_OF_MISSING`，且均不在 degradable 白名单 → 仍 REJECTED。（`asset_quality_checks.py:143-201`；`akshare.py:851-885`；`base.py:338-343`）
- **fx**：除枚举外还硬缺 `snapshot.bid/ask`（`forex_spot_em` 的 quote 不含双边价，bid/ask 被放进 `fx` 子对象而质量检查读的是顶层 `quote`）、`fx.price_convention`、`fx.completed_bar`——计划已列出这三项，但**没有列出 `calendar` 缺失**：FX Provider 的 `raw_fields` 根本没有 `calendar` 键，session 类 horizon 将全部 `COMMON.CALENDAR_UNAVAILABLE`（见 A3）。
- **option**：质量门要求 `option.contract_terms`、`chain`（列表）、`chain_quality_policy`、`cost_snapshot`、`underlying_quote_at`、`quote.quote_at` 等**结构化对象**（`asset_quality_checks.py:330-418`），当前 Provider 一个都不产出（只有平铺的 strike/expiry 等散字段，`akshare.py:1087-1112`）。这不是"补几个字段"而是**期权链采集与定价输入的整包新建**，工作量与 WP01 的"对齐枚举"描述严重不匹配。
- **crypto**：`venue_verified`、`depth_1pct` 字段缺失 → `CRYPTO.VENUE_UNVERIFIED` + `CRYPTO.DEPTH_INSUFFICIENT` 硬拒绝。`venue_verified` 需要真实的场所核验流程支撑，不能简单写 `True` 糊弄门禁——否则就是自己拆自己的防幻觉护栏。

**建议**：WP01 的任务描述从"对齐枚举"升级为"按 `asset_quality_checks.py` 逐资产出具**字段级差距矩阵**（required 字段 × Provider 现状 × 补齐方式 × 无法补齐时的降级理由码）"，并把 option 链采集单列为独立子任务估工。IT209-01 的验收标准应写成"六类资产各至少 1 个真实标的通过质量门控达到 ELIGIBLE 或**有明确理由的 DEGRADED**"，而不是"枚举一致"。

### A2.（WP01）`_now_utc().date()` 当日门与 FX 交易时段窗是计划未识别的另外两把"自锁"

- 债券的 `_quote` 有 `if cutoff.date() != _now_utc().date(): return {}, None`（`akshare.py:662`）——**任何历史 cutoff 回放都拿不到报价**，直接掐死 P2 要做的历史回填与 Walk-Forward 训练数据采集（基金 `_quote` 走 `trade_date <= cutoff.date()` 的历史兼容路径，无此门，`akshare.py:920-921`）。计划 WP01.3 只提 `observed_at` 覆盖问题，没提这个当日门。
- FX Provider 定义了 `_MARKET_HOURS_UTC = (21:05–04:55)`（`akshare.py:944-946`）但代码中未见使用；且 `forex_spot_em` 是实时快照，`observed_at = cutoff` 的写法（`akshare.py:1040`）等于**把"现在采到的价"伪造为"cutoff 时刻的价"**——对历史 cutoff 这是引入前视偏差，比自锁更危险。修复方向应是：历史 cutoff 一律走历史 K 线收盘，实时快照只允许服务当日 cutoff。

**建议**：WP01.3 增补两条：删除/改造当日门；禁止用 cutoff 冒充实时快照观测时点。防穿越测试（§6.3）应加入"历史 cutoff 回放不得混入实时报价"的用例。

### A3.（WP01↔WP04 依赖倒置）FX/option/crypto 无日历、无历史，`standard`  horizon 的到期评估在 P0 后仍然全瘫

- FX/option/crypto 三个 Provider 的 `raw_fields` 均无 `calendar` 键，option/crypto 甚至连 `history_rows=[]`（`akshare.py:1124,1217`）。
- `resolve_horizon_maturity` 对 session 类产品**只认冻结源日历**，缺日历 → `COMMON.CALENDAR_UNAVAILABLE`，outcome 永远 PENDING（`calendar.py:68-90`）。crypto 虽走 `CALENDAR_DAY` 可解析到期，但到期评估时重新采集的 observed snapshot 若 quality 被拒（A1），一样评不动。
- 也就是说：**P0 宣称"打通 AssetOutcomeEvaluator 到期自动计分"（IT209-02），但在 WP04 的日历映射落地前，FX/option 的 outcome 依旧不可判定；crypto/fund/option 因无历史序列，连特征都算不出**（`compute_features` 依赖 closes）。

**建议**：要么把"FX 营业日历 + option/crypto/fund 历史序列采集"从 WP04/WP08 前移进 P0，要么把 IT209-02 的验收范围明确缩窄为"bond/futures 两类先行打通"，并在 TODO 里显式标注 FX/option/crypto 的 outcome 打通依赖 IT209-06。当前 TODO 的依赖图没有体现这条跨 Phase 依赖，属于排期陷阱。

### A4.（WP02）ECE 修复方案本身有歧义，且现有测试断言过弱，修完可能继续错

- PLAN WP02.1 写"预测主类（或全类 one-vs-rest）"两种口径二选一未定。top-label ECE 与 one-vs-rest ECE 数值不同、与 BSS 的可比性也不同；`EvaluationSample` 是多分类结构（labels/probabilities 元组），**必须钉死一种口径并写入 `target_spec_version` 级别的版本化契约**，否则不同 head 的 ECE 不可比。
- 分箱边界 `min(9, int(p*10))` 对 p=1.0 落第 10 箱没问题，但修复时若改用 `np.histogram` 需注意右闭边界一致性；等宽 10 箱对 365d 长周期的小样本（见 B2）会出现空箱噪声，建议同时报告样本数加权与箱数自适应策略。
- 现有单测只有 `assert result.expected_calibration_error >= 0`（`tests/asset_research/test_evaluation.py:67`）——**任何非负错误实现都能通过**。IT209-03 必须补充"完美校准→ECE≈0、已知过自信→ECE≈理论值"的解析解用例（附录 A.1 给出了可直接使用的期望值）。
- 另注意：`_baseline_brier` 只对 `labels[0]` 计 one-hot（`evaluation.py:231-233`），多分类下这不是标准多分类 Brier 基线；若 WP02 重写 ECE 而不动它，BSS 的分母仍是偏的。**建议一并纳入 WP02 修复范围**。

### A5.（WP02）股票概率归一改 Softmax 不能只是"数学归一"，会静默改变信号行为

`decision_policy.py` 的阈值语义（buy≥0.62 且 risk≤0.65 → BUY 等）是在**当前未归一的双 Sigmoid 分布**上调出来的。直接换 Softmax/有序 Logit 后概率量纲整体变化，0.62/0.78 等阈值若不重标定，BUY/SELL 触发率会漂移，历史 `stock_signal` 回放对比全部失真。且 `SignalPolicy.decision_policy_version="baseline-v1"`、`policy_snapshot()` 会冻结进每条信号——**改映射必须升版本号**，否则违反本仓库"版本化影子基线"的治理原则（`stock_compat.py`/`stock_reconciliation.py` 的对账都依赖版本区分）。

**建议**：IT209-03 增加三条验收：(1) `decision_policy_version` 升级并在 `policy_snapshot` 中记录映射函数标识；(2) 新旧版本在固定夹具集上的动作分布对比报告；(3) `watch_probability` 语义重新定义（当前 `1-|buy-sell|` 与"震荡"无概率语义关联，Softmax 三分类需要明确 WATCH logit 的特征来源）。同时注意 `SignalDecision` 在 quality 不合格分支返回 `watch=1.0, buy/sell=None`——归一化不变量测试要覆盖 None 分支的口径。

### A6.（WP03）"接入真实模型卡查询接口"缺权限设计：现有接口是 admin-only

`GET /asset-research/admin/model-cards/{registry_id}` 由 `require_data_admin_user` 守卫（`api/asset_research.py:571-579`）。普通投研用户前端要展示模型卡，**必须新增用户级只读投影接口**（按 canonical_id + horizon 查询已发布 scope 的公开模型卡字段），否则 IT209-05 只能靠给普通用户开 admin 权限收场——这是权限模型倒退。另外前端 `assetResearch.ts` 当前既无 `createPositionContext` 也无模型卡方法，两者都要新增 API 封装；WP03 的文件清单应补 `src/frontend/src/api/assetResearch.ts`。

**建议**：WP03.3 明确新增 `GET /asset-research/model-cards?canonical_id=...&horizon_code=...`（用户级、只读、仅返回 `public_payload()` 白名单字段，复用 `model_cards.py:52` 的投影），并把持仓上下文创建的幂等键、过期时间、identity_version 匹配规则写进前端交互契约（后端 `_validate_position_context` 校验 `identity_version`，前端在标的确认后必须用同一版本创建快照，否则照样 INVALID）。

### A7.（WP03）预算护栏绑定 AICallLog 需要明确"哪个口径的累计"，且要防并发穿透

- `AICallLog` 按 `user_id`/`service_name` 记账（`analysis_engine.py:301-357`），而 `LlmBudgetLimits` 是**进程级全局**日/月预算。绑定查询必须钉死聚合口径：asset_research 的预算是"全服务合计"还是"按用户"？若按全服务合计，SQL 聚合要含 `service_name='asset_research'` 过滤与失败调用是否计入的规则（失败调用也消耗 token）。
- 检查-调用-核销之间存在竞态：两个并发任务同时读到 remaining=10k、各自请求 8k 都会放行。当前 `check_token_budget` 是纯函数，无预留机制。**建议**：预算检查改为"原子预留 + 响应后多退少补"（DB 行级锁或 Redis 原子扣减），至少要在 PLAN 中写明接受何种超支上界（如 per_task 上限 × 并发数）。
- Token 预估 `len(prompt)//4` 对中文 prompt 低估约 2-3 倍，WP03 已提 CJK 权重预估，但**响应后核销必须用 provider 返回的 usage**（`ChatCompletionResponse.prompt_tokens/completion_tokens` 已有管道），并把 `record_asset_research_llm_tokens` 从"预估记账"改为"实测记账"，否则 Prometheus 成本指标与 AICallLog 永远对不上。

### A8.（WP02/WP03 边界）"四级降级"的触发面与现有错误映射不一致

PLAN 说"超时/限流/超预算/引用校验不通过"四级回退，但 `llm_report_generator._fallback_reason` 只识别 429/TIMEOUT，其余归 MODEL_UNAVAILABLE；`llm_guardrails.fallback_reason_for_error` 靠**字符串匹配异常消息**分类（`llm_guardrails.py:92-100`），provider 异常文案一变分类就漂移。且 `REPORT_CITATION_INVALID` 在 generator 里记的是 `OUTPUT_INVALID`。WP05 引入 15 次左右的多智能体调用后（见 B7），这套脆弱映射会放大成监控噪声。

**建议**：定义结构化异常类型（TimeoutError/RateLimitError/BudgetError/CitationError 四类枚举），错误码进 metrics label；字符串匹配只作最后兜底。同时明确"部分 Wave 失败"的降级粒度——是整个研报回退确定性模板，还是仅该 Agent 标记 DEGRADED（WP05 说 Wave1 可 DEGRADED 跳过，但 Wave3/4 失败怎么办没写）。

### A9.（WP01）商品期货扩展的隐性成本：规则、日历、身份主数据三件套都要动

`AkShareFuturesProvider` 的合约乘数/保证金来自 `futures_rule` + CFFEX 合约表；扩展到 SHFE/DCE/CZCE/INE/GFEX 需要：各所合约参数接口（akshare 接口名、字段、稳定性各不相同）、按交易所路由的 `calendar_id`（当前硬编码 `"CFFEX"`，`akshare.py:420`）、`master_data`/`asset_spec_service` 的品种主数据（`_FUTURES_DEFAULTS` 目前仅 RB/SC/SA/T 四个品种，`asset_spec_service.py:18-90`，五所全覆盖还差大量品种与合约级参数）。另外 `_calendar_sessions` 用新浪交易日历统一充当所有资产的日历（bond 用 `SSE_BOND`、fund 用 `SSE_FUND` 但数据源都是同一个 `tool_trade_date_hist_sina`），**银行间债券日历与交易所日历并不相同**——WP04 做 6 期限映射时若继续沿用这个近似，180d/365d 的 maturity 会系统性偏移。

**建议**：IT209-01 拆出"期货主数据与交易所日历"子任务；WP04 的 HorizonTermMapper 必须按 `calendar_id` 声明真实日历来源与近似误差，禁止静默复用股票日历充当债券/基金日历。

---

## 4. B 类意见：P1/P2 阻塞级方案缺陷（12 项）

### B1.（WP04×治理契约）6 期限概率与既有 T2 晋级门禁根本冲突——365d 期限在可预见时间内不可能合法晋级，计划未给出双轨制度设计

现有发布治理是硬性的：`apply_publication_gate` 中**未晋级模型一律 `prediction_heads=[]`、confidence=None、RESEARCH_ONLY**（`decision.py:199-200,55-68`）；晋级要求 `sample_count≥200`、`unique_evaluation_days≥60`、`market_regime_count≥3`、crypto 前向影子 ≥90 天、BSS>0、净效用 CI 下界≥0、五方审批（`promotion.py:90-148`）。

而 365d 期限**每天只能成熟 1 个样本**：200 个到期样本需要 365 天首个样本成熟期 + 199 天连续影子 ≈ **564 天**；`unique_evaluation_days≥60` 对 365d 需要 ≈424 天。180d 也要 ≈379 天（附录 A.7）。P2 想用历史回填 Walk-Forward 凑样本，但 `forward_shadow_days` 是**前向**影子天数，回填不能替代。

这意味着：**按现有门禁，本迭代交付的 90d/180d/365d 概率永远只能以 RESEARCH_ONLY + 空头寸的形态存在**——而 WP04 的 `HorizonForecastPoint` 又要求输出完整概率与分位数。两者的相容路径计划完全没写：

- 是把 6 期限概率定义为"研究视图数据"绕过 prediction_heads 治理（那 citation_verifier 的 candidate-only 字段封锁、`_CANDIDATE_ONLY_KEYS` 里的 `probabilities` 键怎么办）？
- 还是为长周期设立独立的 `RESEARCH_TIER` 晋级制度（降低样本门槛但强制宽区间+显著性披露）？
- 还是修改 promotion 门禁按 horizon 分层（这动的是迭代192建立的治理地基，需要单独的治理决策记录）？

**这是本评审认为最大的单点方案缺口。** 建议 P1 开工前新增一节"多期限发布治理制度"，明确每个 horizon 的晋级证据标准、未晋级时的公开形态、与 `citation_verifier`/`redaction`/导出链路的一致性，并走 `.github/governance/decisions/` 决策记录流程。

### B2.（WP10）长周期"跨币种池化 + 单币种权重≤25%"不足以支撑统计显著性主张，N_eff 核算方法缺失

计划自己承认单币种 4 年只有 4~8 个独立 180d/365d 周期（核实：1500 天 ÷ 365 ≈ 4 个非重叠周期，÷180 ≈ 8 个，附录 A.3），但给出的解法在数量级上不成立：

- 加密资产横截面相关性极高（BTC Beta 普遍 0.7+）。按 10 币种池化、组内相关 ρ=0.6 的保守假设，180d 名义 80 样本的 **N_eff≈15**，365d 名义 40 样本 **N_eff≈14**（附录 A.3）。用 14 个有效样本去声称"击败双基准、BSS>0 统计显著"，置信区间会宽到无法拒绝任何零假设。
- "单币种样本权重上限≤25%"与现有 POOLED 门禁 `max_instrument_share≤0.40`（`promotion.py:123-127`）口径不一致——计划比现有门禁更严但没有说明是替换还是叠加，也没定义"权重"是样本数占比还是损失贡献占比。
- WP10 说"Block Bootstrap 置信区间"，但**块长必须 ≥ 标签重叠跨度**（365d 标签块长至少 365 天），1500 天历史只切得出 4 个块——块自助法本身失效。现有 `EvaluationResult.block_length_covers_max_overlap` 字段正是为此设的审计位，计划没有说明如何满足。
- `embargo = max(1d, 0.05*H)` 对 365d 是 18 天，方向正确；但 purge 用 `f"{h}D"` 自然日而股票标签按交易日，**purge 跨度必须按标签的实际 evaluation_time 计算**，`purgedcv` 接口支持传 evaluation_times（`evaluation.py:104-114`），WP10 应明确用真实到期时点而非近似自然日。

**建议**：(1) WP10 增加 N_eff 的显式定义与计算方法（如按 BTC 残差化后的有效自由度，或 Kish 设计效应），并把 N_eff 与置信区间宽度写入模型卡强制字段；(2) 长周期显著性主张降级为"方向性证据 + 情景参考"，验收标准改为"如实披露 N_eff 与不确定性"而非"BSS>0"；(3) 明确 90d/180d/365d 的 pooled scope 与现有 0.40 上限的关系；(4) 双基准挑战中 Climatology 基线的频率估计同样受小样本制约，需用池化先验并披露。

### B3.（WP09）"波动率缩放分位数回归"的还原公式有量纲错误风险，且 HAR-RV+GJR-GARCH 双模型叠加缺乏依赖与验证设计

- 公式 $\hat{P}^{(q)} = P_t \exp(\hat{\sigma}_{t,h} \hat{z}^{(q)})$ 成立的前提是 $\hat{\sigma}_{t,h}$ 是 **h 期累计对数收益波动率**（即 $\sigma_{1d}\sqrt{h}$ 口径），而 HAR-RV 原生输出是**日频**波动率预测，GJR-GARCH 的 h 期聚合需要逐期迭代期望。PLAN 未写明 $\hat{\sigma}_{t,h}$ 的聚合口径与年化换算（`expected_volatility_annualized` 字段又要求年化值），三处口径（日频/累计/年化）极易在实现中混用——**这是会直接产出错误价格区间的量纲级风险**，必须在 PLAN 中钉死公式链。
- 对数收益分位数直接指数还原得到的是**对数收益分位数对应的价格**，由于 exp 单调这没问题；但"扣费净收益"的 τ_h 定义在**净收益**上（§2），分位数头拟合的却是**毛对数收益** y——概率头与分位数头的收益口径不一致，会出现"P(up)=0.6 但 P50 < 现价"的表观矛盾。需要明确分位数是否也扣费，或在前端注明两者口径差。
- 依赖现实：`arch`（GARCH）、`statsmodels`（分位数回归）、`lightgbm`、`scikit-learn` **均不在** `pyproject.toml`/`requirements.txt`（已核对）。numpy 被 backtrader fork 钉在 1.26.4（`pyproject.toml:74-79`），新增科学计算栈必须兼容 numpy<2 且过 `check_deps_sync.py`/`pip-audit` 门禁。WP09 没有任何依赖引入清单与体积/许可证评估（LightGBM 是 MIT 但需编译轮子；本仓库有 LICENSE-REVIEW 流程）。
- "Stacking 集成"在 N_eff≈15 的长周期上做两层模型堆叠，过拟合风险比单模型更高，与 WP10 的小样本治理自相矛盾。**建议长周期头退化为正则化线性/先验收缩模型，把 GBDT Stacking 限制在 1d/7d/30d。**

### B4.（WP05×citation_verifier）"字段级 evidence_id 校验、100% 拦截数值篡改"与现有实现差距是重写级，且公开 payload 白名单机制存在自引用漏洞

现有 `verify_section_citations` 只校验"section 是否携带已知 evidence_id"，**完全不校验正文数值与证据字段的一致性**（`citation_verifier.py:37-67`）。更严重的是 `verify_public_payload` 的 `_allowed_evidence_from_payload` **从 payload 自身的 sections 里收集 allowed 集合**（`citation_verifier.py:101-113`）——被校验对象自己定义合法证据集，伪造 section 携带伪造 evidence_id 可以自洽通过。这在单 LLM 生成时代尚可容忍（generator 用的是外部传入的 allowed 集），但 WP05 要把它当 15 个 Agent 输出的防篡改终审，**必须重写为：allowed 集合只来自服务端冻结的证据注册表（snapshot content_hash 派生），正文数值必须与 evidence 字段做机器可比对**。

PLAN §6.3 承诺"篡改概率数值或伪造 evidence_id 100% 拦截"，但要落地需要：(1) 数值陈述的结构化抽取契约（Agent 输出 JSON 化的 claim 列表而非自由文本，否则"数值一致性校验"退化为正则猜数字）；(2) 数值容差与单位换算规则（Decimal vs float、百分比 vs 小数）；(3) 校验失败的降级粒度。**这三项都是 WP05 的前置设计，当前 PLAN 一句话带过。** 建议把"citation_verifier v2 契约"单列为 IT209-10 的第一个子交付，并先写对抗测试夹具再写实现。

### B5.（WP05×合规）受限辖区"客观概率分布研究视图"与现有发布门的 `prediction_heads=[]` 清空逻辑冲突，且 CN 辖区 crypto 数据源合法性未论证

- `apply_publication_gate` 对 region_restricted 直接 `_safe_avoid`：清空 heads、confidence、market_view=INDETERMINATE（`decision.py:177-186,30-43`）。PLAN §1.3 说受限辖区保留"客观概率分布与波动率情景研究视图"——**概率数据在现有链路里根本没有存活通道**。要实现它必须新增一条"研究分布 payload"的独立 schema 与发布路径（不含 direction/recommendation 字段），并证明它不会被 `_CANDIDATE_ONLY_KEYS` 封锁（`probabilities` 正在黑名单里，`citation_verifier.py:16-23`）。这是 schema 级新增，不是前端换个视图那么简单。
- 更根本的：默认 CN 环境下，WP08 要接 OKX/Binance/Coinbase 公开行情做**面向境内用户的数字货币价格预测研报**。仓库现有合规设计刻意把 crypto 方向性结论在 CN 全禁（`compliance.py:9-11,44-54`），本计划却把 crypto 深度研报列为 P2 核心交付。**"客观概率分布"是否构成变相投资建议，需要合规评审先行**，且 `source_registry` 的 license/jurisdiction 审批（`_APPROVED_LICENSES`、`jurisdictions` 声明）对这三家交易所数据源如何过审，计划只字未提。建议 P2 立项前出具数据源合规矩阵（交易所 ToS 对再分发/衍生研究的限制、境内展示边界），否则 WP08-11 有整体返工风险。

### B6.（WP04×WP06）"每日 UTC 00:10 影子评估调度"与 outcome 到期机制存在语义混淆，6 期限滚动计分的容量与留存设计缺失

- `crypto-utc-daily-v1`（`schedule_policy.py:65`）是**预测生成**调度（cutoff 00:00），不是"影子评估"；到期计分由 `AssetResearchOutcomeRunner` 独立轮询（`outcome_scheduler.py:143-151`）。IT209-16 把两者混写为"每日 UTC 00:10 影子评估调度"，执行者会困惑到底建哪个。应拆成"每日 6 期限预测生成"与"到期 outcome 计分"两条验收。
- 容量放大：每预测 × 每资产 2~4 个 head × 6 期限 = **12~24 行 outcome**（附录 A.5）。50 个 crypto 标的每日影子 = 300 预测/日、900 outcome 行/日、**33 万行/年**（仅 crypto 单资产）。`AssetSignalOutcome` 是 append-only 且带 retention mixin，但 365d outcome 要 PENDING 一整年——**留存策略必须保证未到期记录不被清理**，`retention.py` 的到期规则是否覆盖这一点计划未验证。outcome evaluator 每 claim 一次只采一个 observed snapshot（`orchestrator.py:1646-1648`），同一预测 6 个期限在不同日期成熟会触发 6 次采集——对 AkShare 这类限频源，采集放大 6 倍的配额与断路器设计没写。
- 每日影子对同一标的连续预测的**重叠标签**会进入未来的训练/校准集，WP10 的 purge 逻辑必须作用于影子数据入库路径，而不只是离线训练脚本。

### B7.（WP05）多智能体成本与现有默认预算差一个数量级，快速/标准/深度三档没有独立预算契约

按 crypto 4+2+1+4 阵容、深度模式 2 轮反驳计 **≈15 次 LLM 调用/任务**；按每次 2k 输入+1k 输出估算 ≈45k tokens、$0.315/任务（附录 A.4）。现有默认 `per_task_tokens=30000`、`daily_tokens=100000`、`daily_cost_usd=1.0`（`settings/asset_research.py:196-230`）意味着：**深度模式单任务即超 per-task 上限，全天只够 2~3 个任务**。P1 要把这套引擎铺到 7 类资产 + 股票并轨，预算参数、并发上限、按研究深度的分档预算（快速≈7 次、标准≈9 次、深度≈15 次）都必须重新设计并写入 settings 与 PLAN。否则上线即全员 fallback，"多智能体研报"名存实亡。同时 `LlmBudgetLimits.validate` 的单调性约束（per_task≤daily≤monthly）在分档后要按最大档校验。

### B8.（WP04）`HorizonForecastPoint` 契约与现有 `PredictionHead`/`AssetSignalOutcome` 体系的关系未定义——是替换、包装还是并行第三套？

现有体系：`PredictionHead`（labels 是资产专属的 BULLISH/BEARISH、VOL_UP/VOL_DOWN、PROFIT/LOSS、LONG/SHORT、EVENT/NO_EVENT 等**异构标签**，`base.py:468-540`）→ `AssetSignalOutcome` 按 head 计分 → promotion 按 `signal_head+horizon_code` 作用域晋级。新契约 UP/FLAT/DOWN 是**统一三分类**，与现有 head 标签集不同构：

- option 的 `option.iv_direction`（VOL_UP/VOL_DOWN）与 `option.exact_contract_net_profit`（PROFIT/LOSS）如何映射到 UP/FLAT/DOWN？标的方向 ≠ 合约盈亏方向（买 PUT 时标的跌=合约赚），**直接映射会产出语义错误的"涨跌概率"**。
- bond 的 `bond.credit_event`（EVENT/NO_EVENT）与价格涨跌概率根本不是一个目标变量。
- `calibration_metrics` 内嵌在 `HorizonForecastPoint` 里，但现有校准证据在 `EvaluationResult`/模型卡侧按 scope 冻结——每个期限点携带的 ECE/BSS 是"该标的该期限历史到期样本"的实时统计还是"模型 scope 级"的冻结值？前者样本极少（单标的 365d 一年才 1 个样本）会剧烈抖动，后者需要明确 scope 匹配规则。

**建议**：WP04 增加"新旧契约映射表"：每资产每 head → UP/FLAT/DOWN 的可映射性判定（不可映射的保留原 head 并行展示，禁止强行三分类）；`HorizonForecastPoint` 增加 `head_code`/`target_definition` 溯源字段；`calibration_metrics` 明确数据来源与最小样本数门槛（样本不足时输出 None+ReasonCode 而非噪声值）。

### B9.（WP04）τ_h 中性带定义在 1d 与 7d+ 之间存在口径跳变，且"h"的自然日/交易日歧义会产出错误的 FLAT 概率

PLAN §2 表格：1d 用 $\max(c_{rt}, 0.25\sigma_{1d})$，7d+ 用 $\max(c_{rt}, 0.25\sigma_{1d}\sqrt{h})$。问题：

- **h 是什么日**？股票 7d 映射 5 个交易日，$\sqrt{h}$ 取 7 还是 5？按波动率时间聚合应取**交易日数**（5），取自然日 7 会把中性带放宽 18%（√7/√5≈1.18，附录 A.6），FLAT 概率系统性偏高、UP/DOWN 偏低——这会直接污染校准指标与历史可比性。
- 1d 行没有 √h 因子（h=1 时等价），但表格写法暗示两种不同公式，实现者容易在 1d 也乘 √(自然日1) 而在 7d 用交易日，口径不一致。
- $c_{rt}$（双边成本）对 365d 是 20bps 量级、$0.25\sigma_{1d}\sqrt{252}$ 是 8% 量级（σ_1d=2% 时，附录 A.6），成本项在长周期完全失效——这没问题，但应写明"长周期中性带由波动率主导"的设计意图，避免执行者误以为成本项始终有效。
- 现有 `_signal_threshold` 是**固定常数**（crypto 0.025、fx 0.010 等，`base.py:1267-1275`），与新的波动率自适应 τ_h 是两套阈值。影子基线 v3 与旧 outcome 的 target_definition 不兼容，**必须升 `target_spec_version` 并保留旧版本计分路径**，否则历史 outcome 全部无法与新预测对比。PLAN 未提版本迁移。

### B10.（WP04）FX 日历映射表数值有误，且"24×5 NY 17:00 Cut"的期限语义与现有 FX_SESSION 体系未对齐

按 24×5 折算：30 自然日≈21.4 个营业日（计划写 22）、90≈64.3（计划 65）、180≈128.6（计划 130）、365≈260.7（计划 260）（附录 A.6）。计划的 22/65/130 像是"向上取整再加节假日余量"，但**没有说明取整规则与节假日处理**——FX 营业日还受圣诞、元旦等全球假日影响，固定映射表在跨年时会错 1~3 天。更关键的是：现有 `resolve_horizon_maturity` 对 FX_SESSION **只认冻结源日历**，而 FX Provider 根本不产日历（A3）。WP04 的映射表若实现为"查表定 maturity"就违反了 calendar.py 的"不得从 weekday 推断会话"的防前视原则（`calendar.py:1-8,36-44`）；若实现为"查表定 count、仍走源日历"，则必须先有 FX 日历数据源。**两条路都要求先补 FX 日历采集，计划没有这个任务。**

### B11.（WP08）"≥1500 天 1h/4h 历史 + 多场所深度"的数据可得性与 PIT 保真被高估

- 1d K 线 1500 天：Binance vision archive 可得（`binance_vision.py` 已支持），OKX 公开 K 线接口历史上限约 1440 根/请求且深历史有限，Coinbase 需分页回填——**三个场所的"对齐 1500 天"不现实**，跨所复合参考价在长历史段会退化为单所价。计划应明确"复合价仅近端可用，长历史训练用单所主价+场所偏差特征"。
- **历史订单簿深度不可得**：±1% 深度、bid/ask 是实时快照量，交易所不提供历史 L2 回放（公开渠道）。WP09 把"盘口买卖失衡、1% 深度"列为 1d/7d 特征，意味着这些特征**只能从今天开始积累**，训练集里不存在——模型上线初期这些特征全缺失，与 WP08"缺失保持 None"原则叠加后，短周期模型实际可用特征远少于设计。计划应给出特征可得性时间线（哪些特征需要 N 天冷启动）。
- 链上数据（MVRV/SOPR/净流）：免费公开源（blockchain.com、Etherscan 级）要么无 MVRV 要么限频严重，Glassnode/CryptoQuant 级是付费源。计划说"复用生态内公开行情能力"，但**仓库现有生态没有任何链上数据客户端**（已核对 data_fetch/providers）。WP08.3 实际上是全新数据域接入，含 `finalized_at` 门控（重组回滚处理），工作量被"特征仓"三个字严重低估。代币解锁日历（TokenUnlocks 级）同样无现成源。**建议 WP08 先做数据源可得性 spike，产出"特征×来源×成本×PIT 保真度"矩阵再定 WP09 特征集。**

### B12.（WP04×股票并轨）"双向兼容"与现有 stock_compat 的"只读、有损、显式不复制"治理决策冲突

`stock_compat.py` 开宗明义：legacy 股票表在 expand/migrate 阶段保持权威，适配器**只读、显式声明语义损失**（canonical_id 未解析、source_manifest 不可用、outcome head 未版本化），`stock_dual_write.py` 提供 OFF/SHADOW/ENFORCE 三态协调器。WP04 要新增 stock 插件让股票走统一多资产契约并"与旧 /api/v1/stock-analysis 双向兼容"——这实质是**启动 migrate 阶段**，需要：canonical_id 主数据建设（股票 instrument 注册）、双写模式切换决策、旧 stock_signal 历史与新 AssetSignalOutcome 的对账口径（`stock_reconciliation.py`）、以及旧 API 的 horizon 语义映射（旧 20 日 vs 新 6 期限）。PLAN 一句"保持双向兼容"没有回答**哪边是权威、冲突时谁赢、旧历史信号是否回填新契约**。迭代192留下的治理边界被本计划无声突破，需要显式的迁移决策与回滚方案。

---

## 5. C 类意见：设计模糊与契约冲突（中优先级，13 项）

### C1.（§2）`directional_up_probability` 与三分类概率的一致性约束缺失
`P(R>0)` 与 `P(R>τ)+P(|R|≤τ)` 之间没有可校验的数学关系约束（前者应 ≥ up_probability 且 ≤ up+flat）。建议加入不变量：`up ≤ directional_up ≤ up+flat`，防止两个头独立输出后自相矛盾。同理 DOWN 侧可推导 `directional_down = 1 - directional_up`，无需独立字段。

### C2.（§2）`price_quantiles` 用 Decimal 但 `calibration_metrics` 用 float，序列化与哈希口径要钉死
`PredictionHead.probabilities` 现为 `dict[str,float]`，schema 层归一容差已是 1e-6（`schemas/asset_research.py:389`），但 `EvaluationSample.validate` 用更宽的 1e-4（`evaluation.py:42`）——**同一概率分布在两层校验容差不同**，边界值（和=1.00005）会过评估层却挂 schema 层，反向同理。新契约要求 1e-6，应同步收紧评估层并钉死统一容差。Decimal 字段在 `canonical_json_hash` 中的字符串化规则要与现有 `_json_safe` 一致，否则同一预测重复入库时哈希不稳定、幂等复用失效。

### C3.（§2）`EXPIRY_CAPPED` 的评估终点语义与现有 option outcome 的 EXPIRY 处理要合并而非并行
现有 option 评估已有 `contract_end_at = min(last_trade, expiry)`、`maturity_reason="EXPIRY"` 的完整处理（`outcomes.py:749-840`）。WP04 新增 `EXPIRY_CAPPED` 若另起一套判定，会出现同一合约两个到期口径。建议复用现有 contract_end 逻辑，`EXPIRY_CAPPED` 仅作为 horizon 层的展示标记，maturity 冻结仍走 outcomes 的既有路径；短期债券的"到期截断"需要 bond Provider 提供 maturity_date（已有）并新增 bond 侧同款逻辑。

### C4.（§2）期货 `EXPIRY_CAPPED` 后"主力连续展期收益头"的展示契约不完整
`futures.roll_aware_pnl` 已是现有 head（`base.py:400-405`），但 SERIES 身份被质量门硬拒（`FUTURES.CONTINUOUS_PRICE_NOT_TRADABLE`，`base.py:105-106`）。计划说"期货如需跨期长周期视图，需显式在 roll_aware_pnl 下展示"——**连续序列当前根本进不了决策链路**。要么为 SERIES 增加"仅研究视图"的旁路（新 actionability 语义），要么长周期期货视图只对具体合约做 EXPIRY_CAPPED 截断。两条路的治理含义不同，必须先选。

### C5.（WP05）Wave2 多空辩论的输入冻结与"可选多轮"的非确定性控制
辩论 Agent 看到 Wave1 输出 + 量化概率表，但 PLAN 未定义：辩论轮次间证据集是否冻结（第 2 轮能否引用第 1 轮对手观点作为"证据"？若可以，evidence_id 注册表要动态扩展，B4 的白名单机制更复杂）；温度/采样参数与重试策略（同一任务重跑输出不同辩论内容，`decision_input_hash` 是否包含 LLM 输出？现有哈希只含输入侧，`orchestrator.py:2252-2287`，研报内容变化不影响预测幂等——这是对的，但研报自身的版本化存储要有 content_hash）。建议明确"研报叙事不参与预测哈希，但每波输出独立留痕 + 最终研报 hash 入库"。

### C6.（WP05）7 类资产 × 3~4 Agent 的 prompt 契约没有版本化与评测方案
28 个专属 Agent 模板（WP05 表格）是全新 prompt 资产，计划未提：模板版本号、prompt 变更的回归评测集（金融事实性/引用合规/数值一致性的离线夹具）、以及 `prompt_template_id/version` 记入 AICallLog 的字段映射（股票侧已有 `stock_analysis.{stage_id}` 先例，`analysis_engine.py:339`）。没有评测集的 prompt 迭代等于盲改。建议 IT209-10 交付"每资产 ≥1 组黄金夹具 + 引用对抗夹具"，并把模板版本纳入模型卡。

### C7.（WP06）RAG 注入的 PIT 与权限边界未定义
知识库检索发生在 Wave1 前，但知识库文档的 `available_at` 是否 ≤ cutoff？用户绑定的 KB 可能含 cutoff 之后上传的文档——直接注入即前视。且 KB 内容属用户私有数据，多用户共享的调度影子运行（owner_scope=SYSTEM）不得读用户 KB。建议：RAG 注入仅限交互式任务、按文档入库时间过滤、检索结果同样走 evidence_id 注册。历史成绩单注入要防"用未成熟 outcome 的中间状态"——只允许 SCORED/UNSCORABLE 终态入摘要。

### C8.（WP07）扇形图"历史 K 线无缝衔接"对无历史资产是空话，且 6 期限 x 轴拼接有视觉误导风险
fund/option/crypto 当前 history_rows=[]（A3），P1 前端面板上线时这些资产的 Fan Chart 没有历史段可衔接。另外 1d/7d/30d/90d/180d/365d 六个 maturity 在同一时间轴上，P10–P90 带在远端极宽——等宽 x 轴会让近端区间挤成一条线。建议：x 轴用对数/分段刻度或每期限独立小图；历史缺失时显式渲染"历史数据不足"占位而非空白；ECharts 已在依赖中（`package.json:32`），无新增依赖问题，但 6 期限 × 5 分位 × 多资产的渲染性能要在 Vitest/Playwright 夹具中覆盖低端设备。

### C9.（WP07）i18n 承诺与门禁现实不符：仓库是 7 语言，parity 门禁只查 zh/en
`check_i18n_coverage.py --check-parity` 只比较 zh-CN 与 en-US 两个 locale（`scripts/dev/check_i18n_coverage.py:35-36`）；ja-JP 等其余 5 语言走 `buildLocale` 英文兜底（`ja-JP.ts:1-12`）。PLAN 承诺"所有新增文案 100% 写入 zh/en/ja 三语"——ja-JP 的覆盖**没有任何门禁保障**，且 de/fr/it/ru 四语会被新键自动落到英文兜底。建议：要么把 parity 门禁扩展到 ja-JP（改脚本），要么把承诺降级为"zh/en 全量 + ja 高可见命名空间"，与仓库现行 i18n 策略一致。另注意 `--strict --cjk-only` 只扫前端 .vue/.ts，**后端 prompt 模板与研报模板的中文不受此门禁约束**（`reports.py` 已大量中文硬编码），WP05 的后端多语言输出（locale 参数）是另一套机制，PLAN 应说明后端研报 locale 与前端 i18n 的关系（研报正文语言由请求 locale 决定，前端 chrome 由 i18n 决定）。

### C10.（WP03/WP05）`request_options` 是 StrictModel 下的自由 dict，locale/research_depth 等新参数的契约要显式化
`AssetAnalysisCreateRequest.request_options: dict[str,Any]`（`schemas/asset_research.py:858`）当前无 schema 校验。WP05 要按 locale/研究深度/模块裁剪执行，若继续塞 request_options，服务端校验、API 文档、前端类型都是盲区。建议新增显式字段（`locale: Literal[...]`、`research_depth: Literal["quick","standard","deep"]`、`selected_modules: list[...]`）并过 `check_api_compat.py`（新增可选字段不破坏兼容）。

### C11.（WP04） Alembic 迁移与 `check_orm_schema_drift`/`check_migration_safety` 门禁的适配未提
term_forecasts 若存 JSON 列，6 期限 × 分位数 × 校准指标的查询（前端热力表、历史成绩单聚合）会退化为全表扫 JSON；若拆子表，`AssetSignalOutcome` 已有 `ix_asset_outcome_prediction_horizon` 索引可复用但 prediction 侧要加 horizon 维度唯一约束。仓库有 ORM drift 与迁移安全门禁（scripts/ci 清单），IT209-06 的验收应包含这两个脚本通过 + 迁移可回滚（downgrade）验证。PLAN 只写"新增 Alembic 迁移"一句，建议补迁移设计要点（新表 vs JSON 列的取舍、索引、回填策略、与 stock_dual_write 的交互）。

### C12.（WP02）股票目标价"唯一权威 P50"与旧 stock_signal 的 expected_excess_return 语义要解耦
WP02.3 让 P50/P25–P75 成为目标价唯一来源，但旧 `SignalDecision.expected_excess_return = trend*0.04 - risk*0.01`（`decision_policy.py:102`）是 20 日超额收益点估计，与"365d P50 价格"不是同一目标。股票并轨后前端顶部决策卡显示哪个期限的目标价？建议：决策卡目标价显式标注 horizon（默认 30d 或与用户选择联动），`expected_excess_return` 保留为旧契约字段但标注 20d 口径，避免两个"目标价"打架——这正是本迭代要修的 V7 问题的根源。

### C13.（WP11）"概率期限结构形态解读"要防 LLM 把噪声当结构
近端偏空/远端偏多的"倒挂结构"在 N_eff≈15 的长周期上大概率是采样噪声。WP11 让 Agent 解释期限结构形态，若不携带各期限的置信区间/样本量上下文，LLM 会为噪声编出宏观叙事（正是本仓库防幻觉设计要拦的行为）。建议：期限结构解读的 prompt 强制注入每期限的 `sample_count`/`calibration_metrics`/N_eff，且 citation_verifier v2 对"结构显著性"陈述要求证据字段支撑；样本不足时模板强制输出"期限结构差异不具统计显著性"。

---

## 6. D 类意见：工程规范与文档（低优先级，8 项）

### D1.（§6.1）大文件门禁引用错误：不是"单文件不超过 600 行"
实际门禁：新生产文件 ≤ **1000 行**（`large_file_ratchet.py:26`），存量文件按 baseline 棘轮**只减不增**（`large_file_baseline.json`：orchestrator.py 允许 3044 行、base.py 1948、akshare.py 1310、AssetAnalysisPage.vue 1512）。PLAN 写"单文件不超过 600 行"既非门禁值也无出处；同时"禁止继续膨胀 orchestrator.py"是对的（当前 3026 行，距 baseline 仅 18 行余量），但 WP03/WP04 都要改 orchestrator，**任何净增行都会触门禁**——必须同步把新逻辑放子模块并从 orchestrator 抽出行数，或走 baseline 更新审批（`baseline_update_guard.py`）。建议 PLAN 改为准确表述并给 orchestrator 的行数预算。

### D2.（TODO 门禁命令）硬编码 `/opt/homebrew/bin/python3.12` 不可移植
仓库 Makefile/AGENTS.md 用 `python3`，CI 用受管解释器。TODO 的验证命令写死本机 Homebrew 路径，换机器/CI 即失败。建议改为 `python3` 或仓库约定的解释器变量。

### D3.（README §1）"和大于 1.0 的独立 Sigmoid"表述对股票端成立，但多资产端 0.58/0.18/0.24 本身归一（和=1.0）
多资产端的问题是**硬编码伪概率**（不来自任何模型/数据），不是归一性。README 把两类问题混在一句里，容易让执行者去"修归一"而漏掉"换真实模型"。建议分开表述。另 `VOL_UP 0.54+0.18+0.28=1.0`、`PROFIT 0.58+0.42=1.0` 均归一，已核对。

### D4.（WP01.2）纯碱提示词修复位置正确但影响面描述错位
`ai_research_profiles.yaml` 是 AI 策略生成（Backtrader）的 profile，不是 asset_research 研报 prompt。修它对研报链路无影响，属于策略生成质量修复。建议在 TODO 中注明影响面，避免验收时误以为研报行为会变化。另该文件含 `research_workspace_id` 等环境绑定值，修改时注意不要破坏现有 profile 的工作区关联。

### D5.（WP05）"4+2+1+4" 与 "4 波次" 的 Agent 计数口径要统一
WP11 写"4+2+1+4 数字货币多智能体"（=11），但深度模式 Wave2 是 2 研究员 × 3 轮 = 6 次调用，Wave4 是 3 视角 + 1 总监 = 4。11 是"角色数"，15 是"深度模式调用数"（附录 A.4）。文档混用会导致预算与进度条设计错误。建议统一为"角色拓扑 × 深度档位 → 调用数"的显式公式。

### D6.（TODO）IT209-17/18 的验收内容过于笼统
"全链路防穿越、概率不变量、引用对抗测试与前端 Vitest/Playwright 验收"没有量化标准（多少夹具、覆盖哪些资产×期限组合、篡改测试的变异算子清单）。§6.3 的三条门禁是好的起点，但建议 IT209-17 列出最小测试矩阵：7 资产 × 6 期限 × {归一不变量, 分位数单调, 时间平移篡改, 引用篡改} 的覆盖清单，以及"篡改 cutoff 后数据 → 输出哈希 0 变化"的具体夹具构造方法（需要冻结 provider 响应，现有 tests/asset_research 已有类似夹具可复用）。

### D7.（文档导航）README 引用的迭代190/191/192/208 链接路径需过 check_doc_links
README 用相对路径 `../迭代190-.../ACCEPTANCE.md` 等，目录名已核对存在；但 `check_doc_links.py` 会校验全部链接，新增评审报告（本文件）若被导航引用也要保证链接有效。建议 IT209-18 归档时把本评审报告列入文档导航并跑链接门禁。

### D8.（WP08）"域名白名单、断路器与本地缓存回读"应复用现有 NetworkPolicy 而非新建
`providers/base.py` 的 NetworkPolicy + `concurrency.py` 的 per-source 信号量 + `binance_vision.py` 的限频/archive 模式已是现成三件套。WP08 的 CryptoDataCollectorV2 若另起 HTTP 栈会绕过域名白名单治理。建议明确"新采集器必须挂 NetworkPolicy 与 source 并发桶，archive 回填走 binance_vision 既有客户端扩展"。

---

## 7. 对三阶段路线与任务分解的结构性意见

1. **P0 内部依赖排序建议调整**：IT209-01（能力/字段对齐）→ IT209-02（PIT/cost）存在 A3 的跨 Phase 依赖，建议把"FX 日历 + fund/option/crypto 历史序列"前移为 IT209-01 的子项，否则 IT209-02 的"打通到期计分"验收无法对六类资产成立。
2. **P1 的 WP04 与 WP05 可并行，但 WP05 依赖 B4 的 citation v2 契约先行**：建议把 citation_verifier v2 从 IT209-10 拆出为 IT209-09 的前置子任务（先契约+对抗夹具，后引擎）。
3. **P2 建议增加一个显式的 WP08.0「数据源可得性与合规 spike」**（B5/B11），产出矩阵后再冻结 WP09 特征集。当前 P2 四个 WP 串行假设数据全部可得，风险后置。
4. **18 项任务的粒度不均**：IT209-01 实际含六类资产字段补齐+五所期货扩展+主数据（A1/A9），体量可能是 IT209-05 的 5 倍以上；IT209-14/15 各含建模+校准+验证三套子系统。建议按"原子提交"原则再拆，至少把 option 链采集、FX 日历、citation v2、数据源 spike 四项单列。
5. **缺失的任务**：(a) 多期限发布治理制度设计（B1）；(b) 预算参数重设计与分档契约（B7）；(c) 依赖引入与许可证评审（B3）；(d) 留存/容量设计（B6）；(e) 股票并轨迁移决策（B12）。这五项当前没有任何 IT209-XX 承载，属于"计划外但必须做"的工作，建议补编号。
6. **验收报告（IT209-18）应包含"统计有效性声明"**：哪些期限×资产的预测具备校准证据、哪些仅为情景区间、N_eff 与置信区间宽度——避免交付物把"输出了概率"等同于"概率可信"。

---

## 8. 值得肯定的设计（保持项）

1. **量化权威与叙事权威硬隔离**（PLAN §1.1）与仓库现有"LLM 只解释、不改数值"的治理完全同构（`analysis_engine.py:211-220` 已有先例），方向正确。
2. **Direct Multi-Horizon 拒绝迭代外推**（WP09）是长周期预测的正确选择，避免了误差累积。
3. **Purge/Embargo 复用 purgedcv 而非手写**（WP10）符合仓库"不手搓统计"的既有原则（`evaluation.py:3-6`）。
4. **双基准挑战 + 未达标如实降级为宽区间**（WP10.3）是诚实的统计态度，建议保留并强化为强制披露。
5. **缺失保持 None+ReasonCode、绝不填 0**（WP08.3）与现有质量门控哲学一致。
6. **execution_disabled=true 不变、非目标明确排除下单/转策略**（README §2）边界清晰。
7. **P0 先修断链再建底座**的优先级排序正确，且问题诊断的代码审计质量高（17 项断言 14 项完全属实、3 项仅需修正表述）。

---

## 9. 评审结论与建议处置

| 阶段 | 建议 |
|---|---|
| **P0（IT209-01..05）** | **可启动**，但须先按 A1/A2/A3/A6/A7 修订任务范围与验收标准（特别是字段级差距矩阵、当日门、FX 日历前移、用户级模型卡接口、预算原子预留）。A4/A5/A8/A9 在对应任务开工前澄清即可。 |
| **P1（IT209-06..11）** | **暂缓开工**，先完成 B1（发布治理制度）、B4（citation v2 契约）、B8（新旧契约映射）、B9（τ_h 口径钉死）、B10（FX 日历）、B12（股票迁移决策）六项方案修订，并补 C10/C11 的契约设计。B7 预算重设计可与开发并行但须在上线前完成。 |
| **P2（IT209-12..16）** | **暂缓开工**，先完成 B5（合规矩阵）、B11（数据源可得性 spike）、B2（N_eff 方法论）、B3（依赖与量纲公式链）四项前置研究。P2 的"行业最佳实践"定位应调整为"机构级方法论 + 诚实的小样本披露"，而非"统计显著的长周期预测"。 |
| **收口（IT209-17..18）** | 按 D6 补量化测试矩阵；验收报告增加统计有效性声明与 N_eff 披露。 |

**一句话总结**：这是一份诊断扎实、雄心合理的计划，但它把"输出 6 期限概率"的工程问题与"6 期限概率在统计上可信、在治理上可发布"的科学/制度问题混为一谈了。前者 18 个任务能做完，后者需要先回答本报告 B1/B2/B5 三个根本问题。建议计划作者优先修订这三项，其余意见按级别在对应 WP 开工前吸收。

---

## 附录 A：程序化数值验证记录

以下数字均由 Python 脚本计算产出（评审过程中执行），供修订 PLAN 时直接引用。

### A.1 ECE 错误公式复现（复刻 `evaluation.py:249-267` 现行逻辑）

| 场景 | 现行公式输出 | 标准 top-label ECE（同样本实测） |
|---|---|---|
| 完美校准：p=0.7，经验准确率 0.7（1000 样本） | **0.2305** | 0.0220（理论≈0，残差为采样噪声） |
| 严重过自信：p=0.9，经验准确率 0.5（1000 样本） | **0.248** | 0.3660（理论≈0.4） |
| 三类均匀校准（p=1/3，999 样本） | **0.6667** | 0.0000（均匀预测完全校准，ECE 应为 0） |

结论：现行公式把校准好的模型判为差、把过自信模型判为"还行"，**方向性失真**。修复单测可直接用上表期望值。

### A.2 股票双 Sigmoid 概率和（复刻 `decision_policy.py:99-101`）

| trend | risk | buy | sell | watch | 三者和 |
|---|---|---|---|---|---|
| +0.5 | 0.3 | 0.794 | 0.206 | 0.412 | **1.412** |
| 0.0 | 0.3 | 0.500 | 0.500 | 1.000 | **2.000** |
| −0.5 | 0.6 | 0.161 | 0.814 | 0.347 | **1.322** |
| +0.8 | 0.5 | 0.887 | 0.103 | 0.216 | **1.207** |

### A.3 长周期有效样本量（1500 天历史）

- 非重叠周期数：90d→**16**，180d→**8**，365d→**4**。
- 10 币种池化、假设组内相关 ρ=0.6（Kish 设计效应 DEFF=1+(m−1)ρ）：
  - 180d：名义 80 样本 → **N_eff≈15.4**
  - 365d：名义 40 样本 → **N_eff≈14.3**
- 含义：WP10 的"击败双基准 + BSS>0"在长周期上缺乏统计功效支撑，必须降级主张或延长历史/池化维度。

### A.4 多智能体 LLM 预算（crypto 4+2+1+4，深度模式 2 轮反驳）

- 调用数：Wave1=4 + Wave2=2×3 + Wave3=1 + Wave4=4 = **15 次/任务**。
- 按每次 2k 输入 + 1k 输出（$3/M 输入、$15/M 输出）：≈**45,000 tokens/任务**、≈**$0.315/任务**。
- 对照现有默认（`settings/asset_research.py`）：per_task=30,000 tokens（**单任务即超限**）；daily=100,000 tokens（**每天仅 2 个深度任务**）；daily_cost=$1.0（**每天仅 3 个任务**）。

### A.5 outcome 行数放大（每预测 = head 数 × 6 期限）

| 资产 | head 数 | 每预测 outcome 行 |
|---|---|---|
| bond | 3 | 18 |
| fund | 2 | 12 |
| futures | 3 | 18 |
| option | 4 | 24 |
| fx | 3 | 18 |
| crypto | 3 | 18 |

50 个 crypto 标的每日影子：300 预测/日、900 outcome 行/日、**328,500 行/年**（仅 crypto）。

### A.6 期限映射与 τ_h 口径

- FX 24×5 折算（自然日×5/7）：7d→5.0、30d→**21.4**（计划 22）、90d→**64.3**（计划 65）、180d→**128.6**（计划 130）、365d→**260.7**（计划 260）。
- τ_h 的 √h 取自然日 vs 交易日：7d 期限 √7/√5 = **1.183**，即中性带宽度差 18.3%，直接改变 FLAT 概率。
- 示例（σ_1d=2%，c_rt=20bps）：365d 中性带 = max(0.002, 0.25×0.02×√252) ≈ **7.94%**（交易日口径）vs 9.55%（自然日口径）。

### A.7 T2 晋级门禁的最短日历时间（每日 1 预测、样本逐日成熟）

| 期限 | 200 到期样本所需天数 | 60 唯一到期日所需天数 |
|---|---|---|
| 90d | 289 | 149 |
| 180d | 379 | 239 |
| 365d | **564** | **424** |

crypto 另有 90 天前向影子要求，与上表取 max 后仍由样本数约束主导。**结论：365d 期限按现有门禁约需 1.5 年才能合法晋级，本迭代内不可能达成，必须设计双轨制度（B1）。**

---

## 附录 B：评审证据文件清单（只读核对）

- 计划：迭代209 README.md / PLAN.md / TODO.md（全文）
- 后端核心：providers/akshare.py、plugins/base.py、plugins/asset_quality_checks.py、calendar.py、evaluation.py、outcomes.py、outcome_scheduler.py、orchestrator.py、llm_report_generator.py、llm_guardrails.py、llm_provider.py、citation_verifier.py、reports.py、decision.py、promotion.py、compliance.py、schedule_policy.py、task_runner.py、stock_compat.py、stock_dual_write.py、stock_reconciliation.py、redaction.py、model_governance.py、model_cards.py、retention.py、concurrency.py、importers/approved_manifest_importer.py
- 股票侧：stock_signal/decision_policy.py、stock_analysis/pipeline.py、stock_analysis/analysis_engine.py、stock_analysis/signal.py
- 其他：research/statistics.py、asset_spec_service.py、settings/asset_research.py、api/asset_research.py、data_fetch/providers/binance_vision.py、models/asset_research.py、schemas/asset_research.py
- 前端：views/investment/AssetAnalysisPage.vue、components/asset-research/ModelCardPanel.vue、api/assetResearch.ts、i18n/locales/registry.ts、i18n/locales/ja-JP.ts、package.json
- 配置/门禁：config/ai_research_profiles.yaml、pyproject.toml、requirements.txt、scripts/ci/large_file_ratchet.py、scripts/ci/large_file_baseline.json、scripts/dev/check_i18n_coverage.py、scripts/ci/check_api_compat.py、Makefile、AGENTS.md
- 治理参考：docs/iterations/迭代201-核心编排器职责拆分/README.md（仅用于核对大文件治理约束）
- 测试现状：tests/asset_research/test_evaluation.py（ECE 断言过弱证据）

*本报告未阅读任何其他评审报告（评审-efficient.md、评审-glm5.4.md、评审-senseNova.md 等均未打开），全部结论独立得出。*