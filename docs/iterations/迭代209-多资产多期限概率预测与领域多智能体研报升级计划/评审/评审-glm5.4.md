# 迭代209 需求评审报告

> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/`（README.md / PLAN.md / TODO.md，基线 `dev@fb9ea90af`）
> 评审日期：2026-12-07
> 评审方式：独立评审。仅阅读迭代计划文档与仓库代码，未参考任何其他评审报告。
> 代码证据：所有"现状"结论均来自对 `src/backend/app/services/asset_research/`、`stock_analysis/`、`stock_signal/`、`src/frontend/src/`、`scripts/ci/` 及 `pyproject.toml`、Alembic 迁移目录的直接阅读；定量结论由 Python 验算得出。

---

## 0. 总体结论

**结论：有条件通过（Conditional Go）。** 方向正确、问题诊断大部分准确，但计划在三个层面存在必须先行解决的硬缺口，不建议按当前粒度直接进入 P1/P2 实施。

| 维度 | 评价 | 说明 |
|---|---|---|
| 问题诊断准确性 | **较高** | 7 项核心断言中 6 项与代码完全吻合，1 项部分失实（见 §1） |
| 方向正确性 | **高** | "量化垄断数值 + 智能体只做归因"、PIT 防穿越、Purged CV 均为正确原则 |
| 统计方案严谨性 | **中等** | 存在 4 处方法学缺陷（Venn-Abers 适用性、BSS 基线、校准泄漏、跨期限一致性） |
| 架构可落地性 | **不足** | 与现有 `calendar.py`、`citation_verifier`、`PublicAssetType`、`stock_compat` 存在 4 处未识别冲突 |
| 工程可行性 | **不足** | 缺少 3 类生产依赖、Alembic 多 head 未处理、i18n 只覆盖 3/7 语言 |
| 范围控制 | **偏大** | P0+P1+P2 共 11 个 WP、18 个任务，单迭代跨度约为合理值的 2～3 倍 |

**必须先解决的 3 个阻塞项（Blocker）：**

1. **B-01** `citation_verifier` 当前把 `probabilities` 列为"候选专用字段"并拒绝任何公开载荷出现该键，而 P1/P2 的研报核心内容恰恰是 6 期限概率。不先重构 verifier 与 `ReportSection` 结构，WP05/WP11 无法按设计交付（§4.1）。
2. **B-02** WP04 要"新增 `HorizonTermMapper` 位于 `calendar.py`"，但该文件已存在且其设计原则是**拒绝任何日历推断回退**（仅接受冻结的来源日历，覆盖不足即返回 `COMMON.CALENDAR_UNAVAILABLE`）。计划第 2 节的固定映射表（`7d→5T`、`365d→252T`）与现有模块的契约直接矛盾，且会破坏现有 `_unavailable` 语义（§4.2）。
3. **B-03** WP09 依赖 GBDT（LightGBM/HistGradientBoosting）与 GJR-GARCH，但后端生产依赖中**没有** scikit-learn、LightGBM、statsmodels/arch；`numpy` 还被钉在 `1.26.4`。计划未列出任何依赖变更（§6.1）。

**强烈建议（Strong）：** 将 P0 单独作为一个迭代先落地并验证，P1 在 B-01/B-02 解决后启动，P2 待 P1 的校准底座稳定后再启动（§7）。

---

## 1. 计划断言与代码现状逐项核对

| # | 计划断言 | 核对结果 | 证据 |
|---|---|---|---|
| 1 | `asset_research/llm_report_generator.py` 在编排器中未被调用 | ✅ **属实** | 全仓 grep `generate_llm_report_sections` 仅定义处 1 个命中，无调用方；`orchestrator.py:2135` 仅调用 `plugin.build_report_sections` |
| 2 | 多资产端使用硬编码伪概率 `0.58/0.18/0.24` | ✅ **属实** | `plugins/base.py:488-541`，期权 IV 头为 `0.54/0.18/0.28`，`calibration_version="not-promoted-v2"` |
| 3 | 股票端独立双 Sigmoid，概率和 ≠ 1 | ✅ **属实** | `stock_signal/decision_policy.py:99-101`：`watch = 1 - |buy - sell|`，三者之和可为 0～2 |
| 4 | `pipeline.py` 写死 `fundamental_score=60.0/0.0`、`news_score=60.0/0.0` | ✅ **属实** | `pipeline.py:1027-1029` |
| 5 | `StockSignalExtractor` 从 LLM 文本正则抽取目标价 | ✅ **属实，但需限定** | `signal.py:66-83` 正则含 `[¥￥$](\d+...)` 等宽泛模式；但 `analysis_engine.py:211-220` 优先使用 `structured_signal_decision`，仅在缺失时才回退正则 |
| 6 | `evaluation.py` 的 ECE 存在数学错误 | ✅ **属实** | `evaluation.py:249-267`：仅将真实类的概率入箱，`mean_accuracy` 恒为 1.0，结果等价于 `1 − E[p(真实类)]` 而非 ECE |
| 7 | `check_token_budget` 硬编码 `used_tokens=0` | ✅ **属实** | `llm_report_generator.py:60-64` |
| 8 | 前端持仓上下文非 UNKNOWN 必现 `POSITION_CONTEXT_INVALID` | ✅ **属实** | `AssetAnalysisPage.vue:1040-1048` 不传 `position_context_snapshot_id`；`orchestrator.py:2870-2872` 在 `snapshot_id is None` 且 context≠UNKNOWN 时抛错 |
| 9 | `ModelCardPanel` 绑定 `:model-card="null"` | ✅ **属实** | `AssetAnalysisPage.vue:300` |
| 10 | Provider `capabilities` 与 `_required_capabilities` 不对齐 | ✅ **属实** | `base.py:586-595` 要求 fund=`{official_nav, benchmark}`、fx=`{price, calendar, price_convention}`、option=`{price, option_chain, contract_terms}`、crypto=`{price, venue}`；Provider 实际声明 fund=`[nav, benchmark, etf_quote]`、fx=`[spot, reference_rate, history]`、option=`[spot, contract_list, greeks_approximate]`、crypto=`[spot, venue_orderbook]` |
| 11 | `AkShareFuturesProvider` 仅查中金所 | ✅ **属实** | `akshare.py:405` 仅 `futures_contract_info_cffex`，`_PRODUCT_NAMES` 仅 8 个中金所品种 |
| 12 | 纯碱 `sa` 配置误写"按股票资产处理" | ✅ **属实** | `config/ai_research_profiles.yaml:405-456`，`prompt` 第 3 条研究方向为"按股票资产处理，必须控制单票仓位…" |
| 13 | `observed_at > cutoff_at` 导致观测清空 | ✅ **属实** | `akshare.py:184` `if observed_at is None or observed_at > cutoff_at: return`；`_okx_quote:1248` 与 `_option_quote:1152` 用 `now()` 作 observed_at |
| 14 | 到期评估落入 `OUTCOME_COST_SNAPSHOT_MISSING` | ✅ **属实** | `outcomes.py:409-414`；`orchestrator.py:2211-2227` 只从 `raw_fields[asset_type]["cost_snapshot"]` 读取，而 6 个 AkShare Provider 均未写入该字段 |
| 15 | 股票 13 阶段"全串行调用" | ✅ **属实** | `analysis_engine.py:183-209` `for stage in _STAGES: await self._call_stage(...)`，13 个 stage |
| 16 | 股票引擎"忽略模块裁剪与多语言参数" | ⚠️ **部分失实** | `research_depth` 与 `selected_modules` **确实**被传入 prompt（`analysis_engine.py:188-189, 389-390`）。真正缺失的只有 locale：system prompt 硬编码"生成中文研究文本"（`:243`），输出要求"使用中文"（`:405`），`enhance()` 签名无 locale 参数 |
| 17 | 前端 `AssetAnalysisPage.vue` 持仓上下文报错 | ✅ 属实（见 #8） | — |
| 18 | "升级 `CryptoReportOutline`" | ⚠️ **名称不存在** | 代码中无 `CryptoReportOutline`；实际为 `reports.py:96-109` 的 `_ASSET_REPORT_OUTLINES["crypto"]`（12 章节）与 `asset_report_outline()` |
| 19 | 新建"跨所深度加权参考价（Composite Mid Price）" | ⚠️ **已有实现** | `plugins/crypto/market_quality.py` 已实现 `calculate_crypto_market_quality`（深度加权、去重、脱锚检测）；WP08 应定位为"接入 Provider"，而非新建 |
| 20 | 单文件不超过 600 行 | ⚠️ **与门禁不一致** | `scripts/ci/large_file_ratchet.py` 的 `NEW_FILE_LINE_LIMIT = 1000`；`large_file_baseline.json` 中 `orchestrator.py` 基线 3044、`plugins/base.py` 基线 1948 |

**核对小结：** 计划对现状的诊断可信度高，可以作为 P0 的事实依据。但 #16、#18、#19、#20 四处需要修正措辞，否则会误导实施者去做"已存在"或"不必要"的工作。

---
## 2. P0 评审：断链修复（WP01–WP03）

P0 的问题识别是准确的，但修复方案有 5 处需要补强。

### 2.1 【高】`observed_at` 修复规则过于简化，会掩盖债券 Provider 的独立缺陷

计划 WP01-3 提出"优先解析上游 `quote_at/trade_time`，否则锚定 `min(upstream_timestamp, cutoff_at)`"。这个规则本身正确，但遗漏了一个独立的、更严重的缺陷：

- `AkShareBondProvider._snapshot`（`akshare.py:604-606`）：`observed_date = 到期日`，`observed_at = 到期日 00:00 UTC`。这意味着**债券的全部 `bond.*` 领域字段被标记为"在到期日才可知"**。对于 10 年期国债，这是未来 10 年的时间戳。
- 后果：当 `cutoff_at` 早于到期日时（几乎总是），所有 `bond.*` 观测在 `:184` 被丢弃，`point_in_time_status` 变为 `UNVERIFIED`，且 `observations` 可能为空 → 质量门控直接拒绝。

这不是"微秒级请求耗时"问题，而是语义错误。**建议 P0 增加一条：债券领域字段的 `observed_at` 应取 `min(行情 quote_at, 净值/估值日期, cutoff)`，到期日只能作为 `maturity_date` 字段值，绝不能作为观测时点。**

同样需要补的还有：
- `AkShareFundProvider._quote:932`：`observed_at = trade_date 00:00 UTC`。对 ETF 来说，当日 00:00 UTC = 北京时间 08:00，早于开盘，**收盘价被标记为开盘前可知**，这是一个前视偏差（look-ahead），而非计划所述的"自锁"。建议改为 `trade_date 15:00 Asia/Shanghai` 或使用上游 `quote_at`。
- `AkShareFxProvider._quote:1040`：`observed_at = cutoff`。这是把"当前时刻"当作"报价时刻"，同样是**低估了信息到达时间**（反向前视）。应使用上游时间戳；若上游无时间戳，应标记为 `UNVERIFIED` 而非默认为 cutoff。

### 2.2 【高】`cost_snapshot` 的"冻结"来源需要明确为服务端常量，且要进 `prediction_key`

计划 WP01-4 提出"联动 `asset_spec_service.py` 与 `broker_profiles.py` 冻结默认双边成本"。需要补充两点：

1. 现有 `_frozen_cost_snapshot` 的注释明确写着 *"User request options never become costs"*（`orchestrator.py:2197`）。实施时必须保证成本快照**不**从 `request_options` 读取，否则违反现有安全不变量。
2. `cost_snapshot` 已经参与 `decision_input_hash`（`orchestrator.py:2275`），因此成本模型版本升级会导致同一输入产生新的 `prediction_key`。这是期望行为，但需要在迁移说明中写明：**历史预测不会被重新计分，新旧成本模型的 BSS 不可直接比较**。

### 2.3 【中】ECE 修复只改了一半：`_baseline_brier` 对三分类不适用

计划 WP02-1 正确描述了标准 ECE 公式，但 `evaluation.py` 还有第二个缺陷未被识别：

- `_baseline_brier`（`:231-233`）把基线当作**二元**问题：`one_hot = 1.0 if actual == labels[0] else 0.0`，然后计算 `(baseline_probability − one_hot)²`。对三分类 `[LONG, SHORT, NEUTRAL]`，这等价于把 `SHORT` 与 `NEUTRAL` 合并为一类。
- `evaluate_samples` 的 `baseline_probability` 是单一标量，无法表达三分类的气候态分布（climatology）。
- 结果：现有 `brier_skill_score` 对三分类头**没有定义**。而 P1/P2 的验收标准恰恰是"BSS > 0"。

**建议 WP02 增加子项：将 `baseline_probability: float` 改为 `baseline_probabilities: Sequence[float]`（与 labels 对齐、和为 1），`_baseline_brier` 改为多分类形式，并同步修改 `test_evaluation.py`。**

另外，ECE 的分箱口径需要在计划中**二选一并写明**：计划同时提到"预测主类（argmax）"与"全类 one-vs-rest"，两者数值差异显著，不统一会导致跨期限不可比。建议采用 argmax 口径（与 sklearn `CalibrationDisplay` 一致），并把 one-vs-rest 作为附加指标。

### 2.4 【中】股票三分类归一化：Softmax 会改变决策阈值语义

计划 WP02-2 建议"将独立双 Sigmoid 改为 Softmax / 有序 Logit"。需要注意：

- 现有 `SignalPolicy.decide` 的阈值 `buy_probability_threshold=0.62`、`sell_probability_threshold=0.62`（`decision_policy.py:57-58`）是基于**独立 Sigmoid**标定的。改为 Softmax 后，三分类概率天然被压缩（强趋势下 BUY 概率上限约 0.6～0.7），**同一 0.62 阈值会导致 BUY 信号几乎不触发**。
- `policy_snapshot()` 被持久化进决策，用于审计。阈值变更必须同步升 `decision_policy_version`（当前 `"baseline-v1"`）并记录在模型卡中。

**建议：WP02-2 明确"归一化后重新标定阈值，并在 `policy_snapshot` 中同时记录归一化方法版本"。** 对于"上涨/震荡/下跌"这种有序结构，推荐有序 Logit（cumulative link）而非 Softmax，因为它保留了阈值的单调性解释。

### 2.5 【中】目标价统一来源：需处理 `structured_signal_decision` 缺失时的回退路径

计划 WP02-3 说"禁止 `StockSignalExtractor` 从 LLM 自由文本正则提取随机金额"。实际代码（`analysis_engine.py:211-220`）的逻辑是：有 `structured_signal_decision` 时优先使用，否则才回退正则。因此**真正要禁止的是回退路径**，而不是整个 extractor。

建议改为：`structured_signal_decision` 缺失时，决策置为 `WATCH` + `target_price=None`，而不是用正则猜一个数字。同时 `signal.py:72` 的 `[¥￥$](\d+...)` 模式过于宽泛（会匹配正文里任何金额），应删除。

### 2.6 【低】`capabilities` 对齐方式需要选择"改 Provider"而非"改 base"

两种对齐方式效果相反：
- **改 `base.py:_required_capabilities`**（放宽）：会让历史已拒绝的快照"突然合格"，但这些快照的领域字段可能并不完整，等于降低门禁。
- **改 Provider 声明**（收紧到真实能力）：需要确保 Provider 确实供应该字段，否则只是把"缺能力"变成"缺字段"。

建议明确采用后者，并补充一个契约测试：对每类资产，用真实夹具断言 `Provider.capabilities ⊇ _required_capabilities` 且每个必需字段非空。

---

## 3. P1 评审：多期限概率底座与多智能体（WP04–WP07）

### 3.1 【阻塞】`HorizonTermMapper` 与现有 `calendar.py` 的契约冲突

现有 `calendar.py`（160 行）的设计原则在其 docstring 中写得很明确：

> *"The result loop must not infer exchange, NAV or FX sessions from weekdays… Insufficient source calendar coverage leaves the outcome pending and unclaimable rather than manufacturing a maturity date."*

即：**到期日只能来自冻结的来源日历，覆盖不足就返回 `COMMON.CALENDAR_UNAVAILABLE`，绝不推断。**

而计划第 2 节的映射表是**固定常数**（`7d→5T`、`30d→21T`、`365d→252T`），本质上是"用工作日推断交易日"。这与现有契约直接冲突，并会带来实际错误：

- 春节/国庆长假：A 股可能连续 7～9 天无交易。按 `30d→21T` 推断，在第 21 个交易日时实际已超过 30 自然日；按自然日推断，则第 30 天可能只有 15 个交易日。
- 海外市场节假日不同（港交所、NYSE），固定 `252` 对港股（约 246～250）和美股（约 250～252）均有偏差。

**建议方案（二选一，推荐 A）：**

- **A. 保留 `resolve_horizon_maturity` 为唯一到期权威，`HorizonTermMapper` 只负责"期限码 → HorizonSpec(count, unit, calendar_id)"的翻译。** 即 `7d` 翻译为 `{unit: TRADING_DAY, count: 5, calendar_id: XSHG}`，再由现有解析器用真实日历取第 5 个未来收盘。这样既统一了用户视角，又不破坏防穿越契约。固定常数表只作为**无日历时的显式降级**，且降级结果必须带 `CALENDAR_FALLBACK_USED` 标记且不可用于计分。
- **B. 明确废弃现有 `calendar.py` 的"不推断"原则，并修改其 docstring 与所有依赖该语义的测试。** 这是一次契约变更，需要单独的 ADR，不应作为 P1 的一个子任务静默完成。

计划还需要补充：`horizon_code` 的默认值当前是 `"standard"`（`schemas/asset_research.py:855`），P1 改造必须保留该值向后兼容，或提供显式迁移。

### 3.2 【阻塞】`citation_verifier` 与"研报展示概率"的结构性矛盾

这是整份计划中最容易被忽略、但会让 WP05/WP11 无法验收的问题。

现有 `citation_verifier.py`：

- `_CANDIDATE_ONLY_KEYS` 包含 `"probabilities"`、`"prediction_heads"`、`"confidence"`（`:16-23`）。
- `verify_public_payload` 会**递归扫描**公开载荷，任何出现这些键且值非空的位置都会被记为 `candidate_fields_exposed`，导致 `passed=False`（`:91-98, 116-135`）。
- `ReportSection` 只有 `section_id / title / markdown / evidence_ids` 四个字段（`schemas/asset_research.py:1045-1049`），**没有结构化数值槽位**。

这产生两个后果：

1. **合规后果**：若 P1 把 6 期限概率作为结构化字段放进研报 payload，`verify_public_payload` 必然拒绝。若改为只在 markdown 文本里写概率，则 verifier 完全无法校验数值是否被 LLM 篡改——而计划第 1 节要求"所有定量陈述必须通过字段级 `evidence_id` 校验"，第 6 节要求"篡改智能体输出中的概率数值必须 100% 拦截"。**当前结构下这个验收项无法实现。**
2. **语义后果**：`probabilities` 被标记为"候选专用"是迭代 191/192 的刻意决策（公开输出只暴露 `published_decision` 的结论，不暴露内部头分布）。P1 要公开 6 期限概率，是对该决策的实质性变更，需要 ADR 说明"哪些概率可以公开、以什么粒度、在哪些辖区"。

**建议：**

- 新增一个独立的、**服务端生成的** `ForecastQuantiles` / `TermForecast` 结构（不是 LLM 产出），放入公开 payload 的 `quantitative_forecast` 字段，并由 verifier 用**白名单**方式放行该字段。
- `ReportSection` 增加可选的 `numeric_claims: list[NumericClaim]`，每个 claim 含 `{field_path, value, evidence_id}`，verifier 对 claim 做逐值比对（与量化引擎输出做容差相等校验）。markdown 文本中出现但未在 `numeric_claims` 登记的数字，视为未验证并在渲染时标注。
- 修改 `_CANDIDATE_ONLY_KEYS` 的语义：从"键名黑名单"改为"来源白名单 + 值一致性校验"。

### 3.3 【高】股票并轨（WP04-3）与现有 `stock_compat` 的阶段性决策冲突

- `PublicAssetType = Literal["bond", "fund", "futures", "option", "fx", "crypto"]`（`schemas/asset_research.py:21`），**明确排除 stock**；`AssetAnalysisCreateRequest.asset_type` 使用该类型（`:853`）。
- `stock_compat.py` 的模块 docstring 写明：*"The legacy stock tables remain authoritative during the expand/migrate phase… without copying rows into `asset_signal_predictions` or inventing a canonical master identity, source manifest, position context, or outcome-head specification."*

这是迭代 190/191 的明确架构决策：**股票走独立体系，只读适配，不并入多资产主表。** WP04-3 要"新增 `stock` 资产插件…与旧 `/api/v1/stock-analysis` 保持双向兼容"，实质是推翻该决策。

**建议：** 在计划中显式声明"本迭代结束 expand/migrate 阶段，股票进入 contract 阶段"，并给出迁移三要素：
1. 股票的 `canonical_id` 规则（当前 legacy 表标记为 `LEGACY_STOCK_CANONICAL_ID_UNRESOLVED`）。
2. 股票的 `source_manifest` 与 `jurisdictions` 构造方式。
3. 双写期间的冲突解决规则（以哪边为准、如何对账、`stock_reconciliation` 的角色）。

若不准备在本迭代完成迁移，则 WP04-3 应降级为"股票**只读**输出 6 期限概率（通过 `stock_compat` 适配器）"，不新建插件。

### 3.4 【高】多期限数据模型的粒度选择未论证

现有模型全部是**单期限**：
- `AssetAnalysisTask.horizon_code: str`、`AssetSignalPrediction.horizon_code: str`（单一值）。
- `AssetSignalOutcome` 有 `UniqueConstraint(prediction_id, horizon_code, outcome_kind, evaluator_version)`，**在约束层面支持一预测多期限**。
- `AssetSignalSchedule` 有 `UniqueConstraint("system_target_key")`，`horizon_code` 也是单值。

计划 WP04 说"一次运行产出完整 `term_forecasts`，同时为每个期限创建独立 `AssetSignalOutcome`"。需要明确：

- **预测记录是 1 条还是 6 条？** 若 1 条，则 `AssetSignalPrediction.horizon_code` 失去意义，`_is_promoted(asset_type, horizon_code, …)` 的晋升查询需要改为按期限数组查询；若 6 条，则 `prediction_key` 需要加入 `horizon_code`，且 `_persist_or_reuse_prediction` 的幂等语义变为"6 次复用"。
- **`schedule` 的 `system_target_key` 如何包含 6 个期限？** 若把 6 个期限拼进 key，则现有"每标的一个调度"的假设被打破。
- **报告版本**：`AssetAnalysisReport` 有 `UniqueConstraint(task_id, report_version)`。多智能体引擎会产生"快速/标准/深度"三种模式与"LLM/降级"两种来源，需要 `report_version` 编码方案，否则同一任务的第二次生成会冲突。

**建议：采用"1 条预测 + N 条 outcome + 新增 `term_forecasts_json`"**，并把 `horizon_code` 列保留为 `"multi"` 哨兵值以兼容旧查询；在 ADR 中写明 `horizon_code="multi"` 的特殊处理路径。

### 3.5 【中】多智能体 DAG 的成本与预算护栏不匹配

计划 WP05 的 DAG 规模：
- Wave 1：3～4 个领域智能体
- Wave 2：2 个多空研究员 ×（1～3 轮）
- Wave 3：1 个首席
- Wave 4：3 个风险视角 + 1 个风险总监

**单次研报最少 10 次调用，深度模式最多 14 次。** 而 `LlmBudgetLimits` 的默认值来自环境变量（`llm_provider.py:41-48`），`per_task_tokens` 是**每次调用**还是**整个任务**在现有代码中并不明确——`check_token_budget` 的 `used_tokens` 当前传 0，从未真正约束过。

**建议：**
1. 明确 `per_task_tokens` 为**任务级**累计，并在 DAG 中维护 `task_used_tokens` 逐次累加（而非每次调用重新检查）。
2. 深度模式（2 轮反驳）应在预算不足时**自动降级为标准模式**，而不是整体失败——这与"四级降级"原则一致，但计划只写了"超预算回退到确定性报告"，没有中间档。
3. `Wave 1` 的 `DEGRADED` 跳过逻辑需要定义"无数据源支撑"的判定依据（建议：对应 `EvidenceItem` 全为 `None` 时跳过），否则会出现"智能体被调用但对空数据写小作文"。

### 3.6 【中】locale 支持的实际范围被低估

计划多处写"原生支持 `zh-CN / en-US / ja-JP`"。但：

- 仓库实际有 **7 种语言**：`de-DE / en-US / fr-FR / it-IT / ja-JP / ru-RU / zh-CN`（`src/frontend/src/i18n/locales/`）。
- `check_i18n_coverage.py --check-parity` 的 docstring 明确只比较 **zh-CN 与 en-US**。因此 de/fr/it/ru 四种语言缺失词条**不会被门禁捕获**。
- 后端 `analysis_engine.py` 的 system prompt 硬编码中文（`:243`），且输出要求"使用中文，长度控制在 250-500 字"（`:405`）。注意：**中文字符与英文字符的"250-500 字"信息密度差异极大**，直接翻译该约束会导致英文研报过短或日文研报过长。

**建议：**
1. P1 至少要让 `check_i18n_coverage.py` 的 parity 检查覆盖全部 7 种语言（或显式声明 de/fr/it/ru 为 fallback 到 en-US，并在 `registry.ts` 中配置）。
2. 后端 locale 参数要从 API 层贯通到 `enhance()` 签名，并把"250-500 字"改为按语言的 token 预算（如 zh: 250-500 字，en: 180-350 words）。
3. 日研报需要专门的术语表（如"震荡"→"レンジ"），不建议直接机翻。

### 3.7 【中】前端面板的职责边界与现有面板重叠

计划 WP07 要新增 `CryptoPanel.vue / FxPanel.vue / FundPanel.vue / OptionPanel.vue`。现有 `components/asset-research/` 只有 `BondPanel.vue / FuturesPanel.vue / ModelCardPanel.vue`。

需要确认：
- `AssetAnalysisPage.vue` 已有 1512 行，是当前最大的前端文件之一。再塞入 5 个面板的编排逻辑会显著增加维护成本。建议把面板注册改为**配置驱动**（`assetConfig.panels: Component[]`），而不是继续在页面内 `v-if` 分支。
- `MultiHorizonForecastPanel.vue` 的扇形图需要"历史 K 线无缝衔接未来 P10–P90"。这要求历史与预测使用**同一价格基准**（前复权/后复权/不复权）。股票的 `opendata` 日线快照与 `stock_analysis` 的历史可能采用不同复权口径，需要在计划中写明基准与对齐规则，否则图会在衔接点跳变。

---
## 4. P2 评审：数字货币预测专项（WP08–WP11）

### 4.1 【高】依赖缺口：GBDT 与 GARCH 在生产依赖中不存在

`src/backend/pyproject.toml` 的生产依赖（第 25-45 行）中，与建模相关的只有 `fincore`、`purgedcv`、`numpy>=1.26.0`（在 backtrader 可选依赖块，且注释说明被钉 `1.26.4`）。**没有** scikit-learn、LightGBM、HistGradientBoosting 所需的 sklearn、statsmodels、arch。

WP09 明确要求：
- "正则化梯度提升树（LightGBM / HistGradientBoosting）"
- "HAR-RV + GJR-GARCH 波动率模型"
- "L2 正则化多分类 Logistic"

这三者都需要新依赖。而 `scripts/ci/check_deps_sync.py` 是 fail-closed 的依赖同步门禁（校验 `requirements.txt` 与 `config/requirements-prod.lock`），新增依赖必须同步三处。

**建议：** 在 WP09 之前增加一个前置任务 `IT209-XX 依赖评审与引入`，明确：
1. 选 LightGBM 还是 sklearn 的 HistGradientBoosting（前者需要编译或 wheel，后者随 sklearn 安装但推理较慢）。
2. GJR-GARCH 用 `arch` 还是 `statsmodels`（`arch` 更专业但依赖重）。
3. numpy 1.26.4 的钉死是否与新依赖兼容（sklearn ≥1.5 对 numpy 2.x 有要求，但 1.26.4 仍受支持）。
4. 依赖体积对 Docker 镜像与冷启动的影响（LightGBM + sklearn + arch 约 150～250 MB）。

### 4.2 【高】Venn-Abers 对三分类的适用性未说明

WP10 写"多分类温度缩放 / Venn-Abers 校准器"，把两者并列。但：

- Venn-Abers（Vovk et al.）原生是**二分类**校准器，通过对两个交叉拟合分数做 isotonic 回归得到 p0/p1 区间。
- 对三分类 `[UP, FLAT, DOWN]`，需要 one-vs-rest 拆成 3 个二分类分别校准再归一化，这会**破坏"概率和为 1"的保证**，必须后处理（重新归一化），而重新归一化又会使校准性退化。
- 替代方案：Multiclass Temperature Scaling（单参数，最稳）、Dirichlet Calibration（多参数，样本需求高）。

**建议：** 主校准器选**多分类温度缩放**（样本需求最低，适合长周期小样本），Venn-Abers 仅用于**二元方向胜率** `P(R>0)` 的校准（这正是它的原生场景，且计划里确实有这个二元输出）。这样两者各司其职，而不是混用。

### 4.3 【高】校准器拟合与评估使用同一折数据 → 评估乐观偏差

WP10-2 写"在每个 Walk-Forward 折的纯粹历史验证集上拟合校准器"。若同一折的验证集既用于拟合校准器、又用于计算 ECE/BSS，则报告的校准指标是**乐观偏差**的（in-sample calibration）。

**建议：** 采用以下之一：
- **嵌套切分**：每折内再分 train / calib / test 三段（时间顺序，带 purge）。
- **OOF 再校准**：先用未校准模型产生全样本 OOF 预测，在 OOF 上拟合校准器，再用**最后一个时间块**做最终评估（该块从未参与训练与校准）。
- 无论哪种，都需要在模型卡中记录"校准数据的时间范围"与"评估数据的时间范围"，并断言二者不重叠。

### 4.4 【中】跨期限一致性缺失

计划只约束了**同一期限内** `P10 ≤ P25 ≤ P50 ≤ P75 ≤ P90`。但 6 个期限是**独立建模**（Direct Multi-Horizon），没有任何机制保证跨期限的合理形态：

- 对同一资产，`7d` 的 `P90` 不应低于 `1d` 的 `P90`（波动累积，除非预期收益强烈为负）。
- `7d` 的区间宽度 `(P90−P10)` 通常应大于 `1d`。

独立模型完全可能输出 `7d.P90 < 1d.P90`，前端扇形图会出现"漏斗反向张开"的视觉错误，用户会立即注意到。

**建议：** 增加"跨期限单调性"后处理与检查：
1. 对分位数带做 `Q_h^(q) = max(Q_h^(q), Q_{h'}^(q))`（对所有 `h' < h`）的保序修正，或
2. 在损失中加入跨期限平滑惩罚项，或
3. 至少增加一个不变量测试：`∀ h' < h, ∀q: Q_{h'}^(q) ≤ Q_h^(q) + ε`，违反时标记 `TERM_STRUCTURE_INVERSION` 并触发降级。

同理，`expected_volatility_annualized` 应满足期限结构的连续性（HAR-RV 的日/周/月三尺度回归天然给出这一点，可作为交叉验证）。

### 4.5 【中】有效样本量（N_eff）的声明需要更精确

计划写"单币种 4 年历史只有约 4～8 个完全不重叠的 180d/365d 独立周期"。验算：

- 1500 天 / 365 = **4.11** 个非重叠 365d 窗口
- 1500 天 / 180 = **8.33** 个非重叠 180d 窗口
- 1500 天 / 90 = **16.7** 个非重叠 90d 窗口

所以"4～8"分别对应 365d 与 180d，表述基本准确但把两个期限混在一句话里。建议改为：

> "1500 天历史对 365d / 180d / 90d 期限分别仅提供约 4 / 8 / 17 个非重叠窗口；因此 90d 及以上必须池化，365d 即使池化 10 个币种也只有约 40 个有效窗口，其 ECE 点估计的 95% 置信区间宽度可能超过 ±0.10。"

同时建议：ECE ≤ 0.06 的目标**按期限分层**。对 `N_eff < 30` 的期限，不应以 ECE 点估计作为通过门槛，而应改为"可靠性图无系统性偏离 + 区间覆盖率达标"。

### 4.6 【中】"击败两个零假设基准"的操作定义不完整

WP10-3 要求每个期限击败 ①气候态基准 ②零漂移波动率随机游走基准。需要补充：

1. **"击败"的统计检验**：是点估计 BSS>0，还是 bootstrap 置信区间下界 >0？后者才是"统计显著"。现有 `_bootstrap_ci_lower` 已实现（`evaluation.py:236-246`），可直接复用。
2. **多重比较校正**：6 个期限 × 7 类资产 = 42 个假设检验，即使全部为真_null，也会有约 2 个"显著"。现有 `multiple_comparisons_controlled` 字段与 `deflated_sharpe` 已提供基础设施，应强制启用。
3. **气候态基准的估计窗口**：用全样本估计气候态会泄漏未来信息；必须用** expanding window 的历史频率**。
4. **随机游走基准需与模型使用同一波动率估计**：否则比较的是"波动率模型"而非"方向技能"。

### 4.7 【中】加密数据采集的现实约束

WP08 要求"≥2 个主流交易所…采集至少 1,500 天 1d K 线与近 180 天 1h/4h"。需要注意：

- 现有 `_CRYPTO_ALLOWED_HOSTS = ("www.okx.com", "aws.okx.com")`（`akshare.py:62-65`），只有 OKX。接入 Binance/Coinbase 需要扩展网络白名单，且 `NetworkPolicy` 是 fail-closed 的。
- Binance 公共 API 对部分地域（含中国大陆）返回 451，Coinbase 的 `products/{id}/candles` 单次最多 300 根，1500 天需分页 ≥5 次。计划未提及分页、限速与断路器策略。
- 链上数据（MVRV、Exchange Netflow）在公开免费源上**历史深度通常不足 4 年**，且不同数据商的口径差异极大（例如"Exchange Netflow"是否包含自托管钱包）。建议在 WP08 增加"链上数据源可用性评估"子任务，并为每个指标记录 `source_coverage_start`，不满足 4 年的指标只能用于短中期，不能进入长周期模型。

### 4.8 【低】"借贷/清算带"与合规的边界

WP08-2 提到"标准化杠杆压力情景下的多空清算距离"。在 `execution_disabled=true` 与辖区受限的约束下，这类内容只能作为**风险研究视图**呈现，不能暗示"清算价位是支撑/阻力"。建议在 `compliance.py` 的 `region_restricted` 分支中明确：受限辖区下研报可以展示"清算带分布"，但必须与"价格预测"在视觉与文案上分离。

---

## 5. 统计与方法学专项审查（跨 P1/P2）

| # | 问题 | 严重度 | 说明与建议 |
|---|---|---|---|
| S-1 | 期限映射表内部不一致 | 中 | 同一张表隐含的"年交易日"从 1d 的 365 漂移到 365d 的 252（`5/7×365=260.7`、`21/30×365=255.5`、`252/365×365=252`）。虽然各期限分别取整是常见做法，但应在计划中说明"映射为近似值，精确到期日以来源日历为准"，避免被理解为精确等价 |
| S-2 | embargo 公式在短端退化为 purge 本身 | 低 | `embargo = max(1d, 0.05H)`：H=1d 时 embargo=1d=100% of H；H=365d 时仅 1.9%。López de Prado 建议 embargo ≈ 1% 样本总数或与 H 同量级，短端偏保守无害，但应在文档中说明这是刻意选择 |
| S-3 | 无交易中性带 τ_h 的 c_rt 来源未定义 | 高 | `τ_h = max(c_rt, 0.25σ₁d√h)`。验算：σ₁d=1.5% 时 1d 的 τ=0.375%，而 A 股双边成本约 0.1～0.3%，两者同量级。c_rt 取 0.1% 还是 0.3% 会**直接改变 FLAT 类的先验比例**（τ=0.25σ 时 FLAT≈19.7%；τ=0.5σ 时 FLAT≈38.3%），从而改变三分类的标签定义。必须在计划中给出 c_rt 的来源（建议复用 `cost_snapshot.total_cost_rate`）与按资产差异化的规则 |
| S-4 | 校准指标目标未与 N_eff 挂钩 | 中 | 见 §4.5 |
| S-5 | Brier Skill Score 的基线是二分类 | 高 | 见 §2.3。P2 的"BSS>0"目标在现有 `evaluation.py` 下对三分类无定义 |
| S-6 | 分位数头的条件分布假设 | 中 | `P = P_t·exp(σ̂·ẑ)` 隐含"收益服从以 σ̂ 为尺度的对称分布"。加密市场的厚尾与偏度（尤其下行跳变）会使 P10 系统性偏窄。建议在分位数头中增加偏度项，或对下侧分位数使用单独的 conformal 修正量 |
| S-7 | Stacking 的两层都用同一折数据 | 中 | "GBDT + Logistic Stacking"若两层都在同一训练折上拟合，第二层会过拟合第一层的 OOF 缺失。必须使用 OOF 预测训练第二层，或使用嵌套 CV |
| S-8 | 模型晋升与 `not-promoted` 标记的衔接 | 高 | 现有 `calibration_version="not-promoted-v2"`、`_is_promoted(asset_type, horizon_code, …)` 与 `model_governance.py` 构成完整的晋升链路。P2 新模型的输出必须**经过同一晋升流程**才能进入 `ACTIONABLE`，否则只能 `RESEARCH_ONLY`。计划未说明新模型如何注册到 `AssetModelRegistry`、如何做 shadow → promoted，建议在 WP10 增加"模型注册与晋升路径"子任务 |

---
## 6. 工程与门禁风险

### 6.1 【高】Alembic 迁移链已有 5 个 head

对 `src/backend/alembic/versions/` 全量解析 `revision/down_revision` 后发现，当前存在 **5 个独立 head**：

```
20260908_ai_research_approval_authority
20261016_legacy_paper_cutover
20260909_market_data_constraint_name_portability
20261106_akshare_run_coordinator_claims
20261016_portfolio_analytics_datasets_v1
```

（共 88 个迁移文件。）

WP04 要"新增 Alembic 迁移"以支持 `term_forecasts`。在多 head 状态下新增迁移：
- 若 `down_revision` 指向错误 head，会创建第 6 个 head，使 `alembic upgrade head` 失败（"Multiple head revisions"）。
- 若先做 `alembic merge`，需要确认 5 个 head 的合并顺序不破坏依赖。

**建议：** 在 P0 增加一个独立的 `IT209-00 迁移链收敛` 任务：先 `alembic merge heads` 生成合并迁移，再在单 head 上新增。同时增加 CI 检查 `alembic heads | wc -l == 1`。

### 6.2 【中】大文件棘轮的余量计算

`scripts/ci/large_file_baseline.json` 记录的基线：

| 文件 | 基线 | 当前 | 余量 |
|---|---|---|---|
| `orchestrator.py` | 3044 | 3026 | 18 行 |
| `plugins/base.py` | 1948 | 1584 | 364 行 |

计划第 6 节写"单文件不超过 600 行"且"禁止继续膨胀 `orchestrator.py`"。实际门禁 `NEW_FILE_LINE_LIMIT=1000`，基线棘轮只允许**不增加**。`orchestrator.py` 只剩 18 行余量，任何接入 LLM 研报、多期限调度、报告版本化的改动都会超限。

**建议：** 把"接入 LLM 研报"与"多期限预测持久化"拆成独立模块（如 `reporting/llm_stage.py`、`forecasting/persistence.py`），`orchestrator.py` 只保留调用。同时建议把计划的"600 行"改为引用门禁实际值，避免出现"计划自定的更严约束无人执行"的情况。

### 6.3 【中】现有测试资产的保护

`src/backend/tests/asset_research/` 已有 40+ 测试文件，其中与本次改动直接相关的包括：
- `test_evaluation.py`（含 `expected_calibration_error >= 0` 断言，修改 ECE 后需扩充）
- `test_citation_verifier.py`
- `test_llm_guardrails.py` / `test_llm_report_generator.py` / `test_llm_provider.py`
- `test_orchestrator.py` / `test_position_context.py`
- `test_akshare_providers.py`
- `test_migration.py`

**建议：** 计划的 IT209-17（全链路验收）应显式要求"现有测试零破坏"，并把上述文件列为回归清单。特别是 `test_citation_verifier.py`，在按 §3.2 重构 verifier 后必须同步扩充，而不是修改断言使其通过。

### 6.4 【中】TODO 的任务粒度不均衡

18 个任务中，`IT209-09`（4 波次 DAG 引擎）与 `IT209-14`（三尺度异构模型）各自的体量约等于其余任务之和。按"1 个 IT209-XX = 1 次独立测试验证与提交"的规范，这两个任务无法在一次提交中完成。

**建议：** 拆分为：
- IT209-09a：DAG 调度器与并发原语（无 LLM，用 fake callable 测试）
- IT209-09b：Wave 1 领域智能体注册与 DEGRADED 判定
- IT209-09c：Wave 2～4 辩论与终审
- IT209-14a：特征仓与按期限的特征筛选
- IT209-14b：概率头（GBDT + Logistic Stacking）
- IT209-14c：分位数头（HAR-RV + GARCH + 保序投影）

### 6.5 【低】验收门禁命令中的硬编码路径

TODO 的验证命令使用 `/opt/homebrew/bin/python3.12`。这是 macOS Homebrew 特定路径，在 Linux CI 上不存在。建议改为 `${BOX_AGENT_PYTHON:-python3}` 或仓库约定的解释器变量。

---

## 7. 范围与节奏建议

### 7.1 当前范围评估

| 阶段 | WP 数 | 任务数 | 新增模块 | 预估工作量 |
|---|---|---|---|---|
| P0 | 3 | 5 | 0（修改现有） | 中 |
| P1 | 4 | 6 | forecasting 子包、agents 子包、stock 插件、5 个前端面板 | 大 |
| P2 | 4 | 5 | CryptoDataCollectorV2、三尺度模型、校准流水线、模型卡 | 大 |

P1+P2 合计需要新建约 15～20 个 Python 模块、5 个 Vue 组件、至少 2 次数据库迁移，并引入 3 类新的生产依赖。**这超出单个迭代的合理承载。**

### 7.2 建议拆分

- **迭代 209（P0 only）**：WP01–WP03，外加 §6.1 的迁移链收敛与 §6.2 的 orchestrator 拆分。目标是"现有 6 类资产能跑通真实数据源并产出可计分结果"，这是所有后续工作的前提。
- **迭代 210（P1 底座）**：WP04 + WP07 的 `MultiHorizonForecastPanel`，先做**规则基线**（Shadow Baseline v3）的 6 期限输出，不引入新模型。同时完成 §3.1（calendar 契约）与 §3.2（verifier 重构）两个 ADR。
- **迭代 211（P1 智能体）**：WP05 + WP06 + WP07 剩余面板。此时概率底座已稳定，智能体只需消费。
- **迭代 212（P2）**：WP08–WP11，数字货币专项。

这样每个迭代都有可独立验收的产出，且后一迭代的问题不会阻塞前一迭代的交付。

---

## 8. 评审意见汇总（按优先级）

### 阻塞（必须在对应阶段启动前解决）

| ID | 问题 | 位置 | 建议 |
|---|---|---|---|
| B-01 | `citation_verifier` 把 `probabilities` 列为候选专用字段并拒绝公开，与"研报展示 6 期限概率"冲突；`ReportSection` 无结构化数值槽位，"篡改概率 100% 拦截"无法实现 | §3.2 | 重构为"来源白名单 + 数值一致性校验"，新增 `NumericClaim` 结构 |
| B-02 | `HorizonTermMapper` 固定映射表与现有 `calendar.py`"拒绝日历推断"契约冲突 | §3.1 | Mapper 只做期限码→HorizonSpec 翻译，到期解析仍走 `resolve_horizon_maturity` |
| B-03 | GBDT / GARCH 所需依赖在生产依赖中不存在 | §4.1 | 增加依赖评审前置任务，同步 `pyproject.toml`/`requirements.txt`/`requirements-prod.lock` |
| B-04 | Alembic 已有 5 个 head，新增迁移会产生分叉 | §6.1 | P0 先做 `merge heads`，CI 加单 head 检查 |
| B-05 | 股票并轨推翻 `stock_compat` 的阶段性架构决策，且 `PublicAssetType` 排除 stock | §3.3 | 要么显式声明进入 contract 阶段并给出迁移三要素，要么降级为只读适配 |

### 高（影响正确性，应在设计阶段修正）

| ID | 问题 | 位置 |
|---|---|---|
| H-01 | 债券 Provider 用"到期日"作 `observed_at`，是语义错误而非自锁 | §2.1 |
| H-02 | 基金/外汇 Provider 用 `trade_date 00:00` / `cutoff` 作 `observed_at`，构成反向前视 | §2.1 |
| H-03 | `_baseline_brier` 是二分类，三分类 BSS 无定义，但 P2 以 BSS>0 为验收 | §2.3 |
| H-04 | 多期限数据模型粒度（1 条 vs 6 条预测）未论证，影响 `prediction_key`/`schedule`/`report_version` | §3.4 |
| H-05 | Venn-Abers 原生二分类，用于三分类需拆分并破坏归一性 | §4.2 |
| H-06 | 校准器拟合与评估使用同一折数据，指标乐观偏差 | §4.3 |
| H-07 | `c_rt` 取值未定义，直接决定三分类标签先验 | S-3 |
| H-08 | 新模型未说明如何注册到 `AssetModelRegistry` 并走 shadow→promoted | S-8 |

### 中（影响质量或可维护性）

| ID | 问题 | 位置 |
|---|---|---|
| M-01 | Softmax 归一化会使现有 0.62 阈值失效，需重标定并升版本 | §2.4 |
| M-02 | 目标价回退路径应改为 `WATCH + None`，而非禁止整个 extractor | §2.5 |
| M-03 | `capabilities` 应改 Provider 声明而非放宽 base，并加契约测试 | §2.6 |
| M-04 | DAG 单任务 10～14 次调用，`per_task_tokens` 语义与降级中间档缺失 | §3.5 |
| M-05 | i18n 实际 7 种语言，parity 门禁只覆盖 2 种；后端 locale 未贯通 | §3.6 |
| M-06 | 前端面板应配置驱动；扇形图需定义复权基准对齐 | §3.7 |
| M-07 | 跨期限分位数单调性无约束，可能出现"漏斗反向" | §4.4 |
| M-08 | N_eff 表述混淆期限；ECE 目标未按 N_eff 分层 | §4.5 |
| M-09 | "击败基准"缺统计检验、多重比较校正、expanding 气候态 | §4.6 |
| M-10 | 加密多所采集缺分页/限速/地域 451 处理；链上数据深度不足 | §4.7 |
| M-11 | 期限映射表内部隐含年交易日不一致，需声明为近似 | S-1 |
| M-12 | 分位数头隐含对称分布，厚尾下 P10 偏窄 | S-6 |
| M-13 | Stacking 两层若用同一折数据会过拟合 OOF | S-7 |
| M-14 | `orchestrator.py` 仅剩 18 行棘轮余量 | §6.2 |
| M-15 | IT209-09 / IT209-14 粒度过大，无法原子提交 | §6.4 |

### 低（建议优化）

| ID | 问题 | 位置 |
|---|---|---|
| L-01 | embargo 在 H=1d 时退化为 purge 本身（无害，需说明） | S-2 |
| L-02 | 计划"600 行"与门禁 1000 行不一致 | §6.2 |
| L-03 | TODO 验证命令硬编码 `/opt/homebrew/bin/python3.12` | §6.5 |
| L-04 | 清算带在受限辖区需与价格预测视觉分离 | §4.8 |
| L-05 | `CryptoReportOutline` 名称不存在，应为 `_ASSET_REPORT_OUTLINES["crypto"]` | §1 #18 |
| L-06 | Composite Mid 已有实现，WP08 应改为"接入" | §1 #19 |

---

## 9. 建议补充到计划的内容清单

在进入实施前，建议计划补充以下 6 项文档化产物：

1. **ADR-209-01：多期限到期解析契约**——明确 `HorizonTermMapper` 与 `resolve_horizon_maturity` 的职责边界，以及无日历时的降级语义。
2. **ADR-209-02：公开概率的合规边界**——哪些概率可以公开、在哪些辖区、以什么粒度；`_CANDIDATE_ONLY_KEYS` 的修订方案；`NumericClaim` 结构。
3. **ADR-209-03：股票并轨的阶段性决策**——是否结束 expand/migrate 阶段；若结束，给出 canonical_id / source_manifest / 双写对账三要素。
4. **数据模型变更说明**——`term_forecasts` 的存储位置、`horizon_code="multi"` 哨兵、`prediction_key` 的组成变化、`report_version` 编码方案。
5. **统计规范附录**——τ_h 中 c_rt 的来源、ECE 的分箱口径、BSS 的三分类基线定义、校准数据的切分规则、N_eff 的计算公式与披露格式。
6. **依赖与迁移前置清单**——新增生产依赖的选型与体积评估；Alembic head 收敛步骤；`check_deps_sync.py` 的同步要求。

---

## 10. 评审声明

- 本报告仅基于迭代 209 的计划文档与 `dev@fb9ea90af` 的代码现状，未阅读任何其他评审报告。
- 所有代码位置均以 `文件:行号` 给出，可直接核对。
- 定量结论（样本量、embargo 比例、τ_h 数值、FLAT 先验）由 Python 验算得出，验算脚本逻辑已在 §4.5、§5 中说明，可复现。
- 本报告不构成对模型预测能力的任何形式的背书；涉及概率校准与回测指标的判断，均为方法学层面的审查意见。
