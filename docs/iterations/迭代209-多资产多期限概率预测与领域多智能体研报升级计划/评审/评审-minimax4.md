# 迭代209 独立需求评审报告（评审-minimax4）

> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/{README,PLAN,TODO}.md`
> 评审日期：2026-12-07
> 评审基线：`dev` @ `fb9ea90af`（工作区实测）
> 评审方式：**独立评审**。仅阅读迭代209 计划三份文档 + 仓库源码/配置/CI 脚本/测试/依赖锁文件；**未阅读**任何其它评审报告或验收报告（`评审-hy4.md`、`评审-step5.md` 等一律未打开）。
> 证据标注：本文所有结论均附 `path:line` 或可复现的实测命令；标注为「实测」的部分为本次评审在本地实际执行验证。

---

## 0. 评审结论

**结论：不建议按当前 PLAN 直接进入实施。建议「结构性退回修订」——P0 可在补充拆解前置任务后执行，P1/P2 必须重新设计。**

理由不是「工作量太大」，而是**当前计划的核心交付物在现有系统中不存在可发布的路径，且计划对这一事实没有察觉**：

1. 计划要交付「6 期限校准概率 + 价格分位数」，但**发布闸门 `apply_publication_gate` 在当前代码下永远走 `_research_only` 分支**，该分支无条件清空 `prediction_heads` / `primary_head_code` / `confidence`。因此即使 WP04–WP11 全部按计划完成，**默认配置下任何一份研报都不会出现一个概率数字**。这不是配置问题，是结构性缺失（详见 §1.2）。
2. 计划要交付「1d/7d/30d/90d/180d/365d 六期限」，但**在当前数据源下 30d 及以上期限根本无法解析出到期时点**。实测：新浪交易日历只覆盖到 2026-12-31，今天（2026-12-07）之后仅剩 **18 个未来交易日**；`21T/63T/126T/252T` 全部落 `CALENDAR_COVERAGE_INSUFFICIENT`。FX 与期权连 1d 都解析不了（provider 根本不产出 `calendar`）。详见 §1.1。
3. 计划把 P0 的三个 WP 全部指向**大文件棘轮零余量**的文件（`schemas/asset_research.py` 1300/1300、`providers/akshare.py` 1310/1310、`AssetAnalysisPage.vue` 1512/1512、`stock_analysis/pipeline.py` 1124/1124，`orchestrator.py` 仅剩 18 行），而棘轮是**只许缩不许涨**且基线刷新被 `ALLOW_BASELINE_UPDATE` 守卫锁死。P0 三个 WP 按字面执行必然 CI 失败。详见 §1.3。
4. 计划的验收门禁 §6.3 要求「伪造 `evidence_id` 必须 100% 拦截」，但 `verify_public_payload` 的允许集合**取自被校验 payload 自身**（自指循环），该门禁**在当前实现下不可能通过**。详见 §1.4。

同时必须肯定：计划对现存缺陷的**诊断质量很高**。P0 段落里点名的 capability 枚举不匹配、`observed_at` 自锁、`cost_snapshot` 缺失、ECE 公式错误、股票双 Sigmoid 概率和 > 1、`orchestrator` 未接 LLM、`used_tokens=0` 硬编码、前端 `POSITION_CONTEXT_INVALID` 与 `:model-card="null"`——**我逐条核验后确认全部成立**（部分表述需要修正，见 §2）。问题在于：**诊断对了，但处方开在了错误的层次上**——计划把「契约断裂」当成实施细节，把「统计不可行」当成披露义务，把「合规闸门」当成可绕过的展示问题。

### 严重度分布

| 级别 | 数量 | 说明 |
|---|---|---|
| 🔴 阻断（不改计划无法落地） | 9 | §1 |
| 🟠 计划内部不一致 / 事实性错误 | 11 | §2 |
| 🟠 统计与建模方法论缺陷 | 14 | §4 |
| 🟠 分资产语义不适用 | 7 | §5 |
| 🟠 合规与治理 | 6 | §6 |
| 🟡 工程与门禁遗漏 | 12 | §7 |
| 🟡 计划完全缺失项 | 18 | §8 |

---

## 1. 阻断项（Blockers）

### 🔴 B1. 六期限在当前数据源下无法解析；计划的固定 session 数既与既有契约冲突，也与真实市场不符

**计划的说法**（PLAN.md:20-27）：新增 `HorizonTermMapper`，用一张固定表把 `1d/7d/30d/90d/180d/365d` 映射为 `1T/5T/21T/63T/126T/252T`（股票/期货/债券/基金/期权）与 `1/5/22/65/130/260`（FX 营业日），并称「尊重不同市场的交易日历与合约生命周期」。

**问题 1：与既有模块的设计契约正面冲突。**

`src/backend/app/services/asset_research/calendar.py:1-7` 的模块 docstring 明确写着：

```
The result loop must not infer exchange, NAV or FX sessions from weekdays.  A
prediction therefore freezes the relevant future session closes supplied by an
authorized source.  Calendar-day products (currently crypto) are the only
exception because their horizon is explicitly continuous UTC time.
```

`resolve_horizon_maturity`（`calendar.py:29-101`）强制要求 `snapshot.raw_fields["calendar"]` 提供 `calendar_id` 与**未来 session 收盘时点序列**，否则返回 `COMMON.CALENDAR_UNAVAILABLE`（`:124`）且 `maturity_at=None`。计划的固定常数表等价于「从星期几推断交易日」——正是该模块明令禁止的行为。计划没有说明如何调和这一点，反而说 `HorizonTermMapper` **就放在 `calendar.py`**（PLAN.md:18）。

**问题 2：固定 session 数与真实市场不符（实测）。**

计划用 `252T` 表示「365 天」。本次评审实际拉取新浪交易日历（`ak.tool_trade_date_hist_sina` 的底层 URL `https://finance.sina.com.cn/realstock/company/klc_td_sh.txt`）并统计：

```
SSE sessions per year:
  2019 244   2020 243   2021 243   2022 242
  2023 242   2024 242   2025 243   2026 242
```

**上交所口径是 242–244 个交易日/年，不是 252。** 而本仓库所有非股 provider 服务的正是境内市场（CFFEX / SSE / SHFE / DCE / CZCE / INE / GFEX）。用 `252T` 会让「365d」实际变成约 1.04 年、「180d → 126T」实际约 190 个自然日。计划宣称的「一致的时间尺度直觉」（PLAN.md:18）在跨资产比较时因此不成立：数字货币的 `365d` 是 365 自然日，股票的 `365d` 是 252 个交易日（≈1.04 年），FX 的 `365d` 是 260 个营业日。三者不是同一个期限。

**问题 3（最严重）：即使不改代码，30d 及以上期限今天也解析不出来（实测）。**

`_calendar_sessions`（`providers/akshare.py:331-357`）只保留 `session_date > cutoff_at.date()` 的未来 session，而 `ak.tool_trade_date_hist_sina()`（`akshare/tool/trade_date_hist.py:19-39`）返回的新浪日历是**静态年度表**。实测结果：

```
total dates 8796 ; first 1990-12-19 ; last 2026-12-31
today 2026-12-07 ; future sessions after today: 18
  need 1T   -> OK
  need 5T   -> OK
  need 21T  -> CALENDAR_COVERAGE_INSUFFICIENT
  need 63T  -> CALENDAR_COVERAGE_INSUFFICIENT
  need 126T -> CALENDAR_COVERAGE_INSUFFICIENT
  need 252T -> CALENDAR_COVERAGE_INSUFFICIENT
```

这不是偶发状态，而是**结构性**的：日历每年只到 12-31，因此每年有约 10.5 个月时间，期货/债券/基金的 `30d/90d/180d/365d` 全部无法解析。落 `COMMON.CALENDAR_UNAVAILABLE` → `maturity_at=None` → `outcomes.py:307-311` 永久 `PENDING`。

**问题 4：FX 与期权连 1d 都解析不了。** 这两个 provider 的 `raw_fields` 里**根本没有 `calendar` 键**：

- FX：`providers/akshare.py:995-998` → `raw_fields = {"snapshot": quote, "fx": {...}}`
- 期权：`providers/akshare.py:1113-1115` → `raw_fields = {"snapshot": quote, "option": {...}}`

`resolve_horizon_maturity` 在 `calendar.py:68-70` 直接返回 `CALENDAR_PAYLOAD_MISSING`。也就是说 FX/期权的任何 session 型期限今天都是 100% 不可结算的。

**问题 5：`calendar_id` 精确匹配会二次失败。** `calendar.py:71-77` 要求 `raw_fields.calendar.calendar_id == horizon_spec.calendar_id`，而 `plugins/base.py:1294-1301` 的 fallback 是 `BOND_DEFAULT` / `FUND_DEFAULT` / `FUTURES_DEFAULT` / `OPTION_DEFAULT` / `FX_DEFAULT`；provider 实际发的是 `"CFFEX"`（`:420`）/ `"SSE_BOND"`（`:626`）/ `"SSE_FUND"`（`:876`）。而 `BondIdentityDetails.settlement_calendar_id`（`schemas/asset_research.py:70`）与 `FundIdentityDetails.nav_calendar_id`（`:78`）都是**可选**字段，默认 `None` → 走 `*_DEFAULT` → `CALENDAR_ID_MISMATCH`。

**评审意见**：计划必须新增一个前置工作包「日历与期限可解析性治理」，至少包含：(a) 明确 6 期限的可解析性前置条件与不可解析时的**用户可见语义**（是拒绝出概率、还是出概率但标注不可结算？后者是 fail-open，必须禁止）；(b) 放弃「全局固定 session 数表」，改为「自然日目标 + 源日历解析最近可用 session」并显式披露实际跨度；(c) 为 FX/期权补齐 `calendar` 供给；(d) 修正 `calendar_id` 的默认值与 provider 的实际 ID 对齐。当前计划对这四项**零提及**。

---

### 🔴 B2. 发布闸门永远关闭：6 期限概率没有任何发布路径

这是本次评审最重要的发现，计划完全没有触及。

**链路一：`AssetModelRegistry` 全仓无写入者。**

`orchestrator.py:2480-2529` 的 `_is_promoted` 通过 `select(AssetModelRegistry).where(... status == "PROMOTED" ...)` 判断模型是否已晋级。我在整个 `app/` 下检索 `AssetModelRegistry` 的构造/插入：

```
services/asset_research/model_governance.py:109   select(AssetModelRegistry)...
services/asset_research/model_governance.py:121   await self.db.get(AssetModelRegistry, registry_id)
services/asset_research/model_governance.py:164   select(AssetModelRegistry)...
services/asset_research/model_governance.py:201   def model_scope_payload(record: AssetModelRegistry)
services/asset_research/model_governance.py:255   record: AssetModelRegistry
```

**全部是读取，没有任何 `AssetModelRegistry(...)` 构造或 `db.add`。** 因此 `_is_promoted` 恒返回 `False`。

**链路二：`_research_only` 无条件清空概率。**

`decision.py:199-200` → `_research_only(candidate)` → `decision.py:46-68`：

```python
return decision.model_copy(update={
    "market_view": "INDETERMINATE",
    "normalized_direction": "INDETERMINATE",
    "recommendation": "HOLD",
    "actionability": "RESEARCH_ONLY",
    "confidence": None,
    "prediction_heads": [],        # ← 清空
    "primary_head_code": None,     # ← 清空
    "execution_disabled": True,
})
```

`_safe_avoid`（`decision.py:24-43`）同理。**结论：当前系统产出的每一份 asset-research 研报，`prediction_heads` 都是空列表、`confidence` 都是 `None`。**

**链路三：即使补上 registry 写入，也永远匹配不上。**

`_is_promoted`（`orchestrator.py:2505-2512`）要求 `AssetModelRegistry.head_spec_hash == primary_head.head_spec_hash`。而 `head_spec_hash` 的 canonical payload（`plugins/base.py:550-566`）包含：

```python
"training_cutoff_at": training_cutoff_at.isoformat(),
```

其中 `training_cutoff_at = snapshot.cutoff_at`（`plugins/base.py:547`），而 `cutoff_at` 来自 `orchestrator.py:1701` 的 `cutoff_at or _now()` —— **每次请求都不同**。因此 `head_spec_hash` 每次运行都变，任何已存储的 registry 行都永远匹配不上。

**链路四：即使匹配上，`has_complete_t2_metrics` 也永远不通过。**

`promotion.py:69-148` 要求 11 个布尔全 `True`（含 `reliability_reviewed` / `tail_risk_approved` / `maximum_drawdown_approved` / `coverage_approved` / `data_failure_rate_approved` / `multiple_comparisons_controlled`）且 `forward_shadow_days >= 90`（crypto）/ `60`。而 `evaluation.py:181-189` 的 `evaluate_samples` 硬编码：

```python
reliability_reviewed=False,
tail_risk_approved=False,
maximum_drawdown_approved=False,
coverage_approved=False,
data_failure_rate_approved=False,
...
forward_shadow_days=0,
```

