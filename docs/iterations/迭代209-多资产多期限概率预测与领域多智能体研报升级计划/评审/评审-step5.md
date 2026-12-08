# 迭代209需求评审报告（Step 5）

> 评审对象：`docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/README.md`、`PLAN.md`、`TODO.md`  
> 代码基线：`dev @ fb9ea90af8b94b393d5651dc5ad3f71dbc9b40ff`  
> 评审日期：2026-12-07  
> 评审方式：只读需求评审 + 相关代码/测试静态复核；未读取其他评审报告；未修改业务代码。  
> 总体结论：**CHANGES REQUESTED（建议修改后重新评审）**。

## 1. 执行摘要

迭代209的方向是正确的：把“量化预测”和“LLM 叙事”分离、统一六个时间尺度、强调 PIT、成本、校准、到期治理、引用校验和 `execution_disabled=true`，这些都是项目当前急需补齐的能力。P0 中若干独立修复（例如 ECE 公式、前端持仓快照、配置错误）也有明确价值。

但现稿尚不能直接作为实施与验收基线，主要原因是：

1. **PIT 修复方案本身可能引入前视偏差**：把上游时间戳截断到 `cutoff_at`，会把 cutoff 之后才可用的数据伪装成历史可用数据。
2. **统一预测契约尚未定义清楚**：七类资产的“价格”分别可能是标的价、期权费、基金净值、债券全价、期货合约价或展期收益；净收益、成本、震荡带和分位数之间也存在重复扣费与口径不一致。
3. **统计验证方案偏乐观且可被规避**：同一折拟合校准器又用于评估、长周期有效样本不足、跨币种高相关、BSS/ECE 点估计被当作统计技能证明。
4. **公开概率视图与现有发布/评估链冲突**：当前 `RESEARCH_ONLY` 会清空概率并不生成 outcome，公开报告校验器又把概率字段视为 candidate-only；这与“保留客观概率分布并持续校准”的目标直接冲突。
5. **P1 对全资产“校准预测”的承诺缺少非币种训练任务支撑**，P2 的数据历史与特征需求也不匹配。
6. **多智能体 DAG 缺少预算、并发、取消、重试、幂等、降级状态和证据契约**，按现稿实施容易产生超支、部分成功和不可审计结果。

### 分级建议

| 范围 | 评审建议 | 说明 |
|---|---|---|
| P0 | **有条件推进** | ECE、持仓快照、配置修正等可独立推进；涉及 PIT、成本、公开概率、评估契约的任务必须先修订设计。 |
| P1 | **暂缓实施** | 需先冻结资产预测目标、公开预测 DTO、六期限 Schema、非币种模型范围、DAG 工程契约和 API 兼容策略。 |
| P2 | **暂缓实施** | 需先完成数据历史/特征可得性矩阵、有效样本量预算、时间序列校准方案和数据源治理。 |

## 2. 需求优点

以下设计应保留，并在后续拆分中作为硬约束：

- 明确“量化模型是数值与概率唯一权威，LLM 只做归因、辩论和风险解释”，方向正确。
- 统一 `1d/7d/30d/90d/180d/365d` 六个时间尺度，并要求显式 `maturity_at`，比单一 20 日口径更清晰。
- 强调 PIT、purge/embargo、成本快照、概率归一、分位数不交叉、引用校验和模型卡，风险意识较强。
- 认识到期货、期权、短期债券的到期截断问题，也认识到长周期小样本问题。
- 明确不包含策略代码生成、实盘下单和杠杆仓位推荐，并保持 `execution_disabled=true`。
- 将前端、i18n、无障碍、离线夹具和 E2E 纳入迭代，而不是只做后端模型。

## 3. 现状诊断校准

PLAN 对多数现状缺陷的判断属实，但有几处需要修正，避免实施时重复造轮子或修错对象。

