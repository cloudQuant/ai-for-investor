# 迭代 209 需求评审报告（独立评审 / deepseek02）

> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/` 下的 `README.md`、`PLAN.md`、`TODO.md` 及仓库相关源码。
>
> 评审基线：`dev` @ `fb9ea90af`（已核对当前仓库 HEAD 与文档声明一致）。
>
> 独立性声明：按要求只阅读迭代计划与相关代码，**未阅读同目录下其他评审报告的内容**（`评审-hy4.md`、`评审-minimax4.md`、`评审-step5.md` 等）；本报告为独立判断。
>
> 证据等级：**CODE_REVIEW（静态文档与源码审阅）**。本次未运行训练、未调用外部数据源、未连接账户、未执行交易、未做真实 LLM 调用；所有“代码事实”仅证明当前源码/文档状态，不证明真实数据、真实模型效果或账户能力。
>
> 总体结论：**CONDITIONAL REJECT（需修订后复审）**。迭代 209 的问题诊断总体有价值，目标方向也合理；但当前文档更接近“研究愿景 + 路线图”，还不是可执行的迭代计划。P0 的部分修复方案存在方法论错误；P1/P2 缺少关键契约、数据、模型治理、合规与验收设计。**不建议按现有 18 个任务直接开工。**

---

## 一、总体判断

### 1.1 结论摘要

1. **方向值得做**：把“大模型写研报”与“可校准的多期限概率预测”分开，让量化引擎垄断数值、LLM 只做归因与辩论，是正确的职责划分；6 期限概率 + 价格扇形区间也确实比当前单期限、硬编码概率更有产品价值。
2. **诊断大体成立**：当前代码中确实存在 ECE 公式错误、股票三分类概率不归一、多资产 LLM 报告未接线、Provider 能力声明与质量门控不一致、报告章节大面积占位、前端持仓上下文报错、模型卡硬编码 `null` 等问题。
3. **但修复方案不够严谨**：P0 把“PIT 时间戳自锁”修成 `min(upstream_timestamp, cutoff_at)`，本质上是把截止后才获得的数据伪装成截止前可用，属于新的前视偏差；Provider 能力对齐也没有配套的字段级证据和测试，存在“改字符串骗过门禁”的风险。
4. **P1/P2 的前提没有闭合**：6 期限契约没有贯穿 task / prediction / promotion / outcome；现有 `head_spec_hash` 按预测时点冻结，导致模型无法稳定推广、历史样本无法按同一模型聚合；公共概率输出与现有 fail-closed 发布门直接冲突；基金、期权、数字货币的历史数据与质量字段缺口远大于计划描述。
5. **工程上很快会撞门禁**：`schemas/asset_research.py`、`providers/akshare.py`、`AssetAnalysisPage.vue` 当前行数正好等于大文件基线，`orchestrator.py` 只剩约 18 行余量；计划要在这些文件里加字段、加 Provider、加前端面板，按现有棘轮规则会直接失败。
6. **建议**：把 209 拆成“209A 契约与基础设施修复 → 209B 多期限概率底座（先 5 类资产） → 209C 数字货币专项 → 209D 股票并轨/期权链/多智能体平台”，每阶段先写可验证的 DoD；当前文档修订后再复审。

### 1.2 评审维度判断

以下是用于排序的判断，不是精确度量：

| 维度 | 判断 | 说明 |
|---|---|---|
| 问题诊断 | 较强 | 多数断链在源码中可复现；对报告的占位、ECE、概率归一、LLM 未接线的定位准确 |
| 目标价值 | 高 | 多期限概率 + 可解释研报是明确的产品升级方向 |
| 契约一致性 | 低 | 公共概率、推广门、模型头哈希、单期限任务模型与 6 期限目标互相冲突 |
| 统计严谨性 | 低 | τ 定义、Brier 基线、purge 日历、N_eff、校准与显著性均未闭合 |
| 数据可行性 | 低 | 链上、Funding/OI、历史盘口深度、解锁数据、期权链、基金历史等关键数据没有可执行来源与许可方案 |
| 工程可落地性 | 低 | 大文件零余量、缺依赖、缺迁移门禁、缺模型产物存储、缺公共模型卡接口 |
| 合规与安全 | 部分 | 保留 `execution_disabled=true` 是好的；但受限辖区会直接清空 FX/Crypto 输出，LLM 注入/RAG 权限/数值篡改未设计 |
| 验收可验证性 | 低 | TODO 只有任务名，没有每项 DoD、统计验收、失败降级、容量/成本门槛 |

**一句话：可以立项研究，不能按现计划实施。**

### 1.3 值得保留的部分

以下内容建议保留，不要因为本报告的阻断意见而整体推翻：

1. **职责隔离**：量化引擎负责数值/概率，LLM 负责归因/辩论/风险；这是正确的长期方向。
2. **6 期限标准**：1d/7d/30d/90d/180d/365d 的统一时间尺度对产品一致性有价值；但必须按资产定义有效期限和到期截断。
3. **Direct Multi-Horizon**：每个 h 独立建模，避免递归预测的方差爆炸；这是 P2 设计中最扎实的一点。
4. **Purged/Embargoed Walk-Forward**：`purgedcv` 已经是核心依赖（`pyproject.toml` 与 `requirements-prod.lock` 中存在），不需要从零实现。
5. **非交叉分位数与 CQR**：方向正确；只需修正“先校准/后等渗”的顺序与覆盖验证。
6. **双基准挑战与 N_eff 披露**：承认长周期小样本、要求击败 climatology/random walk，是诚实的方向；需要把 N_eff 真正纳入推广门。
7. **Fail-closed 与 `execution_disabled=true`**：保留现有安全边界；新增概率输出不应变成交易指令。
8. **诊断的代码定位**：ECE、概率归一、LLM 未接线、报告占位、持仓上下文、模型卡 null 这些定位是准确的，可以直接转化为修复单。

---

## 二、计划自述与代码事实核对

下表把计划中的关键判断逐项对照源码。标注“成立”只表示该判断在当前代码中可被证实；不表示修复方案正确。

| 计划判断 | 代码事实 | 核对结论 |
|---|---|---|
| `asset_research/llm_report_generator.py` 在编排器中未被调用 | 全仓非测试调用点只有 `llm_report_generator.py` 自身；`orchestrator._run_task` 仍用 `plugin.build_report_sections` | **成立** |
| `evaluation.py` 的 ECE 计算错误 | `_expected_calibration_error` 只收集“预测正确类”的概率，把 `mean_accuracy` 固定为 1.0，最后又对 bins 取 `mean`，不是标准 ECE | **成立** |
| 股票三分类概率不归一 | `watch_probability = 1 - abs(buy - sell)`，因此 `buy + sell + watch = 1 + 2 * min(buy, sell) ≥ 1`，通常大于 1 | **成立** |
| Provider 能力声明与质量门控不一致 | 基金声明 `nav/benchmark/etf_quote`，门控要求 `official_nav/benchmark`；外汇声明 `spot/reference_rate/history`，门控要求 `price/calendar/price_convention`；期权、数字货币同样不一致 | **部分成立**：基金/外汇/期权/数字货币成立；期货、债券当前声明与门控一致 |
| 期权/数字货币/债券 `observed_at > cutoff_at` 导致观测清空 | `_build_observations.add` 在 `observed_at > cutoff_at` 时直接丢弃；期权与数字货币采集器用 `datetime.now(timezone.utc)`，债券领域字段又共用 `domain_observed_at` | **成立**（但计划提出的 `min(upstream, cutoff)` 修复方案错误，见 B4） |
| `AssetOutcomeEvaluator` 因 `cost_snapshot` 缺失全部不可计分 | `_frozen_cost_snapshot` 只从原始资产字段读取；除期权外，Provider 基本不提供 `cost_snapshot`，因此 `_explicit_cost_rate` 返回 `None`，结果落到 `COMMON.OUTCOME_COST_SNAPSHOT_MISSING` | **成立** |
| 前端选择 FLAT/LONG/SHORT 会报 `POSITION_CONTEXT_INVALID` | `AssetAnalysisPage.vue` 只提交 `position_context`，不创建 `PositionContextSnapshot`；后端 `_validate_position_context` 在 `snapshot_id is None && position_context != UNKNOWN` 时直接报错 | **成立**（但计划的“自动创建”方案还缺数量、过期、降级处理，见 P0/WP03） |
| 前端 `:model-card="null"` | `AssetAnalysisPage.vue` 确实写死 `:model-card="null"`；后端模型卡接口是 `/admin/model-cards/{registry_id}`，依赖 `require_data_admin_user` | **成立**（但没有面向普通用户的模型卡接口，计划未说明如何补齐） |
| 多资产报告“10 余个专业章节输出重复占位模板” | `reports.build_asset_report_sections` 除 `public_decision` 与 `source_quality` 外，其余章节全部使用同一段 `standard_text`；各资产大纲有 11–15 个章节 | **成立** |
| 股票 13 阶段全串行、忽略模块裁剪与多语言 | `analysis_engine._STAGES` 有 13 个阶段，`enhance` 串行 `for stage in _STAGES`；`selected_modules` 只出现在 Prompt 文本里，没有裁剪阶段；全链路没有 `locale` 参数 | **成立** |
| 股票仍是单期限（20 日）线性启发式 | 决策策略确实只有一个方向决策和 20 日成功标签；但 `StockSignalPrediction` 已记录 `horizon_1d/5d/20d_return`，所以“完全没有多期限数据”并不准确 | **大部分成立**：决策/成功口径仍是 20 日，但存在 1/5/20 日的评估收益 |
| 全资产 6 期限概率预测可以按 P1 完成 | 基金历史净值为空、期权无 chain/quote_at/cost_snapshot（IV 仅单合约快照）、数字货币无 venue/depth/历史，且 6 期限契约尚未存在 | **不成立**：P1 按现计划无法“全资产”交付 |

---

## 三、阻断级问题（必须在开工前解决）

### B1 [阻断] 公共概率输出与现有 fail-closed 发布契约正面冲突

**代码事实**

- `citation_verifier._CANDIDATE_ONLY_KEYS` 明确把 `probabilities`、`confidence`、`prediction_heads`、`expected_net_utility` 列为“候选字段”。
- `reports.build_report_payload` 把完整的 `published_decision.model_dump()` 放进公共报告载荷；`public_report_payload` 再对该载荷做 `verify_public_payload`。
- `artifacts.publish` 与 `_render_public_export` 在公共报告含上述字段时会抛出 `REPORT_CITATION_INVALID`。
- 但 `AssetAnalysisResultResponse.published_decision` 直接返回完整的 `ResearchDecision`，没有经过同样的公共载荷校验；也就是说：**同一份含概率的决策，可能通过 API 暴露，却在导出/发布时被拒绝**。
- 同时，`decision._research_only` 会把 `prediction_heads` 清空、`confidence` 置空；`apply_publication_gate` 对未推广模型一律走 `RESEARCH_ONLY`。这意味着 P1 的“全资产 6 期限概率”在没有模型被推广时，前端拿不到任何概率。

**影响**

- 209 的核心交付（公开 6 期限概率）要么无法导出/发布，要么必须绕过现有安全门；两条路都会破坏“公共报告不泄露候选预测”的既有契约。
- API、导出、知识库发布三条路径的可见性不一致，形成审计漏洞：用户能看到但无法导出，或导出被拒但 API 已泄露。
- 没有定义“未推广但可公开展示的研究概率”这一产品层级，P1 的 UI 会大面积空白。

**建议**

在开工前明确三选一，并写进 PLAN 的公共契约：

1. **仅推广后可公开**：概率只在 `PROMOTED` 且每个期限独立通过推广门后公开；未推广时只展示 `RESEARCH_ONLY` 的定性结论。这样 P1 必须先完成逐期限推广，不能先做 UI。
2. **新增研究分布层级**：例如 `Actionability = RESEARCH_DISTRIBUTION_ONLY`，允许公开校准概率与分位区间，但强制 `normalized_direction = INDETERMINATE`、`trade_intent = NONE`、`recommendation = HOLD/AVOID`，并更新 `verify_public_payload` 的候选字段规则、API schema、导出、知识库发布与前端文案。
3. **拆分“决策”和“分布”两个 payload**：`published_decision` 继续只含方向/行动性；`research_distribution` 单独存放概率/分位/校准指标，并接受独立的可见性策略。

无论选哪种，都必须同时修改 `ResearchDecision`、`verify_public_payload`、`AssetAnalysisResultResponse`、导出/发布路径、前端类型与测试；不能只在 P1 前端加一个面板。

### B2 [阻断] `head_spec_hash` 按预测时点冻结，导致模型无法稳定推广与聚合

**代码事实**

- `plugins/base.py:547` 把 `training_cutoff_at` 设为 `snapshot.cutoff_at`（没有模型训练截止日时甚至设为 1970-01-01）。
- `plugins/base.py:550-565` 计算 `head_spec_hash` 时把 `training_cutoff_at`、`probability_model_version`、`probability_artifact_hash` 等全部纳入哈希。
- `orchestrator._is_promoted` 在 `orchestrator.py:2500-2512` 要求注册表的 `head_spec_hash` 与当前预测的 `head_spec_hash` **完全相等**，同时要求 `policy_version/model_version/calibration_version` 与全局常量完全相等。
- 结果：同一套规则模型在不同 `cutoff_at` 会产生不同的 `head_spec_hash`；昨日推广的注册表行无法匹配今日预测。历史 `AssetSignalOutcome` 也无法按同一模型头聚合，因为每次运行的 `head_spec_hash` 都不同。
- 另外，`orchestrator.py:150-156` 的 `MODEL_VERSION`、`CALIBRATION_VERSION` 是全局单值；P1/P2 的 6 期限 × 7 资产模型无法用单一全局版本表达。

**影响**

- 这是一个比 209 更底层的阻塞：当前设计下，**模型无法稳定推广**，历史校准样本无法形成同一 cohort，P1/P2 的“校准—模型卡—推广—再校准”闭环不成立。
- 209 的“历史到期成绩单”“滚动到期计分”“模型卡闭环”都会建立在空集合或碎片化 cohort 上。
- 如果只在 P1 增加概率，而不修这个身份模型，6 期限概率永远只能是 `RESEARCH_ONLY`，或者被错误地按单次运行推广。

**建议**

- 把“模型头身份”和“预测实例身份”拆开：
  - `head_spec_hash` 只覆盖目标定义、标签、评分规则、可评分条件等**稳定语义**；
  - 新增 `model_artifact_id` / `model_version` / `training_cutoff_at` / `calibration_artifact_hash`，作为可版本化的模型事实；
  - 预测实例记录 `head_spec_hash + model_artifact_id + cutoff_at`，而不是把训练截止日塞进 head 哈希。
- 推广注册表按 `(asset_type, instrument_class, signal_head, horizon_code, model_artifact_id, scope)` 查询；全局 `MODEL_VERSION` 改为按头/资产/期限解析。
- 迁移现有 `asset_signal_predictions` / `asset_signal_outcomes` / `asset_model_registry`：为历史行补稳定的 head id 或标记为 `LEGACY_UNSTABLE_HEAD`，不要直接重算导致历史 cohort 混叠。
- 增加测试：同一模型在连续 3 个 cutoff 上产生同一 `head_spec_hash`，但不同 `model_artifact_id` 时可区分训练版本；推广后下一交易日仍能命中。

### B3 [阻断] 6 期限没有贯穿 task / prediction / promotion / outcome 的数据模型

**代码事实**

- `AssetAnalysisCreateRequest`、`AssetAnalysisTask`、`AssetSignalPrediction`、`ResearchDecision`、`AssetSignalSchedule` 都只有单个 `horizon_code`（`schemas/asset_research.py:852-858`、`models/asset_research.py:757`、`schemas/asset_research.py:672-695`）。
- `_is_promoted` 只按 `task.horizon_code` 查一个注册表行（`orchestrator.py:2031-2045`、`:2500-2512`），一次运行产出的 6 个期限会共享同一个推广结论。
- `AssetSignalOutcome` 的唯一键支持同一 prediction 下的多个 horizon（`models/asset_research.py:816-821`），但 `plugin.score_outcome` 的接口只接收一个 `horizon_code`，并用同一个 `decision.horizon_spec` 解析 maturity（`plugins/base.py:240-277`）。
- `MaturityReason` 与数据库 CHECK 都不包含 `EXPIRY_CAPPED`（`schemas/asset_research.py:33-43`、`models/asset_research.py:837-840`）。
- `term_forecasts`、`HorizonForecastPoint`、`price_quantiles` 等字段在当前仓库中完全不存在（全仓 grep 无结果）。

**影响**

- 无法表达“一次运行产出 6 个期限，每个期限有独立模型、独立推广状态、独立到期日、独立校准样本”。
- 如果强行用单 prediction + 单 `horizon_code` 存 6 个期限，`_is_promoted` 会把 1d 的推广状态错误套到 365d；如果拆成 6 个 prediction，`prediction_key`、`head_spec_set_hash`、`run.counts_json`、任务/报告关联都要重做。
- `EXPIRY_CAPPED` 无法落库；期权/期货的 365d 会被错误地当成完整 365d 预测。

**建议**

在 P1 之前先做一次明确的契约决策，并写进迁移计划：

- **方案 A（推荐）**：一次运行一个 `AssetSignalPrediction`，新增 `term_forecasts` 子表/JSON + 每个期限独立的 `AssetSignalOutcome`；prediction 仍保留一个“主期限”用于现有 API，但新增 `forecast_terms` 列表。
- **方案 B**：一次运行生成 6 个 `AssetSignalPrediction`，共享一个 `run_id`/`batch_id`；每个 prediction 有独立 `horizon_code`、推广状态、outcome。
- 无论哪种，必须新增：
  - `term_forecasts` / `HorizonForecastPoint` schema；
  - `requested_horizon_code`、`effective_horizon_code`、`capped_at`、`cap_reason`；
  - 每期限的 `head_spec_hash`、`model_artifact_id`、`calibration_artifact_hash`、`training_cutoff_at`、`source_snapshot_hash`；
  - `MaturityReason` 增加 `EXPIRY_CAPPED`（或明确复用 `EXPIRY` 并禁止新枚举）；
  - per-horizon promotion 查询与测试；
  - outcome evaluator 的 3 分类/分位数评分接口，而不仅是方向交易成功。
- 需要 Alembic、ORM、API、前端类型、旧数据兼容、回滚测试同步完成；不能只改 Pydantic。

### B4 [阻断] P0 的 PIT 修复方案 `min(upstream_timestamp, cutoff_at)` 本身制造前视

**代码事实**

- `providers/akshare.py:184-185` 在 `observed_at > cutoff_at` 时丢弃观测；这确实会导致期权/数字货币/债券在“请求时间稍晚于 cutoff”时清空。
- 但计划提出“若上游仅精确到日或为实时快照，则锚定 `min(upstream_timestamp, cutoff_at)`”。这等于把截止之后才拿到的报价/快照的时间戳改写成 cutoff，随后 `_build_snapshot` 会把它判定为 `point_in_time_status=VERIFIED`。
- 更严重的是，`providers/akshare.py:215` 把历史日线的 `observed_at` 设为 `row_date 00:00 UTC`；`providers/akshare.py:316` 只按 `row_date > cutoff_at.date()` 过滤。对于 A 股/期货，`2026-12-07 00:00 UTC` 是北京时间 08:00，早于开盘；如果 cutoff 在盘中，系统可以把“当天尚未收盘的日线”当作已可用。
- `data.py:224-228` 的 `StrictMarketDataAdapter` 同样只按 `row_date <= cutoff_at.date()` 过滤，没有区分收盘时间。
- `_build_observations` 对同一个资产段的所有字段共用一个 `domain_observed_at`（债券尤其明显：估值、曲线、现金流、到期日共用 `observed_at`），不是字段级时点。

**影响**

- 计划中的“修复”会让时间平移篡改测试通过，但语义是错的：系统会认为 cutoff 之后的数据在 cutoff 前已知。对 6 期限模型，这会把未来信息泄漏进训练和回测，直接污染概率校准与 Brier Skill。
- 历史日线的“当天午夜可用”是更广泛的既有泄漏，尤其对亚洲市场；如果 P1/P2 直接用它训练，结果不可信。
- 窗口内混用“实时快照”和“历史日线”，无法定义统一的 `available_at`。

**建议**

- **禁止 clamp**。所有观测必须记录真实的 `observed_at`、`published_at`、`available_at`、`retrieved_at`；`available_at > cutoff_at` 时只能丢弃或标记 `PIT_UNAVAILABLE`，不能改写时间。
- 区分两种运行模式：
  - **历史/回放模式**：cutoff 是决策时点，只允许 `available_at <= cutoff` 的观测；日线必须使用 `bar_close_at + publication_lag`，不能使用 `row_date 00:00`。
  - **实时模式**：cutoff 取“最后一次已收盘 bar 的收盘时间”或采集开始时间；实时报价可以单独作为 `is_live=true` 的字段，记录 `retrieved_at`，不得伪装成历史观测。
- `_build_observations` 改为字段级时点：每个字段来源、每个 bar 的 `close_time`、每个链上指标的 `finalized_at` 分别记录，不能一个 section 一个时间。
- 为 `_history_rows` 和 `StrictMarketDataAdapter` 增加收盘时间/交易日历过滤；至少覆盖 A 股、期货、FX、加密 24×7。
- 测试必须篡改 `available_at/published_at/retrieved_at`，而不只是篡改数值；当前计划的“篡改 cutoff 后 K 线，输出 0 变化”无法覆盖时间戳攻击。

### B5 [阻断] 固定 252T/21T/5T 的期限映射与现有“来源日历”契约冲突

**代码事实**

- `calendar.resolve_horizon_maturity` 明确要求：非 `CALENDAR_DAY/HOUR` 的资产必须由 `raw_fields.calendar` 提供未来 session 列表，并带 `calendar_id`；代码注释明确“不得从星期几推断交易所、NAV 或 FX 时段”（`calendar.py:1-7`、`:68-101`）。
- 当前 Provider 只有期货、债券、基金提供 `calendar`；FX、期权、数字货币没有。期权的 `HorizonSpec` 默认还是 `TRADING_DAY`，因此 maturity 会落到 `CALENDAR_PAYLOAD_MISSING`。
- 计划的 6 期限表直接写死 `21T/63T/126T/252T`、FX `22/65/130/260`，但没有说明这些 session 日期从哪里来，也没有处理不同交易所节假日、临时休市、半天市、闰年、FX 双日历、期货最后交易日。
- PLAN §2 说映射器在 `calendar.py`，WP04 又说 `horizon_mapper.py`；两个位置/两个权威，容易产生两套 maturity。

**影响**

- 如果按固定交易日数生成 maturity，会与现有“来源日历”安全设计直接冲突：没有交易所日历时会“制造”到期日，而不是 fail-closed。
- 节假日/半天市会让 21T 实际跨 30+ 自然日，导致标签窗口、purge/embargo、到期计分全部偏移。
- FX 的 24×5、NY 17:00 cut、T+2 settlement、不同货币对假日，不能用固定 22/65/130/260 覆盖。
- 期货/期权的 `EXPIRY_CAPPED` 没有和 session 日历结合，可能在最后交易日后仍外推。

**建议**

- 保留 `calendar.py` 为唯一权威，扩展 `HorizonSpec`/`resolve_horizon_maturity` 支持 `horizon_code`；不要另起一个 `horizon_mapper.py`。
- 为每个资产/交易所提供**来源化的 session 日历**（交易所日历、NAV 日历、FX 双日历、期货最后交易日/交割日），并在快照中冻结 `calendar_snapshot_hash`；缺少日历时返回 `CALENDAR_COVERAGE_INSUFFICIENT`，不制造日期。
- 1d 的定义统一为“cutoff 之后的下一个 eligible close 起算，第 h 个 session close 为 maturity”，而不是“1 个完整交易日”这种模糊表述；明确 entry/exit basis。
- `EXPIRY_CAPPED` 必须同时输出 `requested_horizon_code` 与 `effective_horizon_code`，概率/分位只对有效期限负责；不能把 90d 期权标成 365d。
- 期货连续合约必须给出展期规则、展期日、复权方式；单合约与连续合约的收益不能混在一个 head 里。

### B6 [阻断] 统计验证与长周期样本治理不成立

**代码事实**

- `evaluation.evaluate_samples` 把 `walk_forward_train_before_test`、`overlap_purged`、`embargo_applied`、`vintage_data_enforced` 全部硬编码为 `True`，`all_attempts_manifest_hash` 写成常量 `sha256("evaluation-attempts-pending")`；`forward_shadow_days=0`（`evaluation.py:172-190`）。
- `promotion.has_complete_t2_metrics` 正是用这些布尔值做推广门（`promotion.py:100-121`），所以“推广证据”可以由硬编码值满足，而不是由实际 fold 证明。
- `test_evaluation.py:49-67` 还断言 `overlap_purged is True`、`embargo_applied is True`，说明当前测试把“审计标志”当成事实，而不是验证 fold。
- `_baseline_brier` 只用 `sample.labels[0]` 和一个标量 `baseline_probability` 计算基线；对 3 分类（UP/FLAT/DOWN）不是多类 climatology Brier，BSS 会失真（`evaluation.py:231-233`）。
- `_bootstrap_ci_lower` 是 iid bootstrap，对重叠的 h 日标签会低估不确定性（`evaluation.py:236-246`）。
- 计划写 `purge_horizon = f"{h}D"`；对 21T 期限，21 个日历日只覆盖约 15 个交易日，purge 不足；对 365d，365 日历日可能覆盖约 252 个交易日，需按实际 maturity 计算。
- 计划承认 365d 只有 4–8 个非重叠周期，但没有定义 `N_eff` 公式，也没有修改推广门的 200 样本/60 日条件；用 200 个重叠样本可以“通过”门，但有效独立样本可能只有 4–8。

**影响**

- P1/P2 的“校准”“Brier Skill”“模型卡”“推广”都会建立在不可信的证据上；这比 UI 缺失严重得多。
- 长周期模型可能被错误推广，且没有任何统计显著性保护。
- 计划中的“ECE ≤ 0.06、BSS > 0”只是点估计，没有置信区间、没有多重比较控制、没有 N_eff 门槛。

**建议**

- 先修 `evaluation.py` 的“事实层”：
  - 移除硬编码 audit flags；由 `walk_forward_folds` 的实际 train/test 时间关系生成；
  - `all_attempts_manifest_hash` 从实际尝试清单生成；
  - 多类 Brier 使用每类概率和的平方误差；基线使用每类先验频率；
  - 置信区间使用 block bootstrap（block length ≥ 最大标签重叠）；
  - 新增 `effective_sample_count` 字段。
- 推广门改为：`sample_count`（实际样本）、`unique_evaluation_days`、`effective_sample_count`、`matured_outcome_count`、`forward_shadow_days` 同时满足；长周期没有足够独立样本时不允许推广，只允许 `RESEARCH_ONLY` + 明确不确定性。
- purge/embargo 用实际 `prediction_time` / `evaluation_time` 的差值计算，不写 `hD`；对 21T 使用实际 maturity 的日历跨度（例如 ≥31 天），对 365d 使用实际跨度。
- 多重比较按 6 期限 × 资产 × 模型族做 FDR/White Reality Check/Hansen SPA；不要用一个 `multiple_comparisons_controlled` 布尔值代替方法。
- 新增“已知答案”单测：手工构造 ECE/Brier/BSS、已知重叠样本、已知 purge 折叠，断言数值和标志；不要只断言 `>=0`。

### B7 [阻断] 数据源、特征、许可与可用性没有闭合

**代码事实**

- `AssetDataSourceRegistry` 要求 `asset_types`、`allowed_uses`、`jurisdictions`、`license_status` 等；`AssetSourceRegistryPolicy` 只接受 `APPROVED/RESEARCH_APPROVED`（`source_registry.py:22-40`、`:130-137`）。新增 OKX/Binance/Coinbase/链上/解锁来源都需要注册行与许可，不是“公开端点”即可。
- 现有加密采集只有 Binance 日线/小时线（`data_fetch/scripts/cryptos/...`、`binance_vision.py`），字段有 OHLCV、taker buy、close_time；没有 Funding、OI、基差、盘口深度历史、MVRV/SOPR/Netflow、代币解锁。
- 现有 `AkShareCryptoProvider` 只有 OKX ticker，`history_rows=[]`，没有 venue_verified、depth_1pct、composite_price_venue_count；`check_crypto_quality` 会因这些字段缺失拒绝（`asset_quality_checks.py:464-513`）。
- 基金 Provider `history_rows=[]`，字段只有 `nav/acc_nav/benchmark/...`，没有 `official_nav` 别名、`fee_schedule`、`holdings_as_of`、`track_record_months`；`check_fund_quality` 要求这些字段（`asset_quality_checks.py:143-199`）。
- 期权 Provider 没有 `option.chain`、`chain_quality_policy`、`cost_snapshot`、`underlying_quote_at`、`quote.quote_at`；`check_option_quality` 会拒绝（`asset_quality_checks.py:330-415`）。
- FX Provider 没有顶层 `snapshot.bid/ask`、`fx.completed_bar`、`fx.price_convention`，且没有 `calendar`；质量门控会拒绝（`asset_quality_checks.py:418-461`）。
- `StrictMarketDataAdapter.collect` 对 `stock` 直接抛 `INSTRUMENT_UNSUPPORTED`（`data.py:207-208`）；现有 `AkShareCompositeProvider` 也没有 stock 分支。
- 计划 P1 说“全资产 6 期限”，但基金/期权/数字货币的历史与质量字段缺口没有对应任务；P2 才补 crypto，P1 的 crypto/option 概率无法成立。

**影响**

- “全资产 6 期限”会在 P1 一开始就大面积 `REJECTED`/`UNSCORABLE`；前端只能看到占位。
- 链上/解锁/深度数据很可能无法获得完整历史，尤其是历史 1% 订单簿深度和 MVRV/SOPR/Netflow；没有许可方案，P2 无法训练。
- 仅把 capability 字符串改成门控要求的名字，会让质量门控“通过”但实际字段仍缺失，形成假阳性。

**建议**

- 先做一张**资产 × 期限 × 字段 × 来源 × 许可 × 历史起点**的数据契约表；每个字段标明 `observed_at/available_at/finalized_at`、是否 forward-only、缺失 reason code。
- Provider 能力声明与字段证据绑定：每个 required capability 必须有“本 cutoff 实际提供的字段”测试；不能只改字符串。
- P1 明确降级为“有历史数据的 5 类资产”（期货/债券/基金/FX/股票），期权链与 crypto 放到 P2/P3；如果坚持全资产，必须把基金历史、期权链、crypto 深度/历史加入 P1 任务并给出数据来源。
- 新来源先走 `AssetDataSourceRegistry` 注册、许可评估、网络白名单与断路器；历史盘口深度标为 `FORWARD_ONLY`，不能用于训练，直到积累足够样本。
- 定义加密 PIT 宇宙：包含已退市币种、上市日期、交易对变更、稳定币计价变化；否则长周期回测有幸存者偏差。

### B8 [阻断] 多智能体的“数值权威 + 引用校验”在自由文本上不可实现

**代码事实**

- `citation_verifier.verify_section_citations` 只检查 `ReportSection.evidence_ids` 是否存在；不校验 markdown 里的数字、单位、期限、方向是否与冻结值一致。
- `ReportSection` 只有 `section_id/title/markdown/evidence_ids`，没有“结构化 claim”字段；LLM 可以引用一个合法 evidence_id，同时写出任意数字。
- `_CANDIDATE_ONLY_KEYS` 只做键名扫描，不做语义校验；`invalid_evidence_ids` 实际上只从 missing 集合里筛非字符串/空串，合法字符串永远进不了 invalid。
- `llm_report_generator` 的 `LlmCall` 只接收 prompt、返回字符串；没有 usage、没有结构化输出、没有 per-claim evidence。
- `llm_provider` 返回 `response.content`，丢弃 `prompt_tokens/completion_tokens`；`generate_llm_report_sections` 只记录估算 token，不写 `AICallLog`。
- `AIChatRouter` 没有 semaphore/rate limit；`analysis_engine` 在 `asyncio.gather` 之外目前是串行，但计划要并行；并行 LLM 调用共享同一个 `AsyncSession` 写 `AICallLog` 不是并发安全的。

**影响**

- 计划承诺“citation_verifier 100% 拦截概率/目标价篡改”无法实现：当前只能拦截“没有 evidence_id”或“未知 evidence_id”，拦截不了“有合法 evidence_id 但数字错误”。
- 11–12 次并行 LLM 调用会带来预算竞争、DB session 冲突、供应商限流、超时放大；当前预算检查是每次调用 `used_tokens=0`，不是任务累计。
- RAG 检索可能把截止后文档、其他用户文档、含指令的新闻正文注入 Prompt；计划没有 ACL/PIT/注入防护设计。

**建议**

- 把 Agent 输出改成结构化 claim：
  ```json
  {
    "section_id": "public_decision",
    "claims": [
      {
        "claim_id": "c1",
        "field": "term_forecasts.7d.up_probability",
        "value": 0.63,
        "unit": "probability",
        "horizon_code": "7d",
        "evidence_id": "prediction:...",
        "as_of_at": "2026-12-07T00:00:00Z"
      }
    ],
    "narrative": "……"
  }
  ```
  由后端把 claim 渲染成文本；verifier 按字段白名单、数值容差、期限、方向、单位逐条比对，禁止自由数字。
- 增加 `numeric_claim_verifier`：任何不在白名单的数值/百分比/目标价/概率一律拒绝；`citation_verifier` 的 `invalid_evidence_ids` 真正区分 malformed/unknown/expired。
- LLM 调用加 provider/model 级 semaphore、超时、重试、取消、任务级预算预留与结算；DB 写入用独立 session/队列，不要并发共享 AsyncSession。
- 复用现有 `AIBudgetService` 作为唯一预算权威，补齐 `AICallLog` 实际 usage/cost；不要新造第三套预算。
- RAG 只检索当前用户有权访问、`available_at <= cutoff` 的文档版本；对新闻/链上文本做指令隔离与转义。
- 多智能体先做“确定性 claim + LLM 解释”的混合模式，再逐步放开自由文本；不要让 LLM 直接生成概率、目标价、收益数字。

### B9 [阻断] 股票并轨存在双权威与大量类型缺口

**代码事实**

- `stock_compat.py` 开头明确：`legacy stock tables remain authoritative during the expand/migrate phase`，兼容适配器是“lossy view”，不把股票行复制进 `asset_signal_predictions`；`StockDualWriteCoordinator` 默认 `DualWriteMode.OFF`（`stock_dual_write.py:38`）。
- `AssetType` 含 `"stock"`，但 `PublicAssetType` 只有 6 类（`schemas/asset_research.py:20-21`）；`AssetResearchAssetType` 也只有 6 类（`types.py:18`）。
- `DEFAULT_ASSET_RESEARCH_REGISTRY` 没有 stock（`registry.py:6-55`）；`_required_capabilities` 的字典没有 stock（`plugins/base.py:586-595`）；`_ASSET_QUALITY_CHECKERS` 没有 stock，默认落到 `check_crypto_quality`（`asset_quality_checks.py:516-540`）。
- `AssetResearchDetails` 联合类型没有 `StockResearchDetails`（`schemas/asset_research.py:654-662`）；`asset_report_outline` 没有 stock 大纲（`reports.py:14-110`）；`StrictMarketDataAdapter` 对 stock 直接拒绝（`data.py:207-208`）。
- `StockSignalPrediction` 只有 `horizon_1d/5d/20d_return` 与 20 日成功标签（`models/stock_signal.py:144-154`）；没有 30/90/180/365 的存储与评分。
- `pipeline._decision_profile` 把 `fundamental_score` 写死为 `60.0 if financial_records else 0.0`，`news_score` 写死为 `60.0 if news_items else 0.0`（`pipeline.py:1027-1029`）；目标价由 `expected_excess_return` 推导（`:1015-1022`），而 `StockSignalExtractor` 又从 LLM 文本正则提取目标价（`signal.py:66-83`），最终决策文本由 `_authoritative_final_decision` 追加（`:1071-1083`），但没有把目标价纳入权威区。
- `analysis_engine` 的 `selected_modules` 只写进 Prompt，不裁剪阶段；`research_depth` 是自由字符串，默认中文 `"标准"`（`schemas/stock_analysis.py:81`）。

**影响**

- 如果 P1 直接新增 stock 插件，会出现 `stock_signal` 与 `asset_research` 两套权威预测、两套 outcome、两套模型卡，且 `stock_signal` 的历史 1/5/20 数据无法直接变成 6 期限数据。
- `PublicAssetType` 不加 stock，前端资产研究页/API 无法创建 stock 任务；加了又会牵动 capability、identity、quality、report、details、promotion、compliance、前端路由与测试。
- 股票目标价的“矛盾”不是单纯 `StockSignalExtractor` 的问题：实际是 LLM 叙述里的目标价与结构化卡片里的目标价没有统一权威；只在 P0 改正则提取器不能根治。
- P0 计划用 P50 作为目标价唯一来源，但 P50 要到 P1 才存在；P0 无法完成该项。

**建议**

- 先做**单一权威决策**：选择 `stock_signal` 继续做股票权威，`asset_research` 只做兼容展示；或者反过来，明确迁移步骤与回滚。不要默认双写。
- 若迁移到 `asset_research`，需要补：stock 身份/canonical master、source manifest、position context、6 期限 outcome、模型注册/推广、报告大纲、详情 schema、前端类型、历史 1/5/20 兼容映射。
- 若保留 `stock_signal`，则 6 期限扩展应落在 `stock_signal` 的 schema/model/outcome，而不是新建 `asset_research` stock 插件；`AssetAnalysisPage` 只做展示兼容。
- P0 目标价先统一到“当前结构化目标价/参考价”，明确其非校准属性；P50 目标价放到 P1 再切换，并保留过渡标记。
- 股票连续评分需要给出公式、数据来源、PIT 规则、缺失处理和校准声明；“60/0 改成连续值”本身不是需求。

### B10 [阻断] 工程门禁、迁移、依赖与文件棘轮会立即失败

**代码事实**

- `large_file_ratchet.py` 的 `new_file_line_limit=1000`；现有文件基线只能缩小不能增长（`large_file_ratchet.py:28`、`:49-78`）。
- 当前实际行数 vs 基线：
  - `schemas/asset_research.py` 1300 / 1300（**零余量**）；
  - `providers/akshare.py` 1310 / 1310（**零余量**）；
  - `AssetAnalysisPage.vue` 1512 / 1512（**零余量**）；
  - `orchestrator.py` 3026 / 3044（约 18 行余量）；
  - `StockAnalysisPage.vue` 1606 / 1615（约 9 行余量）。
- PLAN §6 要求“单文件不超过 600 行”，但门禁实际新文件上限是 1000 行；两者不一致，且 600 行对 4 波次 Agent 引擎/提示词不现实。
- 新增 GBDT/分位数/GARCH 需要依赖：`LightGBM` 不在 `requirements-prod.lock`；`arch` 不在锁文件；`scikit-learn/scipy` 目前只是 `purgedcv` 的传递依赖（`config/requirements-prod.lock`），不是显式直接依赖；`drift.py` 已直接 import `scipy` 但 `pyproject.toml` 未声明。
- `TODO` 的门禁命令没有 `check_alembic_heads`、`check_migration_safety`、`check_orm_schema_drift`、`check_api_compat`、`check_bundle_size`、`check_complexity_budget`、`pip-audit`、`bandit`；P1 新增表和字段会漏掉这些门禁。
- 模型卡公共接口只有 `/admin/model-cards/{registry_id}`（`api/asset_research.py:570-587`），依赖 `require_data_admin_user`；前端普通用户拿不到。
- 模型产物没有存储层：`probability_artifact_hash` 只是哈希，仓库没有模型二进制/特征 schema/校准集/训练代码的 content-addressed store。

**影响**

- P0 一改 `schemas/asset_research.py` 或 `providers/akshare.py` 就触发大文件棘轮；要么先拆文件，要么改基线（需要“经过审查的有意拆分”，不是随手 `--update`）。
- P1 的 `AssetMultiAgentEngine`、`CryptoDataCollectorV2`、`forecasting/` 等新文件必须 <1000 行；如果按 600 行写，提示词、schema、模型代码要外置，否则不可行。
- 没有模型产物存储，P2 的“模型卡闭环”不可复现；没有公共模型卡接口，前端只能继续 `null`。
- 迁移门禁缺失会导致 SQLite/MySQL/Postgres 行为不一致，尤其是 JSON、CHECK、唯一键、外键、时区。

**建议**

- 在 P0 增加 **WP00 工程准备**：
  1. 先拆分 `schemas/asset_research.py`、`providers/akshare.py`、`AssetAnalysisPage.vue`，为新增字段留出基线余量；拆分本身单独提交、单独测试、经审查后更新基线。
  2. 明确并锁定数值依赖（LightGBM 或 sklearn HistGradientBoosting、arch 或 statsmodels、scipy 直接声明），更新 `pyproject.toml`、`requirements.txt`、`config/requirements-prod.lock`、`check_deps_sync`。
  3. 设计模型产物存储（对象存储/本地 content-addressed 目录）与模型卡公共投影接口。
  4. 把 Alembic/ORM/API/包体积/复杂度/安全门禁加入标准命令。
- 新文件按“一个职责一个文件”拆分，提示词用数据文件而不是 Python 字符串；不要在 `orchestrator.py` 里继续加 Agent 编排。

### B11 [阻断] 默认辖区合规会把 P1/P2 的方向性资产全部锁死

**代码事实**

- `ASSET_RESEARCH_OPERATOR_JURISDICTION` 默认 `CN`，`ASSET_RESEARCH_DIRECTIONAL_FX_CRYPTO_ENABLED` 默认 `False`（`settings/asset_research.py:60-70`）。
- `AssetResearchCompliancePolicy.is_region_restricted` 对 CN 下的 `fx`/`crypto` 一律返回 `True`（`compliance.py:41-53`）。
- `apply_publication_gate` 在 `region_restricted` 时调用 `_safe_avoid`，把 `market_view/normalized_direction` 置为 `INDETERMINATE`、`prediction_heads=[]`、`confidence=None`、`recommendation=AVOID`、`actionability=REGION_RESTRICTED`（`decision.py:24-43`、`:164-186`）。
- 计划说“受限辖区支持客观概率分布与风险/波动率情景研究视图，禁止 BUY/SELL/OPEN”，但现有 `Actionability` 枚举没有这种层级，`_safe_avoid` 会清空概率；仓库也没有对 markdown 中 `BUY/SELL/OPEN` 的词法拦截器。

**影响**

- 在默认 `CN` 环境下，P1 的 FX 概率与 P2 的 Crypto 概率都会变成空壳；计划承诺的“避免整个研报退化为空白占位符”无法实现。
- 如果为了让报告有内容而绕过 `apply_publication_gate`，会破坏既有合规 fail-closed 设计。
- 没有词法 guard，“客观分布视图”仍可能被 LLM 写成“买入/卖出/开仓”，合规风险不可控。

**建议**

- 在 PLAN 里明确“合规研究分布视图”的契约：
  - 新增 `Actionability = RESEARCH_DISTRIBUTION_ONLY`（或独立 `DistributionView`），允许概率/分位/波动率，但 `recommendation=HOLD`、`trade_intent=NONE`、`normalized_direction=INDETERMINATE`；
  - 单独的策略版本与 reason code（如 `FX.REGION_RESTRICTED_DISTRIBUTION`）；
  - 词法 guard：禁止 `BUY/SELL/OPEN/ADD/REDUCE/CLOSE` 及中文买卖指令词出现在公开 markdown/claims；
  - 更新 `verify_public_payload`、API、导出、知识库发布与测试。
- 合规政策仍需服务端配置与审批，不得由请求参数切换辖区；如果产品只服务 CN，则应把 FX/Crypto 的“概率公开”明确列为非目标，避免 P1/P2 空转。

### B12 [阻断] 范围、验收、容量与工期不可执行

**代码事实 / 计划事实**

- TODO 只有 18 个任务名，没有每项的 DoD、输入输出、失败降级、数据门禁、测试清单、回滚方式。
- P2 的 `4+2+1+4` Agent（约 11–12 次 LLM 调用）× 6 期限 × 多资产 × 每日影子运行，没有容量/成本模型；现有 `ASSET_RESEARCH_LLM_PER_TASK_TOKENS=30000`、`PER_TASK_COST_USD=0.10`（`settings/asset_research.py:198-223`）明显不足以覆盖多智能体。
- P2 要求 4 年历史、跨所盘口、链上、解锁、Funding/OI；没有采集容量、存储、限流、回补、许可预算。
- 计划没有风险登记、没有“不做/降级”策略、没有灰度/回滚、没有真实数据/模拟数据/真实 LLM 的证据分级。

**影响**

- 18 个“原子任务”每个都可能是多周工作；按现计划无法形成可验收的迭代，容易在中途变成半成品。
- 多智能体每日影子运行可能产生不可控的 LLM 成本和外部 API 压力。
- 没有 DoD 就无法判断“完成”还是“假完成”。

**建议**

- 把每个任务拆到“一个可独立合并的契约/迁移/测试”粒度，并写 DoD。
- P2 增加容量模型：每日标的数 × 6 期限 × 11 次调用 × 平均 token/成本；设置硬预算、并发上限、熔断、降级、采样。
- 增加灰度开关：`LLM_AGENTS_ENABLED`、`DISTRIBUTION_VIEW_ENABLED`、`CRYPTO_V2_ENABLED`，默认关闭；先 shadow，后小流量。
- 每个阶段结束必须有“可运行的最小闭环”与“不可用时的降级输出”，而不是只完成代码。

---

## 四、P0 逐工作包评审

### 4.1 P0 总体判断

P0 的问题诊断大多成立，但**修复方案需要重写**，并且缺少一个“WP00 基础准备”。P0 不是“改几个 Bug”，而是“改公共契约 + 改模型身份 + 改 PIT + 改数据字段 + 拆文件 + 补依赖”。

### 4.2 WP01：Provider—Quality—Outcome 契约对齐

**计划内容**：统一 capabilities、扩展商品期货、修复 observed_at、注入 cost_snapshot。

**评审意见**

1. **Capability 对齐不能只改字符串。** 当前门控同时看 capability 和字段（`plugins/base.py:95-103` 与 `asset_quality_checks.py`）。如果只把 Provider 的 `capabilities` 改成 `price/official_nav/calendar/option_chain/...`，但字段仍然缺失，会出现“capability 通过、domain check 仍拒绝”或更糟的“全部通过但数据为空”。必须增加“每个 required capability 至少有一个本 cutoff 的 observed field”的字段级测试。
2. **各资产的字段缺口比计划描述更大**：

| 资产 | 门控要求（`plugins/base.py:586-595`） | Provider 当前声明 | 主要缺口 |
|---|---|---|---|
| bond | `price, official_valuation, curve, cashflows` | 同左 | 基本齐；仍需 quote bid/ask、字段级时点 |
| fund | `official_nav, benchmark` | `nav, benchmark, etf_quote` | 无 `official_nav` 别名；无 `fee_schedule/holdings_as_of/track_record_months`；无历史净值 |
| futures | `price, contract_calendar` | 同左 | 仅 CFFEX；商品交易所、乘数、保证金、日历、主力规则缺失 |
| option | `price, option_chain, contract_terms` | `spot, contract_list, greeks_approximate` | 无 chain、chain policy、cost_snapshot、underlying_quote_at、quote.quote_at；IV/Greeks 仅单合约快照，无 surface/期限结构 |
| fx | `price, calendar, price_convention` | `spot, reference_rate, history` | 无顶层 bid/ask、completed_bar、price_convention、calendar |
| crypto | `price, venue` | `spot, venue_orderbook` | 无 venue_verified、depth_1pct、composite_price_venue_count、历史 |

3. **商品期货扩展是一个独立大任务**：SHFE/DCE/CZCE/INE/GFEX 的合约乘数、保证金、涨跌停、交易时段、最后交易日、主力/连续规则、交易所日历都不同；不能只把 `futures_contract_info_cffex` 换成多交易所函数。建议拆成“交易所适配器 + 合约元数据 + 日历 + 测试夹具”四个子任务。
4. **observed_at 修复方案错误**：见 B4。正确做法是字段级 `available_at` + 历史/实时模式 + 日线收盘时间；不是 `min(upstream, cutoff)`。债券尤其需要把估值、曲线、现金流、到期日分别打时间戳。
5. **cost_snapshot 不是“补一个默认费率”**：
   - 现有 `_frozen_cost_snapshot` 明确拒绝缺失成本，测试也断言“缺失 != 0”（`tests/asset_research/fx/test_fx_outcome_evaluator.py:59-67`）。
   - 用服务器默认值注入，会让此后新预测的 outcome 变成可计分，但成本是研究假设，不是市场事实；历史预测仍缺成本，除非显式回填。必须标记 `source=RESEARCH_ASSUMPTION`、`cost_model_version`、`effective_from`，并在模型卡/报告中披露。
   - 期权成本是每合约佣金/交易所费/滑点，不是单一 bps；期货还要考虑 roll cost、保证金资金成本；股票还有印花税/过户费；基金有申赎费。需要一个按资产/场所/合约类型的版本化成本表，而不是“各资产一个默认双边费率”。
   - 成本应参与 `prediction_key`/评估哈希；同一预测在成本版本变化后不能混算。
6. **Outcome 可计分不等于“方向正确”**：见 B3/B6。6 期限概率需要多类 outcome/Brier/分位覆盖评分；当前的 `_score_standard_execution` 只按 LONG/SHORT 成功与否评分，不能评价 UP/FLAT/DOWN 概率。

**P0/WP01 建议的 DoD**

- 每个 Provider 有“required capability → 实际字段”的契约测试；缺字段时明确 `REASON_CODE`，不允许空值通过。
- 历史/实时两种 PIT 测试：篡改 `available_at/published_at/retrieved_at` 与数值，预测哈希与概率 0 变化；同一天未收盘日线不可用。
- 每个资产有版本化成本表与 `cost_model_version`；缺失时仍 fail-closed，只有显式策略才可评分。
- 商品期货至少覆盖一个非 CFFEX 交易所的合约元数据 + 日历 + 主力映射测试。

### 4.3 WP02：ECE、股票概率归一与目标价

**评审意见**

1. **ECE 修复方向正确，但只修 ECE 不够。** `_baseline_brier` 的多类基线错误、`_bootstrap_ci_lower` 的 iid 问题、硬编码 audit flags、placeholder manifest 都在同一个评估链路里；P0 应一起修，否则 ECE 修好后 BSS/推广仍是假的。
2. **股票三分类归一方向正确，但“Softmax/有序 Logit”需要定义输入与语义**。当前 `buy/sell` 来自两条 Sigmoid，`watch=1-|b-s|`；改成三分类后，阈值 `0.62`、`risk_score`、`action` 的语义会变化。需要：
   - 明确三类 logits 的来源（趋势、风险、基本面、新闻）；
   - 明确 `watch` 是“无方向证据”还是“震荡”，二者不同；
   - 保留旧策略的 shadow 对照，避免直接替换造成历史不可比；
   - 校准前后分别报告 Brier/ECE，不能把归一化后的启发式概率称为“校准概率”。
3. **目标价 P50 与 P0 时序冲突**。P0 还没有多期限模型/P50；P0 应先把目标价统一到现有结构化目标价并删除 LLM 正则提取的随机金额，P50 切换放到 P1。否则 P0 无法完成“以 P50 为唯一来源”。
4. **股票 `fundamental_score/news_score` 连续化缺少数据与公式**：
   - ROE/营收增速/估值分位需要 PIT 财报（披露日而非报告期）、行业分位、负值处理、缺失处理；
   - 新闻情绪需要语言模型/词典、发布时间、来源权重、去重；当前只有“是否有新闻”；
   - 如果这些分数进入决策，必须校准并纳入模型头；如果只是展示，应明确“启发式评分，不是概率”。
5. **目标价矛盾的真正位置**：`pipeline._authoritative_final_decision` 追加了结构化信号，但不含目标价；LLM 的 `final_trade_decision` 又可能写出另一个目标价。修复应让权威区明确包含“参考价/目标价（来源、期限、非承诺）”，并在 Prompt 中禁止 LLM 输出未给定数字；只在 `StockSignalExtractor` 改正则不够。
6. **`analysis_engine` 串行改并行前先解决 DB/预算/取消**：见 B8；13 阶段并行化不是简单 `asyncio.gather`。

### 4.4 WP03：LLM 接线、预算护栏、前端持仓与模型卡

**评审意见**

1. **LLM 接线需要“可选 + 降级 + 可审计”三层，不是直接调用**：
   - 当前 `generate_llm_report_sections` 在预算/调用/引用失败时抛 `AssetResearchLlmError`；`orchestrator._run_task` 的报告异常只设置 `REPORT_RENDER_FAILED`，不会回退到确定性报告。计划说的“四级降级”需要在 orchestrator 层实现，并区分“任务成功但报告降级”。
   - 需要按 section 合并确定性内容，LLM 只替换允许的章节；不能整体替换导致证据/章节丢失。
   - `ReportSection` 需要校验必填 section_id 集合、顺序、标题、证据完整性；当前只校验 evidence_id。
2. **预算绑定数据库需要改调用签名**：
   - `llm_report_generator.py:60-64` 的 `used_tokens=0` 是显式硬编码；`estimated_tokens = len(prompt)//4` 对 CJK 严重低估。
   - `llm_provider.py:62-71` 只返回 content，丢弃 usage；`generate_llm_report_sections` 只能记录估算值，无法“响应后实测核销”。
   - 资产研究 LLM 调用目前不写 `AICallLog`；`AIBudgetService` 只汇总已有 `estimated_cost_usd`，所以绑定后仍可能是 0。
   - 多智能体并行时，每次调用都读“剩余预算”会产生竞态；需要任务级预留/结算（reservation + settle），不是每次查询。
