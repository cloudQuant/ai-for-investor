# 迭代209 分层验收与三层独立签收报告（ACCEPTANCE v2.1）

> 验收日期：2026-12-08（Asia/Tokyo）
> 计划基线：[README.md](README.md) · [PLAN.md](PLAN.md) · [TODO.md](TODO.md) · [FINAL_REVIEW.md](FINAL_REVIEW.md) · [REVIEW_SYNTHESIS.md](REVIEW_SYNTHESIS.md)
> 覆盖范围：`209A`（`IT209-01..06`）、`209B`（`IT209-07..12`）、`209C`（`IT209-13..18`）、`209D`（`IT209-19..22`）、`209E`（`IT209-23..26`）全部 **26 / 26** 项原子任务（7 类资产 × 6 个标准期限 = **42 格**全矩阵 + 4 阶段并行领域多智能体 + UTC `00:10` 影子调度租约恢复）
> 非协商合规红线：全链路维持 `execution_disabled = true`，零实盘/模拟盘自动下单，零杠杆仓位推荐，零“研报转回测策略代码”生成；默认受限辖区维持 Fail-Closed 合规拦截。

---

## 1. 三层独立签收总览（严格对齐 `FINAL_REVIEW.md` §1、§3、§4）

遵照 `FINAL_REVIEW.md` 终审放行铁律，**自动化测试脚本退出码为 `0` 仅代表 `E1 / E2 / E3` 工程与契约门禁通过**，绝不自动代签真实历史样本外模型能力（`E4-HIST_OOF`）或按真实日历墙钟积累的前向影子晋级（`E5-SHADOW`）。三层签收状态严格物理分离如下：

| 签收层级 | 证据等级代码 | 当前独立签收结论 | 结论依据与边界约束 |
|---|---|---|---|
| **第一层：工程代码、契约与对抗容错交付** | `E1-UNIT` / `E2-CONTRACT` / `E3-ADVERSARIAL` | **`ACCEPTED_LOCAL`（26 / 26 全部完成）** | 42 格主/辅指标双表结构、唯一终端分布 $\hat{F}^*_{t,h}$、多版本 Vintage 隔离、官方日历收盘治理、不可变 `EvidenceRegistry` 外部数值校验、7 类资产 4 阶段多智能体、不可变切片快照跨租户 RAG、7 语种前端工作台及 UTC `00:10` 租约栅栏影子调度全部通过本地 `Gate-A` 与 SQLite `Gate-B2` 验证（一次性外部 MySQL/PostgreSQL 实例见 §5 环境披露） |
| **第二层：历史样本外（OOF）模型能力与双基准挑战** | `E4-HIST_OOF` | **`PIPELINE_DELIVERED` / `PENDING_LIVE_WAREHOUSE_HUMAN_REVIEW`** | 逐键缺口审计器、嵌套 Purged/Embargoed Walk-Forward 双基准（Climatology + `VolatilityRW`）+ BH-FDR 检验管线、`180d/365d` 不均权跨币种 LOCO 池化与 $N_{\text{eff}} < 10$ 硬降级管线已交付并归档确定性证据包（见 §3.2）；**接入生产/完整历史行情仓库后的 `E4` 增益结论须由量化研究与风控负责人独立人工复审签收（`live_warehouse_e4_human_signoff_required = true`）** |
| **第三层：真实日历墙钟前向影子积累与模型晋级** | `E5-SHADOW` | **`SHADOW_RUNNER_DELIVERED` / `PENDING_WALL_CLOCK_MATURITY`** | UTC `00:10` 影子调度、昨日收盘延迟跨日锁死 `00:00Z` 重试、单事务 CAS 租约栅栏（过期晚归 `0` 半成品行）与三计数分离监控已交付并归档账本（见 §3.3）；**未满真实日历墙钟成熟周期的 `180d` / `365d` 预测头及全部前向成熟样本未满 `60` 条的预测头显式保持 `PENDING_WALL_CLOCK_MATURITY`，运行时严禁跳级标为 `PROMOTED`** |

---

## 2. WP00 六大高危文件余量与新模块行数硬红线核验

