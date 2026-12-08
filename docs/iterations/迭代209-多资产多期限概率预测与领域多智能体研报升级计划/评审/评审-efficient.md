# 迭代209 需求评审报告（独立评审 · efficient）

> 评审对象：[README.md](/Users/yunjinqi/Documents/new_projects/ai-for-investor/docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/README.md)、[PLAN.md](/Users/yunjinqi/Documents/new_projects/ai-for-investor/docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/PLAN.md)、[TODO.md](/Users/yunjinqi/Documents/new_projects/ai-for-investor/docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/TODO.md)
> 评审基线：`dev` @ `fb9ea90af`（与 README.md:4 声明一致，已核对为当前 HEAD）
> 评审日期：2026-12-07
> 评审方法：只读代码取证（后端 `src/backend/app`、前端 `src/frontend/src`、`scripts/ci`、`config`、`docs/adr`、既有迭代计划）+ 统计/契约推演。**未阅读任何其他针对迭代209的评审报告**（仓库根目录的 `评审-senseNova.md` 未打开），全部结论均由本次独立取证支撑。
> 证据标注约定：每条结论给出 `文件:行号`；无法在代码中确认的推断单独标注为「推断/需实测」（见附录 B）。

---

## 一、总体结论与评级

**评级：有条件通过（Conditional Pass）——P0 修复项可立即开工；P1 需补 3 个前置工作包并修正统计契约后复审；P2 建议拆为独立迭代并先做数据可行性 Go/No-Go。**

一句话结论：这是一份**问题诊断准确率很高、但交付可行性被显著低估**的计划。它对现状的 12 项关键缺陷指控中，10 项完全成立、2 项部分成立（归因位置有偏差），方向判断（量化权威 + LLM 只做归因、六期限统一展示、到期截断、双基准挑战、模型卡披露）符合机构级实践。但计划把"能做出来的概率与区间"当作工程排期问题，而实际上有 **7 个前置条件今天根本不满足**（前瞻交易日历、单 run 单 prediction 的数据库 CHECK 约束、LLM 预算与开关默认值、P2 的外部数据源与许可闸门、引用校验的实际能力、概率与分位数的联合一致性、复权/总回报口径）。这些不补齐，18 项任务里至少 9 项的验收会在中期集中爆雷。

| 阶段 | 评审判定 | 理由 |
|---|---|---|
| P0（WP01–WP03，IT209-01～05） | **通过，可开工**，但范围需扩容 | 缺陷定位准确、改动面小；但漏掉 Brier/BSS 口径冲突、模型配置写权限、FX/期权无日历三个同源问题 |
| P1（WP04–WP07，IT209-06～11） | **需修订后再审** | 6 期限的可判定性依赖日历前瞻覆盖（B1）；一次 run 出 6 期限与现有约束冲突（B2）；多智能体 DAG 与预算/开关默认值冲突（B3）；统计契约存在不自洽（B6/B7） |
| P2（WP08–WP11，IT209-12～16） | **建议拆出为迭代210** | 所需数据项约 19 类中 17 类在本仓零采集代码，且需按 ADR-012 走许可登记（B4）；P2 的交付确定性目前主要由外部数据可得性决定，不由代码能力决定 |
| 收口（IT209-17/18） | **验收标准不可测** | §6.3 的"100% 拦截"与"哈希 0 变化"缺少可测定义与对抗夹具清单；TODO 门禁链与 CI 实际门禁不一致（见第八节） |

---

## 二、需求前提核实（逐条取证）

计划的立项背景是全部决策的地基，因此先逐条判定真伪。