3. **预算默认值不适配多智能体**：每任务 30k tokens / $0.10，11–12 次调用很容易超；需要按 wave/agent 分配预算、截断输出、限制辩论轮次，并设置硬停。
4. **前端持仓修复不能“自动创建”了事**：
   - 后端 `PositionContextCreateRequest` 要求 `as_of_at`（带时区）与 `long_quantity/short_quantity`；`_validate_position_context_request` 要求 LONG 时 `long_quantity > 0`、SHORT 时 `short_quantity > 0`。
   - 当前前端只有 `FLAT/LONG/SHORT` 下拉，没有数量、没有过期时间；自动创建 LONG/SHORT 只能伪造数量（例如 1 手），这不是用户声明的真实上下文。
   - 正确做法：表单增加数量/可选过期时间，提交时创建 snapshot；或后端提供一个原子 `create_task_with_position_context`，在同一事务中创建 snapshot + task；FLAT 可以自动创建 0/0，但仍需明确 `as_of_at`。
   - `_normalize_task_position_context_for_cutoff` 在快照过期/不可用时会把任务静默降级为 `UNKNOWN`；前端/报告必须显式提示 `POSITION_CONTEXT_DOWNGRADED`，不能悄悄改变用户上下文。
5. **模型卡接口是 admin-only**：`/admin/model-cards/{registry_id}` 需要 `require_data_admin_user`；普通用户无法调用。需要新增按 `prediction_id`/`head_spec_hash` 的公开投影，只返回已推广模型的安全字段（不含 evidence URI、admin 审批细节），并处理“未推广/无卡”的空态。
6. **前端模型卡绑定需要数据映射**：当前 prediction 没有 `registry_id`，需要按 head+horizon+scope 查询；不要在前端硬编码。
7. **LLM 报告安全**：`v-html` 已有 DOMPurify 且禁止图片/链接，这是好的；但 LLM 仍可能输出 HTML/脚本样式/超长内容；后端应校验 markdown 长度、禁用原始 HTML，前端继续 sanitize。

