# 迭代209 原子任务清单与分级验收门禁（TODO v2.1 — 终审放行修订版）

> 版本：`v2.1`（全面对齐 [FINAL_REVIEW.md](FINAL_REVIEW.md)、[PLAN.md](PLAN.md) 与 [REVIEW_SYNTHESIS.md](REVIEW_SYNTHESIS.md)）
> 提交纪律：每完成 1 个 `IT209-XX` 原子任务，必须通过其对应验收断言与静态/棘轮门禁后独立创建 1 个 Git Commit；严禁混合大爆炸提交，严禁无拆分审查注入 `ALLOW_BASELINE_UPDATE=1`。
> 签收分离铁律：**末尾自动化验证脚本退出码为 `0` 仅代表 `E1-UNIT / E2-CONTRACT / E3-ADVERSARIAL` 工程门禁通过**；42 格指标与降级台账、真实历史样本外增益（`E4-HIST_OOF`）以及按真实日历时间积累的前向影子晋级（`E5-SHADOW`）必须凭各自独立证据包分开复审签收。

---

## 子迭代 `209A`：零余量文件前置拆解、Vintage 时点隔离与外部数值校验前置（`IT209-01` ～ `IT209-06`）

> **阶段放行准则（对齐 `FINAL_REVIEW.md` §1）**：`IT209-01/02` 纯重构拆分可立即先行启动；`209A` 阶段单阶段 LLM 默认仅运行于**内部影子路径**（公开端继续输出确定性模板，或直至独立 `EvidenceRegistry` + `NumericClaim` 数值/单位/历史重验校验全部通过复审后方可打开公开开关）；`209A` 仅验收既有方向型 Outcome 到期计分。

- [x] **`IT209-01` [209A / WP00] 后端 4 个高危核心文件纯重构拆解、科学计算依赖四文件同步与文档链接基线清场（0 行为变更）**
  - **BlockedBy**：无（**终审已批准可先行启动，已于 2026-12-07 完成本地 `E2-CONTRACT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. `src/backend/app/schemas/asset_research.py`（`1300/1300` → **`11` 行**，余量 **`1,289` 行**）→ 拆为 `schemas/asset_research_parts/{__init__,common,identities,decisions,governance,api}.py`（各子文件 `44～373` 行，全部 **`≤ 600` 行**）；
    2. `src/backend/app/services/asset_research/providers/akshare.py`（`1310/1310` → **`135` 行**，余量 **`1,175` 行**）→ 拆为 `providers/akshare_parts/{__init__,common,futures,bond,fund_fx,option_crypto}.py`（各子文件 `1～353` 行，全部 **`≤ 600` 行**，完整保留 `_akshare_module` / `_now_utc` / `AkShareCompositeProvider` monkeypatch 兼容契约）；
    3. `src/backend/app/services/asset_research/orchestrator.py`（`3026/3044` → **`2,097` 行**，余量 **`947` 行**）→ 抽离 `orchestrator_schedules.py`（`573` 行）、`orchestrator_signal_queries.py`（`423` 行）与 `orchestrator_payload.py`（`88` 行），全部 **`≤ 600` 行**；
    4. `src/backend/app/services/stock_analysis/pipeline.py`（`1124/1124` → **`772` 行**，余量 **`352` 行**）→ 抽离 `pipeline_scoring.py`（`368` 行，`≤ 600` 行）；
    5. 显式例外断言：`rag_service.py` 保持 `1187` 行 **0 修改**；`models/asset_research.py` 保持 `978` 行（`≤ 985` 行）；
    6. 更新 `src/backend/pyproject.toml` 与 `src/backend/requirements.txt` 显式声明已锁定的 `numpy (<2.0)`、`pandas`、`scipy`、`scikit-learn`、`statsmodels`；清理工作区根目录未跟踪的 4 份重复评审副本，并在 `scripts/ci/check_doc_links.py` 过滤代码块/行内反引号跨度（附 `scripts/ci/tests/test_check_doc_links.py` 回归单测），在不篡改历史评审原稿的前提下使全仓 `check_doc_links.py` 恢复绿灯。
  - **实测验收证据（`E2-CONTRACT`）**：OpenAPI 493 条路由与 Schema 前后 100% 字节级一致（`check_api_compat.py` 0 变更）；`check_deps_sync.py`、`check_prod_lock_singleton.py`、`check_doc_links.py`、`large_file_ratchet.py`、`check_complexity_budget.py`（`max_cc=91, count_cc_ge_50=31`）、`check_orm_schema_drift.py`、`ruff 0.16.2`、`mypy app/utils app/schemas`（71 文件 0 错误 + 资产研究/股票分析 91 文件 0 错误）、`bandit_gate.sh app`（0 HIGH）全绿；`pytest` 资产研究与股票信号/分析全集 **`756 passed, 4 skipped`**，`scripts/ci/tests` **`264 passed, 1 skipped`**。

- [x] **`IT209-02` [209A / WP00] 前端 2 个高危页面纯重构拆解（0 行为变更）**
  - **BlockedBy**：无（**终审已批准可先行启动，已于 2026-12-07 完成本地 `E2-CONTRACT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. `src/frontend/src/views/investment/AssetAnalysisPage.vue`（`1512/1512` → **`895` 行**，余量 **`617` 行**）→ 抽离 `views/investment/assetAnalysisCopy.ts`（`256` 行）与 `composables/useAssetAnalysisWorkspace.ts`（`553` 行）；
    2. `src/frontend/src/views/investment/StockAnalysisPage.vue`（`1606/1615` → **`1,160` 行**，余量 **`455` 行**）→ 抽离 `composables/useStockAnalysisWorkspace.ts`（`551` 行）；所有新抽离子文件均 **`≤ 600` 行**，DOM 结构、样式与 `defineExpose` 测试契约 100% 等价。
  - **实测验收证据（`E2-CONTRACT`）**：`check_i18n_coverage.py --check-parity`（4,931 键 0 差异）、`--strict --cjk-only`（0 CJK 违规）、`check_frontend_icon_a11y.py`、`vue-tsc --noEmit`（0 错误）、`eslint . --max-warnings 0`（0 错误 0 警告）、Vitest 核心页面与多语种套件 **`5 files / 55 passed`**、`vite build` 与 `check_bundle_size.sh dist`（entry gzip `781 B`）及 `large_file_ratchet.py` 全绿。

- [x] **`IT209-03` [209A / WP01] 多版本 Vintage `ObservedFact` 隔离、6 类资产 Provider 字段完备性与既有方向型 Outcome 到期计分修复**
  - **BlockedBy**：`IT209-01`（**已于 2026-12-07 完成本地 `E1-UNIT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/providers/akshare_parts/pit_vintage.py`（**`302` 行**，`≤ 600` 行）并接入 `common.py`（`428` 行）、`data.py`、`source_registry.py` 与 `plugins/base.py`：落地多版本 `ObservedFact`（完整记录 `first_published_at`、`vintage_id`、`vintage_seq`、`vintage_published_at`、`first_ingested_at`、`vintage_available_at`、`content_hash`、`is_live`），历史回放严格筛选 `vintage_available_at <= cutoff_at` 且不改写请求 `cutoff_at`；日线按场所时区 `session_close_at + publication_lag` 过滤盘中未收盘日线；空快照与超 `freshness_sla` 报价分别显式触发 `COMMON.SNAPSHOT_EMPTY` 与 `COMMON.SNAPSHOT_STALE`；
    2. 修复 6 类非股 AkShare Provider（全部子文件 `229～444` 行，`≤ 600` 行）：`bond.py`（`346` 行）消除 `maturity_date` 误作观测日并补齐非今日历史收盘估值回退；`fund_fx.py`（`430` 行）修复 `quote_row` 未初始化异常、消除历史回放 `observed_at=cutoff` 伪造，并补齐基金 `official_nav`/`fee_schedule`/`holdings_as_of` 与 FX `price_convention`/`completed_bar`；`option_crypto.py`（`444` 行）修复期权多合约表误取首行与 `OptionIdentityDetails` 字段映射、修复加密 `BTC-USDT` 稳定币误判（仅基础资产为稳定币如 `USDC-USDT`/`USDT-USD` 时识别为 `"USD"`）；`futures.py`（`229` 行）补齐契约与日历字段；修复 `plugins/base.py` 能力缺失错误码掩盖（统一输出 `{ASSET}.REQUIRED_SOURCE_CAPABILITY_MISSING`）及 `config/ai_research_profiles.yaml` 中期货纯碱文案；
    3. 为 6 类非股资产注入版本化 `cost_snapshot`（含 `cost_source="RESEARCH_ASSUMPTION"` 与 `cost_model_version`）并在 `orchestrator._frozen_cost_snapshot` 完整冻结；升级 `scripts/ci/run_asset_research_six_asset_fixture.py`（含批次排空循环、推进到期快照、执行 `evaluate_due_outcomes` 并断言 6 类资产主 Outcome 全部 `SCORED` 且 `gross_return - total_cost == net_return`）。
  - **实测验收证据（`E1-UNIT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_pit_vintage_and_providers.py`（基金净值初版 `1.00` 次日更正 `0.98` 回放隔离、盘中 `13:30+08:00` 未收盘日线拦截与 `15:05+08:00` 收盘放行、空快照与超 SLA 过期拦截、6 类 Provider 缺陷回归）与 `tests/test_asset_research_six_asset_fixture_script.py`（6 类资产端到端落库 → 到期推进 → `SCORED` 成本扣减恒等式，单测耗时 `1.35s < 5.0s`）100% 通过。