由 `src/backend/tests/asset_research/test_it209_42cell_acceptance.py::test_it209_26_wp00_line_budgets_and_three_tier_evidence_separation` 自动化强校验通过：

### 2.1 六大前置拆解核心文件余量台账（均满足 `>= 250` 行净余量要求）

| 文件路径 | 迭代前棘轮基线 | IT209 上限红线 | 当前实测行数 | 相对原基线释放净余量 | 结论 |
|---|---:|---:|---:|---:|---|
| `src/backend/app/schemas/asset_research.py` | `1,300` | `<= 180` | **`11`** | **`1,289` 行**（`>= 250`） | PASS |
| `src/backend/app/services/asset_research/providers/akshare.py` | `1,310` | `<= 150` | **`135`** | **`1,175` 行**（`>= 250`） | PASS |
| `src/backend/app/services/asset_research/orchestrator.py` | `3,044` | `<= 2,550` | **`2,385`** | **`659` 行**（`>= 250`） | PASS |
| `src/backend/app/services/stock_analysis/pipeline.py` | `1,124` | `<= 850` | **`772`** | **`352` 行**（`>= 250`） | PASS |
| `src/frontend/src/views/investment/AssetAnalysisPage.vue` | `1,512` | `<= 1,050` | **`859`** | **`653` 行**（`>= 250`） | PASS |
| `src/frontend/src/views/investment/StockAnalysisPage.vue` | `1,615` | `<= 1,350` | **`1,178`** | **`437` 行**（`>= 250`） | PASS |

### 2.2 受保护文件零侵入与新增子模块单文件预算核验

- **受保护零侵入文件**：
  - `src/backend/app/services/rag_service.py`：**`1,187` 行**（`git diff` 为 `0` 修改，通过独立 `rag_context_adapter.py` **`395` 行 `<= 400` 行**只读适配）；
  - `src/backend/app/services/stock_analysis/tasks.py`：**`1,000` 行**（`0` 修改）；
  - `src/backend/app/models/asset_research.py`：**`980` 行**（`<= 985` 行红线）；
  - `src/backend/app/models/asset_forecast.py`：**`321` 行**（`<= 450` 行红线）。
- **新增/重写子模块行数红线**：
  - 后端全部新增/拆解 `.py` 模块（含 `schemas/asset_research_parts/*`、`providers/akshare_parts/*`、`forecasting/*`、`plugins/{stock,bond,fund,futures,option,fx,crypto}/*`、`agents/*`、`schedule_runner.py` `418` 行、`scheduler.py` `488` 行、`drift.py` `253` 行及新增测试文件 `test_shadow_schedule_lease_and_recovery_v2.py` `580` 行、`test_it209_42cell_acceptance.py` `478` 行）100% 满足 **`<= 600` 行**；
  - 前端全部新增 `.ts` 模块满足 **`<= 600` 行**，全部新增 `.vue` 组件（`AssetTaskFormPanel.vue` `294` 行、`CalibrationReliabilityBadge.vue` `210` 行、`MultiHorizonProbMatrix.vue` `438` 行、`PriceFanChart.vue` `340` 行、`AgentDebateTimeline.vue` `418` 行）100% 满足 **`<= 450` 行**。

---

## 3. 42 格全矩阵契约台账与 `E4 / E5` 独立归档证据包

### 3.1 七类资产 × 六期限（42 格）主/辅指标、日历与降级契约总表（`E1–E3` 已验证）

完整 42 格逐格输入、概率/分位数、稳定 `head_spec_hash`、辅助指标投影及精确历史到期计分结果已固化归档于 [`evidence/E4/it209_42cell_matrix_ledger_v1.json`](evidence/E4/it209_42cell_matrix_ledger_v1.json)（自校验 `content_sha256 = 9732ff2b3247fdfc5ea5982ddff082e1a9ee4ee3cc240d1828c2a3b06c7a96aa`）：