---

## 五、P1 逐工作包评审

### 5.1 P1 总体判断

P1 目前把“6 期限契约、概率底座、股票并轨、多智能体引擎、前端工作台”放在一个阶段，范围过大；且“全资产”与数据现状冲突。建议拆成：

- **P1a 概率底座（先 5 类有历史数据的资产）**：期货、债券、基金、FX、股票；
- **P1b 报告与前端**：6 期限 API、扇形图、概率矩阵、i18n；
- **P1c 股票并轨**：单独决策；
- **P1d 多智能体**：先结构化 claim + 单/双 agent，再全波次。

期权链与 crypto 不要放在 P1“全资产”里，除非 P0/P2 的数据任务同时完成。

### 5.2 WP04：全资产多期限概率底座

**评审意见**

1. **`HorizonTermMapper` 位置与权威冲突**：PLAN §2 说在 `calendar.py`，WP04 说 `horizon_mapper.py`；应保留 `calendar.py` 为唯一权威，扩展 `HorizonSpec`，避免两套 maturity 逻辑。
2. **统一 6 期限 schema 需要先解决单期限任务模型**：见 B3。建议先定“单 prediction + term_forecasts 子表”还是“6 predictions + batch”，再写 schema/migration；否则 P1 后面会反复改。
3. **`HorizonForecastPoint` 字段不足**：
   - 缺 `base_price`、`currency`、`price_basis`（bid/ask/mid/settlement）、`entry_at/entry_rule`；
   - 缺 `requested_horizon_code`、`effective_horizon_code`、`capped_at/cap_reason`；
   - 缺 `model_artifact_id`、`head_spec_hash`、`probability_artifact_hash`、`calibration_artifact_hash`、`training_cutoff_at`、`source_snapshot_hash`；
   - 缺 `status/reason_codes`，无法表达 `PENDING/UNSCORABLE/INSUFFICIENT_DATA`；
   - `price_quantiles` 应用 Decimal/字符串并带币种、精度；`calibration_metrics` 应带样本量与置信区间。