- [x] **`IT209-04` [209A / WP02] `evaluation.py` 评估事实层重写（含配对相对净效用）、股票未校准动作分 Softmax 归一与参考价收口**
  - **BlockedBy**：`IT209-01`（**已于 2026-12-07 完成本地 `E1-UNIT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 重写 `src/backend/app/services/asset_research/evaluation.py`（**`506` 行**，`≤ 600` 行）、抽离 `evaluation_metrics.py`（**`241` 行**，`≤ 600` 行）并新增 `schemas/asset_research_parts/evaluation.py`（`36` 行）：① 修复 Top-Label ECE 与多分类 Classwise ECE 标准加权求和公式；② 支持多分类经验频率 Climatology Brier 基准向量并将概率和容差收紧至 `1e-6`（完全对齐 `PredictionHead` 与 `PromotionEvidenceMetrics.verify_brier_skill`）；③ 新增 `baseline_net_utility` 字段，逐样本计算配对 `strategy_net_utility - baseline_net_utility` 后执行日期簇移动块 Bootstrap 计算 `delta_net_utility_ci_lower`；④ 删除全部 5 个硬编码 `True` 审计标志与常量占位哈希，改为独立校验 `WalkForwardFoldReceipt`（时间序、标签重叠 Purge、Embargo 间隔）、逐样本 `vintage_available_at <= prediction_time`、块长覆盖最大重叠天数与 `TrialManifest` SHA-256 台账；⑤ 补齐 `evaluation_artifact_hash`、`model_card_hash`、`drift_report_hash`，100% 通过 `PromotionEvidenceMetrics.model_validate`；
    2. 升级 `src/backend/app/services/stock_signal/{decision_policy.py,types.py}`（`178` 行 / `102` 行）：将独立双 Sigmoid 替换为数值稳定三分类 Softmax，显式输出 `uncalibrated_action_scores`（`probability_calibrated=False`，版本化为 `decision_policy_version="stock-softmax-heuristic-v2"`）；
    3. 升级 `src/backend/app/services/stock_analysis/{signal.py,pipeline_scoring.py,analysis_engine.py,report_builder.py}`：彻底废止 `StockSignalExtractor` 从 LLM 自由文本正则抓取金额/目标价，权威摘要区与结构化决策统一锚定 PIT 快照结构化 `reference_price`。
  - **实测验收证据（`E1-UNIT`）**：`tests/asset_research/test_evaluation.py`（手工解析解 ECE/多分类 Climatology Brier、策略 `+1bp` vs 基准 `+10bp` 得 `-9bp < 0` 负相对效用 CI、未 Purge 折叠如实报 `overlap_purged=False`、`PromotionEvidenceMetrics` 全字段对齐）与 `tests/test_stock_signal_features.py`（`20,301` 网格点三分类 Softmax 概率和最大误差 `≤ 1e-6`、自由文本金额免抓取与结构化参考价锚定）全部通过（各项单测 `call < 0.5s`）；资产研究与股票全集 **`772 passed, 4 skipped`**，`ruff 0.16.2`、`mypy`（72 + 99 文件 0 错误）、`bandit_gate.sh`、`large_file_ratchet.py`、`check_complexity_budget.py` 全绿。

- [x] **`IT209-05` [209A / ADR-209-02+03] 不可变 `EvidenceRegistry`、最小外部 `NumericClaim` 校验前置、历史重验持久化与辖区逐字段可见性**
  - **BlockedBy**：`IT209-01`（**已于 2026-12-07 完成本地 `E2-CONTRACT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/schemas/asset_research_parts/claims.py`（**`58` 行**，`≤ 600` 行）、`src/backend/app/services/asset_research/evidence_registry.py`（**`235` 行**，`≤ 600` 行）并重写 `citation_verifier.py`（**`458` 行**，`≤ 600` 行）：废止自提 `evidence_ids` 的自指循环，强制外部传入服务端不可变 `EvidenceRegistry`；对每条 `NumericClaim` 严格校验 `evidence_id`、`canonical_id`、`metric_code`、`horizon_code`、精确单位（拦截同值异单位如 `0.15 ratio` 冒充 `bps`）与数值容差 `1e-4`；拦截自由文本中未绑定 `NumericClaim` 的裸百分比、基点、货币金额与贴标数值，并校验必填章节完整性与多语种（中/英/日）买卖及杠杆指令词；
    2. 升级 `src/backend/app/models/asset_research.py`（**`977` 行**，`≤ 985` 行红线）与迁移 `src/backend/alembic/versions/20261207_01_report_evidence_and_budget_reservations.py`：在 `AssetAnalysisReport` 持久化冻结 `(report_schema_version="v2", evidence_registry_json, evidence_registry_hash, canonical_id, cutoff_at, jurisdiction_policy_version, disclosure_mode)`，并在 `reports.py` 与 `artifacts.py` 导出 Markdown/PDF 及发布知识库前基于冻结证据快照与 SHA-256 哈希执行强制重验（事后篡改正文注入未绑定概率直接返回 `REPORT_CITATION_INVALID`）；
    3. 升级 `compliance.py` 与 `decision.py`：落实 `STANDARD_PUBLIC`、默认受限 `REGION_RESTRICTED`（`CN` 未获签署时隐藏方向与 `term_forecasts` 分布概率，锁定 `AVOID`）及获法务签署后 `RESEARCH_DISTRIBUTION_ONLY`（保留客观分布、锁定 `RESEARCH_ONLY / HOLD / NONE` 并拦截指令词）的逐字段可见性矩阵。
  - **实测验收证据（`E2-CONTRACT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_evidence_and_citation_v2.py`（`557` 行，`≤ 600` 行，单测最大 `call` 耗时 `0.16s < 5.0s`）覆盖缺外部注册表、错值、同值异单位、错期限、未绑定自由文本数值、中英日指令词拦截、合法正常文本零误杀通过，以及 API / Markdown 导出 / 知识库发布三条路径可见性一致与事后篡改拦截，100% 通过。

- [x] **`IT209-06` [209A / WP03+FR-07+FR-10] 持久化崩溃安全预算账本、内部影子单阶段 LLM 接线、前端持仓数量与多租户归属校验模型卡**
  - **BlockedBy**：`IT209-02`、`IT209-05`（**已于 2026-12-07 完成本地 `E2-CONTRACT` + `E3-ADVERSARIAL` 验收；至此子迭代 `209A` 6 项任务全部收口**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/models/asset_forecast.py`（**`92` 行**，`≤ 450` 行）并升级 `src/backend/app/services/ai_observability/budget.py`（**`573` 行**，`≤ 600` 行）：落地持久化崩溃安全预算预留表 `ai_budget_reservations`（唯一键 `(task_id, stage_id, agent_id, attempt_no)`）与 `AIBudgetService` 原子预留、请求派发打标（`mark_provider_dispatched`）、实测核销（`settle_reservation`）及上游派发后超时/崩溃保守计费（`OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED`，支持事后晚归幂等对账恢复额度），对齐 `settings/asset_research.py` `FAST/STANDARD/DEEP` 分档额度；
    2. 新建 `src/backend/app/services/asset_research/report_assembly.py`（**`200` 行**，`≤ 600` 行）并升级 `llm_report_generator.py`、`llm_provider.py` 与 `orchestrator.py`：单阶段 LLM 强制经由 `citation_verifier` v2 外部 `EvidenceRegistry` 校验，且在 `209A` 默认运行于内部影子路径（`ASSET_RESEARCH_LLM_PUBLIC_OUTPUT_ENABLED=False`，校验结果写入内部审计元数据 `SHADOW_VERIFIED_PUBLIC_DETERMINISTIC`，公开端继续返回确定性模板）；
    3. 升级 `orchestrator_signal_queries.py`、`orchestrator.py` 与 `api/asset_research.py`：新增 `GET /api/v1/asset-research/predictions/{prediction_id}/model-cards` 脱敏接口，强制先通过 `_visible_prediction` 校验当前用户可见归属权限（用户 B 读取用户 A 私有预测返回 `404`，本人与 `PUBLIC_SHADOW` 正常读取且剔除审批敏感字段），并在持仓快照过期降级时输出 `COMMON.POSITION_CONTEXT_DOWNGRADED`；
    4. 前端新建 `composables/useAssetPositionContext.ts`（`114` 行）、`composables/useAssetModelCard.ts`（`56` 行）、`components/asset-research/AssetTaskFormPanel.vue`（`263` 行），更新 `useAssetAnalysisWorkspace.ts`（`558` 行）、`AssetAnalysisPage.vue`（`785` 行，`≤ 1050` 行）与双语词条（7 语种 parity `4,936` 键 0 差异）：`LONG/SHORT` 强制校验正数持仓数量并创建带时区快照，`FLAT` 自动提交零数量快照，展示模型卡与持仓降级告警。
  - **实测验收证据（`E2-CONTRACT` + `E3-ADVERSARIAL`）**：后端 `tests/asset_research/test_budget_shadow_llm_and_model_card_acl.py`（`534` 行，`≤ 600` 行，单测最大 `call` 耗时 `0.03s < 5.0s`）、迁移与全集回归 **`772 passed, 4 skipped`**（含 `test_migration.py` 与 `test_stock_analysis_snapshot_grant_storage.py` 空库升降级往返）；前端 `AssetAnalysisPage.test.ts`（16 项）+ `locale-completeness.test.ts`（18 项）**`34 passed`**，`vue-tsc --noEmit`、`eslint --max-warnings 0`、`vite build`、`check_bundle_size.sh` 及后端 `mypy`（174 源文件 0 错误）、`ruff 0.16.2`、`bandit_gate.sh`、`large_file_ratchet.py` 全绿。

---

## 子迭代 `209B`：官方日历收盘治理、主/辅双表结构与首批 4 类资产（24 格）6 期限基线（`IT209-07` ～ `IT209-12`）

> **阶段放行准则（对齐 `FINAL_REVIEW.md` §1 & `FR-01`）**：`209B` 精确按已排期的 **4 类首批资产（期货、债券、外汇、数字货币单所 USDT 基线 = 4 × 6 = 24 格）**验收准出（股票、基金、期权 18 格在 `209C` 交付）；公用 Schema 与数据库迁移必须在完成三数据库带旧行升降级回读、主/辅指标单位分离及退化点质量数学边界验证后方可冻结。