| PLAN 诊断 | 代码复核结论 | 评审说明 |
|---|---|---|
| 四类 AkShare capability 与插件必填集不一致 | 属实 | `plugins/base.py:586-595` 要求 `official_nav/benchmark`、`price_convention` 等，`providers/akshare.py:887` 却声明 `nav/benchmark/etf_quote`。但只改枚举不够，本次字段实供仍可能不足。 |
| 期权/数字货币 `observed_at=now()` 导致 PIT 自锁 | 属实 | `providers/akshare.py:1152`、`1246-1248`；FX 更直接，在 `:1040` 把当前报价标成 `cutoff`。 |
| ECE 公式错误 | 属实 | `evaluation.py:249-267` 只收集真实类概率、准确率恒为 1，最后对桶误差取均值，既不是标准 top-label ECE，也不是正确的多分类校准误差。 |
| 股票双 Sigmoid 不归一、评分硬编码 | 属实 | `stock_signal/decision_policy.py:99-101`；`stock_analysis/pipeline.py:1027-1029`。但 `BUY/WATCH/SELL` 是动作分类，不能直接当作涨/震荡/跌市场分布。 |
| 成本链路完全缺失 | **不准确** | `orchestrator.py:2194-2227` 已冻结并校验供应商成本；问题是 AkShare 六类资产未提供成本，且默认成本不能替代 instrument-specific cost envelope。 |
| 多资产 LLM 研报未接通 | 属实 | `orchestrator.py:2137-2153` 仍只生成确定性报告；`generate_llm_report_sections` 没有生产调用。 |
| 预算使用硬编码 `used_tokens=0` | 属实 | `llm_report_generator.py:59-64`；`llm_provider.py:62-71` 丢弃真实 usage，`check_cost_budget` 未进入生产链路。 |
| 前端持仓上下文必现错误 | 属实，但修复方案不完整 | `AssetAnalysisPage.vue:1040-1046` 只传 side；后端在 `orchestrator.py:2685-2700` 还要求数量和非零 `as_of_at`，仅自动调用 API 仍会 422。 |
| 股票 13 阶段全串行、忽略模块和语言 | 基本属实 | `analysis_engine.py:183-200` 全串行；`selected_modules` 会影响确定性数据采集，但不会裁剪 13 个 AI 阶段；`language` 未传入引擎，`:405` 仍硬编码中文。 |
| 模型卡可替换 `:model-card="null"` | 现状不支持直接替换 | 前端 API 无模型卡方法；唯一后端路由是 admin 且需要 `registry_id`，任务结果不返回该 ID（`api/asset_research.py:570-587`）。 |

## 4. 详细评审意见

### F01【阻断】PIT 时间戳修复规则会把未来数据洗成历史可用

**证据**：`PLAN.md:56` 要求“锚定 `min(upstream_timestamp, cutoff_at)`”；`providers/akshare.py:1040` 已存在 `observed_at = cutoff`；`:211-220` 又把历史日线统一标为交易日 UTC 午夜。

**问题与场景**：cutoff 为 10:00，上游快照实际 10:05 才返回，钳制后变成 10:00 可用；日线在收盘前即可因 UTC 午夜时间戳被当作完整日线可用。这样会直接造成前视偏差，而且防穿越测试可能因为“时间戳被钳制”而假通过。

**影响**：回测、训练、校准和影子评估全部可能使用未来信息，后续概率与分位数不可信。

**建议**：区分 `event_time / published_at / available_at / retrieved_at / cutoff_at`；未来数据应拒绝或降级，禁止钳制。实时快照无上游时间时使用实际接收时间；日线使用交易所收盘时刻加合理发布延迟；日期-only 数据不能按 UTC 午夜处理。

**验收**：增加 cutoff 前/等于/后、盘中 cutoff、跨时区、日线收盘前、未来快照、缓存回读等测试；预测哈希和概率必须对真正的未来数据保持不变，同时证据中保留真实时间戳。

### F02【阻断】“统一价格预测”缺少资产级目标语义

**证据**：`PLAN.md:29-39` 为七类资产定义同一个 `price_quantiles`；`:163-165` 使用统一对数价格公式。

**问题与场景**：期权预测的是权利金还是标的价格？基金是 NAV 还是 ETF 市价？债券是净价、全价还是含息总回报？期货是具体合约还是展期连续收益？外汇报价方向如何影响收益？期权到期可能归零，部分期货价格可能为负，统一 `P_t * exp(σz)` 不适用。

**影响**：模型标签、价格扇形图和 outcome 可能评估不同对象，跨资产比较失去意义。

**建议**：在契约中增加 `forecast_target`、`price_type`、`currency`、`quote_convention`、`adjustment_basis`、`contract_id`、`underlying_id`、`asset_specific_parameters` 等字段，并逐类定义预测目标。期权权利金、债券现金流、基金 NAV、期货展期收益应使用各自模型或明确标为不支持。

**验收**：为七类资产分别建立目标语义契约测试；期权归零、负价格期货、债券付息、ETF 折溢价、FX 反向报价必须有明确行为。

### F03【阻断】成本、净收益、震荡带与分位数口径不一致

**证据**：`PLAN.md:22-27` 定义 `τ_h = max(c_rt, 0.25σ√h)`；`:33-36` 又定义 `R_net`；`:155` 的标签是毛对数收益；`:162` 的概率头声称扣费；`:163-164` 的分位数仍还原为毛价格。

**问题与场景**：若 `R_net` 已扣一次成本，再要求 `R_net > τ_h >= c_rt`，会重复扣成本。概率头评估净收益，分位数头展示毛价格，两者不是同一分布。`τ_h` 若使用模型自身预测波动率，还会使不同模型定义不同分类标签，破坏可比性。

**影响**：概率、目标价和到期计分可能互相矛盾，成本版本变化也会改变标签。

**建议**：明确区分毛价格收益、净 P&L 收益、条件价格分位数和期望净收益；成本只扣一次，并使用所有模型共享的 PIT 成本/波动率阈值。资金费、借券、展期、固定手续费和最低费需分项建模。补齐 `expected_net_return` 字段或删除该承诺。

**验收**：增加无重复扣费、多空一致、资金费/展期、成本版本变更、概率与分位数口径一致性测试。

### F04【阻断】概率头与分位数头缺少联合一致性约束

