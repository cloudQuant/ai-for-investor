# 迭代209 需求评审报告（独立评审 / hy4）

> 评审日期：2026-12-07
> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/{README.md,PLAN.md,TODO.md}`
> 代码基线：`dev` @ `fb9ea90af`（与 README 声明一致；工作树另有 `.gitignore`、`docs/iterations/README.md` 等无关改动，评审时已排除）
> 评审方式：独立评审。仅阅读迭代209计划文档及仓库源码/配置/测试；**未阅读任何其他评审报告**（包括仓库根目录已存在的其它评审文件及历史迭代的评审/验收文档）。
> 评审范围：需求完整性、数学与统计正确性、契约一致性、PIT/合规安全性、工程可行性、验收可度量性。

---

## 1. 总体评审结论

**结论：不批准按当前计划整体进入实施（NO-GO for full iteration）；建议“P0 有条件启动、P1/P2 修订后重审”。**

计划对现状痛点的诊断**大体准确**——capabilities 枚举不一致、PIT 时点自锁、cost_snapshot 无生产者、ECE 公式错误、股票概率不归一、目标价双来源、LLM 研报未接线、预算护栏硬编码、前端持仓上下文断链等问题均已在源码中核实为真实存在（详见第 2 节）。但方案本身存在三类结构性缺陷，若不先修订会导致“按计划实施完成但核心目标仍未达成”：

1. **方案与自身的防穿越门禁冲突**：PLAN §WP01 建议对实时快照锚定 `min(upstream_timestamp, cutoff_at)`，这会把 cutoff 之后才产生的价格回填为 cutoff 时点已知事实，构成前视偏差，并使 PLAN §6 的“时间平移篡改测试 0 变化”无法通过。
2. **“量化引擎唯一数值权威”的契约没有真正闭合**：期望净收益字段缺失、三分类概率/方向概率/分位数头之间无一致性约束、股票新旧双轨未定义唯一实现、目标价仍由正则从 LLM 文本抽取。
3. **验证与审计基础设施不足以支撑新能力**：ECE 之外还有 BSS 尺度错配、审计标志硬编码为 True、引用校验器自证允许集、预算护栏死代码、月度成本聚合缺失；在这些基础之上叠加 4 波次 11+ 次 LLM 调用与 6 期限模型，风险不可控。

**分阶段建议**：
- **P0（WP01–WP03）**：修订本文 B1–B6 后，允许按 IT209-01→05 原子推进，但 IT209-04 必须拆为“预算与审计基础设施”和“LLM 接线”两个独立提交，前者通过后才允许后者。
- **P1（WP04–WP07）**：需先冻结 multi-horizon 数据契约 ADR、多智能体失败/预算语义、辖区合规视图契约，再重审放行。
- **P2（WP08–WP11）**：需先提供每个外部特征的具体数据源与许可证证明、长周期统计有效性门槛、模型工件治理方案，再重审放行。

---

## 2. 计划声称 vs 代码事实核查表

| # | 计划声称（PLAN 行号） | 代码事实（文件:行号） | 判定 |
|---|---|---|---|
| 1 | 四类 Provider capabilities 命名不一致导致 100% 硬拒绝（54） | `plugins/base.py:586-595` 必需表；`akshare.py:887/1008/1126/1219` 分别声明 `nav/spot/contract_list/venue_orderbook` 等；`base.py:95-103,649-657` 硬拒绝 | **属实但不完整**：Fx 的 `calendar`/`price_convention`、Option 的 `option_chain`/`contract_terms` 是整项缺失，不是改名 |
| 2 | Fx 缺 snapshot.bid/ask、price_convention、completed_bar（54） | `akshare.py:983-999` bid/ask 在 `fx` 域而质量检查读 snapshot 顶层；`asset_quality_checks.py:429-433`；`akshare.py:270` `quote_kind` 硬编码 `EXECUTABLE` 使豁免失效 | **属实**，且修复点比计划描述多一处 |
| 3 | Provider 返回后用 `now()` 覆盖 `observed_at` 导致观测清空（56） | 真实自锁在 provider 内部：`akshare.py:1152`（Option）、`1246-1248`（Crypto）；过滤在 `184`；`237-241` 回退到 now | **结论属实、根因描述错误**：不是编排层“返回后覆盖” |
| 4 | cost_snapshot 未注入导致 100% UNSCORABLE（57） | `orchestrator.py:2194-2227` 只校验不生产；`asset_spec_service.py:242-250` 无版本号/滑点；`broker_profiles.py` 无关；`outcomes.py:409-414,485-490` | **属实**；Option 走 `OPTION.COST_SNAPSHOT_MISSING`（`outcomes.py:791-796`），非 COMMON |
| 5 | 纯碱 `sa` 提示词误写按股票处理（55） | `config/ai_research_profiles.yaml:433` | **属实**（影响范围限该独立 profile） |
| 6 | ECE 数学计算错误（67-68） | `evaluation.py:249-267`：仅装正确类概率、accuracy 恒为 1、权重除以 `len(samples)`、对非空 bin 再取 `mean` | **属实且比计划描述更严重**（四处错误） |
| 7 | 股票双 Sigmoid 概率不归一（69） | `decision_policy.py:99-101`：`buy/sell` 两个 sigmoid，`watch=1-abs(buy-sell)`，三者之和通常 >1 | **属实** |
| 8 | 基本面/新闻评分硬编码 60/0（69） | `pipeline.py:1027,1029` | **属实** |
| 9 | 目标价与 LLM 自由文本冲突（70） | `signal.py:66-83` 正则抽取目标价；`pipeline.py:1016-1022` 独立计算 target_price；`analysis_engine.py:380` 仍要求 LLM 输出目标价 | **属实**，且计划只改 Prompt 不改代码不足以收口 |
| 10 | LLM 研报在编排器中未被调用（81） | `orchestrator.py:88` 只导入 `reports`；`2137-2152` 确定性模板；`reports.py:168-172` 占位文本；`generate_llm_report_sections` 生产零调用 | **属实** |
| 11 | 预算护栏硬编码 used_tokens=0（82） | `llm_report_generator.py:58-64`；`check_cost_budget` 从未被调用；`AICallLog` 无月度聚合且生成器不写日志 | **属实** |
| 12 | 前端选 FLAT/LONG/SHORT 必现 POSITION_CONTEXT_INVALID（83） | `AssetAnalysisPage.vue:1040-1048` 不传 snapshot_id；`orchestrator.py:2870-2872` 硬拒；前端 wrapper 无 `createPositionContext` 与模型卡方法 | **属实** |
| 13 | 新面板/ forecasts / agents 均为新增 | `forecasting/`、`agents/`、`MultiHorizonForecastPanel.vue` 均不存在；ECharts 依赖已在 `package.json:32-33,40` | **属实** |
| 14 | 六期限 Schema 需扩展（98） | 现有 `ResearchDecision.horizon_code:679`、`AssetSignalPrediction:757` 为单值；`AssetSignalOutcome` 唯一键含 `horizon_code`（`models:816-822`） | **属实**，可低成本多行扩展但契约未定 |
| 15 | 引用校验需字段级与数值一致性（7/123/192） | `citation_verifier.py:37-67` 仅 section 级成员检查；`101-113` 允许集来自 payload 自身；无数值比对 | **属实且当前设计不可达** |
| 16 | 辖区合规受限时不能空白（12） | `compliance.py:41-53` 只判区域；无任何 BUY/SELL/OPEN 或“买入/卖出/开仓”文案过滤 | **属实，方案缺失** |
| 17 | 600 行文件门禁（187） | `large_file_ratchet.py:26` 新文件上限 **1000** 行；`orchestrator.py` 3026 行在 `large_file_baseline.json:17`（3044）内只许缩小 | **口径不一致** |
| 18 | 依赖 `purgedcv`（170） | `pyproject.toml:39` 已声明，锁文件固定 0.1.3；**无 LightGBM/XGBoost** | **部分属实**，需补直接依赖声明 |

---

## 3. 阻断级评审意见（必须修订后才能实施）

### B1. PIT 修复方案与防穿越门禁自相矛盾（关联 WP01 / IT209-02，PLAN:56 vs 190）

- **问题**：计划要求“若上游仅精确到日或为实时快照，则锚定 `min(upstream_timestamp, cutoff_at)`”。对历史回测 cutoff 而言，实时快照的 `upstream_timestamp` 必然晚于 cutoff，`min` 结果等于 cutoff，等价于把未来价格伪装成 cutoff 时点已知事实。这是典型的前视偏差，且会让“篡改 cutoff 之后的 K 线/资金费率/链上数据，当前预测哈希与概率输出必须 0 变化”的门禁失效（因为当前报价会随篡改变化）。
- **证据**：`providers/akshare.py:184`（`observed_at > cutoff_at` 即丢弃）、`237-241`（回退 now）、`1152`、`1246-1248`；`data.py:77-95` 的哈希不含 `retrieved_at`，但若 `quote_at` 来自 now 则重跑哈希仍变化。
- **建议**：将规则改为 fail-closed——① 上游时间戳 > cutoff 的观测一律拒收并记 `ReasonCode`，不得截断为 cutoff；② 上游只精确到日时按 UTC 日终锚定，并显式标记时间精度不足，低于证据门槛时降级而非补齐；③ 实时快照仅允许用于 `cutoff_at >= quote_at` 的实时研报；④ 防穿越测试新增“重跑同一冻结输入必须得到相同 content_hash 与概率”的确定性断言，覆盖 Option/Crypto。
- **关闭条件**：PLAN 修订锚定规则 + 新增上述两类测试用例并通过。

### B2. “量化引擎唯一数值权威”契约不完整（关联 §1 / WP04 / WP05，PLAN:6,30-39,118-123）

- **问题**：§1 声明量化引擎负责计算“期望净收益、ECE、BSS”，但 §2 的 `HorizonForecastPoint` 没有 `expected_net_return`；`directional_up_probability` 与三分类概率、分位数头之间没有任何一致性约束；双头架构（分类器 + 分位数回归）可能给出互相矛盾的数值，而 Wave 2/3 智能体却被要求只能引用“量化结果”。
- **建议**：① 补齐 `expected_net_return` 及币种/成本口径；② 定义不变量 `up_probability ≤ directional_up_probability ≤ 1 - down_probability`；③ 要求同一预测分布下，分位数隐含的越阈概率与分类器概率在给定容差内一致，不一致时必须标记 `HEAD_INCONSISTENT` 并触发安全回退，不得由智能体“择一引用”；④ `calibration_metrics.sample_count` 之外增加 `effective_sample_count`（尤其 180d/365d）。
- **关闭条件**：Schema/契约文档与不变量测试同时落地。

### B3. 预算与审计基础设施必须先于 LLM 接线（关联 WP03 / IT209-04，PLAN:81-82）

- **问题**：当前 `llm_report_generator.py:58-64` 用 `used_tokens=0`、`len(prompt)//4` 估算；`check_cost_budget` 是死代码；`AICallLog` 只有日成本聚合（`ai_observability/budget.py:79-115`），无月度聚合，且生成器不写 `AICallLog`。若直接按 WP03 接通编排器，随后 WP05 再叠加 4 波次 11+ 次调用，实际费用无法在调用前拦截、调用后核销。
- **建议**：将 IT209-04 拆为两步：① 先实现真实日/月累计 + CJK/ASCII 权重预估 + 响应后实测核销 + 月度聚合（含时区与重置边界）；② 再接入 orchestrator 与四级降级。每步独立测试与提交；未通过“预算耗尽后必须降级且不发起调用”的对抗测试前，生产开关保持关闭。
- **关闭条件**：`AICallLog` 月度查询可用、两个 budget 检查均被调用、预算耗尽场景有端到端测试证据。