| # | 计划断言（出处） | 判定 | 代码证据 |
|---|---|---|---|
| 1 | 四类非股 Provider 的 `capabilities` 与 `_required_capabilities` 命名不一致，导致硬拒绝（README:15，PLAN WP01.1） | **成立（4/6 资产）** | `plugins/base.py:588-595` 必填集 vs `providers/akshare.py:887/1008/1126/1219` 声明集；拒绝路径 `plugins/base.py:99-103 → :121 "REJECTED"`。fund 缺 `official_nav`、fx 缺 3 项、option 缺 3 项、crypto 缺 2 项；**bond/futures 两侧一致**（`:641/:430`），故"6 类全部被拒"不成立 |
| 2 | Provider 返回后用 `now(UTC)` 覆盖 `observed_at`，被 cutoff 过滤清空（WP01.3） | **成立（期权/加密必中，债券条件性）** | 过滤在 `providers/akshare.py:184`（`observed_at > cutoff_at: return`）；option `:1152`、crypto `:1246/1248` 取 `_now_utc()`（`:80-81`）；bond `:604-606` 用"到期日 00:00"故条件性触发；fund `:932`、fx `:1040`、futures `:431` 不受影响 |
| 3 | `cost_snapshot` 无写入方 → 到期评估 100% `OUTCOME_COST_SNAPSHOT_MISSING`（WP01.4） | **成立** | 错误码 `outcomes.py:413,489`；唯一写入方 `orchestrator.py:2242/2358 → :2211` 读 `raw_fields[asset_type]["cost_snapshot"]`，而 `providers/`、`importers/` 全目录无该键产出 → 恒为 `{}`。可复用 `asset_spec_service.py:22-60,229-246`（已含 `commission_rate/commission_fixed/margin_rate/contract_multiplier`） |
| 4 | 期货 Provider 仅查中金所（WP01.2） | **成立，但仓内已有素材** | `providers/akshare.py:361` 类注释即 "CFFEX futures"、`:405` 仅 `futures_contract_info_cffex`、`:420/426` 硬编码 `CFFEX`。但 `app/data_fetch/scripts/futures/weekly/` 下已有 shfe/dce/czce/ine/gfex 五个采集脚本；`futures.roll_aware_pnl` 只在 `plugins/base.py:403` 作为声明的 outcome 键出现，**无实现**，无主力连续代码 |
| 5 | 纯碱 `sa` 误写"按股票资产处理"（WP01.2 / IT209-01） | **缺陷成立，但定位与修法不成立** | `config/ai_research_profiles.yaml:405,433,456-457`。但该文件由 `app/services/ai_strategy_research_config_profiles.py:23` 读写、属**迭代196 的 AI 策略生成域**（Backtrader profile 存储），`asset_research/` 全目录不引用它；且该服务会 `yaml.safe_dump` 覆写文件（`:252-253`）→ 手改文案不是持久修复。profiles 是含 `id: '10'`、`'10-2'`、`profile`、`default-a-share-daily` 的**运行时列表**，无 `asset_type` 键 |
| 6 | 股票/非股"两者均用单期限 20 日 + 硬编码伪概率（如 0.58/0.18/0.24，或和 >1 的独立 Sigmoid）"（README:13） | **部分成立，归因错位** | `0.58/0.18/0.24` 只在**非股** shadow head：`plugins/base.py:488-492/533-541`（且三者之和 = 1.0，问题是"规则查表而非模型输出"，不是"未归一"）；独立 Sigmoid 和 >1 才是**股票**问题：`stock_signal/decision_policy.py:99-101`（`buy=σ(2.7t…)`、`sell=σ(−2.7t…)`、`watch=clamp(1−\|buy−sell\|)`，三者和可达 1.8）。股票侧期限：特征仅 20 日（`stock_signal/features.py:174-181`）、判定仅 20（`outcomes.py:195-210`），但 DB 结果列已有 1d/5d/20d（`schemas/stock_signal.py:44-46`）→ "只有 20 日"不准确 |
| 7 | `llm_report_generator.py` 在编排器中未被调用；10 余章节输出重复占位（README:14） | **成立** | `orchestrator.py` 无 import/调用，全仓仅 `tests/asset_research/test_llm_report_generator.py` 引用；`llm_provider.build_asset_research_llm_call:52` 在 app 内亦零调用方。占位重复：`reports.py:168-183` 除 2 个章节外全部返回同一段 `standard_text`，章节规模 bond14/fund15/futures13/option13/fx11/crypto12（`reports.py:19-110`） |
| 8 | 股票 13 阶段全串行、忽略模块裁剪与多语言（README:14） | **成立（13 阶段属实，串行在 analysis_engine）** | `stock_analysis/pipeline.py:131-145` `stage_order` 13 项；真正的串行 LLM 在 `analysis_engine.py:183-209`（for 循环 `await self._call_stage`，无 gather，超时即 break），角色清单 `:37-125`。`params.language`（`schemas/stock_analysis.py:88`）在 app 内**零引用** → 语种入参确实被忽略；`selected_modules` 仅塞入 prompt（`analysis_engine.py:390`）不裁剪阶段 → 部分成立 |
| 9 | `evaluation.py` 的 ECE 存在数学计算错误（README:15） | **成立，且比描述更严重（4 处偏差）** | `evaluation.py:249-267`：只把**命中样本**入箱（`:259`）→ `mean_accuracy` 恒为 1.0（`:265`）；分箱用"真实类概率"而非主类置信度；`:266` 已按 `\|B_m\|/N` 加权后 `:267` 又取 `mean` → 双重归一；`baseline_probability` 参数被 `del`（`:254`）形同虚设。单测仅 `tests/asset_research/test_evaluation.py:67` 断言 `>= 0`，无数值用例 |
| 10 | 前端选 FLAT/LONG/SHORT 必现 `POSITION_CONTEXT_INVALID`（WP03.3） | **成立** | 前端只传 `position_context`（`AssetAnalysisPage.vue:48,783-790,1045`），全文件 `position_context_snapshot_id` 0 命中；后端 `orchestrator.py:2870-2873`：`snapshot_id is None and requested != "UNKNOWN"` → 抛错。后端已有 `POST /position-contexts`（`api/asset_research.py:239-241`）与创建请求 schema（`schemas/asset_research.py:825-831`），前端 `api/assetResearch.ts:219-225` 也已有字段 → 缺的只是前端封装与调用顺序 |
| 11 | 模型卡硬绑 `null`（WP03.3 / IT209-05） | **成立，但根因是缺公开端点** | `AssetAnalysisPage.vue:297-300` 写死 `:model-card="null"`；`ModelCardPanel.vue:13-38,54-56` 本身可渲染真实数据。后端只有 `GET /admin/model-cards/{registry_id}`（`api/asset_research.py:570-581`）且 `Depends(require_data_admin_user)`，公开 decision 契约无模型卡字段 → **需要新增普通用户可读端点并做鉴权设计**，不是简单"接一下" |
| 12 | 缺 Crypto/Fx/Fund/Option 四个专属面板（WP07） | **成立** | `components/asset-research/` 仅 `BondPanel.vue`(57)、`FuturesPanel.vue`(59)、`ModelCardPanel.vue`(70)；页面只渲染 futures/bond（`AssetAnalysisPage.vue:288-295`）而支持 6 类资产（`:688`） |
| 13 | 预算护栏硬编码 `used_tokens=0`（WP03.2） | **成立，但上限并非硬编码** | `llm_report_generator.py:60-64` 确以 `used_tokens=0` 起算；上限来自 `settings/asset_research.py:197-238` 可配（30000/100000/1000000 tokens，$0.1/$1/$10） |
| 14 | 需四级安全降级、真实累计、Prometheus 成本指标（WP03.1/3.2） | **成立，均为新能力** | `llm_guardrails.py` 只有 3 个函数（`check_token_budget:49`、`check_cost_budget:69`、`fallback_reason_for_error:89`），其 reason 枚举是**原因分类而非降级级联**；`AICallLog`（`models/ai_call_log.py:28-45`）有 token/cost/时间但**无 asset_type/canonical_id 维度**；Prometheus 已注册 tokens/cost/fallback 三个 series，但 `record_asset_research_llm_cost_usd`（`middleware/metrics.py:699`）在 app 内零调用 → cost 指标恒 0 |
| 15 | 6 期限映射器需新增（PLAN §2 / WP04） | **部分成立：现有能力已覆盖一半** | `asset_research/calendar.py` 已存在（160 行），`resolve_horizon_maturity:29` 已按 `HorizonSpec.unit` 支持 `CALENDAR_DAY:45 / CALENDAR_HOUR:56 / 会话日历:91`，`HorizonSpec.unit` 已含 BOND_SESSION/FUND_VALUATION_DAY/FX_SESSION 等 7 种枚举（`schemas/asset_research.py:349-357`），`plugins/base.py:1284-1302` 已按资产映射 unit/calendar_id |
| 16 | 需要 Alembic 迁移以支持"分期限 `AssetSignalOutcome`"（WP04 / IT209-06） | **部分成立：outcome 侧已有 horizon 维度** | `models/asset_research.py:811-872` 的 `AssetSignalOutcome` 已有 `horizon_code:850`、唯一约束 `(prediction_id, horizon_code, outcome_kind, evaluator_version):816-822`、索引 `:823-831`；`AssetModelRegistry:873-885` 唯一键也含 `horizon_code` → 真正的迁移阻塞在 run 侧（见 B2） |
| 17 | 引用校验能拦截概率篡改（§6.3） | **不成立** | `citation_verifier.py:46-52` 只判 `evidence_ids` 非空且 ∈ 允许集，允许集来自 payload 自身（`allowed_evidence_from_payload:101-113`，**自证**）；`verify_public_payload:70-98` 只做候选键黑名单递归（`:116-135`）。无任何数值比对 → 现状无法拦截篡改，计划也未给出实现设计 |
| 18 | "7 类资产"（README:11） | **口径需说明** | `asset_research` 现仅 6 类（`AR/types.py:18` Literal，前端 `api/assetResearch.ts:3` 同样硬编码），股票是本次新增（无 `plugins/stock/`，只有 `stock_compat.py/stock_dual_write.py/stock_reconciliation.py`） |

小结：**计划的"病历"基本可信**，这是它最大的优点。但有两类系统性偏差：一是把"非股 shadow 规则"与"股票 Sigmoid"混为一谈，导致 WP02 的修复目标与真实缺陷错位；二是把**已有可复用基建**（HorizonSpec 多单位日历、`AssetSignalOutcome.horizon_code`、asset_spec 成本字段、purgedcv 封装、5 个期货交易所采集脚本）当作全新建设，从而低估复用价值、高估新增工作量，同时漏掉了真正的阻塞点。

---

## 三、阻断级问题（B1–B7：不解决则迭代目标无法达成）

### B1　六期限的"可判定性"取决于前瞻交易日历，而当前数据源只给当年日历

`calendar.py` 的设计文档明确拒绝工作日推断（`:3-7` "must not infer exchange, NAV or FX sessions from weekdays"），会话类期限必须来自快照里冻结的 `raw_fields.calendar.sessions`（`:68-92`），覆盖不足即返回 `COMMON.CALENDAR_UNAVAILABLE`（`:104-126`）且**结果记录不可领取**。

问题在于 provider 侧唯一的日历来源是 `ak.tool_trade_date_hist_sina`（`providers/akshare.py:396/565/872`），且：

- 三处分别把同一份 A 股日历贴上 `calendar_id="CFFEX"`（`:420`）、`"SSE_BOND"`（`:626`）、`"SSE_FUND"`（`:876`）——与 `plugins/base.py:1294-1301` 期望的 `FUTURES_DEFAULT/OPTION_DEFAULT/BOND_DEFAULT` 及真实交易所日历都不匹配，一旦按 WP01.2 扩展到 SHFE/DCE/CZCE/INE/GFEX，会直接命中 `CALENDAR_ID_MISMATCH`（`calendar.py:71-77`）；
- **fx / option / crypto 三个 provider 完全不产出 `calendar` 字段**（`:936/:1056/:1169` 类体内无该键）→ FX（`FX_SESSION`）与期权（`TRADING_SESSION`）的 20 日结果今天就不可判定，遑论 365 日；
- 商品期货有夜盘，"一个 TRADING_SESSION ≠ 一个自然交易日"，而 `calendar.py:131-135` 把 session 折叠为 `close_at`/日期，计划 §2 又把 1d 定义为"1 个完整交易日（`1T`）"，两套语义需要显式统一。

**推断/需实测**：Sina 该接口按自然年发布日历，故 12 月上旬剩余未来会话数远小于 21，30d/90d/180d/365d 在年末必然解析失败；1 月起缓解。**这一"季节性不可判定"必须实测确认**，但结构性结论（缺少跨年、跨交易所的日历前瞻源）不依赖该次实测。

计划要求的"一次运行产出 6 个期限并逐期限到期计分"因此无法闭环。**必须新增工作包**：把交易日历纳入数据中台的版本化日历仓（本仓已有 `models/market_data_platform.py:1146` `md_calendar_snapshots` + `:1231` `md_calendar_events` + `:362` `md_calendar_import_locks`，带 sha256 与来源治理状态），为 7 类资产场所建立 ≥ 365 天前瞻覆盖 + 次年日历导入 + 缺覆盖时的显式 `EXPIRY_CAPPED/CALENDAR_PENDING` 展示策略，并让 provider 从平台日历而非实时 akshare 取数。这也是唯一能让 §6.3 的"时间平移篡改测试"有意义的前提。

