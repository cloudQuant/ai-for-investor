# 迭代209 技术设计方案（PLAN v2.1 — 终审放行修订版）

> 版本：`v2.1`（全面闭合 9 份初审与 [FINAL_REVIEW.md](FINAL_REVIEW.md) 全部 10 项放行阻塞点及验收脚本口径，映射详见 [REVIEW_SYNTHESIS.md](REVIEW_SYNTHESIS.md)）
> 代码基线：`dev` @ `fb9ea90af8b94b393d5651dc5ad3f71dbc9b40ff`（Alembic 唯一线性 Head：`20261106_akshare_run_coordinator_claims`，连续 88 个 revision）
> 核心约束：`execution_disabled=true`（严禁实盘/模拟自动下单或杠杆推荐；**不包含**“研报一键转回测策略代码”）

---

## 1. 架构不变量与四项核心架构决策（ADRs）

### 1.1 五条全局不可逾越的架构红线

1. **量化垄断数值、唯一终端分布导出、校验早于对外输出**：大模型智能体严禁直接生成或微调任何概率、分位数、目标价、波动率或校准指标。同一期限的所有公开/计分概率与分位数必须从**唯一终端校准条件分布 $\hat{F}^*_{t,h}(y)$** 导出；在服务端不可变 `EvidenceRegistry` 与外部锚定 `NumericClaim` 校验器上线并持久化至报告快照之前，**禁止任何 LLM 生成内容直接对终端用户输出**（`209A` 默认仅在内部影子路径运行单阶段 LLM，公开端维持确定性模板）。
2. **多版本 Vintage 时点隔离（严禁 `min(upstream, cutoff)` 截断与事后修订泄漏）**：每条观测及每次更正版本必须记录独立的 `vintage_available_at`（该版数值首次可信可见时点）。历史回放严格选取 `vintage_available_at <= cutoff_at` 的最新可见版本，杜绝次日更正值（如基金净值更正、财报重述、事后编辑的知识库文档）穿越回更正前的回放；日线仅在 `session_close_at + provider_lag` 后可用。
3. **主经济事件量纲唯一化与辅助指标物理分离**：每个 `(prediction_id, horizon_code)` 主记录只表达**唯一一个与交易费率同量纲（`ratio`）的主经济持有回报事件 $Y_{t,h}$**，使“上涨 / 震荡 / 下跌”“毛收益看涨”“交易成本扣减”“P50 与基准比较”和“到期分布成绩单”指向同一个随机变量；债券收益率变化（`bps`）、期权标的/隐含波动率（`vol_pts`）、ETF 折溢价（`bps`）等不同量纲或反向指标一律存入独立类型化子表 `asset_term_metric_projections`。
4. **实际成熟日期块 $N_{\text{eff}}$ 硬门槛与三层签收分离**：$N_{\text{eff}}$ 仅按**实际已成熟非空评估日期块**与**不均权截面相关性惩罚**计算（杜绝稀疏跨年样本虚增样本量）；$N_{\text{eff}} < 10$ 时将全部四个概率置 `null` 并降级为 `SCENARIO_CONE_ONLY`。严格分开签收**工程管线交付（`E1–E3`）**、**真实历史样本外增益（`E4`）**与**按真实日历时间成熟的影子晋级（`E5`）**。
5. **服务端辖区合规与多租户归属隔离**：服务端权威辖区 `jurisdiction` 与展示语言 `locale` 彻底分离（`locale` 不参与 `prediction_key` 哈希）；私有预测、模型卡投影、到期成绩单聚合与知识库切片检索均执行严格的用户归属（ACL）校验。

### 1.2 关键架构决策记录（ADR-209-01 ～ ADR-209-04）