**并且 `EvaluationResult` 缺少 `PromotionEvidenceMetrics` 要求的 3 个必填字段**（`evaluation_artifact_hash` / `model_card_hash` / `drift_report_hash`，见 `schemas/asset_research.py:531-533`，均为 `pattern=r"^[0-9a-f]{64}$"` 无默认值）。因此 `evaluate_samples` 的输出**在结构上无法**通过 `PromotionEvidenceMetrics.model_validate`。

**评审意见**：这是 WP04–WP11 的地基性前提。计划必须先回答三个问题：
1. 6 期限概率**存在哪里**？若挂在 `ResearchDecision` 上，会被 `_research_only` 清空；若挂在 `term_forecasts` 独立字段上，则成为**绕过合规闸门的旁路**——必须明确其与 `apply_publication_gate` 的关系。
2. 「研究态概率披露」与「晋级模型置信度」是否为两个不同概念？现有代码只有后者。若是前者，需要新的 gate 语义（例如 `actionability="RESEARCH_ONLY"` 下允许披露概率但禁止方向词），这本身是一次合规设计变更。
3. 是否要引入 `AssetModelRegistry` 的写入路径？如果不引入，`promoted` 永远 False，那么 WP10 的「模型卡闭环」「双基准挑战」「BSS>0 才标记 Skillful」全部没有落点。

---

### 🔴 B3. 大文件棘轮：计划点名的目标文件几乎全部零余量；且计划把阈值写错了

`scripts/ci/large_file_ratchet.py:26` 的 `NEW_FILE_LINE_LIMIT = 1000`；`validate`（`:62-83`）对基线内文件**只许缩不许涨**，对基线外新文件**不得超过 1000 行**。基线刷新被 `scripts/ci/baseline_update_guard.py:26-47` 锁死：必须 `ALLOW_BASELINE_UPDATE=1`，而 CI 永不注入该变量。

**实测（基线 vs 当前行数）**：

| 文件 | 基线 | 当前 | 余量 | 计划是否要改 |
|---|---|---|---|---|
| `app/schemas/asset_research.py` | 1300 | 1300 | **0** ⛔ | WP04（`term_forecasts` + `HorizonForecastPoint`） |
| `app/services/asset_research/providers/akshare.py` | 1310 | 1310 | **0** ⛔ | WP01（capabilities / 期货扩展 / observed_at） |
| `src/frontend/src/views/investment/AssetAnalysisPage.vue` | 1512 | 1512 | **0** ⛔ | WP03 / WP07 |
| `app/services/stock_analysis/pipeline.py` | 1124 | 1124 | **0** ⛔ | WP02（fundamental/news score） |
| `app/services/asset_research/orchestrator.py` | 3044 | 3026 | **18** ⚠️ | WP03（接 LLM 研报） |
| `app/models/asset_research.py` | 不在基线 | 978 | **22**（到 1000）⚠️ | WP04（Alembic + 模型） |
| `src/frontend/src/views/investment/StockAnalysisPage.vue` | 1615 | 1606 | **9** ⚠️ | WP07 |
| `app/services/rag_service.py` | 1187 | 1187 | **0** ⛔ | WP06 |

**结论：P0 的三个 WP（WP01/WP02/WP03）在字面上全部撞墙。** PLAN.md:187 声称「严守 `large_file_ratchet.py` 行数上限（新增逻辑全部拆分为独立内聚子模块，单文件不超过 600 行，禁止继续膨胀 `orchestrator.py`）」——但：

- **阈值写错了**：门禁实际是 1000 行，不是 600 行（`large_file_ratchet.py:26` 与 `large_file_baseline.json` 的 `new_file_line_limit: 1000`）。
- **「禁止继续膨胀 orchestrator.py」与 WP03 直接矛盾**：WP03 要求「在 `AssetResearchOrchestrator._run_task` 报告构建阶段正式接入 LLM 研报生成与异常四级降级」，而该文件只剩 18 行余量。计划没有给出「如何净减 18 行以上」的方案。
- **缺少「先拆解」的前置任务**：TODO.md 的 18 项任务里没有一项是「把 `akshare.py` / `schemas/asset_research.py` / `AssetAnalysisPage.vue` / `pipeline.py` 拆成子模块」。

**评审意见**：必须新增一个 P-1 阶段（建议 `IT209-00`），专门做零余量文件的模块化拆解，并明确每个拆解后子模块的职责边界与行数预算。这是 P0 的硬前置。

---

### 🔴 B4. `citation_verifier` 的公开校验是自指循环，PLAN §6.3 的验收门禁不可能通过

`citation_verifier.py:70-98` 的 `verify_public_payload`：

```python
sections = payload.get("sections")
allowed_evidence = _allowed_evidence_from_payload(payload)   # ← 从被校验 payload 自身收集
...
section_verification = verify_section_citations(
    normalized_sections, allowed_evidence_ids=allowed_evidence
)
```

而 `_allowed_evidence_from_payload`（`:101-113`）把 **payload 自己所有 section 的 `evidence_ids` 并集**当作允许集合：

```python
for section in payload.get("sections", []):
    evidence_ids = section.get("evidence_ids")
    if isinstance(evidence_ids, list):
        allowed.update(str(value) for value in evidence_ids if isinstance(value, str))
```

**因此 `evidence_id ∈ 自身集合` 恒为真——伪造的 `evidence_id` 100% 通过。** 现有测试 `tests/asset_research/test_citation_verifier.py:65-81` 名为 `test_public_payload_passes_with_known_citations`，但「known」集合正是 payload 自己，测试因此永远绿。

同时：

- **完全没有数值校验**。整个模块（135 行）没有任何一行比较概率、目标价、日期或 markdown 与 evidence 的一致性。PLAN.md:7 声称「所有定量陈述必须通过 `citation_verifier` 的字段级 `evidence_id` 校验」——**当前实现只有 ID 存在性校验，没有字段级数值绑定**，需从零建设。
- **`invalid_evidence_ids` 是死代码**（`:55-59`）：`missing_ordered` 由 `ReportSection.evidence_ids: list[str]`（`schemas/asset_research.py:1049`）构造，已经全是 str，条件 `not isinstance(evidence_id, str)` 永远为假。
- **键名黑名单与「公开概率」存在命名冲突风险**：`_CANDIDATE_ONLY_KEYS`（`:16-23`）禁止公开 payload 出现 `probabilities` / `confidence` / `prediction_heads` / `expected_net_utility`，`artifacts.py:212`（发布）与 `artifacts.py:405`（导出）会直接 `raise AssetResearchArtifactError("REPORT_CITATION_INVALID")`。计划选用的字段名（`up_probability` / `flat_probability` / `down_probability` / `price_quantiles` / `calibration_metrics`）恰好避开了黑名单，但**没有任何机制防止实现者把某层嵌套命名为 `probabilities`**；且黑名单是纯键名匹配，改名即可静默绕过——这是治理漏洞而非防护。

**评审意见**：PLAN §6.3 的「引用防幻觉对抗测试（篡改智能体输出中的概率数值或伪造 `evidence_id`，必须 100% 拦截）」是一条**当前不可能通过**的验收标准。计划必须把「重写 `verify_public_payload` 为外部锚定 + 数值绑定校验」列为独立工作包，并明确：允许集合必须来自**服务端冻结的 evidence 注册表**（而非 payload），且数值校验必须是「LLM 输出的每个数字都能在冻结快照里找到同源字段」，而不只是「每个 section 有一个 evidence_id」。

---

### 🔴 B5. 三分类 UP/FLAT/DOWN 与现有 outcome 打分器语义不兼容 —— `flat_probability` 永远无法被验证

计划的核心输出是 `up_probability / flat_probability / down_probability`（PLAN.md:33-35），定义为 `P(R_net > +τ_h)` / `P(|R_net| ≤ τ_h)` / `P(R_net < -τ_h)`。

但 `outcomes.py:378-420` 的 `_score_standard_execution` 是这样打分的：

```python
direction = candidate.normalized_direction
if direction not in {"LONG", "SHORT"}:
    return _Score(status="UNSCORABLE", reason_codes=["COMMON.OUTCOME_NOT_ACTIONABLE"], ...)

gross_return = (exit_price / entry_price - 1) if direction == "LONG" else (entry_price / exit_price - 1)
total_cost = cls._explicit_cost_rate(cost_snapshot)
net_return = gross_return - total_cost
observed_label = "LONG" if net_return > 0 else "SHORT" if net_return < 0 else "NEUTRAL"
```

三个致命问题：

1. **`NEUTRAL` 标签要求 `net_return` 恰好等于 0**。真实价格比值减成本后恰好为 0 的概率约为 0。**因此 FLAT 类在经验上永远没有样本**，`flat_probability` 无法被 Brier / ECE / 可靠性图验证，三分类退化为二分类。
2. **打分用的是「建议方向的收益」而非「资产收益」**。`gross_return` 按 `direction` 分支计算，所以同一个价格路径在 LONG 与 SHORT 建议下得到相反的 `observed_label`。而计划的三分类标签必须定义在**资产自身收益**上，与建议方向无关。两套标签语义不能共存于同一个 `outcome_kind`。
3. **方向为 NEUTRAL 的预测直接不可打分**。若模型诚实地认为「最可能是 FLAT」，`normalized_direction` 会是 `NEUTRAL` → `OUTCOME_NOT_ACTIONABLE` → `UNSCORABLE`。**越是诚实的三分类预测，越无法被计分。**

**评审意见**：这是 WP04 与既有 outcome 回路的结构性不兼容，必须在 WP04 之前解决。计划需要新增一个「资产收益标签打分器」（`outcome_kind` 层面新增 `*_return_band` 类 head），与现有「方向执行打分器」并存，并明确两者的 `head_spec_hash` / `outcome_kind` 命名空间隔离。当前计划对此零提及。

---

### 🔴 B6. crypto / fx 默认 100% REGION_RESTRICTED；WP11 的「客观分布视图」要求实质削弱 fail-closed 合规闸门

`settings/asset_research.py:60-70`：

```python
ASSET_RESEARCH_OPERATOR_JURISDICTION: str = Field(default="CN", ...)
ASSET_RESEARCH_DIRECTIONAL_FX_CRYPTO_ENABLED: bool = Field(default=False, ...)
```

`compliance.py:41-53` 的 `is_region_restricted` 在 `operator_jurisdiction ∈ {CN, CHINA, MAINLAND_CHINA}` 时对 `fx`/`crypto` 直接返回 `True`。`decision.py:177-186` 随即 `_safe_avoid(actionability="REGION_RESTRICTED")`，清空 `prediction_heads` 与 `confidence`。

而 `config/asset_research_approved_manifest.json` 中 6 个 source 的 `jurisdictions` 全部是 `["CN"]`。

**因此在默认配置下，crypto 与 fx 的每一份研报都必然是 `REGION_RESTRICTED` + 空概率。** WP08–WP11 全部工作在数字货币上，其产出在默认配置下**不会出现在任何研报里**。

PLAN.md:12 的处理方式是：

> 保持 `execution_disabled=true` 不变；在方向性交易建议受限的辖区（如默认 `CN` 环境下的外汇与数字货币），前端和研报支持**「客观概率分布与风险/波动率情景研究视图」**（保留合规风险提示，禁止出现买卖指令词 `BUY/SELL/OPEN`），避免整个研报退化为空白占位符。

评审认为这一段有三个严重问题：

1. **理由是产品动机，不是合规理由**。「避免整个研报退化为空白占位符」是 UX 诉求。用 UX 诉求驱动合规闸门放宽，是本末倒置。
2. **手段是词汇过滤，不解决实质**。禁止 `BUY/SELL/OPEN` 三个词并不能改变「向境内用户提供数字货币/外汇的方向性价格概率」这一行为本身的监管属性。发布「BTC 未来 30 天上涨概率 62%」与发布「建议买入 BTC」在监管视角下的距离远小于计划假设的那么远。
3. **`_safe_avoid` 是 fail-closed 合规设计的核心**，绕过它需要法务/合规签署，而不是工程决策。计划未提及任何合规评审环节。

**评审意见**：WP11 的「辖区合规双视图」必须从工程工作包中剥离出来，作为**独立的合规决策项**，需要：(a) 明确「研究态概率披露」在各辖区的法律定性（这不是工程能回答的问题）；(b) 若确定可行，则设计一个**独立于 `_safe_avoid` 的新 gate 语义**（如 `actionability="RESEARCH_DISTRIBUTION_ONLY"`），并为其单独建立审计与回滚；(c) 保留「完全不可用」的 fail-closed 路径作为默认。当前计划把合规变更埋在 IT209-16 的一个 bullet 里，不可接受。

---

### 🔴 B7. `head_spec_hash` 不含 horizon：6 期限会共用同一份概率向量