| 资产类别 | 样例 `canonical_id` | 6 标准期限 | 主经济事件 `primary_metric_code`（统一 `ratio`） | 类型化辅助投影 `metric_code (unit)` | 场所日历 | 已验证核心降级与边界契约 |
|---|---|---|---|---|---|---|
| **期货 (`futures`)** | `futures:CFFEX:IF2612:CNY` | `1d..365d`（格 1–6） | `futures.contract_settlement_return_ratio` | `futures.roll_adjusted_return_ratio (ratio)` | `CFFEX` | 合约到期早于目标锚点触发 `EXPIRY_CAPPED`（冻结 `requested_horizon_code` 与 `effective_horizon_code`），同日退出事件计分分母去重 |
| **债券 (`bond`)** | `bond:IB:240015:CNY` | `1d..365d`（格 7–12） | `bond.dirty_total_return_ratio` | `bond.ytm_change_bps (bps)` | `IB_CN_BOND` | 全价含息总回报（`ratio`）与到期收益率变动（`bps`）双表物理分离并独立计分 |
| **外汇 (`fx`)** | `fx:CFETS:USDCNY:SPOT:CNY` | `1d..365d`（格 13–18） | `fx.spot_mid_return_ratio` | `fx.carry_inclusive_return_ratio (ratio)` | `FX_NY17` | 纽约 `17:00 ET` 夏令时感知收盘、`price_convention` 倒数源归一化、默认 `CN` `REGION_RESTRICTED` 脱敏 |
| **数字货币 (`crypto`)** | `crypto:BINANCE:ETHUSDT:SPOT:USDT` 及 `CRYPTO_COMPOSITE_SPOT_USD_V1` | `1d..365d`（格 19–24） | `crypto.binance_usdt_spot_return_ratio` / `crypto.composite_spot_usd_return_ratio` | `crypto.perp_funding_cum_ratio (ratio)`、`crypto.stablecoin_depeg_bps (bps)` | `UTC_24X7` | 单所 `USDT` 与多所复合 `USD` `head_spec_hash` 物理隔离；`180d/365d` 在 $N_{\text{eff}} < 10$ 时硬降级 `SCENARIO_CONE_ONLY` 清空四概率；受限辖区双态可见性 |
| **股票 (`stock`)** | `stock:SSE:600036.SH:CNY` | `1d..365d`（格 25–30） | `stock.total_return_hfq_ratio` | `stock.excess_vs_index_ratio (ratio)` | `SSE` | 后复权含息总回报锚定 `total_return_equiv_cny`；手动与夜间批跑 `StockDualWriteCoordinator` 双入口落库及独立主键全外连接对账 |
| **基金 (`fund`)** | `fund:SSE:510300.SH:CNY` | `1d..365d`（格 31–36） | `fund.official_adj_nav_return_ratio` | `fund.etf_market_price_cny (CNY)`、`fund.etf_premium_discount_bps (bps)` | `SSE_FUND_NAV` | 境内 `T+1` / QDII `T+2` `vintage_available_at` 披露滞后隔离；场外基金标注 `FUND.NOT_APPLICABLE_OFF_EXCHANGE`；不满 6 个月拒识 `FUND.TRACK_RECORD_INSUFFICIENT` |
| **期权 (`option`)** | `option:SSE:10007501.SH:CNY` | `1d..365d`（格 37–42） | `option.contract_bounded_return_ratio` | `option.iv_change_vol_pts (vol_pts)`、`option.underlying_return_ratio (ratio)` | `SSE` | 权利金损益有界支撑 $[-1.0, +\infty)$ 与虚值归零点质量（`J=1` 无异常）；`EXPIRY_CAPPED` 到期期限自动标注 `OPTION.IV_NOT_APPLICABLE_AT_EXPIRY` |

此外，`calendar.py` 全局拦截无收盘时点（`COMMON.CALENDAR_CLOSE_TIME_MISSING`）与超出官方已发布节假日覆盖末日（`COMMON.CALENDAR_COVERAGE_INSUFFICIENT`），绝不猜测未来节假日。

### 3.2 `E4-HIST_OOF` 归档证据包清单与人工复审门禁