**证据**：`PLAN.md:33-39`、`:161-165` 分别定义三分类概率、二元方向概率和五个分位数，但没有联合分布或对账规则。

**问题与场景**：独立训练的分类器与分位数回归可能输出“上涨概率 80%，但 P50 低于当前价”之类矛盾；`FLAT` 跨 0，无法唯一推出 `P(R>0)`；P50 也不是期望收益。

**影响**：前端展示和 LLM 解释会出现自相矛盾，用户无法判断哪个数值权威。

**建议**：优先估计统一 CDF/联合分布，再推导三分类、方向概率和分位数；若必须双头，需定义确定性对账规则和冲突时的权威顺序。HAR-RV 必须明确是直接 h 步预测还是积分，不能简单在日频结果上乘 `√h`。

**验收**：增加概率—分位数—期望一致性测试，覆盖上涨/下跌/震荡、偏态、零波动和缺失波动率场景。

### F05【阻断】校准与验证存在同数据拟合、同数据评估的泄漏风险

**证据**：`PLAN.md:169-174` 在每个 Walk-Forward 折的验证集上拟合校准器，又希望得到样本外 BSS/ECE；`evaluation.py:172-176` 无条件把 purge/embargo/vintage/block-length 标志置为 `True`；`:236-246` 使用 IID bootstrap；`test_evaluation.py:49-67` 未构造 fold 也断言这些标志为真。

**问题与场景**：校准器看过验证标签后再报告该折指标，结果乐观；CQR 若用最近残差调完又在同一残差上报告覆盖率，也不是真正的样本外覆盖。现有“证据标志”可由代码直接写死，无法证明防穿越。

**影响**：模型可能被错误晋升，BSS/ECE 和区间覆盖率不可信。

**建议**：采用嵌套 Walk-Forward，明确 train/calibration/test 三段；校准器只能使用过去 OOF 预测；保留最终 lockout 测试集。所有防穿越标志必须由 fold/manifest 计算，bootstrap 应按日期×币种簇进行块采样。

**验收**：增加校准泄漏测试、证据 manifest 校验、时间块 bootstrap 测试；删除“无 fold 也 promotion-ready”的假阳性测试。

### F06【阻断】P2 数据历史与特征需求不匹配，长周期样本量不足

**证据**：`PLAN.md:143` 只要求 1500 天日线和近 180 天 1h/4h；`:158` 的 1d/7d 模型却使用 1h/4h 与盘口特征；`:162` 使用订单簿；`:171` 又承认 180d/365d 只有极少独立周期。

**问题与场景**：历史订单簿未采集，无法回训微观结构特征；180 天 intraday 不足以训练跨四年短周期模型；365d 标签会消耗最近一年数据，再加 purge/embargo 后可用折数极少。跨币种池化并不能增加独立时间样本，因为币种高度相关。

**影响**：P2 无法按现稿训练和验证所称的机构级模型，容易过拟合或只能输出伪精确结果。

**建议**：先建立“特征×频率×历史长度×PIT 可得性”矩阵；要么补历史 intraday/orderbook，要么删除相应训练特征并降级为实时解释层。定义最小 `N_eff`、最小折数和最小独立资产数；按全局日期切 fold，使用时间块估计不确定性，并冻结当时上市币种 universe 以避免幸存者偏差。

**验收**：样本预算表、特征可得性报告、独立样本量计算、时间块 CV 和跨币种相关性检验；不足时输出 `INSUFFICIENT_DATA/NOT_SKILLFUL`，不得标记 skillful。

### F07【阻断】公开概率视图与现有发布、引用和 outcome 链直接冲突

**证据**：`PLAN.md:12` 要求受限辖区保留客观概率分布；`decision.py:24-67` 的 `RESEARCH_ONLY` 会清空 `confidence/prediction_heads`；`:177-186` 的受限辖区同样清空；`plugins/base.py:254-255` 对 `RESEARCH_ONLY` 不生成 outcome；`citation_verifier.py:16-23`、`:116-135` 把 `prediction_heads/probabilities/confidence/expected_net_utility` 视为禁止公开字段。

**问题与场景**：按现有实现，CN 外汇/数字货币要么没有概率，要么概率无法通过公开报告校验；即使前端拿到概率，也不会生成到期记录，无法持续校准。

**影响**：本迭代最核心的“合规研究视图 + 六期限校准闭环”无法同时成立。

**建议**：设计独立的 `PublishedForecast` DTO，与 candidate-only 原始决策分离；研究/受限模式只隐藏交易动作，不隐藏已发布预测。修改 `decision.py`、`plugins/base.py`、公开 payload 校验和 outcome 创建逻辑，使研究预测也能独立计分。明确哪些字段可公开、哪些必须保留在内部。

**验收**：CN 外汇/数字货币展示六期限概率与分位数、无交易指令、正常生成 outcome；公开 payload 只允许已发布预测，不允许原始 candidate 字段。

### F08【高】BSS/ECE 门槛不足以证明统计技能