### B4. 引用校验器无法支撑字段级校验与数值一致性要求（关联 WP03/WP05/IT209-10，PLAN:7,123,192）

- **问题**：`citation_verifier.py:37-67` 只检查 section 有 evidence_id 且属于 allowed 集合；`verify_public_payload:101-113` 的 allowed 集合直接从 payload 自身收集，是**自证式校验**；`_CANDIDATE_ONLY_KEYS` 仅做键名黑名单，没有任何数值比对。因此“篡改智能体输出中的概率数值但保留合法 evidence_id”无法通过校验器拦截，而 PLAN §6 要求 100% 拦截。
- **建议**：① allowed 集合必须来自冻结快照/决策 JSON 的 evidence 清单，而非报告 payload；② `ReportSection` 扩展为字段级 evidence 引用（数值 → evidence_id + 源字段路径 + 值）；③ 数值一致性比对对象为 `published_decision_json` / `term_forecasts`，容差 1e-6；④ 对抗测试给出攻击语料与通过标准，“100%”必须替换为可度量的定义。
- **关闭条件**：篡改概率/伪造 evidence_id 的对抗用例被校验器拦截并触发安全回退。

### B5. 评估模块的审计标志硬编码为 True，且 BSS 基准尺度错配（关联 WP02/WP10，PLAN:67-68,173-176）