| 归档证据文件路径 | `schema_version` | 自校验 SHA-256 指纹 | 核心审计内容与签收状态 |
|---|---|---|---|
| [`evidence/E4/crypto_per_key_gap_audit_v1.json`](evidence/E4/crypto_per_key_gap_audit_v1.json) | `crypto-per-key-gap-audit-v1` | `b51cf7a07081c078ceb5c6b7a2109fd28117b01fbb7cfe3e5267a735c52cf0a2` | 覆盖 `BTC/ETH/BNB/SOL/XRP/ADA` 与 `LUNA/FTT/MATIC/POL/FTM/S/EOS` 退市/迁移币共 13 代币 × `1d/1h` = **26 组序列（`712,137` 个时间槽）**逐键审计，硬锁 `fabricated_bars == 0` |
| [`evidence/E4/crypto_short_mid_oof_evidence_v1.json`](evidence/E4/crypto_short_mid_oof_evidence_v1.json) | `crypto-short-mid-oof-evidence-v1` | `da33451168fc99e504a913917930b8da409c72e3a0e3885768e329f1a24876c2`（`TrialManifest`: `91c3d0314907c092a2c16eefa9a377f65ffa1aaf22114a205cc452217c5d7c9a`） | `BTC/ETH/SOL × 1d/7d/30d/90d` 12 头嵌套 Purged/Embargoed OOF 双基准 + BH-FDR 判定：胜出头进 `OOF_SKILLFUL_PENDING_SHADOW`（`SHADOW_QUALIFYING`），挑战未过但校准合格头（如 `BTC:90d`、`ETH:30d/90d`）锁入 `OOF_CALIBRATED`（`SHADOW_ONLY`），失校准头（`ETH:1d`）回退 `BASELINE_UNCALIBRATED`；**`live_warehouse_e4_human_signoff_required = true`（待生产历史仓人工签收）** |
| [`evidence/E4/crypto_long_pooled_oof_evidence_v1.json`](evidence/E4/crypto_long_pooled_oof_evidence_v1.json) | `crypto-long-pooled-oof-evidence-v1` | `b042acecd5dfdb23aa9e39bde5a4b34666d300552bcb6577d3092f7e5e947845`（`TrialManifest`: `1176984ef45da3ecd0f6b33ddd743304173a5decc05c4f3cdf4ca127ce8dd266`） | `180d/365d` 6 活跃币种 LOCO 池化（`max_training_weight = 0.25`，`max_eval_sample_share = 0.166667`，`loco_zero_cross_coin_overlap = true`）；实测有效样本数 $N_{\text{eff}}(180\text{d}) = 2.67 < 10$、$N_{\text{eff}}(365\text{d}) = 1.33 < 10$，自动硬降级为 `SCENARIO_CONE_ONLY` / `INELIGIBLE` 并清空 4 个方向概率；**`live_warehouse_e4_human_signoff_required = true`** |
| [`evidence/E4/it209_42cell_matrix_ledger_v1.json`](evidence/E4/it209_42cell_matrix_ledger_v1.json) | `it209.42cell_matrix_ledger.v1` | `9732ff2b3247fdfc5ea5982ddff082e1a9ee4ee3cc240d1828c2a3b06c7a96aa` | 7 类资产 × 6 期限 = 42 格端到端分布预测、辅助投影与精确历史到期计分回归台账 |

### 3.3 `E5-SHADOW` 前向影子调度成熟账本与逐期限 `PENDING_WALL_CLOCK_MATURITY` 声明

归档文件：[`evidence/E5/shadow_schedule_maturity_ledger_v1.json`](evidence/E5/shadow_schedule_maturity_ledger_v1.json)（自校验 `content_sha256 = 6fa0efe11232511ad780b9ea46708ec5191d35324e6f93b90ca6755661b55c9a`）。