| ADR 编号 | 决策主题 | 终审校准后的正式契约决议 |
|---|---|---|
| **ADR-209-01** | **远期来源日历收盘证明与官方覆盖末日契约** | 以 `services/asset_research/calendar.py` 为唯一到期解析权威，接入 `MdCalendarSnapshot / MdCalendarEvent`。鉴于现有 `calendar_importer.py:112` 仅强制 `event_start` 而允许 `event_end=None`，**用于到期解析的每个交易时段事件必须满足 `event_end IS NOT NULL`（或携带显式 `settlement_close_at`）**。同时在日历快照冻结官方发布时间与覆盖末日 `official_coverage_end_at`：当目标锚点 `cutoff_at + {1,7,30,90,180,365}d > official_coverage_end_at`（例如第四季度次年国务院/交易所官方休市安排尚未发布时的 `180d/365d`）或仅有开盘无收盘时，**严禁按星期推断节假日**，必须 Fail-Closed 返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`（或 `COMMON.CALENDAR_CLOSE_TIME_MISSING`），该期限仅允许展示无日历依赖的参考提示、标记不可计分，绝不伪造 `maturity_at`。 |
| **ADR-209-02** | **双轨发布、受限辖区逐字段可见性与历史重验绑定** | ① 所有运行无条件写入 `asset_term_forecasts` 并创建 `<asset>.term_distribution` Outcome；② 在 `AssetAnalysisReport` 持久化冻结 `(report_schema_version, evidence_registry_json, evidence_registry_hash, canonical_id, cutoff_at, jurisdiction_policy_version, disclosure_mode)`，确保任何时间执行 API 读取、Markdown/PDF 导出（`artifacts.py:403`）或知识库发布均对照**生成当时的冻结证据注册表**做确定性重验；③ 受限辖区（默认 `CN` 下 `fx/crypto`）：当 `ASSET_RESEARCH_RESTRICTED_DISTRIBUTION_VIEW_APPROVED=False`（默认）时，`published_decision` 置 `REGION_RESTRICTED / AVOID / INDETERMINATE`，且公开载荷中 `term_forecasts` 的概率与方向字段全部脱敏隐藏（仅保留合规说明与基础行情质量摘要）；仅当该开关获法务签署置 `True` 时开放 `RESEARCH_DISTRIBUTION_ONLY`（开放客观 `term_forecasts` 概率与分位数，保持 `recommendation=HOLD, trade_intent=NONE, execution_disabled=true` 并拦截多语种买卖指令词）。 |
| **ADR-209-03** | **校验前置、4 阶段领域多智能体与持久化崩溃安全预算** | ① `EvidenceRegistry` 与最小 `NumericClaim(metric_key, horizon_code, value, unit, evidence_id)` 容差核验前移至 `209A`，早于一切对外 LLM 输出；② `209C` 上线 4 阶段并行领域多智能体流水线；③ 新增持久化在途预算预留表 `ai_budget_reservations`（唯一键 `(task_id, stage_id, agent_id, attempt_no)`），支持跨进程并发争抢保护及进程崩溃/上游收件后超时状态下的 `OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED` 保守扣费与幂等对账恢复。 |
| **ADR-209-04** | **股票独立主键对账与事后/事前字段严格隔离** | ① 手动单股分析（`stock_analysis/tasks.py`）与夜间批量信号（`stock_signal/batch.py`）双入口统一接入 `StockDualWriteCoordinator`；② 废止 `stock_compat.py:76` 从同一条旧记录构造两侧的自证式对账，改为对 `StockSignalPrediction.id` 与 `AssetSignalPrediction.id` 按 `(scope_key, canonical_symbol, cutoff_trading_date, trigger_source)` 做双表外连接真实对账（任一侧缺行必报 `MISSING_COUNTERPART_DRIFT`）；③ **严禁改变旧 API 字段语义**：保留 `/api/v1/stock-analysis` 中 `horizon_1d_return / horizon_5d_return / horizon_20d_return` 作为“T+1 开盘至第 N 交易日收盘扣费的**事后已实现收益**”原义不变，新增事前 6 期限预测统一挂载于新字段 `term_forecasts`；`209A` 股票 Softmax 归一输出显式版本化为 `uncalibrated_action_scores`（非校准涨跌概率）。 |

---

## 2. 工程前置拆解预算与依赖锁定（`WP00`）

### 2.1 六个必拆文件精确余量目标与新包单文件约束

为解决 `large_file_ratchet.py` 零余量阻塞，并防止“将旧单文件拆为同名包目录后绕过旧路径基线检查”，`IT209-01` / `IT209-02` 执行以下可量化检验的纯重构预算：

| 序号 | 纳入“余量 ≥ 250 行”的 6 个必拆主文件 | 当前行数 / 基线上限 | 拆解后主入口硬上限 | 保证最小余量 | 拆分包结构与新文件硬约束 |
|---|---|---|---|---|---|
| 1 | `src/backend/app/schemas/asset_research.py` | `1300 / 1300` | **`≤ 180` 行** | **`≥ 1120` 行** | `schemas/asset_research/{__init__,common,identities,decisions,forecasts,evaluation,claims,api}.py`（每个子文件 **`≤ 600` 行**，`__init__.py` 保持旧符号 100% 导出兼容） |
| 2 | `src/backend/app/services/asset_research/providers/akshare.py` | `1310 / 1310` | **`≤ 150` 行** | **`≥ 1160` 行** | `providers/akshare/{__init__,base,pit_vintage,futures,bond,fund,fx,option,crypto}.py`（每个子文件 **`≤ 600` 行**） |
| 3 | `src/backend/app/services/asset_research/orchestrator.py` | `3026 / 3044` | **`≤ 2550` 行** | **`≥ 494` 行** | 抽离 `report_assembly.py`、`position_context_service.py`、`promotion_lookup.py`（均 **`≤ 600` 行**） |
| 4 | `src/backend/app/services/stock_analysis/pipeline.py` | `1124 / 1124` | **`≤ 850` 行** | **`≥ 274` 行** | 抽离 `stock_analysis/scoring_factors.py` 与 `stock_analysis/authoritative_summary.py`（均 **`≤ 600` 行**） |
| 5 | `src/frontend/src/views/investment/AssetAnalysisPage.vue` | `1512 / 1512` | **`≤ 1050` 行** | **`≥ 462` 行** | 抽离 `composables/{useAssetPositionContext,useAssetModelCard}.ts` 与 `AssetTaskFormPanel.vue`（均 **`≤ 600` 行**） |
| 6 | `src/frontend/src/views/investment/StockAnalysisPage.vue` | `1606 / 1615` | **`≤ 1350` 行** | **`≥ 265` 行** | 抽离历史记录抽屉与报告扩展槽位子组件（均 **`≤ 600` 行**） |

**两项显式例外与保护规则**：
- `src/backend/app/services/rag_service.py`（`1187 / 1187`，0 余量）：本迭代**零修改该文件**（断言行数恒为 `1187`），通过独立新模块 `services/asset_research/rag_context_adapter.py`（`≤ 400` 行）封装查询。
- `src/backend/app/models/asset_research.py`（`978 / 1000`，不在旧基线，受新文件 1000 行上限约束）：仅做最多 5 行枚举引用调整（保持 `≤ 985` 行），新增多期限表、模型产物表与预算预留表全部放入独立新模块 `models/asset_forecast.py`（`≤ 450` 行）。
- **新包防逃逸检查**：由于单文件改为同名包目录后原文件路径不再命中 `large_file_baseline.json`，在验收门禁中显式断言上述拆分包目录下**每一个新建 `.py/.ts/.vue` 文件行数均 `≤ 600` 行**（严于 CI 全局 `NEW_FILE_LINE_LIMIT = 1000`）。

### 2.2 依赖四文件同步与测试运行器约束

- 仓库因 `backtrader` 约束固定 `numpy==1.26.4 (<2.0)`，且 `config/requirements-prod.lock` 与 `config/requirements-dev.lock` 已锁定 `purgedcv==0.1.3`、`scikit-learn==1.9.0`、`scipy==1.17.1`、`statsmodels==0.15.0`、`pandas==3.0.3`。在 `IT209-01` 中将 `numpy`、`pandas`、`scipy`、`scikit-learn`、`statsmodels` 显式写入 `src/backend/pyproject.toml` 与 `src/backend/requirements.txt`，同时通过 `check_deps_sync.py`、`check_prod_lock_singleton.py` 与 `check_lockfile_sync.py`。
- 后端测试显式统一使用 `src/backend/tests/pytest.ini`（`timeout = 30, timeout_method = thread`），并通过 `--durations=0` 自动校验本迭代所有新增单测单条耗时 **`< 5.0s`**。

---

## 3. 多版本 Vintage 时点契约、场所日历证明与 42 格主/辅指标总表

### 3.1 多版本修订隔离的 `ObservedFact` 契约（闭合 `FR-02`）

每条观测事实包含版本级可见性元数据，彻底隔离事后更正（如基金净值次日修正、宏观/财务数据重述）：

| 字段 | 类型 | 精确定义与回放约束 |
|---|---|---|
| `field_path` | `str` | 规范字段路径（如 `fund.official_nav`、`bond.dirty_price`、`crypto.close`） |
| `observed_at` | `datetime (UTC)` | 业务事实归属时点（如 K 线收盘时点、净值归属交易日收盘） |
| `first_published_at` | `datetime (UTC)` | 该业务时点**初版数值**的官方首次公告时间 |
| `vintage_id` / `vintage_seq` | `str` / `int` | 修订版本号与单调递增序号（初版 `seq=1`，更正版 `seq=2, ...`） |
| `vintage_published_at` | `datetime (UTC)` | **当前修订版数值**的官方发布/更正公告时间（更正版必晚于 `first_published_at`） |
| `first_ingested_at` | `datetime (UTC)` | 本系统或可信历史归档首次捕获该版本内容哈希（`content_hash`）的时间 |
| `vintage_available_at` | `datetime (UTC)` | **回放准入判据**：若源自带可验证修订公告时间则取 `max(vintage_published_at, bar_close_at + lag)`；若上游覆盖式接口无历史修订日志，则强制取 `first_ingested_at`（无历史入库证明的当前覆盖值禁止冒充历史更正前版本！） |
| `is_live` | `bool` | 是否来自无历史归档的实时行情快照端点 |

**回放与实时截止时点四条边界规则**：
1. **显式历史截止回放（用户或回测传入 `requested_cutoff_at`）**：`cutoff_at = requested_cutoff_at` 绝对不可被改写；对同一 `(field_path, observed_at)` 仅筛选 `not is_live` 且 `vintage_available_at <= cutoff_at` 的记录，取 `(vintage_available_at, vintage_seq)` 最大的一版（例如基金 T+1 公告 `1.00`、T+2 更正为 `0.98`，在 T+1.5 回放必定取到 `1.00`，在 T+2.5 回放取到 `0.98`）。
2. **实时交互模式（`requested_cutoff_at is None`）**：以快照采集窗口起点/终点受控冻结 `cutoff_at = collection_finished_at`，仅接纳 `vintage_available_at <= cutoff_at` 的观测。
3. **空快照拦截**：若过滤后无任何主价格/净值有效观测，立即 Fail-Closed 返回 `COMMON.SNAPSHOT_EMPTY`（拒绝生成空壳预测）。
4. **过期快照降级/拦截**：若最新有效观测距 `cutoff_at` 超过该资产 `AssetDataSourceRegistry.freshness_sla`（在非休市时段），按资产质量策略标记 `COMMON.SNAPSHOT_STALE`。

### 3.2 场所日历来源、收盘规则与官方覆盖末日台账（闭合 `FR-02`）

`calendar.py` 解析到期时点时，强制校验所引用的 `MdCalendarSnapshot` 处于已发布可见状态（`CALENDAR_SOURCE_GOVERNANCE_STATE_VERIFIED`），且涵盖区间内所有交易日 session 事件均具备**非空 `event_end`**（精确到 UTC 分钟/秒的常规收盘或结算时点）：

| `calendar_code` | 适用资产 | 权威发布源与更新节奏 | IANA 时区 | 夜盘跨日与收盘/结算锚点规则 | 超出 `official_coverage_end_at` 时的法定行为 |
|---|---|---|---|---|---|
| `SSE` / `SZSE` | 股票、场内期权 | 上交所/深交所年度休市公告（每年 12 月下旬发布次年全年）+ 临时停市补丁 | `Asia/Shanghai` | 无夜盘；常规收盘 `event_end = 15:00 CST (07:00 UTC)` | `target_at > official_coverage_end_at` 时返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`（`maturity_at=None`，严禁外推次年春节/国庆） |
| `CFFEX` | 股指/国债期货与期权 | 中金所年度交易日历公告 | `Asia/Shanghai` | 无夜盘；股指 `15:00 CST`、国债 `15:15 CST` 收盘结算 | 同上，Fail-Closed |
| `SHFE` / `DCE` / `CZCE` / `INE` / `GFEX` | 商品期货与商品期权 | 五大商品期货交易所年度休市及夜盘公告 | `Asia/Shanghai` | **夜盘（21:00 起，跨午夜至次日 01:00/02:30）归属下一交易日 `trading_date`**；到期结算锚定该 `trading_date` 日盘收盘 `15:00 CST` | 同上；遇当时未公告的事后临时休市，按预测时点已发布快照冻结 `maturity_at`，到期日若休市则由评分器按顺延首个已完成结算日或 `UNSCORABLE: CALENDAR_UNSCHEDULED_CLOSURE` 记录 |
| `IB_CN_BOND` | 银行间/交易所债券 | 中国外汇交易中心（CFETS）/沪深交易所节假日公告 | `Asia/Shanghai` | 估值归属收盘锚点 `17:00 CST (09:00 UTC)` | 同上，Fail-Closed |
| `SSE_FUND_NAV` | 公募基金 / ETF | 沪深交易所交易日历 + 基金合同 T+1 净值披露规则 | `Asia/Shanghai` | 业务归属 `observed_at = T 15:00 CST`，但净值可得时点 `vintage_available_at = T+1 09:00 CST`（QDII 为 T+2） | 同上，Fail-Closed |
| `FX_NY17` | 外汇即期 | 纽约 17:00 交割惯例日历（绑定 `America/New_York` 夏令时自动切换 + 主要货币对银行假日表） | `America/New_York` | 每个 FX 营业日收盘 `17:00 ET`（EST 为 `22:00 UTC`，EDT 为 `21:00 UTC`） | 若货币对假日清单未覆盖目标日，返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT` |
| `UTC_24X7` | 数字货币 | 连续 UTC 原子钟（唯一免交易所节假日日历的连续市场） | `UTC` | 精确 `cutoff_at + {1,7,30,90,180,365} * 86400s`（日频对齐 `00:00:00 UTC` bar close） | 连续定义恒可解析；若标的设置退市日则触发 `EXPIRY_CAPPED` |

### 3.3 七类资产主/辅指标定义与 42 格（7 资产 × 6 期限）交付契约总表（闭合 `FR-01`、`FR-03`）

每一期限在 `asset_term_forecasts` 中**仅存唯一主指标（量纲统一为 `ratio`，与 `cost_rate_assumed`、`neutral_band_tau` 完全同量纲、同正向盈利符号）**；其他关键经济量存入子表 `asset_term_metric_projections(term_forecast_id, metric_code, unit, base_value, quantiles_json, point_estimate, outcome_kind)`：

| 资产 | 交付子迭代与任务 | 主事件 `primary_metric_code`（单位均为 `ratio`，“上涨”唯一定义） | 主价格/等价轴投影（同一随机变量单调线性/指数映射） | 独立辅助指标 `asset_term_metric_projections`（独立单位与评分键） | 6 期限（`1d/7d/30d/90d/180d/365d`）允许输出与合法降级原因码 |
|---|---|---|---|---|---|
| **期货 (`futures`)** | **`209B`** `IT209-11`<br>（6 格：1～6） | `futures.contract_settlement_return_ratio`<br>$Y = S_{t+h}/S_t - 1$（具体合约结算价收益率，上涨 = $Y > +\tau_h$） | 具体合约结算情景价 $S_t(1+Y_q)$（单位：合约报价币种） | `futures.roll_adjusted_return_ratio`（主力连续价差法复权回报，`ratio`） | `1d..365d`：若合约 `last_trade_at < target_at` 合法降级为 `EXPIRY_CAPPED`；超官方日历末日降级为 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`；$N_{\text{eff}}<10$ 降级 `SCENARIO_CONE_ONLY` |
| **债券 (`bond`)** | **`209B`** `IT209-11`<br>（6 格：7～12） | `bond.dirty_total_return_ratio`<br>$Y = (D_{t+h} + C_{t\to t+h})/D_t - 1$（含应计利息与期间票息的全价总回报率，上涨 = 持债正总回报 $Y > +\tau_h$） | 全价总回报等价估值 $D_t(1+Y_q)$（单位：`CNY` 百元面值全价） | **`bond.ytm_change_bps`**（到期收益率变动分位数，单位 **`bps`**，收益率上行对应全价总回报下行，前端提供双标签切换轴） | `1d..365d`：临近兑付/行权日触发 `EXPIRY_CAPPED`；超官方日历末日返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`；$N_{\text{eff}}<10$ 降级 `SCENARIO_CONE_ONLY` |
| **外汇 (`fx`)** | **`209B`** `IT209-11`<br>（6 格：13～18） | `fx.spot_mid_return_ratio`<br>$Y = M_{t+h}/M_t - 1$（严格锁定 `price_convention` 如 `CNY_PER_USD` 下的中间价变动率，UI 显式写出“基准币兑计价币上行”） | 锁定标价惯例下的汇率情景值 $M_t(1+Y_q)$ | `fx.carry_inclusive_return_ratio`（含双币种短端利差总回报，`ratio`，无息差源时标 `FX.CARRY_RATE_UNAVAILABLE`） | 默认 `CN` 未签署时公开端按 `ADR-209-02` 降级 `REGION_RESTRICTED`（后台仍落库计分）；获签署或非受限辖区输出分布；$N_{\text{eff}}<10$ 降级 `SCENARIO_CONE_ONLY` |
| **数字货币 (`crypto`)** | **`209B`** `IT209-11`（单所基线 6 格：19～24）<br>**`209D/E`** `IT209-21/23`（多所旗舰升级） | **`209B`**：`crypto.binance_usdt_spot_return_ratio`（单所 USDT 基准）<br>**`209D/E`**：`crypto.composite_usd_spot_return_ratio`（多所 USD 复合基准，**两套 `head_spec_hash` 物理隔离**） | 对应 `USDT`（209B）或 `USD`（209D/E）现货情景价 $P_t(1+Y_q)$ | `crypto.stablecoin_depeg_bps`（单位 `bps`）、`crypto.perp_funding_cum_ratio`（永续资金费累计率，`ratio`） | 默认 `CN` 未签署时公开端 `REGION_RESTRICTED`；多所历史未证实币种在 `209D` 合法降级回单所基准并标 `CRYPTO.MULTI_VENUE_HISTORY_UNVERIFIED`；`180d/365d` 在 $N_{\text{eff}}<10$ 时降级 `SCENARIO_CONE_ONLY` |
| **股票 (`stock`)** | **`209C`** `IT209-13`<br>（6 格：25～30） | `stock.total_return_hfq_ratio`<br>$Y = TR_{t+h}/TR_t - 1$（含现金分红再投资与送转股的后复权总回报指数收益率，扣印花税+佣金） | **含息总回报等价情景价** $P_{t,\text{raw}}(1+Y_q)$（单位 `CNY`，显式标注含息等价基准，彻底消除分红除息导致“总回报为正但裸报价下跌”的悖论） | `stock.excess_vs_index_ratio`（相对沪深 300 同期限超额回报分位数，`ratio`） | 停牌超阈值标 `STOCK.TRADING_HALTED`；超官方日历末日返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`；$N_{\text{eff}}<10$ 降级 `SCENARIO_CONE_ONLY` |
| **基金 (`fund`)** | **`209C`** `IT209-14`<br>（6 格：31～36） | `fund.official_adj_nav_return_ratio`<br>$Y = \text{NAV}^{\text{adj}}_{t+h}/\text{NAV}^{\text{adj}}_t - 1$（官方复权单位净值总回报率） | 复权净值等价情景值 $\text{NAV}_{t}(1+Y_q)$（单位 `CNY`） | `fund.etf_market_price_cny`、`fund.etf_premium_discount_bps`（场内 ETF 折溢价率，单位 `bps`，场外基金标 `NOT_APPLICABLE`） | 建仓期未满 6 个月标 `FUND.TRACK_RECORD_INSUFFICIENT`；超日历末日返回 `COMMON.CALENDAR_COVERAGE_INSUFFICIENT`；$N_{\text{eff}}<10$ 降级 `SCENARIO_CONE_ONLY` |
| **期权 (`option`)** | **`209C`** `IT209-14`<br>（6 格：37～42） | `option.contract_bounded_return_ratio`<br>$Y = \max(0, V_{t+h})/V_t^{\text{ask}} - 1 \in [-1, +\infty)$（单张多头合约有界收益率，到期归零时 $Y = -1.0$，按张费用折算为 `fee / (entry_ask * multiplier)`） | 合约权利金情景值 $V_t^{\text{ask}}(1+Y_q) \ge 0$（单位：合约报价单位，允许 $P_{10}=P_{25}=P_{50}=0$ 并列分位数！） | **`option.underlying_return_ratio`**（标的收益率，`ratio`）、**`option.iv_change_vol_pts`**（隐含波动率变动，单位 `vol_pts`，到期后标 `NOT_APPLICABLE`） | 超过 `min(last_trade_at, expiry_at)` 的期限（通常 `90d/180d/365d`）100% 标记 `EXPIRY_CAPPED` 并冻结于到期结算时点；深虚值归零点质量由 4.1 节广义 CDF 无报错处理 |