`plugins/base.py:550-566` 的 `head_hash` canonical payload 包含 13 个字段，**没有 `horizon_code`、没有 `horizon_spec`、没有 `count`**。

而 `outcomes.py:320-329` 用它做 head 查找：

```python
head = next((item for item in candidate.prediction_heads
             if item.head_spec_hash == outcome.head_spec_hash), None)
if head is None:
    return _Score(status="UNSCORABLE", reason_codes=["COMMON.OUTCOME_HEAD_SPEC_MISSING"])
```

`next(...)` 返回**第一个匹配**。若一次运行产出 6 个期限的 head 而 hash 不含 horizon，**6 个期限的 outcome 会全部用同一份概率向量打分**——这是一个静默的错误计分，不是显式失败。

修复必须把 horizon 纳入 `head_spec_hash`，但这会：

- 改变所有既有 head 的 hash → 影响 `AssetModelRegistry` 的唯一约束（`models/asset_research.py:878-887` 含 `head_spec_hash`）；
- 使所有历史 outcome 的 `head_spec_hash` 无法与新 head 聚合（索引 `ix_asset_outcome_head_status_scored`，`models:824-830`）；
- 使 `get_signal_summary(head_spec_hash=...)`（`api/asset_research.py:630-648`）的历史统计断裂。

**评审意见**：计划必须显式包含「head_spec_hash 版本化与历史数据迁移策略」，并说明是否需要一条 Alembic 迁移回填历史 outcome 的 horizon 维度。当前计划完全没有提到 `head_spec_hash`。

---

### 🔴 B8. 365d 期限的统计可行性被高估；且现有 T2 闸门与计划的 N_eff 披露直接冲突

**问题 1：N_eff 算术（实测）。** 计划要求「采集至少 1,500 天」（PLAN.md:143），并称「单币种 4 年历史只有约 4～8 个完全不重叠的 180d/365d 独立周期」（PLAN.md:171）。按 `purge_horizon = h` 的 expanding walk-forward 核算（训练需 h 天 + purge h 天）：

| 期限 | 全样本非重叠标签 | purge 后 OOS 非重叠 |
|---|---|---|
| 1d | 1500 | 1498 |
| 7d | 214 | 212 |
| 30d | 50 | 48 |
| 90d | 16 | 14 |
| 180d | 8 | **6** |
| 365d | 4 | **2** |

**计划把 180d 与 365d 合并成「4～8」是过度乐观**：365d 在 1500 天样本下 OOS 非重叠样本只有 **2 个**。2 个样本无法拟合校准器、无法估计 Brier Skill Score、无法做 Block Bootstrap 置信区间、无法评估 `[P10,P90]` 的 80% 覆盖率。

**问题 2：T2 闸门与 N_eff 不可调和。** `promotion.py:90-91` 要求 `sample_count >= 200` 且 `unique_evaluation_days >= 60`；`:120-122` 要求 `forward_shadow_days >= 90`（crypto）。对 365d head：

```
首个可打分 outcome 出现在第 365 天；
要凑够 60 个不同的 365d 到期评估日，需要第 365 + 60 = 425 天
```

**即：一个 365d 模型在数学上不可能在 425 天（约 14 个月）的墙钟影子运行之前通过 T2 晋级。** 180d 需要 240 天。计划 IT209-16 提到「每日 UTC 00:10 影子评估调度」，但没有说明「365d 的概率在 14 个月内无法被验证」这一事实，也没有给出这 14 个月里用户看到什么的方案。

**问题 3：计划只「披露」N_eff，不设门槛。** PLAN.md:171 说「在研报与模型卡中显式披露有效独立样本量与不确定性宽度」。披露是必要但不充分的：N_eff = 2 的模型仍然会输出看起来精确的 `up_probability = 0.61`。这是 fail-open。

**评审意见**：
- 必须为每个期限设定 **N_eff 硬门槛**，低于门槛时**拒绝输出概率**（或强制退化为先验/情景区间），而不是仅披露。
- 必须明确 365d/180d 在单币种下**不具备统计可支持性**；池化训练是必要条件但不是充分条件（池化的有效独立样本上界是「币种数 × 周期数」，且受幸存者偏差限制）。
- 必须说明 T2 闸门的 `unique_evaluation_days >= 60` 是否需要按期限调整，或明确「长周期 head 不走 T2 晋级路径，只做研究态披露」。
- 建议：**把 365d 降级为「情景区间，不出概率」**，180d 视 N_eff 而定，1d/7d/30d/90d 作为主交付。这是唯一诚实的选项。

---

### 🔴 B9. 建模依赖全部缺失，且 numpy 被硬锁在 1.x

计划 WP09/WP10 依赖：LightGBM / HistGradientBoosting、Quantile Regression、HAR-RV、GJR-GARCH、Venn-Abers、Conformal Quantile Regression、Isotonic、Block Bootstrap。

**实测依赖现状**：

| 包 | pyproject 直接依赖 | prod lock | 引入路径 |
|---|---|---|---|
| `purgedcv` | ✅ `>=0.1.0`（`pyproject.toml:39`） | `0.1.3` | 直接 |
| `numpy` | ❌ | `1.26.4` | 传递（purgedcv/backtrader/…） |
| `pandas` | ❌ | `3.0.3` | 传递 |
| `scikit-learn` | ❌ | `1.9.0` | **仅 purgedcv** |
| `scipy` | ❌ | `1.17.1` | 传递 |
| `statsmodels` | ❌ | `0.15.0` | **仅 backtrader** |
| `lightgbm` | ❌ | **不存在** | — |
| `arch`（GJR-GARCH） | ❌ | **不存在** | — |
| `mapie`（Venn-Abers/CQR） | ❌ | **不存在** | — |

且 `src/backend/app` 全域检索 `LightGBM|HistGradientBoost|IsotonicRegression|QuantileRegressor|statsmodels|mapie|venn.?abers|conformal|from arch` **零命中**——WP07/WP09/WP10 将是本仓库第一批真正的 ML 代码。

**两个额外风险**：

1. **numpy 被硬锁 1.26.4**：`pyproject.toml:72-75` 注释说明 backtrader fork 在 Python < 3.13 上约束 `numpy<2.0`。`lightgbm` 4.x / `mapie` 0.9+ / `arch` 7.x 的 numpy 下界要求可能与之冲突。计划未讨论。
2. **新增依赖需同步 4 个文件**：`pyproject.toml` + `requirements.txt` + `config/requirements-prod.lock` + `config/requirements-dev.lock`（`check_deps_sync.py:270-326` 要求 lock 精确 pin，`:395-415` 要求 requirements.txt 与 pyproject key 集合完全一致），再加 `check_lockfile_sync.py`（CI `ci.yml:679` 比对 `pip freeze`）。计划未提及依赖治理流程。

**正面确认**：`purgedcv` 的 `WalkForwardSplit(n_splits, test_size, *, window="expanding", prediction_times, evaluation_times, purge_horizon, embargo)` 签名真实存在（已核对 PyPI `purgedcv-0.1.3` 的 `_walk_forward.py:41-56`），计划对该库的假设成立。

---

## 2. 计划内部不一致与事实性错误

以下逐条为「计划说 X，实际是 Y」。

### 2.1 `HorizonTermMapper` 的位置自相矛盾

- PLAN.md:18：「新增 `HorizonTermMapper`（位于 `src/backend/app/services/asset_research/calendar.py`）」
- PLAN.md:93：「新增 `src/backend/app/services/asset_research/forecasting/` 子包：`horizon_mapper.py`：6 期限标准日历与合约到期截断映射」

同一概念两个位置。鉴于 `calendar.py` 已有 160 行且承载着严格契约（见 B1），建议明确为 `forecasting/horizon_mapper.py`，并在 `calendar.py` 中只增加一个薄适配层。

### 2.2 大文件门禁阈值写错

PLAN.md:187：「单文件不超过 600 行」。实际 `large_file_ratchet.py:26` 是 `NEW_FILE_LINE_LIMIT = 1000`。方向上更严不构成阻塞，但会误导拆解量估算（600 行目标意味着要多拆 40% 的模块）。

### 2.3 「扩展迁移支持分期限 `AssetSignalOutcome`」是多余的

PLAN.md:98 / TODO IT209-06 要求「为每个期限创建独立可回溯的 `AssetSignalOutcome` 记录」并暗示需要迁移。实际上 `models/asset_research.py:811-842` 的 `AssetSignalOutcome` **已经支持多期限**：

```python
UniqueConstraint("prediction_id", "horizon_code", "outcome_kind", "evaluator_version",
                 name="uq_asset_outcome_evaluator")
Index("ix_asset_outcome_prediction_horizon", "prediction_id", "horizon_code")
```

docstring（`:812`）明确写着 "for an individual prediction head **and horizon**"。真正缺的是 **prediction 侧**（`AssetSignalPrediction.horizon_spec_json` 是单个 JSON，`models:758`）与 **`head_spec_hash`**（见 B7）。计划把工作量放错了位置。

### 2.4 WP02 修的 ECE 是死代码

`evaluation.py` 的导入者只有 `tests/asset_research/test_evaluation.py:7` 与 `tests/test_ai_research_statistics.py:7`（后者只导入 `deflated_sharpe`）。**`app/` 下零生产调用者。** 真正在生产路径上的是 `app/services/research/statistics.py:8` 的 `calculate_deflated_sharpe`（唯一生产导入者 `research/promotion.py:62`）。

ECE 公式错误本身**确认成立**（`evaluation.py:249-267`）：

```python
for label, probability in zip(sample.labels, sample.probabilities, strict=True):
    if label == sample.actual_label:
        bins[min(9, int(probability * 10))].append(probability)
...
mean_accuracy = float(np.mean([1.0] * len(bin_values)))   # ← 恒等于 1.0
errors.append(abs(mean_confidence - mean_accuracy) * len(bin_values) / len(samples))
return float(np.mean(errors)) if errors else 0.0
```

三重错误：(a) 只对**真实类**的概率分箱，`mean_accuracy` 恒为 1，ECE 退化为 `mean(|conf − 1|)`，与真实准确率无关；(b) 只取正确类，忽略其余类的 one-vs-rest 校准；(c) 最后用 `np.mean` 而非**加权求和**，标准 ECE 是 $\sum_m \frac{|B_m|}{N}|\text{acc}(B_m)-\text{conf}(B_m)|$，除以非空 bin 数会进一步失真。

计划对修复方向的描述（PLAN.md:67-68 的 top-label ECE 公式）是对的。但**优先级应下调**：先修生产路径，再修死代码。

### 2.5 PIT 时间戳自锁的机制描述有两处不准

计划说「禁止在 Provider 返回后用 `datetime.now(timezone.utc)` 覆盖 `observed_at`」（PLAN.md:56）与「杜绝 `_build_observations` 因微秒级请求耗时晚于 `cutoff_at` 而清空全部观测」。核验结果：

- **覆写发生在 provider 内部，不是「返回后」**：`akshare.py:1152`（`_option_quote`）与 `akshare.py:1246-1248`（`_okx_quote`）在 `collect()` 内把 `observed_at` 设为 `_now_utc()`。`collect()` 返回之后（`orchestrator.py:241-251` 的身份校验 / authorize / sanitize）**没有任何代码改写 `observed_at`**。
- **间隔是网络耗时（数百毫秒到数秒），不是微秒级**。
- **丢弃条件确认**：`akshare.py:178-185` 的 `add()` 里 `if observed_at is None or observed_at > cutoff_at: return`（严格大于）。
- **影响范围不是全部资产**：只有 **option 与 crypto** 必然自锁；futures 是条件性的（`akshare.py:461-475` 只做日期比较）；bond 有显式防护（`:673-674`）；fund 用交易日零点（`:932`）；**FX 不会自锁**——因为 `akshare.py:1040` 直接 `observed_at = cutoff`，恰好相等不满足 `>`。

**但 FX 的做法是更严重的 PIT 完整性缺陷**：把「当前实时报价」打上「历史 cutoff」时间戳，且 `_quote` 完全不校验 `forex_spot_em` 返回的日期是否 ≤ cutoff。计划把 FX 列为「不受影响」会漏掉这个真实漏洞。

**二阶后果**：观测被清空 → `point_in_time_status = "UNVERIFIED"`（`akshare.py:251-256`）→ `plugins/base.py:81-84` 追加硬拒绝 `COMMON.PIT_UNVERIFIED`。

### 2.6 `check_cost_budget` 从未被调用（不是「used_cost=0」）

`llm_guardrails.py:69` 的 `check_cost_budget` 在 `app/` 下**零调用者**（只有 `tests/asset_research/test_llm_guardrails.py:39`）。所以计划说「将 `check_token_budget` 与 `check_cost_budget` 绑定到数据库 `AICallLog`」中的 cost 部分，实际是「**首次接入**」而非「替换硬编码」。

`check_token_budget(used_tokens=0, ...)` 硬编码确认成立（`llm_report_generator.py:60-64`）。**额外发现**：

