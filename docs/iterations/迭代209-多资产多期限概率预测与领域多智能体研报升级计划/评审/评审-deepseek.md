# 迭代 209 需求评审报告（独立评审）

> 评审对象：`README.md`、`PLAN.md`、`TODO.md`（迭代 209 全部规划文档）
> 评审基线：`dev` @ `fb9ea90af`
> 评审日期：2026-12-07
> 评审方式：文档审阅 + 仓库代码静态追踪 + 依赖/门禁脚本检查；未运行真实外部数据源、未调用真实 LLM、未做法律意见。
> 独立性说明：本报告独立完成，未将仓库内其他评审报告作为输入；结论均来自规划文档与当前代码事实。

---

## 0. 评审结论

### 0.1 总体结论

**REVISE（不通过当前版本，需拆分重写后复审）。**

| 范围 | 结论 | 核心理由 |
|---|---|---|
| P0（WP01–WP03，IT209-01..05） | **有条件通过** | 识别出的断链基本属实，修复方向大体正确；但 PIT 时钟修复方案不成立、能力对齐存在“只改枚举不补数据”的风险、持仓上下文/模型卡修复不完整、预算护栏与成本快照仍不足以支撑六期限结果。修正后可作为一个独立小迭代先行。 |
| P1（WP04–WP07，IT209-06..11） | **不通过** | 六期限运行与现有单预测/单期限持久化契约冲突；除数字货币外没有训练标签、训练/校准产物与评估流水线；资产目标收益定义缺失；发布门禁会把未晋升概率全部清空；股票并轨、API、前端进度和模型卡均无落地契约。 |
| P2（WP08–WP11，IT209-12..16） | **不通过** | 新数据源的许可、历史深度、PIT 可得性、币种宇宙与幸存者偏差均未建立；仓库已有 Binance Vision 日线/小时线管道未被利用；365 天期限的有效样本量与现有晋升门禁（≥200 样本、90 天影子）冲突；长周期在本次迭代内不可能完成前向验证。 |

**评分（1–10，仅供排序）**

| 维度 | 评分 | 说明 |
|---|---:|---|
| 需求完整性 | 4 | 目标宏大，但关键契约、目标定义、验收标准缺失 |
| 技术可行性 | 3 | P1 的非加密资产概率模型缺少数据/训练/产物链路；P2 数据源未证实 |
| 数据就绪度 | 2 | 新数据源未登记许可，历史覆盖/完整性/幸存者偏差未处理 |
| 可测试性 | 4 | 有部分不变量/门禁思路，但缺少逐任务验收与离线夹具 |
| 与现有系统一致性 | 3 | 与现有单期限 prediction/outcome/run、发布门禁、股票兼容层冲突 |
| 范围可控性 | 2 | 18 项任务实际覆盖 3 个独立产品方向 + 7 类资产 + 6 个期限 + 多智能体 + 3 语言 |

### 0.2 值得保留的设计

以下方向是正确的，建议在重构方案中保留：

1. **“量化预测权威 + 多智能体叙事”职责隔离**：数值/概率只能由确定性模型产生，LLM 只解释、归因、辩论和生成情景；这是整个方案最重要的架构原则。
2. **六期限 + 价格扇形图的产品方向**：相比单一 20 日方向，六期限概率矩阵和 P10–P90 分位数带对研究用户更有价值。
3. **PIT、Purged/Embargo、校准、模型卡、有效样本量的方向**：这些概念与仓库既有的 `evaluation.py`、`promotion.py`、`model_cards.py` 是一致的，说明计划抓住了正确的治理方向。
4. **P2 的领域智能体矩阵**：跨所微观结构、衍生品/清算、链上估值、代币经济学四类智能体划分合理，是七类资产中唯一足够具体的分析框架。
5. **明确非目标与 `execution_disabled=true`**：不转回测策略、不连接实盘，边界清晰。
6. **P0 对现有缺陷的识别**（硬编码概率、ECE 公式、LLM 未接通、占位章节、能力枚举不一致、`observed_at` 自锁）均可在代码中复核，方向值得肯定。

### 0.3 建议处置

建议把当前迭代拆成四个可独立验收的批次，而不是在 18 项任务里同时推进：

- **209A（P0 断链修复）**：只做 IT209-01..05 的正确版本，先恢复数据可评分、预算真实、前端可提交、报告可生成；不引入六期限。
- **209B（P1 数值底座 MVP）**：先定义“资产目标收益 + 期限日历 + 发布可见性”三个契约；只交付基于波动率锥/成本带的六期限 **研究基线**，明确标注“未校准/未晋升”，不承诺 GBDT 六期限同时上线；暂不替换股票 13 阶段。
- **209C（P1 多智能体研报）**：在 209B 的确定性数值结果之上叠加 DAG；先做 1–2 类资产、单语言、标准深度；预算、失败降级、进度、引用校验独立验收。
- **209D（P2 数据与模型研究）**：先做数据源许可/历史/PIT 可行性 spike，复用 Binance Vision/本地市场数据平台；先做 BTC/ETH 的 1d/7d/30d，90d/180d/365d 只做历史 OOF 研究输出与模型卡，不承诺前向晋升。
- **209E（P2 长周期影子）**：等真实样本成熟后再晋升；365d 前向验证天然跨越一个年度，不能与代码交付同批验收。

---

## 1. 评审方法与边界

本次评审做了以下工作：

1. 通读 `README.md`、`PLAN.md`、`TODO.md`，逐条抽取可验证断言。
2. 对计划点名的文件/函数进行代码追踪，重点包括：
   - `asset_research/plugins/base.py`、`providers/akshare.py`、`asset_quality_checks.py`、`outcomes.py`、`evaluation.py`、`calendar.py`、`reports.py`、`citation_verifier.py`、`llm_report_generator.py`、`llm_guardrails.py`、`orchestrator.py`；
   - `stock_signal/decision_policy.py`、`stock_analysis/pipeline.py`、`analysis_engine.py`、`signal.py`、`tasks.py`；
   - `schemas/asset_research.py`、`models/asset_research.py`、`schemas/stock_analysis.py`；
   - `frontend/src/views/investment/AssetAnalysisPage.vue`、`api/assetResearch.ts`、`components/asset-research/ModelCardPanel.vue`；
   - `data_fetch/providers/binance_vision.py`、`binance_to_mysql.py`、`data_fetch/scripts/cryptos/*`；
   - `services/market_data/coverage.py`、`store.py`、`query_service.py` 等既有数据平台；
   - `promotion.py`、`model_governance.py`、`model_cards.py`、`outcome_scheduler.py`、`scheduler.py`、`task_runner.py`。
3. 检查依赖锁、front-end 依赖、i18n 门禁、大文件棘轮等工程约束。
4. 未运行完整测试套件，未验证外部数据源当前可达性；因此下文把“需要实现前验证”的事项明确标注为待验证，而不是当作已证实事实。

**评审限制**：本报告是需求/方案评审，不是代码验收；对“外部 API 当前是否仍返回某字段/某历史窗口”的判断，以仓库代码和配置为准，并要求实现前做可达性 spike。

---

## 2. 计划中事实性断言的复核

下表逐条复核 PLAN/README 的关键事实断言。结论分为“属实”“部分属实”“需修正表述”。

| # | 计划断言 | 代码事实 | 复核结论 |
|---:|---|---|---|
| 1 | 多资产端使用固定 `0.58/0.18/0.24` 等伪概率 | `plugins/base.py:488-541` 直接按方向/风险路径返回 `BULLISH/BEARISH/NEUTRAL`、`LONG/SHORT/NEUTRAL` 等常量概率，且没有校准产物 | **属实**。这些是规则影子基线，不是校准概率。 |
| 2 | `evaluation.py` 的 ECE 存在数学错误 | `evaluation.py:249-267` 只把“真实类”的概率放入 10 个桶，默认 `mean_accuracy=1.0`，再对非空桶误差取平均，而不是按样本量加权求和 | **属实**。计划给出的标准公式方向正确。 |
| 3 | `asset_research/llm_report_generator.py` 未被编排器调用 | `orchestrator.py:2138-2149` 仅调用 `plugin.build_report_sections` + `build_report_payload` + `render_markdown`；全仓没有 `generate_llm_report_sections` 的生产调用 | **属实**。 |
| 4 | 10 余个专业章节输出重复占位模板 | `reports.py:168-189` 仅对 `public_decision`/`source_quality` 做特殊文本，其余章节统一使用同一段 `standard_text`；每类资产有 11–14 个章节 | **属实**。 |
| 5 | Provider `capabilities` 与质量门禁要求不一致 | `plugins/base.py:586-595` 要求 fund `official_nav/benchmark`、fx `price/calendar/price_convention`、option `price/option_chain/contract_terms`、crypto `price/venue`；`providers/akshare.py` 声明的能力名不同，且实际字段也不足 | **属实，且比计划描述更严重**：不是“改名”即可，需补真实数据。 |
| 6 | `observed_at` 被 `now()` 覆盖，导致观测被清空 | `providers/akshare.py:184-185` 丢弃 `observed_at > cutoff_at` 的字段；期权 `:1152`、加密 `:1248` 使用 `datetime.now(timezone.utc)` | **属实**。但计划提出的 `min(upstream, cutoff)` 修复会把未来数据伪装成截止时点数据，另有历史日线可穿越问题。 |
| 7 | `cost_snapshot` 缺失导致到期 100% `UNSCORABLE` | `outcomes.py:409-414`/`:485-489` 在 `_explicit_cost_rate` 为空时返回 `COMMON.OUTCOME_COST_SNAPSHOT_MISSING`；`orchestrator.py:2194-2227` 仅接受 `total_cost_rate` + `cost_model_version` | **属实**。但单一 `total_cost_rate` 不足以覆盖期货展期、债券票息、加密资金费率等。 |
| 8 | `AkShareFuturesProvider` 仅查中金所 | `providers/akshare.py:360-433` 类注释、`futures_contract_info_cffex`、`calendar_id="CFFEX"` 均只覆盖 CFFEX | **属实**。 |
| 9 | `config/ai_research_profiles.yaml` 的纯碱 `sa` 按股票处理 | `config/ai_research_profiles.yaml:433` 明确写“按股票资产处理” | **属实**。这是策略研究 profile，不是资产研究 Provider；修复时应区分两类配置。 |
| 10 | 股票端使用独立双 Sigmoid，概率不归一 | `stock_signal/decision_policy.py:99-101` 为 `buy=sigmoid(...)`、`sell=sigmoid(...)`、`watch=1-|buy-sell|`；三者之和为 `1+buy+sell-|buy-sell|`，通常不等于 1 | **属实**。 |
| 11 | `pipeline.py` 写死 `60.0/0.0` 基本面/新闻评分 | `stock_analysis/pipeline.py:1027-1029` `fundamental_score = 60.0 if financial_records else 0.0; news_score = 60.0 if news_items else 0.0` | **属实**。 |
| 12 | 股票 13 阶段全串行、忽略模块裁剪与多语言 | `analysis_engine.py:183-209` 对 `_STAGES` 逐个 `await`；`selected_modules` 只进入 prompt/采集开关，未裁剪阶段；`schemas/stock_analysis.py:87` 有 `language` 字段但全链路未使用 | **部分属实**：模块选择并非完全忽略（`pipeline.py:52-61` 会控制采集），但 13 次串行调用和语言参数确实未生效。 |
| 13 | `StockSignalExtractor` 从 LLM 文本正则提取随机目标价并与顶部决策卡冲突 | `signal.py:38,66-68` 确实正则提取；`analysis_engine.py:211-220` 仅在缺少 `structured_signal_decision` 时使用该 fallback | **属实但需限定**：主路径已有结构化信号覆盖；风险主要存在于 fallback 和报告叙述中的数字一致性。 |
| 14 | 前端非 UNKNOWN 持仓上下文必现 `POSITION_CONTEXT_INVALID` | `AssetAnalysisPage.vue:1044-1046` 直接 `createTask({ position_context })`，不创建快照；后端 `orchestrator.py:2862-2897` 对非 UNKNOWN 要求 `position_context_snapshot_id` | **属实**。但计划的“自动创建”仍缺数量字段（见 §4.1 H-01）。 |
| 15 | ModelCardPanel 绑定 `:model-card="null"` | `AssetAnalysisPage.vue:297-300` 静态 `null`；后端模型卡路由 `api/asset_research.py:570-577` 是 admin-only，且需要 `registry_id` | **属实**。计划未说明公共模型卡接口/权限。 |
| 16 | `check_token_budget` 硬编码 `used_tokens=0` | `llm_report_generator.py:60-64` 固定 `used_tokens=0`；`llm_guardrails.py:49-86` 同一个 `used_tokens` 同时用于日/月预算 | **属实**。 |
| 17 | 仓库已有 `purgedcv` 但计划把它当新工具 | `evaluation.py:18` 已导入 `purgedcv.WalkForwardSplit`；`pyproject.toml:39` 已声明 `purgedcv>=0.1.0`；锁文件为 `purgedcv==0.1.3` | **属实**：计划应复用 `evaluation.py`，而不是再写一套。 |
| 18 | 股票并轨后“保持 `/api/v1/stock-analysis` 双向兼容” | 现有 `stock_analysis` 独立任务/报告/API，`stock_compat.py` 明确“legacy tables remain authoritative”、只读且有语义损失 | **属实但未定义兼容语义**：新增 stock 插件会与现有权威产生双写/双算。 |