- [x] **`IT209-07` [209B / ADR-209-01] 场所日历收盘非空校验、官方覆盖末日台账与 6 期限到期解析**
  - **BlockedBy**：`IT209-03`（**已于 2026-12-07 完成本地 `E1-UNIT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 重写 `src/backend/app/services/asset_research/calendar.py`（`950` 行）并升级 `src/backend/app/services/market_data/{calendar_importer.py,store_calendar.py}`：建立 `SSE/SZSE`、`CFFEX`、`SHFE/DCE/CZCE/INE/GFEX`、`IB_CN_BOND`、`SSE_FUND_NAV`、`FX_NY17`、`UTC_24X7` 十二场所日历来源、IANA 时区、常规收盘/结算规则、跨午夜/节后夜盘下一交易日归属（`attribute_session_trading_date`）与官方已发布覆盖末日 `official_coverage_end_at` 台账（`calendar_importer` 新增可选 `official_coverage_end_at` 与 `require_close_times` 门禁，未指定时保持历史 `manifest_hash` 100% 兼容）；
    2. 升级 `src/backend/app/services/asset_research/providers/akshare_parts/{common,bond,fund_fx,option_crypto}.py`（各子文件 `357～460` 行，全部 **`≤ 600` 行**）：补齐 IANA 时区感知的交易时段 `event_start / close_at` 与受限 `official_coverage_end_at`（债券 `17:00 CST`、外汇 `17:00 ET` 含夏令时自动切换、期权交易所日历、数字货币 `UTC_24X7`）；
    3. 到期解析强制校验交易时段非空收盘时点（仅有 `event_start` 无 `event_end/close_at` 返回 `COMMON.CALENDAR_CLOSE_TIME_MISSING`）；目标锚点超出 `official_coverage_end_at` 严格 Fail-Closed 返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`；合约到期早于目标日触发 `EXPIRY_CAPPED` 并同时冻结 `requested_horizon_code` 与 `effective_horizon_code`；事后紧急休市修订不影响历史截止点快照（提供 `reconcile_frozen_maturity_with_calendar` 识别 `COMMON.CALENDAR_UNSCHEDULED_CLOSURE` 与顺延结算收盘）。
  - **实测验收证据（`E1-UNIT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_calendar_maturity_v2.py`（`534` 行，`≤ 600` 行，4 大测试覆盖全部 5 类 DoD 场景，最大单测 `call` 耗时 `0.12s < 5.0s`）及 `tests/market_data_platform/` 全集 **`1,688 passed`** 100% 通过。

- [x] **`IT209-08` [209B / FR-03+FR-06] 主/辅指标双表（`asset_term_forecasts` + `asset_term_metric_projections`）、稳定 `head_spec_hash`、7 状态晋级门与三库升降级验证**
  - **BlockedBy**：`IT209-05`、`IT209-07`（**已于 2026-12-07 完成本地 `E1-UNIT` + `E2-CONTRACT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 升级 `src/backend/app/models/asset_forecast.py`（**`248` 行**，`≤ 450` 行）、`src/backend/app/models/asset_research.py`（**`980` 行**，`≤ 985` 行）、`src/backend/app/services/asset_research/retention.py`（`202` 行）、`src/backend/app/schemas/asset_research_parts/{common,decisions,forecasts,__init__}.py`（`forecasts.py` **`132` 行**，`≤ 600` 行）并新增跨方言迁移 `src/backend/alembic/versions/20261207_02_term_forecasts_and_metric_projections.py`（**`393` 行**）：新建唯一主经济事件表 `asset_term_forecasts`（唯一键 `(prediction_id, horizon_code)`，数据库级 CHECK 锁死 `unit = 'ratio'`、`SCENARIO_CONE_ONLY / INSUFFICIENT_DATA` 四概率全 `NULL` 及 `up_probability <= gross_up_probability`）与辅助指标投影表 `asset_term_metric_projections`（唯一键 `(term_forecast_id, metric_code)`，承载债券 `bps`、期权 `vol_pts`、ETF 折溢价 `bps` 等）；扩展 `MaturityReason` 支持 `EXPIRY_CAPPED`，将模型注册状态列拓宽至 `String(32)` 并纳入 7 状态枚举与生命周期保留台账；
    2. 新建 `src/backend/app/services/asset_research/model_artifacts.py`（**`281` 行**，`≤ 600` 行）：落地剔除请求级 `snapshot.cutoff_at` 的稳定 v2 `compute_term_forecast_head_spec_hash`（物理隔离单所 `USDT` 与多所复合 `USD` 基准，旧头归类 `v1_legacy_cutoff_bound`）与零 `pickle` 的 SHA-256 内容寻址 JSON `ModelArtifactStore`（篡改或跨头混用 Fail-Closed 拦截）；
    3. 同步升级 `src/backend/app/services/asset_research/promotion.py`（**`398` 行**，`≤ 600` 行）与 `model_governance.py`（**`287` 行**，`≤ 600` 行）：落地互斥穷尽的 7 状态状态机 `classify_disclosure_tier`，将 `has_complete_t2_metrics` 池化集中度上限从 `0.40` 收紧至 `0.25`（且活跃标的数 `>= 4`），强制校验 $N_{\text{eff}} \ge 30$、`matured_forward_outcomes >= 60`、OOF 80% 区间覆盖率 $\in [0.70, 0.90]$、$\text{BSS}_{\text{CI95,lower}} > 0$ 与配对 `delta_net_utility_ci_lower >= 0`，并打通 `SHADOW_QUALIFYING -> PROMOTED` 审计事件链。
  - **实测验收证据（`E1-UNIT` + `E2-CONTRACT`）**：`tests/asset_research/test_migration_roundtrip.py`（**`341` 行**，`≤ 600` 行，实测 SQLite 预置历史旧预测/Outcome/Registry 行执行 `upgrade head → 旧行回读兼容 → 新双表写入与 CHECK 拦截 → downgrade -1 前置枚举保护与无损回退 → 旧行 100% 无损回读 → upgrade head` 全流程耗时 `2.12s < 5.0s`，同步通过 MySQL 与 PostgreSQL 离线 `DROP CHECK / DROP CONSTRAINT` 双向 DDL 编译核验并预留 `DISPOSABLE_MYSQL_URL / DISPOSABLE_PG_URL` 实库入口）与 `tests/asset_research/test_model_artifacts_and_promotion_v2.py`（**`332` 行**，`≤ 600` 行，耗时 `0.12s < 5.0s`）全部通过；`check_alembic_heads.py`（90 连续修订唯一 Head）、`check_migration_safety.py --strict`、`check_orm_schema_drift.py`（`OK: schema aligned`）、`mypy`（116 文件 0 错误）、`ruff 0.16.2`、`bandit_gate.sh` 及后端资产研究/股票/迁移套件 **`1,142 passed`** 全绿。

- [x] **`IT209-09` [209B / FR-05] 精确历史到期观测绑定的分布/辅助指标评分器与 `SCENARIO_CONE_ONLY` 分母治理**
  - **BlockedBy**：`IT209-08`（**已于 2026-12-07 完成本地 `E1-UNIT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/term_outcome_quotes.py`（**`388` 行**，`≤ 600` 行）与 `src/backend/app/services/asset_research/term_outcome_scorer.py`（**`568` 行**，`≤ 600` 行），并从 `outcomes.py` 抽离期权评分混入 `outcomes_option.py`（**`466` 行**，`≤ 600` 行），使 `outcomes.py` 从 `986` 行降至 **`625` 行**（释放 `375` 行余量）；
    2. 升级 `outcomes.py`、`outcome_scheduler.py`（**`321` 行**，`≤ 600` 行）与 `orchestrator.py`（**`2,266` 行**，`≤ 2,550` 行）：评分器直接读取不可变 `AssetTermForecast` 与 `AssetTermMetricProjection`（父 `candidate.prediction_heads` 为空时照常评分）；`evaluate_due_outcomes` 按冻结 `target_maturity_at` 分组并以 `mode="HISTORICAL", cutoff_at=target_maturity_at` 定向提取历史到期收盘/结算快照，严格区分 `maturity_at`、`exit_observed_at` 与 `scored_at`（到期行情暂缺保持 `PENDING`）；
    3. `SCENARIO_CONE_ONLY` / `INSUFFICIENT_DATA` 下四个概率保持 `null`，照常计算实际回报与 80%/90% 区间覆盖，同时标注 `probability_metrics_applicable=False`、概率损失全 `None`，并在汇总指标中严格分列 `n_interval_scored` 与 `n_probability_scored` 分母且按唯一 `(canonical_id, entry_cutoff_at, effective_exit_at)` 对同日 `EXPIRY_CAPPED` 退出事件去重。
  - **实测验收证据（`E1-UNIT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_term_outcome_scorer_v2.py`（5 项核心验收测试覆盖“`1d` 与 `7d` 均延迟到第 8 天运行评分各自精确命中第 1/7 天收盘”、父头为空、`SCENARIO_CONE_ONLY` 双分母与同日 `EXPIRY_CAPPED` 去重、重复重跑幂等、到期行情暂缺保持 `PENDING` 及债券辅助指标 `ytm_change_bps` 误差计分，最大单测 `call` 耗时 `0.32s < 5.0s`）及既有 `test_outcome_evaluator.py`（19 项）+ `test_outcome_scheduler.py`（4 项）合计 **`28 passed`** 100% 通过。

- [x] **`IT209-10` [209B / FR-04+FR-06] 唯一终端规范分布 $\hat{F}^*_{t,h}(y)$ 算法（含点质量与有界尾部）与稀疏截面 $N_{\text{eff}}$ 门控**
  - **BlockedBy**：`IT209-04`、`IT209-08`（**已于 2026-12-07 完成本地 `E1-UNIT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/forecasting/{__init__,volatility_cone,pit_calibrator,canonical_cdf,neff_state_machine}.py`（分别为 **`51` / `168` / `240` / `387` / `356` 行**，全部 **`≤ 600` 行**）：
       - `canonical_cdf.py`（`387` 行）：冻结 4.1 节唯一终端规范分布 `CanonicalTerminalDistribution`，支持有界支撑裁剪（如期权 $[-1.0, +\infty)$）、双次保序单调重排、并列分位数点质量区间 $[u^-_j, u^+_j]$ 合并（彻底消除 `J=1` 全常数退化与 `J=2` 两段线性连接时 `scipy.interpolate.PchipInterpolator` 的重复横坐标 `ValueError`）、无灾难性浮点抵消的解析 `survival(y)` 与对数生存有界指数衰减尾 $\lambda_{\text{left}} / \lambda_{\text{right}}$，全部方向概率（`p_gross_up`、`p_up`、`p_flat`、`p_down`）与分位数统一由单一 $\hat{F}^*_{t,h}$ 导出；
       - `volatility_cone.py`（`168` 行）与 `pit_calibrator.py`（`240` 行）：提供 EWMA + Parkinson 混合波动率锥收缩、中性带 $\tau_h$ 计算、对称共形分位校准与保边界严格单调 `MonotonePitRecalibrator`（纯 JSON 参数序列化）；
       - `neff_state_machine.py`（`356` 行）：仅统计实际非空活跃成熟日期桶 $\mathcal{B}_h^{\text{active}}$（相隔 5 年仅 2 条观测时 $|\mathcal{B}_h^{\text{active}}|=2 \implies N_{\text{eff}} \le 2$），采用正部残差相关矩阵惩罚（重叠桶 `< 10` 保守回退 `0.70`），少于 4 个活跃标的或单标的评估/训练权重占比 `> 0.25` 自动退化为单币种有效样本数，并在 $N_{\text{eff}} < 10$ 时联动 7 状态机强制降级为 `SCENARIO_CONE_ONLY`（清空全部 4 个方向概率）。
  - **实测验收证据（`E1-UNIT`）**：`tests/asset_research/test_canonical_cdf_and_neff_v2.py`（**`345` 行**，`≤ 600` 行，6 项测试含 200 组随机压力向量扫描，全面覆盖 `J=1` 期权归零单点质量、`J=2` 阶跃点质量、$\pm\tau_h$ 越过 `[q_0.01, q_0.99]` 最外侧时的非零有界指数尾、交叉分位数共形调整后重排非交叉、净收益跨成本边界 $0 \le p_{\text{up}} \le p_{\text{gross\_up}} \le 1$、跨 5 年仅 2 条观测硬降级 `SCENARIO_CONE_ONLY` 及少于 4 活跃币种 / 单币占比 `> 0.25` 自动退化，最大单测 `call` 耗时 `0.07s < 5.0s`）100% 零异常通过。

- [x] **`IT209-11` [209B / WP04] 首批 4 类资产（期货、债券、外汇、数字货币单所 USDT 基线 = 24 格）接入 6 期限引擎与历史序列 API**
  - **BlockedBy**：`IT209-09`、`IT209-10`（**已于 2026-12-08 完成本地 `E2-CONTRACT` 全链路验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/term_forecast_pit.py`（**`189` 行**，`≤ 600` 行）、`term_forecast_builder.py`（**`478` 行**，`≤ 600` 行）、`term_forecast_service.py`（**`465` 行**，`≤ 600` 行）及首批 4 类具体插件 `plugins/{futures,bond,fx,crypto}/plugin.py`（`148～217` 行，全部 **`≤ 600` 行**）：交付首批 **4 类 × 6 期限 = 24 格**主/辅双表落库（债券主表 `bond.dirty_total_return_ratio` + 辅助 `bond.ytm_change_bps`；期货支持 `EXPIRY_CAPPED`；外汇锁定 `price_convention` 并归一化倒数源报价；数字货币显式绑定单所 `CRYPTO_SINGLE_VENUE_BINANCE_USDT` 基准身份并与 `CRYPTO_COMPOSITE_SPOT_USD_V1` 物理隔离 `head_spec_hash`）；
    2. 升级 `orchestrator.py`、`compliance.py` 与 `api/asset_research.py`：上线 `GET /api/v1/asset-research/predictions/{prediction_id}/term-forecasts` 与严格按 `cutoff_at` 及 `vintage_available_at` PIT 截断的 `/reference-series` 接口（越界 `cutoff_at` 返回 `422`，跨租户越权返回 `404`，默认 `CN` 受限辖区逐字段脱敏）。
  - **实测验收证据（`E2-CONTRACT`）**：`tests/asset_research/test_first_batch_24cell_e2e.py` **2 passed（`2.74s`，最大单测 `call` `1.10s < 5.0s`）**。