- `check_token_budget`（`llm_guardrails.py:49-66`）只有**一个** `used_tokens` 参数，日/月共用。绑定日/月真实累计需要改签名。
- `per_task_tokens` 检查是**单次调用**粒度（`:62` `requested_tokens > limits.per_task_tokens`），**不是任务累计**。WP05 的 10–13 次调用每次都通过 per-task 检查，任务总量无上限。
- 事后记录用的是**同一个 pre-call 估算值**（`llm_report_generator.py:84-89` `tokens=estimated_tokens`），不是真实 usage。原因是 `LlmCall = Callable[[str], Awaitable[str]]`（`:42`）只返回字符串，**拿不到 usage**。要「响应后实测核销」必须改签名。
- `AICallLog`（`models/ai_call_log.py:18,21,22`）**无 `asset_type` 维度**、`created_at` 是 **naive**、`mode` 上限 50 字符。绑定日/月累计会跨服务混淆（`ai_chat_service.py:420-443`、`quant_tools_runtime.py:544` 都在写同一张表）。

### 2.7 capability 不匹配的归因部分错误

计划说「将 `AkShareFundProvider`、`AkShareFxProvider`、`AkShareOptionProvider`、`AkShareCryptoProvider` 声明的 capability 枚举与 `base.py:_required_capabilities` 对齐」（PLAN.md:54）。

**不匹配本身确认成立**（我已核对 `plugins/base.py:586-595`）：

| 资产 | required | declared | 缺失 |
|---|---|---|---|
| bond | price, official_valuation, curve, cashflows | 同 | 无 ✅ |
| futures | price, contract_calendar | 同 | 无 ✅ |
| **fund** | official_nav, benchmark | nav, benchmark, etf_quote | `official_nav` |
| **fx** | price, calendar, price_convention | spot, reference_rate, history | `price`, `calendar`, `price_convention` |
| **option** | price, option_chain, contract_terms | spot, contract_list, greeks_approximate | `price`, `option_chain`, `contract_terms` |
| **crypto** | price, venue | spot, venue_orderbook | `price`, `venue` |

拒绝发生在 `plugins/base.py:95-103` → `hard_reasons` → `:115-128` `status="REJECTED"` → `:130-136` `promote_snapshot` 返回 `None`。`_required_capabilities` 是**静态字典、无子类覆写**，因此**运行期无法通过配置绕过**。

**但归因错误**：`plugins/asset_quality_checks.py` 中 `capabilit` 的引用数为 **0**——它检查的是 `raw_fields` 字段（`official_nav` / `fee_schedule` / `contract_terms` / `chain` / `cost_snapshot` / `price_convention` / `completed_bar` / `venue_verified`），完全不读 capability 字符串。计划把两个模块并列会让实施者以为要改两处。

**两个计划未提及的重要事实**：

1. **即使 capability 对齐，仍会被域原因硬拒绝**：`FUND.OFFICIAL_NAV_MISSING` / `FUND.FEE_SCHEDULE_MISSING`（`asset_quality_checks.py:155,157`）、`FX.BID_ASK_MISSING` / `FX.BAR_INCOMPLETE` / `FX.PRICE_CONVENTION_UNKNOWN`（`:429-441`）、`OPTION.CONTRACT_TERMS_MISSING` / `OPTION.CHAIN_INCOMPLETE`（`:342,347`）、`CRYPTO.VENUE_UNVERIFIED` / `CRYPTO.DEPTH_INSUFFICIENT` / `CRYPTO.SINGLE_VENUE_REFERENCE`（`:476-495`）。这些 `domain_reasons` 不在 `base.py:320-372` 的 `_degradable_reason_codes` 白名单内。
2. **reason code 会掩盖真实原因**：`base.py:649-657` 把 capability 不匹配映射成 `OPTION.CHAIN_INCOMPLETE` / `FX.PRICE_CONVENTION_UNKNOWN` / `CRYPTO.VENUE_UNVERIFIED`，运维排查会被误导。
3. **测试盲区**：`tests/asset_research/test_akshare_providers.py` 只断言了 futures（`:252`）与 bond（`:275`）的 capabilities，fund/fx/option/crypto 无任何端到端质量门测试——这正是 mismatch 长期未被发现的原因。

### 2.8 Fund「缺费率结构」表述不准

计划说「补齐 `AkShareFundProvider` 历史净值序列与费率结构」（PLAN.md:54）。实际 `akshare.py:860-861` **已经采集了** `management_fee` / `custodian_fee`。真正缺的是门禁要求的 `fee_schedule` **键**（`asset_quality_checks.py:157,163`）以及 `expense_ratio` 的合成（`base.py:722` 读取但 provider 从未提供）。

历史净值序列缺失**确认成立**：`akshare.py:885` 硬编码 `history_rows=[]`；`fund_fields`（`:853-871`）无 `nav_series` / `benchmark_series` / `periods_per_year`；`plugins/base.py:877-882` 因此让 `fund_return_20 / benchmark_return_20 / excess_return_20 / tracking_error / nav_premium_discount` 全部为 `None`。

### 2.9 「10 余个专业章节输出重复占位模板」对 FX 是 9 个

`reports.py:168-188`：除 `public_decision` 与 `source_quality` 外，所有章节 markdown 都是同一句 `standard_text`。按 `reports.py:19-110` 的大纲统计：bond 14 章中 12 章重复、fund 15 中 13、futures 13 中 12、option 13 中 12、crypto 12 中 10、**fx 11 中 9**。计划说「10 余个」对 fx 略高。

另：`reports.py:19-110` 的 `_ASSET_REPORT_OUTLINES` **没有 `"stock"` 键**，`:113-118` 的 `asset_report_outline("stock")` 会 `raise ValueError("ASSET_REPORT_OUTLINE_UNKNOWN")`。WP04 的 stock 插件必须新增 outline，计划未提。

### 2.10 「双基准挑战」与现有 `_baseline_brier` 结构不符

计划 WP10 要求「每个期限必须同时击败两个零假设基准：① 历史无条件频率/漂移基准；② 零漂移波动率随机游走基准」（PLAN.md:176）。

但 `evaluation.py:231-233` 的 `_baseline_brier` 是：

```python
def _baseline_brier(sample: EvaluationSample, baseline_probability: float) -> float:
    one_hot = 1.0 if sample.actual_label == sample.labels[0] else 0.0
    return float((baseline_probability - one_hot) ** 2)
```

它把 `baseline_probability` **全部押在 `labels[0]` 上**，其余类概率为 0。这不是「无条件频率基准」（后者应使用各类的经验频率），也不是随机游走基准。而且 `evaluate_samples` 只接受**一个** `baseline_probability`（`:133`）。计划的「双基准」需要重写 `_baseline_brier` 与 `evaluate_samples` 签名。

**连带影响**：`schemas/asset_research.py:543-559` 的 `verify_brier_skill` 强制 `brier_skill_score == 1 - brier_score/baseline_brier_score`（`rel_tol=1e-6`）。改变 baseline 定义会让所有已存储的 `metrics_json` 失效。计划未提及。

### 2.11 「单文件不超过 600 行」与「三个语种」两处过度承诺

- 600 行：见 §2.2。
- **ja-JP 门禁不校验**：`scripts/dev/check_i18n_coverage.py:34-37` 的 `LOCALE_FILES` **只有 `zh-CN` 与 `en-US`**；`:345-363` 的 `cmd_check_parity` 只比较这两个。PLAN.md:130 声称「所有新增文案 100% 写入 `zh-CN.ts` / `en-US.ts` / `ja-JP.ts` 通过 `check_i18n_coverage.py --strict --cjk-only`」——`--cjk-only` 只检查「源码里的硬编码中文」，**完全不检查 locale 文件的键完整性**。
- **实际有 7 个 locale**：`src/frontend/src/i18n/locales/` 下有 `zh-CN / en-US / ja-JP / de-DE / fr-FR / it-IT / ru-RU`（`registry.ts:50-58` 全部注册）。计划只提 3 个，其余 4 个会静默回退或缺键，且**没有任何门禁能发现**。

---

## 3. 逐工作包评审意见

### P0（WP01–WP03）

| WP | 诊断准确性 | 实施可行性 | 关键意见 |
|---|---|---|---|
| **WP01** Provider 契约 | 高（capability 不匹配、期货仅 CFFEX、`sa` 提示词错误均确认） | **受阻**（`akshare.py` 零余量） | 归因需修正（`asset_quality_checks.py` 不读 capability）；漏掉域原因硬拒绝与 reason code 掩盖；漏掉 FX `observed_at = cutoff` 的 PIT 缺陷；漏掉 `akshare.py:959-964` 的 `NameError`（`quote_row` 未初始化但 `:986-987` 无条件解引用） |
| **WP02** 统计修复 | 高（ECE 错误、股票概率和 > 1、目标价冲突均确认） | **受阻**（`pipeline.py` 零余量） | ECE 修的是死代码；`decision_policy.py` 的问题是**恒等式级别**的（见下）；未提 `_baseline_brier` 与 `verify_brier_skill` 的连带修改 |
| **WP03** LLM 接线 | 高（未接 LLM、`used_tokens=0`、前端两处缺陷均确认） | **受阻**（`orchestrator.py` 仅 18 行、`AssetAnalysisPage.vue` 零余量） | `check_cost_budget` 是首次接入而非替换；预算护栏是单次调用粒度，无跨 wave 累计；`AICallLog` 缺维度；未提 `llm_report_generator._parse_sections` 会**静默丢弃**非 dict 的 section |

**关于 `decision_policy.py` 的精确结论（实测）**：`stock_signal/decision_policy.py:99-101`

```python
buy_probability  = _sigmoid( 2.7 * trend - 2.0 * max(0.0, risk_score - 0.45))
sell_probability = _sigmoid(-2.7 * trend + 2.5 * max(0.0, risk_score - 0.55))
watch_probability = _clamp(1.0 - abs(buy_probability - sell_probability))
```

由于 `_sigmoid`（`:23-24`，参数 clamp 到 ±12）输出恒在开区间 (0,1)，`|buy − sell| < 1` 恒成立，`_clamp` 为恒等映射，因此：

$$\text{buy} + \text{sell} + \text{watch} = 1 + 2\min(\text{buy}, \text{sell}) > 1$$

**恒等式在全部网格点成立（实测 20301 点）**，和的范围 **1.043763 ~ 2.0035**，**永远严格大于 1**。所以计划说「和大于 1.0」是准确的，但应升级为「**结构性恒大于 1，最坏 2.0035**」。且 `stock_signal/types.py:57-87` 的 `SignalDecision` 没有 validator；`orchestrator.py:1370-1394` 只校验每个概率 ∈ [0,1] 不校验和；而 `asset_research/evaluation.py:41-43` 的 `EvaluationSample.validate` 要求 `sum ≈ 1.0`（`atol=1e-4`）——**两套口径不一致，stock_signal 的概率无法直接喂进 `evaluate_samples`**。

**WP02 的目标价统一方向正确**（PLAN.md:70）：以 P50 为唯一目标价来源、禁止 `StockSignalExtractor` 从 LLM 自由文本正则提取金额。但计划没说清「量化分位数」在股票侧从哪来——WP02 依赖 WP04 的分位数引擎，而 WP04 在 P1。**这是一个 P0→P1 的隐性依赖，TODO 的依赖图未体现。**

### P1（WP04–WP07）

| WP | 主要问题 |
|---|---|
| **WP04** 多期限底座 | 6 期限不可解析（B1）；发布闸门无路径（B2）；`schemas`/`models` 余量 0/22（B3）；`head_spec_hash` 不含 horizon（B7）；3 类标签与 outcome 打分器不兼容（B5）；**股票并轨远比「并轨」复杂**（见下） |
| **WP05** 多智能体 DAG | 预算硬冲突（10–13 次 × `MAX_TOKENS=6000` = 60–78k > `PER_TASK_TOKENS=30000`）；`asset_research/agents/` 不存在；`llm_report_generator` 是**单次调用**生成器（一个 prompt → 一个 JSON），无 wave 概念；`_parse_sections` 静默丢弃 + `verify_section_citations` 不校验 outline 覆盖（LLM 返回 1 个 section 也能通过）；降级是全有全无（计划未定义 per-agent 降级）；`check_complexity_budget.py` 基线 `max_cc: 91` 会被 DAG 编排函数冲击 |
| **WP06** RAG | `rag_service.py` 零余量；`rag_service` 是**用户知识库问答**服务（`RAGService.search/ask`，`:909/:985`），**没有「按标的检索历史到期成绩单」的接口**，需新写 |
| **WP07** 前端 | `AssetAnalysisPage.vue` 零余量、`StockAnalysisPage.vue` 9 行；4 个面板确实不存在（`components/asset-research/` 下只有 `BondPanel/FuturesPanel/ModelCardPanel`）；ECharts 6.1 已是依赖 ✅；i18n 门禁不校验 ja-JP 且实际 7 语种（§2.11） |