---

## 4. 唯一终端分布 $\hat{F}^*_{t,h}$ 算法、精确到期评分与 7 状态晋级门

### 4.1 唯一终端规范条件分布 $\hat{F}^*_{t,h}(y)$（闭合 `FR-04`）

为彻底消除多校准器拼装冲突与 SciPy `PchipInterpolator` 在重复分位节点（如期权归零）上的 `ValueError` 及越界外推，**冻结以下唯一可执行算法**：

1. **上游特征融合、单一路径分布生成**：任何方向分类器特征或波动率尺度 $\hat{\sigma}_{t,h} > 0$ 仅作为分位数模型的**上游输入或尺度因子**，**禁止在分布生成后用独立的二分类/三分类模型覆盖概率输出**。
2. **稠密分位数预测与双重保序 + 值域截断**：
   - 在固定概率网格 $U = (0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99)$ 上输出原始预测 $\{\tilde{y}_u\}_{u \in U}$；
   - 施加第一次单调非减投影 $\bar{y}_{u_k} = \max_{j \le k} \tilde{y}_{u_j}$；
   - 叠加嵌套校准折（严格满足 `maturity_at <= cutoff_at`）对称共形残差偏移量 $\Delta c_u$；
   - **施加资产物理下界截断**（如期权/现货多头收益率 $y \ge -1.0$）**并执行第二次单调非减投影**，得到满足硬物理边界的弱单调序列 $q_{0.01} \le q_{0.05} \le \dots \le q_{0.99}$（**显式允许相等并列分位数**）。