- **UTC `00:10` 影子调度四项容错不变量实测通过（`IT209-25`）**：
  1. **同日重复触发幂等**：冻结 `(canonical_id, schedule_version, business_date_utc, nominal_cutoff_at=00:00:00Z)`，同日重复唤醒复用唯一父预测与 6 条期限预测，同时递增 `trigger_count`；
  2. **昨日收盘延迟跨日重试锁死原 `00:00Z`**：昨日 `00:00Z` Bar 尚未入库时 Fail-Closed 返回 `SCHEDULE.NOMINAL_CLOSE_OBSERVATION_DELAYED`，即使指数退避跨入次日（`D+1`）重试，所有历史抓取仍严格请求原 `nominal_cutoff_at = D 00:00:00Z`，零次日价格穿越；
  3. **过期租约旧 Worker 晚归单事务 CAS 原子拒写**：数据库写阶段前后通过 `UPDATE asset_signal_schedules ... WHERE id=:id AND lease_token=:token AND lease_expires_at > :fence_now` 乐观栅栏守护，并发接管或写半途租约过期均整事务原子回滚（实测残留半成品行 `(runs, snapshots, predictions) == (0, 0, 0)`）；
  4. **三计数分离披露与精确历史到期补跑**：`collect_shadow_schedule_monitoring` 严格分列 `trigger_count`、`predictions_emitted_count` 与 `outcomes_matured_count`，第 10 天延迟补跑精确命中第 1 天与第 7 天历史收盘观测，未到期 `30d/90d/180d/365d` 如实保持 `PENDING`。

- **逐期限前向影子与模型晋级状态表（严禁在真实日历时间到期前提前签收 `PROMOTED`）**：

| 期限 (`horizon_code`) | `E1–E3` 工程与调度交付 | 晋级所需最低真实墙钟观察期 | 晋级所需最低前向成熟 Outcome 数 | 当前运行时模型注册状态 | 当前 `E5-SHADOW` 独立签收状态 |
|---|---|---:|---:|---|---|
| `1d` | `DELIVERED` | `90` 自然日 | `>= 60` | `SHADOW_QUALIFYING` / `BASELINE_UNCALIBRATED` | **`PENDING_WALL_CLOCK_MATURITY`** |
| `7d` | `DELIVERED` | `90` 自然日 | `>= 60` | `SHADOW_QUALIFYING` / `BASELINE_UNCALIBRATED` | **`PENDING_WALL_CLOCK_MATURITY`** |
| `30d` | `DELIVERED` | `90` 自然日 | `>= 60` | `SHADOW_QUALIFYING` / `SHADOW_ONLY` / `SCENARIO_CONE_ONLY` | **`PENDING_WALL_CLOCK_MATURITY`** |
| `90d` | `DELIVERED` | `90` 自然日 | `>= 60` | `SHADOW_QUALIFYING` / `SHADOW_ONLY` / `SCENARIO_CONE_ONLY` | **`PENDING_WALL_CLOCK_MATURITY`** |
| **`180d`（长周期池化头）** | `DELIVERED` | **`180` 自然日** | **`>= 60`** | `INELIGIBLE`（`SCENARIO_CONE_ONLY`）或 `SHADOW_QUALIFYING` | **`PENDING_WALL_CLOCK_MATURITY`（工程已交付，未满墙钟成熟周期严禁晋级）** |
| **`365d`（长周期池化头）** | `DELIVERED` | **`365` 自然日** | **`>= 60`** | `INELIGIBLE`（`SCENARIO_CONE_ONLY`）或 `SHADOW_QUALIFYING` | **`PENDING_WALL_CLOCK_MATURITY`（工程已交付，未满墙钟成熟周期严禁晋级）** |

---

## 4. 分层门禁实测验证记录（`Gate-A` & `Gate-B`）