**WP04 股票并轨的真实工程量**（计划严重低估）：

- `types.py:18` `AssetResearchAssetType = Literal["bond","fund","futures","option","fx","crypto"]` —— **不含 stock**
- `schemas/asset_research.py:21` `PublicAssetType` —— **API 层排除 stock**（`api/asset_research.py:198,615,632,773` 用作 Query 参数）
- `registry.py:6-56` `DEFAULT_ASSET_RESEARCH_REGISTRY` —— 6 个插件，无 stock
- `plugins/base.py:1285-1292` `_horizon_spec` 的 dict 会 `KeyError`
- `plugins/base.py:1267-1276` `_signal_threshold` 的 dict 会 `KeyError`
- `plugins/base.py:382-423` `_outcome_kinds` 无 stock 分支
- `reports.py:19-110` 无 stock outline → `ValueError("ASSET_REPORT_OUTLINE_UNKNOWN")`
- `providers/akshare.py` 零余量，且需新增 `AssetDataSourceRegistry` 行（`license_status` / `allowed_uses` / `jurisdictions`）+ `config/asset_research_approved_manifest.json` 条目
- **与既有设计决策冲突**：`stock_compat.py:1-7` 的 docstring 明确写着「The legacy stock tables remain authoritative during the expand/migrate phase. This adapter makes their meaning visible beside multi-asset research **without copying rows into `asset_signal_predictions`**」，并在 `:27-32` 列出 4 个 `_SEMANTIC_LOSS` reason code。WP04 的「并轨」实质是**推翻这个已文档化的决策**，需要显式的决策反转记录，而不是静默实现。

**同时 `models/asset_research.py:46` 的 `_ASSET_TYPE_CHECK` 已经允许 `'stock'`** —— DB 层已就绪，Protocol/Registry/API 层全部未就绪。这是一个「半成品迁移」状态，计划应说明如何收口。

### P2（WP08–WP11）

| WP | 主要问题 |
|---|---|
| **WP08** 数据采集 | **链上数据源完全未指定**。MVRV Z-Score / SOPR / 已实现市值 / 活跃地址 / Exchange Netflow **没有免费公开端点**（需 Glassnode / CoinMetrics / IntoTheBlock 等付费服务）；代币解锁稀释率需 TokenUnlocks / Cryptorank 类数据；DVOL 来自 Deribit（不在允许主机内）。计划只说「复用仓库生态公开行情接口」，未给任何链上/解锁/期权的**供应商、预算、ToS 与许可审查**。仓库有 17KB 的 `LICENSE-REVIEW.md`，说明许可审查是本项目的既定流程，计划完全跳过。 |
| 同上 | **与用户既定要求冲突**：`AGENTS.md` 的 "Historical Data Recovery" 明确要求「recover each dataset/instrument from its actual start through the present」，并指出「A recent rolling window is a maintenance scope, not full-history recovery」。计划的「至少 1,500 天」是固定窗口。 |
| 同上 | `_CRYPTO_ALLOWED_HOSTS` 只有 `www.okx.com` / `aws.okx.com`（`akshare.py:62-65`）。新增 Binance/Coinbase 需新 source registry 行 + 许可审查 + 域名白名单 + 断路器。**且在 CN 部署下 OKX/Binance 的可达性是真实运维风险**，计划未提。 |
| 同上 | 现有 crypto provider 是**单 ticker 快照**（`akshare.py:1169-1225`）：`history_rows=[]`、无 orderbook 深度、无 funding、无 OI、无链上。却声明 `capabilities=["spot","venue_orderbook"]` —— **虚假能力声明**。且 `asset_quality_checks.py:476-495` 已要求 `venue_verified is True` + `depth_1pct` 正值 + `composite_price_venue_count >= 2`，现有 provider 三项全不满足。**正面肯定**：计划的多场所复合参考价要求与既有门禁意图一致，不是凭空加码。 |
| 同上 | `_detect_stablecoin_peg`（`akshare.py:1250-1257`）是朴素子串匹配：`"USDT" in upper` 优先于 `"BTC" in upper`，所以 `BTC-USDT` 会返回 `"USD"`。在计划要扩建的 crypto 路径上是个既有 bug。 |
| **WP09** 建模 | 见 §4 统计评审。技术方向（Direct Multi-Horizon、波动率缩放分位数回归、保序投影）**是正确的行业实践**，值得肯定。问题在参数与样本量。 |
| **WP10** 验证校准 | 见 §4。**与既有治理重叠**：`asset_research/` 已有 `model_cards.py`（56 行）、`promotion.py`（197 行 T2 闸门）、`model_governance.py`（270 行状态机）、`drift.py`（69 行 KS 检验）、`evaluation.py`（271 行）。WP10 应是**扩展**而非新建。且 `research/data_precheck.py:469-471` 已有另一套 `purge_bars` / `embargo_bars` 契约，WP10 若自建 purge/embargo 语义会产生两套口径。 |
| **WP11** 研报与调度 | 合规问题见 B6；365d 影子 425 天见 B8；`reports.py` 的 outline 需扩展；多智能体模板需 locale 支持（现有 `reports.py:258-274` `render_markdown` 全硬编码中文）。 |

---

## 4. 统计与建模方法论专项评审

### 4.1 中性带 $\tau_h$ 的设计使 FLAT 类占比在所有期限上恒定约 19.7% —— 需要显式论证

PLAN.md:22-27 定义 $\tau_h = \max(c_{\text{rt}}, 0.25 \cdot \sigma_{1d}\sqrt{h})$。在正态假设下，标准化后的带宽为：

$$z = \frac{\tau_h}{\sigma_{1d}\sqrt{h}} = 0.25 \quad \Rightarrow \quad P(|z| \le 0.25) = 0.1974$$

**实测**：1d / 7d / 30d / 90d / 180d / 365d 六个期限的 FLAT 类先验占比**完全相同，均为 19.74%**（因为 $\sqrt{h}$ 在分子分母同时出现）。这意味着：

- 「震荡概率」这一列在跨期限上**几乎不携带信息**——它被设计成恒定约 0.2。
- 厚尾（crypto）下 $P(|z| \le 0.25)$ 会更低，且随期限变化（因为中心极限定理对厚尾的收敛很慢），从而引入一个**未被计划的、随期限漂移的类别不平衡**。
- $\max(c_{\text{rt}}, \cdot)$ 在低成本资产上由 $c_{\text{rt}}$ 主导：若某资产 $c_{\text{rt}} > 0.25\sigma_{1d}\sqrt{h}$，带宽变成成本常数，FLAT 占比会随期限上升（成本固定而波动增长）。这在债券/基金上很可能发生。

**意见**：必须显式论证 0.25 这个常数，并考虑改为「固定 FLAT 先验占比」或「固定绝对带宽」其中之一，且在模型卡中披露各类别的先验占比。当前设计把一个关键建模选择藏在公式里。

### 4.2 `up_probability`（净收益）与 `directional_up_probability`（毛收益）口径不一致

PLAN.md:33-36：

- `up_probability` = $P(R^{\text{net}}_{t\to t+h} > +\tau_h)$ —— **扣费后**
- `directional_up_probability` = $P(R_{t\to t+h} > 0)$ —— **不扣费**

对高成本资产（如 1d 债券、1d 基金），两者可以**符号相反**：净收益为负而毛收益为正。计划把两者并列展示给用户（「便于用户直观阅读涨跌胜率」），但没有说明如何解释这种矛盾。

**意见**：明确 `directional_up_probability` 的定位（是「价格涨不涨」还是「该不该交易」），并规定两者冲突时的展示规则（例如禁止同时展示，或强制附上成本说明）。

### 4.3 单位混用：$\sigma_{1d}\sqrt{h}$ 中的 $h$ 未定义是自然日还是交易日

PLAN.md:22-27 的表格把 `365d` 映射为 `252T`（股票）与 `365`（crypto）与 `260`（FX）。那么 $\tau_{365d} = 0.25 \cdot \sigma_{1d}\sqrt{h}$ 中的 $h$ 应该是 252、365 还是 260？三者给出不同的带宽（差异约 20%）。计划未定义。

### 4.4 Block Bootstrap 是必需的，但现有实现是 iid 重采样

`evaluation.py:236-246` 的 `_bootstrap_ci_lower`：

```python
boot_means = np.array([np.mean(rng.choice(values, size=len(values), replace=True)) for _ in range(n_bootstrap)])
return float(np.quantile(boot_means, 0.025))
```

**iid 重采样对重叠标签是无效的**——30d/90d/180d/365d 的标签高度自相关，iid bootstrap 会严重低估置信区间宽度。PLAN.md:171 提到「Block Bootstrap 置信区间」，但**没有说要修 `_bootstrap_ci_lower`**，也没有规定 block length（应 ≥ 最大标签重叠长度，即 h）。而 `promotion.py:118` 要求 `delta_net_utility_ci_lower >= 0`——用 iid bootstrap 得到的 CI 下界是虚高的，会让不该晋级的模型通过。

### 4.5 ECE 目标 `≤ 0.06` 在小样本下不可达，且未条件于样本量

PLAN.md:173 设定「目标样本外 $\text{BSS} > 0$，$\text{ECE} \le 0.06$」。ECE 是**向上偏倚**的统计量：即使模型完美校准，$M=10$ 分箱下每个 bin 的 $|\text{acc}-\text{conf}|$ 期望约为 $\sqrt{p(1-p)/n_m}$。对 30 个测试样本（`walk_forward_folds` 的默认 `n_splits=3, test_size=10`），完美校准的模型 ECE 也在 0.10–0.15。

**意见**：ECE 必须带 bootstrap 置信区间报告，且目标值必须条件于样本量（或改用自适应分箱 / 归一化 ECE）。当前写法会诱导实现者「调到 0.06 为止」——这是对验证集的过拟合。

### 4.6 `walk_forward_folds` 的默认参数对长周期完全不适用

`evaluation.py:89-96`：`n_splits: int = 3, test_size: int = 10`。对 365d head，3 折 × 10 样本 = 30 个测试样本，且这些样本彼此重叠 97%。计划未按期限指定 `n_splits` / `test_size`。

**意见**：必须按期限显式规定折数与测试集大小，并说明测试集的**非重叠**样本数。

### 4.7 Purge/Embargo 的现状描述需要修正

计划说「严禁随机切分或无隔离滚动」（PLAN.md:10），暗示现状是「无隔离」。核验结果：

- `purge_horizon="0D"` **并未完全禁用 purge**：`purgedcv/_purge.py:74-79` 的语义是「训练行标签区间与测试行标签区间重叠即剔除」，horizon=0 时仍会剔除**真实重叠**的标签，只是没有对称安全边距。
- `embargo="0D"` **是真正被禁用**：`purgedcv/_embargo.py:70-71` 的 `if embargo == pd.Timedelta(0): return np.asarray(train_idx)` 是恒等映射。
- **更严重的问题**：`evaluation.py:167-176` 的审计标志是**与参数无关的自我认证**：

```python
walk_forward_train_before_test=True,
overlap_purged=True,
embargo_applied=True,
vintage_data_enforced=True,
block_length_covers_max_overlap=True,
```

`evaluate_samples` **根本不接收 folds**，也没有任何校验。这五个 `True` 在默认 `0D/0D` 下是**虚假声明**，且会一路喂给 `PromotionEvidenceMetrics`（`schemas/asset_research.py:515-519`）与 `promotion.py:100-115` 的 T2 闸门。函数 docstring（`:139-141`）说「This function deliberately reports an audit flag rather than silently replacing that proof」——但代码做的正是「静默替换」。

**意见**：这是 WP10 的**头号必修项**。必须让 `evaluate_samples` 接收 folds 并**实际验证**这些标志（或删除这些字段并要求调用方提供独立证明），否则整个 T2 闸门是空的。

### 4.8 Venn-Abers 是二分类方法，计划未说明三分类如何处理

PLAN.md:95 与 :173 提到「多分类温度缩放 / Isotonic / Venn-Abers 概率校准器」。Venn-Abers 原生是**二分类**方法，三分类需要 one-vs-rest 归约或专门的多分类变体，且归约后的概率需重新归一（会破坏 Venn-Abers 的保证）。

**意见**：明确每个期限、每个类别数使用哪种校准器，并规定**校准集最小样本量**（Isotonic 通常需要每类 1000+ 样本；在 365d 的 N_eff=2 下 Isotonic 会灾难性过拟合，必须回退到温度缩放或直接使用先验）。

### 4.9 CQR 的可交换性假设与覆盖率目标在长周期不可达

PLAN.md:174 要求「使 `[P10, P90]` 经验覆盖率稳定逼近目标 80%」。两点问题：