**复核结论**：计划对现有缺陷的定位总体可信，这提高了方案的价值；但计划低估了“从缺陷到可交付概率预测”之间的契约、数据与评估工作量。

## 3. 现有系统基线：计划未充分利用的资产

计划的风险不只是“做得多”，还在于**重复建设**。以下能力已经在仓库中，方案应明确复用、扩展或替换，否则会出现两套真相、两套门禁、两套调度。

| 现有能力 | 代码位置 | 计划中的对应物 | 评审意见 |
|---|---|---|---|
| Purged/Embargo Walk-Forward、Brier/ECE、bootstrap CI | `services/asset_research/evaluation.py` | WP04/WP10 的 `calibration.py`/`purgedcv` | 应直接扩展 `EvaluationSample`/`evaluate_samples`，而不是重写一套 CV。 |
| T2 晋升门禁、模型注册表、审批集 | `services/asset_research/promotion.py`、`models/asset_research.py:873-933` | WP10 的“模型卡闭环” | 必须复用 `PromotionEvidenceMetrics` 与 `AssetModelRegistry`；计划没有提到样本数/影子天数/审批人门槛。 |
| 模型卡契约 | `services/asset_research/model_cards.py`、`schemas/asset_research.py:796-806` | “自动生成 ModelCard” | 现有卡只有 9 个字段，缺校准/覆盖/N_eff/漂移；应扩展而不是新建另一套。 |
| 影子调度、任务租约、心跳、取消 | `services/asset_research/scheduler.py`、`task_runner.py`、`task_leases.py` | IT209-16 的“每日 UTC 00:10 影子评估” | 已有数据库租约调度与 heartbeat；应新增 multi-horizon schedule，而不是另写 APScheduler。 |
| 到期结果评估 worker | `services/asset_research/outcome_scheduler.py` | “到期自动计分/滚动检验” | 已有 `AssetResearchOutcomeRunner` 按 `maturity_at` 领取；应扩展 outcome kind，而不是另起评分器。 |
| 数据源注册与许可治理 | `services/asset_research/source_registry.py`、`config/asset_research_approved_manifest.json` | WP01/WP08 的新 source | 任何新 source 必须登记 `source_id`、asset_types、license_status、allowed_uses、jurisdictions；否则 `COMMON.SOURCE_LICENSE_BLOCKED`。 |
| 头部/中部/尾部缺口覆盖模型 | `services/market_data/coverage.py`（`GapPosition.HEAD/MIDDLE/TAIL`） | WP08 的 ≥1500 天采集 | 应直接复用 coverage planner；计划没有“完整性证据”验收，和 AGENTS.md 的历史恢复要求不一致。 |
| 本地优先 PIT 市场数据（可查询、可回放） | `services/market_data/store.py`、`query_service.py`、`dataset_contracts.py` | `CryptoDataCollectorV2` | 仓库已有 `crypto.range`/`crypto.realtime` 契约和 PIT 本地查询；应扩展 provider，而不是新增第四套数据平面。 |
| Binance 日线/小时线数据管道 | `data_fetch/providers/binance_vision.py`、`binance_to_mysql.py`、`scripts/cryptos/daily|hourly/*` | WP08 的多场所 K 线 | 日线默认 2017-08-01、小时线默认 2020-01-01、30 个核心币种；比计划描述的 ≥1500 天更完整。 |
| LLM 调用日志/预算/路由 | `services/asset_research/llm_provider.py`、`llm_report_generator.py`、`ai_observability/logger.py`、`ai_observability/budget.py`、`models/ai_call_log.py` | WP03 的预算护栏、WP05 的多智能体 | 已有 `AICallLog`、`AIBudgetService`、`AIChatRouter`；计划应复用，但当前预算只有日级、且用得不对。 |
| 发布门禁/辖区合规 | `services/asset_research/decision.py`、`compliance.py` | WP03/P2 的合规双视图 | `REGION_RESTRICTED` 会把决策降为 `AVOID` 并清空 `prediction_heads`；计划要展示概率研究视图，必须改这个门禁。 |
| 股票兼容层/双写协调器 | `services/asset_research/stock_compat.py`、`stock_dual_write.py`、`stock_reconciliation.py` | WP04 的 stock 插件 | 现有兼容层是只读、有语义损失；`StockDualWriteCoordinator` 已有 OFF/SHADOW/ENFORCE；计划必须说明 stock 新权威和旧表的关系。 |
| 资产报告大纲 | `services/asset_research/reports.py:19-110` | WP11 的 `CryptoReportOutline` | 仓库没有 `CryptoReportOutline` 类；只有 crypto 的 12 章节大纲。计划把“升级”写成了“已有”。 |

**建议**：在 PLAN 开头增加一节“复用矩阵”，逐项说明“复用/扩展/替换”，并为每个新增模块说明为什么不能复用现有模块。否则实现阶段极易出现第五套调度器、第二套校准器、第二套模型卡。

---

## 4. 阻断性问题（必须在进入开发前解决）

### 4.1 BLK-01：六期限运行的持久化基数与现有契约冲突

**计划诉求**（`PLAN.md:97-99`）：一次运行产出完整 `term_forecasts`，并“为每个期限创建独立可回溯的 `AssetSignalOutcome` 记录”。

**现有契约**：

- `AssetSignalRun` 在终态成功时只能挂 **一个** `prediction_id`，并有 CHECK 约束强制该基数：`models/asset_research.py:578-613`（尤其 `ck_asset_run_prediction_terminal`）。
- `AssetSignalPrediction` 自身只有 **一个** `horizon_code`/`horizon_spec_json`：`models/asset_research.py:743-758`。
- `AssetSignalOutcome` 虽然按 `prediction_id + horizon_code + outcome_kind` 唯一，但必须先有一个 prediction：`:811-870`。
- `ResearchDecision` 只有 **一个** `horizon_code`/`horizon_spec`/`normalized_direction`/`recommendation`：`schemas/asset_research.py:672-695`；`prediction_heads` 要求恰好一个 `primary_for_promotion`：`:697-706`。
- `AssetAnalysisResultResponse` 只返回一个 `prediction_id` + 一个 `published_decision`：`schemas/asset_research.py:1079-1085`。
- 交互任务 `AssetAnalysisTask` 与 schedule 也都是单 horizon：`schemas/asset_research.py:852-871`；插件当前 `HorizonSpec(count=20)` 写死在 `plugins/base.py:1284-1302`。
- 报告 `AssetAnalysisReport` 只挂一个 `prediction_id`：`models/asset_research.py` 报告类；结果组装 `orchestrator.py:1936-1942`。

**结论**：PLAN 的“一次 task → 六个期限 → 六条 outcome”在当前 schema 上**无法原子落地**。如果按最朴素的方式实现，会出现三种错误方案：

1. 建六个 task / 六个 schedule：每个期限各自采集一次，cutoff、快照哈希、成本快照可能不同，违背“同一运行、同一 PIT 快照”的核心承诺；
2. 只建一个 prediction，把六个期限塞进 JSON：`prediction.horizon_code`、模型注册表、`AssetSignalOutcome`、`promotion` 都以 horizon 为键，无法逐期限校准/晋升；
3. 建六个 prediction，但只把其中一个挂到 run/report：其余五个失去 run/report 可追溯性，`AssetSignalRun` 的“单 prediction”约束被绕过但没有替代关系表。

**必须新增的契约**（建议优先方案 A）：

- 新增 `AssetForecastRun`/`AssetForecastBatch`：一次 task/schedule/collection 对应一个 run；包含 `snapshot_id`、`cutoff_at`、`cost_snapshot`、`feature_version`、`model_set_version`。
- 新增 `AssetTermForecast`（子表）：`batch_id`、`horizon_code`、`horizon_spec_json`、`maturity_at`、`expiry_cap_reason`、`up/flat/down` 概率、`directional_up`、`price_quantiles`、`model_version`、`calibration_artifact_hash`、`training_cutoff_at`、`calibration_metrics`。
- 每个 `TermForecast` 对应一个 `AssetSignalOutcome`（或把 outcome 改为 `forecast_id + outcome_kind`），从而保留逐期限到期评分。
- 明确唯一性：`batch_id + horizon_code`；`snapshot_id + cutoff_at + model_set_version` 的重放幂等；一个 run 可以有多份 report/叙述版本。
- 明确顶层决策：`recommendation`/`normalized_direction`/`trade_intent` 绑定哪个“主期限”（建议 `30d` 或用户选择），其余期限只作为研究矩阵；`prediction_heads` 中恰好一个 primary head 的约束要在新契约中重新表达。
- 明确 API：`AssetAnalysisResultResponse` 增加 `term_forecasts: list[...]` 或 `forecast_batch_id`；`AssetSignalHistoryItem`、`AssetSignalSummary` 按 horizon 聚合；报告可以有 `forecast_batch_id`。
- 明确迁移：Alembic + SQLite/MySQL/PostgreSQL 兼容；旧 prediction/outcome 行保持向后兼容；`AssetSignalRun.prediction_id` 不能简单删除，需保留 legacy 链接或改为可空 + 新关联表。

**验收用例**：同一个 task、同一个 snapshot、同一 cutoff 下，六个期限同时生成；六个 outcome 都有同一 `batch_id`；任一期限的模型卡/校准哈希可独立追溯；旧接口仍返回单期限兼容字段。

---

### 4.2 BLK-02：P1 的“ calibrated GBDT / 全资产概率”没有训练与产物链路

**计划诉求**（`PLAN.md:91-99`、`README.md:19-20`）：WP04 的 `multi_horizon_model.py` 支持“规则基线（Shadow Baseline v3）与训练模型（Calibrated GBDT / Quantile Ridge Artifact）热插拔”，并为七类资产统一输出校准概率。

**现有任务分解**（`TODO.md:24-35`）：

- IT209-06：日历映射 + Schema/迁移；
- IT209-07：波动率锥、三分类校准器、保序分位数投影；
- IT209-08：stock 插件；
- 没有任何任务负责：**标签构建、训练数据、特征仓、Walk-Forward 训练、校准产物、评估、模型注册、推理加载**。

**事实**：