**证据**：`PLAN.md:173-176` 以 `BSS > 0`、`ECE <= 0.06` 作为目标；`promotion.py:90` 使用行数样本门槛，`:116-122` 使用 BSS 点估计和弱 CI 条件。

**问题与场景**：小样本下 BSS 点估计可能因运气为正；ECE 对分箱和样本量敏感；六期限×多币种反复选择会产生多重比较偏差。200 条重叠的 365d 标签不等于 200 个独立样本。

**影响**：模型可能被错误标记为 `Skillful`，前端和研报过度解读。

**建议**：要求技能差的置信区间下界严格大于 0，报告 `N_eff`、不确定性和多重比较处理；明确 climatology 与 random-walk 基准的拟合方式；使用 class-wise Brier/ECE、CRPS/pinball/interval score 等分布指标。样本不足时返回“不可判定”。

**验收**：预注册阈值、基线实现、块 bootstrap CI、多重检验和样本量门槛全部进入自动门禁。

### F09【高】预算护栏是事后记账，无法防止并发超支

**证据**：`PLAN.md:82` 拟绑定 `AICallLog` 真实累计；`llm_report_generator.py:59-64` 仍以 `used_tokens=0` 预检，`:84-89` 只记录预估 prompt token；`llm_provider.py:62-71` 丢弃真实 usage；`models/ai_call_log.py:18-38` 无 run/node/attempt 维度。

**问题与场景**：多个 DAG 节点并发时都可能通过“当前未超预算”的检查，随后一起调用供应商，造成超支。CJK/ASCII 字符权重不是精确 tokenizer，失败调用和重试也可能不计入。

**影响**：成本失控，预算指标不可审计。

**建议**：引入原子预算预留、节点/波次前检查、响应后实测核销和失败释放；记录 run/node/attempt、模型价格版本、币种、用户/租户范围和账期时区；使用供应商 usage 或对应 tokenizer。

**验收**：并发压测下 token/成本不得超限；限额耗尽后零新增供应商调用；每次尝试恰好一条日志。

### F10【高】locale 被误用为 jurisdiction，合规规则可绕过

**证据**：`PLAN.md:12`、`:123` 将辖区策略与 `locale` 输出混在一起，并只列 `BUY/SELL/OPEN` 禁词。

**问题与场景**：语言不代表用户司法辖区；中文、日文、英文同义词以及 `HOLD/AVOID/ADD/REDUCE/仓位/杠杆` 等表达可绕过黑名单。客观概率本身在部分辖区也可能构成受监管建议。

**影响**：合规风险和高管责任风险。

**建议**：增加显式 `jurisdiction/policy_version`，与 `locale` 分离；使用独立 research-only 输出 schema；合规校验覆盖多语言动作、仓位、杠杆和收益承诺；保留服务端 `execution_disabled` 强制门控，并进行法律/合规评审。

**验收**：中英日禁限令、间接建议、否定句、仓位/杠杆表达和跨辖区测试全部通过。

### F11【高】EXPIRY_CAPPED 只有文字规则，没有可执行契约

**证据**：`PLAN.md:20-29`；`schemas/asset_research.py:33-43` 和 `models/asset_research.py:836-840` 无 `EXPIRY_CAPPED`；`calendar.py:81-100` 只按 session 数推到期，不看合约 expiry。

**问题与场景**：临近到期的 1d/7d/30d 可能被截成同一个终点，但 Schema 无法表达 requested/effective horizon、截断原因和原到期日。固定 5/21/63T 也忽略假日、半日市、DST 和 instrument calendar。

**影响**：不同期限被错误横向比较，outcome 和 purge 长度也可能错配。

**建议**：增加 `horizon_status`、`requested_maturity_at`、`effective_maturity_at`、`contract_end_at`、`cap_reason`；按 instrument calendar 计算；截断后同步重算 `τ`、`σ`、purge/embargo 和评估 cohort。前端在到期点断开价格带。

**验收**：到期前/当日/后、最后交易日/结算日、半日市、跨时区和短债到期测试。

### F12【高】PIT 还缺少数据 vintage 与修订语义

**证据**：`PLAN.md:9` 只强调 `available_at <= cutoff_at`；`stock_analysis/data_collector.py:1039-1094` 财务仍按 `report_date` 过滤，`:1103-1125` 新闻未按 cutoff 过滤。

**问题与场景**：财报、宏观数据、一致预期、解锁计划都可能事后修订；只存最新值，即使有 `available_at` 也无法还原历史 vintage。报告期末日不等于披露日。

**影响**：训练和回测仍可能前视。

**建议**：增加 `period_at / published_at / ingested_at / revision_id / vintage_id`，冻结历史修订版本；新闻、一致预期和 unlock schedule 必须有 PIT 快照。

**验收**：篡改未来修订版本、披露时间、新闻时间和一致预期，预测与训练 manifest 必须不变或明确拒绝。

### F13【高】P1 承诺全资产校准预测，但缺少非币种训练与校准任务