- [x] **`IT209-12` [209B / WP07] 前端懒加载 6 期限矩阵、双轴可切换扇形图、7 语种对齐与工作台路由包体积门禁**
  - **BlockedBy**：`IT209-06`、`IT209-11`（**已于 2026-12-08 完成本地 `E2-CONTRACT` 验收；至此子迭代 `209B` 6 项任务全部 100% 收口**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 扩展 `src/frontend/src/api/assetResearch.ts`，新建 `composables/useAssetTermForecasts.ts`（`189` 行）、`components/asset-research/priceFanChartGeometry.ts`（`163` 行）及 3 个懒加载组件 `CalibrationReliabilityBadge.vue`（`210` 行）、`MultiHorizonProbMatrix.vue`（`438` 行）、`PriceFanChart.vue`（`340` 行，全部 **`≤ 450` 行**），在 `AssetAnalysisPage.vue`（`823` 行，`≤ 1,050` 行）通过 `defineAsyncComponent` 按需挂载；
    2. 同步补齐 `en-US, zh-CN, ja-JP, de-DE, fr-FR, it-IT, ru-RU` 全部 7 个语种文件各 **62 个** `assetResearch.multiHorizon.*` 词条，升级 `scripts/dev/check_i18n_coverage.py` 支持 7 语种嵌套词条对齐校验，并在 `scripts/ci/list_route_assets.mjs` 与 `scripts/ci/check_bundle_size.sh` 落地 `/asset-analysis` 异步路由 JS 闭包体积硬门禁（实测 **`62,543 B` = `61.08 KiB` ≤ `184,320 B` (`180 KiB`)**）。
  - **实测验收证据（`E2-CONTRACT`）**：`check_i18n_coverage.py --check-parity`（7 语种 `5,551` 键 0 差异）、`--strict --cjk-only`（0 CJK 违规）、`check_frontend_icon_a11y.py`、`vue-tsc --noEmit`（0 错误）、`eslint --max-warnings 0`（0 错误 0 警告）、Vitest **`38 passed`**、Node 门禁测试 **`13 passed`**、`vite build` 与 `check_bundle_size.sh` 全绿。

---

## 子迭代 `209C`：股票/基金/期权补齐（合拢 42 格）、股票独立主键对账与 4 阶段领域多智能体（`IT209-13` ～ `IT209-18`）

> **阶段放行准则（对齐 `FINAL_REVIEW.md` §1）**：7 类资产 × 6 期限 = **42 格全部合拢**；股票权威切换前必须证明手动与批跑双入口均独立落库两套表且外连接对账通过（缺新行必判失败），旧 1/5/20 日事后收益字段零篡改；多租户研报开放前必须通过双用户跨时点 RAG（事后修改文档拒识）与预算崩溃恢复测试。

- [x] **`IT209-13` [209C / ADR-209-04+FR-08] 股票 6 期限插件（含息总回报主事件）、全入口双写与双表独立主键对账**
  - **BlockedBy**：`IT209-11`（**已于 2026-12-08 完成本地 `E2-CONTRACT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/plugins/stock/{__init__,quality,plugin}.py`（`11` / `80` / `374` 行，全部 **`≤ 600` 行**），升级 `plugins/asset_quality_checks.py`（未知资产类型改为显式抛 `ValueError("UNSUPPORTED_ASSET_TYPE:...")`，不再默认落入 `check_crypto_quality`）、`schemas/asset_research_parts/{common,decisions,__init__}.py`（补齐 `PublicAssetType` 与 `StockResearchDetails`）、`services/asset_research/{types,master_data,schedule_policy,reports,term_outcome_quotes}.py`：落地股票 6 期限含息总回报主事件 `stock.total_return_hfq_ratio` + 基准超额回报辅助投影 `stock.excess_vs_index_ratio`，情景价与 `/reference-series` 统一锚定 `total_return_equiv_cny`（彻底消除分红除息符号倒挂）；
    2. 升级 `settings/asset_research.py`（新增 `ASSET_RESEARCH_STOCK_DUAL_WRITE_MODE="OFF"`）、`services/asset_research/stock_dual_write.py`（`553` 行，`≤ 600` 行）与 `services/stock_signal/{service,batch}.py`：将手动单股分析（`source="manual"`）与夜间 SSE50 批量信号（`source="nightly_sse50"`）统一接入 Savepoint 隔离的 `StockDualWriteCoordinator`（支持 `OFF / SHADOW / ENFORCE`），`tasks.py` 保持 `1,000` 行零膨胀；
    3. 升级 `services/asset_research/stock_reconciliation.py`（`427` 行，`≤ 600` 行）：新增 `reconcile_stock_dual_write_tables` 按 `(scope_key, canonical_symbol, as_of_trading_date, trigger_source)` 对两张独立主键表做全外连接对账（新表缺行或不足 6 期限必报 `MISSING_NEW_PREDICTION_DRIFT`），完整保留旧表 `horizon_1d/5d/20d_return` 事后收益字段语义不变。
  - **实测验收证据（`E2-CONTRACT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_stock_6horizon_dual_write_and_reconcile.py` **3 passed**（最大单测 `call` `0.46s < 5.0s`），股票信号与股票分析回归全集零破坏通过。