- 非加密资产（股票、期货、外汇、债券、基金、期权）没有六期限的历史标签表；
- `evaluation.py` 的 `EvaluationSample` 只是评估输入，不负责生成标签；`purgedcv` 只负责切分；
- `AssetModelRegistry` 能登记模型版本/哈希，但没有 artifact 存储/加载路径；
- 现有插件 `_prediction_heads` 仍是硬编码概率（`plugins/base.py:488-541`），`compute_features` 只有 20 日动量/均线/波动率（`:138-165`），没有六期限特征。

**结论**：按当前 P1 任务，最多只能交付“波动率锥 + 成本带的规则基线”，不能称为“全资产校准概率”。如果 README 继续承诺“全资产统一六期限概率”，属于**需求与交付物不一致**。

**建议二选一**：

- **缩小承诺（推荐）**：P1 明确为“规则基线影子预测”，概率标注 `baseline-uncalibrated`；UI 显示“规则基线/未晋升/研究用途”，不显示 Brier/ECE 作为当前预测的可信度；真正的 calibrated GBDT 留给后续专项。
- **补齐任务**：新增至少：
  1. `AssetLabelBuilder`：按资产目标定义生成 `y_{t,h}`、三分类标签、成本/波动带标签、到期/退市/展期处理；
  2. 历史特征仓：按 PIT 生成六期限特征，支持全量回放；
  3. 训练器：按 horizon × asset/asset-class 的 Walk-Forward + purge/embargo；
  4. 校准器：OOF 校准产物、哈希、版本；
  5. artifact store：训练产物存储/加载/回滚；
  6. 评估与晋升：BSS/ECE/utility/coverage/模型卡；
  7. 推理服务：请求时不训练，只加载 artifact。
  这已经是 P2 的工作量在七类资产上重复七次，不应塞进一个 P1。

**验收**：若保留“Calibrated”措辞，每个期限/资产必须能给出 `probability_artifact_hash`、`calibration_artifact_hash`、`training_cutoff_at`、OOF 样本数；否则只能叫 baseline。

---

### 4.3 BLK-03：资产目标收益与期限语义未定义，通用对数价格收益不成立

**计划输出定义**（`PLAN.md:30-39`）：`up_probability = P(R_{t→t+h}^{net} > τ_h)`，`price_quantiles` 为未来价格分位数，但没有定义：

- `R^{net}` 对债券是**净价收益、全价收益还是含票息总回报**？
- 对基金是 **NAV 总回报** 还是 **场内价格/折溢价**？
- 对期货是 **单合约价格** 还是 **含展期/carry 的总回报**？
- 对期权是 **权利金收益** 还是 **标的收益**？期权到期后如何截断？
- 对外汇是 **中间价、bid/ask 可执行价、还是含 carry/swap 的回报**？报价方向如何统一？
- 对股票是 **复权价总回报** 还是 **不含分红价格**？
- 对加密是 **现货 USD 收益** 还是 **永续合约含资金费率收益**？稳定币脱锚如何处理？

**代码事实**：

- `plugins/base.py:167-229` 的 `make_decision` 仍以 `domain_signal_score` 驱动方向，不是由六期限概率驱动；
- `ResearchDecision` 只有一个 `normalized_direction`/`recommendation`；当 1d 偏空、365d 偏多时，单方向字段无法表达期限结构；
- `outcomes.py` 的评分是方向/执行收益（`LONG/SHORT/NEUTRAL`），不是三分类概率标签；债券票息、期货展期、期权权利金没有统一进入 `gross_return`；
- `PLAN.md:20-27` 的交易日映射表把股票/期货/债券/基金/期权统一写成 `252T` 对应 365 天。中国 A 股实际约 242–244 个交易日/年，`252` 是美股惯例；用 252 会把“365天预测”推成约 380 个自然日。现有 `HorizonSpec`/`resolve_horizon_maturity` 明确要求**来源冻结的 future sessions**（`calendar.py:29-101`），不应由代码硬编码星期/年份来推断。
- `MaturityReason` 枚举没有 `EXPIRY_CAPPED`：`schemas/asset_research.py:33-43`；PLAN 的 `EXPIRY_CAPPED` 无法写入现有 outcome 字段，需新增枚举/迁移。
- 期货“主力连续”当前会被质量门禁拒绝（SERIES → `FUTURES.CONTINUOUS_PRICE_NOT_TRADABLE`，`plugins/base.py:105-106`）；计划却要求“主力与具体合约行情”，需明确连续序列的研究语义与展期方法。
- 期权质量门禁要求 `option_chain`/`contract_terms`/`cost_snapshot`/`underlying_quote_at`（`asset_quality_checks.py:330-404`）；当前 Provider 只有一个合约报价，没有链、条款和成本快照。

**必须补齐的契约**（建议直接放入 PLAN 的“资产目标规范表”）：

| 资产 | 目标收益定义 | 价格基准 | 成本/收益调整 | 期限截断 |
|---|---|---|---|---|
| 股票 | 复权总回报（含分红） | 收盘价/可执行 bid-ask | 佣金、印花税、滑点 | 交易所日历；退市/停牌 |
| 期货 | 单合约总回报（含展期时另列 roll 收益） | 结算价/收盘 bid-ask | 手续费、滑点、展期成本、保证金不计入收益 | 合约最后交易日；`EXPIRY` |
| 外汇 | 即期总回报（含 carry/swap 另列） | 报价方向统一后的 bid/ask 中间价 | spread、融资/掉期 | 24×5 NY 17:00 cut；各币种假期 |
| 债券 | 全价总回报（票息 + 应计 + 价格） | 净价/全价、中债估值/可执行报价 | 票息、应计、买卖价差 | 到期日/行权/赎回；`EXPIRY` |
| 基金 | NAV 总回报；ETF 另列场内价格/折溢价 | 官方 NAV / 场内 bid-ask | 申赎费、管理费、跟踪误差 | 估值日/到期/清盘 |
| 期权 | 权利金总回报；或标的收益 + IV/Greeks 情景 | 权利金 bid-ask | 权利金、滑点、Theta/Vega | 最后交易日/到期；`EXPIRY_CAPPED` |
| 加密 | 现货 USD 总回报；永续另列资金费率 | 跨所复合价/可执行 bid-ask | 手续费、滑点、资金费率、稳定币脱锚 | 24×7；上市/退市 |

**同时需要**：

- 定义“主期限”（建议 30d）与“期限结构视图”的关系；若六期限方向不一致，顶层 `normalized_direction` 应输出 `NEUTRAL/TERM_DEPENDENT` 或按主期限输出，并在报告解释，而不是继续用旧的 `domain_signal_score`。
- 定义 `flat` 的 `τ_h`：`max(c_rt, 0.25·σ√h)` 中的 `h` 必须与波动率的期限单位一致（交易日 vs 自然日）；`c_rt` 应是该资产、该方向的**双边可执行成本**，不是单一费率；τ 的取值会直接改变三分类先验，需做敏感性分析。
- 在 `HorizonForecastPoint` 中增加 `target_spec_version`、`price_basis`、`cost_snapshot`、`horizon_spec`、`expiry_cap_reason`、`model_version`/`calibration_artifact_hash`；当前计划结构缺这些审计字段。
- 把 `EXPIRY_CAPPED` 加入 `MaturityReason` 与 outcome 表 CHECK 约束，或明确映射为 `EXPIRY + reason_code`。

---

### 4.4 BLK-04：PIT 时钟修复方案不成立，且计划漏掉了更深的穿越点

**计划方案**（`PLAN.md:56`）：禁止用 `now()` 覆盖 `observed_at`；“若上游仅精确到日或为实时快照，则锚定 `min(upstream_timestamp, cutoff_at)`”。

**为什么 `min` 是错的**：

- `cutoff_at` 是**决策时点**。如果上游时间戳晚于 cutoff，说明这条数据在决策时点尚不可得；把时间戳改成 cutoff 只是**给未来数据贴上过去标签**，不是 PIT 修复。
- 正确做法只有两种：① 对历史 cutoff，从归档 vintage 读取 `available_at <= cutoff` 的观测；② 对实时 cutoff，把 cutoff 设在数据实际可得之后（例如采集完再冻结决策时点），或只使用 cutoff 前已完成 bar。绝不能把晚到的数据 clamp 成 cutoff。
- 现有 `_build_observations` 在 `providers/akshare.py:184-185` 直接丢弃 `observed_at > cutoff` 的字段；这是正确的 fail-closed 方向，不应被 `min` 取代。

**计划漏掉的具体穿越点**：

1. **日线 bar 可用时间错误**：`_history_rows` 允许 `row_date <= cutoff_at.date()`（`:316`），而 `_build_observations` 把历史行标记为 `row_date 00:00 UTC` 可用（`:215`）。对 A 股 15:00 CST 收盘、加密 23:59 UTC 收盘的日线，这等于在 bar 收盘前就使用收盘价。若 cutoff 是当日盘中，当前代码会使用当日尚未收盘的 close。
2. **FX 的 `observed_at = cutoff`**：`providers/akshare.py:1040` 直接把实时报价的观测时间设为 cutoff，不校验报价日期；对历史 cutoff，可能把今天的即期价标成过去时点。
3. **债券的 `observed_at = 到期日`**：`:604-606` 用 `profile_values["到期日"]` 作为 `day_end`；若没有实时 quote，`observed_at` 可能是未来到期日，导致全部债券观测被丢弃（或被错误标记）。这不是“now 覆盖”，而是“到期日覆盖”。
4. **基金 `observed_at = 交易日 00:00`**：`:932-933` 用交易日午夜标记实时 ETF 报价；当天盘中报价被标成午夜可用，构成前视。
5. **期权/加密 `now()`**：`:1152`、`:1248` 在采集完成后打 now；若任务 cutoff 在采集前，全部字段被丢弃；若 cutoff 在采集后，实时价又可能包含 cutoff 之后的成交。
6. **历史 cutoff 仍调用实时端点**：FX `forex_spot_em`、期权 `option_sina_sse_spot_price`、加密 `okx_market_price`、基金 `fund_etf_spot_em` 都返回当前快照；Provider 没有“按 cutoff 回放归档”的能力。P1/P2 的历史训练与回测若复用这些 Provider，必然发生穿越。

**必须新增的证据契约**：

```text
ObservedFact:
  observed_at       # 上游业务观测时点（bar close / quote time / block finalized）
  published_at      # 上游披露/发布时点（财报、宏观、链上）
  available_at      # 本系统首次可得的时点（bar close + latency / vendor receipt）
  retrieved_at      # 本系统抓取时点
  source_vintage    # 归档版本/快照 ID/区块高度
  cutoff_at         # 决策时点
  invariant: available_at <= cutoff_at
```

并要求：

- 日线/小时线以 **bar close + provider latency** 作为 `available_at`；当前日线不得进入特征；
- 历史任务只能读归档 vintage；实时任务必须先采集、再冻结 cutoff；
- 链上数据以 `finalized_at`/区块高度为准，明确 reorg 深度与数据修订；
- 财报/宏观以实际披露时间，不是报告期末；
- 所有 Provider 的 quote/bar 都带原始时间戳；禁止 `min`、禁止 `cutoff` 兜底；
- 增加“篡改 cutoff 之后数据，预测哈希 0 变化”的测试，覆盖 FX/债券/基金/期权/加密，而不只是 K 线。

**结论**：BPIT 修复是 P0 的地基；如果按 PLAN 的 clamp 实现，会把“数据不可得”变成“数据看似可得”，比当前 100% UNSCORABLE 更危险。

---

### 4.5 BLK-05：能力枚举对齐不能替代真实数据，当前质量门禁会继续拒绝

`plugins/base.py:95-115` 的规则是：`source_manifest["capabilities"]` 必须覆盖 `_required_capabilities`，否则 hard reject；同时还有 `asset_quality_checks.py` 对字段本身做硬检查。**“改名/声明能力”不等于数据可用**。