**证据**：`PLAN.md:94-99` 只描述规则基线和可插拔训练模型；`TODO.md:26-29` 的非币种任务是映射、波动率锥和股票插件；`:45-48` 的完整训练只覆盖 Crypto；`src/backend/pyproject.toml:12-46` 未声明 LightGBM，Venn-Abers/CQR 的实现或直接依赖也未选定（`purgedcv` 已声明）。

**问题与场景**：期货、外汇、债券、基金、期权没有数据窗口、训练流水线、样本量门槛和校准验收，却被承诺输出六期限“校准概率”。规则基线不能在没有历史评估时称为 calibrated。若选择 LightGBM 而未补依赖，或假设 scikit-learn/Venn-Abers 已可用，实施阶段会直接阻塞。

**影响**：P1 交付范围不可信，后续可能用伪概率填充，或出现“代码写完但运行环境缺依赖”的工程断链。

**建议**：要么为所有资产补训练/校准工作包，要么把 P1 明确降级为“规则基线/未校准情景区间”，并区分 `BASELINE_UNCALIBRATED` 与 `CALIBRATED`。建立资产×期限能力矩阵和最小数据要求；明确选择 LightGBM 或 HistGradientBoosting，并声明所有直接依赖和锁定版本。

**验收**：每个资产/期限只有具备数据与模型证据时才能标记 calibrated，否则显示限制原因。

### F14【高】引用校验需求不足以支撑“字段级数值权威”

**证据**：`PLAN.md:7`、`:123`、`:192`；`citation_verifier.py:101-113` 从 payload 自身收集 allowed IDs，`:70-98` 可形成自证；`schemas/asset_research.py:1045-1049` 的 `ReportSection` 只有 Markdown 和章节级 ID。

**问题与场景**：伪造 ID 只要出现在 payload 中就可能被允许；空 sections 可通过；现有校验不比较数值、单位、期间、口径和舍入。新闻/RAG 中的提示注入也可能诱导 LLM 输出违规内容。

**影响**：概率/目标价篡改和“有 ID 但无证据”的数值仍可能进入报告。

**建议**：建立不可由 LLM 自证的 evidence registry；量化预测使用冻结 artifact/hash 作为证据；报告数值采用结构化 claim，校验 canonical value、unit、period、tolerance 和 locale 格式；增加输出 JSON Schema 和提示注入防护。

**验收**：伪造 ID、有效 ID 错值、有效 ID 错单位、百分比/小数混用、空报告、中英日指令注入全部拦截。

### F15【高】RAG 注入缺少 PIT、权限和内容安全契约

**证据**：`PLAN.md:127`；`rag_service.py:733-745` 有 owner/public 校验，但 `:860-869` 的检索结果没有 `available_at`、内容哈希或完整证据清单。

**问题与场景**：用户知识库可能包含 cutoff 之后的文档；跨租户、公共库、许可证和文档修订未明确；文档内容可能携带提示注入。持仓上下文自动进入分析还可能暴露敏感头寸。

**影响**：前视偏差、数据泄露和 LLM 安全风险。

**建议**：RAG 文档/chunk 增加 PIT、ACL、license、content hash 和来源版本；只检索 cutoff 前可用内容；将外部内容视为不可信数据；对持仓信息做最小化、脱敏和访问控制。

**验收**：跨租户、未来文档、篡改 chunk、提示注入和持仓脱敏测试。

### F16【高】Outcome 生命周期、迁移和调度契约不足

**证据**：`PLAN.md:98`；`TODO.md:24-25`、`:49-50`；现有 `AssetSignalOutcome` 已有 `horizon_code` 和唯一约束（`models/asset_research.py:816-822`），可复用，但新六期限仍缺完整生命周期设计。

**问题与场景**：旧任务使用 `horizon_code=standard` 和默认 20 日；新增必填字段可能破坏历史 candidate 重校验。到期数据可能迟到、修订、停牌、退市、涨跌停或发生公司行动。固定 UTC 00:10 只适合明确锚定 UTC 的 Crypto 影子运行，不能直接覆盖所有资产和用户任务。

**影响**：旧数据不可读、重复计分、到期误判和校准样本偏差。

**建议**：制定版本化迁移/回填/旧报告降级方案；按 `maturity_at` 到期调度，支持锁、幂等、重试和迟到数据；定义公司行动、债券付息、期货展期、期权结算、停牌退市和不可交易处理。

**验收**：Alembic upgrade/downgrade、旧任务读取、并发计分、迟到/修订数据、公司行动和调度 misfire 测试。

### F17【高】股票动作概率与市场价格分布仍被混用，旧 API 兼容未定义

**证据**：`PLAN.md:69-70`、`:99`；`decision_policy.py:69-101` 在质量失败时输出 `WATCH=1`，正常时对 buy/sell 独立 sigmoid；`pipeline.py:1014-1029` 目标价无 horizon；`analysis_engine.py:376-405` 仍要求 LLM 输出目标价且硬编码中文；`stock_compat.py:26-32` 明确是 lossy 适配；`PublicAssetType` 和前端 union 仍排除 stock。