4. **概率定义需要按资产重写**：
   - “上涨/震荡/下跌”对股票是价格收益，对债券是净价/全价/总回报，对期货是单合约或展期收益，对期权是合约 P&L，对外汇是 base/quote 汇率，对基金是 NAV/场内价格；不能用一个未定义的 `R_net` 覆盖全部。
   - `directional_up_probability` 是毛收益还是净收益？与 `up/flat/down` 的关系是什么？需要不变量：`up+flat+down=1`、`dir_up+dir_down=1`、`dir_up ≥ up`（若 dir 定义包含 up 且不含 flat）。
   - `τ_h` 的定义见 B6/统计专项：不能用 `0.25σ_1d√h` 一个公式覆盖所有资产/期限。
5. **HAR-RV 对全资产不可用**：HAR-RV 需要日内已实现波动率；当前基金/期权/部分 FX/股票只有日线/快照。应明确：
   - 有日内数据的资产用 HAR-RV；
   - 只有日线的资产用 GARCH/EWMA/range-based proxy，并标注模型不同；
   - 或者统一用日频 GARCH/EWMA，不要声称全资产 HAR-RV。
6. **GJR-GARCH/分位数回归依赖**：`arch` 未在锁文件；`statsmodels` 在锁文件但 GJR 支持有限；`scikit-learn` 是传递依赖。需要显式声明并锁定。
7. **非交叉分位数**：等渗投影可以保证单调，但会破坏 CQR 覆盖；应先做 rearrangement 或带单调约束的 quantile regression，再做 CQR，并重新验证覆盖。不能“先 CQR 再等渗”还声称覆盖 80%。
8. **数据充分性**：P1 没有给出每类资产的最小历史长度；365d 需要至少 5–10 年、多个市场状态。基金/期权/部分 FX 没有足够历史，P1 的 365d 只能是 `INSUFFICIENT_DATA`。