3. **OOF 单调 PIT 概率重校准映射 $g_{\theta}$**：
   - 在嵌套校准折上用样本 PIT 值 $v_i = \hat{F}_0(y_i) \in [0,1]$ 拟合保端点单调映射 $g_{\theta}: [0,1] \to [0,1]$（满足 $g_{\theta}(0)=0, g_{\theta}(1)=1$，样本充足 $N_{\text{cal,eff}} \ge 30$ 时采用加权保序/Beta 映射，否则取恒等映射 $g_{\theta}(u)=u$），将网格概率映射为校准累积概率 $u^*_k = g_{\theta}(u_k)$。
4. **点质量（Tied Quantiles）合并与有界解析尾部（零 `ValueError` 保证）**：
   - 将可能包含重复值的 $(q_k, u^*_k)_{k=1}^9$ 按数值合并（容差 `1e-12`）为**严格递增唯一横坐标** $y_{(1)} < y_{(2)} < \dots < y_{(J)}$（$1 \le J \le 9$），每个唯一节点记录左极限概率 $u^-_j = \min\{u^*_k : |q_k - y_{(j)}| \le 10^{-12}\}$（若 $j=1$ 且无更小点则定标左尾起点）与右连续概率 $u^+_j = \max\{u^*_k : |q_k - y_{(j)}| \le 10^{-12}\}$：
     - 当 $J = 1$（例如全部 9 个分位数全为 `-1.0` 的极端退化点质量）：$\hat{F}^*_{t,h}(y) = 0$（当 $y < y_{(1)}$），$\hat{F}^*_{t,h}(y) = 1$（当 $y \ge y_{(1)}$），完全无需调用插值器！
     - 当 $J \ge 2$：在开区间 $(y_{(j)}, y_{(j+1)})$ 内连接 $(y_{(j)}, u^+_j)$ 与 $(y_{(j+1)}, u^-_{j+1})$（节点横坐标严格递增，使用分段线性或单调 PCHIP 正向映射 $y \mapsto \hat{F}^*_{t,h}(y)$，值域天然锁死在 $[u^+_j, u^-_{j+1}] \subset [0,1]$）；
     - **网格外有界指数尾部**：对 $y < y_{(1)}$，采用指数衰减左尾 $\hat{F}^*_{t,h}(y) = u^-_1 \exp((y - y_{(1)}) / \lambda_{\text{left}}) \in (0, u^-_1]$（有物理下界 $y_{\min}=-1$ 时在 $[-1, y_{(1)})$ 线性归零、$y < -1$ 恒为 $0$）；对 $y > y_{(J)}$，采用指数衰减右尾 $\hat{F}^*_{t,h}(y) = 1 - (1 - u^+_J)\exp(-(y - y_{(J)}) / \lambda_{\text{right}}) \in [u^+_J, 1)$，其中尺度 $\lambda > 0$ 由相邻内部分位间距确定。**严禁任何多项式外推**。