**问题与场景**：`BUY/WATCH/SELL` 是受仓位和风险影响的动作，不是 `UP/FLAT/DOWN` 市场分布；数据不足也不能编码为 100% WATCH。新股票插件与旧 `stock-analysis` 可能产生两套概率和目标价。

**影响**：新旧端点结论冲突，Softmax 后的“概率”仍不可解释为涨跌概率。

**建议**：分离 `MarketDistribution` 与 `ActionPolicy`；质量不足返回 `INSUFFICIENT_DATA`，不是概率类；建立唯一 canonical forecast service，旧 API 通过版本化 adapter 输出；目标价必须带 horizon、版本和 P25/P50/P75 来源。

**验收**：旧 API 契约测试、双端点一致性、质量不足、公司行动、分红和 target horizon 测试。

### F18【高】多智能体 DAG 缺少工程运行契约

**证据**：`PLAN.md:103-123` 只描述 `asyncio.gather` 和波次；`asset_research/task_runner.py:156-179` 只有任务级租约，无节点恢复；`AICallLog` 无 run/node/attempt；`orchestrator.py` 已 3026 行。

**问题与场景**：没有节点/波次/任务超时、供应商限流、并发配额、退避抖动、取消传播、检查点、幂等、部分失败矩阵和最大 report/token 体积。单个领域智能体失败如何处理、Quant 失败是否必须整体回退，均未定义。

**影响**：超时、超支、孤儿调用、重复报告和不可恢复任务。

**建议**：定义 DAG 节点状态机和持久化 checkpoint；增加 semaphore、deadline、circuit breaker、有限重试、取消传播和幂等键；按波次检查预算；明确 partial/degraded/fallback 规则；先拆分 `orchestrator.py`，不得继续内联膨胀。

**验收**：阻塞节点、供应商限流、取消、崩溃恢复、重复请求、部分失败和成本/延迟 SLO 测试。

### F19【中】前端、API、模型卡、i18n 与图表规范不足

**证据**：`PLAN.md:129-130`；`AssetAnalysisPage.vue:297-301` 模型卡恒为 `null`，`:653-655` 仅导入 Bond/Futures/ModelCard；前端 `AssetResearchDecision/Result` 无 `term_forecasts`；`assetResearch.ts` 无模型卡方法；后端模型卡路由为 admin；`AssetAnalysisPage.test.ts:699-707` 仍把缺少 snapshot 的错误请求固化为预期；`check_i18n_coverage.py:34-37` 只检查 zh/en，`:119-132` 不扫描普通函数返回串；`KlineChart.vue:103-135` 无 sampling/progressive。

**问题与场景**：计划未列出 API 路由和前端类型改造；模型卡没有公开查询契约；三语门禁会假通过；Fan Chart 的坐标、精度、到期断开、对数轴、工具提示、无障碍表格和万级 K 线性能均未定义。

**影响**：后端完成后面无法使用，或图表慢、误导、不可访问。

**建议**：补公开 forecast/model-card API 和前端类型；定义 Fan Chart 视觉契约与 accessible table；扩展 i18n 到 ja-JP 并扫描所有用户可见字符串；增加 ECharts 性能门禁；页面修改必须拆分为组件/composable，避免触碰大文件棘轮。

**验收**：API contract、旧报告降级、三语快照、图表 a11y、万级数据性能和 E2E。

### F20【中】18 项任务并非原子，且缺少依赖关系

**证据**：`README.md:40` 声称 TODO 含依赖关系，但 `TODO.md:9-57` 没有依赖图；`IT209-01`、`IT209-03`、`IT209-12`、`IT209-16` 都捆绑多个高风险交付。

**问题与场景**：一个提交同时改 capability、期货覆盖、配置；或同时改 ECE、股票概率、评分、目标价，无法独立测试和回滚。

**影响**：并行开发冲突、评审困难、失败范围过大。

**建议**：按契约、数据、模型、DAG、前端、调度拆分；补充依赖 DAG、负责人、入口/出口条件和回滚策略。先冻结 Schema/API，再并行实现 provider、forecast、agent、frontend。

**验收**：每个任务有独立测试证据、可回滚点和明确 blockedBy。

### F21【中】文档内部存在多处不一致

**证据**：`PLAN.md:18` 指向 `calendar.py`，`:93` 又指向 `horizon_mapper.py`；`:37` 称“严格单调”但公式是 `<=`；核心目标提到期望净收益，但 `HorizonForecastPoint` 未列该字段；`PLAN.md:187` 称单文件 600 行，而 `large_file_ratchet.py:26` 的新文件上限为 1000。

**影响**：实施者可能按不同理解开发，门禁结论不一致。

**建议**：统一模块路径、术语、字段、行数上限和验收口径；明确“非递减”与“严格递增”的区别。

**验收**：文档规范复核和链接/字段一致性检查。

### F22【中】模型卡、artifact 和可复现性治理不足

**证据**：`PLAN.md:94`、`:176`、`:190` 提到 artifact、model card 和预测哈希，但没有完整 manifest。

**问题与场景**：哈希不变不仅要求特征不变，还要求代码、模型、校准器、特征版本、成本版本、随机种子和数据 vintage 全部冻结。非 Crypto 资产也缺模型卡。