- **问题**：`evaluation.py:167-196` 中 `walk_forward_train_before_test=True`、`overlap_purged=True`、`embargo_applied=True`、`vintage_data_enforced=True`、`block_length_covers_max_overlap=True` 全部**无条件硬编码**，调用方是否真正做 purge/embargo 不被验证；`_brier`（:225-228）是多分类平方误差和（理论最大 2），`_baseline_brier`（:231-233）是二元平方误差（最大 1），两者相除得到的 `brier_skill_score`（:156）尺度不一致、系统性高估模型技能；`EvaluationSample.validate:42` 容差 1e-4 与计划要求的 1e-6 不一致。
- **建议**：① 审计标志改为由实际 split 结果计算的证据字段，禁止硬编码；② 三分类 BSS 统一使用同一多分类 baseline（如 each-class climatology 的 Brier）；③ `baseline_probability` 在 `_expected_calibration_error` 中被 `del`（:254）应清理；④ 在 WP10 中把“击败两个基准”改为 Bootstrap 95% 置信区间下界 > 0 的统计判定，而非点估计。
- **关闭条件**：补充上述单元测试，模型卡不得输出无证据的技能标签。

### B6. 辖区合规“客观概率视图”缺少可执行契约（关联 §1.3 / WP05 Wave4 / IT209-16，PLAN:12,123）