5. **所有公开指标与等号归属由同一 $\hat{F}^*_{t,h}$ 唯一导出**：
   - 广义逆分位数：$P_q = \inf\{y : \hat{F}^*_{t,h}(y) \ge q\}$（用于导出最终展示的 `P10, P25, P50, P75, P90`）；
   - 阈值概率（设中性带 $\tau_h = \max(c_{\text{rt}}, \kappa_{a,h}\hat{\sigma}_{t,h}^{\text{prior}}) \ge 0$）：
     $$p_{\text{down}} = P(Y < -\tau_h) = \lim_{y \uparrow -\tau_h} \hat{F}^*_{t,h}(y), \quad p_{\text{flat}} = P(|Y| \le \tau_h) = \hat{F}^*_{t,h}(+\tau_h) - p_{\text{down}}, \quad p_{\text{up}} = P(Y > +\tau_h) = 1 - \hat{F}^*_{t,h}(+\tau_h)$$
     $$p_{\text{gross\_up}} = P(Y > 0) = 1 - \hat{F}^*_{t,h}(0)$$
   - **恒成立的广义数学不变量（覆盖点质量与一切合法输入）**：
     1. $p_{\text{down}}, p_{\text{flat}}, p_{\text{up}}, p_{\text{gross\_up}} \in [0, 1]$ 且 $|p_{\text{down}} + p_{\text{flat}} + p_{\text{up}} - 1| \le 10^{-9}$；
     2. **包含单调性**：因 $\tau_h \ge 0 \implies \{Y > +\tau_h\} \subseteq \{Y > 0\}$，故 **`up_probability <= gross_up_probability` 100% 恒成立**；
     3. **广义中位数一致性**（针对同一主随机变量 $Y$）：若 `gross_up_probability > 0.50` 则必有 `P50_return >= 0`；若 `P50_return > 0` 则必有 $P(Y \ge 0) = 1 - \lim_{y \uparrow 0}\hat{F}^*_{t,h}(y) \ge 0.50$（兼容 $Y=0$ 处存在点质量的边界情形！）。

### 4.2 精确历史到期观测绑定与分布评分器（闭合 `FR-05`）

重构 `outcomes.py` 与 `outcome_scheduler.py`：
1. **脱离父候选头依赖**：新增 `score_term_distribution_outcomes(prediction_id)`，直接读取不可变 `AssetTermForecast` 及子表 `AssetTermMetricProjection`，即使父 `ResearchDecision.prediction_heads == []`（未晋级或受限辖区）亦能 100% 独立评分。
2. **锁定冻结到期日历史观测（杜绝延迟补跑取错价格）**：
   - 区分四个独立时间戳：`entry_at`（预测基准时点）、`maturity_at`（预测创建时冻结的业务到期收盘时点）、`exit_observed_at`（实际用于计分的退出行情业务时点）与 `scored_at`（评估器运行的墙钟时间）。
   - 调度器为待评分 Outcome 取数时，**必须按 `(identity, mode="HISTORICAL", target_session_close_at=outcome.maturity_at)` 定向查询覆盖 `outcome.maturity_at` 的那一根历史收盘/结算观测**（例如 `1d` 与 `7d` 均延迟至第 8 天补跑，`1d` 强制提取第 1 天收盘价且断言 `exit_observed_at == maturity_at_1d`，`7d` 强制提取第 7 天收盘价；严禁把第 8 天运行当时的实时快照赋给 `exit_at`！）。若对应历史收盘尚未入库或停牌未结算，在宽限期内保持 `PENDING`，超宽限期标 `UNSCORABLE: COMMON.MATURITY_OBSERVATION_MISSING`。