### 5.3 WP05：多智能体引擎

**评审意见**

1. **“4 波次 DAG”实际是 4 阶段流水线**：Wave 1 并行、Wave 2 并行、Wave 3 单 agent、Wave 4 并行；把它叫 DAG 会让人误以为有任意依赖调度。建议改称“4-stage parallel pipeline”，并明确每阶段的输入/输出/失败语义。
2. **Agent 拓扑表只有角色名，没有输出 schema**：每个 Agent 必须输出结构化 claims（字段、值、单位、期限、evidence_id、as_of），否则 B8 的校验无法实现。
3. **多空辩论的 token 爆炸**：2 轮交叉反驳会线性放大上下文；必须限制每轮字数、引用数、轮次、总 token，并允许“证据不足，终止辩论”。
4. **快速/标准/深度模式没有 typed schema**：当前 `request_options` 是任意 dict，`research_depth` 是自由字符串（`schemas/stock_analysis.py:81` 默认中文“标准”）。应新增枚举 `FAST/STANDARD/DEEP`，校验并默认 `STANDARD`；不要把语言、深度、模型选择塞进未校验 dict。
5. **并行 LLM 与 DB/预算/取消**：见 B8。需要 semaphore、独立 session、任务级预算预留、超时取消、部分失败降级；否则 4 个 worker × 11 calls 会放大限流和写冲突。
6. **“未启用/无数据源支撑的维度直接 DEGRADED 跳过 LLM”是正确方向**，但需要明确：
   - 判定依据是数据契约还是 Agent 自评？不能由 LLM 自称 degraded；
   - 跳过是否影响章节完整性/证据完整性；
   - 降级是否写入任务/报告/模型卡。
7. **RAG 与历史成绩单**：
   - 必须按用户 ACL、文档 `available_at <= cutoff`、文档版本过滤；
   - 历史成绩单只能用 cutoff 前已成熟的 outcome，不能用未来结果；
   - 需要 citation 到具体文档/outcome，而不是“知识库说”。
8. **Prompt 注入**：新闻正文、链上标签、代币名称、社群文本都是不可信输入；必须分隔、转义、禁止执行指令、禁止工具调用，并在输出 schema 上校验。
9. **模型/Prompt 版本**：需要 `prompt_template_id/version`、`model_version`、`temperature/seed`，写入 `AICallLog` 与报告/模型卡；否则无法复现。
10. **语言**：`locale` 必须是 typed 请求字段，且**不能进入 prediction/decision 哈希**（否则同一决策按语言生成多个 prediction，重复计分）；fallback 的确定性章节也必须本地化，不能中文兜底。

### 5.4 WP06/WP07：RAG 与前端工作台

**评审意见**

1. **前端拿不到 `term_forecasts`**：`AssetResearchResult`、`AssetResearchReport`、`ResearchDecision` 都没有该字段；需要新增 API 字段与前端类型，并保持旧字段兼容。
2. **扇形图需要历史 K 线**：当前结果载荷只有报告 sections，没有历史价格；计划说“历史 K 线无缝衔接”，但没有数据源/接口。需要：
   - 复用 `KlineChart`/市场数据 API，或新增按 cutoff 的历史快照接口；
   - 价格基准、币种、复权、时区与后端一致；
   - 不要在报告中嵌入大段原始历史数据。
3. **模型卡仍无公共接口**：见 P0/WP03。
4. **i18n 不是 3 种语言**：`locale-completeness.test.ts` 要求 `en-US` 为基线，`zh-CN/ja-JP/de-DE/fr-FR/it-IT/ru-RU` 全部键一致；计划只写 `zh-CN/en-US/ja-JP`，新增 key 会直接让 de/fr/it/ru 测试失败。要么补齐 8 种，要么明确“本迭代只做 3 种，其他语言用英文 fallback 且更新测试策略”（需要评审）。
5. **`check_i18n_coverage.py` 只检查 zh/en 两语**（`check_i18n_coverage.py:35-38`），不能替代 8 语 completeness；计划的门禁命令不足。
6. **大文件棘轮**：`AssetAnalysisPage.vue` 已到 1512 基线，任何新增 import/模板都会失败；必须先把现有逻辑抽到 composable/子组件，再接入新面板。`StockAnalysisPage.vue` 也只剩约 9 行。
7. **包体积**：`check_bundle_size.sh` 已有 entry/login closure 预算；新增 ECharts 重度面板应懒加载，避免进入首屏；需要 `npm run build` + bundle 门禁。
8. **可访问性**：ECharts 图表需要文本/表格替代、键盘可达、`aria-label`；`check_frontend_icon_a11y.py` 只覆盖图标，不覆盖图表。Playwright/axe 需要新增用例。
9. **前端状态**：概率面板在 `RESEARCH_ONLY`/`REGION_RESTRICTED`/`INSUFFICIENT_DATA` 下要有明确空态与原因码；不能只显示空白。
10. **买卖措辞**：前端/报告在“研究分布视图”下不得出现 `BUY/SELL/OPEN`；需要后端词法 guard + 前端文案测试。