### B2　"一次运行产出 `term_forecasts` 列表"与数据库 CHECK 约束直接冲突

`models/asset_research.py:607-613` 的 `ck_asset_run_prediction_terminal` 规定：`status='SUCCEEDED'` 的运行必须挂**恰好一个** `prediction_id`（单列，非链接表），且非终态运行该列必须为 NULL。而 `AssetSignalPrediction:655` 一行只有一个 `horizon_code:757`。于是"1 次任务 → 6 条期限预测"在当前约束下**只有两种出路**，计划均未选定：

1. 6 次运行（成本×6、快照×6，直接违背 WP04 "一次运行产出完整 `term_forecasts`"，且让 §6.1 "禁止继续膨胀 orchestrator" 更难满足）；
2. 改约束 / 引入 run↔prediction 链接表 → 触及 MySQL、PostgreSQL、**SQLite 三方言**（SQLite 的 CHECK 不可 ALTER，迁移要重建表），叠加 ADR-009 的线性单 head 迁移链（当前 88 个迁移、head `20261106_akshare_run_coordinator_claims`）与 192 P5 已要求的 downgrade/forward-repair 演练。

计划把这件事写成"扩展 Pydantic Schema 与 Alembic 迁移支持 `term_forecasts`"（IT209-06），**严重低估**。同时 TODO 的门禁链里没有 `check_alembic_heads.py`、`check_migration_safety.py`、`check_orm_schema_drift.py`，而这三项都是会拦住该改动的既有 CI 门禁。

另一个未提及的连带影响：晋升范围 `PromotionScope` 与 `AssetModelRegistry` 唯一键都含 `horizon_code`（`schemas/asset_research.py:411`、`models:878-885`）→ 每资产 × 6 期限 × 每信号头都要独立积累 T2 证据，**模型晋升面扩大 6 倍**，这是治理成本，必须在计划里量化。

### B3　多智能体 DAG 与现网 LLM 预算/开关默认值冲突，交付即静默回退

`settings/asset_research.py` 的现实约束：

- `ASSET_RESEARCH_LLM_REPORT_ENABLED = False`（`:166-169`）、`ASSET_RESEARCH_LLM_MODEL = ""`（`:171-174`）→ `llm_provider.py:58-59` 直接返回 `None`，整条 LLM 链路默认双关；
- `ASSET_RESEARCH_LLM_MAX_TOKENS = 6000`（单次输出，`:191-196`）、**per-task 30,000 tokens / $0.10**（`:198-224`）、**daily 100,000 / $1.00**（`:205-231`）、**monthly 1,000,000 / $10.00**（`:212-238`）。

按计划拓扑估算每份研报的调用数：Wave1 3–4 + Wave2 2×(1~3 轮) + Wave3 1 + Wave4 3+1 ≈ **10–16 次**。若单次输出仍取 6000（输入按现有 prompt 量级 3–6k），单份即 80k–160k tokens —— **超 per-task 上限 30k 的 3–5 倍**，`check_token_budget` 会稳定判定超预算并走 `BUDGET` 回退（`llm_guardrails.py:49,89`）。即便预算放开到字段允许的最大 200k/日 5M/月 50M/$100 每单，也需要**明确的产品与费用决策**（月产能、成本归属、是否按用户配额）。计划一方面要求 WP03.2 把预算"绑定真实累计消耗"（即收紧），一方面要求 WP05 上线一个成本结构完全不同的引擎，两者相互抵消，属于**自相矛盾的需求**。

必须补：(a) 每角色 token/成本模型与单份研报目标成本；(b) 预算默认值变更清单（含是否维持 `LLM_REPORT_ENABLED=False`）；(c) 深度档位（快速/标准/深度）到 token 的映射；(d) LLM 侧并发闸门——`concurrency.py:25-61` 只管**数据源采集**，不管 LLM；worker 并发 4（`settings:53-58`）× 单任务 13 路 gather 可产生约 50 路并发调用，而 lease 仅 900s（`:39-44`），13 次 × 现有 60s/次超时上限 ≈ 780s（`analysis_engine.py:205` 现有形态），**贴边甚至越界**，需要 DAG 级超时、心跳续租或分波次持久化。

### B4　P2 的数据前提有 17/19 类在本仓零采集代码，且未纳入许可闸门

逐项核查（WP08/WP09 清单）：

- **已有**：Binance 公开档 `data-api.binance.vision` / `data.binance.vision` 的 1d/1h K 线（`app/data_fetch/providers/binance_vision.py:27-28,50-60`，含 `TAKER_BUY_VOLUME/TRADE_COUNT`，落库 `binance_to_mysql.py:26-57` 30 个 USDT 对、脚本 `scripts/cryptos/daily/crypto_daily_market.py:26-33` since 2017-08-01）；OKX **单点 ticker**（`providers/akshare.py:1195,1200-1250`，仅一档 bid/ask/bidSz/askSz，`history_rows=[]`）；域名白名单与重试（`providers/base.py:13-21` NetworkPolicy，crypto 现只允许 `www.okx.com/aws.okx.com`）；质量纯函数 `plugins/crypto/market_quality.py`（118 行，含 ≥2 venue、深度加权 composite_mid、depeg_bps）。
- **可扩展**：4h K 线（`INTERVAL_MS` 已支持，但 `market_data/dataset_contracts.py:23` `_BAR_FREQUENCIES` **无 "4h"**，且 `crypto.range` 契约为 `frequencies=("1d",)`、`status=unconfigured`、`SOURCE_ROUTE_UNCONFIGURED`，`:954-964`）；多年 backfill；多 venue 白名单扩展。
- **完全缺失、需新接外部源**：资金费率(8h)、期现基差、OI 历史、多空账户比、清算带、BTC/ETH 期权 IV/DVOL、MVRV Z-Score、SOPR、活跃地址、交易所净流、巨鲸集中度、代币解锁日历、质押率/通胀、稳定币总市值、BTC Dominance —— 全仓对 `funding/basis/onchain_regime` 只有**占位字段**（`schemas/asset_research.py:647-649`）、**读不存在的字段**（`plugins/base.py:787-790`）、**空章节**（`reports.py:101-103`）与**不支持码**（`registry.py:52` `CRYPTO.ONCHAIN_UNSUPPORTED`）。

两个后果：其一，P2 的进度实际由"能否拿到合规、可回溯、有 `finalized_at` 的外部数据"决定，而不是由开发排期决定，把它塞进同一个迭代使 P0/P1 的验收节奏被拖住；其二，**ADR-012 已强制**"每个 provider 声明 source ID / allowed hosts / network policy / capability，经 `ApprovedManifestImporter` 带证据 URI+hash 导入，许可检查在采集前、研报前、导出前、保留前四道执行"，计划对新增 3–5 个数据源**完全没有许可与审批工作包**。附带一条：`binance.com` 主站 / Coinbase / Deribit / Glassnode / CryptoQuant / Coinglass 在本仓零客户端；兄弟目录 `../opendata`、`../bt_api_okx`、`../bt_api_binance`、`../binance-public-data` 确实存在，但本仓只有 `market_data/opendata_provider.py` 走 HTTP 引用 opendata，交易所侧零跨仓引用 → "复用生态内交易所公开行情能力"是**新增跨仓依赖**，需要明确是引用还是复制（当前无 submodule 机制）。

**建议**：P2 独立成迭代，前置一个 1–2 周的数据可行性 spike（逐源验证：历史起点、频率、是否有 8h funding 序列、OI 保留期、链上指标免费口径与 `finalized_at` 语义、许可条款），按结果做 Go/No-Go，并把"有源/无源"直接映射为 `ReasonCode` 与研报空态，而不是承诺全量特征。

### B5　"citation_verifier 必须 100% 拦截"目前无实现路径，且 100% 本身不可测

见核实表 #17。要达成计划意图，至少需要三层新机制，而计划只给了一句"强化 `citation_verifier`"：

1. **来源侧**：允许集必须由冻结快照/预测头的字段构造（而非从 payload 自证，`citation_verifier.py:101-113` 的现有做法等于让被校验者出考题）；
2. **数值侧**：把每个公开标量绑定到 `(field, value, unit, evidence_id, hash)` 五元组，正文数字解析后逐字段比对（含单位/百分比/倍数换算，例："上涨概率 62%" vs `up_probability=0.62`）；
3. **判定侧**：把"100% 拦截"改写为**可测属性**——给出一份枚举完备的对抗夹具目录（数字篡改、单位改写、跨期限错配、伪造 evidence_id、缺失引用、语种内数字格式差异），要求夹具 100% 拦截 + 属性测试（如 hypothesis，仓内已有 `.hypothesis/`），而不是对任意文本声称 100%。