| 门禁步骤 | 执行命令 / 检查项 | 实测结果 |
|---|---|---|
| **Gate-A [1/6]** | `./scripts/ci/check-generated-artifacts.sh`、`check_doc_links.py`、`check_deps_sync.py`、`check_prod_lock_singleton.py` | **PASS**（生成物零漂移、全仓 Markdown 文档链接 0 断链、四文件依赖与生产锁单实例一致） |
| **Gate-A [2/6]** | `check_complexity_budget.py` + `test_it209_26_wp00_line_budgets_and_three_tier_evidence_separation` | **PASS**（圈复杂度 `max_cc=91, count_cc_ge_50=31` 零抬升；6 主文件净余量 `352～1,289` 行 `>= 250` 行，全量新模块 `<= 600 / 450` 行） |
| **Gate-A [3/6]** | `check_alembic_heads.py`、`check_migration_safety.py --strict`、`check_orm_schema_drift.py` | **PASS**（唯一迁移头 `20261208_01_kb_chunk_snapshots (head)` 共 91 条连续修订，0 高危迁移操作，SQLite ORM Schema `OK: schema aligned`） |
| **Gate-A [4/6]** | `bandit_gate.sh app`、`ruff format --check`、`ruff check`、`mypy`（资产研究与预测全模块 125 源文件） | **PASS**（Bandit `0` HIGH；Ruff 格式与规则 `0` 违规；`mypy` **`Success: no issues found in 125 source files`**） |
| **Gate-A [5/6]** | `pytest -c tests/pytest.ini tests/asset_research tests/test_stock_signal_*.py tests/test_stock_analysis_*.py` | **PASS**（收集 897 项：**`891 passed, 6 skipped, 0 failed`**；新增 `IT209-25` 与 `IT209-26` 验收单测 `call` 耗时全部 `< 1.5s < 5.0s`） |
| **Gate-A [6/6]** | `check_i18n_coverage.py --check-parity` / `--strict --cjk-only`、`check_frontend_icon_a11y.py`、`vue-tsc --noEmit`、`eslint . --max-warnings 0`、Vitest、`vite build`、`check_bundle_size.sh` | **PASS**（`en-US, zh-CN, ja-JP, de-DE, fr-FR, it-IT, ru-RU` 7 语种 `5,597` 键 0 差异、`108` 个多期限与多智能体强制词条 100% 对齐、0 CJK 硬编码；`vue-tsc` 0 错误、`eslint` 0 警告；首屏 entry chunk gzip `781 B <= 307,200 B`、**`/asset-analysis` 异步路由 JS 闭包 gzip-9 = `67,704 B` (`66.12 KiB`, 12 chunks) `<= 184,320 B` (`180 KiB`)**） |
| **Gate-B [SQLite & 离线方言契约]** | `pytest -c tests/pytest.ini tests/asset_research/test_migration_roundtrip.py tests/test_asset_research_six_asset_fixture_script.py` | **PASS**（**`9 passed, 2 skipped`**：SQLite 预置历史旧行 `upgrade -> 旧行回读 -> 新双表写入与 CHECK 拦截 -> downgrade -1 -> 旧行无损回读 -> upgrade` 往返、MySQL/PostgreSQL 离线 `DROP CHECK / DROP CONSTRAINT` DDL 编译契约、以及 6 类非股资产端到端落库与到期 `SCORED` 成本恒等式全部通过） |

---

## 5. 本地环境与并发工作区透明披露

1. **外部一次性 MySQL / PostgreSQL 实库门禁（`Gate-B1 / DISPOSABLE_MYSQL_URL / DISPOSABLE_PG_URL`）**：本机开发环境未挂载外部一次性 MySQL 与 PostgreSQL 服务实例，因此 `test_migration_roundtrip.py` 中依赖外部环境变量的 2 项在线实库钩子按设计 `skipped`（记为 `PENDING_CI_DISPOSABLE_DB_RUN`，待 CI / 预发环境注入一次性库 URL 执行在线实跑；SQLite 带旧行升降级往返与 MySQL/Postgres 离线 DDL 编译校验已在本机 100% 通过）。
2. **本机 `mypy` 二进制版本字符串差异**：`scripts/ci/mypy_ratchet.py` 硬校验二进制版本字符串 `mypy 1.20.2`（CI 锁定环境），本机 Anaconda 环境安装为更高版本 `mypy 2.3.1`；使用本机 `mypy 2.3.1` 对迭代 209 涉及的全部 125 个后端源文件执行严格类型检查结果为 `0` 错误。
3. **无关并发工作区文件说明**：全仓 `large_file_ratchet.py` 当前报告 1 个非迭代 209 范围的并发修改文件 `src/backend/app/api/data/queries.py`（`1,038` 行 > `1,000` 行）；遵照并发工作区零侵入与禁止擅自更新 `large_file_baseline.json` 的纪律，本迭代未触碰该文件与棘轮基线，迭代 209 自身全部文件 100% 满足行数红线。