3. **`SCENARIO_CONE_ONLY` 计分与去重聚合规则**：
   - 当某期限 `disclosure_tier == "SCENARIO_CONE_ONLY"` 时，入库与 API 返回的 `up_probability`、`flat_probability`、`down_probability`、`gross_up_probability` **四个字段全部为 `null`**。
   - 到期后仍正常计算 `actual_return`、`actual_band_label` 以及区间命中布尔值 `in_p10_p90`、`in_p25_p75`，并将概率指标记为 `brier_score = null, log_loss = null, probability_metrics_applicable = False`。
   - 聚合评估报表显式分列两个分母：`n_interval_scored`（区间覆盖有效样本数）与 `n_probability_scored`（概率 Brier/ECE 有效样本数），并对同一 `(canonical_id, horizon_code, primary_metric_code, entry_at, maturity_at)` 的重复触发运行按最早不可变预测去重，防止同一市场结果重复计权。

### 4.3 实际成熟日期块 $N_{\text{eff}}$、相对净效用修复与 7 状态晋级状态机（闭合 `FR-06`）

1. **修复 `delta_net_utility_ci_lower`（`IT209-04`）**：`EvaluationSample` 新增 `baseline_net_utility: float = 0.0`（默认为零持仓或基准持有净效用），先计算逐样本配对差 $\Delta u_i = u_i^{\text{strategy}} - u_i^{\text{baseline}}$，再对 $\{\Delta u_i\}$ 做日期块簇 Bootstrap 求 2.5% 分位下界（确保“策略 +1 bp、基准 +10 bp”精确得出相对效用 `-9 bp < 0`，无法通过晋级门）。
2. **抗稀疏/退市虚增的日期块有效样本量 $N_{\text{eff}}(h)$**：
   - 将时间轴按期限实际日历跨度 $D_h = \max(1, \text{median}(\text{effective\_calendar\_days}_h))$ 划分为互不重叠的日期桶 $b \in \{1, \dots, B\}$，**仅统计实际包含至少 1 条已成熟可评分样本的非空桶集合 $\mathcal{B}_h^{\text{active}}$**（若两笔观测相隔 5 年，则 $|\mathcal{B}_h^{\text{active}}| = 2$，绝不会按 `1825 / D_h` 虚增！）。
   - 在每个非空桶 $b$ 内，设各活跃标的归一化评估权重为 $w_b$（$\sum_i w_{b,i} = 1$），截面残差经验相关矩阵正部为 $(\hat{R}_b)_{ij} = \max(0, \hat{\rho}_{ij})$（单标的时 $w_b^\top \hat{R}_b w_b = 1$；历史重叠不足以估计相关系数时保守取 $\hat{\rho}_{ij} = 0.70$），则该桶有效独立观测数与总有效样本量为：
     $$M_{\text{eff}, b} = \frac{1}{w_b^\top \hat{R}_b w_b}, \qquad N_{\text{eff}}(h) = \sum_{b \in \mathcal{B}_h^{\text{active}}} M_{\text{eff}, b}$$
   - **双分母明确区分**：跨标的池化训练中，单个标的在训练损失中的权重上限 `max_training_weight <= 0.25`；在成熟评估集中，单个标的样本条数占比上限 `max_eval_sample_share <= 0.25`（在 `IT209-08` 同步将 `promotion.py:130` 的 `0.40` 收紧至 `0.25`，因此任何池化队列必须包含 **至少 4 个有效活跃标的**，少于 4 个自动退化按单标的保守计算 $M_{\text{eff},b}=1$）。
3. **完备 7 状态披露与运行时晋级状态机（`IT209-08` 在注册写入、模型卡与 `promotion.py` 同步生效）**：

   | 状态 (`disclosure_tier`) | 完备判定条件（互斥且穷尽所有输入组合） | 公开输出（受 `ADR-209-02` 辖区门保护） | `AssetModelRegistry` 状态 |
   |---|---|---|---|
   | **`INSUFFICIENT_DATA`** | 缺少必需 PIT 字段或有效历史序列 `< 30` 根 Bar | 4 个概率与分位数全 `null` + 明确缺数原因码 | `INELIGIBLE` |
   | **`SCENARIO_CONE_ONLY`** | 数据有效，但概率有效样本量 **$N_{\text{eff}} < 10$** | **4 个概率全 `null`**；仅输出先验收缩的 `P10..P90` 情景区间 | `INELIGIBLE`（硬禁晋级） |
   | **`BASELINE_UNCALIBRATED`** | 未跑完嵌套 OOF 评估，或 $N_{\text{eff}} \ge 10$ 但 OOF 80% 区间实测覆盖率越界（偏离 $[0.70, 0.90]$）或基线损失为 `0` 退化 | 先验正则化参考概率 + 情景区间 + 醒目“未通过区间校准”警示 | `CANDIDATE_UNVERIFIED` |
   | **`LOW_POWER_RESEARCH`** | $10 \le N_{\text{eff}} < 30$ 且 OOF 区间覆盖率合格 | 先验收缩概率（附宽置信带）+ 情景区间 + “小样本低检验力”标识 | `SHADOW_ONLY` |
   | **`OOF_CALIBRATED`** | $N_{\text{eff}} \ge 30$ 且 OOF 区间覆盖率合格，但配对双基准（Climatology & Volatility RW）经组内 BH-FDR 校正后 $\text{BSS}_{\text{CI95,lower}} \le 0$ | 已校准温和概率 + 情景区间 + “历史相对基准无显著超额增益”说明 | `SHADOW_ONLY` |
   | **`OOF_SKILLFUL_PENDING_SHADOW`** | $N_{\text{eff}} \ge 30$、校准合格且配对双基准 BH-FDR 后 $\text{BSS}_{\text{CI95,lower}} > 0$，**但真实墙钟前向影子尚未同时满足** `forward_shadow_days >= threshold`（非加密 60d / 加密 90d）、`matured_forward_outcomes >= 60`、`sample_count >= 200` 或人工多角色审批 | 已校准概率 + 情景区间 + **“历史 OOF 显著，前向影子验证积累中（已成熟 X/Y）”**徽标；`ResearchDecision` 保持 `RESEARCH_ONLY` (`HOLD`) | `SHADOW_QUALIFYING` |
   | **`PROMOTED_SKILLFUL`** | 同时满足 `OOF_SKILLFUL_PENDING_SHADOW` 全部统计条件 + 真实墙钟前向影子达标 + 配对 `delta_net_utility_ci_lower >= 0` + `max_eval_sample_share <= 0.25` + 多角色审批通过 | 完整晋级校准概率 + 情景区间 + 已晋级模型卡 | `PROMOTED` |

---

## 5. 校验前置、多租户隔离、持久化预算与 4 阶段领域多智能体

### 5.1 外部锚定校验前置、历史重验与多租户 ACL（闭合 `FR-07`）