- **问题**：`compliance.py` 只做区域判断（:41-53），受限时 `decision.py` 走 `_safe_avoid/REGION_RESTRICTED`，没有任何措辞层过滤；仓库中未发现 BUY/SELL/OPEN 或中文“买入/卖出/开仓”、日文对应词的过滤实现。PLAN 要求“保留客观概率分布与风险情景视图”但没有定义：哪些结构化字段可保留、禁词表范围、自由文本与结构化字段是否同时过滤、多智能体读取知识库/新闻时的 prompt injection 防护。
- **建议**：新增独立合规契约（允许字段白名单 + 多语言禁词表 + 输出后置扫描 + 注入防护），并明确 `execution_disabled=true` 不变；前置校验失败必须回退到确定性视图，不得输出半截 LLM 文本。
- **关闭条件**：受限辖区用例输出非空、无交易指令词、仍含概率与风险区间，且通过多语言测试。

---

## 4. 重大评审意见

### M1. capability 对齐不足以让快照从 REJECTED 变为 ELIGIBLE（WP01 / IT209-01）

`base.py:586-595` 与 `akshare.py` 的差异不全是命名：`spot↔price`、`nav↔official_nav`、`contract_list↔option_chain`、`venue_orderbook↔venue` 是改名，但 Fx 的 `calendar`/`price_convention`、Option 的 `contract_terms` 是**整项缺失**。此外 `asset_quality_checks.py` 是第二道独立门：Fx 的 bid/ask 位于 `fx` 域而检查读 snapshot 顶层（`asset_quality_checks.py:429-433`），Fund 要求 `official_nav/fee_schedule/holdings_as_of`（:155-158）而 provider 只有 `nav` 与标量费率，Crypto 要求 `venue_verified/depth_1pct`（:475-487）而 provider 只给 `venue`。**建议**以“六类资产快照在冻结夹具上从 REJECTED→ELIGIBLE”为 IT209-01 的验收证据，而非仅枚举字符串改对。

### M2. cost_snapshot 无生产者且版本语义未定义（WP01 / IT209-02）

`orchestrator.py:2194-2227` 只校验已有字段；`asset_spec_service.py:242-250` 有 `commission_rate` 但无 `cost_model_version` 与双边滑点；`broker_profiles.py` 与成本无关。计划“联动两者冻结成本快照”缺少落地语义：应定义 schema（双边手续费率、滑点基点、币种、生效时间、版本）、版本变更使历史 `AssetSignalOutcome` 失效的规则，并把 `cost_model_version` 纳入 `head_spec_hash` 与模型卡，否则 τ_h 用 net return 定义的标签在版本变更后不再可比。

### M3. 股票概率归一化必须同时处理版本治理（WP02 / IT209-03）

`decision_policy.py:38-39` 已有 `decision_policy_version="baseline-v1"` 与 `model_version`。改为 softmax/有序 Logit 后必须升版，并明确历史 `AssetSignalOutcome` 与新预测的**分段比较规则**；否则旧成绩单会被错误地当作新策略的校准证据。建议保留一个影子对照期，输出新旧两套概率但不混用。