- [x] **`IT209-14` [209C / FR-01+FR-03] 基金历史复权 NAV 与期权合约链有界损益底座补齐（合拢全部 42 格）**
  - **BlockedBy**：`IT209-11`（**已于 2026-12-08 完成本地 `E2-CONTRACT` 全链路验收；至此全部 7 类资产 × 6 期限 = 42 格 100% 合拢**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/plugins/fund/plugin.py`（**`453` 行**，`≤ 600` 行）并升级 `providers/akshare_parts/fund_fx.py` 与 `plugins/asset_quality_checks.py`：接入基金历史复权净值主事件 `fund.official_adj_nav_return_ratio`（严格遵守境内 T+1 / QDII T+2 `vintage_available_at` 披露滞后，拦截未披露 T+0 净值穿越），补齐场内 ETF 二级市场价 `fund.etf_market_price_cny` 与折溢价 `fund.etf_premium_discount_bps` 辅助投影（场外基金显式标注 `FUND.NOT_APPLICABLE_OFF_EXCHANGE`，运作不满 6 个月拒识 `FUND.TRACK_RECORD_INSUFFICIENT`）；
    2. 新建 `src/backend/app/services/asset_research/plugins/option/plugin.py`（**`509` 行**，`≤ 600` 行）并升级 `plugins/option/costs.py`、`term_forecast_pit.py` 与 `providers/akshare_parts/option_crypto.py`：补齐按张固定费用（`per_contract_*`）向权利金比例成本的折算、同月无套利合约链底座与 BSM/内在价值有界终端损益主事件 `option.contract_bounded_return_ratio >= -1.0`（支持虚值到期归零 `-1.0` 退化点质量，`EXPIRY_CAPPED` 到期期限自动为 `option.iv_change_vol_pts` 标注 `OPTION.IV_NOT_APPLICABLE_AT_EXPIRY`）；
    3. 升级 `services/asset_research/registry.py` 注册全部 7 类具体插件（`stock, bond, fund, futures, option, fx, crypto`），同步更新前端 `priceFanChartGeometry.ts`（`178` 行）与 7 语种各 67 个 `multiHorizon` 词条（`5,556` 键 0 差异，`/asset-analysis` 异步路由 gzip `62,768 B ≤ 184,320 B`）。
  - **实测验收证据（`E2-CONTRACT`）**：`tests/asset_research/test_fund_option_and_42cell_closure.py` **2 passed**（最大单测 `call` `1.48s < 5.0s`），完整走通 **7 类资产 × 6 期限 = 42 格**入库、PIT 参考序列 API、扇形图几何锚点与 `+380d` 到期成绩单闭环；资产研究与股票回归全集 **`799 passed, 6 skipped, 0 failed`**。

- [x] **`IT209-15` [209C / ADR-209-03] 4 阶段领域多智能体结构化 Claim 扩展与 40+ 用例双向对抗回归集**
  - **BlockedBy**：`IT209-05`、`IT209-13`、`IT209-14`（**已于 2026-12-08 完成本地 `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 升级 `src/backend/app/schemas/asset_research_parts/{claims,__init__}.py`（`claims.py` **`79` 行**，`≤ 600` 行）：为 `NumericClaim` 扩展 `claim_role`、`quantile_key`、`stage_id`、`agent_id` 并新增章节级降级记录 `SectionDegradationRecord`；
    2. 升级 `src/backend/app/services/asset_research/evidence_registry.py`（**`505` 行**，`≤ 600` 行）并新建 `src/backend/app/services/asset_research/claim_renderer.py`（**`216` 行**，`≤ 600` 行）：将主事件 6 期限概率/分位数（`asset_term_forecasts`）与类型化辅助指标投影（`asset_term_metric_projections`：`bps`、`vol_pts`、`ratio`、币种金额）统一冻结进服务端 `EvidenceRegistry`（严格遵循 `REGION_RESTRICTED` 脱敏），支持 `{{claim:<id>}}` 确定性单位渲染与多阶段逐章节校验回退合并 `merge_multistage_sections_with_fallback`；
    3. 升级 `src/backend/app/services/asset_research/citation_verifier.py`（**`499` 行**，`≤ 600` 行）：新增 `_VOL_PTS_RE`（`vol_pts` / `波动率点`），强制自由文本量纲与 `NumericClaim.unit` 同类绑定（彻底拦截 `bps` 绑定 `vol_pts`、币种绑定 `ratio` 等跨量纲混绑）、校验 `as_of_at <= cutoff_at` 与 `NON_METRIC_EVIDENCE`，并覆盖中/英/日三语买卖、杠杆、自动执行与保本承诺指令词拦截。
  - **实测验收证据（`E3-ADVERSARIAL`）**：`tests/asset_research/test_numeric_claims_adversarial_v2.py`（**`565` 行**，`≤ 600` 行，单测最大 `call` 耗时 `< 0.20s < 5.0s`）共 **60 项测试**（**45 项变异攻击 100% 拦截** + **7 类资产 14 项合法主/辅指标叙事 100% 零误杀通过** + **1 项多阶段逐章节降级合并测试**）全部通过。

- [x] **`IT209-16` [209C / WP05+FR-10] 4 阶段并行领域多智能体引擎（7 类资产专属阵容）、预算故障恢复与量化 P95 达标**
  - **BlockedBy**：`IT209-06`、`IT209-15`（**已于 2026-12-08 完成本地 `E1-UNIT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `config/asset_research_agents.yaml`（**`264` 行**）与 `src/backend/app/services/asset_research/agents/{__init__,stages,prompts,degradation,engine}.py`（分别为 **`37` / `263` / `130` / `158` / `500` 行**，全部 **`≤ 600` 行**）：覆盖 `stock(11)、bond(14)、fund(15)、futures(13)、option(13)、fx(11)、crypto(12)` 全部 **7 类资产共 89 个研报章节**的 4 阶段并行 DAG（领域分析师并发 → 多空辩论 → 校准/风险合规审计 → 首席研报综合），通过 `ASSET_RESEARCH_MULTI_AGENT_ENABLED` 与 `ASSET_RESEARCH_LLM_PUBLIC_OUTPUT_ENABLED` 受控接入 `report_assembly.py`（**`292` 行**，`≤ 600` 行），并支持持久化冻结 `EvidenceRegistry` 导出历史重验；
    2. 升级 `src/backend/app/services/ai_observability/budget.py`（`629` 行）：采用事件循环弱引用锁字典与 SQLite WAL `BEGIN IMMEDIATE` 跨进程写锁重试机制，严格保障跨进程抢最后一笔额度互斥、上游派发后超时转 `OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED`、未派发超时转 `RELEASED` 及事后晚归幂等 `settle_reservation` 核销；
    3. 升级 `src/backend/app/services/stock_analysis/analysis_engine.py`（**`596` 行**，`≤ 600` 行，`tasks.py` 保持 `1,000` 行 0 修改）：新增 `select_stock_stage_waves` 按 `selected_modules` 裁剪可选阶段、同波次阶段 `asyncio.gather` 并发调用 + `AICallLog` 单会话保序落库及 7 语种 `locale` 输出控制。
  - **实测验收证据（`E1-UNIT` + `E3-ADVERSARIAL`）**：`tests/asset_research/test_multi_agent_engine_and_budget_p95.py`（**`544` 行**，`≤ 600` 行，6 项测试全部通过，最大单测 `call` 耗时 `1.91s < 5.0s`）：跨进程 WAL SQLite 抢最后一笔额度唯一胜出、派发后阶段超时与提交中断恢复 100% 通过；30 任务 0ms Stub-LLM 纯编排与外部校验开销实测 **`FAST` P95 = `119.35ms`（中位数 `38.16ms`，`< 400ms` SLO）**、**`STANDARD / DEEP` P95 = `62.91ms`（中位数 `52.84ms`，`< 800ms` SLO）**；整任务墙钟熔断（`25s / 45s / 75s`）安全排空在途协程并精确按章节降级。资产研究与股票分析回归套件 **`481 passed, 6 skipped, 0 failed`**。

- [x] **`IT209-17` [209C / WP06+FR-07] 知识库切片不可变快照、事后修改拒识与跨租户隔离 RAG 注入**
  - **BlockedBy**：`IT209-09`、`IT209-16`（**已于 2026-12-08 完成本地 `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 升级 `src/backend/app/models/asset_forecast.py`（**`321` 行**，`≤ 450` 行）并新增迁移 `src/backend/alembic/versions/20261208_01_kb_chunk_snapshots.py`（单头 `20261208_01_kb_chunk_snapshots`，91 条连续修订）：落地知识库切片不可变快照表 `kb_chunk_snapshots`（冻结索引时点 `content_sha256`、`chunk_sha256` 与 `indexed_at`），严格保持 `src/backend/app/services/rag_service.py` **`1,187` 行 0 修改**；
    2. 新建 `src/backend/app/services/asset_research/rag_context_types.py`（**`209` 行**，`≤ 600` 行）与 `rag_context_adapter.py`（**`382` 行**，`≤ 400` 行），并接入 `services/asset_research/agents/{prompts,engine}.py`：强制 `JOIN knowledge_bases` 校验 `owner_id == requester_user_id`（跨租户越权返回 `RAG.TENANT_ACCESS_DENIED`），对 `updated_at > cutoff_at` 且无历史快照或快照后静默篡改内容哈希的文档严格返回 `RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF`，对未建立不可变快照的旧文档返回 `RAG.NO_TRUSTED_HISTORICAL_VERSION`；历史到期成绩单严格分离并仅聚合 `system_schedule` 公共记录与当前用户本人 `personal_research` 记录。
  - **实测验收证据（`E3-ADVERSARIAL`）**：`tests/asset_research/test_rag_snapshot_and_tenant_isolation.py`（**`512` 行**，`≤ 600` 行，6 项对抗与端到端测试 100% 通过，最大单测 `call` 耗时 `0.39s < 5.0s`），`test_migration.py`（12 项）、`test_migration_roundtrip.py` 与 `test_stock_analysis_snapshot_grant_storage.py`（29 项）全绿。