1. **校验先于一切对外输出（`IT209-05` / `IT209-06`）**：
   - 在 `209A` 即废止 `citation_verifier.verify_public_payload` 从被测 payload 自提 `evidence_ids` 的自指循环，强制传入服务端构建的 `EvidenceRegistry`。
   - 每条 `NumericClaim(claim_id, metric_code, horizon_code, value, unit, canonical_id, as_of_at, evidence_id)` 同时核验 **ID 存在、标的匹配、期限匹配、单位完全一致（防同值异单位混淆，如 `0.15 ratio` vs `15 bps`）、数值容差 $\le 10^{-4}$**；自由叙事文本若有未绑定 `NumericClaim` 的裸百分比/价格断言，对应章节自动回退确定性模板。
   - **历史导出可重验持久化**：`AssetAnalysisReport` 新增列 `evidence_registry_json`、`evidence_registry_hash`、`jurisdiction_policy_version`、`disclosure_mode`。日后调用 Markdown/PDF 导出或知识库发布时，加载落库时冻结的 `evidence_registry_json`（校验 SHA-256 一致）重新执行 `verify_public_payload`，确保永不因外部状态变化而失验。
2. **多租户与跨时点三重隔离契约**：
   - **公开只读模型卡归属校验**：`GET /api/v1/asset-research/predictions/{prediction_id}/model-cards` 先复用 `orchestrator._get_visible_prediction_or_raise(user_id, prediction_id)`——用户 B 请求用户 A 的私有预测模型卡直接返回 `404`，仅本人任务或 `SYSTEM_SCHEDULE` 公共预测可读脱敏模型卡。
   - **历史到期成绩单防混用**：报告与 RAG 注入的历史到期成绩单仅聚合 `source == "SYSTEM_SCHEDULE"` 的系统公共基准队列（或当前登录用户本人的历史预测，二者分栏展示且不混合他人私有预测）。
   - **知识库不可变版本与事后修改拒识（`IT209-17`）**：查询强制 `JOIN knowledge_bases kb ON kb.id = doc.knowledge_base_id` 校验 `kb.owner_id == current_user.id`（或系统级只读公共库）；在文档建立切片索引时冻结 `content_sha256` 与 `indexed_at`——历史回放或任务执行仅允许引用 `indexed_at <= cutoff_at` **且 `doc.updated_at <= cutoff_at`** 的切片（若文档在 `cutoff_at` 之后被原地编辑且无不可变旧版快照留存，严格以 `RAG.DOCUMENT_MODIFIED_AFTER_CUTOFF` 排除，绝不让今日修改混入昨日报告！）。

### 5.2 持久化崩溃安全预算账本与多智能体并发 SLO（闭合 `FR-10`）

1. **持久化预算预留表 `ai_budget_reservations`（`IT209-06` / `IT209-16`）**：
   - 字段：`id`、`reservation_key`（唯一：`f"{task_id}:{stage_id}:{agent_id}:{attempt_no}"`）、`user_id`、`task_id`、`depth_tier`、`reserved_tokens`、`reserved_cost_usd`、`actual_tokens`、`actual_cost_usd`、`status`（`RESERVED` / `SETTLED` / `RELEASED` / `OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED`）、`lease_expires_at`、`provider_request_dispatched_at`。
   - **额度体系与优先级对齐**：更新 `settings/asset_research.py`，按 `ResearchDepth` 分档设定每任务硬上限（`FAST`: `15,000` tokens / `$0.08`；`STANDARD`: `35,000` tokens / `$0.20`；`DEEP`: `65,000` tokens / `$0.40`，旧单阶段模式兼容映射到 `FAST`），扣减时**同时满足** `min(单任务剩余额度, 用户日剩余额度, 全局日剩余额度)`（统计口径 = `已结算 SETTLED + 保守计费 OUTCOME_UNKNOWN + 未过期在途 RESERVED`）。
   - **故障恢复状态机**：
     - 跨进程并发争抢最后一笔额度：依赖数据库事务级行锁/条件汇总原子插入 `RESERVED`，超额进程精确收到 `BUDGET_EXCEEDED` 并零崩溃回退确定性章节；
     - 发出请求前异常退出：显式标记或租约到期转为 `RELEASED`（释放额度）；
     - **已发出上游请求（`provider_request_dispatched_at IS NOT NULL`）后超时或 Worker 崩溃**：清扫器在 `lease_expires_at` 到期后将其转为 `OUTCOME_UNKNOWN_CONSERVATIVE_CHARGED`（按 `reserved_tokens / reserved_cost_usd` 保守入账，宁紧勿松，支持后续凭上游 `request_id` 幂等对账修正）。
2. **`IT209-16` P95 性能测量边界与硬超时目标**：
   - *纯编排与校验开销基准*（注入 `0ms` 确定性 Stub LLM，本地 SQLite/MySQL 连续运行 30 个完整 4 阶段任务）：`FAST` 模式 P95 `< 400ms`，`STANDARD / DEEP` 模式 P95 `< 800ms`；
   - *真实上游并发容错上限*（Provider `Semaphore=4`）：单阶段超时 `20s`，整任务 LLM 墙钟预算 `FAST <= 25s`、`STANDARD <= 45s`、`DEEP <= 75s`，超时未返回阶段立即取消并按章节回退确定性摘要。

---

## 6. 股票独立主键对账与 P2 数字货币全历史审计、基准隔离与影子恢复

### 6.1 股票双写全入口覆盖与双表独立主键对账（闭合 `FR-08`）

1. **全入口覆盖**：将手动分析入口（`services/stock_analysis/tasks.py:370`）与夜间批量入口（`services/stock_signal/batch.py:413`）统一收口至 `StockDualWriteCoordinator`。
2. **真实双表外连接对账（`stock_reconciliation.py` 重写）**：
   - 以配对键 `(scope_key, canonical_symbol, as_of_trading_date, trigger_source)` 对 `stock_signal_predictions`（旧表主键 `legacy_id`）与 `asset_signal_predictions`（新表主键 `asset_prediction_id`）执行**全外连接（Full Outer Join）**：
   - **覆盖分母**：选定时间窗内触发入口应产出的总预测事件数；若旧表有行而新表缺行（即新引擎未执行或静默失败），**必须记为 `MISSING_NEW_PREDICTION_DRIFT`（对账失败）**！
   - **必相等不变量**：规范股票代码、归属交易日 `as_of_date`、数据快照复权基准、停牌/退市质量拦截结论、`execution_disabled == True`；
   - **版本化允许差异**：旧 20 交易日启发式动作分与新 `30d` 校准分布模型之间的数值差异记入 `VERSIONED_MODEL_DELTA` 审计列，不掩盖身份/缺行漂移。
3. **旧事后字段与新事前字段物理隔离**：旧响应中的 `horizon_1d_return`、`horizon_5d_return`、`horizon_20d_return` 永久保持“事后已实现交易日扣费收益”定义；新增事前 6 期限分布置于 `term_forecasts`，其中股票 `P50` 显式携带 `(horizon_code, price_basis="total_return_equiv_cny", currency="CNY")`。