### M4. 股票目标价权威来源未真正收口（WP02 / IT209-03）

PLAN:70 只要求“写入 Prompt 约束”，但 `pipeline.py:1016-1022` 仍按 `expected_excess_return` 计算 target_price，`signal.py:66-83` 仍用 6 条正则从 LLM 文本抽取目标价，`analysis_engine.py:380` 继续在 Prompt 中要求“目标价位: 数字”。仅改 Prompt 无法消除决策卡与 LLM 文本的双来源。**建议**：删除或显式降级 `StockSignalExtractor.target_price` 为“仅对照、不进入公开报告”，决策卡与研报正文统一由 P50/P25–P75 渲染，并增加“LLM 文本中不得出现与 P50 不同的数值”的校验用例。

### M5. 期限映射的数学口径未定义（WP04 / IT209-06）

PLAN:20-27 的股票期限按交易日（7d=5T、30d=21T、365d=252T），但 τ_h 写成 `max(c_rt, 0.25·σ_1d√h)`，`h` 是自然日还是交易日未定义；若 365d 取 √365 而持仓期是 252T，震荡带宽度会差约 20%。还需明确：`maturity_at` 的时区/DST/提前收盘处理、FX `17:00 NY cut` 的跨日边界、`c_rt` 与 σ_1d 的单位、0.25 系数的依据与可调性、net return 的币种与成本口径。建议在契约中把 h 明确为“资产日历下的期限单位数”，并给出六类资产 × 六期限的完整计算示例。

### M6. 到期截断缺少删失样本评估语义（WP04 / IT209-06）

PLAN:29 只规定 `EXPIRY_CAPPED` 冻结评估终点，但 `models/asset_research.py:836-841` 的 `maturity_reason` CheckConstraint 不含该枚举；更关键的是，标签定义为“持有到 h”，提前到期属于**删失样本**，不能与完整期限样本一起计算 Brier/ECE/BSS。建议定义删失处理（单独统计或排除出技能评估）、是否允许 `EXPIRY` 复用，以及 `futures.roll_aware_pnl` 的独立数据契约与展示边界。

### M7. 六期限持久化方案未定（WP04 / IT209-06）

现有 `ResearchDecision.horizon_code`（`schemas:679`）与 `AssetSignalPrediction:757` 为单值；`AssetSignalOutcome` 唯一键含 `horizon_code`（`models:816-822`）可多行扩展，但计划未说明 `term_forecasts` 存 JSON 列还是子表、6 期限 × 多 head 的基数、`head_spec_hash` 与 `horizon_code` 的对应、历史行如何标记 legacy、API 兼容策略。建议先产出 schema ADR 再实施迁移，避免后续返工。

### M8. 股票并轨的双轨一致性风险（WP04 / IT209-08）

PLAN:99 要求股票并入统一预测且“与 `/api/v1/stock-analysis` 双向兼容”，但旧端点仍由 `stock_analysis` 规则/伪概率生成。若两个端点对同一标的给出不同概率，直接违反“量化引擎唯一权威”。**建议**定义唯一计算实现（旧端点委托新引擎）、唯一版本号、过渡期影子对照与差异告警阈值；“双向兼容”应明确为数据契约兼容而非两套计算并存。

### M9. 多智能体 DAG 的失败、预算与并发语义缺失（WP05 / IT209-09）

`asyncio.gather` 默认一异常会取消同组任务；4 波次（4+2+1+4）至少 11 次 LLM 调用，深度模式更多，计划没有 per-report 成本上限、并发信号量、每波次超时、部分失败 DEGRADED 规则、重试与去重策略。建议补充：每波次预算与超时、失败降级矩阵（哪个 agent 失败对应哪些章节标记 DEGRADED）、禁止对 UNKNOWN 结果盲目重试、以及辩论轮次作为请求参数时的权限与上限。

### M10. 前端面板缺少数据合同（WP06/07 / IT209-11）

ECharts 依赖已就绪（`package.json:32-33,40`），但扇形图要“历史 K 线无缝衔接未来 P10–P90”需定义历史数据来源、时间轴对齐（交易日 vs 自然日）、`EXPIRY_CAPPED` 与缺失期限的可视化、概率矩阵与合规视图切换、以及证据卡片与 evidence_id 的绑定。建议先出前端数据契约与离线夹具，再做 UI 实现。