| 资产 | `_required_capabilities`（`base.py:586-595`） | Provider 当前声明 | 实际数据/字段现状 | 结果 |
|---|---|---|---|---|
| fund | `official_nav`, `benchmark` | `nav`, `benchmark`, `etf_quote` | `fund_fields` 用 `nav`/`acc_nav`，没有 `official_nav`；`history_rows=[]`；没有 `fee_schedule`/`holdings_as_of` | 仍会被 `FUND.OFFICIAL_NAV_MISSING` 等拒绝；仅补历史净值/费率不够，还需字段名、holdings、fee schedule |
| fx | `price`, `calendar`, `price_convention` | `spot`, `reference_rate`, `history` | 没有 `raw_fields["calendar"]`；`fx_fields` 没有 `price_convention`；`_quote` 不返回 bid/ask；`source_manifest.quote_kind` 在 `_build_snapshot` 被硬编码为 `EXECUTABLE`（`:270`） | `FX.BID_ASK_MISSING`/`FX.BAR_INCOMPLETE`/`FX.PRICE_CONVENTION_UNKNOWN` 仍会拒绝；BOC 参考价还会被误当可执行 |
| option | `price`, `option_chain`, `contract_terms` | `spot`, `contract_list`, `greeks_approximate` | 只有单合约报价；没有 `option.chain`、`contract_terms`、`chain_quality_policy`、`cost_snapshot`、`underlying_quote_at` | `OPTION.CHAIN_INCOMPLETE`/`CONTRACT_TERMS_MISSING`/`COST_SNAPSHOT_MISSING` 仍会拒绝；需要真正采集链与条款 |
| crypto | `price`, `venue` | `spot`, `venue_orderbook` | 只有 ticker；没有 `venue_verified`、`depth_1pct`、`composite_price_venue_count`；`venue_orderbook` 声明与实际不符 | `CRYPTO.VENUE_UNVERIFIED`/`DEPTH_INSUFFICIENT` 仍会拒绝；P1 的加密六期限在 P2 数据之前不可用 |
| futures | `price`, `contract_calendar` | `price`, `contract_calendar` | 仅 CFFEX；SERIES 被拒绝；没有 SHFE/DCE/CZCE/INE/GFEX 规则/合约映射 | 商品期货扩展是真实工作量，不只是配置 |
| bond | `price`, `official_valuation`, `curve`, `cashflows` | 匹配 | 字段基本齐全，但 `observed_at` 用到期日/当前日期有 PIT 缺陷 | P0 修 PIT 后可用 |

**建议**：

- 把 `capabilities` 的定义改为“**本次快照实际提供了该字段的证据**”，由 Provider 在 payload 中显式给出 `capability_evidence`；质量门禁同时校验字段值，而不只校验枚举。
- 删除/修正误导性声明：`AkShareCryptoProvider` 的 `venue_orderbook` 目前没有 orderbook 深度；`AkShareFxProvider` 的 `spot` 没有 bid/ask。
- 对 option/fund/crypto，P0 只修 PIT/字段映射，不要声称“已对齐即可 ELIGIBLE”；它们的完整数据采集应放到独立任务，并明确 P1 对这些资产只能输出 `DEGRADED/RESEARCH_ONLY` 或不输出概率。
- 对 `quote_kind` 做 per-provider 字段（EXECUTABLE/REFERENCE/OFFICIAL_NAV），不要全局硬编码。

---

### 4.6 BLK-06：发布门禁会把“研究概率”清空，六期限产品语义未定义

**代码事实**：

- `decision._safe_avoid`（`decision.py:24-43`）在地区限制/拒绝时清空 `prediction_heads`、`confidence`、`primary_head_code`，返回 `AVOID/INDETERMINATE`；
- `decision._research_only`（`:46-68`）在未晋升/质量降级时同样清空 `prediction_heads`；
- 新模型在 `AssetModelRegistry` 初始状态是 `DRAFT`/`SHADOW`（`models/asset_research.py:923`），而 P1/P2 的新概率模型不可能一开始就 `PROMOTED`；
- `citation_verifier._CANDIDATE_ONLY_KEYS` 把 `probabilities` 视为候选字段（`citation_verifier.py:16-23`）。

**结论**：按现有门禁，PLAN 承诺的“全资产六期限概率”“CN 辖区客观概率研究视图”会被降级为**没有概率的 AVOID/HOLD 空报告**。这不是 UI 问题，而是 schema/门禁语义问题。

**必须先定义**：

- 新增公开产物（例如 `AssetPublicForecast`）与 `ResearchDecision` 解耦：`model_status=SHADOW|PROMOTED`、`visibility=PUBLIC_RESEARCH|PUBLIC_ACTIONABLE`、`execution_disabled=true`、`not_investment_advice`、`model_card_hash`。
- 明确哪些字段在 `DRAFT/SHADOW` 可见：建议仅在 **SHADOW + 模型卡 + 许可/辖区通过** 时展示概率与分位数，且 UI 明确“未晋升、仅研究”；`DRAFT` 不公开。
- 明确 `REGION_RESTRICTED` 下的“客观概率视图”：需要新增 `Actionability`/`Recommendation` 状态（当前 `Actionability` 只有 4 个值：`schemas/asset_research.py:27`），并做合规/法律审批；不能只是把 `prediction_heads` 清空。
- 更新 `citation_verifier` 的 candidate-only 列表，允许公开的 `term_forecasts`/`up_probability` 等字段，同时禁止真正的候选字段（`candidate_decision`/`expected_net_utility`/内部 confidence）。
- 报告章节要能渲染“概率矩阵 + 模型卡 + 免责声明”，而不是把概率当作 candidate 泄漏拒绝。

**验收**：未晋升模型、CN 加密、DEGRADED 资产分别有明确的可见性快照；六期限概率要么可见（带状态/免责声明），要么明确不可见；不能出现“页面空白但任务成功”的第三种状态。

### 4.7 BLK-07：概率头与分位数头可能互相矛盾，统计评估契约也不支持三分类

**计划设计**（`PLAN.md:161-176`）：同时训练“三分类涨跌概率头”和“波动率缩放分位数头”，但输出层只要求概率和为 1、分位数不交叉，没有要求**两个头在同一个期限上相互一致**。

**可能出现的矛盾**：

- 三分类头输出 `P50` 隐含的中间收益，与 `price_quantiles["p50"]` 不一致；
- `P_up=65%`，但 P10–P90 的中位数低于当前价格；
- `directional_up_probability` 与 `P_up + P_flat` 的关系没有定义（`P(R>0)` 不等于 `P(R>τ)`）；
- 不同期限的概率/分位数彼此不构成一条可解释的期限结构（例如 30d 看多、90d 看空，但 P50 路径单调）。

**现有评估也不支持三分类**：

- `evaluation.py:225-233` 的 `_brier` 是多分类 one-hot，但 `_baseline_brier` 只对 `labels[0]` 做二分类；用三分类数据计算 BSS 会得到一个错误基线；
- `_expected_calibration_error` 当前只对真实类概率分桶；计划虽然修正公式，但没有选择“top-label ECE”还是“class-wise one-vs-rest ECE”，两者数值和解释不同；
- `PromotionEvidenceMetrics` 只要求 `brier_skill_score>0`，没有 ECE 阈值、覆盖阈值、每类样本数（`schemas/asset_research.py:501-559`）；
- `forward_shadow_days` 是全局影子天数，不是**每个期限已成熟样本数**；365d 模型可以在没有任何 365d 成熟结果时凭 90 天影子通过晋升门禁（`promotion.py:90-128`）；
- Conformal/CQR 在时间序列上不满足可交换性；计划直接说“覆盖率逼近 80%/50%”，但没有 block conformal、加权 conformal、regime shift 处理或 coverage 的置信区间。

**必须补齐**：

- 统一概率定义：要么从同一个预测分布导出三分类概率（`P_up = P(R>τ)`、`P_flat = P(|R|≤τ)`），要么对分类头和分位头做后验一致性投影，并在模型卡中披露差异；
- 明确 `directional_up_probability` 是**无条件** `P(R>0)`，不是“条件概率”；若保留该字段，UI 必须解释它与 `P_up` 的差异；
- 三分类 Brier/BSS 使用多分类基线（类频率或 climatology），`_baseline_brier` 需重写；
- ECE 明确采用 top-label 或 class-wise，并给出分箱边界、样本量、置信区间；`ECE ≤ 0.06` 只能作为**样本量足够时**的目标，不能对 365d 的 4–8 个独立周期使用；
- 长周期晋升增加“**该期限已成熟 outcome 数 ≥ N**”与“前向影子成熟数 ≥ M”的要求，不能只看全局 shadow days；
- CQR 使用 block/weighted conformal，明确残差只取 `maturity_at <= cutoff_at` 的成熟样本；报告覆盖率及区间宽度；
- 多期限/多资产/多模型的多重比较要做控制（现有 `multiple_comparisons_controlled` 字段只是布尔，需记录方法/试验数/校正结果）。

---

### 4.8 BLK-08：P2 数据可行性、许可、历史与币种宇宙均未建立

**计划诉求**（`PLAN.md:140-151`）：OKX/Binance/Coinbase 公开端点、跨所复合价、Funding/Basis/OI/清算带、MVRV/SOPR/交易所净流、代币解锁、稳定币流动性，至少 1500 天日线 + 180 天 1h/4h。

**仓库事实**：

- 资产研究 source registry 目前只有 `akshare_crypto_okx`（`config/asset_research_approved_manifest.json:99-105`），其他源没有登记；`source_registry.authorize` 会把未登记/未许可源标记为 `BLOCKED`/`UNKNOWN`，质量门禁直接拒绝（`source_registry.py:41-66`）。
- 已有 `data_fetch/providers/binance_vision.py`、`binance_to_mysql.py`：日线默认 `2017-08-01`（`scripts/cryptos/daily/crypto_daily_market.py:50`），小时线默认 `2020-01-01`（`scripts/cryptos/hourly/crypto_hourly_market.py:56`），默认 30 个核心币种（`binance_to_mysql.py:26-58`）。这比计划的 1500 天更完整，但计划没有引用。
- 默认币种池明确排除了 MATIC/FTT/FTM 等退市/更名资产（`binance_to_mysql.py:22-25`）；这会产生**幸存者偏差**，而计划没有定义 PIT 币种宇宙、上市/退市日期、迁移映射。
- 计划说 1d/7d 使用 `1h/4h` 特征，但 WP08 只采集“近 180 天 1h/4h”；1d/7d 模型的训练需要与 1500 天日线同期的 1h/4h 历史，否则训练集只有 180 天，和 365d 标签/长期验证不匹配。
- 计划没有说明 OI 历史、清算数据、链上指标、代币解锁数据的具体供应商、许可、历史窗口与缺失率。公开 OI 端点通常只提供有限窗口；清算/链上实体标签/解锁日历通常是付费或需要 curated 数据。**这些不是“有公开端点”就能解决的**。
- 计划没有说明历史复合价的构造：跨所深度加权只有在实时盘口下才成立；历史回测只能用 OHLC/收盘复合，二者是不同价格基准。评估用中间价还是可执行 bid/ask，也没有定义。
- 计划没有说明数据完整性：`market_data/coverage.py` 已有 HEAD/MIDDLE/TAIL 缺口规划，AGENTS.md 也要求按 instrument/source business key 核对头/中/尾；WP08 只写了“采集 ≥1500 天”，没有覆盖率证据。

**结论**：P2 的数据部分应按“研究 spike”处理：先列出每个指标的真实 source、许可、历史起点/终点、缺失率、PIT 可得性、成本，再决定模型。当前计划把“行业最佳实践”当作已知能力，证据不足。

---

### 4.9 BLK-09：365d 有效样本、晋升门禁与“本次迭代交付”矛盾

**现有晋升门禁**（`promotion.py:90-128`）：