1. **CQR 的覆盖率保证依赖可交换性（exchangeability）**，金融时间序列不满足。计划描述的「利用最近历史成熟残差动态修正」实际上是 **Adaptive Conformal Inference (ACI)**，是处理非可交换数据的正确工具，但计划没有点名，也没有说明它放弃了理论保证、改用经验覆盖率追踪。
2. **在 N_eff = 2（365d）下，「经验覆盖率 80%」的估计方差是巨大的**（2 个样本的覆盖率只能取 0/0.5/1）。计划必须规定「成熟样本数不足时不发布覆盖率声明」。

### 4.10 池化训练的幸存者偏差与上市日期处理未提

PLAN.md:171 要求「同产品族跨币种联合池化训练」。这引入两个未处理的问题：

1. **幸存者偏差**：要求「≥1500 天历史」会系统性排除 2022 年后上市的币种，而这些币种恰恰是当前市场的主要组成。训练集因此偏向「活下来的老币」。
2. **上市/创世日期**：`AGENTS.md` 明确要求「Keep independently evidenced listing/inception dates separate from the earliest row currently returned by a source」并「Record unknown boundaries and source-retention limits explicitly」。池化训练必须按上市日期做样本可用性门控（某币在 t 时刻的特征必须只用 t 之前已存在的数据），否则会产生跨币种的前视偏差。

### 4.11 隐含波动率与已实现波动率混用会系统性放宽扇形图

PLAN.md:147 建议「若标的为 BTC/ETH，可选接入公开期权隐含波动率指数（DVOL …），作为前瞻波动率锥的锚点」。隐含波动率包含风险溢价，**不是已实现波动率的无偏预测**（历史上 IV 系统性高于后续 RV）。把它直接当作 $\hat{\sigma}_{t,h}$ 会让价格扇形系统性偏宽，而计划的 CQR 校准只能在有限样本上修正这个偏差。

**意见**：若使用 IV，必须作为**独立特征**进入波动率模型（并做 IV−RV 溢价项建模），而不是直接替换 $\hat{\sigma}$。同时 `expected_volatility_annualized` 字段（PLAN.md:38）混合了「隐含」与「条件预测」两个语义，应拆分为两个字段。

### 4.12 年化约定未统一

`expected_volatility_annualized` 对 crypto 应按 $\sqrt{365}$、对股票按 $\sqrt{252}$、对 FX 按 $\sqrt{260}$ 年化。计划未规定，且 §2 的期限表本身就混用了三种口径（见 §4.3）。

### 4.13 多重检验控制缺少试验台账

计划要求「多重比较控制」（PLAN.md 隐含于 §6）且 `promotion.py:110` 要求 `multiple_comparisons_controlled=True`。但：

- `evaluation.py:190` 的 `all_attempts_manifest_hash=sha256(b"evaluation-attempts-pending").hexdigest()` 是**常量占位符**。
- `evaluation.py:199-222` 的 `deflated_sharpe` 要求「exactly one Sharpe value for every countable trial」，但**没有任何代码维护试验台账**。
- 本迭代的试验空间是 6 期限 × 7 资产 × N 标的 × 2 模型族 × 3 校准器 —— 极易产生数据挖掘。

**意见**：必须先建立试验台账（每次尝试记录 `head_spec_hash` + 超参 + 结果），再谈多重检验控制。

### 4.14 超参选择与评估共用同一套 walk-forward 折会造成泄漏

计划用 Purged Walk-Forward 做评估，但**没有说明超参如何选择**。若在同一套折上调 `max_depth` / 学习率 / 特征集，评估结果就是乐观偏倚的。必须使用嵌套 CV（内层折调参）或声明一组**事先固定**的超参并在模型卡中记录。

### 4.15 保序投影应作用于标准化收益而非价格

PLAN.md:165 说「在输出层施加保序回归投影（Isotonic Projection）确保同一期限内 $P_{10} \le \dots \le P_{90}$ 恒成立」。若对**价格**做保序回归，结果可能落在原分位数的凸包之外（保序回归是 L2 投影，会把交叉的分位数拉到中间值，可能改变边际覆盖）。更干净的做法是对标准化收益 $\hat{z}^{(q)}$ 做保序投影，再通过单调的 $\exp(\cdot)$ 映射到价格。

### 4.16 时间平移篡改测试需要确定性保证

PLAN.md:190 要求「篡改 `cutoff_at` 之后的 K 线、资金费率或链上数据，当前预测哈希与概率输出必须 **0 变化**」。这要求**逐位可复现**，但计划未提：

- 固定随机种子 + 单线程 BLAS；
- LightGBM 的 `deterministic=true` / `force_col_wise=true`；
- Block Bootstrap 的固定种子；
- **注意**：`head_spec_hash` 含 `training_cutoff_at = snapshot.cutoff_at`，所以测试必须篡改 cutoff **之后的数据**而非 cutoff 本身，否则 hash 变化是预期行为。
- **跨币种泄漏**也应测试：篡改币种 A 的 post-cutoff 数据，币种 B 的预测必须 0 变化（池化训练下这是真实风险）。

### 4.17 归一性容差不一致

`evaluation.py:42` 用 `atol=1e-4`；PLAN.md:35 与 §6.2 要求 `≤ 1e-6`。需要统一（建议 `1e-6`，并对 Decimal/float 精度做说明）。

### 4.18 「击败基准」的统计显著性未定义

PLAN.md:176 说「必须同时击败两个零假设基准才允许标记为具备统计显著技能（Skillful）」。但只要求点估计胜出（BSS > 0），**没有要求 BSS 的置信区间下界 > 0**。对 N_eff = 6（180d）的情况，BSS 点估计 > 0 几乎必然出现（噪声），这是「显著性」一词的误用。

**意见**：`Skillful` 标记必须基于 BSS 的 block-bootstrap 置信区间下界 > 0，且对多期限做多重检验校正。

---

## 5. 分资产语义适用性评审

计划 §2 对七类资产统一输出「价格分位数扇形图」。这在多数资产上是错的。

| 资产 | 价格分位数的语义问题 | 建议 |
|---|---|---|
| **债券 / 转债** | 债券的定价变量是**收益率**与**久期/凸性**，不是价格。价格分位数在低波动债券上会退化为一条线（因为 $\tau_h$ 由成本主导，$\sigma$ 极小），用户看不出任何风险信息。且「价格」有 clean/dirty 之分（`BondResearchDetails.price_basis: Literal["EXECUTABLE","OFFICIAL_VALUATION","INDICATIVE"]`，`schemas/asset_research.py:565`）。 | 主输出应为 **YTM 分位数 + 曲线平移/陡峭化情景**；价格仅作辅助。 |
| **期权** | 期权合约价格随到期**必然衰减到 0**（时间价值）。EXPIRY_CAPPED 冻结在到期日，意味着 180d/365d 对多数期权合约会是 EXPIRY_CAPPED。价格扇形对期权几乎无意义。 | 主输出应为 **标的分位数 + IV 曲面情景 + Greeks 敞口**；合约价格仅在到期前有效。 |
| **期货** | 具体合约价格不跨展期连续。计划提到 `futures.roll_aware_pnl`（PLAN.md:29）但**没有定义**。主力连续 vs 具体合约是两种不同语义。 | 必须定义 `roll_aware_pnl`；明确「合约级」与「品种级」两套视图；披露 180d/365d 对多数合约会 EXPIRY_CAPPED。 |
| **基金 / ETF** | 净值（NAV）与场内价格（market price）是两个不同变量，折溢价是第三个。计划的 `price_quantiles` 未指明是哪个。 | 必须区分 `nav_quantiles` 与 `market_price_quantiles`，并输出折溢价分位数。 |
| **外汇** | 相对合理，但需要 `price_convention`（当前缺失，见 §2.7）以明确是直接标价还是间接标价；否则 P10/P90 的方向含义相反。 | 先修 `fx.price_convention`，再谈分位数。 |
| **数字货币** | 语义最匹配。但需注意 USDT 计价 vs USD 计价的差异（稳定币脱锚风险）。 | 明确计价货币，并披露 `depeg_bps`。 |
| **股票** | 语义匹配。但需处理**复权口径**（前复权/后复权/不复权）与**停牌**——`AGENTS.md` 要求「Preserve source business dates, observation times, adjustment bases」。 | 明确复权口径并写入模型卡。 |

**总体意见**：PLAN.md:19 声称「保证用户在查看数字货币、股票、期货、外汇、债券、基金、期权研报时拥有一致的时间尺度直觉」。**一致的 UI 不等于一致的语义**。把债券的收益率风险、期权的 IV 风险、期货的展期风险都塞进「价格扇形图」会让用户误以为它们可比。建议改为「统一的 6 期限时间轴 + 资产专属的目标变量」，而不是「统一的价格分位数」。

---

## 6. 合规与治理评审

| # | 问题 | 证据 |
|---|---|---|
| 6.1 | **合规闸门放宽由 UX 动机驱动**（B6）。「避免整个研报退化为空白占位符」不是合规理由。 | PLAN.md:12 |
| 6.2 | **词汇过滤不是合规手段**。禁止 `BUY/SELL/OPEN` 不改变「向境内用户提供数字货币方向性概率」的行为属性。 | PLAN.md:12 |
| 6.3 | **`_safe_avoid` / `_research_only` 是 fail-closed 核心**，绕过需法务签署。计划未提任何合规评审环节。 | `decision.py:24-68, 177-200` |
| 6.4 | **新数据源的许可审查完全缺失**。计划要接入 Binance / Coinbase / 链上供应商 / `STOCK_PROFIT_FORECAST_EM` / THS，但未提 ToS 与许可审查。仓库有 17KB 的 `LICENSE-REVIEW.md` 与 `config/asset_research_approved_manifest.json` 的 `license_status` / `allowed_uses` / `jurisdictions` 治理模型。 | `LICENSE-REVIEW.md`、`config/asset_research_approved_manifest.json` |
| 6.5 | **`execution_disabled=true` 保持不变是好的** ✅，但计划未说明 6 期限概率的**披露等级**（研究态 vs 晋级态）与 `actionability` 的映射。 | PLAN.md:12 |
| 6.6 | **`AssetModelRegistry` 无写入者**（B2）意味着治理链路当前是断的。计划在断链上建「模型卡闭环」。 | `model_governance.py` 只读 |

---

## 7. 工程与门禁评审

### 7.1 计划列出的门禁命令核验

| 命令 | 存在 | 备注 |
|---|---|---|
| `scripts/ci/check-generated-artifacts.sh` | ✅ | 内部硬编码 `python3`（非 TODO.md 的 `/opt/homebrew/bin/python3.12`），环境不一致会失败 |
| `scripts/ci/check_doc_links.py` | ✅ | 无参数，扫**全仓** `*.md` |
| `scripts/ci/check_deps_sync.py` | ✅ | 要求 lock 精确 pin + requirements.txt 与 pyproject key 集合一致 |
| `scripts/ci/large_file_ratchet.py` | ✅ | `NEW_FILE_LINE_LIMIT = 1000`（计划写 600） |
| `scripts/ci/check_frontend_icon_a11y.py` | ✅ | 每个 `<el-icon>` 必须有 `aria-hidden` / `aria-label` |
| `check_i18n_coverage.py --check-parity` | ✅ | **只比 zh-CN / en-US**（实测 exit 0，4931 键一致） |
| `check_i18n_coverage.py --strict --cjk-only` | ✅ | 实测 exit 0，0 violations |
| `ruff check app tests && mypy app && pytest -m "not e2e"` | ✅ | 见下 |
| `npm run typecheck / lint / test -- --run / build` | ✅ | 全部有效 |

### 7.2 计划未提及但会命中的门禁（按风险排序）