### M11. P2 数据源可行性未证明（WP08 / IT209-12/13）

当前 crypto provider 只有 OKX 即时快照（`akshare.py:1169-1222`，`history_rows=[]`）。计划要求的多所 1d/1h/4h ≥1500 天、跨所 1% 深度、Funding/Basis/OI/Taker 比、MVRV/SOPR/活跃地址/净流/解锁稀释率，其中 MVRV/SOPR/解锁数据通常来自 Glassnode/CryptoQuant/TokenUnlocks 等第三方，公开免费端点未必可用。`schemas:637-651` 虽声明 `funding_rate/basis/onchain_regime`，但 provider 从不产出，容易误判为已接入。**建议**逐特征列出端点、认证、频率、历史深度、许可证、降级 ReasonCode；无公开来源的必须 `None + ReasonCode`，不得填 0。

### M12. 长周期统计有效性门槛不具体（WP10 / IT209-15）

PLAN:171 提出跨币种池化、单币种权重 ≤25%、Block Bootstrap 与 N_eff 披露，但未定义产品族划分、考虑跨币种相关性的 N_eff 算法、最小 N_eff 阈值、block length（应 ≥ 最大重叠期）、以及“击败两个基准”的统计检验。建议给出可执行门槛，例如：N_eff ≥ 阈值、BSS 的 Bootstrap 95% CI 下界 > 0 才允许 `Skillful` 标签，否则强制输出宽区间与“长周期统计显著性受限”。

### M13. 模型工件治理与依赖声明缺失（WP04/WP09 / IT209-07/14）

`purgedcv` 已在 `pyproject.toml:39` 声明且锁文件固定 0.1.3，但无 LightGBM/XGBoost；“规则基线/训练模型热插拔”缺少工件版本、哈希、签名、回滚、模型卡绑定与发布门禁。建议显式声明 sklearn/LightGBM 直接依赖并同步 dev/prod lock 文件（`check_deps_sync.py` 才能通过），定义 artifact registry 与 `head_spec_hash` 的绑定关系。

---

## 5. 一般建议与改进项

| 编号 | 关联 | 问题与建议 |
|---|---|---|
| N1 | PLAN:187 | “单文件不超过 600 行”与 `large_file_ratchet.py:26` 的新文件上限 **1000** 行不一致；`orchestrator.py` 在 `large_file_baseline.json:17`（3044）内只许缩小。需统一口径并明确豁免边界。 |
| N2 | IT209-16 vs PLAN | TODO 提到“每日 UTC 00:10 影子评估调度”，PLAN 正文未描述；需补充调度失败告警、账本留痕及与 `execution_disabled=true` 的关系。 |
| N3 | PLAN:192 | 引用对抗测试“100% 拦截”不可度量；应给出攻击语料、变异算子、已知攻击 100% + 留出集阈值，并纳入 CI。 |
| N4 | PLAN:130 | 只提 zh-CN/en-US/ja-JP，但 `i18n/locales/registry.ts:50-58` 注册 7 种语言，ja-JP 当前继承英文基线；`--check-parity` 要求所有语言齐备，工作量与审核范围需扩大。 |
| N5 | WP03 | `ModelCardPanel.vue` 当前传 `null`，后端模型卡接口是 `/admin/model-cards/{registry_id}`（`api/asset_research.py:571-579`）；需设计非 admin 的公开接口或明确授权，避免暴露管理端点。 |
| N6 | WP03 | CJK/ASCII 权重表与校准方法需给出；`AICallLog.estimated_cost_usd` 依赖模型定价表，定价变更需版本化。 |
| N7 | WP05/WP06 | 多智能体读取知识库/新闻属不可信输入，需在 Prompt 与输出校验两层防注入，防止改变概率/目标价或输出交易指令词；PLAN 未提及。 |
| N8 | WP03 | `AICallLog` 月度聚合缺失（`ai_observability/budget.py` 只有日聚合）；需定义时区与重置边界，并与 token 预算共用同一累计口径。 |
| N9 | IT209-17 | 现有 `tests/asset_research/` 60+ 文件没有多期限不变量、时间平移防穿越、引用对抗测试；建议按 WP 增加冻结离线夹具与属性测试。 |
| N10 | 流程 | 当前 HEAD 与基线一致，但有无关 dirty 文件与未跟踪的其它评审文件；提交时严格按 IT209-XX 原子提交，避免混入。 |
| N11 | WP02 | `evaluation.py:42` 归一容差 1e-4 与计划的 1e-6 不一致；`baseline_probability` 在 ECE 中被 `del`（:254），修复时应清理死参数。 |
| N12 | WP01/WP04 | τ_h 使用 net return，成本快照变化会改变标签定义；`cost_model_version` 必须写入 `head_spec_hash` 输入与模型卡。 |
| N13 | WP01 | FX `quote_kind` 硬编码 `EXECUTABLE`（`akshare.py:270`）导致 `base.py:112-113` 的参考报价豁免失效；修复需同时调整 quote_kind 与 bid/ask 所在层级。 |
| N14 | PLAN:190 | 哈希不含 `retrieved_at`（`akshare.py:278-299`）有利于确定性测试，但 Option/Crypto 的 `quote_at` 来自 now，修复后必须来源于上游或 cutoff，否则重跑哈希仍变化。 |