**影响**：无法复现预测，无法审计模型晋升和回滚。

**建议**：定义 artifact manifest：code SHA、feature schema/hash、training data/vintage hash、model/calibrator/cost version、seed、metrics、limitations、owner、approval。所有资产和规则基线都生成 model card；支持签名、灰度、回滚。

**验收**：同 manifest 重放哈希一致；篡改任一组件哈希变化；模型卡覆盖全部公开预测。

### F23【中】可观测性、漂移监控和回滚策略缺失

**证据**：`PLAN.md:81` 只提 AICallLog/Prometheus 成本 token；`:176` 提 model card。

**问题与场景**：缺少数据新鲜度、预测延迟、Agent 失败/降级率、预算消耗、校准漂移、outcome 评估延迟、数据源失败和模型/agent 版本对比。

**影响**：上线后难以及时发现概率失真、成本异常或数据源退化。

**建议**：增加分阶段指标、结构化日志、告警、feature flag、shadow/challenger 和回滚开关；按资产×期限×模型版本监控校准和覆盖。

**验收**：仪表盘、告警规则、故障演练和回滚演练。

### F24【中】P2 数据源、缓存和容量治理不足

**证据**：`PLAN.md:142-151`。

**问题与场景**：交易所公共端点的 ToS、地域限制、 rate limit、历史保留、时钟同步、跨盘口质量、稳定币换算、缓存 key 和存储容量均未定义。若缓存 key 不含 cutoff/vintage，历史任务可能读到最新数据。

**影响**：数据不可用、合规风险、隐性前视偏差和存储/调用成本失控。

**建议**：建立 source registry、SLA、license、rate limit、熔断和降级；缓存 key 包含 source/symbol/interval/range/cutoff/vintage；定义 crossed/stale book、跨所异常价、稳定币脱锚和深度加权方法；做容量估算。

**验收**：源故障、限流、地域限制、缓存污染、时钟偏移、异常盘口和容量测试。

### F25【中】验收门禁未覆盖关键风险

**证据**：`TODO.md:59-77` 的门禁主要是 lint、类型、i18n、单测和构建。

**问题与场景**：缺少统计泄漏、有效样本量、概率/分位数一致性、预算并发、DAG 取消/恢复、引用对抗、RAG 注入、迁移升级/降级、旧 API 兼容、到期调度、图表 a11y 和性能门禁。

**影响**：全绿仍可能交付不可信预测。

**建议**：建立需求—测试—证据矩阵；每个阻断和高优先级问题必须对应自动化测试或可审计人工证据。增加 Alembic 演练、Playwright 明确路径、统计性质测试和安全对抗测试。

**验收**：门禁清单与 F01～F26 逐项映射，未映射项不得收口。

### F26【中】模型/报告状态机和不变量设计不足

**证据**：`PLAN.md:39`、`:81`、`:191`。

**问题与场景**：缺少 `CALIBRATED/BASELINE_UNCALIBRATED/INSUFFICIENT_DATA/NOT_SKILLFUL/EXPIRY_CAPPED/DEGRADED` 等机器可读状态；metrics 为 None 时无原因；确定性降级报告没有 `report_mode/degraded_reasons`；概率校准和 CQR 修正后的归一、保序、有限值和序列化精度缺少完整不变量。

**影响**：前端和 LLM 可能把基线、降级或不可判定结果当作正式预测。

**建议**：定义状态机、reason code 和公开投影；校准后重新做 simplex 约束，CQR 后重新做非交叉投影，序列化后再次校验；降级报告必须显式标识。

**验收**：状态转换、None 原因、校准/投影/序列化不变量和降级报告测试。

## 5. 逐工作包评审结论

| 工作包 | 结论 | 主要前置条件 |
|---|---|---|
| WP01 Provider/Quality/Outcome | 部分可行 | 先修 PIT 时间语义、能力 vs 实供、成本 envelope、身份/币种/复权、质量门控与 outcome 一致性。 |
| WP02 ECE/股票口径 | 部分可行 | ECE 可独立修；股票必须分离动作与市场分布，补数据 vintage 和目标价 horizon。 |
| WP03 LLM/预算/前端 | 有条件可行 | 先解决原子预算、公开预测 DTO、持仓数量/时间、模型卡公开 API、降级状态。 |
| WP04 六期限底座 | 暂缓 | 先冻结资产预测目标、日历/到期契约、非币种模型范围、迁移和 outcome 生命周期。 |
| WP05 多智能体 DAG | 架构可保留，工程契约不足 | 补节点状态、超时、限流、取消、幂等、预算、证据和合规策略。 |
| WP06/07 RAG/前端 | 暂缓 | 补 RAG PIT/ACL/注入防护、API 类型、Fan Chart 规范、三语和 a11y。 |
| WP08 Crypto 数据 | 暂缓 | 先做特征历史矩阵、订单簿/intraday 策略、源治理、缓存和容量。 |
| WP09 Crypto 模型 | 方法方向可保留 | 先解决联合分布、资产分布、特征可得性和样本预算。 |
| WP10 验证/校准 | 暂缓 | 嵌套 CV、时间块校准、N_eff、基线、显著性和多重比较。 |
| WP11 Crypto 研报/调度 | 依赖上游 | 明确 UTC 锚点、幂等、misfire、迟到数据和合规双视图。 |