同时要承认一个数学事实：LLM 可以生成不含数字但方向性误导的表述，纯数值一致性校验挡不住；因此必须叠加"动作语义不变"的既有门禁（ADR-013 要求"注入冲突文本后，页面/API/PDF 仍等于发布决定"），并把它显式写进 IT209-17。

### B6　概率与价格分位数之间没有联合一致性约束，两个头可以互相打脸

`HorizonForecastPoint`（PLAN §2）同时要求：三分类概率严格归一（`|P_up+P_flat+P_down−1| ≤ 1e-6`）与分位数单调不交叉（`P10 ≤ P25 ≤ P50 ≤ P75 ≤ P90`）。§6.3 也只测这两条**各自**的不变量。但计划让概率来自 GBDT 三分类头、分位数来自另一条"HAR-RV/GJR-GARCH 波动率 + 标准化收益分位数回归"路径（WP09.2），二者由不同模型、不同损失、不同校准器产生，**没有任何约束保证它们描述同一个分布**。后果是研报会出现自相矛盾的头条：`up_probability=0.70` 而 `P50 < 现价`，或 `P10..P90` 区间宽度对应 σ=40%/年而 `expected_volatility_annualized` 写 25%/年 —— 这恰好复刻了计划自己批评的"股票目标价自相矛盾"（WP02.3），只是换了层级。

需要补的联合不变量（可直接写成 §6.3 的属性测试）：

- `P_up ≤ P(R>0) ≤ 1 − P_down`（即 `directional_up_probability` 必须落在由三分类推出的区间内）；
- 由分位数线性插值得到的 `ĤF((1±τ)P_t)` 与 `P_up/P_down` 的偏差不超过给定容差（例如 0.10，超出即判定为不一致并降级）；
- 波动率与区间自洽：`(ln P90 − ln P10) / (z_0.90 − z_0.10) ≈ σ̂_{t,h}`（同一条分布的两种表述）；
- `P50` 与"期望净收益"同号或显式说明差异来源。