| # | 门禁 | 触发点 |
|---|---|---|
| 1 | `check_orm_schema_drift.py`（`ci.yml:125`） | 任何 `models/asset_research.py` 改动必须配 Alembic 迁移 |
| 2 | `check_migration_safety.py --strict`（`ci.yml:134`） | `add_column(nullable=False)` 无 `server_default` / `drop_column` / `drop_table` → exit 1，除非 `# alembic-safety-ack:`；且每个迁移前 20 行必须有 `# alembic-meta: estimated_rows=<N>; lock_kind=<short\|long>` |
| 3 | `large_file_ratchet.py`（`ci.yml:435`） | 见 B3，4 个文件零余量 |
| 4 | `mypy_ratchet.py`（`ci.yml:431`） | `mypy_app_baseline.json` 的 `baseline_errors: 0`，且 mypy 版本必须精确匹配 `1.20.2`。**新增代码必须 0 error**。注意 `app.schemas.*` 在 strict scope（`ci.yml:466`），新增的 `HorizonForecastPoint` 必须完整类型注解；`app.services.asset_research.*` 不在 strict 列表，只受全局 `check_untyped_defs` |
| 5 | `check_complexity_budget.py`（`ci.yml:695`） | 基线 `max_cc: 91, count_cc_ge_50: 31`；WP05 的 DAG 编排函数（多波次 gather + 多级降级）极易产生 CC ≥ 50 |
| 6 | `check_deps_sync.py` + `check_lockfile_sync.py` + `check_prod_lock_singleton.py` | 新增 lightgbm/mapie/arch 需同步 4 个文件 |
| 7 | `check_api_compat.py`（`ci.yml:326`） | 只报 REMOVED → **新增 `term_forecasts` 字段安全** ✅；但改名/删除现有字段（如把 `horizon_code: str` 改成 `horizon_codes: list[str]`）会 exit 1 |
| 8 | `check_alembic_heads.py`（`ci.yml:105`） | 当前单 head 为 `20261106_akshare_run_coordinator_claims`（88 个 revision） |
| 9 | `ruff format --check .`（`ci.yml:411`）+ `ruff check . --select I`（`:415`） | TODO.md **未提及**；ruff 固定 `0.16.2`，格式必须逐字节一致 |
| 10 | `pytest --cov=app --cov-fail-under=70`（`:685`）+ `diff-cover --fail-under=60`（`:731`） | 新 ML 代码需 ≥60% 增量覆盖 |
| 11 | **`pytest.ini` `timeout = 60`（`timeout_method = signal`）** | **每个测试 60s 硬上限**——WP09/WP10 的 GBDT 训练 + Purged Walk-Forward + Block Bootstrap 测试必须 < 60s，必须设计小样本 fixture 或标记 slow |
| 12 | `bandit_gate.sh`（`:778`）+ gitleaks（`:835-902`） | 新增交易所端点与 API key 处理需过扫描 |

### 7.3 6 倍数据量冲击未评估

- `AssetSignalPrediction` 是**单期限**（`models:757-758`），`prediction_key` 含 `horizon_code`（`orchestrator.py:2255, 2364`）→ 6 期限 = **6 条 prediction**。
- `outcome_scheduler.py:96-141` 的租约在 prediction 级，`_run_claim`（`:181-208`）每次 `limit=1`，且 `orchestrator.py:1646-1649` **每次 claim 都重新采集一次源快照**。
- `ASSET_RESEARCH_OUTCOME_EVALUATOR_POLL_SECONDS` 默认 300、`MAX_BATCH` 默认 100（`settings/asset_research.py:145-164`）。

**结论：provider 调用量与 DB 行数都是 6×，计划未给容量评估。** 结合 WP08 的 crypto 采集（1500 天 1d + 180 天 1h/4h + orderbook + funding + 链上），单次 collect 的成本会非常高。

**正面发现**：`retention.py:61-77` 的 `_RETENTION_MODELS` 是**只读 dry-run**（`:91` "Builds bounded lifecycle dry-runs without deleting or mutating any fact"），且 `RetentionMixin.retention_expires_at` 在 asset_research 的所有写入路径中**从未赋值** → 6× 行数只放大扫描成本，无删除压力。这是好消息，但也意味着**没有数据生命周期治理**。

---

## 8. 计划完全缺失的项（18 项）

1. **日历与期限可解析性治理**（B1）——6 期限的前置条件、不可解析时的用户可见语义。
2. **发布路径设计**（B2）——`term_forecasts` 与 `apply_publication_gate` 的关系；「研究态概率披露」是否是新概念。
3. **零余量文件的模块化拆解**（B3）——P0 的硬前置。
4. **`citation_verifier` 重写**（B4）——外部锚定 + 数值绑定校验。
5. **资产收益标签打分器**（B5）——与现有方向执行打分器并存。
6. **`head_spec_hash` 版本化与历史迁移**（B7）。
7. **N_eff 硬门槛**（B8）——不只是披露。
8. **依赖治理流程**（B9）——4 文件同步 + numpy 1.x 约束。
9. **链上 / 解锁 / 期权数据供应商、预算、ToS 与许可审查**（§3 WP08）。
10. **完整历史回补**（与 `AGENTS.md` 的 Historical Data Recovery 要求冲突）——「1500 天」是滚动窗口。
11. **`market_regime` 分类器**——`promotion.py:98` 要求 `market_regime_count >= 3`，但 `EvaluationSample.market_regime` 默认 `"UNKNOWN"`，计划未定义 regime 分类。
12. **`net_utility` 在长周期与非方向预测上的定义**——`promotion.py:118` 要求 `mean_net_utility > 0` 且 `delta_net_utility_ci_lower >= 0`，但 `execution_disabled=true` 下 net utility 是假想的；365d 的「单次预测净效用」语义不明。
13. **试验台账与多重检验控制**（§4.13）。
14. **超参选择策略**（§4.14）——嵌套 CV 或事先固定。
15. **确定性/可复现性保证**（§4.16）——种子、单线程 BLAS、LightGBM deterministic。
16. **容量与成本评估**（§7.3）——6× provider 调用、6× DB 行数、单次 collect 的延迟与带宽。
17. **特性开关与回滚**——`term_forecasts` 是公开 API 变更，前端需处理缺失；6 期限是渐进上线还是一次切换。
18. **工作量估算与最小可交付切片**——18 项任务覆盖「新 ML 基础设施 + 7 类资产插件 + DAG 智能体引擎 + 4 个前端面板 + 7 语种 i18n + 数字货币数据平台」，无估算、无人力、无最小可交付定义。

---

## 9. 建议

### 9.1 立即（阻断项处置）

1. **新增 `IT209-00`：零余量文件拆解**。目标：`schemas/asset_research.py`、`providers/akshare.py`、`AssetAnalysisPage.vue`、`stock_analysis/pipeline.py` 各自拆出独立子模块，为 P0 腾出余量。这是 P0 的硬前置。
2. **新增 `IT209-00b`：日历与期限可解析性治理**。产出：6 期限可解析性矩阵（资产 × 期限 × 数据源）、不可解析时的 fail-closed 语义、日历供给缺口清单（含 FX/期权的 `calendar` 缺失与 `calendar_id` 不匹配）。
3. **把 WP10 的「头号必修项」提前**：`evaluate_samples` 的五个自我认证 `True` 必须改为实际验证或删除（§4.7）。这是一条**当前会污染 T2 闸门**的既有缺陷，优先级高于新增建模。
4. **把 B2 的三个问题作为设计决策提交**，不要在实施中隐式回答。

### 9.2 结构调整建议

**建议把迭代209 拆成三个迭代**：

| 迭代 | 范围 | 理由 |
|---|---|---|
| **209** | 仅 P0（契约收口 + 拆解 + 统计修复 + 前端修复），并把 §4.7 的自我认证修复纳入 | 这些是**真实存在、可验证、用户可感知**的缺陷。P0 修完后，多资产研报从「100% REJECTED / 空白占位」变成「能出确定性结构化研报」。 |
| **210** | 发布路径设计 + 日历治理 + 1d/7d/30d 三期限底座 + 单一资产（建议期货或股票）验证 | 先在一个资产上把「概率 → 打分 → 校准 → 模型卡」的全链路跑通，再横向铺开。当前计划是 7 类资产同时铺，风险极高。 |
| **211+** | 90d/180d/365d + 池化 + 数字货币专项 + 多智能体 DAG | 长周期依赖 210 的基础设施与 N_eff 门槛；数字货币专项依赖 210 的发布路径与合规决策。 |

**理由**：当前计划的 P1/P2 建立在三个未验证的前提上（期限可解析、概率可发布、样本量足够）。这三个前提任何一个不成立，P1/P2 的全部工作都会白费。分拆后每个迭代都有独立可验证的价值。

### 9.3 统计交付的诚实边界（建议写入 PLAN）

- **1d / 7d / 30d**：主交付，可给出校准概率 + 价格扇形，N_eff 充足（1500 天 → 1498 / 212 / 48 个非重叠 OOS 样本）。
- **90d**：条件交付。N_eff ≈ 14，需池化 + 宽置信区间，且必须报告 BSS 的 bootstrap CI。
- **180d**：研究态。N_eff ≈ 6（单币种），仅在池化后 N_eff 达标时给出概率，否则退化为情景区间。
- **365d**：**建议只出情景区间，不出概率**。N_eff ≈ 2（单币种）；池化后有效独立样本上界为「币种数 × 周期数」，且受幸存者偏差限制。同时 T2 晋级需要 425 天墙钟影子。

**把 365d 从「概率预测」降级为「情景参考」不是能力不足，而是统计诚实。** 这也符合计划自己在 §WP10 第 3 点写下的原则：「若长周期在特定币种上未能显著击败基准，模型如实输出接近先验的宽区间与温和概率，并在研报中明确标注『长周期统计显著性受限，以情景区间参考为主』」——建议把这条原则从「例外情况」升级为「365d 的默认行为」。

### 9.4 合规建议

- 把「受限辖区客观分布视图」从 IT209-16 中**剥离为独立的合规决策项**，需要法务签署。
- 若确定可行，设计独立的 gate 语义（如 `actionability="RESEARCH_DISTRIBUTION_ONLY"`），与 `_safe_avoid` 并存而非修改它；保留 fail-closed 默认路径。
- 所有新数据源（Binance / Coinbase / 链上供应商 / THS / EM 盈利预测）必须先过 `LICENSE-REVIEW.md` 流程与 `config/asset_research_approved_manifest.json` 的 `license_status` / `allowed_uses` / `jurisdictions` 治理。

### 9.5 计划文档的具体修正清单

| 位置 | 修正 |
|---|---|
| PLAN.md:18 vs :93 | 统一 `HorizonTermMapper` 位置（建议 `forecasting/horizon_mapper.py`） |
| PLAN.md:20-27 | 删除固定 session 数表，改为「自然日目标 + 源日历解析 + 实际跨度披露」；修正 252T → 按实际市场口径 |
| PLAN.md:22-27 | 明确 $\tau_h$ 中 $h$ 的单位（自然日 vs 交易日） |
| PLAN.md:33-36 | 明确 `up_probability`（净）与 `directional_up_probability`（毛）冲突时的展示规则 |
| PLAN.md:54 | 删除「与 `asset_quality_checks.py` 对齐」（该模块不读 capability） |
| PLAN.md:54 | 「费率结构」→「`fee_schedule` 键 + `expense_ratio` 合成」 |
| PLAN.md:56 | 「Provider 返回后覆写」→「Provider 内部覆写」；「微秒级」→「网络耗时」；补充 FX `observed_at = cutoff` 的 PIT 缺陷 |
| PLAN.md:82 | `check_cost_budget` 是首次接入而非替换硬编码 |
| PLAN.md:98 | 删除「新增迁移支持分期限 outcome」（`AssetSignalOutcome` 已支持）；改为 prediction 侧与 `head_spec_hash` |
| PLAN.md:130 | 「ja-JP 通过门禁」→「ja-JP 不受门禁校验，实际有 7 个 locale」 |
| PLAN.md:171 | 修正 N_eff 表述：365d OOS 非重叠样本为 2（不是 4~8）；增加 N_eff 硬门槛 |
| PLAN.md:176 | 「统计显著技能」必须基于 BSS 的 bootstrap CI 下界 > 0 |
| PLAN.md:187 | 600 行 → 1000 行；并说明 4 个零余量文件的拆解前置 |
| PLAN.md:190 | 时间平移测试需补充确定性保证与跨币种泄漏测试 |
| TODO.md | 新增 `IT209-00`（拆解）、`IT209-00b`（日历治理）；补充 `ruff format --check` 与 `ruff check --select I`；修正 `check-generated-artifacts.sh` 的 python 解释器差异 |

---

## 附录 A：关键证据索引

### A.1 实测命令与结果

