# 迭代209 需求评审报告（SenseNova 独立评审）

- 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划`（README/PLAN/TODO）
- 评审日期：2026-12-07
- 评审人：商汤小浣熊（SenseNova），独立评审，未阅读其他评审报告
- 评审基线：`dev` @ `fb9ea90af`（依据 README 声明），实际结合当前工作区代码（`src/backend/app/services/asset_research/**`、`src/backend/app/services/stock_analysis/**`、`src/backend/app/services/stock_signal/**`、`src/frontend/src/views/investment/AssetAnalysisPage.vue` 等）核验
- 评审结论：**有条件通过（Conditional Pass）** —— 方向正确、专业度高，但当前形态是「研究蓝图 + 战略级重构」，未达「可执行迭代计划」标准。建议 P0 单独成迭代先行，P1 拆为两次交付，P2 作为独立研究立项。

---

## 1. 评审方法与证据来源

1. 完整通读 README.md（40 行）、PLAN.md（192 行）、TODO.md（78 行）。
2. 对 PLAN 提到的每一处「现存缺陷/断链」逐条在当前代码中检索、比对、确认或否定（详见 §2）。
3. 检查关键文件的当前体量与现状，评估新增工作量与 `large_file_ratchet` 上限的兼容性。
4. 检查现有 `calendar.py`、`evaluation.py`、`decision_policy.py`、`llm_report_generator.py` 的实际实现，判断 PLAN 中"问题—修复"映射是否准确。
5. 检查现有插件覆盖（`crypto/`、`futures/`、`fx/`、`bond/`、`fund/`、`option/`），评估七类资产智能体矩阵的可行性。

> 未做：完整后端测试运行、前端构建；理由是评审范围限定为「迭代计划与相关代码」，不是实现验收。

---

## 2. 「现存断链/缺陷」逐条核验

PLAN 与 TODO 声明了一组必须修复的 P0 缺陷。我对其中最关键的 5 项在当前代码中做了独立核验，结果如下：

| # | PLAN 声明的问题 | 核验位置 | 核验结论 |
|---|---|---|---|
| 1 | `evaluation.py` ECE 计算公式错误 | `src/backend/app/services/asset_research/evaluation.py:249-267` | **确认存在，且比 PLAN 描述更严重**（见 §2.1） |
| 2 | `decision_policy.py` 独立双 Sigmoid 概率不归一 | `decision_policy.py:99-100` | **确认存在**（见 §2.2） |
| 3 | `AssetResearchOrchestrator` 未接入 `llm_report_generator` | 全文 grep `llm_report_generator` / `LLMReportGenerator` / `llm_guardrails` | **确认存在**（见 §2.3） |
| 4 | `llm_report_generator.py` `used_tokens=0` 硬编码预算护栏 | `llm_report_generator.py:61` | **确认存在**（见 §2.4） |
| 5 | `AssetAnalysisPage.vue` `:model-card="null"` | `AssetAnalysisPage.vue:300` | **确认存在**（见 §2.5） |
| 6 | `calendar.py` 现有 `HorizonMaturity` 与新增 `HorizonTermMapper` 关系 | `calendar.py:1-160` | **PLAN 未澄清**（见 §3.1） |

### 2.1 ECE Bug 比声明更严重（建议 P0 高优）

PLAN §WP02 描述为「改为对每个样本的预测主类按置信度落入 M=10 个等宽区间」。我在 `evaluation.py:249-267` 读到的实现有 3 个独立缺陷：

```python
for sample in samples:
    for label, probability in zip(sample.labels, sample.probabilities, strict=True):
        if label == sample.actual_label:
            bins[min(9, int(probability * 10))].append(probability)
errors.append(abs(mean_confidence - mean_accuracy) * len(bin_values) / len(samples))
return float(np.mean(errors)) if errors else 0.0
```

1. **分母口径错误**：`len(bin_values) / len(samples)` 把「样本数」当「样本×标签数」，且只对命中真实类的格子计数——这是 one-vs-rest 的一部分，但 PLAN 描述与代码都不完整。
2. **二次归一化错误**：最后 `np.mean(errors)` 又对 bins 数（最多 10 个非空 bin）求均值，造成权重被二次缩放。正确公式是 `sum(...) / N`。
3. **mean_accuracy = 1.0 恒成立**：因为只对 `label == actual_label` 的格子入桶，桶内 accuracy 必然是 1，`mean_accuracy = float(np.mean([1.0] * len(bin_values)))` 等价于字面常量 `1.0`，整段循环等价于 `abs(mean_confidence - 1.0) * count / N`——这其实退化为「平均置信度缺口」，不是 ECE。

**评审意见**：PLAN 的修复方案只提到「每个样本的预测主类」，但当前实现问题比这更根本——它压根没构造 `acc(B_m)`（因为只把命中真实类的概率入桶），所以任何「改公式」都不足以救，必须重写。建议 WP02 拆出独立单测：构造已知置信度与真实标签的样本集，对照 `scipy` / `sklearn.calibration.calibration_curve` 或手算值断言精确解。**这条比 PLAN 写的更严重，值得单独一个 IT209 任务。**

### 2.2 股票三分类概率不归一 — 确认

`decision_policy.py:99-100` 确认是两个独立 Sigmoid：

```python
buy_probability  = _sigmoid( 2.7 * trend - 2.0 * max(0.0, risk_score - 0.45))
sell_probability = _sigmoid(-2.7 * trend + 2.5 * max(0.0, risk_score - 0.55))
watch_probability = 1.0 - buy_probability - sell_probability   # 由下游推得
```

`_sigmoid` 是有界函数（值域 (0,1)），两者独立计算后，`buy + sell` 可以大于 1，导致 `watch` 为负。PLAN 给出「Softmax / 有序 Logit」两个候选，但**未在 PLAN 中明确选择哪一个**，也未定义 trend / risk_score 的连续映射公式。建议在 PLAN 里直接锁定 Softmax 路径，并附上单测样本（极端 trend / risk_score 组合下仍满足归一性）。

### 2.3 orchestrator 未接入 LLM 报告 — 确认

`grep llm_report_generator src/backend/app/services/asset_research/orchestrator.py` 返回 0 命中。PLAN §WP03 的「正式接入」描述准确。但 PLAN **未说明**：`llm_report_generator.generate_llm_report_sections` 当前只支持 **outline → sections** 的扁平结构，而 WP05 的 4 波次异步 DAG 输出的是**多智能体观点卡片矩阵**（Wave 1 领域 × Wave 2 多空 × Wave 3 情景 × Wave 4 风险终审）。两者数据结构不兼容，需要明确：(a) 沿用 `ReportSection` 扁平 schema 然后由合成层把 DAG 输出折叠，还是 (b) 扩展 schema 支持 agent 视图。**建议 WP05 在动手前先落一份 schema 设计文档**，否则会出现 `llm_report_generator` 重写。

### 2.4 LLM 预算护栏 `used_tokens=0` — 确认

`llm_report_generator.py:61` 确认硬编码 `used_tokens=0`。PLAN §WP03 给出「绑定 AICallLog 日/月真实累计消耗」的方案，方向正确。但**未说明**：`AICallLog` 表是否已有 `asset_type` / `canonical_id` 维度的索引；月度累计是否需要在数据库层加聚合视图，还是用 ORM `func.sum` 跑。建议 WP03 在任务描述里显式加一条：「AICallLog 累计查询需要索引支持，避免每次 LLM 调用前全表扫描」。

### 2.5 前端 `:model-card="null"` — 确认，但描述不完整

`AssetAnalysisPage.vue:300` 确认硬编码 `:model-card="null"`。PLAN §WP03 描述「接入真实模型卡查询接口」是正确的，但 **PLAN 没有指明** `ModelCardPanel.vue` 当前期望的 prop 形态与后端返回是否匹配。从当前 `ModelCardPanel.vue` 路径推断它是为模型治理卡片服务的，而迭代 209 引入「每期限 `calibration_metrics`」后，模型卡的展示面会显著扩张。建议在 WP07 前端任务里显式声明模型卡的新字段集（至少含 6 期限各自的 BSS / ECE / sample_count）。

---

## 3. 架构层面的评审意见（按严重程度降序）

### 3.1 【架构断层】新 `HorizonTermMapper` 与现有 `calendar.py` 的关系未澄清

PLAN §2 引入 `src/backend/app/services/asset_research/calendar.py` 中的 `HorizonTermMapper`，用于「跨资产统一 6 期限日历映射」。但当前工作区**已经存在** `src/backend/app/services/asset_research/calendar.py`，其中已有 `resolve_horizon_maturity` 函数（160 行），其设计哲学是「不依赖 weekday 推断，必须由源冻结的 calendar 数据提供精确 session close」。这与新 `HorizonTermMapper` 的「硬编码日历映射表（1T/5T/21T/63T/126T/252T）」是**两种冲突的设计哲学**：

- 现有：日历必须由源冻结，否则拒绝（fail-closed）。
- 新增：固定映射（1d=1 交易日, 7d=5 交易日, ...），不依赖源数据。

**评审意见**：这两套逻辑**不能共存**。如果 `HorizonTermMapper` 真的按固定表映射，则在缺少源 calendar 数据时它会给出一组精确到期日；但当前 `resolve_horizon_maturity` 在同样场景下会返回 `CALENDAR_COVERAGE_INSUFFICIENT` 并把 outcome 标记 pending。两者输出矛盾会直接破坏 `AssetSignalOutcome` 的可回溯性。**建议 WP04 在编码前必须做一次日历架构决策（ADR）**：要么 `HorizonTermMapper` 仅在源 calendar 缺失时降级（fallback）且明示 `calendar_source="HARDCODED_FALLBACK"`，要么彻底替换现有实现。当前 PLAN 完全没提这件事，是**最大的隐式架构风险**。

### 3.2 【范围蔓延】P0 + P1 + P2 不应在同一迭代交付

从体量看：

- P0 是**修复性质**的：4 个 WP，约 10 个文件改动，1-2 周可完成。
- P1 是**底座性质**的：新增 `forecasting/` 子包（4 个模块）、`stock` 资产插件、4 波次异步 DAG 引擎（≥ 3 个新模块）、7 类资产 × 3-4 个智能体的 Prompt 契约、前端 1 个核心组件 + 4 个资产面板 + 三语词条。粗算新增 3000-5000 行代码，2-3 个月量级。
- P2 是**研究性质**的：构建 CryptoDataCollectorV2（多所、链上、衍生品、代币解锁）、3 尺度异构 Direct Multi-Horizon 模型、Purged/Embargoed Walk-Forward + Venn-Abers + CQR 校准流水线。这接近一份**硕士论文的工作量**，且模型效果存在不可控因素（BSS>0 / ECE≤0.06 的目标不保证达成）。

将三者塞进"迭代 209"会让验收边界模糊：如果 P2 模型未能击败双基准（PLAN §WP10.3 已预设这种可能），整个迭代 209 算完成还是延期？

**评审意见**：

1. **P0 单独成迭代（建议"迭代 209A：断链修复"）**，1-2 周收口，独立验收。
2. **P1 拆两次交付**：
   - P1-a：`HorizonTermMapper` + 6 期限 Schema/迁移 + 波动率锥 + 校准底座（`forecasting/` 包），先打通底座、不接 LLM。
   - P1-b：4 波次 DAG + 7 类智能体 + 前端面板。`AssetMultiAgentEngine` 是独立风险体，不应与底座混在一个交付里。
3. **P2 作为独立"研究立项"**：P2 中的"机构级验证 + 校准 + 基准挑战"存在**实验失败**的可能，不应作为迭代交付的硬门禁。建议以"研究分支 + 模型卡渐进披露"的形式推进，达成什么披露什么，未达成就如实标注 "长周期统计显著性受限"。

### 3.3 【可执行性不足】7 类资产 × 4 智能体矩阵 = 28 个 Prompt，工作量被严重低估

PLAN §WP05 表格列出了 28 个专属智能体（7 资产 × 4 智能体），每个都有详细的因子清单。这是一个**极有价值的领域蓝图**，但**不是可执行的任务拆解**：

- 每个 Prompt 至少需要：system prompt、字段级 evidence_id 规范、输入 schema、输出 schema、对抗测试样本、单测夹具。28 个智能体的最小可行产物是 28 × 4 = 112 个文件/段落。
- TODO 中 `IT209-10` 把这 28 个智能体合并为「1 个原子任务」，违反了 TODO 自身声明的「1 个 IT209-XX 对应 1 次独立测试验证与提交」原则。

**评审意见**：建议至少按资产类别拆为 7 个原子任务（IT209-10.stock、IT209-10.crypto、...），每个资产类别单独过 `citation_verifier` 对抗测试。`IT209-10` 整合在一个提交下无法做增量验收。

### 3.4 【统计口径风险】长周期（180d/365d）的样本量与统计显著性

PLAN §WP10.1 已正确识别「单币种 4 年历史只有 4-8 个独立 365d 周期」，并给出「Cross-Sectional Pooled Training + 单币种权重 ≤ 25%」的方案。这是专业且必要的。但仍有 2 处细节缺失：

1. **池化训练的样本量下限**：假设覆盖 30 个币种，每个 4-8 个独立周期，全池独立样本 = 120-240 个 365d 样本。这在统计上仍非常稀薄。建议 PLAN 明确写出**最小池化样本门槛**（例如 `N_eff < 60` 时直接拒绝训练 365d 模型，标 `INSUFFICIENT_HISTORY`）。
2. **多重假设检验校正**：PLAN 列出 7 类资产 × 6 期限 × (3 类概率 + 5 个分位) = **168 个预测头**。即便每个头单独 BSS>0，整体 false discovery rate 也会显著膨胀。PLAN 只提到 `multiple_comparisons_controlled` 字段，未指定具体方法（Bonferroni / Benjamini-Hochberg / Deflated Sharpe Ratio）。建议 WP10 明确：模型卡披露 BSS 时必须附 BH-FDR 校正后的 q-value，且只有 q<0.1 的期限才允许标"Skillful"。

### 3.5 【合规边界】"辖区合规双视图" 缺少决策依据

PLAN §1.3 提到「默认 `CN` 环境下的外汇与数字货币」切换为「客观概率分布与风险/波动率情景研究视图」。这是一个正确的合规直觉，但**未说明**：

- 辖区判定的来源（IP / 用户资料 / 账户设置）。
- 切换后的措辞边界词表（PLAN 只列举 `BUY/SELL/OPEN`，但实际合规审查通常还禁用 `目标价`、`建议持有`、`强烈推荐` 等）。
- 是否与现有 `compliance.py`（73 行）集成，是否复用现有 `AssetResearchCompliancePolicy`。

**评审意见**：建议 WP05 / WP11 在动工前先与合规基线文件对齐（`compliance.py` + `citation_verifier.py` + `redaction.py`），列出**完整的禁用词表**和**判定决策树**。否则前端和后端各自实现一套合规判定，会出现不一致。

### 3.6 【性能与成本】4 波次 DAG 的并发 LLM 调用成本未估算

4 波次 DAG 在深度模式下：
- Wave 1：7 资产 × 4 智能体 = 4 次 LLM 调用
- Wave 2：2 视角 × 3 周期 × 2 轮 = 12 次 LLM 调用（深度模式）
- Wave 3：1 次
- Wave 4：3 视角并行 + 1 终审 + 1 引用校验 = 5 次

总计单次研报 **约 22 次 LLM 调用**。如果叠加 `rag_service` 检索、CQR 区间修正、三视角风险评审，单次研报的 token 消耗可能达到现有 `stock_analysis` 13 阶段串行的 **2-3 倍**。PLAN §WP03 提到「绑定 AICallLog 真实累计消耗」，但**未给出单次研报的预算上限**。建议明确：标准模式单次研报 token 上限、月度单用户上限、触发降级的硬阈值。

### 3.7 【前端可观测性】Wave 4 风险终审的用户透明度

PLAN §WP05 Wave 4 包含"三视角风险评审 + 风险总监终审"。前端 WP07 描述"多智能体执行拓扑进度与各 Agent 折叠观点卡片"。但**未说明**：

- 终审未通过时（`citation_verifier` 拦截、合规措辞不达标），用户能否看到"哪条观点被驳回、为什么"。
- 是否允许用户重新触发某个 Wave（re-run），还是只能整体重跑。

**评审意见**：建议 WP07 前端补一节"审计透明度"：每个 Wave 输出必须可下钻查看原始 LLM 响应 + `citation_verifier` 判定 + fallback reason。

### 3.8 【数据可用性】AkShare 多所期货扩展的现实可行性

PLAN §WP01.2 要"解除 `AkShareFuturesProvider` 仅查中金所的限制，支持 SHFE / DCE / CZCE / INE / GFEX"。AkShare 的不同交易所接口稳定性差异较大（部分接口仅日频、部分有请求频率限制）。建议 WP01 显式列出**每个交易所的具体 AkShare 函数名**（`futures_zh_daily_sina`、`futures_main_sina`、`futures_contract_info_shfe`...），并标注每个函数的更新频率与历史深度。否则 WP01 实施时会卡在接口探查上。

### 3.9 【与既有 stock 端双向兼容】`stock_dual_write.py` 的角色未在 PLAN 中体现

工作区存在 `stock_dual_write.py`（75 行）与 `stock_reconciliation.py`（119 行），说明当前已有"股票-多资产双写与对账"机制。PLAN §WP04 "股票并轨"只提到「保持 `/api/v1/stock-analysis` 兼容」，但**未说明**新 stock 插件是否走 `stock_dual_write` 路径，是否会对账。建议补一句"股票并轨后，每期限 `AssetSignalOutcome` 同时通过 `stock_dual_write` 写回股票侧历史表"。

### 3.10 【测试边界】"篡改 cutoff_at 后概率 0 变化" 的可测性

PLAN §6.3 提到防穿越门禁："篡改 `cutoff_at` 之后的 K 线，当前预测哈希与概率输出必须 0 变化"。这个门禁方向正确，但**未定义"篡改"的具体构造方式**。建议在 TODO `IT209-17` 显式列出测试用例：

- 未来 K 线插入测试（insert 1 条 future K-line → 期望输出 hash 不变）
- 未来链上事件篡改（修改 future unlock 计划 → 期望 hash 不变）
- 当前 cutoff_at 内数据微调（→ 期望 hash 变化，反向测试）

---

## 4. 文档本身的评审意见

| # | 问题 | 位置 | 建议 |
|---|---|---|---|
| 4.1 | PLAN §2 的 6 期限日历映射表对**债券/基金**使用"交易所交易日"——但基金（特别是开放式基金）按 NAV 日（T+1 确认）计价，债券（银行间）按银行间日历，与交易所日历不同 | §2 表格 | 拆分列：`fund` 用 NAV 日历、`bond_interbank` 与 `bond_exchange` 区分 |
| 4.2 | PLAN §2 无交易中性带 $\tau_h$ 公式依赖 $\sigma_{1d}$，但**未说明 $\sigma_{1d}$ 的估计方式**（EWMA / HAR-RV / GARCH / 已实现波动率？） | §2 | 显式指定 $\sigma_{1d}$ 的估计器与回退层级 |
| 4.3 | PLAN §2 "无交易中性带" 公式：$\max(c_{rt}, 0.25 \sigma_{1d} \sqrt{h})$ 中 $c_{rt}$ 未定义 | §2 | 补充 $c_{rt}$ 是成本率还是固定阈值 |
| 4.4 | TODO 18 个任务中，P0 占 5 个、P1 占 6 个、P2 占 5 个、收口 2 个。P1 + P2 工作量是 P0 的 4-6 倍，但任务数只多 1 倍，说明拆解粒度不均 | TODO | P1/P2 按资产类别或按模块再拆分 |
| 4.5 | PLAN §6.1 引用 `large_file_ratchet.py` 上限 600 行，但 `orchestrator.py` 已 3026 行，`plugins/base.py` 已 1584 行，`providers/akshare.py` 已 1310 行。新增逻辑若严格遵循 600 行上限，需要先**重构拆分**这三份文件 | §6.1 | 在 WP03 之前先加一个"orchestrator.py 拆分"前置任务 |
| 4.6 | README §2 表格说 P0 包含 WP01-WP03，TODO 说 P0 包含 IT209-01 ~ IT209-05（仍是 WP01-WP03），一致；但 P1 包含 WP04-WP07 共 4 个 WP，TODO IT209-06 ~ IT209-11 共 6 个任务，对应关系未明示 | README / TODO | 在 TODO 每个任务下增加 WP 编号（已部分有，但 IT209-11 未标 WP 编号） |
| 4.7 | PLAN 全文未提**回滚方案**。如果 P1 上线后 6 期限预测质量显著差于旧 20 日线性规则，如何灰度回退？ | 全文 | 增加一节"灰度与回退"，至少支持按 asset_type / 用户白名单启用新预测 |

---

## 5. 与当前代码的"摩擦点"

1. **`plugins/base.py` 已 1584 行**，是 600 行上限的 2.6 倍。WP01 要在里面"对齐 capabilities 注册表"，会进一步膨胀。建议先拆 `plugins/base.py` 为 `base.py` + `capabilities.py` + `quality_contract.py`。
2. **`providers/akshare.py` 已 1310 行**，是 600 行上限的 2.2 倍。WP01 要"扩展商品期货覆盖 SHFE/DCE/CZCE/INE/GFEX"，至少新增 200-400 行。建议按交易所拆子模块（`akshare_futures_cffex.py`、`akshare_futures_shfe.py`...）。
3. **`orchestrator.py` 已 3026 行**，是 600 行上限的 5 倍。PLAN 自己在 §6.1 也承认"禁止继续膨胀 orchestrator.py"，但 WP03 要"接入 LLM 研报调用与四级降级"，至少新增 200-300 行。建议先拆 `orchestrator_report.py`（专门承接报告构建阶段）。
4. **`outcomes.py` 已 986 行**（600 上限的 1.6 倍）。WP04 要新增 6 期限各自的 `AssetSignalOutcome` 记录，会进一步膨胀。建议先抽 `outcomes_horizon.py`。

如果不在 WP01 之前先做**重构拆分**，新增逻辑会**违反**仓库自己的 `large_file_ratchet.py` 门禁，导致收口阶段（IT209-17 / IT209-18）无法通过。

---

## 6. 亮点与肯定

为避免评审只做"挑刺"，明确列出 PLAN 做得好的地方：

1. **职责硬隔离原则清晰**：「量化引擎垄断数值权威 + 多智能体仅做归因与辩论」的分层在 §1.1 一开头就立住，且与 `citation_verifier` 字段级校验联动，是当前大模型研报最容易被忽视的关键设计。
2. **PIT 与 Overlap Purge 认知到位**：§1.2 明确禁止随机切分，且对长周期强重叠标签强制 `purge_horizon=H`、`embargo≥max(1d, 0.05·H)`，是机构级实践。
3. **ECE 公式修复**方向正确（虽然当前问题比 PLAN 描述更严重，见 §2.1）。
4. **长周期小样本池化 + N_eff 披露**（§WP10.1）体现了对统计显著性的诚实——这比"硬上模型"更专业。
5. **双基准挑战**（Climatology + Random Walk with Volatility Cone，§WP10.3）是检验模型是否真的有 Skill 的正确做法，且预设"未击败就如实标注"，是诚实的研究态度。
6. **P0 缺陷清单**（ECE Bug / 双 Sigmoid 不归一 / LLM 报告未接通 / `used_tokens=0` / 前端 `:model-card="null"`）全部在当前代码中真实存在，不是臆造的"待优化项"。
7. **Out of Scope 明确**（§README §2 末尾）：保持 `execution_disabled=true`、不做实盘/杠杆推荐，合规边界守住了。

---

## 7. 综合结论与建议的迭代拆分

**综合评分（满分 5 分）**：

| 维度 | 评分 | 说明 |
|---|---|---|
| 战略方向 | ★★★★★ | 多期限概率 + 多智能体研报是行业正确方向 |
| 专业深度 | ★★★★★ | PIT/Purge/CQR/Venn-Abers/N_eff 双基准挑战等细节都到位 |
| 范围控制 | ★★☆☆☆ | P0+P1+P2 三阶段合并，体量失控风险高 |
| 可执行性 | ★★☆☆☆ | 28 个智能体合并为 1 个任务；与现有 calendar.py 冲突未澄清 |
| 与现有代码衔接 | ★★★☆☆ | P0 缺陷全部真实存在，但新增模块与已有 3000+ 行 orchestrator/base.py 的兼容策略缺失 |
| 文档完备性 | ★★★★☆ | PLAN 详尽，但缺少回滚、灰度、ADR |

**建议的迭代拆分**：

- **迭代 209A（P0 单独成迭代，1-2 周）**：WP01-WP03 全部，前置一个"orchestrator.py / plugins/base.py / providers/akshare.py 拆分"的工程前置任务。
- **迭代 209B（P1-a，3-4 周）**：WP04（HorizonTermMapper + Schema/迁移 + forecasting/ 底座） + WP06 前端底座（仅 Fan Chart + 概率矩阵）。**先不接 LLM**。
- **迭代 209C（P1-b，4-6 周）**：WP05（DAG 引擎 + 7 类智能体） + WP06 完整面板 + WP07（RAG + 模型卡透明度）。
- **研究立项（P2，独立分支，3-6 个月）**：WP08-WP11，达成什么披露什么，作为"研究型交付"，不阻塞主迭代。

---

## 8. 评审阻塞项（必须解决才能进入执行）

1. **必须**：澄清新 `HorizonTermMapper` 与现有 `calendar.py:resolve_horizon_maturity` 的关系（共存？替换？fallback？），并落一份 ADR。
2. **必须**：P0 / P1 / P2 拆为独立迭代或独立分支交付，避免单一验收边界模糊。
3. **必须**：WP01 之前完成 `orchestrator.py`、`plugins/base.py`、`providers/akshare.py` 的拆分前置任务，否则 `large_file_ratchet` 门禁会卡死。
4. **必须**：WP02 ECE 修复任务显式列出单测样本与对照值（当前 bug 比描述更严重，需要更完整的修复方案）。
5. **建议（强）**：P2 长周期池化增加 `N_eff` 下限与 BH-FDR 多重假设校正披露，避免 168 个预测头的假发现率失控。
6. **建议（强）**：增加"灰度与回退"一节，明确新 6 期限预测如何按 asset_type / 用户白名单启用与回退。
7. **建议（中）**：TODO IT209-10（28 个智能体）按资产类别拆为 7 个原子任务。
8. **建议（中）**：PLAN §2 的 6 期限日历映射表对 `bond` / `fund` 进一步区分银行间 / 交易所 / NAV 日历。

---

**评审人签名**：商汤小浣熊（SenseNova）  
**评审状态**：有条件通过 —— 解决阻塞项 1-4 后可进入执行阶段。