- [x] **`IT209-18` [209C / WP07] 前端多智能体证据溯源与多空辩论时间线视图（7 语种对齐）**
  - **BlockedBy**：`IT209-12`、`IT209-16`（**已于 2026-12-08 完成本地 `E2-CONTRACT` 验收；至此子迭代 `209C` 6 项任务全部 100% 收口，累计完成 `18 / 26`**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/frontend/src/components/asset-research/agentDebateHelpers.ts`（**`200` 行**，`≤ 600` 行）与懒加载视图组件 `AgentDebateTimeline.vue`（**`418` 行**，`≤ 450` 行，构建产物 `8.67 kB / gzip 2.68 kB`），扩展 `api/assetResearch.ts`、`types/stockAnalysisReport.ts`、`composables/useAssetAnalysisWorkspace.ts`、`components/asset-research/AssetTaskFormPanel.vue`（**`294` 行**，`≤ 450` 行）并按需挂载至 `views/investment/AssetAnalysisPage.vue`（**`859` 行**，`≤ 1,050` 行）与 `StockAnalysisPage.vue`（**`1,178` 行**，`≤ 1,350` 行）：支持 `FAST / STANDARD / DEEP` 研究深度选择、4 阶段并行执行时间线、多空双盲辩论对照卡片、章节级降级原因标识（`chapterDegradedTag`）与主/辅 `NumericClaim` 法定单位（`ratio / bps / vol_pts / CNY / USDT`）溯源浮层；
    2. 同步补齐 `zh-CN, en-US, ja-JP, de-DE, fr-FR, it-IT, ru-RU` 全部 7 个语种文件各 **41 个** `assetResearch.agentTimeline.*` 词条（7 语种强制对齐词条合计 `108` 个，全量 `5,597` 键 0 差异，0 CJK 硬编码违规）。
  - **实测验收证据（`E2-CONTRACT`）**：`check_i18n_coverage.py --check-parity`、`--strict --cjk-only`、`check_frontend_icon_a11y.py`、`vue-tsc --noEmit`（0 错误）、`eslint . --max-warnings 0`（0 错误 0 警告）、Vitest **`4 files / 51 passed`**、`vite build` 与 `check_bundle_size.sh`（`/asset-analysis` 异步路由 JS 闭包 gzip-9 实测 **`67,704 B` = `66.12 KiB` ≤ `184,320 B` (`180 KiB`)**）全绿。

---

## 子迭代 `209D`：P2 数字货币短中期（`1d/7d/30d/90d`）— 逐键历史审计、复合基准与双基准挑战（`IT209-19` ～ `IT209-22`）

> **阶段放行准则（对齐 `FINAL_REVIEW.md` §1 & `FR-01/09`）**：先盘点提交逐键缺口清单与数据源许可；**严格区分“工程评估流程交付签收”与“模型预测增益签收”**——例如 4 个短中期限中 `1d/7d/30d` 击败双基准而 `90d` 挑战失败时，`209D` 工程任务判定为**已交付**，同时系统唯一判定 `1d/7d/30d` 进入 `OOF_SKILLFUL_PENDING_SHADOW`、而 `90d` 锁定在 `OOF_CALIBRATED`（禁止晋级）。

- [x] **`IT209-19` [209D / FR-09] 复用 `crypto_full_history_recovery` 逐键审计契约出具缺口清单、许可准入与 PIT 宇宙可见性治理**
  - **BlockedBy**：`IT209-07`（**已于 2026-12-08 完成本地 `E2-CONTRACT` + `E4-HIST_OOF` 前置清单验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `config/crypto_pit_universe.json`（覆盖 `BTC/ETH/BNB/SOL/XRP/ADA` 活跃币种与 `LUNA`、`FTT`、`MATIC→POL`、`FTM→S`、`EOS` 退市/迁移币真实上市边界、终止时点与带 `vintage_available_at` 的历史滚动 30d 成交额快照）并升级 `config/asset_research_approved_manifest.json`（新增显式授权 `HISTORICAL_TRAINING` + `DERIVED_RESEARCH` + `RESEARCH_ONLY` 的 `binance_public_spot_archive` 与 `okx_public_spot_archive`）；
    2. 新建 `src/backend/app/services/asset_research/plugins/crypto/universe.py`（**`501` 行**，`≤ 600` 行）：落地 Fail-Closed 数据源许可门禁 `CryptoSourceLicensePolicy`（拦截未注册源 `CRYPTO.SOURCE_LICENSE_UNAPPROVED`、仅限实时展示源用于训练 `CRYPTO.TRAINING_USE_NOT_AUTHORIZED` 与超有效期源 `CRYPTO.SOURCE_EXPIRED_AT_CUTOFF`）与无幸存者偏差的 `CryptoPitUniverseRegistry`（拦截未来成交额快照穿越 `CRYPTO.UNIVERSE_LOOKAHEAD_REJECTED`，精确处理 `MATIC→POL` 停牌切换空窗与前驱币种谱系）；
    3. 新建 `src/backend/app/services/asset_research/plugins/crypto/history_audit.py`（**`509` 行**，`≤ 600` 行）：继承迭代 203 `crypto_full_history_recovery` 逐键审计分类体系，对候选宇宙 13 枚代币 × `1d / 1h` 共 **26 组交易对序列（合计 `712,137` 个期望时间槽）**执行只读键集审计，精确统计头/中/尾缺口与 `closed / source_absent / archive_invalid_bar / unresolved_coverage`，硬锁 `fabricated_bars == 0`，并落盘确定性审计清单 `docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/evidence/E4/crypto_per_key_gap_audit_v1.json`（SHA-256 `b51cf7a07081c078...`）。
  - **实测验收证据（`E2-CONTRACT` + `E4-HIST_OOF` 前置清单）**：`tests/asset_research/crypto/test_crypto_history_composite_and_features_v2.py` 前 3 项测试（头/中/尾四分类与 `fabricated_bars == 0`、未获训练授权源 Fail-Closed 拦截、`2021-11 / 2024-09-05 / 2024-09-11 / 2024-10-20` 四时点退市与迁移币可见性及未来快照穿越拦截）全部通过（单测 `call < 0.05s`）。

- [x] **`IT209-20` [209D / FR-09] 无截断仓库读取器、冻结 `CRYPTO_COMPOSITE_SPOT_USD_V1` 复合基准与 Tier-A / Tier-B（`FORWARD_ONLY`）特征仓**
  - **BlockedBy**：`IT209-19`（**已于 2026-12-08 完成本地 `E1-UNIT` + `E3-ADVERSARIAL` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/plugins/crypto/warehouse_pit_reader.py`（**`391` 行**，`≤ 600` 行）：采用键集游标分块流式读取（`OPEN_TIME_MS > :after_open_ms`，彻底解除 `LIMIT 1000` 截断，实测连续流式读取 `2,450` 根小时线零丢失），完整提取 `TAKER_BUY_BASE_VOLUME`（兼容仓库 `TAKER_BUY_VOLUME`）与 `TRADE_COUNT`，并强制 `CLOSE_TIME_MS <= cutoff_ms` 与 `open_time_ms + step_ms <= cutoff_ms` 拦截盘中未闭合 K 线；
    2. 新建 `src/backend/app/services/asset_research/plugins/crypto/composite_price.py`（**`386` 行**，`≤ 600` 行）：物理隔离 `CRYPTO_SINGLE_VENUE_BINANCE_USDT` 与 `CRYPTO_COMPOSITE_SPOT_USD_V1`（`head_spec_hash` 严格不等），冻结同期 PIT `USDT/USD` 汇率折算（`|depeg_bps| > 50` 标记 `CRYPTO.STABLECOIN_DEPEG_ACTIVE`）、滚动 30d 成交额平方根加权（单所上限 `0.70`）、偏离跨所中位数超 `150 bps` 异常值自动剔除（`CRYPTO.COMPOSITE_VENUE_OUTLIER_EXCLUDED`）与单所临时停报降级（`CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE`）；
    3. 新建 `features_tier_a.py`（**`325` 行**，`≤ 600` 行）、`adapters.py`（**`157` 行**，`≤ 600` 行）与 `features_tier_b.py`（**`187` 行**，`≤ 600` 行）：Tier-A 显式识别中间缺 1 小时 `source_absent` 缺口（`ret_1h_exact = None`，按真实时间跨度 $\Delta h$ 折算 HAR-RV，绝不把 2 小时跳变误作 1 小时收益）并隔离 `MATIC→POL` 切换窗口；Tier-B 绑定真实 `archive_started_at`，在 `HISTORICAL_BACKTEST / WALK_FORWARD_OOF` 或早于归档起点的时点读取直接抛 `ForwardOnlyFeatureAccessError`（`CRYPTO.FORWARD_ONLY_BACKTEST_FORBIDDEN` / `CRYPTO.FORWARD_ONLY_PRE_ARCHIVE_CUTOFF`）。
  - **实测验收证据（`E1-UNIT` + `E3-ADVERSARIAL`）**：`tests/asset_research/crypto/` 全集 **`13 passed`**（含 `test_crypto_history_composite_and_features_v2.py` 7 大场景全覆盖，所有单测 `call < 0.05s < 5.0s`），`ruff`（0 违规）、`mypy`（10 文件 0 错误）、Bandit（0 告警）与 `check_complexity_budget.py` 全绿。