---

## 六、P2 数字货币专项评审

### 6.1 总体判断

P2 的模型设计方向（Direct Multi-Horizon、HAR-RV/波动率锥、Purged/Embargoed Walk-Forward、CQR/Venn-Abers、双基准挑战、N_eff 披露）在方法论上是合理的；但**数据前提、许可、模型产物、推广门、容量与合規**都没有闭合。按现文档，“行业最佳实践”是目标，不是可验证的交付。

### 6.2 WP08：数据与特征

**评审意见**

1. **链上/MVRV/SOPR/Netflow/解锁数据不是“公开端点”那么简单**：这些通常是商业数据（Glassnode/CryptoQuant/Santiment/TokenUnlocks 等），需要明确来源、许可、费用、历史起点、PIT `finalized_at`、缺失 reason。计划没有列出来源与许可，不能作为可执行任务。
2. **历史 1% 订单簿深度基本不可得**：公开 REST 只给当前快照，历史深度需要自建归档。计划说“采集 ≥2 所实时双边 bid/ask 与 ±1% 深度”，但没有“从何时开始归档、归档多久、训练前是否可用”的规则。应标 `FORWARD_ONLY`，不能用于 4 年回测。
3. **Funding/OI/基差/清算带**：
   - 需要明确交易所、合约类型（永续/季度）、8h/4h/1h 频率归一、币本位/USDT 本位、OI 单位（币/USD）、清算数据是观测还是模型假设；当前仓库没有这些采集。
   - 清算带若由杠杆假设推导，必须标为 `MODEL_ASSUMPTION`，不能当观测特征。
4. **多所复合参考价**：需要时间对齐、时钟偏差、异常报价剔除、稳定币脱锚处理、交易所权重；当前只有 Binance/OKX ticker，Coinbase 未接入。
5. **PIT 宇宙/幸存者偏差**：必须包含已退市币种、上市/下市日期、交易对迁移、稳定币计价变化；否则 4 年回测只看到活下来的币，结果不可信。
6. **P1/P2 顺序冲突**：P1 说“全资产”包括 crypto，但 crypto 质量字段与历史在 P2 才补；P1 的 crypto 6 期限概率无法成立。建议 P1 明确排除 crypto/option，或把 P2 的 crypto 数据任务提前到 P1 前置。

### 6.3 WP09：模型设计

**评审意见**

1. **Direct Multi-Horizon 是正确的**（避免递归方差爆炸），但需要明确：
   - 每个 h 的标签是 `ln(P_{t+h}/P_t)`，entry 用哪一个价格、exit 用哪一个价格、是否含资金费/展期/手续费；
   - 1d/7d 用 1h/4h 特征时，特征窗口与标签是否重叠、是否 PIT；
   - 30d/90d 的 TSMOM、基差、净流、解锁等特征在 cutoff 时是否真的已知。
2. **特征按期限“自适应加权/筛选”需要防过拟合**：在 4 年 × 多币种上做特征选择，很容易用未来信息；应使用 walk-forward 内的特征选择，或固定领域先验特征集，并报告选择稳定性。
3. **双头架构的 Stacking 需要嵌套 CV**：GBDT + Logistic Stacking 的元学习器必须在 walk-forward 内训练，不能用全样本；否则泄漏。
4. **GJR-GARCH + HAR-RV 的组合需要说明**：
   - HAR-RV 通常预测 1 日/多日已实现方差，GJR-GARCH 是参数化条件方差；两者叠加要有权重/验证，不能直接相乘；
   - h 步 GARCH 预测会向长期方差均值回归，365d 的区间可能过窄；需要与历史波动锥/隐含波动率对比。
5. **分位数回归的标准化**：`z = y / σ_hat` 之后做 quantile regression，再乘回 `σ_hat`；必须保证 `σ_hat > 0`、极端值处理、CQR 在同一尺度上校准；等渗投影后再校准会破坏覆盖。
6. **Venn-Abers 是多分类问题**：Venn-Abers 原生是二分类；三分类需要 one-vs-rest + 归一化/区间组合，可能不满足 `sum=1`。需要明确算法与依赖，不能只写名字。
7. **P50 不是期望价格**：对对数正态，`exp(median) ≠ mean`；报告应叫“中位情景价”，不是“目标价/预期价”。

### 6.4 WP10：验证、校准与样本治理

**评审意见**

1. **Purged/Embargoed Walk-Forward 的 purge 必须按实际标签跨度**：见 B6；`hD` 对 21T/252T 不足。
2. **N_eff 必须定义并进入推广门**：
   - 对每日采样、h 日重叠标签，粗略 `N_eff ≈ N / h`；跨币种池化还要除以平均截面相关性/群组数；
   - 不能只看 200 个样本；365d 的 4 年数据只有约 4 个独立周期，必须显式披露“不足以支持统计显著推广”。
   - 建议推广门增加 `effective_sample_count`、`matured_outcome_count`、`long_horizon_independent_cycles`。
3. **Cross-Sectional Pooled Training 需要防“伪独立”**：
   - 币种高度相关（BTC beta），简单池化不会增加多少独立信息；
   - 用 leave-one-coin-out / leave-one-family-out 验证跨币种泛化；
   - 单币权重 ≤25% 只是训练权重，不是有效样本；需要 group CV/block bootstrap。
4. **Block Bootstrap 的 block length 要覆盖最大重叠**（至少 365d 或按实际标签），否则置信区间过窄；4 年数据的 block bootstrap 只有很少独立 block，应报告区间宽度，不要只报点估计。
5. **基准挑战要同口径**：
   - Climatology 基线用每类先验频率、相同 τ_h/成本/entry/exit；
   - Random Walk + Volatility Cone 用同一波动率估计与期限；
   - 用配对 Brier 差/block bootstrap CI 或 DM/HAC 检验，不能只看 BSS 点估计 >0。
6. **多重比较**：6 期限 × 多币种 × 多模型族，必须有 FDR/White Reality Check/Hansen SPA；`multiple_comparisons_controlled` 布尔值不算证据。
7. **CQR 覆盖**：用独立校准集、标准化残差、滚动覆盖；报告每期限/每资产/每 regime 的覆盖率与 binomial CI；不要承诺“稳定逼近 80%/50%”而没有条件。
8. **校准指标**：ECE 要分类/分期限报告；Brier 要多类；BSS 要带 CI；对长周期小样本，ECE 点估计噪声极大，必须有样本量与置信区间。

### 6.5 WP11：研报、合规与调度

**评审意见**

1. **合规双视图需要新契约**：见 B11；默认 CN 下 crypto 直接被 `REGION_RESTRICTED` 清空，P2 的“客观分布视图”必须新增 actionability/策略，否则无法输出。
2. **每日 UTC 00:10 影子评估**：需要明确是 1 个多期限 run 还是 6 个 schedule；如果是 6 个，`prediction_key`/outcome/成本会×6；如果是 1 个，需要 B3 的多期限模型。还要处理交易所维护、缺失 bar、misfire、重试、幂等、租约。
3. **容量/成本**：每日多币种 × 6 期限 × 11 Agent 调用会产生显著 LLM 成本；需要预算上限、并发上限、熔断、降级、采样；不能只在功能上“打通”。
4. **报告准确性**：Agent 对“概率期限结构形态”的解释必须引用量化 claims；不能用自然语言编造“近端偏空/远端偏多”的因果；需要 citation/numeric verifier。
5. **模型卡公开**：需要展示 N_eff、覆盖、BSS/ECE、基准、失效条件、适用范围；当前 `ModelCardResponse` 只有 model_name/owner/hashes/limitations/failure_modes，不足以支撑“可信”。

---

## 七、统计与方法论专项意见

这一节把最重要、最容易在实现中“看起来对但统计上错”的点单独列出。

### 7.1 标签与中性带

1. **先定义每个资产的 `R_net`**：entry/exit 价格基准、币种、总回报/价格回报、carry/roll/coupon、成本、方向约定。对 FX 还要定义 base/quote 与 settlement；对债券定义净价/全价/总回报；对期权定义合约 P&L；对基金定义 NAV/场内价格。
2. **`τ_h` 不应由 `0.25 σ_1d √h` 统一生成**：
   - 用 `τ_h = max(c_rt, k_h * σ_h)`，其中 `σ_h` 来自该期限的波动率锥/GARCH，不是 1d 波动率按日历日缩放；
   - `k_h` 要按资产/期限校准，并做敏感性分析；
   - 对 365d，`0.25*19.1≈4.8σ_1d` 的中性带可能吞掉绝大部分概率，UP/DOWN 只剩尾部，产品含义会失真。
3. **不变量**：
   - `P_up + P_flat + P_down = 1`；
   - `P_dir_up + P_dir_down = 1`（并定义 0 的处理）；
   - `P_dir_up ≥ P_up`（如果 dir 含 up 且 flat 不含方向）；
   - 所有概率 ∈ [0,1]，无 NaN/Inf；
   - `P10 ≤ P25 ≤ P50 ≤ P75 ≤ P90`，且 P10 > 0；
   - `P50` 与 `base_price`、期限、币种一致。
4. **“上涨概率”是标的上涨，不是用户持仓盈利**：对 SHORT 用户，标的上涨是不利；UI/报告必须明确，避免“胜率”误导。

### 7.2 验证

1. **Purge/Embargo**：用实际 `evaluation_time - prediction_time` 的日历跨度；对 21T 至少按 31 日历日 purge；对 252T 按实际跨年日历跨度；不要写 `hD`。
2. **N_eff**：在评估结果、模型卡、推广门中显式；不能把重叠样本当独立样本。
3. **Bootstrap**：用 block bootstrap（block ≥ 最大重叠），不要 iid；对 BSS、净效用、覆盖率都给 CI。
4. **多类 Brier**：`BS = Σ_k (p_k - y_k)^2`；基线用每类先验频率；BSS = `1 - BS/BS_baseline`。
5. **ECE**：明确 top-label 还是 per-class one-vs-rest；报告分箱、样本量、CI；不要用单一 ECE 点估计做硬门。
6. **校准**：温度缩放/Isotonic/Venn-Abers 都要在 purged 的 OOF 校准集上拟合；校准集不能用于模型选择；报告校准前后指标。
7. **CQR**：标准化残差、独立校准集、滚动覆盖；先保证非交叉，再校准；不要“等渗 + CQR”后仍声称覆盖保证。
8. **基准**：Climatology + Random Walk with Volatility Cone，同 τ/成本/entry/exit；配对检验；长周期允许“无显著技能”，输出先验/宽区间，不强行给方向。
9. **多重比较**：6 期限 × 资产 × 模型族；FDR/White Reality Check/Hansen SPA；`multiple_comparisons_controlled` 必须是方法+结果，不是布尔。
10. **推广门**：`sample_count`、`unique_evaluation_days`、`effective_sample_count`、`matured_outcome_count`、`forward_shadow_days`、`bss_ci_lower > 0`、`coverage`、`calibration`、`max_instrument_share`、`artifact_hash` 全部可验证；长周期无独立样本时不推广。
11. **模型卡**：至少包含数据集/特征版本、训练截止、标签定义、τ、成本模型、样本量/N_eff、BSS/ECE/覆盖 CI、基准、适用范围、失效条件、监控指标、再训练触发。
12. **不要把“历史回测好”当“概率校准好”**：方向胜率、BSS、覆盖率、净效用是四个不同指标，必须分开报告。

### 7.3 评估链路的现有 Bug 清单

P0/P1 应把以下作为同一张修复单：

| 位置 | 问题 | 修复 |
|---|---|---|
| `evaluation.py:249-267` | ECE 只统计正确类、accuracy 固定 1、最后 mean 而非标准公式 | 按 top-label/per-class 重写 + 已知值单测 |
| `evaluation.py:231-233` | 多类基线只算 `labels[0]` | 每类先验频率的多类 Brier |
| `evaluation.py:236-246` | iid bootstrap | block bootstrap |
| `evaluation.py:172-190` | audit flags 硬编码 True、manifest 占位 | 从 folds/attempts 生成 |
| `promotion.py:100-121` | 用硬编码布尔值做推广门 | 用可验证指标 + N_eff |
| `plugins/base.py:547-565` | head hash 随预测 cutoff 变化 | 稳定 head + model artifact id |
| `outcomes.py:409-414` | 缺成本即不可计分 | 版本化成本快照 + 假设标记 |
| `outcomes.py:416` | 只用净收益符号分 LONG/SHORT/NEUTRAL | 增加 τ 带/多类标签/分位覆盖 |