- `sample_count >= 200`；
- `unique_evaluation_days >= 60`；
- `brier_skill_score > 0`；
- `mean_net_utility > 0` 且 `delta_net_utility_ci_lower >= 0`；
- `forward_shadow_days >= 90`（crypto）；
- `POOLED` 还需 `max_instrument_share <= 40%`、`cross_instrument_extrapolation_reviewed`。

**计划事实**（`PLAN.md:169-176`）：

- 4 年单币种只有约 4–8 个完全不重叠的 180d/365d 周期；
- 计划希望 `90d/180d/365d` 用跨币种池化；
- 计划要求单币种权重上限 **≤25%**，但现有门禁是 **≤40%**；这是两个不同契约，必须明确哪个生效；
- 365d 预测在 2026-12 启动后要到 2027-12 才成熟；本迭代内不可能有前向 365d 结果；
- 若只靠历史 OOF，365d 的样本在 BTC/ETH 上约 9 个、多数币种 4–6 个；池化后即使总数过 200，独立时间块/市场状态仍然很少；
- 计划说“若未显著击败基准，输出接近先验的宽区间”，但没有定义“显著”的检验方法（bootstrap? DM? 多重比较?）。

**结论**：

- 365d/180d 不能在本迭代内完成“真实前向验证 + 晋升”；应明确为 **研究输出/影子输出**，不进入 ACTIONABLE。
- 若要保留跨币种池化，必须定义：最小币种数、PIT 宇宙、单币种权重、分组 CV、横截面标准化在折内拟合、N_eff 公式、block bootstrap 长度、多重比较校正。
- 如果 25% 是产品要求，应同步修改 `promotion.py` 和 `PromotionEvidenceMetrics`，并在模型卡中记录；不能两套阈值并存。
- 所有期限（含 1d/7d）都应记录“该期限成熟 outcome 数”；不能用全局 shadow days 代替期限级证据。

---

### 4.10 BLK-10：多智能体 DAG 的运行时、成本、失败、引用与安全均未设计

**计划设计**（`PLAN.md:103-123`）：Wave1 领域智能体并发 → Wave2 多空辩论 → Wave3 情景合成 → Wave4 三视角风控 + 风险总监 + `citation_verifier`。

**缺失的工程契约**：

1. **失败语义**：`asyncio.gather` 默认在第一个异常时取消其余任务；计划没有 `return_exceptions=True`、单 agent timeout、circuit breaker、partial result、DEGRADED 标记。Wave1 一个数据维度失败不应让整份报告失败；Wave2/3/4 失败如何回退到确定性报告，未定义。
2. **并发与限流**：现有只有数据源并发 limiter（`concurrency.py`），没有 LLM 并发限流；4 个领域 agent × 多用户 × 多资产会触发 provider 429。需要 per-provider semaphore、重试/退避、queue、超时、取消。
3. **成本**：默认 `ASSET_RESEARCH_LLM_PER_TASK_TOKENS=30000`、`DAILY_TOKENS=100000`（`settings/asset_research.py:198-238`）。一个 4+2+1+4 DAG、单语言约 10–15 次调用，加上 prompt/evidence，很可能已接近或超过 30k；三语言再乘 3。计划没有逐 wave/逐 agent 预算、缓存、模型分级（fast/deep）、超预算降级。
4. **进度与取消**：现有 task 只有 `progress=10/35/60/100`（`orchestrator.py:1988-2104`），没有 agent 级事件表；前端“执行拓扑进度”没有后端数据。用户取消时，DAG 的 in-flight LLM 调用需要取消/丢弃结果；计划没有 `CancelledError`、lease heartbeat、partial cleanup。
5. **幂等/重试**：任务重试会重复 LLM 调用；计划没有“按 snapshot + prompt version + agent code 缓存/复用”的幂等键；成本会翻倍。
6. **引用校验**：当前 `citation_verifier.verify_section_citations`（`citation_verifier.py:37-67`）只检查 section 的 `evidence_ids` 是否在 allowed 集合；但 `_allowed_evidence_from_payload` 从**同一个报告 payload** 收集 ID（`:101-113`），LLM 只要把伪造 ID 放进 section，就会被加入 allowed 集合——这是**自证**，不是验证。它也不校验正文数字是否等于证据值。
7. **候选字段冲突**：`citation_verifier` 禁止 `probabilities`（`:16-23`）；但 P1/P2 报告需要解释六期限概率，必须允许公开概率字段并区分 candidate-only。
8. **提示注入**：知识库/新闻/链上注释是外部文本；计划没有说明将检索内容作为“数据”而非“指令”、输出 JSON schema、禁用工具调用、内容消毒。RAG 的用户权限/跨租户隔离也未定义。
9. **审计与可复现**：没有记录每个 agent 的 model、prompt version、temperature、seed、prompt hash、token、latency、fallback；`AICallLog` 可复用但未接入 asset research。
10. **多语言**：报告标题 `reports.py:19-110` 是硬编码中文；`ReportSection` 没有 locale；`AssetAnalysisCreateRequest` 没有 locale 字段（`schemas/asset_research.py:852-858`）；`stock_analysis` 的 `language` 字段存在但未使用（`schemas/stock_analysis.py:87`）。计划说三语，但没有后端 i18n 契约。
11. **模型/额度**：没有模型路由、每资产模型选择、Prompt 版本管理、灰度/回滚；plan 只写“专属 Prompt 契约”，不足以实现。

**建议**：多智能体应作为独立 WP，先做“单资产、单语言、标准深度、严格预算”的 MVP；把“四波次 + 三语言 + 多轮辩论”作为后续增强。验收必须包含：单 agent 失败、全 agent 失败、429、超时、超预算、引用伪造、数字篡改、取消、重试、跨租户 RAG 等故障注入。

---

### 4.11 BLK-11：股票并轨不是“新增一个插件”，而是跨公开类型/主数据/报告的改造

计划（`PLAN.md:99`、`TODO.md:28-29`）说“新增 `stock` 资产插件 ... 与旧 `/api/v1/stock-analysis` 双向兼容”。当前仓库中：

- `PublicAssetType` 明确排除 stock：`schemas/asset_research.py:20-21`；API 请求/搜索/历史/证据都使用 `PublicAssetType`（`:810,818,853,864,1208`）。
- `AssetResearchDetails` 联合类型没有 stock：`schemas/asset_research.py:654-662`；`ResearchDecision.asset_details` 无法承载股票详情。
- `reports.py` 的资产大纲只有 bond/fund/futures/option/fx/crypto；`asset_report_outline` 对 stock 会抛 `ASSET_REPORT_OUTLINE_UNKNOWN`（`reports.py:113-118`）。
- `asset_quality_checks._ASSET_QUALITY_CHECKERS` 没有 stock，`dispatch_asset_quality_checks` 默认走 crypto 检查（`asset_quality_checks.py:516-539`）——这是一个隐藏 bug：stock 会被当成 crypto 检查。
- `registry.py` 的插件注册表没有 stock；`master_data.py`/`identity.py` 使用 `PublicAssetType`；`asset_research_approved_manifest.json` 没有 stock source/instruments。
- 前端 `AssetResearchAssetType` 只有六类（`frontend/src/api/assetResearch.ts:3`）；`AssetAnalysisPage` 的资产配置也不含 stock。
- 现有 `StockIdentityDetails` 存在（`schemas/asset_research.py:58-60`），但只是字段定义；没有主数据/权限/来源。
- `stock_compat.py` 顶部明确“legacy stock tables remain authoritative”，只是只读、显式有语义损失；`stock_dual_write.py` 有 OFF/SHADOW/ENFORCE，但没有被 stock 插件使用。
- `stock_signal` 的 outcome 是 1/5/20 日（`stock_signal/outcomes.py:148-157`），不是六期限；`stock_analysis` 的本地行情只取 365 天（`stock_analysis/data_collector.py:380-395`），不足以训练/验证 365d。
- `STOCK_PROFIT_FORECAST_EM/THS` 只有 data-fetch 脚本（`data_fetch/scripts/stocks/daily/stock_profit_forecast_*.py`），DDL 只显式定义 `symbol/name/data_date` 等，其他列靠动态 ALTER；仓库中**没有服务层读取这两个表**。`data_date` 是抓取日，不是一致预期的公告/修订时点；历史深度取决于脚本部署时间，不是 4 年。
- `stock_analysis` 的 13 阶段是另一套权威；如果 asset research 再算一套股票概率，会出现“同一股票、两个信号、两个目标价、两个 outcome 历史”。

**结论**：IT209-08 至少应拆成：

1. stock 主数据/身份/来源注册（`PublicAssetType`、master data、manifest、source registry）；
2. stock 历史行情/财务/一致预期的 PIT 数据接入（含长历史、修订/公告时点）；
3. stock 六期限模型与 legacy `stock_signal`/`stock_analysis` 的权威关系；
4. 旧 `/api/v1/stock-analysis` 兼容/双写/迁移；
5. 前端 stock 页面的结果与模型卡；
6. 旧 1/5/20 outcome 与新期限 outcome 的并存/迁移。

或者明确**不做 stock 并轨**，只让 stock 继续走现有链路；不要把“新增插件”写成一行任务。

---

### 4.12 BLK-12：依赖、模型产物、测试与验收链路未设计

1. **依赖**：`pyproject.toml` 已声明 `purgedcv>=0.1.0`，锁文件有 `purgedcv==0.1.3`；`scikit-learn==1.9.0` 只是 `purgedcv` 的传递依赖（`config/requirements-prod.lock:304-305`）；没有 `lightgbm`、`arch`、`venn-abers`、`mapie`/conformal 库。计划写“LightGBM / HistGradientBoosting”“GJR-GARCH”“Venn-Abers / Conformal”，但没有依赖任务/锁更新。`check_deps_sync.py` 会要求同步。
2. **模型产物**：没有 artifact 存储/加载/校验/回滚；`AssetModelRegistry` 只有哈希，不是 artifact store；计划说“热插拔”，但没有路径。训练/推理分离、启动加载、缓存、版本固定、离线测试都缺失。
3. **训练数据/标签**：没有标签生成器（见 BLK-02）；没有全量回放/特征仓；没有数据快照哈希；没有训练种子/环境记录。
4. **测试**：TODO 只有 IT209-17 一个笼统的“全链路测试”；没有逐任务验收。没有：
   - Provider payload 离线夹具（当前 Provider 直接调用 AkShare，测试需要 monkeypatch）；
   - 六期限概率/分位数不变量测试（含概率和、单调、NaN、边界）；
   - PIT 篡改测试（K 线/FX/债券/基金/期权/加密）；
   - 三分类 ECE/BSS 公式基准；
   - 校准/覆盖率的已知分布合成测试；
   - LLM 单 agent 失败/超时/429/超预算/引用伪造/数字篡改；
   - 前端 Playwright（外部源/LLM 全部 mock）；
   - 迁移/ORM drift/SQLite+MySQL+PostgreSQL；
   - 训练产物的确定性/可复现测试。
5. **工程门禁**：计划写“单文件不超过 600 行”，但仓库 `large_file_ratchet.py:36` 的 `NEW_FILE_LINE_LIMIT=1000`；现有 `orchestrator.py` 基线 3044 行（`large_file_baseline.json:17`），当前 3026 行。P0 把 LLM 接入编排器很可能超过 3044，必须先抽出 `report_generation.py`/`llm_report_service.py`，否则棘轮直接失败。
6. **范围/项目管理**：TODO 没有 owner、估算、依赖图、阻塞项、验收标准；18 项任务没有一项标注“前置依赖”。这是一个跨三个方向的计划，不能只靠一张 bullet 清单。

## 5. 重要问题（高严重度，需在对应任务中修正）

### 5.1 P0 相关问题