- [x] **`IT209-21` [209D / WP09] 数字货币 `1d/7d/30d/90d` Direct Multi-Horizon 异构模型（汇入唯一终端分布 $\hat{F}^*_{t,h}$）**
  - **BlockedBy**：`IT209-10`、`IT209-20`（**已于 2026-12-08 完成本地 `E1-UNIT` 验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/plugins/crypto/volatility_har_garch.py`（**`338` 行**，`≤ 600` 行）：融合 1h 缺口感知 HAR-RV（`1d/7d/30d` 对数波动率 Ridge 回归）与平稳约束非对称 GJR-GARCH(1,1)（$\alpha + \frac{1}{2}\gamma + \beta < 0.992$，有界 L-BFGS-B QML 估计与多步解析方差递推），输出纯 JSON 可序列化的正尺度 $\hat{\sigma}_{t,h}$、下行非对称度与三档波动率状态类别；
    2. 新建 `src/backend/app/services/asset_research/plugins/crypto/forecaster_short_mid.py`（**`429` 行**，`≤ 600` 行）：对 `1d / 7d / 30d / 90d` 四个短中期限独立建立浅层正则化 `HistGradientBoostingRegressor(loss="quantile", max_depth=3, max_leaf_nodes=7)`（结合缓存式 `ThreadpoolController(limits=1)` 单线程确定性执行与批量向量化推理），将预测分位数 $\max(-1.0, \hat{\sigma}_{t,h}\hat{z}_{t,h}(u_k))$、共形偏移与单调 PIT 校准器统一汇入 `IT209-10` 的唯一终端分布 `CanonicalTerminalDistribution` 导出全部方向概率与价格/收益分位数。
  - **实测验收证据（`E1-UNIT`）**：`test_it209_21_direct_multi_horizon_bitwise_reproducibility_and_cdf_invariants` 双实例从零重训与 JSON 往返在全部 4 个期限上逐位 `100%` 恒等复现且满足 4.1 节全部数学不变量，单测 `call` 耗时 **`1.19s < 5.0s`**。

- [x] **`IT209-22` [209D / WP10] 短中期嵌套 Purged/Embargoed Walk-Forward OOF 证据包与逐 `(币种, 期限)` 双基准判定闭环**
  - **BlockedBy**：`IT209-21`（**已于 2026-12-08 完成本地 `E1-UNIT` + `E4-HIST_OOF` 管线与离线夹具证据包验收；至此子迭代 `209D` 4 项任务全部收口，累计完成 `22 / 26`**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/trial_ledger.py`（**`299` 行**，`≤ 600` 行）：落地预注册实验台账 `TrialLedger`（生成经校验的 `TrialManifest` 与 SHA-256 哈希）、检验族内步进式 `benjamini_hochberg_fdr` 多重检验校正及配对块 Bootstrap 双基准（经验 Climatology + 同中性带零漂移 `VolatilityRW`）Brier 技能分检验；
    2. 新建 `src/backend/app/services/asset_research/plugins/crypto/walk_forward_folds.py`（**`196` 行**，`≤ 600` 行）与 `walk_forward_runner.py`（**`507` 行**，`≤ 600` 行）：执行严格按实际到期日历跨度 Purge（`max_train_maturity_ms <= min_cal_open_ms`）与 Embargo（`max_cal_maturity_ms + embargo_ms <= min_test_open_ms`）的三段式嵌套 OOF，逐 `(coin, horizon)` 独立联动 `classify_disclosure_tier` 7 状态机判定，并严格分离 `engineering_pipeline_passed` 与逐头 `skill_challenge_passed`；同时在 `docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/evidence/E4/crypto_short_mid_oof_evidence_v1.json` 落盘 12 头 OOF 证据包（SHA-256 `da33451168fc99e5...`，显式标注 `live_warehouse_e4_human_signoff_required=true`，绝不以离线管线绿灯代签真实仓库 `E4-HIST_OOF` 人工复审）。
  - **实测验收证据（`E1-UNIT` + `E4-HIST_OOF` 管线契约）**：`tests/asset_research/crypto/test_crypto_short_mid_forecaster_and_oof_v2.py`（**`365` 行**，`≤ 600` 行）专项验证“`BTC` 四个期限中 `1d/7d/30d` 击败双基准进入 `OOF_SKILLFUL_PENDING_SHADOW`（`SHADOW_QUALIFYING`），而 `90d` 挑战失败但区间校准合格锁定 `OOF_CALIBRATED`（`SHADOW_ONLY`），同时 `engineering_pipeline_passed == True`”（单测 `call` 耗时 **`1.37s < 5.0s`**）及失校准回退 `BASELINE_UNCALIBRATED`；`tests/asset_research/crypto` 全集 **`16 passed`**，`ruff`（0 违规）、`mypy`（15 文件 0 错误）、Bandit（0 告警）与复杂度门禁全绿。

---

## 子迭代 `209E`：P2 数字货币长周期（`180d/365d`）池化、故障恢复影子调度与三层分开签收（`IT209-23` ～ `IT209-26`）

> **阶段放行准则（对齐 `FINAL_REVIEW.md` §1）**：**严格分开签收** ① 工程代码与容错交付（`E1–E3`）、② 真实历史 OOF 评估报告（`E4`）、③ 按真实日历时间积累的前向影子观测与模型最终晋级（`E5`）——在 `180d / 365d` 前向样本尚未自然到期前，模型晋级状态必须如实保持待验（`OOF_SKILLFUL_PENDING_SHADOW` 或 `SCENARIO_CONE_ONLY`），绝不以脚本跑通代签晋级。

- [x] **`IT209-23` [209E / WP09+FR-06] 数字货币 `180d/365d` 不均权相关性感知池化、留一币种验证与 $N_{\text{eff}}$ 硬降级**
  - **BlockedBy**：`IT209-22`（**已于 2026-12-08 完成本地 `E3-ADVERSARIAL` + `E4-HIST_OOF` 管线与离线证据包验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/plugins/crypto/forecaster_long_pooled.py`（**`589` 行**，`≤ 600` 行）与 `long_pooled_loco_runner.py`（**`489` 行**，`≤ 600` 行）：严格在逐样本历史时点可见 PIT 宇宙（`CryptoPitUniverseRegistry.visible_members_at`）上过滤训练/评估观测（自动剔除退市后或未满准入边界样本，拦截伪造提前到期时间戳与未来成交额快照穿越 `CRYPTO.UNIVERSE_LOOKAHEAD_REJECTED`）；通过注水投影（`waterfill_capped_simplex_weights`）与评估集分层上限截断（`cap_eval_samples_to_quarter_share`）同时强制 `max_training_weight <= 0.25`、`max_eval_sample_share <= 0.25` 且活跃池化币种数 `>= 4`（少于 4 币或未平衡评估占比 `> 0.25` 自动退化为单币种有效样本数）；融合浅层强 L2 正则化分位数树与 `volatility_cone` 长期收缩先验汇入唯一终端分布 `CanonicalTerminalDistribution`；
    2. 留一币种交叉验证（`run_leave_one_coin_out_pooled_oof`）按单币自有时间轴隔离评估窗口并执行跨币种物理期限成熟过滤（`max(maturity_time_ms, open_time_ms + h_days * DAY_MS) + embargo_ms <= min_test_open`），联动正部残差相关矩阵核算非空成熟日期桶 $N_{\text{eff}}(h)$（当 $N_{\text{eff}} < 10$ 时硬性输出 `SCENARIO_CONE_ONLY`、`INELIGIBLE` 并清空全部 4 个方向概率），同时在 `docs/iterations/迭代209-多资产多期限概率预测与领域多智能体研报升级计划/evidence/E4/crypto_long_pooled_oof_evidence_v1.json` 落盘长周期证据包（SHA-256 `b042acecd5dfdb23...`，显式标注 `live_warehouse_e4_human_signoff_required=true` 与 `e5_forward_shadow_status="PENDING_WALL_CLOCK_MATURITY"`）。
  - **实测验收证据（`E3-ADVERSARIAL` + `E4-HIST_OOF` 管线契约）**：`tests/asset_research/crypto/test_crypto_long_pooled_and_agent_claims_v2.py`（**`578` 行**，`≤ 600` 行）前 2 项测试专项验证 PIT 退市样本剔除、`<= 0.25` 训练/评估权重上限、留一币种交叉验证、合法期限跨币种时间平移 `+850%` 冲击与伪造提前到期两种篡改攻击下逐位 **0.0 泄漏**、少于 4 币与未平衡占比 `> 0.25` 自动退化，以及 $N_{\text{eff}} < 10$ 硬降级 `SCENARIO_CONE_ONLY` 清空四概率，100% 通过。

- [x] **`IT209-24` [209E / WP11] 数字货币专属 4 智能体归因、主/辅指标 `NumericClaim` 绑定与辖区合规联动**
  - **BlockedBy**：`IT209-16`、`IT209-23`（**已于 2026-12-08 完成本地 `E3-ADVERSARIAL` 验收；累计完成 `24 / 26`**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 升级 `config/asset_research_agents.yaml`（**`267` 行**）并新建 `src/backend/app/services/asset_research/plugins/crypto/report_claims.py`（**`550` 行**，`≤ 600` 行）：对齐数字货币 4 位阶段一领域专家（`crypto_microstructure_venue_analyst`、`crypto_derivatives_funding_analyst`、`crypto_onchain_tokenomics_analyst`、`crypto_custody_depeg_analyst`）+ 多空双盲辩论 + 校准/合规审计官 + 首席综合官共 12 个章节归属，统一通过外部不可变 `EvidenceRegistry` 与 `render_claim_placeholders` 绑定主现货回报分布（`ratio` / 参考价 `USDT`/`USD`，在 `180d/365d` `SCENARIO_CONE_ONLY` 下自动仅绑定分位锥且零伪造方向概率）以及辅助指标 `crypto.stablecoin_depeg_bps`（`bps`）与 `crypto.perp_funding_cum_ratio`（`ratio`）；
    2. 联动 `AssetResearchCompliancePolicy` 落实受限辖区双态逐字段可见性：默认受限 `REGION_RESTRICTED`（`CN` 未获签署时锁定 `AVOID / REGION_RESTRICTED / INDETERMINATE / NONE`，全量清空 `term_forecasts` 概率、分位数与辅助投影且 0 定量分布 Claim）与获法务签署 `RESEARCH_DISTRIBUTION_ONLY`（保留客观分位锥、校准概率与 `depeg_bps / perp_funding` 定量 Claim，锁定 `HOLD / RESEARCH_ONLY / INDETERMINATE / NONE` 并拦截中英日买卖及杠杆指令词）。
  - **实测验收证据（`E3-ADVERSARIAL`）**：`test_crypto_long_pooled_and_agent_claims_v2.py` 后 2 项测试覆盖 4 领域专家与 `DomainMultiAgentEngine` 12 章节 0 降级 100% 校验通过、`depeg_bps` 跨量纲冒充 `ratio` / `perp_funding` 错期限 `365d` / 杠杆与买卖指令词变异 100% 拦截，以及 `REGION_RESTRICTED` 与 `RESEARCH_DISTRIBUTION_ONLY` 双态逐字段可见性断言全绿。

- [x] **`IT209-25` [209E / WP11+FR-10] UTC `00:10` 影子调度租约栅栏、昨日收盘延迟原截止点重试与三计数披露**
  - **BlockedBy**：`IT209-09`、`IT209-23`（**已于 2026-12-08 完成本地 `E3-ADVERSARIAL` + `E5-SHADOW` 调度容错验收**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/app/services/asset_research/schedule_runner.py`（**`418` 行**，`≤ 600` 行）并升级 `scheduler.py`（**`488` 行**，`≤ 600` 行）与 `orchestrator.py`（**`2,385` 行**，`≤ 2,550` 行）：冻结 `(canonical_id, schedule_version, business_date_utc, nominal_cutoff_at=00:00:00Z)` 幂等业务键；昨日 `00:00Z` 收盘 Bar 未就绪时 Fail-Closed 返回 `SCHEDULE.NOMINAL_CLOSE_OBSERVATION_DELAYED`，跨小时及跨入次日（`D+1`）指数退避重试仍强制查询原 `cutoff_at = nominal_cutoff_at`；无数据库写锁执行上游采集，写库阶段前（`begin_fenced_schedule_write_phase`）与提交前（`fence_and_finalize_schedule_lease`）通过 `UPDATE asset_signal_schedules ... WHERE id=:id AND lease_token=:token AND lease_expires_at > :fence_now` 单事务乐观 CAS 栅栏原子提交父预测 + 6 期限 + 辅助投影 + Outcome + Run（租约过期或被接管时整事务回滚，`0` 半成品残留行）；
    2. 升级 `src/backend/app/services/asset_research/drift.py`（**`253` 行**，`≤ 600` 行）：新增 `ShadowScheduleMonitoringSnapshot` 与 `collect_shadow_schedule_monitoring`，严格分离披露 `trigger_count`、`predictions_emitted_count` 与 `outcomes_matured_count`（并输出逐期限已成熟/待成熟计数与 `pending_wall_clock_horizons`），同时在 [`evidence/E5/shadow_schedule_maturity_ledger_v1.json`](evidence/E5/shadow_schedule_maturity_ledger_v1.json) 归档确定性成熟账本（`content_sha256 = 6fa0efe11232511ad780b9ea46708ec5191d35324e6f93b90ca6755661b55c9a`）。
  - **实测验收证据（`E3-ADVERSARIAL` + `E5-SHADOW`）**：`tests/asset_research/test_shadow_schedule_lease_and_recovery_v2.py`（**`580` 行**，`≤ 600` 行，3 大测试覆盖全部 4 项 DoD 场景，单测最大 `call` 耗时 `0.26s < 5.0s`）及既有 `test_schedule_runner.py`（11 项）+ `test_schedules.py`（6 项）+ `test_schedule_policy.py`（8 项）合计 **`28 passed`** 100% 通过。