---

## 八、PIT、数据与许可专项意见

### 8.1 观测时点模型

建议把 `RawObservation` 的时点语义补齐为：

| 字段 | 含义 | 用途 |
|---|---|---|
| `observed_at` | 数据本身对应的时间（报价时间、bar 收盘、指标时点） | 业务时间 |
| `published_at` | 来源首次公开的时间（财报披露、新闻发布、链上 finalized） | PIT 可用性 |
| `available_at` | 本系统第一次可获得的时间（`max(published_at, source_available_at)`） | 决策可用性 |
| `retrieved_at` | 本次实际抓取时间 | 审计/延迟 |
| `bar_close_at` | K 线收盘时间 | 日线/小时线 |
| `finalized_at` | 链上最终确认时间 | 链上 PIT |
| `is_live` | 是否实时快照 | 区分历史/实时 |

规则：

- `available_at > cutoff_at` 的观测不得进入特征；不得 clamp 成 cutoff。
- 日线/小时线必须用 `bar_close_at`，不能用日期午夜。
- 同一 section 的不同字段可以有不同的时点；不能共用 `domain_observed_at`。
- 历史模式和实时模式分开；实时模式的报价记录 `retrieved_at`，不能回填历史。
- 任何“缺失”保持 `None + reason_code`，不能填 0 或伪造时间。

### 8.2 数据来源与许可

1. 新来源必须先注册 `AssetDataSourceRegistry`：`source_id/asset_types/allowed_uses/jurisdictions/license_status/effective_from/effective_to`；只有 `APPROVED/RESEARCH_APPROVED` 可用。
2. 链上、解锁、深度数据要列明供应商、许可、费用、历史起点、更新频率、可否再分发；没有许可的字段不得进入公开报告。
3. 交易所公开行情要遵守 ToS/rate limit；`NetworkPolicy` 目前只是声明，AkShare 实际调用未经过统一 HTTP 客户端，需补真正的域名白名单/SSRF 防护/断路器。
4. 历史盘口深度只能 forward-only；在积累足够样本前，不能作为训练特征，只能作为“当前市场状态”展示。
5. 数据宇宙要 PIT：上市/下市、交易对迁移、稳定币计价、退市币；否则长周期回测有幸存者偏差。
6. 数据质量要输出覆盖率：按资产/期限/字段统计缺失率、PIT 拒绝率、到期可评分率；不能只报“任务成功”。

### 8.3 资产—数据—期限矩阵

建议 PLAN 增加一张表，至少覆盖：

| 资产 | 历史数据 | 期限可行性 | 当前阻塞 |
|---|---|---|---|
| 股票 | 日线/财务/新闻（opendata） | 1d–365d 可能 | 股票权威/6 期限存储/新闻 PIT |
| 期货 | CFFEX 当前；商品待扩展 | 1d–180d 可能；365d 需连续/展期 | 交易所日历/乘数/保证金/主力 |
| 债券 | 日线/曲线/条款 | 1d–180d；365d 受到期限制 | 字段级时点/流动性 |
| 基金 | 当前无历史净值 | 1d–90d；长周期不足 | 历史净值/费率/持仓/跟踪 |
| 外汇 | 现货/历史有限 | 1d–90d；365d 需更长历史 | 日历/报价方向/carry |
| 期权 | 当前无 chain/历史；IV 仅单合约快照 | 受到期限制，1d–90d 为主 | chain/cost/quote_at/surface |
| 数字货币 | Binance 1d/1h；无衍生品/链上 | 1d–90d 可做；365d 样本不足 | 多所/深度/Funding/OI/链上/许可 |

没有这张表，P1“全资产”无法排期。

---

## 九、LLM、多智能体与安全专项意见

### 9.1 数值权威

- **唯一数值来源**：量化引擎输出 `term_forecasts`、`calibration_metrics`、`base_price`、`maturity_at`；LLM 只能引用，不得生成。
- **结构化 claim**：见 B8 的 JSON 示例；后端按白名单字段渲染，拒绝自由数字。
- **verifier**：逐 claim 校验 `field` 存在、`value` 在容差内、`horizon_code` 匹配、`evidence_id` 属于当前 prediction、`as_of_at <= cutoff`；未通过则整段降级/删除。
- **词法 guard**：公开分布视图禁止 `BUY/SELL/OPEN/ADD/REDUCE/CLOSE` 及中文买卖指令词；保留“研究/风险/区间”措辞。
- **章节完整性**：校验必填 section_id、顺序、标题、证据数；缺章节则回退确定性版本。

### 9.2 Prompt 注入与 RAG

- 新闻/链上/社群/代币名是不可信输入：分隔符、长度限制、禁止指令、禁止工具调用；系统提示与用户内容分层。
- RAG 只检索当前用户有权访问、`available_at <= cutoff` 的文档版本；返回 doc_id/chunk_id/版本；禁止跨用户。
- 历史成绩单只用 cutoff 前已成熟 outcome；样本量/cohort 要显示，避免“挑好样本”。
- LLM 输出不执行任何代码/工具；不自动发布到知识库，需用户确认。

### 9.3 预算/并发/可观测

- 复用 `AIBudgetService` 作为唯一预算权威；`AICallLog` 记录每次调用的实际 usage/cost、model、prompt version、status、latency。
- 任务级预算：启动时预留，调用后结算；并行调用用原子 reservation，避免竞争。
- 并发：provider/model 级 semaphore；每任务最大并行 agent；超时/取消/重试上限；熔断。
- 指标：每 wave 的调用数、token、成本、失败率、引用拒绝率、降级率、P95 延迟；按资产/期限/模型维度。
- 降级：预算/限流/超时/引用失败/数值不一致 → 确定性报告 + `REPORT_DEGRADED`；不能空白，也不能伪装成功。
- 语言：`locale` typed，排除出 prediction hash；fallback 本地化；8 语或明确 fallback 策略。

---

## 十、工程、前端与迁移专项意见

### 10.1 文件与代码组织

- P0 先拆 `schemas/asset_research.py`、`providers/akshare.py`、`AssetAnalysisPage.vue`；`orchestrator.py` 先抽出报告/Agent/成本/持仓上下文到独立模块，再加新逻辑。
- 新文件按职责拆分，目标 <600 行（比门禁 1000 更严），提示词/模板放数据文件；不要继续堆 `orchestrator.py`。
- `large_file_ratchet` 基线更新必须由“有意的拆分”触发，并单独评审；不能用 `--update` 掩盖增长。

### 10.2 依赖与迁移

- 显式声明：LightGBM 或 sklearn HistGradientBoosting；arch 或 statsmodels；scipy；pandas/numpy（如直接使用）；更新 `requirements.txt` 与 `requirements-prod.lock`，通过 `check_deps_sync`。
- 新增表/字段：Alembic + ORM drift + migration safety + heads；SQLite/MySQL/Postgres 都要测；JSON/Decimal/时区/CHECK 约束要兼容。
- 旧数据：`horizon_code="standard"` 的映射（明确是 20d 还是 30d）、旧 head hash、旧 outcome、旧 report；不能静默重算。
- API 兼容：`AssetAnalysisResultResponse` 增加字段是 additive；不要改旧字段语义；`/api/v1/stock-analysis` 保持旧字段，6 期限用新增字段。
- 模型产物：新增 content-addressed store（模型、特征 schema、校准集、训练配置、代码 commit），`probability_artifact_hash` 必须能解析到实际产物；模型卡引用产物哈希。

### 10.3 前端

- 持仓上下文：数量/过期时间/确认；或原子后端接口；降级提示；幂等；不要伪造数量。
- 模型卡：公共接口；按 prediction/head；只读安全字段；空态。
- 扇形图：历史数据接口/懒加载/文本替代/键盘/a11y；币种/基准/时区一致。
- 概率矩阵：每个期限的 UP/FLAT/DOWN、P50、BSS/ECE、样本量、状态/原因码；`RESEARCH_ONLY` 空态。
- i18n：8 语或明确策略；新增 key 全量；后端 report title/disclaimer 本地化。
- 包体积：ECharts 懒加载；bundle 门禁；首屏不引入。

### 10.4 安全

- 外部数据：真实域名白名单/SSRF/DNS rebinding/超时/响应大小/断路器；不要只声明 `NetworkPolicy`。
- LLM：注入、XSS、超长输出、敏感信息、RAG ACL、模型密钥。
- 持仓隐私：用户声明的 LONG/SHORT 数量属于敏感上下文；报告/导出/知识库发布要脱敏或明确可见范围。
- 审计：每次预测/报告/模型卡/推广/发布都有不可变证据 hash；不要用占位 hash。

---

## 十一、验收与测试建议

### 11.1 现有门禁需要补的项

TODO 的标准命令应增加：

```bash
# 迁移与数据模型
python scripts/ci/check_alembic_heads.py
python scripts/ci/check_migration_safety.py
python scripts/ci/check_orm_schema_drift.py

# API 与前端产物
python scripts/ci/check_api_compat.py
./scripts/ci/check_bundle_size.sh
python scripts/ci/check_complexity_budget.py

# 安全
bandit -r src/backend/app
pip-audit
```

并明确每个任务至少跑：相关单测 + `ruff` + `mypy` + 迁移测试 + API/前端契约测试；不能只跑全量 `pytest -m "not e2e"`。

### 11.2 必须新增的测试类型

| 类型 | 内容 |
|---|---|
| PIT 对抗 | 篡改 cutoff 后数值、`available_at/published_at/retrieved_at`、同日未收盘 bar；输出 0 变化 |
| 日历/到期 | 节假日、半天市、闰年、FX 双日历、期货最后交易日、`EXPIRY_CAPPED` |
| 概率不变量 | 3 类归一、方向概率关系、分位单调、P10>0、无 NaN/Inf |
| 校准 | 已知 ECE/Brier/BSS、多类基线、per-class 可靠性、CQR 覆盖 CI |
| 样本治理 | purge/embargo 实际跨度、N_eff、block bootstrap、长周期不足 |
| 模型身份 | 同一模型跨 cutoff 稳定 head；推广后下一交易日命中；artifact 哈希可解析 |
| Outcome | 6 期限分别到期、分别评分、未到期不计分、错误 maturity 拒绝 |
| LLM | 结构化 claim、数值篡改、伪造 evidence、缺章节、预算/并发/超时/降级、注入 |
| RAG | 跨用户拒绝、cutoff 后文档拒绝、版本引用 |
| 前端 | 6 期限面板、空态、i18n 8 语、a11y、bundle、持仓表单 |
| 迁移 | SQLite/MySQL/Postgres、回滚、旧数据兼容 |
| 容量 | 多资产 × 6 期限 × Agent 的 P95 延迟/成本/限流 |

### 11.3 验收证据分级

建议每个交付明确：

- `UNIT`：单测/fixture；
- `FAKE`：fake provider/LLM；
- `REAL_DATA`：真实来源、真实 cutoff；
- `REAL_LLM`：真实模型调用；
- `SHADOW`：真实影子运行；
- `PROD`：生产。

不能用 `UNIT/FAKE` 证明真实数据可用；不能用“任务成功”证明概率校准；不能用“有报告”证明 LLM 数值正确。

---

## 十二、建议的拆分与里程碑

| 阶段 | 范围 | 退出条件 |
|---|---|---|
| **209A 基础修复** | WP00 + P0：依赖/拆文件/公共概率契约/模型头身份/成本表/PIT/字段级 Provider/前端持仓/模型卡公共接口 | 所有 P0 契约测试通过；导出/API/发布一致；PIT 无前视；大文件门禁通过 |
| **209B 概率底座（5 类）** | 期货/债券/基金/FX/股票：`HorizonSpec` 扩展、日历、6 期限 schema、outcome、per-horizon promotion、基线模型 | 5 类资产在真实历史数据上产出 6 期限概率/分位；到期可评分；BSS/ECE/覆盖有 CI；未推广不冒充 |
| **209C 股票并轨/期权链** | 股票权威选择/迁移；期权 chain/IV/cost/quote_at；股票 6 期限存储 | 股票单一权威；期权质量门通过；API 兼容；回滚演练 |
| **209D 数字货币专项** | 多所/衍生品/链上/解锁/深度；模型/校准/模型卡；合规分布视图；每日影子 | 数据许可/注册；N_eff/基准/覆盖；成本/容量/合规 gate |
| **209E 多智能体** | 结构化 claim、Wave 1–4、RAG、预算/并发、三语/8 语、前端辩论视图 | 数值 100% 可核验；降级可观测；成本/延迟达标；安全测试通过 |