| ID | 问题 | 证据/影响 | 必须的修改 |
|---|---|---|---|
| H-01 | 持仓上下文自动创建缺数量字段 | `PositionContextCreateRequest` 要求 `long_quantity/short_quantity`（`schemas/asset_research.py:825-831`）；后端校验 LONG 必须 `long_quantity>0` 且 `short_quantity=0`（`orchestrator.py:2684-2700`）；前端没有数量输入（`AssetAnalysisPage.vue` 仅 `form.positionContext`），API wrapper 也没有 `createPositionContext` 方法 | 增加 long/short 数量输入、`as_of_at`/`expires_at`、提交时创建快照并回填 `position_context_snapshot_id`；FLAT/UNKNOWN 用 0；不要自动用默认 0 创建 LONG/SHORT，否则仍 422 |
| H-02 | 模型卡不可公开获取 | 模型卡 API 是 `admin/model-cards/{registry_id}`（`api/asset_research.py:570-577`），需要 admin；结果里没有 registry_id；`ModelCardPanel` 只接收 `model_card=null` | 新增按 prediction/head 的公共模型卡投影（或把 `model_card_hash` 嵌入结果），明确 SHADOW vs PROMOTED 的可见性；扩展现有 `AssetModelCardResponse` 字段 |
| H-03 | LLM 预算护栏仍不能“真实” | `llm_report_generator.py:60-64` `used_tokens=0`；`llm_guardrails` 只有一个 `used_tokens` 同时用于日/月；`AIBudgetService` 只有日级、用户级（`budget.py:79-128`）；没有 pre-call 预留/并发控制；`AICallLog` 写入是异步队列，读取可能滞后 | 复用 `AICallLog` 按 `service_name=asset_research` + 日/月窗口查询；把 `check_token_budget`/`check_cost_budget` 改为分别接收 daily/monthly used；增加原子预留/核销、并发锁、失败调用记录；明确系统/用户配额 |
| H-04 | 成本快照与 outcome 评分不足 | `_frozen_cost_snapshot` 只接受 `total_cost_rate`；`outcomes` 评分是 LONG/SHORT/NEUTRAL 方向收益，不是三分类；债券票息、期货展期、加密资金费率未进入 | 建立 server-owned `AssetCostModel`（按资产/venue/合约；maker/taker、spread、commission、tax、funding、roll、accrued）；为六期限三分类新增 outcome kind/label evaluator；`EXPIRY_CAPPED` 入库 |
| H-05 | ECE 修复需配套三分类 BSS/测试 | `evaluation.py:249-267` ECE 错误已确认；`_baseline_brier` 只按 `labels[0]` 二分类（`:231-233`）；`PromotionEvidenceMetrics` 没有 ECE 阈值 | 明确 top-label/class-wise ECE；修正多分类 baseline Brier/BSS；加入已知分布单测、分箱边界、样本量/CI；若新增 ECE≤0.06 晋升门槛，同步改 promotion/schema/测试 |
| H-06 | 报告仍是占位模板，LLM 未接通，locale 未定义 | `reports.py:168-189` 10+ 章节同一段文本；`orchestrator.py:2138-2149` 只做确定性渲染；`reports.py` 标题中文；`AssetAnalysisCreateRequest` 无 locale/depth | 把 LLM 生成做成独立 service（避免 orchestrator 膨胀）；按资产提供章节模板与降级文本；为报告标题/正文增加 locale；`ReportSection` 增加 locale/section 版本 |
| H-07 | 六期限结果没有 API/持久化落点 | `AssetAnalysisResultResponse` 单 prediction/decision；`AssetSignalHistoryItem` 单 decision；`AssetSignalSummary` 单 head；前端无字段可渲染 | 见 BLK-01；新增 `forecast_batch_id`/`term_forecasts`/按期限 summary；保持旧字段兼容；给出 OpenAPI 示例 |
| H-08 | 前端工作台缺数据与交互契约 | 只有 FuturesPanel/BondPanel；Crypto/Fx/Fund/OptionPanel 不存在；扇形图需要历史 K 线，但结果不返回历史；任务只有粗粒度 progress；无 agent 拓扑/取消/重试 UX | 新增 `MultiHorizonForecastPanel` 所需 API（历史 K 线 + 六期限点 + 模型卡 + 状态）；增加 agent 事件/进度；六期限选择器；错误/空态/研究标签；a11y |

### 5.2 P1 相关问题

| ID | 问题 | 证据/影响 | 必须的修改 |
|---|---|---|---|
| H-09 | P1 请求没有 research depth/debate mode/locale | `AssetAnalysisCreateRequest` 只有 asset/canonical/horizon/position/request_options（`schemas:852-858`）；`request_options` 是自由 dict，无法校验 | 增加 typed `research_depth`（fast/standard/deep）、`debate_rounds`、`locale`；加入 decision input hash；前端表单 |
| H-10 | 六期限与单方向决策冲突 | `ResearchDecision` 单 `normalized_direction`/`recommendation`；`plugins/base.py:167-229` 用 `domain_signal_score` 生成方向；没有“主期限/期限结构”策略 | 定义主期限（如 30d）或按期限输出 view；多期限分歧时输出 `TERM_DEPENDENT/NEUTRAL`；把概率驱动写入决策；报告解释 |
| H-11 | P1 数据历史不足以训练/评估六期限 | stock 行情只取 365 天（`data_collector.py:381-383`）；futures/fx/bond/fund/option 没有六期限历史特征仓；`fund` 历史空、`option` 无链历史 | 每类资产建立历史 PIT 特征/标签；或明确 P1 仅交付规则基线，不训练 GBDT |
| H-12 | RAG 未定义权限/时点/证据 | `rag_service` 存在，但计划只说可选检索；没有用户绑定、租户隔离、as-of cutoff、evidence_id、prompt injection 处理 | 定义 RAG 检索 scope、时间过滤、chunk metadata、引用 ID、权限失败降级；把检索内容当数据，不当指令 |
| H-13 | 股票并轨缺主数据/来源/报告/前端 | 见 BLK-11；`PublicAssetType`、`AssetResearchDetails`、`reports.py`、`asset_quality_checks`、registry、manifest、frontend type 均无 stock | 拆出 stock 主数据/来源/模型/兼容任务；或取消并轨 |
| H-14 | 股票历史/盈利预测 PIT 不成立 | `STOCK_PROFIT_FORECAST_EM/THS` 只有 data-fetch 脚本、无服务；DDL 只有 `symbol/name/data_date` + 动态列；`data_date` 是抓取日，非公告/修订时点；历史深度取决于部署 | 建立 stock 数据服务与 vintage 归档；记录 `published_at/available_at`；明确一致预期历史不可得时不用作 180/365d 训练特征 |
| H-15 | P1 多智能体没有失败/成本/进度设计 | 见 BLK-10；尤其 `asyncio.gather` 无 `return_exceptions`、无 per-agent timeout、无 budget、无 event table | 先做单资产/单语言 MVP；加故障注入验收；把 LLM 并发限流与预算预留纳入 IT209-09/10 |
| H-16 | 现有发布门禁会清空概率 | `_safe_avoid`/`_research_only` 清空 `prediction_heads`；新模型初始 SHADOW | 见 BLK-06；新增公开 forecast 状态/可见性；合规审批 |

### 5.3 P2 相关问题

| ID | 问题 | 证据/影响 | 必须的修改 |
|---|---|---|---|
| H-17 | 数据源许可/注册缺失 | 只有 `akshare_crypto_okx` 在 manifest；Binance/Coinbase/链上/解锁未登记；`source_registry` 直接阻断 | 每个新 source 先加 manifest/registry（license_status、allowed_uses、jurisdictions、attribution、retention）；做许可审查 |
| H-18 | 现有 Binance 管道未被利用/训练窗口矛盾 | 日线 2017-08、小时 2020-01、30 币种（`binance_to_mysql.py:26`、`crypto_daily_market.py:50`、`crypto_hourly_market.py:56`）；计划只 180 天 1h/4h | 直接复用/扩展现有管道；1d/7d 训练使用同期 1h/4h；明确存储/查询接口；避免新 collector |
| H-19 | 币种宇宙/幸存者偏差 | 默认池排除 MATIC/FTT/FTM（`binance_to_mysql.py:22-25`）；无 PIT listing/delisting、迁移映射 | 建立 PIT 宇宙：上市/退市日、symbol 变更、退市资产历史；在模型卡披露幸存者偏差 |
| H-20 | 长周期样本/门禁冲突 | 365d 4–8 个独立周期/币种；现有 sample≥200/shadow90/单币种 40%；计划 25% | 明确 long-horizon 只研究/影子；最小币种数/权重/分组 CV/N_eff；若要 25% 同步改 promotion；增加期限级成熟 outcome 门槛 |
| H-21 | 链上/衍生品特征可得性未证实 | OI/清算/链上净流/巨鲸/解锁等公开历史窗口与许可未列出；计划只有“优先复用生态公开行情” | 做 source × indicator 矩阵（source、license、history start、frequency、coverage、PIT、cost）；缺失保持 None+ReasonCode；不要把缺失率高的特征当核心 |
| H-22 | 复合价/执行价语义 | 跨所深度加权只适用于实时盘口；历史回测只能用 OHLC/收盘；评估用中间价会低估成本 | 定义实时 composite mid vs 历史 composite close；评估用可执行 bid/ask + 成本；记录 venue 权重/异常处理 |
| H-23 | 训练/产物/漂移未设计 | 无 artifact store、retrain cadence、drift action、rollback；`drift.py` 只有轻量 monitor | 定义离线训练、artifact 校验/加载、模型注册、定期重训、漂移告警/暂停、回滚；模型卡记录 |
| H-24 | 合规双视图未落地 | `compliance.py` 对 CN FX/crypto 只返回 REGION_RESTRICTED；`decision.py:177-186` 变 AVOID、清空 heads；没有“概率研究”状态 | 合规/法律确认；新增 visibility/actionability 状态；禁用词过滤（多语言）；报告免责声明；源 jurisdiction 登记 |
| H-25 | 调度重复/00:10 时点风险 | 已有 `AssetResearchScheduleRunner`/`OutcomeRunner`（租约、heartbeat）；计划又写每日 UTC 00:10；00:10 可能早于数据落盘 | 复用现有 schedule/outcome workers；把 00:10 作为 source SLA + retry；按 bar close/availability 而非固定分钟；补数据延迟/补跑/幂等 |

### 5.4 跨域/工程问题