### 6.2 数字货币全历史逐键审计、无截断读取与双价格基准冻结（闭合 `FR-09`）

1. **直接复用 `scripts/crypto_full_history_recovery.py` 出具逐键缺口账本（`IT209-19`）**：
   - 不将采集脚本默认参数 `2017-08-01 / 2020-01-01` 当作已覆盖证明；在只读审计模式下对纳管宇宙全部交易对运行 `crypto_full_history_recovery.py` 核对 `CRYPTO_DAILY_MARKET` 与 `CRYPTO_HOURLY_MARKET` 的 `OPEN_TIME_MS` 键集与 `crypto-inception-manifest.json`，输出结构化审计清单（每对包含：真实上市证据 `listing_boundary`、源首条 `source_first_open_utc`、退市/迁移终止点、头/中/尾缺口及 `closed / source_absent / archive_invalid_bar / unresolved_coverage` 分类计数；**任何缺口保持 `NULL`，严禁插值或前值填充造 Bar**）。
   - 新建专用特征流式/分块读取器 `CryptoWarehousePitReader`，直接按 `OPEN_TIME_MS / CLOSE_TIME_MS` 读取全量历史与 `TAKER_BUY_BASE_VOLUME`、`TRADE_COUNT`（绕开前端行情适配器 `market_instrument_asset_adapter.py:790` 的 `LIMIT 1000` 与字段裁剪限制）。
2. **冻结两套物理隔离的价格基准身份**：
   - **`CRYPTO_SINGLE_VENUE_BINANCE_USDT`**：用于 `209B` 统计基线以及 `209D` 中尚未取得多所同步历史证明的币种/时段（显式标注 `USDT` 计价及稳定币汇率偏离 `depeg_bps` 风险，不冒充 `USD`）。
   - **`CRYPTO_COMPOSITE_SPOT_USD_V1`**：仅在至少 2 家已获 `AssetDataSourceRegistry` 历史训练与公开研究许可的场所（如 Binance + OKX / Coinbase）在同一 UTC 收盘窗口均存在有效历史收盘时激活；冻结规则：① `USDT` 报价通过同期 PIT 可见的 `USDT/USD` 市场汇率折算为 `USD`（当 `|depeg_bps| > 50` 时记录 `CRYPTO.STABLECOIN_DEPEG_ACTIVE`）；② 按滚动 30d 成交额平方根加权（单所权重上限 `0.70`）；③ 偏离跨所中位数超 `150 bps` 的单所异常报价自动剔除；④ 若某时刻有效场所跌至 1 家，回退标记 `CRYPTO.COMPOSITE_DEGRADED_SINGLE_VENUE` 且在训练/评估特征中显式携带基准状态位。
   - **历史市值宇宙可见性**：`crypto_pit_universe.json` 不仅纳入退市/迁移币（如 `LUNA`、`FTT`、`MATIC→POL`、`FTM`、`EOS`），而且规定时点 `t` 的入选判定**只能使用 `t` 之前已可见的滚动成交额/市值排名与上市/退市公告**，严禁使用今日市值名单倒推 4 年前样本池。

### 6.3 UTC 影子调度租约栅栏与延迟收盘恢复（闭合 `FR-10`）

1. **固定业务日与原始截止点**：每日 UTC `00:10` 影子调度任务以 `(canonical_id, schedule_version, business_date_utc)` 为幂等业务键，**永久锁死该业务日的理论截止时点 `nominal_cutoff_at = YYYY-MM-DDT00:00:00Z`**。
2. **昨日收盘延迟到达的跨时重试**：若 `00:10Z` 触发时上游 `00:00Z` 日线/小时线尚未闭合入库，调度器按指数退避重试（直至次日重跑），**重试时仍以 `nominal_cutoff_at = 00:00:00Z` 和 `mode="HISTORICAL"` 取数**，绝不把 `cutoff_at` 漂移到重试执行时刻！
3. **过期租约旧 Worker 栅栏与单事务提交**：复用 `services/asset_research/scheduler.py` 租约版本校验，将“校验当前 Worker 仍持有有效 `lease_token` + 写入父 `AssetSignalPrediction` + 写入 6 条 `AssetTermForecast` 及辅助指标 + 写入分期限 `AssetSignalOutcome` + 释放完成状态”封装在**同一个数据库事务**中——若租约过期已被新 Worker 接管，旧 Worker 提交时因 `lease_token` 乐观锁不匹配整笔回滚，杜绝部分期限半成品写入。调度监控面板分别独立统计 `trigger_count`（触发次数）、`predictions_emitted_count`（成功出预测批次）与 `outcomes_matured_count`（真实到期已计分条数）。

---

## 7. 五级验收证据体系与签收责任边界

| 证据等级 | 证明对象 | 签收门槛与落盘证据要求 |
|---|---|---|
| **`E1-UNIT`** | 算法确定性、点质量/尾部/包含关系数学不变量、修订版 Vintage 选择、单测耗时 `< 5.0s` | `tests/asset_research` 及股票测试全绿，`--durations=0` 校验新增用例全部 `< 5.0s` |
| **`E2-CONTRACT`** | 6 文件拆解余量 `≥250` 行、新包单文件 `≤600` 行、三数据库带旧行升降级回读、7 语种对齐、工作台路由包体积预算 | SQLite + 一次性 MySQL + 一次性 PostgreSQL 预置旧行执行 `upgrade → 回读 → downgrade -1 → upgrade` 证据 JSON；`locale-completeness.test.ts` 与路由 Chunk 体积报告 |
| **`E3-ADVERSARIAL`** | PIT/Vintage 事后修订隔离、跨用户模型卡/RAG 越权拦截、事后编辑知识库文档拒识、`NumericClaim` 同值异单位/错期限拦截、预算崩溃与租约过期恢复 | 对抗测试集全绿（同时包含合法文本正常放行断言，避免“全拒式”假绿），一次性 MySQL 六资产夹具（含推进到期计分）通过 |
| **`E4-HIST_OOF`** | 真实回补历史数据上的嵌套 Purged/Embargoed Walk-Forward 样本外表现与逐键数据缺口审计 | 独立归档于 `evidence/E4/`：含 `crypto_full_history_recovery` 逐对缺口清单、42 格覆盖与降级台账、`TrialManifest` 哈希及各 `(asset/coin, horizon)` 的 $N_{\text{eff}}$、区间覆盖率、配对双基准 CI（**不能由 CI 脚本退出码 0 代替人工复核签收**） |
| **`E5-SHADOW`** | 真实墙钟时间流逝下的每日影子运行与到期 Outcome 成熟积累 | 独立归档于 `evidence/E5/`：如实披露真实成熟样本数；**在 `180d/365d` 尚未经历真实日历到期并凑满法定成熟样本前，对应模型晋级状态必须保持 `OOF_SKILLFUL_PENDING_SHADOW` / 待验，绝不提前签发 `PROMOTED`** |