## 6. 必须补充的验收矩阵

| 领域 | 最低验收要求 |
|---|---|
| PIT | 未来快照/日线/修订数据不得进入特征；时间戳不得钳制；训练和推理两侧都做时间平移测试。 |
| 预测目标 | 七类资产的 forecast target、price type、currency、quote convention、adjustment、contract identity 有契约测试。 |
| 成本与收益 | 成本只扣一次；毛/净收益、τ、分位数和期望收益口径一致；成本版本可审计。 |
| 联合分布 | 概率、方向概率、分位数和期望收益无矛盾；校准/投影/序列化后仍满足不变量。 |
| 统计验证 | 嵌套 Walk-Forward、时间块 bootstrap、N_eff、基线、CI 下界、多重比较和样本不足降级。 |
| 公开/合规 | research-only 保留已发布预测但不含交易指令；jurisdiction 与 locale 分离；服务端禁止执行。 |
| 预算 | 并发预留、实测核销、失败释放、零超限、零孤儿供应商调用。 |
| DAG | 节点超时、限流、退避、取消、检查点、幂等和部分失败矩阵。 |
| 证据 | 字段级数值、单位、期间、舍入、artifact hash、有效 ID 错值和提示注入对抗。 |
| RAG | 租户、PIT、license、内容 hash、不可信内容处理和持仓脱敏。 |
| 数据/迁移 | Alembic upgrade/downgrade、旧任务/旧报告、迟到/修订、公司行动、停牌退市和到期调度。 |
| 前端 | 公开 API、模型卡、三语、图表 a11y、万级数据性能、到期断开和旧数据降级。 |
| 运维 | 模型/数据/Agent 可观测性、漂移告警、feature flag、shadow/challenger 和回滚演练。 |

## 7. 建议的实施顺序

1. **契约冻结阶段**：产品、量化、工程、合规共同确认 forecast target、PIT 时间语义、成本/净收益/τ、公开预测 DTO、jurisdiction 策略、到期截断和旧 API 兼容。
2. **P0 独立修复**：先做 ECE 黄金测试、持仓快照流程、配置错误、capability/实供分离和现有 LLM 预算基础修复；不等待 P1/P2。
3. **数据与样本预算**：完成七类资产×六期限数据能力矩阵和 Crypto 特征历史清单，明确哪些期限/资产只能输出基线或不可判定。
4. **Schema/API/迁移**：先冻结 `term_forecasts`、状态/reason code、公开模型卡和 forecast API，再并行开发 provider、forecast、agent、frontend。
5. **模型与验证**：非 Crypto 明确训练范围；Crypto 在样本预算通过后再做 Direct Multi-Horizon、嵌套校准和模型卡。
6. **DAG 与前端**：在 Quant 输出稳定后接入多智能体和 Fan Chart，完成预算、取消、引用、合规、i18n、a11y 和 E2E。
7. **影子运行与收口**：按资产日历和 maturity 调度，至少覆盖一个完整短周期反馈回路；长周期在独立样本不足时保持 `NOT_SKILLFUL`，不得用影子天数替代成熟标签。

## 8. 需要产品或技术决策的关键问题

1. 七类资产分别预测什么：标的价、合约权利金、NAV、债券全价、展期 PnL，还是只支持其中一部分？
2. 概率和分位数面向毛收益还是净收益？`τ_h` 如何避免与成本重复扣除？
3. 临近到期的期限是“截断展示”还是“不支持”？产品希望如何呈现 requested/effective horizon？
4. P1 是承诺全资产 calibrated，还是明确交付规则基线/未校准情景区间？
5. 研究/受限模式是否允许公开概率和生成 outcome？公开 DTO 与 candidate-only 字段边界在哪里？
6. 用户辖区由什么字段决定，合规政策版本由谁维护？
7. 多智能体单报告的成本、token、延迟和超时 SLO 是多少？
8. 旧 `/api/v1/stock-analysis` 是保留双写、适配，还是版本化迁移？
9. Crypto 数据源、历史 intraday/orderbook、on-chain 数据和 unlock vintage 由谁提供，License 是否允许研究用途？

## 9. 评审边界

本次评审仅阅读迭代209的 `README.md`、`PLAN.md`、`TODO.md` 以及相关业务代码、测试和门禁脚本；未读取其他评审报告。评审时 TODO 18 项均未勾选，`term_forecasts`、`AssetMultiAgentEngine`、`CryptoDataCollectorV2` 和新前面板尚未实现。未对真实交易所、AkShare、链上数据源或 LLM 供应商发起实时调用，也未执行完整测试套件。因此，报告中的“现状缺陷”均给出了可复核的代码位置；涉及外部数据可得性、历史长度、License 和模型效果的部分，需要在实施前通过真实只读数据探测和离线样本审计确认。