| ID | 问题 | 证据/影响 | 必须的修改 |
|---|---|---|---|
| H-26 | 依赖声明/锁不同步 | `lightgbm`/`arch`/`venn-abers`/conformal 库未在 pyproject/lock；`scikit-learn` 仅传递依赖；`purgedcv` 已存在 | 明确算法选型（优先 sklearn HistGradientBoosting 可避免 LightGBM）；新增 `arch` 或自实现 GARCH；`Venn-Abers` 选库/自实现；更新 prod/dev lock 与 `check_deps_sync` |
| H-27 | 大文件棘轮冲突 | `large_file_ratchet.py:36` 新文件上限 1000，计划写 600；`orchestrator.py` 基线 3044/当前 3026；P0 接入 LLM 很可能超基线 | 先抽 `llm_report_service.py`/`report_generation.py`；明确“新文件≤600”是团队更严格目标而非仓库门禁；给 orchestrator 行数预算 |
| H-28 | i18n 只覆盖前端 | `check_i18n_coverage.py --strict --cjk-only` 只扫 `src/frontend/src`（当前 0 CJK violations）；报告标题/后端 prompt 中文不受该门禁 | 为后端报告标题/报告模板建立 message catalog/locale；前端三语 key；LLM prompt 按 locale；`stock_analysis.language` 真正传入 |
| H-29 | 数据平面重复 | asset research providers 直连 AkShare；market_data store 有 PIT 本地查询；data_fetch 有 MySQL 仓库；计划再加 CryptoDataCollectorV2 | 选一个 canonical data plane；asset research 通过 market_data query 或共享 feature store；明确 raw snapshot 大小/存储（1h 1500d JSON 不可行） |
| H-30 | 缺 feature flag/灰度/回滚 | 计划直接打开七类资产/多智能体；没有 per-asset/per-horizon 开关 | 增加 `ASSET_RESEARCH_*` flags：forecast enable、agent enable、locale、asset types；SHADOW→PROMOTED 灰度；kill switch |
| H-31 | 缺监控/SLO/告警 | 计划只有 Prometheus 成本/Token 指标；无数据新鲜度、覆盖率、校准漂移、任务延迟、LLM 失败率、模型异常告警 | 增加 metrics/dashboard/alert：source freshness、coverage gaps、PIT violations、calibration drift、fallback rate、task latency、cost |
| H-32 | 缺安全/隐私评审 | 新外部 API/链上/LLM/RAG/模型产物；没有 prompt injection、artifact pickle、RAG 跨租户、报告 XSS、密钥管理说明 | 安全评审：allowlist、TLS、secrets、prompt injection、output sanitization、safe artifact format、RAG ACL |
| H-33 | 缺范围/估算/依赖图 | TODO 18 项无 owner/estimate/dependency；P1/P2 交叉依赖未标 | 在 TODO 增加列：前置任务、验收标准、证据、owner、预计工作量；明确 P0→P1→P2 的 gate |
| H-34 | 缺文档/验收模板 | IT209-18 只写“文档导航、门禁复核、验收报告归档”；没有 ACCEPTANCE 模板 | 参考现有 iteration 的 ACCEPTANCE/TODO 结构；每个 WP 有独立证据文件 |

## 6. 逐任务评审（IT209-01..18）

| 任务 | 计划意图 | 结论 | 必须修改/补充 |
|---|---|---|---|
| IT209-01 | Provider 能力/字段/商品期货覆盖 | **REVISE** | 不能只改 capability 名；fund 需 `official_nav`/`fee_schedule`/`holdings_as_of` + 历史 NAV；fx 需 calendar + price_convention + snapshot bid/ask + `quote_kind=REFERENCE/EXECUTABLE`；option 需真实 chain/terms/cost/underlying timestamp；crypto 需 venue_verified/depth/composite；futures 需 SHFE/DCE/CZCE/INE/GFEX 的合约/规则 API 矩阵与连续合约语义 |
| IT209-02 | PIT 时点戳 + cost_snapshot | **REVISE** | 删除 `min(upstream, cutoff)`；引入 `ObservedFact(observed_at/published_at/available_at/retrieved_at/source_vintage)`；日线 bar close 可用；FX/债券/基金/期权/加密分别修；历史 cutoff 只读归档；cost 模型按资产拆分 |
| IT209-03 | ECE + 股票概率归一/评分/目标价 | **CONDITIONAL PASS** | ECE 公式正确但需选定 top-label/class-wise；修多分类 BSS baseline；`softmax` 只是归一化不是校准；连续评分需定义缺失/分位/winsorize；目标价 P50/P25–P75 与旧 20d signal 的映射要明确 |
| IT209-04 | LLM 接入 + 真实预算 | **CONDITIONAL PASS** | 需要独立 `llm_report_service` 避免 orchestrator 膨胀；预算按日/月/任务拆分、原子预留、并发/重试/失败日志；fallback 四级要有测试；locale 报告 |
| IT209-05 | 前端持仓上下文 + 模型卡 | **REVISE** | 增加 long/short 数量、as_of/expires、API 方法、提交时创建快照；公共模型卡接口/权限/字段；不能只自动调用 |
| IT209-06 | 六期限日历 + Schema/迁移 | **REVISE** | 先做 BLK-01 的 forecast batch/term forecast 数据模型；日历由来源 sessions 生成，不硬编码 252/260；`EXPIRY_CAPPED` 入库；stock 类型/详情/报告 outline；API/result/history/summary |
| IT209-07 | 波动率锥/校准/分位数 | **REVISE** | 明确“基线”还是“校准”；无训练/标签/产物链路；概率头与分位头一致性；CQR/Calibration 的样本与 fold；模型 artifact |
| IT209-08 | stock 插件/六期限 | **REVISE** | 见 BLK-11；主数据、来源、报告、质量检查、前端、legacy 双算、365d 历史、盈利预测服务/PIT 全部缺失 |
| IT209-09 | 4 波次多智能体 | **REVISE** | 先做单资产/单语言/标准深度 MVP；失败/超时/取消/预算/并发/进度/幂等/审计/引用；替换股票 13 阶段需回归与兼容方案 |
| IT209-10 | 七类资产 Prompt + 引用校验 | **CONDITIONAL PASS** | 修 citation verifier 的自证漏洞；数字级校验/结构化 slots；RAG 权限/as-of；locale；prompt 版本/模型版本；候选字段与公开概率字段分离 |
| IT209-11 | 前端 fan chart/矩阵/四面板 | **REVISE** | 先有 API（历史 K 线、term forecasts、模型卡、agent 进度）；ECharts 图表无障碍/数据表；加密 log 轴/精度；三语；空态/研究标签 |
| IT209-12 | CryptoDataCollectorV2 | **REVISE** | 复用 Binance Vision/本地 market data；先登记 source/license；定义币种宇宙/上市退市/复合价/执行价；1h/4h 训练窗口与 1d 同期；完整性/缺口证据 |
| IT209-13 | Funding/Basis/OI/链上/解锁 | **REVISE** | 每个特征要有 source/license/history/frequency/PIT/coverage；OI/清算/链上/解锁可能不可得；缺失 None+reason；不要承诺全 4 年 |
| IT209-14 | 三尺度 Direct Multi-Horizon | **REVISE** | 先有标签/训练/artifact；GARCH 依赖 `arch` 或自实现；分类/分位一致性；池化/分组 CV；class imbalance；长周期模型只研究 |
| IT209-15 | Purged CV/池化/校准/模型卡 | **REVISE** | 复用 `evaluation.py`/`promotion.py`；pooled group CV/折内 scaler；200 样本/90 天影子 vs 365d；25% vs 40%；N_eff/block bootstrap/多重比较；期限级成熟 outcome |
| IT209-16 | Crypto 6 期限研报/合规/影子调度 | **REVISE** | 没有 `CryptoReportOutline`；用 `reports.py` crypto 大纲；复用 schedule/outcome workers；合规概率视图需新状态/法律；长周期只影子 |
| IT209-17 | 全链路测试 | **CONDITIONAL PASS** | 需要具体测试矩阵：PIT（六资产）、概率不变量、ECE/BSS、CQR coverage、LLM 故障、前端 mock、迁移；不是一句“全链路” |
| IT209-18 | 文档/门禁/验收归档 | **CONDITIONAL PASS** | 补 ACCEPTANCE 模板、逐 WP 证据、README 状态更新；门禁基线（deps/large file/i18n/ORM drift）先确认 |

---

## 7. 建议的重构方案

### 7.1 分批交付（推荐）

**209A：P0 断链修复（可立即启动，1 个批次）**

目标：恢复当前六类资产的可采集、可质量评估、可评分、可报告、前端可提交；**不新增六期限概率**。

必须完成：

1. PIT 证据契约（BLK-04）与 Provider 修复；
2. capability/quality 字段真实补齐（至少 fund/fx；option/crypto 明确 DEGRADED 或延后）；
3. ECE 修复 + 多分类 BSS baseline；
4. 持仓上下文（数量/API/快照）与公共模型卡；
5. LLM 报告接通 + 日/月预算/预留/并发；
6. 每项都有离线夹具/单测/回归测试。

**209B：P1 数值底座 MVP（需先补契约）**

目标：同一快照生成六期限**规则基线**（波动率锥 + 成本带 + 历史分位），明确“baseline/uncalibrated/shadow”；不替换股票 13 阶段、不做七资产 GBDT。

必须完成：

1. 资产目标规范表（BLK-03）；
2. forecast batch/term forecast 持久化 + API（BLK-01）；
3. 来源日历 + `EXPIRY_CAPPED`；
4. 发布可见性（BLK-06）；
5. 六期限 UI（fan chart/概率矩阵/模型卡/状态）；
6. PIT/概率不变量/边界测试。

**209C：P1 多智能体研报（独立批次）**

目标：在 209B 的数值之上，先做 crypto + stock 两类、单语言、标准深度；严格预算/失败/进度/引用；不承诺七类资产/三语/多轮辩论一次完成。

**209D：P2 数据与模型研究 spike**

目标：先做 source/license/history/coverage 矩阵；复用 Binance Vision；先 BTC/ETH 的 1d/7d/30d；90/180/365 只做历史 OOF + 宽区间研究输出；不做前向晋升。

**209E：P2 长周期影子**

目标：真实成熟样本积累、模型卡、漂移/重训；365d 前向验证跨年度，单独验收。

### 7.2 建议新增的任务（相对当前 18 项）

| 新任务 | 内容 | 前置 |
|---|---|---|
| IT209-00A | 资产目标收益/价格基准/成本/期限规范（七类资产） | 无 |
| IT209-00B | PIT ObservedFact 契约 + 篡改测试矩阵 | 无 |
| IT209-00C | ForecastBatch/TermForecast/Outcome/Registry 数据模型 + 迁移 + API | 00A |
| IT209-00D | 发布可见性/概率研究状态/模型卡公共投影 | 00C |
| IT209-00E | 标签生成器 + 历史特征仓 + 训练/校准/artifact 基础 | 00A/00B |
| IT209-00F | 多分类 BSS/ECE/CQR coverage 评估与晋升门槛扩展 | 00E |
| IT209-00G | 多智能体运行时（预算/并发/失败/进度/幂等/审计） | 00D |
| IT209-00H | 三语报告 catalog（后端标题 + prompt + 前端 key） | 00D |
| IT209-00I | Stock 主数据/来源/legacy 权威关系/兼容 API | 00C |
| IT209-00J | Crypto PIT 宇宙/上市退市/迁移 + 完整性覆盖 | 00B |
| IT209-00K | Crypto source/license 矩阵 + 历史窗口/缺失率 spike | 00J |
| IT209-00L | 长周期样本政策 + 影子/晋升/披露 | 00F |
| IT209-00M | Feature flag/灰度/kill switch/监控告警 | 00D |

### 7.3 建议的退出标准（Gate）

**209A Exit（P0）**

- 代表性夹具覆盖六类资产：`capabilities` 与真实字段一致；至少 fund/fx 可达 ELIGIBLE，option/crypto 明确 REJECTED/DEGRADED 原因，不是“伪 ELIGIBLE”；
- PIT：对 cutoff 后 K 线/报价/资金费率/链上字段篡改，预测哈希 0 变化；日线当日 bar 不进入特征；FX 历史 cutoff 不使用实时价；
- cost_snapshot：到期 outcome 不再 100% `OUTCOME_COST_SNAPSHOT_MISSING`；至少一个资产端到端 SCORED；
- ECE 已知分布基准通过；三分类 BSS baseline 正确；
- 前端 LONG/SHORT 持仓带数量可提交；模型卡非 null；
- LLM 报告实际调用；日/月预算真实累计；超预算/超时/429/引用失败均降级到确定性报告；
- 全量 `ruff`/`mypy`/`pytest -m "not e2e"` 绿；前端 typecheck/lint/test/build 绿；大文件门禁不回归。

**209B Exit（P1 MVP）**

- 同一 task/snapshot/cutoff 一次生成六期限；每个期限有 model/version/calibration hash/训练 cutoff/cost/expiry；
- 概率和=1（1e-6）、分位数单调、无 NaN、无负价格、无交叉；概率/分位一致性在允许误差内；
- 所有期限显示“SHADOW/未晋升/研究用途”或明确不可见；CN 加密/FX 概率研究视图按合规状态显示；
- 日历来自 source sessions；股票/期货/期权到期截断正确；
- 前端 fan chart/matrix 有历史 K 线、数据表/aria、三语 key；
- 旧 API 兼容；无第二套真相。