口径层面另有三处必须钉死：(1) `up_probability` 用 $R^{net}$ 而 `directional_up_probability$ 用 $R$（PLAN §2 原文），净/毛混用会破坏归一自洽；(2) $\tau_h=\max(c_{rt},0.25\sigma_{1d}\sqrt{h})$ 中的 $h$ 未声明单位（自然日 or 交易日，二者对 365d 差 1.4 倍），且既然 $R^{net}$ 已扣成本，再以 $c_{rt}$ 作为中性带下界有重复计成本之嫌；(3) `expected_volatility_annualized` 未声明年化因子——加密应 $\sqrt{365}$、股票/期货应 $\sqrt{N_{\text{session}}}$，混用引入约 20% 的系统性偏差（$\sqrt{365/252}-1$）。

### B7　复权 / 总回报基准完全缺失，长周期价格扇形会系统性错价

计划通篇用"未来价格分位数 $P_{10}..P_{90}$"，但从未声明每类资产的**价格口径**。这是一个会直接产生错误结论的需求缺口：

- 股票：分红除权使不复权价格在除息日跳空。若用不复权价训练，长周期分位数被除息日"人为下跌"污染；若用后复权，`P50` 不是用户在行情软件看到的数字；若用前复权，历史窗口每日漂移，`probability_artifact_hash` 不稳定。
- 债券：单券价格被 pull-to-par + 票息主导，365d 的"价格扇形"几乎必然向下收敛到面值，与"涨跌概率"直觉冲突；债券真正有信息量的是 YTM/利差分布（计划的智能体矩阵写了 YTM/YTW/DV01，输出契约却是价格分位数）。
- 基金：单位净值 vs 累计净值 vs 复权净值，分红与折算使三者分叉。
- 期货：单合约 365d 大概率已到期（`EXPIRY_CAPPED`），跨期视图需要**展期收益**（roll return），而 `futures.roll_aware_pnl` 无实现。
- 期权：合约价格的分布对用户的决策含义远弱于标的价格分布；仓内现有头其实已经区分了 `option.underlying_direction / iv_direction / exact_contract_net_profit`（`plugins/base.py:471-532`），新契约若统一为"该资产价格"反而是语义倒退。

仓库既有约定也要求这件事必须写明（AGENTS.md「Historical Data Recovery」：保留源业务日期、观测时间、**复权基准**、指标语义与原生单位）。**建议**：在 `HorizonForecastPoint` 增加 `return_basis`（`PRICE_RETURN | TOTAL_RETURN | ROLL_ADJUSTED | YIELD`）、`adjustment_rule_version`、`coupon_or_dividend_treatment` 三个必填字段，并规定每资产的默认口径与前端展示标注；概率与分位数必须同口径。

---

## 四、重大风险（M1–M13）

**M1　"消除双轨"的需求可能造出第三轨。** 计划一边批评股票/非股割裂，一边在 WP04 新建 `term_forecasts` 结构（与既有 `PredictionHead` + `HorizonSpec` + `AssetSignalOutcome.horizon_code` 平行）、在 WP05 新建 `AssetMultiAgentEngine`（与既有 13 阶段股票引擎平行）、再新增 `plugins/stock/`（与 `stock_signal` 决策策略平行）。**建议**：六期限用现有 `horizon_code` 取值集表达（现在是自由字符串，默认 `"standard"`，`schemas:855/866`），分位数作为 head 的新输出字段而非新结构；并给出"股票三处来源（`stock_signal` 1d/5d/20d、`stock_analysis` 报告、`asset_research` 六期限）在同一页面共存时谁是权威"的显式裁决，以及 192 P5 已建立的 OFF/SHADOW/ENFORCE 双写 + `DEFECT=0` 对账流程是否复用（注意 `stock_dual_write.py` 当前 `dual_write_mode="OFF"` 且除测试外无调用方）。

**M2　与迭代191/192/196 的承接关系缺失。** 迭代192 的 PLAN §1「191 尚未实现的关键清单」里已逐条列有：token/金额预算、四级降级实测、引用级事实校验、原子 claim 验证、模型卡与影子 cohort、purge/embargo/walk-forward/CPCV/bootstrap、债券/基金/期权/外汇/数字货币专属面板、真实日历与成本。209 把其中多项作为**新发现**提出，却未标注"这是 192 未完成项的续作"，也未说明为何现在能做而当时未完成；WP05 的 7×4 智能体矩阵与 191 的六份资产设计文档（`docs/iterations/迭代191-AI多资产分析研究与设计/01-AI债券 … 06-AI数字货币`）也未做去重声明。同时计划未引用**直接相关的三条 ADR**：ADR-011（purgedcv 选型与封装位置——计划 WP10 实际应复用 `evaluation.py:89-125 walk_forward_folds`，其签名 `purge_horizon/embargo` 与 PLAN:170 完全一致）、ADR-012（数据源许可登记）、ADR-013（**"确定性渲染仍是受支持的生产路径"**——WP05 把 LLM 多智能体提升为主路径，是对 ADR-013 决策的反转，需新 ADR 或状态变更，而不是仅在迭代文档里写一句"四级降级兜底"）。

**M3　概率归一化的历史可比性与断点披露。** 把 `decision_policy.py:99-101` 的双 Sigmoid 改成 softmax/有序 logit 是正确方向，但它同时改变 `stock_signal_predictions` 三列概率的语义与 20 日胜率口径。既有表已为可复现性预留 `decision_policy_version / feature_version / model_version / policy_snapshot_json`（190 PLAN §3.1），且 `prediction_key` 由这些版本参与哈希 → 必须显式 bump 版本、在质量成绩单上标注"口径断点，前后不可比"，并规定旧数据不回算。计划完全未提。同理，若中性带从现状的"严格 0.5%"（`plugins/base.py:473-475`）改为 $\tau_h=\max(c_{rt},0.25\sigma\sqrt h)$，`target_spec_version` 与 `scoreability_rule_version` 都必须升版，否则 `AssetSignalOutcome` 的 `evaluator_version` 会污染历史计分。

**M4　模型卡与"历史成绩单"存在鸡生蛋死结。** `model_cards.py:11-26` 的 `ModelCard`（12 字段）全仓**无构造调用方**；`model_governance.py:119-143` 从 `AssetModelRegistry.metrics_json` 投影，缺失即回退 `"0"*64`，而 `promotion.py:94` 拒绝该哨兵值。真实样本外指标要等期限到期——365d 意味着**一年后**才有第一个成熟样本；而计划一边把 `ASSET_RESEARCH_SCHEDULE_ENABLED` 保持默认 `False`（`settings:22-25`，即到期计分 worker 根本不开），一边要求 IT209-05"接入真实模型卡"、IT209-16"每日 UTC 00:10 影子评估"。**建议**：(a) 明确验收需要开启哪些开关、以及开启本身的审批；(b) 把"离线历史重放 walk-forward 证据"作为模型卡的首批数据来源（不等到期），(c) 前端明确"空态即证据"的设计（无成熟样本时显示 `INSUFFICIENT_MATURITY` 而非 0%），这条其实 190 PLAN §3.3 已有先例（分母为 0 时返回 null 而非 0%），应显式继承。

**M5　大文件棘轮把 P0/P1 变成"先分解、再新增"。** `large_file_ratchet.py:26` 的**新文件上限是 1000 行**（计划 §6.1 写"600 行"，与实际脚本不符；600 只能是自设目标）。真正的问题是既有基线已把主战场堵死：`providers/akshare.py` 1310/1310、`schemas/asset_research.py` 1300/1300、`AssetAnalysisPage.vue` 1512/1512、`stock_analysis/pipeline.py` 1124/1124 —— **四者零余量**；`orchestrator.py` 仅 18 行余量（3026/3044）；`models/asset_research.py` 现 978 行且**未入基线**，一旦超过 1000 立即失败。基线刷新必须 `ALLOW_BASELINE_UPDATE=1` 且经 CODEOWNERS 评审（`baseline_update_guard.py:1-16,40-46`，正是 193 审计 C10 针对的"同 PR 抬基线"防线）。**结论**：WP01/WP02/WP03/WP04/WP07 每一个都以"先做分解切片"为前置，计划应显式加入一个"目标文件预分解"工作包并给出新模块切分方案，否则会撞上不可评审的基线抬升。

**M6　依赖引入的真实成本被忽略，且存在更省的路径。** 好消息：`purgedcv>=0.1.0` 已是**核心依赖**（`pyproject.toml:39`，prod lock `:248` purgedcv==0.1.3），且 `evaluation.py:18-125` 已封装 `WalkForwardSplit` → WP10 不需要新增依赖，只需要复用（计划把它当新能力描述）。坏消息：`lightgbm`、`arch`(GJR-GARCH)、`mapie`/`venn_abers` 在两个 lock、requirements.txt 与所有清单里 **0 命中**，而 `check_deps_sync.py:35-56,270-326,386-415` 要求每条直接依赖在 prod lock 中恰有一条精确 `==` 钉定、`requirements.txt` 与 core+extras 键集合逐条相等、lock 头必须 `--python-version 3.11`（`:240`）→ 新增 1 个依赖 = 至少改 3 处 + 重生成 lock，另需过 `pip-audit`/`npm_audit_ratchet`、bandit、以及 192 已建立做法的**依赖许可审计证据**。更省的建议：概率头用已在 lock 中的 `scikit-learn 1.9.0`（`HistGradientBoostingRegressor(loss="quantile")` 做 direct multi-horizon 分位数、`IsotonicRegression` 做保序投影），HAR-RV 用 `statsmodels 0.15.0`，GJR-GARCH 降级为 HAR-RV + EWMA（计划 WP09.2 本就并列了这两者），CQR 残差修正自实现（约 100 行、可单测），并显式声明 `numpy/pandas/scipy/scikit-learn/statsmodels` 为直接依赖（目前 numpy/pandas 只在 `backtrader` extra：`pyproject.toml:76-80`，scipy/sklearn/statsmodels 仅作为 purgedcv 的传递依赖出现在 lock `:158/:234/:311` —— **直接 import 传递依赖本身就是一种脆弱性，应顺手收口**）。

**M7　合规双视图与现有 fail-closed 政策的张力。** `compliance.py:41-53` 是**服务端持有、无请求参数**的设计（注释 `:22-26` 明确"浏览器不能声称另一地区来获取 FX/crypto 方向"），默认 `CN` + `directional_fx_crypto_enabled=False`（`settings:60-69`）→ 现状是所有 crypto/fx 公开结论恒 `REGION_RESTRICTED`（`decision.py:179-184`、`plugins/base.py:317`）。而计划一方面声称"在 CN 环境下对 FX 与数字货币提供客观概率分布研究视图"，一方面要求"禁止出现 BUY/SELL/OPEN 词"——**后者在仓内完全没有实现**，且 `decision.py:85-100` 现在正是主动产出 `"BUY"/"SELL"/"OPEN"` 这些词。若不先定义"方向性建议"与"概率披露"的分级政策（哪一类在 CN 可见、以什么字段名/文案呈现、如何进入 `frozen_context` 参与预测身份），会出现两种坏结果：闸门一刀切导致研报全空，或为了让页面有内容而放开默认开关。另需注意 `AssetAnalysisPage.vue:1045` 提交的是 `position_context`，前端任何"地区切换"都与服务端政策设计相冲突。**建议**：新增 ADR 定义分级，并把 IT209-16 的验收写成矩阵：{CN, 非CN} × {crypto, fx, 其他} × {研究视图, 全视图}，逐格给出预期输出与文案白名单。

**M8　多智能体产物缺版本化身份，与 PIT/哈希门禁互斥。** 既有契约要求预测身份由 `source_snapshot_hash / feature_version / policy_version / model_version / calibration_artifact_hash` 参与（`schemas:363-380`、`models:695-705`）。LLM 研报要能被到期审计、被 §6.3 的哈希不变测试覆盖，就必须把 `agent_topology_version`、每个角色的 `prompt_hash`、`model/provider/temperature/seed`、辩论轮数、locale 全部纳入一个 `report_llm_manifest_hash`，否则"篡改 cutoff 后数据 → 预测哈希 0 变化"这一门禁对 LLM 部分根本无法定义。计划只写了 citation 校验，没写这条。

**M9　长周期的统计可行性与计划自己的阈值互相打脸。** WP10 一面承认"单币种 4 年历史只有约 4–8 个完全不重叠的 180d/365d 独立周期"，一面设"样本外 BSS>0、ECE ≤ 0.06"的全期限目标。在 $N_{eff}=4\sim8$ 上，ECE 与 BSS 的标准误都大于阈值本身，任何达标或不达标都是噪声。**建议**：把阈值改为样本量条件式（例如 $N_{eff}\ge 30$ 才允许显示校准指标，否则输出 `INSUFFICIENT_EVIDENCE` + 先验宽区间）；小样本 ECE 用等分位数分箱（equal-mass）或自适应直方图替代等宽 10 箱；跨币种池化必须处理币种间相关（共享 BTC β 与市场状态），$N_{eff}$ 应按 block/cluster bootstrap 或市场状态分层计算，而不是把各币种独立样本数相加；"单币种样本权重上限 ≤ 25%"对 5–10 个币的池子等价于让少数币主导，需要给出池内币种清单与相关性诊断。另外 30d 以上概率的"技能"在学术上本就极其微弱，计划应把"诚实展示无技能"作为一等交付物（WP10.3 已部分做到，建议提升为验收项而非例外）。

**M10　WP02 的统计修复范围不足：Brier/BSS 现网两套口径不一致。** `evaluation.py:225-228` 的多类 Brier 是**求和未除类别数**，而 `orchestrator.py:1388-1395` 同一指标**除以 `len(label_names)`**；基准侧 `evaluation.py:231-233` 只取 `labels[0]` 单列计算，与 `_brier` 量纲不匹配，导致 >2 类时 `brier_skill_score = 1 − brier/base`（`:156`）系统性偏低，而 orchestrator 用的是 `1/len(labels)`（`:1398`）。计划把 WP02 限定在"修 ECE + 概率归一 + 目标价"，**但迭代自己的验收（WP10/§6.3）依赖 BSS**，因此 Brier/BSS 必须同批修，且要在前端与模型卡上统一口径来源（现状是前端 `AssetAnalysisPage.vue:497` 显示 `brier_skill_score`、`:505` 显示 `calibration_bins`，后者由 `orchestrator.py:1469-1479` 另算一套，未复用 `evaluation.py`）。

**M11　衍生品/固收的期限可达性被过度承诺。** 对具体合约身份（期货月份合约、期权合约、短期债券），`EXPIRY_CAPPED` 会让 90d/180d/365d 大面积失效——这本身是对的做法，但计划没有给出"截断后展示什么"的替代方案（应明确：标的层连续/主力口径 + 展期收益 + 到期分布），因此"七类资产六期限"对期权/单券/月份合约实际会退化为"两个期限 + 四个空态"。建议把每条资产 × 期限的**可达成矩阵**写进 PLAN，避免前端做完扇形图发现只有一格有数。

**M12　`used_tokens=0` 修复需要新的数据维度，不是改个初值。** `AICallLog` 无 `asset_type/canonical_id`，`ai_call_logs` 表仅 45 行字段规模且日/月聚合现有实现是**全量取回后 Python 分组**（`ai_observability/stats.py:120-132`，`budget.py:97-101` 仅 sum cost）→ 按 `(scope, day)` 累计需要新增维度列或按 service_name 前缀约定 + 日期截断索引，并考虑并发写入下的预算竞态（TOCTOU：检查-放行-写入之间多 worker 并发超额）。同时 `record_asset_research_llm_cost_usd` 零调用 → 成本指标恒 0，意味着"超预算降级"路径今天无法观测也无法验证。

**M13　i18n 三语承诺缺 enforcement 与实际工作量。** `--check-parity` 只比 zh-CN vs en-US 的扁平键集（`scripts/dev/check_i18n_coverage.py:32-35,345-361`，实测 4931 键两侧对齐），**ja-JP 不在校验范围**；现状 `ja-JP.ts` 仅 1705 行且**没有 `assetResearch` 段**（zh/en 各 179 键），另有 de/fr/it/ru 四个 locale（各 1626 行）计划未提。`--strict --cjk-only` 只扫模板/Element Plus prop/ElMessage 位置（脚本 docstring `:1-16`、`:206`），**`<script>` 内的中文字面量不计**（现网 `AssetAnalysisPage.vue:1022,1026,1066,1087` 即为例），因此"零硬编码中文门禁通过"并不能保证计划想要的结果。加上 7 资产 × 3–4 角色 × 3 语种的 prompt/术语规模，i18n 是一个被低估的独立工作量。

---

## 五、一般问题与表述修订（N1–N12）

1. **§2 表格的两个 1d 口径**：`1d` 行中性带写成 `max(c_rt, 0.25σ_1d)`，其余行是 `max(c_rt, 0.25σ_1d√h)`；建议统一为一式并注明 `h=1` 时退化为前者，避免实现者二选一。
2. **交易日换算用了 252 天/年（美股惯例）**：A 股/商品期货实际约 242 交易日/年 → 表中 `30d→21T / 90d→63T / 180d→126T / 365d→252T` 分别应为约 20/60/120/242，会使"30 天预测"实际跨越约 31–32 个自然日。建议不要写死天数，改为"由日历表取第 h 个会话的收盘时点"，与 `calendar.py:91` 一致。
3. **`HorizonTermMapper` 落点自相矛盾**：PLAN §2 说放 `asset_research/calendar.py`（该文件已存在且已实现解析器），WP04 又说新增 `forecasting/horizon_mapper.py`。二者需择一，并说明与 `HorizonSpec.unit`/`plugins/base.py:_horizon_spec` 的关系（是替换还是并列）。
4. **`price_quantiles` 用 Decimal、`calibration_metrics` 用 float**：同一结构两套数值类型，跨 MySQL/PG/SQLite 的精度与 JSON 序列化差异需要声明（建议统一 Decimal 并明确每资产 tick size 对齐规则）。
5. **IT209-11 把 WP06+WP07 合并为一个任务**，与 TODO 开头自述的"1 个 `IT209-XX` 对应 1 次独立测试验证与提交"冲突；WP06（RAG + 历史成绩单注入）在 PLAN 里写"可选"、在 TODO 里无独立验收 → 等于一个工作包无人认领。
6. **IT209-17/18 只有标题**，没有子项、夹具清单、证据目录与判定阈值；作为"全链路防穿越 + 对抗测试 + 前端 Vitest/Playwright 验收"这一最关键收口任务，粒度不足（对比 190/192 每个 Task 都有 Files/Steps/Acceptance 三段式）。
7. **缺非功能需求**：无端到端时延目标、无 P95 预算、无研报页面渲染性能预算（6 期限 × 5 分位 × ECharts 扇形 + 概率矩阵 + 13 张 Agent 卡片）、无数据量与保留策略联动（`retention.py` 现在只有 dry-run）、无监控指标与告警阈值清单（192 已列出缺 `asset_research_llm_*` 等待补 series）。
8. **缺灰度与回滚**：6 期限与多智能体都是"默认关"更安全的能力，但计划未定义 feature flag（建议 `ASSET_RESEARCH_MULTI_HORIZON_ENABLED` / `ASSET_RESEARCH_MULTI_AGENT_ENABLED`，默认 False）、未定义回滚开关与数据回退路径（192 P5 的 OFF/SHADOW/ENFORCE 模式可直接借用）。
9. **缺 owner / 估时 / 风险登记**：18 项任务无负责人、无人日估算、无风险表与降级预案；这与 209 自身"承接 192/208 治理"的定位不匹配。
10. **文档与提交卫生**：迭代209 三份文档目前仍为 untracked，仓库根另有 `评审-senseNova.md` 散落与 `.gitignore` 未提交改动。建议按 REV208-12/18 的惯例，把"索引 + 立项文档 + 评审文档"作为第 0 个原子提交入库。
11. **验收基线未冻结**：`fb9ea90af` 已声明为基线，但没有为每项缺陷留下"当前证据快照"（复现命令 + 输出 + 截图/日志）。建议在 TODO 每项后附"立项证据"链接，否则 IT209-18 的验收报告无法自证"修好了什么、之前真的坏过"。
12. **`STOCK_PROFIT_FORECAST_EM/THS` 与 `opendata` 依赖未做可达性核实**：IT209-08 要求股票并轨复用盈利一致预期（EM/THS），但一致预期是快照型数据、无历史序列，作为 PIT 特征用于 180d/365d 训练会引入幸存者/修订偏差；需明确数据是否已归档、覆盖起点与修订策略（THS 域属迭代198/199，是跨迭代依赖）。

---

## 六、逐任务评审（IT209-01 ～ IT209-18）

| 任务 | 前提准确性 | 可行性判定 | 评审意见（必须补充项） |
|---|---|---|---|
| IT209-01 capabilities 对齐 + 期货四所 + 纯碱 prompt | 部分成立 | 高 | 只需修 fund/fx/option/crypto 四类（bond/futures 一致）；SHFE/DCE/CZCE/INE/GFEX 应复用 `data_fetch/scripts/futures/weekly/` 已有脚本而非新写；**纯碱改动跨域到迭代196 且该 yaml 是运行时可覆写的用户数据**，需改为修默认模板 + 迁移测试，并明确 `calendar_id` 从 `"CFFEX"` 改为真实场所（否则触发 `CALENDAR_ID_MISMATCH`） |
| IT209-02 observed_at 自锁 + cost_snapshot | 成立 | 高 | 修复方向正确；建议 `min(upstream_ts, cutoff_at)` 与"上游日频快照"分档处理，并把 `asset_spec_service` 的费率字段直接映射为 `cost_model_version`；**必须同时补 FX/option 的 `raw_fields.calendar` 产出**，否则这两类到期计分依旧全空（B1） |
| IT209-03 ECE 公式 + 股票概率归一 + 目标价权威 | 成立（ECE）/部分成立（归因） | 高 | ECE 四条偏差都要修并加数值单测；**同批修 Brier/BSS 两处口径不一致（M10）**；softmax 化要 bump `decision_policy_version/target_spec_version/scoreability_rule_version` 并声明成绩单断点（M3）；目标价方面，`StockSignalExtractor` 的正则分支实为**死路径**（`pipeline.py:1050-1056` 恒有 action），真正的冲突来自卡片值 `pipeline.py:1015-1022` 与正文数字未纳入校验 → 修复点应改为"正文数字入引用校验 + 卡片值唯一化" |
| IT209-04 接通 LLM 研报 + 真实预算 | 成立 | **中（受 B3 阻断）** | 必须先出 token/成本测算与预算默认值决策；`AICallLog` 需新增维度与日期索引（M12）；`record_asset_research_llm_cost_usd` 需接入；明确 `LLM_REPORT_ENABLED/MODEL` 的开启策略与离线测试夹具（默认关时如何验收"已接通"） |
| IT209-05 前端持仓上下文 + 模型卡 | 成立 | 中 | 持仓侧改动小（后端端点与字段都齐了，缺前端 `createPositionContext` 封装与调用顺序）；**模型卡需新增非 admin 只读端点 + 鉴权设计 + registry 写入方**（现状 `ModelCard` 无构造方、缺失回退 `"0"*64`）；另需 `AssetAnalysisPage.vue` 1512/1512 的分解预案（M5） |
| IT209-06 六期限日历映射 + Schema/迁移 | 部分成立 | **低（受 B1/B2 阻断）** | 先决定"6 期限 = 6 条 prediction + 放宽 run 的 CHECK，还是引入链接表"，并给出三方言迁移 + downgrade 演练；日历前瞻覆盖必须有工作包；outcome 侧无需新表（已有 `horizon_code` + 唯一约束），迁移描述需更正 |
| IT209-07 波动率锥 + 非交叉分位数 + 校准底座 | 方向成立 | 中 | 明确年化口径（√252 vs √365）与 $\tau_h$ 的 $h$ 单位；加**概率-分位数联合一致性**（B6）；依赖走 sklearn/statsmodels 路线避免新增（M6）；分位数头与 CQR 的执行顺序需定义（先保序重排后 conformalize，否则覆盖率修正会被破坏） |
| IT209-08 新增 `stock` 插件并轨 | 部分成立 | 中低 | 需先裁决三处股票来源的权威性（M1）；复权/总回报口径（B7）；一致预期 PIT 性（N12）；`/api/v1/stock-analysis` 兼容要走 `check_api_compat.py`（现门禁链未列） |
| IT209-09 四波次多智能体 DAG | 成立（现状为全串行） | **中低（受 B3 阻断）** | 需 token/时延/并发预算与 LLM 侧信号量；需 `report_llm_manifest_hash`（M8）；需 ADR-013 状态更新（M2）；"替换 13 阶段"的兼容与迁移路径未给 |
| IT209-10 七类资产 prompt 契约 + 引用校验 | 部分成立 | 中 | prompt 配置落点未定义（现由 `llm_report_generator.py:102-106` 硬编码，`ai_research_profiles.yaml` 是另一域的运行时文件）；规模测算需给出：7 资产 × 4 角色 + 2 辩论 + 1 合成 + 4 风控 ≈ 11 角色/资产，加 3 语种 → 模板数量与治理方式；引用校验按 B5 重定义为可测属性 |
| IT209-11 前端扇形图/概率矩阵/四面板 | 成立 | 中 | ECharts 6 + vue-echarts 已在依赖、`KlineChart.vue` 可作历史段基座，但仓内无任何"未来区间"组件，且**四面板测试基线只有 3 个用例**（`__tests__/components/asset-research/AssetResearchPanels.test.ts` 72 行）；i18n 需把 ja-JP 纳入 parity 门禁或明确豁免（M13） |
| IT209-12～16（P2 全部） | 前提大部分不成立（数据缺失） | **低（受 B4 阻断）** | 先做数据可行性 spike + ADR-012 许可登记 + 成本承诺；`dataset_contracts._BAR_FREQUENCIES` 需加 4h（属迭代197/204 域，跨迭代依赖）；建议按"免费可达特征"与"需外采特征"分两层承诺，无源特征明确输出 `ReasonCode` 而非 0 |
| IT209-17 全链路对抗测试 | 方向正确 | 中 | 需列出夹具目录（数据平移、单位、跨期限错配、伪造 evidence、locale 数字格式、日历缺覆盖、预算耗尽、EXPIRY_CAPPED、CN 辖区）与判定阈值；建议同时把已有 `scripts/ci/run_asset_research_six_asset_fixture.py`（六资产 MySQL 一次性 schema 验收）纳入门禁链——**当前 TODO 链完全没提** |
| IT209-18 文档/门禁/验收归档 | 成立 | 高 | 门禁链需与 CI 对齐（第八节）；验收报告需含"立项证据 → 修复后证据"的成对快照 |

---

## 七、计划缺失的需求条目（建议新增的工作包）

1. **WP00-A 前瞻交易日历与场所治理**：为 7 类资产场所建立跨年日历（接入 `md_calendar_snapshots`/`md_calendar_events`）、每场所 `calendar_id` 规范、缺覆盖的显式降级语义、日历快照 hash 参与预测身份。
2. **WP00-B 研报 LLM 容量与成本预算**：单份研报 token/成本模型、深度档位、per-task/daily/monthly 默认值决策、LLM 侧并发闸门与 lease 续租、预算竞态处理、成本指标接入。
3. **WP00-C run↔多期限预测的存储契约**：约束放宽或链接表设计 + 三方言迁移 + downgrade/forward-repair 演练 + `check_alembic_heads`/`check_migration_safety`/`check_orm_schema_drift` 入链。
4. **WP00-D 目标价口径矩阵（return basis）**：每资产的默认价格/总回报/收益率口径、复权规则版本、分红票息处理、前端标注。
5. **WP00-E 概率-分位数一致性内核**：联合不变量、容差与不一致时的降级（这是数值权威成立的前提）。
6. **WP02-B 引用与事实校验内核 v2**：来源侧允许集构造、数值五元组绑定、对抗夹具目录、动作语义不变测试（对应 ADR-013 验收语）。
7. **WP05-B 架构决策记录**：多智能体主路径化（ADR-013 变更）、新数据源许可（ADR-012 追加）、辖区概率披露分级（新 ADR）。
8. **目标文件预分解切片**（对应 M5），以及 i18n 三语（含 ja-JP 门禁化）与测试基线补齐（对应 M13）。
9. **灰度、回滚与可观测性**：feature flag、告警阈值、研报时延/成本/降级率看板、`asset_research_llm_*` series 补齐。

---

## 八、门禁与验收的可执行性评估

TODO:61-77 的门禁链我**逐条实测执行，5 条命令链全部 exit 0**（用本机 `/opt/homebrew/bin/python3.12`），因此链是"能跑的"，但**与 CI 实际门禁不一致**，作为验收口径偏弱：

| 项目 | TODO 写法 | CI 实际 | 影响 |
|---|---|---|---|
| mypy | 裸 `mypy app` | `scripts/ci/mypy_ratchet.py`（`ci.yml:431`，基线 `baseline_errors=0`，钉 `mypy 1.20.2`）+ 4 个 scoped strict job | 裸跑会随版本漂移产生噪声；ratchet 还要求"被检查文件数不得少于基线"，重构删文件时会失败 |
| pytest | `-m "not e2e" -q --tb=short` | `pytest --cov=app -m "not performance" -v`（`ci.yml:685`）+ 独立 `-m e2e`（`:689`）；`pytest.ini` 有 `--strict-markers`、`timeout=60 (signal)` | 覆盖与性能标记口径不同；本仓测试规模 637 个 `test_*.py`，超时/时间敏感夹具是已知坑（192 §1 记录"时间敏感 fixture 未冻结时钟导致 4 个失败"），**209 大量引入期限逻辑，必须把时钟冻结列为门禁** |
| i18n | 2 条（parity + cjk-only） | 3 条（另加 `--strict --baseline-file … --max-output 50`，`ci.yml:1352`） | 漏一条即红灯 |
| ruff | `ruff check app tests` | `ruff check .` + `ruff format --check .`（`ci.yml:402-414`） | 缺格式化检查 |
| 迁移 | 未列 | `check_alembic_heads.py`（单 head，现 88 revision）、`check_migration_safety.py`、`check_orm_schema_drift.py` | B2 的改动必被这三项拦 |
| API 兼容 | 未列 | `check_api_compat.py`（比对端点删除/必填响应字段删除）、`export_openapi.py` + `check_openapi_examples.py` + `check-generated-artifacts.sh` | IT209-08 "保持兼容"缺客观判据 |
| 复杂度 | 未列 | `check_complexity_budget.py`（基线 `count_cc_ge_50=31`、`max_cc=91`） | 新增 DAG 编排函数极易触发 |
| 六资产端到端 | 未列 | `scripts/ci/run_asset_research_six_asset_fixture.py`（需一次性 MySQL + `--confirm-disposable`） | 209 改了 provider/outcome 契约，这个 fixture 门禁是最直接的真回归 |
| 解释器 | 本机 3.12 | 钉定 3.11（`ci.yml:14`、两个 lock 头 `--python-version 3.11`、`requires-python>=3.11`） | 用 3.12 生成的 lock/缓存会触发 `check_deps_sync.py:240` 类错误；本机亦无 `python3.11`、无 `.venv` |

另需说明：`check_doc_links.py` 实测通过，且 209 README:4 引用的 `迭代190/…/ACCEPTANCE.md`、`迭代192/…/PLAN.md`、`迭代208/…/README.md` 三个文件确实存在（这项做得到位）。

---

## 九、这份计划值得肯定的地方

问题诊断的准确率和证据密度在同类立项文档里属上游水平：18 项关键指控 10 项完全成立，且几乎每条都能在代码里落到具体行为（例如把 PIT 自锁定位到 `providers/akshare.py:184` 的过滤式、把占位模板定位到 `reports.py:168-183` 的同一段 `standard_text`）。"量化垄断数值权威 + LLM 只做归因"的职责硬隔离方向正确，配合 §6.3 把"时间平移篡改后哈希 0 变化"与"概率归一不变量"写成门禁，是防幻觉/防泄漏这类产品最容易失守的地方，提前立规很有价值。明确非目标（不转策略代码、不接实盘下单、保持 `execution_disabled=true`）划清了与执行域的边界；`EXPIRY_CAPPED` 对到期截断的处理、双基准挑战（无条件频率 + 随机游走波动锥）、$N_{eff}$ 披露、模型卡与失效条件（Invalidation Triggers）都是机构级研报的正确形态。P2 选择数字货币作为最佳实践样板也是合理取舍——它恰好是唯一不依赖交易日历就能解析期限的资产（`calendar.py:45-55` 的 `CALENDAR_DAY` 分支）。三阶段路线 + 原子任务化 + 离线门禁的思路也符合本仓 190/192 的既有工程习惯。

---

## 十、复审条件与优先级建议

**开工前必须完成（P0 阻断项）**

1. 补 WP00-A（前瞻日历）与 WP00-C（run↔多期限存储契约）两份设计，附三方言迁移与演练计划。
2. 出具 WP00-B（LLM 容量/预算）测算，明确预算与开关默认值变更清单；若维持现有 30k/$0.1 默认，则 WP05 在验收环境不可观测，需改需求。
3. 修订数值契约：`return_basis`/复权口径、净/毛回报统一、$\tau_h$ 的 $h$ 单位、波动率年化因子、概率-分位数联合不变量（WP00-D/E）。
4. 把"citation_verifier 100% 拦截"改写为可测的对抗夹具属性，并给出来源侧允许集与数值绑定设计（WP02-B）。
5. 更正事实性表述：0.58 归属、`ai_research_profiles.yaml` 的真实归属与覆写风险、棘轮阈值 600→1000、`AssetSignalOutcome` 已有 horizon 维度、purgedcv 已是核心依赖。
6. 明确"先分解后新增"的预分解切片（4 个零余量文件 + `models/asset_research.py` 无基线余量），并按 ADR-009/013 提交相应 ADR。

**结构建议**

7. 拆分为迭代209（P0 契约收口 + 六期限内核与展示）与迭代210（多智能体 DAG）/迭代211（Crypto 专项），后两者各以一次 Go/No-Go 评审为入口；P2 的数据源许可（ADR-012）在立项时即提交 manifest，而不是开发中途补。
8. TODO 每项补 Files/Steps/Acceptance/立项证据四段（对齐 190/192 体例），补 owner、人日、风险登记、灰度与回滚、监控指标。
9. 门禁链替换为 CI 实际链，并纳入迁移三检、`check_api_compat`、复杂度棘轮、六资产 fixture、时钟冻结测试要求。

**可以立即开工（不必等修订）**

IT209-01 的 fund/fx/option/crypto capabilities 对齐、IT209-02 的 `observed_at` 修复与 `cost_snapshot` 注入、IT209-03 的 ECE 重写（连带 Brier/BSS 口径统一）、IT209-05 的持仓上下文前端修复。这四项前提扎实、改动面小、可独立回归，且是所有后续工作的地基——建议作为第一批原子提交，把 P1/P2 的复审并行推进。

---

## 附录 A　关键证据索引

- PIT 自锁：`src/backend/app/services/asset_research/providers/akshare.py:80-81,184,1152,1246-1248,604-606`；`plugins/base.py:83-84`
- capabilities 三处声明：`providers/akshare.py:887,1008,1126,1219,430,641` ↔ `plugins/base.py:588-595,99-103,121`
- cost_snapshot 断链：`outcomes.py:343,363,373,413,489`；`orchestrator.py:2211,2242,2358`；`models/asset_research.py:793`；可复用 `services/asset_spec_service.py:22-60,229-246`
- 期货 CFFEX 限制：`providers/akshare.py:361,405,420,426`；四所既有脚本 `app/data_fetch/scripts/futures/weekly/`
- 日历与期限：`services/asset_research/calendar.py:3-7,29,45,56,68-92,104-126,131-135`；`schemas/asset_research.py:347-360`；`plugins/base.py:1284-1302`；`providers/akshare.py:331-357,396,420,565,626,872,876`
- 伪概率与 shadow：`plugins/base.py:470,471-532,533-541,542-549`（`calibration_version="not-promoted-v2"`）
- 股票侧：`stock_signal/decision_policy.py:57-60,73-78,88-94,99-101`；`stock_signal/features.py:174-181`；`stock_signal/outcomes.py:148,195-210`；`stock_analysis/pipeline.py:131-145,1015-1022,1027-1029,1050-1056`；`stock_analysis/analysis_engine.py:37-125,183-209,211-217,253,390`；`stock_analysis/signal.py:9,66-83`；`schemas/stock_analysis.py:77,88,178-185`
- ECE/Brier：`services/asset_research/evaluation.py:18,89-125,156,225-233,249-267`；`orchestrator.py:1388-1395,1398,1469-1479`；`tests/asset_research/test_evaluation.py:67`
- LLM 链路：`llm_report_generator.py:60-64,98,102-106`；`llm_provider.py:52-73`；`llm_guardrails.py:9-89`；`reports.py:19-110,168-183`；`citation_verifier.py:46-52,66,70-98,101-113,116-135`；`orchestrator.py:2137-2157`
- 预算/指标：`settings/asset_research.py:22-25,39-44,53-58,60-69,166-174,191-238`；`models/ai_call_log.py:16,28-45`；`ai_observability/budget.py:97-101`；`ai_observability/stats.py:120-132`；`middleware/metrics.py:108-110,329-341,699`
- 模型卡：`model_cards.py:11-26`；`model_governance.py:119-143`；`promotion.py:94`；`api/asset_research.py:553,570-581`
- 前端：`views/investment/AssetAnalysisPage.vue:48,288-295,297-300,497,505,688,783-790,1022,1045,1066,1087`；`components/asset-research/{ModelCardPanel,BondPanel,FuturesPanel}.vue`；`api/assetResearch.ts:3,56-71,219-225,232-333`；`views/investment/StockAnalysisPage.vue:289-303,434-474`
- 数据面：`app/data_fetch/providers/binance_vision.py:27-28,50-60,235-250`；`binance_to_mysql.py:26-57,201,235`；`plugins/crypto/market_quality.py`（118 行）；`market_data/dataset_contracts.py:23,954-964`；`models/market_data_platform.py:362,1146,1231`
- 门禁：`scripts/ci/large_file_ratchet.py:23-26,77-82`；`scripts/ci/large_file_baseline.json`；`scripts/ci/baseline_update_guard.py:1-16,40-46`；`scripts/ci/check_deps_sync.py:35-56,240,270-326,386-415`；`scripts/dev/check_i18n_coverage.py:32-35,176-180,206,345-361,368-384`；`scripts/ci/check_doc_links.py:26-40,49,74-85,104-110`；`.github/workflows/ci.yml:402-414,431,466-564,685-689,956,1339-1352`；`pyproject.toml:6,12-46,76-85,120-147`
- 治理：`docs/adr/009-alembic-linear-migration-chain.md`；`011-asset-research-model-validation.md`；`012-market-data-license-registry.md`；`013-llm-report-citation-and-prompt-isolation.md`

## 附录 B　未验证 / 需实测事项

1. `ak.tool_trade_date_hist_sina` 今日实际返回的未来会话数（B1 的季节性严重程度依赖此实测）。
2. A 股/商品期货真实年交易日数与夜盘 session 语义（N2，需以真实交易所日历为准）。
3. OKX/Binance/Coinbase 公开端点对 8h funding 历史、OI 历史、多空比、±1% 深度、期权 IV 的免费可得性与保留期（P2 承诺面）。
4. 链上指标（MVRV/SOPR/Exchange Netflow/解锁日历）是否存在满足 `finalized_at` 语义的免费源（P2 强依赖，多数需付费）。
5. 一致预期（`STOCK_PROFIT_FORECAST_EM/THS`）的历史归档深度与修订策略（IT209-08 PIT 性）。
6. 全量 `pytest` / `vitest` / `build` 的实际绿灯状态（本次按只读评审未执行，仅确认 TODO 列出的 5 条门禁链本机 exit 0）。
7. 生产库表行数（本机主库非 SQLite、无法由文件推断），故 6 期限记录膨胀的容量影响仅为结构性推算，需在目标 MySQL/PG 上实测。