---

## 6. 建议的实施顺序与准入/退出门禁

| 阶段 | 前置条件（进入） | 关键退出证据 |
|---|---|---|
| P0-A（IT209-01/02/03/05） | 修订 B1、B2、M1、M2、M5 | 六类资产冻结夹具 REJECTED→ELIGIBLE；cost_snapshot 版本化注入；ECE/BSS 单测通过；股票概率和为 1；前端持仓上下文端到端通过 |
| P0-B（IT209-04 拆两步） | B3、B4、N6、N8 完成；预算测试通过才允许接线 | `AICallLog` 日/月真实累计；两个 budget 检查均生效；四级降级各有触发用例；引用校验器拦截篡改 |
| P1（IT209-06～11） | B6、M4、M6～M9 完成；schema ADR 与合规契约冻结 | 六期限不变量与防穿越属性测试；DAG 失败/预算/并发用例；三语/七语 i18n 与前端夹具；旧股票端点影子对照无差异告警 |
| P2（IT209-12～16） | M10～M13 完成；每个外部特征有数据源证明 | ≥1500 天 PIT 数据回放；N_eff 与 BSS CI 门槛；双基准挑战记录；模型卡与工件哈希绑定；受限辖区视图合规测试 |
| 收口（IT209-17/18） | 上述全部通过 | 门禁脚本全绿；对抗测试语料入库；验收报告区分 UNIT/FAKE/真实数据源证据等级 |

---

## 7. 需要计划作者明确回答的未决问题

1. `HorizonForecastPoint` 是否补充 `expected_net_return` 与 `effective_sample_count`？三分类概率与分位数头不一致时如何降级？
2. τ_h 公式中的 `h` 在股票/期货按交易日、在 crypto 按自然日时，是否采用不同系数？0.25 的依据是什么？
3. `EXPIRY_CAPPED` 是新增 `maturity_reason` 枚举还是复用 `EXPIRY`？删失样本是否计入技能统计？
4. `term_forecasts` 存 JSON 列还是子表？旧行如何标记 legacy？`/api/v1/stock-analysis` 的“双向兼容”是否意味着旧端点委托新引擎？
5. 多智能体 per-report 成本上限、并发数、每波次超时、深度模式权限分别取什么值？失败降级矩阵如何定义？
6. 受限辖区“客观视图”的允许字段白名单与多语言禁词表由谁维护、如何验收？
7. MVRV/SOPR/解锁稀释率等特征的公开数据源与许可证是什么？无公开来源时是否接受 DEGRADED 而非 0 填充？
8. “击败两个基准”与“100% 拦截”是否改为可度量的统计/对抗门槛？具体阈值是多少？
9. 600 行与 1000 行门禁以哪个为准？`orchestrator.py` 3026 行基线是否继续豁免、何时拆分？
10. 计划基线 `fb9ea90af` 与当前工作树无关改动如何处理？是否承诺按 IT209-XX 原子提交？

---

## 8. 评审边界说明

- 本报告只基于迭代209的 README/PLAN/TODO 与仓库源码/配置/测试的静态核查；**未执行**任何测试、门禁脚本或生产/影子运行，因此不对实际行为作通过性声明。
- 未阅读任何其他评审报告，所有意见均为独立形成；如与既有评审结论相似，属基于同一源码事实的独立推导。
- 计划中“计划声称”均标注 PLAN 行号，“代码事实”均标注文件:行号，便于逐条复核。