**209C Exit（多智能体）**

- 单 agent 失败/超时/429/超预算/取消/重试/伪造引用/数字篡改全部有测试；
- 每个 agent 有 model/prompt version/token/latency/fallback 日志；预算不超；
- 任务进度可持久化、可取消、可重试；租约 heartbeat 正常；
- RAG 权限/租户/as-of/引用验证通过；
- 三语至少 en-US/zh-CN 的真实输出；ja-JP 可后置。

**209D Exit（P2 研究）**

- source/license/coverage 矩阵有证据；所有新 source 在 registry 中；
- PIT 宇宙含退市/更名；覆盖头/中/尾缺口；全历史按 AGENTS.md；
- BTC/ETH 1d/7d/30d 模型有 OOF/校准/模型卡；90/180/365 只研究输出；
- 长周期明确“未前向验证/不晋升”；不出现“行业最佳”无证据措辞。

**209E Exit（长周期影子）**

- 90 天影子 + 期限级成熟样本；覆盖率/校准/漂移/回滚；人工审批（model_quality/product/compliance/data_license/security）后晋升。

## 8. 需要产品/架构负责人确认的开放问题

以下问题不确认，P1/P2 的实现会出现方向性返工：

1. **顶层决策的主期限**：六期限概率矩阵之外，顶部 `recommendation`/`trade_intent` 应该绑定 30d、用户选择的期限，还是保留旧 20d？如果六期限方向不一致，产品希望看到什么？`TERM_DEPENDENT` 是否是合法状态？
2. **每类资产的“上涨/震荡/下跌”定义**：是否统一为含成本总回报？债券是否含票息/应计？期货是否含展期？期权是权利金还是标的？基金是 NAV 还是场内价格？加密是现货还是永续？
3. **未晋升概率是否可见**：SHADOW 模型能否在 UI 显示概率与分位数？如果显示，标签、免责声明、模型卡、合规审批是什么？如果不可见，P1 的新模型上线时用户实际能看到什么？
4. **CN 辖区的概率研究视图**：外汇/加密的“客观概率分布”是否属于合规允许的研究展示？需要法务确认；`Actionability` 是否新增状态？报告禁用词如何多语言实现？
5. **365d 的交付语义**：是研究输出、影子输出，还是可行动结论？是否接受“本迭代内无法前向验证，最早 2027-12 成熟”？是否接受长期只显示宽区间/低置信？
6. **加密池化的最小宇宙与权重**：单币种 25% 还是 40%？最少多少币种？是否接受退市/更名资产进入训练集？数据许可是否允许保存/派生/展示？
7. **成本与延迟预算**：单次多智能体报告可接受多少 token/金额/延迟？三语是否同一次生成，还是按需翻译？每用户/每日配额？
8. **依赖与产物治理**：是否允许新增 LightGBM/`arch`/Venn-Abers 依赖？模型 artifact 存哪里、多大、如何回滚？是否接受 sklearn HistGradientBoosting 替代 LightGBM？
9. **历史恢复口径**：AGENTS.md 要求“从实际起点到当前”的完整恢复；P2 的 ≥1500 天是训练窗口还是存储/恢复范围？BTC/ETH 是否要回溯到交易所/数据源实际起点？数据源保留限制如何记录？
10. **股票权威**：stock 新插件与 `stock_signal`/`stock_analysis` 谁是权威？旧 `/api/v1/stock-analysis` 是保留、代理还是废弃？旧 1/5/20 日 outcome 与新六期限如何并存？
11. **既有迭代 192 的证据**：当前迭代 192 仍有“G4 真实影子观察 60 个交易日待积累”（`docs/iterations/README.md:53`）。P1/P2 的晋升是否要等待该证据？能否复用已有 SHADOW 记录，而不是重新起算？
12. **报告语言**：报告标题/章节是后端本地化还是前端映射？`zh-CN/en-US/ja-JP` 是否都需要 LLM 原生生成？ja-JP 能否后置？

---

## 9. 评审限制

1. 本评审未运行真实 AkShare/OKX/Binance/Coinbase/链上数据源，无法确认当前字段/历史窗口/许可是否仍可用；相关结论均以仓库代码/配置为准，并要求实现前 spike。
2. 本评审未调用真实 LLM，无法验证具体模型的 JSON 稳定性、时延、成本、越狱/注入行为；多智能体结论是设计层面。
3. 本评审未运行完整测试套件；对“现有门禁是否绿”的判断以代码/配置和抽样检查为准，实施前应重新跑基线。
4. 本评审不构成法律意见；辖区、数据许可、加密展示需法务/合规确认。
5. 本评审未阅读仓库内其他评审报告；若其他评审发现与本文重复或冲突，应以代码事实和产品决策为准，而不是评审数量。

---

## 10. 证据索引（按主题）

### 10.1 数据模型/发布门禁

- 单 prediction/单 horizon：`src/backend/app/models/asset_research.py:743-758`
- run 单 prediction CHECK：`src/backend/app/models/asset_research.py:578-613`
- outcome 唯一键/状态：`src/backend/app/models/asset_research.py:811-870`
- 模型注册表：`src/backend/app/models/asset_research.py:873-933`
- `ResearchDecision` 单方向/单 horizon：`src/backend/app/schemas/asset_research.py:672-706`
- 结果单 decision：`src/backend/app/schemas/asset_research.py:1079-1085`
- `PublicAssetType` 排除 stock：`src/backend/app/schemas/asset_research.py:20-21`
- `AssetResearchDetails` 无 stock：`:654-662`
- `MaturityReason` 无 EXPIRY_CAPPED：`:33-43`
- `Actionability` 四种状态：`:27`
- 持仓上下文请求/校验：`:825-831`、`orchestrator.py:2684-2700`
- 发布门禁清空 heads：`decision.py:24-43`、`:46-68`、`:177-186`

### 10.2 Provider/质量/PIT

- required capabilities：`plugins/base.py:586-595`
- 质量门禁：`plugins/base.py:95-128`
- fund 质量字段：`plugins/asset_quality_checks.py:143-199`
- fx 质量字段：`:418-461`
- option 质量字段：`:330-404`
- crypto 质量字段：`:464-513`
- futures CFFEX：`providers/akshare.py:360-433`
- fund 无历史/字段：`providers/akshare.py:821-890`
- fx 无 calendar/quote_kind：`:936-1011`、`_build_snapshot` `:270`
- option 单报价/now：`:1056-1154`
- crypto 单报价/now：`:1169-1249`
- observations 丢弃 cutoff 后字段：`:184-185`
- 日线 row_date<=cutoff：`:303-328`
- 日线 observed_at=午夜：`:211-221`
- 债券 observed_at=到期日：`:604-606`
- 基金 observed_at=午夜：`:930-933`

### 10.3 评估/校准/门禁

- ECE 当前实现：`evaluation.py:249-267`
- 多分类 `_brier`/二分类 baseline：`:225-233`
- purgedcv 已用：`:18`、`pyproject.toml:39`
- 晋升门禁：`promotion.py:69-148`
- 35d/90d 影子：`:120-122`
- pooled 40%：`:123-127`
- 模型卡：`model_cards.py`、`schemas/asset_research.py:796-806`
- 漂移：`drift.py`
- LLM 预算：`llm_guardrails.py:49-86`、`llm_report_generator.py:60-64`
- AICallLog：`models/ai_call_log.py`、`ai_observability/budget.py:79-128`

### 10.4 股票

- 双 Sigmoid：`stock_signal/decision_policy.py:99-101`
- 1/5/20 outcome：`stock_signal/outcomes.py:148-157`
- 13 阶段串行：`stock_analysis/analysis_engine.py:183-209`
- 模块/语言：`pipeline.py:52-61`、`schemas/stock_analysis.py:87`
- 硬编码评分：`pipeline.py:1027-1029`
- 目标价正则 fallback：`signal.py:38,66-68`、`analysis_engine.py:211-220`
- 365 天本地历史：`data_collector.py:380-395`
- 股票兼容层：`stock_compat.py:1-32`
- 盈利预测脚本：`data_fetch/scripts/stocks/daily/stock_profit_forecast_em.py`、`...ths.py`

### 10.5 前端

- 持仓提交：`AssetAnalysisPage.vue:1044-1046`
- 模型卡 null：`:297-300`
- 只有 Futures/Bond 面板：`:288-296`
- API 类型六类：`src/frontend/src/api/assetResearch.ts:3`
- 无 position context 方法：`assetResearch.ts:232-333`
- ModelCardPanel 字段：`components/asset-research/ModelCardPanel.vue:47-56`
- i18n 门禁基线 0 CJK：`scripts/dev/check_i18n_coverage.py --strict --cjk-only`

### 10.6 数据/依赖/工程

- 既有 Binance 日线/小时线：`data_fetch/providers/binance_to_mysql.py:26`、`scripts/cryptos/daily/crypto_daily_market.py:50`、`scripts/cryptos/hourly/crypto_hourly_market.py:56`
- 默认币种排除退市：`binance_to_mysql.py:22-25`
- source registry：`services/asset_research/source_registry.py:41-66`
- 加密仅 OKX 许可：`config/asset_research_approved_manifest.json:99-105`
- coverage HEAD/MIDDLE/TAIL：`services/market_data/coverage.py`
- market data local store：`services/market_data/store.py`、`query_service.py`
- 大文件棘轮 1000：`scripts/ci/large_file_ratchet.py:36`
- orchestrator 基线 3044：`scripts/ci/large_file_baseline.json:17`
- LLM 预算默认：`app/settings/asset_research.py:166-238`
- 依赖锁：`config/requirements-prod.lock`（purgedcv 0.1.3、scikit-learn 1.9.0；无 lightgbm/arch/venn-abers）
- 辖区默认 CN / 方向性关闭：`app/settings/asset_research.py:60-70`

---

## 11. 复审建议（Resubmit checklist）

在提交下一版 PLAN 前，至少完成以下修改，否则不建议再次评审：

- [ ] 增加“资产目标规范表”（见 §4.3）并明确主期限；
- [ ] 增加“ForecastBatch/TermForecast/Outcome”数据模型与 API 契约（见 §4.1）；
- [ ] 增加“发布可见性”状态与公共概率/模型卡契约（见 §4.6）；
- [ ] 把 PIT 修复从 `min` 改为 ObservedFact/vintage + bar close（见 §4.4）；
- [ ] 把 P1 的 calibrated 承诺改为 baseline，或补齐标签/训练/artifact/评估任务（见 §4.2）；
- [ ] 把 P2 的数据源许可/历史/宇宙/完整性做成前置 spike（见 §4.8）；
- [ ] 把 365d/180d 明确为研究/影子，不做本迭代前向晋升（见 §4.9）；
- [ ] 把多智能体拆成单资产/单语言 MVP，并补齐失败/预算/进度/引用/审计（见 §4.10）；
- [ ] 把 stock 并轨拆成主数据/来源/模型/兼容/前端任务，或取消并轨（见 §4.11）；
- [ ] 在 TODO 增加 owner/依赖/验收标准/测试矩阵/证据文件（见 §4.12）；
- [ ] 明确新增依赖与 artifact 存储方案（见 §4.12）；
- [ ] 复核 `large_file_ratchet`、`i18n`、`mypy`、`check_deps_sync`、ORM drift 基线。

**一句话结论**：方案的价值在“识别问题”和“产品方向”，风险在“把三个独立产品方向塞进一个迭代，并用尚未建立的统计/数据/运行时契约承诺全资产六期限校准概率”。建议先做 P0 修复，再用一个可验证的规则基线打通六期限契约，最后才做多智能体与加密专项。

---

*本报告完。*