| 项 | 结果 |
|---|---|
| 新浪交易日历覆盖 | 8796 个日期，1990-12-19 ~ **2026-12-31**；2026-12-07 之后仅 **18** 个未来 session |
| SSE 年交易日数 | 2019–2026 分别为 244/243/243/242/242/242/243/**242** |
| `decision_policy.py` 概率和 | 恒等式 `sum = 1 + 2·min(buy,sell)` 在 20301 个网格点全部成立；范围 **1.043763 ~ 2.0035**；**永远严格 > 1** |
| FLAT 类先验占比 | $\tau_h = 0.25\sigma_{1d}\sqrt{h}$ 下六个期限均为 **0.1974**（正态假设） |
| N_eff（1500 天 + purge） | 1d 1498 / 7d 212 / 30d 48 / 90d 14 / 180d **6** / 365d **2** |
| T2 晋级最小墙钟影子 | 180d 需 240 天；365d 需 **425 天** |
| 大文件余量 | `schemas` 0 / `akshare.py` 0 / `AssetAnalysisPage.vue` 0 / `pipeline.py` 0 / `orchestrator.py` 18 / `models` 22 / `StockAnalysisPage.vue` 9 / `rag_service.py` 0 |
| i18n 门禁 | `--strict --cjk-only` exit 0（0 violations）；`--check-parity` exit 0（zh/en 各 4931 键一致）；**ja-JP 不在 `LOCALE_FILES`** |
| `evaluation.py` 生产调用者 | **0**（仅 2 个测试文件导入） |
| `AssetModelRegistry` 写入者 | **0**（`model_governance.py` 全为 `select` / `get`） |
| `AssetModelRegistry.metrics_json` 生产者 | **0** |
| `citation_verifier` 数值校验 | **0 行** |
| `check_cost_budget` 生产调用者 | **0** |

### A.2 核心代码位置

| 主题 | 位置 |
|---|---|
| 日历冻结契约 | `services/asset_research/calendar.py:1-7, 29-101, 124` |
| 未来 session 过滤 | `services/asset_research/providers/akshare.py:331-357` |
| FX / 期权无 calendar | `providers/akshare.py:995-998, 1113-1115` |
| capability 静态字典 | `plugins/base.py:586-595` |
| capability 拒绝 | `plugins/base.py:95-103, 115-136` |
| reason code 掩盖 | `plugins/base.py:649-657` |
| 硬编码伪概率（13 处） | `plugins/base.py:470, 488, 490, 492, 510, 512, 514, 528, 530, 532, 535, 538, 541` |
| `head_spec_hash` 不含 horizon | `plugins/base.py:547, 550-566` |
| 假 artifact hash | `plugins/base.py:543-546`（`sha256(probability_model_version)` 字符串哈希） |
| 发布闸门清空概率 | `services/asset_research/decision.py:24-43, 46-68, 177-200` |
| 合规辖区限制 | `services/asset_research/compliance.py:41-53`；`settings/asset_research.py:60-70` |
| `_is_promoted` | `services/asset_research/orchestrator.py:2480-2529` |
| T2 闸门 | `services/asset_research/promotion.py:69-148` |
| ECE 公式错误 | `services/asset_research/evaluation.py:249-267` |
| 自我认证审计标志 | `services/asset_research/evaluation.py:167-176` |
| 常量 manifest hash | `services/asset_research/evaluation.py:190` |
| iid bootstrap | `services/asset_research/evaluation.py:236-246` |
| 单类 baseline Brier | `services/asset_research/evaluation.py:231-233` |
| `walk_forward_folds` 默认参数 | `services/asset_research/evaluation.py:89-96` |
| outcome head 查找（`next` 取首个） | `services/asset_research/outcomes.py:320-329` |
| 方向执行打分 / NEUTRAL 不可达 | `services/asset_research/outcomes.py:348-354, 378-420` |
| `cost_snapshot` 缺失 | `services/asset_research/outcomes.py:409-414, 485-490` |
| `citation_verifier` 自指循环 | `services/asset_research/citation_verifier.py:70-98, 101-113` |
| 键名黑名单 | `services/asset_research/citation_verifier.py:16-23` |
| 报告占位模板 | `services/asset_research/reports.py:168-188` |
| 无 stock outline | `services/asset_research/reports.py:19-110, 113-118` |
| LLM 单次调用 + 静默丢弃 section | `services/asset_research/llm_report_generator.py:42, 60-64, 84-89, 123-134` |
| 预算单次粒度 / 日月共用参数 | `services/asset_research/llm_guardrails.py:49-66` |
| 股票双 Sigmoid | `services/stock_signal/decision_policy.py:99-101` |
| 股票 13 阶段全串行 | `services/stock_analysis/analysis_engine.py:37-125, 183-209` |
| 股票二值评分 | `services/stock_analysis/pipeline.py:1026-1029` |
| stock 资产类型排除 | `services/asset_research/types.py:18`；`schemas/asset_research.py:21`；`registry.py:6-56` |
| legacy stock 只读决策 | `services/asset_research/stock_compat.py:1-7, 27-32, 129` |
| crypto 单 ticker / 虚假能力 | `providers/akshare.py:1169-1225, 1250-1257` |
| crypto 质量门 | `plugins/asset_quality_checks.py:476-495` |
| FX `quote_row` NameError | `providers/akshare.py:959-964, 986-987` |
| FX `observed_at = cutoff` | `providers/akshare.py:1040` |
| 大文件棘轮 | `scripts/ci/large_file_ratchet.py:26, 62-83`；`scripts/ci/large_file_baseline.json` |
| 基线刷新守卫 | `scripts/ci/baseline_update_guard.py:26-47` |
| 迁移安全 strict | `scripts/ci/check_migration_safety.py:41-44, 207-210` |
| numpy 1.x 约束 | `src/backend/pyproject.toml:72-75` |
| i18n locale 范围 | `scripts/dev/check_i18n_coverage.py:34-37, 345-363` |
| 7 个 locale 注册 | `src/frontend/src/i18n/registry.ts:50-58` |

### A.3 计划诊断的核验汇总

| 计划断言 | 核验结论 |
|---|---|
| capability 枚举不匹配导致 100% 硬拒绝 | ✅ CONFIRMED（fund/fx/option/crypto 全部不匹配；bond/futures 匹配；静态字典无法配置绕过） |
| 期货仅 CFFEX | ✅ CONFIRMED（`akshare.py:405, 420, 426, 367-376, 32-38`） |
| `sa` 纯碱按股票处理 | ✅ CONFIRMED（`config/ai_research_profiles.yaml:404-408, 433, 456-457`；「按股票资产处理」全文仅 1 次） |
| PIT `observed_at` 自锁 | ⚠️ PARTLY（机制成立；「返回后覆写」与「微秒级」不准；只有 option/crypto 必然自锁；FX 是另一类更严重的 PIT 缺陷） |
| `cost_snapshot` 缺失 → 100% UNSCORABLE | ⚠️ PARTLY（无任何 provider 产出 `cost_snapshot`，生产恒为 `{}`；但当前先命中 `OUTCOME_NOT_ACTIONABLE`，修好 capability 后才会出现该 code） |
| ECE 公式错误 | ✅ CONFIRMED（三重错误） |
| 股票双 Sigmoid 和 > 1 | ✅ CONFIRMED 且更严重（恒等式保证恒 > 1，最坏 2.0035） |
| 硬编码 `0.58/0.18/0.24` | ✅ CONFIRMED（`plugins/base.py` 共 13 处三档查表） |
| `fundamental_score=60.0 / news_score=0.0` | ⚠️ PARTLY（实为「有记录就 60，没有就 0」的二值存在性标志，但实质成立：与内容无关） |
| `orchestrator` 未调用 LLM 研报 | ✅ CONFIRMED（`llm_report_generator` / `llm_provider` 在 `app/` 下零引用；`ASSET_RESEARCH_LLM_REPORT_ENABLED` 默认 False 且无人读取） |
| 10+ 章节重复占位 | ✅ CONFIRMED（bond 12 / fund 13 / futures 12 / option 12 / crypto 10 重复；fx 为 9） |
| `used_tokens=0` 硬编码 | ✅ CONFIRMED（`llm_report_generator.py:61`） |
| 前端 `:model-card="null"` | ✅ CONFIRMED（`AssetAnalysisPage.vue:300`） |
| 前端 `POSITION_CONTEXT_INVALID` | ✅ CONFIRMED（`AssetAnalysisPage.vue:1040-1048` 不带 snapshot id；`orchestrator.py:2862-2873` 抛错；前端测试用 mock 固化了错误流程） |
| 股票 13 阶段全串行、忽略模块裁剪与语种 | ✅ CONFIRMED（`analysis_engine.py:37-125, 183-209`；13 stage 无条件全跑；无 locale） |
| 4 个前端面板缺失 | ✅ CONFIRMED（`components/asset-research/` 仅有 BondPanel / FuturesPanel / ModelCardPanel） |
| `purgedcv` 可用 | ✅ CONFIRMED（`pyproject.toml:39`；`WalkForwardSplit` 签名真实存在） |
| ECharts 可用 | ✅ CONFIRMED（`echarts ^6.1.0`，7 个文件已在用） |
| `AssetSignalOutcome` 需迁移支持多期限 | ❌ WRONG（`models:816-822, 831` 已支持） |
| 600 行门禁 | ❌ WRONG（实际 1000 行） |
| ja-JP 受门禁校验 | ❌ WRONG（门禁只比 zh-CN / en-US） |
| `evaluation.py` 的 ECE 在生产路径上 | ❌ WRONG（无生产调用者） |

---

## 附录 B：本次评审额外发现的既有缺陷（计划未提及）

1. **`providers/akshare.py:959-964` NameError**：FX provider 的 `except` 分支未初始化 `quote_row`，但 `:986-987` 无条件解引用 → 上游异常时抛 `NameError`（未被捕获，任务直接 FAILED）。
2. **`providers/akshare.py:1040` FX PIT 完整性缺陷**：`observed_at = cutoff` 把实时报价打上历史 cutoff 时间戳，且不校验报价日期 ≤ cutoff。
3. **`providers/akshare.py:1132-1154` `_option_quote` 不匹配合约**：遍历 frame 后直接返回第一行，从不校验是否为目标合约（对比 `_quote_row` / `_contract_row` 都做了 symbol 匹配）。
4. **`providers/akshare.py:1250-1257` `_detect_stablecoin_peg` 逻辑错误**：`"USDT" in upper` 优先于 `"BTC" in upper`，`BTC-USDT` 会返回 `"USD"`。
5. **`plugins/base.py:649-657` reason code 语义错位**：capability 不匹配被报成 `OPTION.CHAIN_INCOMPLETE` / `FX.PRICE_CONVENTION_UNKNOWN` / `CRYPTO.VENUE_UNVERIFIED`。
6. **`plugins/base.py:543-546` 假 artifact hash**：`probability_artifact_hash = sha256(probability_model_version)` 是**版本字符串的哈希**，不是模型权重的哈希；`calibration_version = "not-promoted-v2"` 同理。模型治理链路的完整性证明是空的。
7. **`services/asset_research/llm_provider.py` 全部为死代码**（`asset_research_llm_config` / `build_asset_research_llm_call` 无调用方）。
8. **`llm_report_generator.py:123-134` 静默丢弃**：`[ReportSection.model_validate(item) for item in sections if isinstance(item, dict)]` 会静默丢掉非 dict 项；且 `verify_section_citations` 不校验 outline 覆盖 → LLM 返回 1 个 section 也能通过。
9. **`llm_report_generator.py:137-143` 与 `llm_guardrails.py:89-100` 的 fallback 分类重复且不一致**：前者只有 3 个 reason，后者有 5 个；且都基于异常消息子串匹配（`"500"` 作为子串会误判）。
10. **`evaluation.py:41-43` 与 `orchestrator.py:1370-1394` 的概率校验口径不一致**：前者要求和 ≈ 1（`atol=1e-4`），后者只校验单值范围。
11. **`citation_verifier.py:55-59` `invalid_evidence_ids` 是死代码**（输入已保证是 str）。
12. **`services/asset_research/evaluation.py` 缺 3 个 `PromotionEvidenceMetrics` 必填字段**（`evaluation_artifact_hash` / `model_card_hash` / `drift_report_hash`）→ 输出无法通过 T2 校验。
13. **`models/asset_research.py:46` 的 `_ASSET_TYPE_CHECK` 已允许 `'stock'`，但 `types.py:18` / `schemas:21` / `registry.py` 全部排除** → 半成品迁移状态。
14. **`retention.py` 是只读 dry-run，且 `RetentionMixin.retention_expires_at` 在 asset_research 写入路径从未赋值** → 无数据生命周期治理（对 6× 行数是好消息，但不是设计意图）。
15. **`src/backend/ai_for_investor_backend.egg-info/requires.txt` 是陈旧产物**（不含 `purgedcv`，backtrader pin 指向旧 commit）；CI 用 `pip install --no-deps -e .` 绕过，但本地 `pip install -e .` 会用到陈旧元数据。

---

## 附录 C：评审范围声明

- **已阅读**：迭代209 的 `README.md` / `PLAN.md` / `TODO.md`；`src/backend/app/services/asset_research/**`；`src/backend/app/services/stock_signal/**`；`src/backend/app/services/stock_analysis/{analysis_engine,pipeline}.py`；`src/backend/app/schemas/asset_research.py`；`src/backend/app/models/{asset_research,ai_call_log}.py`；`src/backend/app/settings/asset_research.py`；`src/frontend/src/views/investment/{AssetAnalysisPage,StockAnalysisPage}.vue`；`src/frontend/src/components/asset-research/**`；`src/frontend/src/i18n/**`；`config/**`；`scripts/ci/**`；`scripts/dev/check_i18n_coverage.py`；`src/backend/pyproject.toml` 与 lock 文件；相关测试文件；`AGENTS.md`。
- **未阅读**（按要求）：所有其它评审报告（含同目录的 `评审-hy4.md`、`评审-step5.md`）与所有 ACCEPTANCE / 验收报告。
- **未执行**：任何写操作、任何 CI 门禁的 `--update`、任何外部 API 的写调用。仅执行了只读检索、行数统计、概率恒等式数值验证，以及一次对新浪公开交易日历的只读 HTTP GET（用于验证日历覆盖，属公开数据）。