> 如果用户希望保留“P0/P1/P2”三段式，也可以把 209A=原 P0、209B=原 P1 的 5 类资产部分、209C=原 P2、209D=原 P1 的股票/期权/Agent 部分。关键不是名字，而是**每段有独立可验收闭环**。

---

## 十三、风险登记

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 公共概率契约冲突导致导出/发布失败 | 高 | 高 | 先定 publication tier；API/导出/发布统一校验 |
| head hash 不稳定导致无法推广/聚合 | 高 | 高 | 分离 head 与 model artifact；迁移旧数据 |
| PIT clamp/日线午夜导致前视 | 高 | 高 | 字段级 available_at；bar_close_at；禁止 clamp |
| 长周期样本不足但被“200 样本”放行 | 高 | 高 | N_eff/matured outcome 进推广门；长周期不推广 |
| 基金/期权/crypto 数据缺口导致 P1 全资产失败 | 高 | 高 | 缩 P1 范围；补数据任务/许可；按资产 gate |
| 链上/解锁/深度数据不可得/无许可 | 高 | 高 | 明确供应商/许可；forward-only；缺失 reason |
| LLM 成本/并发/DB 冲突 | 高 | 中高 | semaphore/任务预算/独立 session/熔断 |
| 数值篡改无法拦截 | 高 | 高 | 结构化 claim + numeric verifier |
| 默认 CN 合规清空 FX/Crypto | 高 | 高 | 新 distribution tier；词法 guard；政策审批 |
| 大文件/依赖/迁移门禁失败 | 高 | 中 | WP00 拆分/依赖/迁移门禁 |
| 股票双权威 | 高 | 高 | 先定权威与迁移；不要默认双写 |
| 范围过大/工期不可控 | 高 | 高 | 拆阶段；DoD；容量模型；灰度 |

---

## 十四、开工前最小修订清单

在重新评审前，PLAN/TODO 至少应完成以下修订：

- [ ] 明确公共概率的 publication tier：推广后公开，还是新增 `RESEARCH_DISTRIBUTION_ONLY`；同步 API/导出/发布/前端/测试。
- [ ] 分离 `head_spec_hash` 与模型产物身份；定义稳定 head、`model_artifact_id`、训练截止、校准版本；给出旧数据迁移。
- [ ] 明确 6 期限的数据模型：单 prediction + term_forecasts，还是 6 predictions；补 DB/API/outcome/promotion/migration。
- [ ] 重写 PIT 修复：字段级 `available_at`、bar close、live/historical 模式，禁止 clamp；补日线同日泄漏修复。
- [ ] 用来源化交易所/FX/NAV/期货日历替代固定 252T/21T；`EXPIRY_CAPPED` 落库；期货展期规则。
- [ ] 修 `evaluation.py` 的 ECE/Brier/BSS/bootstrap/audit flags/manifest；N_eff 进入推广门；多重比较方法。
- [ ] 给出资产 × 期限 × 数据 × 许可 × 历史长度矩阵；P1 缩到有数据的 5 类或补齐数据任务。
- [ ] 定义结构化 claim schema + numeric verifier + prompt injection/RAG ACL/并发/预算方案。
- [ ] 股票单一权威决策与迁移方案；补 stock 的 PublicAssetType/registry/quality/details/report/identity。
- [ ] 增加 WP00：拆文件、依赖锁定、迁移门禁、模型产物存储、公共模型卡接口。
- [ ] 明确默认 CN 下 FX/Crypto 的 distribution view 与词法 guard；或把概率公开列为非目标。
- [ ] 把 18 个任务拆到可合并粒度，每项写 DoD、失败降级、测试、回滚、证据等级。
- [ ] 补容量/成本模型：每日资产数 × 6 期限 × Agent 调用 × token/成本；硬预算/并发/熔断。
- [ ] 补标准门禁：Alembic/ORM/API/bundle/complexity/security；补前端 8 语或明确 fallback 策略。

---

## 附录 A：关键证据索引

| 位置 | 用途 |
|---|---|
| `src/backend/app/services/asset_research/plugins/base.py:95-103` | capability 与 required 检查 |
| `src/backend/app/services/asset_research/plugins/base.py:547-565` | head hash 含 `training_cutoff_at`，随预测时点变化 |
| `src/backend/app/services/asset_research/plugins/base.py:586-595` | 六类资产 required capabilities（无 stock） |
| `src/backend/app/services/asset_research/plugins/base.py:240-277` | 单 horizon outcome 接口 |
| `src/backend/app/services/asset_research/providers/akshare.py:184-185` | `observed_at > cutoff` 丢弃 |
| `src/backend/app/services/asset_research/providers/akshare.py:215` | 历史日线午夜时点 |
| `src/backend/app/services/asset_research/providers/akshare.py:316` | 日线只按日期过滤 |
| `src/backend/app/services/asset_research/providers/akshare.py:605` | 债券共用 domain observed_at |
| `src/backend/app/services/asset_research/providers/akshare.py:1008`、`:1126`、`:1219` | FX/期权/加密 capabilities |
| `src/backend/app/services/asset_research/providers/akshare.py:430`、`:405` | 期货仅 CFFEX |
| `src/backend/app/services/asset_research/evaluation.py:172-190` | 硬编码 audit flags / 占位 manifest |
| `src/backend/app/services/asset_research/evaluation.py:231-267` | 多类基线错误、ECE 错误、iid bootstrap |
| `src/backend/app/services/asset_research/promotion.py:100-121` | 用 audit flags 做推广门 |
| `src/backend/app/services/asset_research/citation_verifier.py:16-67` | candidate-only keys、section 级 evidence |
| `src/backend/app/services/asset_research/reports.py:181-183`、`:244-254` | 占位章节、公共载荷含完整决策 |
| `src/backend/app/services/asset_research/artifacts.py:211-213`、`:403-406` | 导出/发布校验 |
| `src/backend/app/services/asset_research/decision.py:24-68`、`:164-217` | 受限/未推广清空 heads；publication gate |
| `src/backend/app/services/asset_research/compliance.py:41-53` | 默认 CN 下 FX/Crypto 受限 |
| `src/backend/app/services/asset_research/calendar.py:1-7`、`:68-101` | 来源日历、禁止星期推断 |
| `src/backend/app/services/asset_research/outcomes.py:409-434` | 缺成本不可计分、方向成功口径 |
| `src/backend/app/services/asset_research/orchestrator.py:150-156` | 全局模型/校准版本常量 |
| `src/backend/app/services/asset_research/orchestrator.py:2031-2045`、`:2500-2512` | 单 horizon 推广查询 |
| `src/backend/app/services/asset_research/orchestrator.py:2194-2227` | `_frozen_cost_snapshot` |
| `src/backend/app/services/asset_research/orchestrator.py:2862-2897`、`:2914-2950` | 持仓上下文校验/静默降级 |
| `src/backend/app/services/asset_research/llm_report_generator.py:60-64`、`:84-89` | `used_tokens=0`、估算核销 |
| `src/backend/app/services/asset_research/llm_provider.py:62-71` | 丢弃 usage |
| `src/backend/app/services/asset_research/model_governance.py:119-143` | 模型卡响应内容 |
| `src/backend/app/api/asset_research.py:570-587` | 模型卡仅 admin |
| `src/backend/app/services/stock_analysis/analysis_engine.py:37-125`、`:183-209`、`:358-411` | 13 阶段串行、无 locale、模块不裁剪 |
| `src/backend/app/services/stock_analysis/pipeline.py:1015-1029` | 目标价推导、60/0 评分 |
| `src/backend/app/services/stock_analysis/signal.py:66-83` | LLM 文本目标价正则 |
| `src/backend/app/services/asset_research/stock_compat.py:1-6` | legacy stock 权威、lossy compatibility |
| `src/backend/app/services/asset_research/stock_dual_write.py:38` | 双写默认 OFF |
| `src/backend/app/services/asset_research/data.py:207-208` | stock 直接拒绝 |
| `src/backend/app/schemas/asset_research.py:20-21`、`:33-43`、`:654-662`、`:672-695`、`:1079-1085` | PublicAssetType、MaturityReason、Details、单 horizon、Result |
| `src/backend/app/models/asset_research.py:757`、`:816-841` | prediction 单 horizon、outcome 唯一键/CHECK |
| `src/backend/app/schemas/stock_analysis.py:81` | research_depth 自由字符串 |
| `src/frontend/src/views/investment/AssetAnalysisPage.vue:299-301`、`:1045` | 模型卡 null、持仓上下文提交 |
| `src/frontend/src/api/assetResearch.ts:232-333` | 无 `createPositionContext` 方法 |
| `src/frontend/src/i18n/__tests__/locale-completeness.test.ts:40-73` | 8 语键一致性 |
| `scripts/dev/check_i18n_coverage.py:35-38` | 仅 zh/en 检查 |
| `scripts/ci/large_file_ratchet.py:28`、`:49-78` | 新文件 1000 行、基线只缩 |
| `src/backend/app/settings/asset_research.py:60-70`、`:166-238` | 默认 CN、LLM 预算默认值 |
| `src/backend/app/services/ai_observability/budget.py:97-104` | 按 `estimated_cost_usd` 聚合 |
| `src/backend/app/models/ai_call_log.py:28-38` | token/cost 字段 |
| `src/backend/app/services/ai_router/router.py:28-70` | 无 semaphore/rate limit |
| `src/backend/app/services/asset_research/registry.py:6-55` | 无 stock 插件 |
| `src/backend/app/services/asset_research/types.py:18` | AssetResearchAssetType 六类 |
| `src/backend/app/services/asset_research/reports.py:14-110` | 无 stock 报告大纲 |
| `src/backend/app/services/asset_research/plugins/asset_quality_checks.py:516-540` | 未知资产默认 crypto 检查 |
| `src/backend/requirements.txt`、`config/requirements-prod.lock`、`src/backend/pyproject.toml` | purgedcv/sklearn/scipy；无 LightGBM/arch 显式依赖 |
| `scripts/ci/check_bundle_size.sh:7-12` | 前端包体积预算 |

---

## 附录 B：建议的验收指标（可直接放入 TODO DoD）

1. **PIT**：所有进入特征的观测满足 `available_at <= cutoff_at`；篡改 cutoff 之后任意数值/时间戳，预测哈希与概率输出 0 变化；同日未收盘日线不得进入。
2. **期限**：6 期限 maturity 由来源日历解析；节假日/半天市/闰年/FX/期货最后交易日测试通过；`EXPIRY_CAPPED` 有 `requested/effective` 两字段。
3. **概率**：每期限 `UP+FLAT+DOWN=1`（误差 ≤1e-6）；`DIR_UP+DIR_DOWN=1`；`P10≤P25≤P50≤P75≤P90`；P10>0；无 NaN/Inf。
4. **校准**：per-class ECE 有 CI；多类 Brier/BSS 相对 Climatology 与 Random Walk 的 CI；`[P10,P90]` 覆盖 80%±5%，`[P25,P75]` 覆盖 50%±5%（按期限/资产/regime 报告）。
5. **样本治理**：评估结果包含 `N_eff`、`matured_outcome_count`、`block_length`；365d 无足够独立周期时不得标记 `PROMOTED`。
6. **推广**：per-horizon 注册/推广；同一模型跨 cutoff 稳定 head；推广后下一交易日命中；artifact hash 可解析；模型卡包含 N_eff/覆盖/基准/局限。
7. **Outcome**：6 期限分别到期、分别评分；未到期不计分；错误 maturity/错误 horizon 拒绝；概率型 outcome 有 Brier/分位覆盖字段。
8. **LLM**：所有数值/目标价/概率来自结构化 claim；数值篡改/伪造 evidence 100% 拦截；缺章节/超预算/超时/限流可降级；`AICallLog` 有实际 usage/cost；并发安全。
9. **安全**：Prompt 注入测试、RAG 跨用户/cutoff 测试、SSRF/域名白名单测试、XSS/sanitize 测试、密钥不落日志。
10. **工程**：Alembic/ORM/API/bundle/complexity/security 门禁通过；新文件 <600 行、现有文件不增长；依赖锁一致；SQLite/MySQL/Postgres 迁移回滚通过。
11. **前端**：6 期限面板在 `RESEARCH_ONLY/REGION_RESTRICTED/INSUFFICIENT_DATA` 有空态与原因码；历史 K 线/币种/时区一致；8 语文案完整；键盘/屏幕阅读器可用；bundle 预算通过。
12. **成本/容量**：单任务 P95 token/成本 ≤ 预算；每日影子总成本 ≤ 上限；外部 API 限流/断路器生效；失败不无限重试。

---

**评审结论重申**：迭代 209 的“问题诊断 + 目标方向”值得保留；但当前 PLAN 的**契约、统计、PIT、数据、模型治理、工程门禁**六个方面都不足以支撑“直接开工”。建议按本报告第十四节的最小修订清单修订后，再进入 P0 实施；P1/P2 需重新拆分并降级承诺。