- [x] **`IT209-26` [209E / Gate] 42 格全矩阵回归、分层门禁执行与 `E1–E5` 三层独立签收归档**
  - **BlockedBy**：`IT209-18`、`IT209-24`、`IT209-25`（**已于 2026-12-08 完成本地 `E1–E3` 工程总验收与 `E4 / E5` 三层独立签收归档；至此迭代 209 全部 `26 / 26` 项原子任务 100% 收口**）
  - **涉及文件与精确行数硬指标（实测交付结果）**：
    1. 新建 `src/backend/tests/asset_research/test_it209_42cell_acceptance.py`（**`478` 行**，`≤ 600` 行，3 项全矩阵回归单测最大 `call` 耗时 `0.99s < 5.0s`）并固化 [`evidence/E4/it209_42cell_matrix_ledger_v1.json`](evidence/E4/it209_42cell_matrix_ledger_v1.json)（`content_sha256 = 9732ff2b3247fdfc5ea5982ddff082e1a9ee4ee3cc240d1828c2a3b06c7a96aa`）：逐格核验 7 类资产 × 6 期限 = **42 格**主事件（`ratio`）、辅助投影（`bps / vol_pts / ratio / CNY`）、概率/分位数单调不变量、8 类降级契约、精确历史到期计分、WP00 六大核心文件净余量（`352～1,289` 行 `>= 250` 行）及 `rag_context_adapter.py`（`395` 行 `<= 400` 行）；
    2. 编制归档 [`ACCEPTANCE.md`](ACCEPTANCE.md) 并同步更新 [README.md](README.md) 与 [`docs/iterations/README.md`](../README.md)：严格分列 ① **`E1 / E2 / E3` 工程与契约交付 `ACCEPTED_LOCAL`（26 / 26）**、② **`E4-HIST_OOF` 历史样本外评估管线已交付 / 真实仓库人工复审待独立签收（`PENDING_LIVE_WAREHOUSE_HUMAN_REVIEW`）**、③ **`E5-SHADOW` 前向影子调度已交付 / 未满真实日历墙钟周期的 `180d/365d` 及未满 60 条成熟前向样本的各预测头显式列为 `PENDING_WALL_CLOCK_MATURITY`（严禁提前标为 `PROMOTED`）**。
  - **实测验收证据（`Gate-A` + `Gate-B2`）**：后端资产研究与股票全集 **897 项回归 `891 passed, 6 skipped, 0 failed`**，`mypy` 125 源文件 0 错误，Bandit 0 HIGH，Ruff 0 违规，Alembic 91 连续修订唯一单头 `20261208_01_kb_chunk_snapshots` 且 SQLite 带旧行升降级往返 + 六资产到期计分 `9 passed`；前端 7 语种 `5,597` 键 0 差异、0 CJK 违规、`vue-tsc` 0 错误、`eslint` 0 警告、Vitest 全绿、`/asset-analysis` 异步路由 JS 闭包 gzip-9 **`67,704 B` (`66.12 KiB`) `<= 184,320 B` (`180 KiB`)**。

---

## 经终审校准的分层可执行验证命令集（失败即停 `set -euo pipefail`）

### Gate-A：本机/CI 确定性静态、契约、单测（`< 5s`）与前端包体积门禁

```bash
#!/usr/bin/env bash
set -euo pipefail

# 本机默认使用项目 Anaconda base 环境，CI 环境可通过外部导出 PYTHON 覆盖
if [ -z "${PYTHON:-}" ]; then
  if [ -x "/Users/yunjinqi/opt/anaconda3/bin/python" ]; then
    export PYTHON="/Users/yunjinqi/opt/anaconda3/bin/python"
  else
    export PYTHON="python3"
  fi
fi

echo "=== [1/6] 生成物、全仓文档链接与四文件依赖锁一致性 ==="
./scripts/ci/check-generated-artifacts.sh
"$PYTHON" scripts/ci/check_doc_links.py
"$PYTHON" scripts/ci/check_deps_sync.py
"$PYTHON" scripts/ci/check_prod_lock_singleton.py
if [ "${CI_CANONICAL_LOCK_VENV:-0}" = "1" ]; then
  "$PYTHON" scripts/ci/check_lockfile_sync.py config/requirements-dev.lock
fi

echo "=== [2/6] 大文件棘轮、6主文件余量(>=250行)+新包单文件(<=600行)、圈复杂度与API兼容 ==="
"$PYTHON" scripts/ci/large_file_ratchet.py
"$PYTHON" scripts/ci/check_complexity_budget.py
if [ -f "openapi.json" ] && [ -f "openapi-base.json" ]; then
  "$PYTHON" scripts/ci/check_api_compat.py openapi.json openapi-base.json
fi

echo "=== [3/6] Alembic 单头、相对基线严格迁移安全与 SQLite ORM 零漂移 ==="
"$PYTHON" scripts/ci/check_alembic_heads.py
"$PYTHON" scripts/ci/check_migration_safety.py --strict --base-ref "${BASE_REF:-origin/dev}"
"$PYTHON" scripts/ci/check_orm_schema_drift.py

echo "=== [4/6] 后端 Bandit（对齐 CI 工作目录）、Ruff 格式/排序、Mypy 零错误棘轮 ==="
(
  cd src/backend
  ../../scripts/ci/bandit_gate.sh app
  "$PYTHON" -m ruff format --check .
  "$PYTHON" -m ruff check . --select I
  "$PYTHON" -m ruff check app tests
  "$PYTHON" ../../scripts/ci/mypy_ratchet.py
)

echo "=== [5/6] 后端固定 tests/pytest.ini 配置执行资产研究与真实股票测试集（核验收集数与单测耗时） ==="
(
  cd src/backend
  "$PYTHON" -m pytest -c tests/pytest.ini \
    tests/asset_research \
    tests/test_stock_signal_*.py \
    tests/test_stock_analysis_*.py \
    --durations=25 -q
)

echo "=== [6/6] 前端 7 语种完整性断言、CJK 硬编码、无障碍图标、构建及首屏/工作台路由体积预算 ==="
"$PYTHON" scripts/dev/check_i18n_coverage.py --check-parity
"$PYTHON" scripts/dev/check_i18n_coverage.py --strict --cjk-only
"$PYTHON" scripts/ci/check_frontend_icon_a11y.py
(
  cd src/frontend
  npm run typecheck
  npm run lint
  npx vitest run src/i18n/__tests__/locale-completeness.test.ts
  npm run test -- --run
  npm run build
)
./scripts/ci/check_bundle_size.sh
```

### Gate-B：一次性数据库集成门禁（三库带旧行升降级回读 + 一次性 MySQL 六资产到期计分夹具）

> 前置条件：提供空的临时一次性 MySQL 库 `DISPOSABLE_MYSQL_URL`（库名须匹配 `^codex_iter191_six_asset_[A-Za-z0-9_]{1,48}$` 并先执行 `alembic upgrade head`）及一次性 PostgreSQL 库 `DISPOSABLE_PG_URL`。

```bash
#!/usr/bin/env bash
set -euo pipefail
export PYTHON="${PYTHON:-/Users/yunjinqi/opt/anaconda3/bin/python}"

: "${DISPOSABLE_MYSQL_URL:?必须显式传入一次性 MySQL URL (codex_iter191_six_asset_<suffix>)}"

echo "=== [Gate-B1] 一次性 MySQL 六资产任务生命周期与到期计分夹具 ==="
(
  cd src/backend
  DATABASE_URL="$DISPOSABLE_MYSQL_URL" "$PYTHON" -m alembic upgrade head
)
"$PYTHON" scripts/ci/run_asset_research_six_asset_fixture.py \
  --database-url "$DISPOSABLE_MYSQL_URL" \
  --confirm-disposable

echo "=== [Gate-B2] SQLite / MySQL / PostgreSQL 预置历史旧行 upgrade -> 回读 -> downgrade -1 -> upgrade 往返核验 ==="
(
  cd src/backend
  "$PYTHON" -m pytest -c tests/pytest.ini tests/asset_research/test_migration_roundtrip.py -q
)
```
